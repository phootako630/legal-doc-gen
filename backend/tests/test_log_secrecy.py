# 保密回归：用一组可识别的虚构取值跑完 analyze → resume → generate，运行日志里一个都不许出现
#
# run_log 的约定是「只记字段 key、数量、耗时、token，绝不记取值或原文」。这里守着这条约定：
# 以后谁在日志里加了字段取值，本测试就会失败（test_detector_catches_leak 证明检查本身有效）。
import asyncio
import io
import json
import logging
from unittest.mock import AsyncMock

import fitz
from fastapi import UploadFile

from app.agent import nodes as nodes_mod
from app.agent.runner import run_analyze, run_resume
from app.routers.generate import GenerateRequest, generate
from app.services import run_log

# 虚构、在日志正常内容里不可能巧合出现的取值（公司名、金额、条款原文、地址、编号）
_SECRETS = {
    "plaintiff_name_final": "虚构甲乙丙电梯工程有限公司",
    "defendant_name": "虚构丁戊己置业发展有限公司",
    "defendant_address": "虚构省虚构市梧桐巷七十七号",
    "contract_no": "XG-HT-2099-0731",
    "payment_clause_text": "甲方应于验收合格后叁拾柒日内支付至合同价款的玖拾柒",
    "breach_clause_text": "逾期付款每日按欠款万分之柒点叁计付违约金",
    "dispute_clause_text": "提交虚构市梧桐区人民法院诉讼解决",
}
# 金额不勾稽，触发冲突断点；律师 resume 时改成能勾稽的总价
_AMOUNTS = {
    "total_amount": 7316529.43,
    "paid_amount": 5123456.71,
    "unpaid_amount": 2193072.19,
}
_RESUMED_TOTAL = 7316528.90  # = 已付 + 未付
_LAWYER_VALUE = "律师补录的虚构联系人辛壬癸"


def _leaks(raw: str) -> list[str]:
    values = [*_SECRETS.values(), _LAWYER_VALUE]
    values += [str(v) for v in (*_AMOUNTS.values(), _RESUMED_TOTAL)]
    return [v for v in values if v in raw]


def _use_log(monkeypatch, tmp_path):
    path = tmp_path / "run.jsonl"
    monkeypatch.setattr(run_log, "RUN_LOG_PATH", str(path))
    monkeypatch.setattr(run_log, "RUN_LOG_ENABLED", True)
    return path


def test_full_flow_logs_no_field_values(monkeypatch, tmp_path):
    path = _use_log(monkeypatch, tmp_path)
    fields = {k: {"value": v, "src": "《审批表.pdf》"} for k, v in _SECRETS.items()}
    fields |= {k: {"value": v, "src": "《审批表.pdf》"} for k, v in _AMOUNTS.items()}
    monkeypatch.setattr(
        nodes_mod,
        "chat",
        AsyncMock(side_effect=[fields]),
    )
    text = "审批表\n" + "\n".join(
        str(v) for v in (*_SECRETS.values(), *_AMOUNTS.values())
    )

    state = asyncio.run(run_analyze([{"filename": "审批表.pdf", "text": text}], True))
    assert state.pending is not None and state.pending.kind == "conflict"
    resumed = asyncio.run(run_resume(state.run_id, {"total_amount": _RESUMED_TOTAL}))
    final = {k: dict(v) for k, v in resumed.extracted_fields.items()}
    final["contacts"] = {"value": _LAWYER_VALUE, "src": "律师填写"}
    out = asyncio.run(
        generate(GenerateRequest(validated_json=final, run_id=state.run_id))
    )
    assert _SECRETS["defendant_name"] in out.complaint_text  # 取值确实流经了全流程

    raw = path.read_text(encoding="utf-8")
    events = {json.loads(line)["event"] for line in raw.splitlines()}
    assert {"run_start", "node", "resume", "run_state", "lawyer_edits"} <= events
    assert _leaks(raw) == []


def test_detector_catches_leak(monkeypatch, tmp_path):
    # 故意把一个字段取值写进日志：检查必须发现它
    path = _use_log(monkeypatch, tmp_path)
    run_log.log_event("oops", value=_SECRETS["defendant_name"])
    assert _leaks(path.read_text(encoding="utf-8")) == [_SECRETS["defendant_name"]]


def test_upload_failure_logs_no_filename(caplog):
    # 案卷文件名常含当事人名称：解析失败的 stdout 日志只记序号与异常类型（#84 评审）
    from fastapi.testclient import TestClient

    from app.main import app

    name = f"{_SECRETS['defendant_name']}安装合同.pdf"
    with caplog.at_level(logging.WARNING):
        res = TestClient(app).post(
            "/api/upload", files=[("files", (name, b"not a pdf", "application/pdf"))]
        )
    assert res.status_code == 200
    assert "解析失败" in caplog.text
    assert _SECRETS["defendant_name"] not in caplog.text


def test_title_ocr_failure_logs_no_filename_or_error_text(monkeypatch, caplog):
    from app.services import file_parser, ocr_engine

    secret_err = _SECRETS["payment_clause_text"]
    monkeypatch.setattr(
        ocr_engine, "ocr_page", AsyncMock(side_effect=RuntimeError(secret_err))
    )
    name = f"{_SECRETS['plaintiff_name_final']}.pdf"
    doc = fitz.open()
    doc.new_page()  # 没有文字层，按扫描件处理
    with caplog.at_level(logging.WARNING):
        out = asyncio.run(
            file_parser.parse_file(UploadFile(filename=name, file=io.BytesIO(doc.tobytes())))
        )
    assert out["identified_type"] == "未知"
    assert "RuntimeError" in caplog.text
    assert (
        _SECRETS["plaintiff_name_final"] not in caplog.text
        and secret_err not in caplog.text
    )


def test_phone_number_stays_in_the_account_database(monkeypatch, tmp_path, caplog):
    """手机号开通、登录、办一个案件、提反馈、出每日汇总：运行日志、快照、案件库、反馈邮件、后端日志里都没有手机号。"""
    from datetime import datetime

    from fastapi.testclient import TestClient

    from app import config
    from app.main import app
    from app.services import account_links, auth_store
    from app.services import daily_summary as ds

    phone, typed = "13800001234", "+86 138-0000-1234"
    _use_log(monkeypatch, tmp_path)
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    monkeypatch.setattr(config, "SNAPSHOT_ENABLED", True)
    monkeypatch.setattr(config, "SNAPSHOT_DIR", str(tmp_path / "snapshots"))
    monkeypatch.setattr(ds, "check_keys", list)
    fields = {k: {"value": v, "src": "《审批表.pdf》"} for k, v in _AMOUNTS.items()}
    monkeypatch.setattr(
        nodes_mod, "chat", AsyncMock(side_effect=[fields])
    )
    auth_store.create_user("boss", "correct-horse-1")
    auth_store.set_role("boss", "admin")
    (link,) = account_links.issue_invites([("虚构甲", typed)], "boss")
    mails: list[str] = []

    class Mailer:
        def send(self, subject: str, body: str) -> None:
            mails.append(subject + body)

    with caplog.at_level(logging.DEBUG), TestClient(app) as c:
        def post(path: str, body: dict, status: int = 200) -> dict:
            res = c.post(f"/api{path}", json=body)
            assert res.status_code == status, (path, res.text)
            return res.json()

        assert post("/auth/link", {"token": link.token})["login_name"] == phone
        me = post(
            "/auth/link/redeem",
            {"token": link.token, "password": "correct-horse-1", "notice_accepted": True},
        )
        post("/auth/login", {"username": phone, "password": "wrong-password"}, 401)
        post("/auth/login", {"username": typed, "password": "correct-horse-1"})
        text = "审批表\n" + "\n".join(str(v) for v in _AMOUNTS.values())
        case = post(
            "/analyze",
            {"files": [{"filename": "审批表.pdf", "text": text, "identified_type": "审批表"}]},
        )
        run_id = case["run_id"]
        done = post("/resume", {"run_id": run_id, "decisions": {"total_amount": _RESUMED_TOTAL}})
        post("/generate", {"run_id": run_id, "validated_json": done["extracted_fields"]})
        post("/feedback", {"run_id": run_id, "category": "other", "comment": "虚构说明"})
        post(
            "/general-feedback",
            {"category": "bug", "step": "review", "run_id": run_id, "comment": "虚构意见"},
        )
        now = datetime.now(ds.BEIJING)
        ds.run_for(now.date(), with_key_check=False, mailer=Mailer(), now=now)

    owner = me["username"]
    written = {
        p.relative_to(tmp_path).as_posix(): p.read_bytes()
        for p in tmp_path.rglob("*")
        if p.is_file() and not p.name.startswith("auth.sqlite")
    }
    # 这些文件确实写了，且按内部账号名归属
    assert owner.encode() in written["run.jsonl"] and owner.encode() in written["ckpt.sqlite"]
    assert any(n.startswith("snapshots/") and owner.encode() in b for n, b in written.items())
    assert len(mails) == 1 and owner in mails[0]
    for secret in (phone, typed, "138-0000-1234", link.token):
        assert not [n for n, b in written.items() if secret.encode() in b]
        assert secret not in caplog.text and secret not in mails[0]
    assert auth_store.get_user(owner).phone == phone
