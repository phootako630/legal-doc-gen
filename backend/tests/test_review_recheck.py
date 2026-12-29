# 审核页改字段后重算校验（#216）：POST /api/validate 只跑确定性代码校验，返回最新 validations；
# 与起诉状渲染判冲突用同一份预处理后的字段，面板结论与起诉状一致。主体、金额均为虚构，LLM 一律打桩。
import asyncio
import copy
import re
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app import config
from app.agent import nodes as nodes_mod
from app.agent import runner
from app.main import app
from app.services import auth_store
from app.services.complaint_renderer import (
    _conflict_field_keys,
    prepare_fields,
    render_complaint,
)
from app.services.review_checks import recheck
from app.services.validators import check_to_dict, run_all_checks

# 金额不勾稽：900000 ≠ 638667.2 + 256266.8
_CONFLICTED = {
    "plaintiff_name_final": {"value": "某某电梯工程有限公司", "src": "《审批表》"},
    "total_amount": {"value": 900000, "src": "《审批表》"},
    "paid_amount": {"value": 638667.2, "src": "《审批表》"},
    "unpaid_amount": {"value": 256266.8, "src": "《审批表》第1页（OCR识别，请核实）"},
    "contract_sign_date": {"value": "2023年5月1日", "src": "《合同》"},
}

# 没有验收报告、审批表 6 台 vs 合同 5 台，律师在台数断点没选：判冲突
_QTY_UNCONFIRMED = {
    **_CONFLICTED,
    "total_amount": {"value": 894934, "src": "《审批表》"},
    "elevator_qty_by_approval": {"value": 6, "src": "《审批表》签约台数"},
    "elevator_qty_by_contract": {"value": 5, "src": "《合同》第二条"},
}


def _validate(fields: dict, run_id: str | None = None, client: TestClient | None = None):
    c = client or TestClient(app)
    body: dict = {"validated_json": fields}
    if run_id:
        body["run_id"] = run_id
    return c.post("/api/validate", json=body)


def _check(validations: list[dict], key: str) -> dict:
    return next(v for v in validations if v["key"] == key)


def _lawyer_edit(fields: dict, key: str, value: object) -> dict:
    """同前端 applyEditMap：律师在审核页改过的字段，出处写「律师人工确认修改」。"""
    return {**fields, key: {**fields.get(key, {}), "value": value, "src": "律师人工确认修改"}}


def _lawyer_amounts(fields: dict) -> dict:
    """三项金额都经律师确认（冲突断点原值提交 / 审核页逐项改过）。"""
    for key in ("total_amount", "paid_amount", "unpaid_amount"):
        fields = _lawyer_edit(fields, key, fields[key]["value"])
    return fields


def _conflict_keys(validations: list[dict]) -> set[str]:
    """同前端 build-review-fields.ts 的 collectConflictKeys：审核页据此把字段标为冲突。"""
    keys: set[str] = set()
    for v in validations:
        if v["is_conflict"]:
            keys.update(v["related_fields"])
            if v["key"] == "qty_consistency":
                keys.add("elevator_qty")
    return keys


def test_returns_latest_validations_in_state_format():
    res = _validate(_CONFLICTED)
    assert res.status_code == 200
    validations = res.json()["validations"]
    # 与分析结果里的 validations 同一序列化格式（check_to_dict），字段级校验一项不少
    assert [v["key"] for v in validations] == [c.key for c in run_all_checks(_CONFLICTED)]
    assert all(set(v) == set(check_to_dict(run_all_checks({})[0])) for v in validations)
    amount = _check(validations, "amount_reconcile")
    assert amount["is_conflict"] is True
    assert "差 5,066.00 元" in amount["message"]


def test_lawyer_fixes_amount_conflict_disappears():
    fixed = _lawyer_edit(_CONFLICTED, "total_amount", "894934")
    validations = _validate(fixed).json()["validations"]
    amount = _check(validations, "amount_reconcile")
    assert amount["is_conflict"] is False and amount["passed"] is True
    assert amount["message"] == "金额对得上：总价 894,934.00 元 = 已付 638,667.20 元 + 未付 256,266.80 元。"
    assert not _conflict_keys(validations)


def test_lawyer_confirmed_qty_shows_in_recheck():
    before = _validate(_QTY_UNCONFIRMED).json()["validations"]
    assert _check(before, "qty_consistency")["is_conflict"] is True

    # 律师在审核页把台数改成 6 台（#212 / #213：律师确认即不算冲突，面板写「律师已确认按 N 台」）
    after = _validate(_lawyer_edit(_QTY_UNCONFIRMED, "elevator_qty", "6")).json()["validations"]
    qty = _check(after, "qty_consistency")
    assert qty["is_conflict"] is False and qty["needs_review"] is True
    assert qty["message"] == "台数不一致：审批表 6 台；合同 5 台。律师已确认按 6 台。"


@pytest.mark.parametrize(
    "fields",
    [
        _CONFLICTED,
        _lawyer_edit(_CONFLICTED, "total_amount", "894934"),
        _QTY_UNCONFIRMED,
        _lawyer_edit(_QTY_UNCONFIRMED, "elevator_qty", "6"),
        # 律师把台数清空：按未确认处理，仍是冲突
        _lawyer_edit(_QTY_UNCONFIRMED, "elevator_qty", ""),
        # 三项金额律师都确认过（#283）：不算冲突
        _lawyer_amounts(_CONFLICTED),
        # 只改了一项、其余仍是抽取值：照旧冲突
        _lawyer_edit(_CONFLICTED, "paid_amount", "638667.2"),
    ],
)
def test_recheck_agrees_with_rendered_complaint(fields):
    """同一份字段：面板判冲突的字段，正是起诉状渲染时判冲突、标【高亮冲突】的那些。"""
    conflicts = _conflict_keys(_validate(fields).json()["validations"])
    assert conflicts == _conflict_field_keys(prepare_fields(fields))

    text = render_complaint(fields)
    assert ("仅支付了¥【高亮冲突：" in text) == ("paid_amount" in conflicts)
    if "【待补充】台电梯均于" not in text:  # 台数为空时起诉状写【待补充】，不另标冲突
        assert bool(re.search(r"【高亮冲突：[^】]*】台电梯均于", text)) == ("elevator_qty" in conflicts)


def test_case_reminders_recomputed_with_run_materials(monkeypatch):
    # 带 run_id：连同读材料原文的提醒（审批表未付款总金额）与材料是否齐全一起重算，项目与分析时相同
    files = [{"filename": "审批表.pdf", "identified_type": "审批表", "text": "未付款总金额：300000元"}]
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(return_value=dict(_CONFLICTED)))
    case = asyncio.run(runner.run_analyze(files, True, owner="lawyer01"))
    keys = [v["key"] for v in case.validations]
    assert "materials" in keys and "unpaid_total_match" in keys

    validations = _validate(case.extracted_fields, case.run_id).json()["validations"]
    assert [v["key"] for v in validations] == keys
    assert _check(validations, "unpaid_total_match")["needs_review"] is True

    # 律师把未付金额改成审批表的未付款总金额：提醒随之消失
    edited = _lawyer_edit(case.extracted_fields, "unpaid_amount", "300000")
    after = _validate(edited, case.run_id).json()["validations"]
    assert _check(after, "unpaid_total_match")["applicable"] is False


@pytest.mark.parametrize(
    "can_proceed, missing, saved, shown",
    [
        (True, ["验收报告"], "未上传验收报告，相关字段可能缺失，请律师补充。", "未上传验收报告，相关内容可能缺失，请补充。"),
        (
            False,
            ["合同"],
            "未上传合同，律师已选择按现有材料继续分析，相关字段留待补充。",
            "未上传合同，已按现有材料继续分析，相关内容留待补充。",
        ),
    ],
)
def test_saved_checklist_notes_are_not_shown_to_lawyer(can_proceed, missing, saved, shown):
    # 会话里存的 notes 是写进抽取提示词的文字（#349）：重算时按清点结论现写，之前保存的案件也显示新措辞
    checks = recheck(_CONFLICTED, [], {"can_proceed": can_proceed, "missing": missing, "notes": saved}).checks
    check = next(c for c in checks if c.key == "materials")
    assert check.message == shown and check.needs_review


def test_other_accounts_run_only_gets_field_checks(monkeypatch):
    # 别人的会话：不读它的材料，只算字段级校验（不泄露材料提醒）
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(return_value=dict(_CONFLICTED)))
    files = [{"filename": "审批表.pdf", "identified_type": "审批表", "text": "未付款总金额：300000元"}]
    case = asyncio.run(runner.run_analyze(files, True, owner="lawyer01"))
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    auth_store.create_user("lawyer02", "correct-horse-2")
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "lawyer02", "password": "correct-horse-2"})
    validations = _validate(case.extracted_fields, case.run_id, client=c).json()["validations"]
    assert [v["key"] for v in validations] == [ch.key for ch in run_all_checks(case.extracted_fields)]


def test_requires_login(monkeypatch):
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    res = _validate(_CONFLICTED)
    assert res.status_code == 401
    assert res.json()["detail"] == "请先登录"


def test_recheck_does_not_change_caller_fields():
    fields = _lawyer_edit(_QTY_UNCONFIRMED, "elevator_qty", "6")
    snapshot = copy.deepcopy(fields)
    recheck(fields)
    assert fields == snapshot


def test_derived_qty_with_mismatch_src_lawyer_edit_clears_marks():
    # 台数出处带「与合同 6 台不一致，待核实」（律师在审核页改了 VGE 台数、或 #545 之前在台数断点留空的案件
    # 会这样，derived_fields.elevator_qty_field）：
    # 律师在审核页改成 5 台后，面板写「律师已确认按 5 台」、不算冲突，起诉状台数不再标待核实
    fields = {
        **_CONFLICTED,
        "total_amount": {"value": 894934, "src": "《审批表》"},
        "elevator_qty_by_contract": {"value": 6, "src": "《合同》第二条"},
        "elevator_qty_by_acceptance": {"value": 5, "src": "《验收报告》"},
        "elevator_qty": {"value": 5, "src": "按验收报告台数；与合同 6 台不一致，待核实", "derived": True},
    }
    assert "⚠️ 待核实：5台电梯均于" in render_complaint(fields)

    edited = _lawyer_edit(fields, "elevator_qty", "5")
    qty = _check(_validate(edited).json()["validations"], "qty_consistency")
    assert qty["is_conflict"] is False
    assert "律师已确认按 5 台" in qty["message"]
    text = render_complaint(edited)
    assert "5台电梯均于" in text and "⚠️ 待核实：5台" not in text


def _stub_chat(monkeypatch, extracted: dict) -> None:
    """抽取（json_mode）返回 extracted，校验说明文本返回空说明。"""

    async def chat(messages, json_mode=False, **_kw):
        return copy.deepcopy(extracted) if json_mode else "无\n---HIGHLIGHT---\n"

    monkeypatch.setattr(nodes_mod, "chat", chat)


def test_lawyer_confirmed_amounts_not_conflict():
    # 三项金额都是律师确认的（#283，与台数 #213 一致）：面板通过、需律师留意，起诉状不标【高亮冲突】
    confirmed = _lawyer_amounts(_CONFLICTED)
    amount = _check(_validate(confirmed).json()["validations"], "amount_reconcile")
    assert amount["is_conflict"] is False and amount["needs_review"] is True
    assert amount["message"].endswith("律师已确认以上金额，请留意。")
    text = render_complaint(confirmed)
    assert "仅支付了¥638667.2元" in text and "【高亮冲突" not in text
    # 律师再把未付改成能勾稽的值：按改后的值重算，正常通过
    fixed = _lawyer_edit(confirmed, "unpaid_amount", "261332.8")
    amount = _check(_validate(fixed).json()["validations"], "amount_reconcile")
    assert amount["passed"] is True and amount["needs_review"] is False


def test_conflict_breakpoint_amounts_confirmed_then_not_conflict(monkeypatch):
    # 冲突断点上律师原值确认三项金额（都不改）：恢复后不再标冲突，起诉状不写【高亮冲突】（#283）
    _stub_chat(monkeypatch, _CONFLICTED)
    files = [{"filename": "审批表.pdf", "identified_type": "审批表", "text": "已付款金额 638667.2"}]
    case = asyncio.run(runner.run_analyze(files, True, owner="lawyer01"))
    assert case.pending is not None and case.pending.kind == "conflict"
    assert "paid_amount" in case.pending.field_keys

    answers = {"total_amount": "900000", "paid_amount": "638667.2", "unpaid_amount": "256266.8"}
    resumed = asyncio.run(runner.run_resume(case.run_id, answers, user="lawyer01"))
    assert resumed.pending is None
    amount = _check(resumed.validations, "amount_reconcile")
    assert amount["is_conflict"] is False and amount["needs_review"] is True
    assert "【高亮冲突" not in render_complaint(resumed.extracted_fields)


def test_amount_gap_is_undue_part_no_conflict_breakpoint(monkeypatch):
    # 审批表未付款只记已到期部分：差额 5000 正好是付款节点付至 95% 之后的 5%（#283）→ 勾稽通过、不进冲突断点
    extracted = {
        **copy.deepcopy(_CONFLICTED),
        "total_amount": {"value": "100,000.00", "src": "《审批表》"},
        "paid_amount": {"value": "50,000.00", "src": "《审批表》"},
        "unpaid_amount": {"value": "45,000.00", "src": "《审批表》"},
        "payment_clause_text": {
            "value": "3.1 电梯进场后10日内，甲方支付合同价款的50%；3.2 电梯经政府验收合格后15日内，"
            "甲方支付至合同价款的95%；3.3 剩余合同价款的5%作为质保金，质保期满后15日内无息付清。",
            "src": "《合同》第三条",
        },
    }
    _stub_chat(monkeypatch, extracted)
    files = [{"filename": "审批表.pdf", "identified_type": "审批表", "text": "已付款金额 50,000.00"}]
    case = asyncio.run(runner.run_analyze(files, True, owner="lawyer01"))
    assert case.pending is None
    amount = _check(case.validations, "amount_reconcile")
    assert amount["passed"] is True and "为合同总价 5% 的未到期部分（付款节点付至 95%）" in amount["message"]
    assert "【高亮冲突" not in render_complaint(case.extracted_fields)
