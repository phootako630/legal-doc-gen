# 文件类型：战略 / 框架合同单独成类、上传页律师改类型（校验取值、记入运行日志）。虚构数据。
import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.agent import nodes as nodes_mod
from app.agent.nodes import _clause_ocr_targets
from app.main import app
from app.routers.analyze import FileInput, _log_type_overrides
from app.services import file_store, run_log
from app.services.file_parser import _identify_type


def test_strategic_contract_is_its_own_type():
    assert _identify_type("某项目电梯战略合同.pdf") == "战略合同"
    assert _identify_type("2024年度框架协议.pdf") == "战略合同"
    assert _identify_type("001.pdf", "电梯采购战略合作协议\n甲方：某公司") == "战略合同"
    # 主合同正文提到「按战略合同执行」仍是合同
    body = "电梯买卖合同\n甲方：某公司\n第十条 争议的解决按战略合同内相关条款执行。"
    assert _identify_type("002.pdf", body) == "合同"
    assert _identify_type("某项目电梯安装合同.pdf") == "合同"


@pytest.mark.parametrize(
    "name",
    ["虚构集团电梯战略合同.pdf", "虚构集团战略合作书.pdf", "虚构集团战略协议.pdf", "虚构集团框架合同.pdf", "虚构集团框架协议.pdf"],
)
def test_each_strategic_filename_keyword(name):
    # 文件名写着战略合同 / 战略合作 / 战略协议 / 框架合同 / 框架协议的都归「战略合同」类，不当本案合同
    assert _identify_type(name) == "战略合同"


def test_strategic_contract_read_after_main_contract():
    files = [
        {"filename": "战略.pdf", "identified_type": "战略合同", "is_scanned": True, "file_id": "a"},
        {"filename": "主合同.pdf", "identified_type": "合同", "is_scanned": True, "file_id": "b"},
        {"filename": "审批表.pdf", "identified_type": "审批表", "is_scanned": True, "file_id": "c"},
        {"filename": "文字合同.pdf", "identified_type": "合同", "is_scanned": False, "file_id": None},
        # 补充协议不当合同去按需读取（确认单（五）第 8 题）
        {"filename": "设备补协.pdf", "identified_type": "补充协议", "is_scanned": True, "file_id": "d"},
    ]
    assert [f["filename"] for f in _clause_ocr_targets(files)] == ["主合同.pdf", "战略.pdf"]


def test_strategic_contract_not_read_for_signature_page_only(monkeypatch):
    # 条款都齐、只差签章页（签约日期还是审批表的）：战略合同的签章页不是本案的，不去读它
    ocr = AsyncMock(return_value="甲方（盖章）：虚构集团有限公司\n签订日期：2020年1月1日")
    chat = AsyncMock(return_value={"contract_sign_date": {"value": "2020年1月1日", "src": "《虚构战略合同.pdf》"}})
    monkeypatch.setattr(nodes_mod, "ocr_page", ocr)
    monkeypatch.setattr(nodes_mod, "chat", chat)
    strategic = {"filename": "虚构战略合同.pdf", "identified_type": "战略合同", "is_scanned": True, "text": "",
                 "pages": [], "page_count": 2, "file_id": file_store.put(b"%PDF-strategic")}
    fields = {
        "contract_sign_date": {"value": "2024年3月1日", "src": "《审批表.pdf》签约时间"},
        "payment_clause_text": {"value": "验收后支付95%", "src": "《虚构主合同.pdf》"},
        "breach_interest_rate_text": {"value": "每日万分之五", "src": "《虚构主合同.pdf》"},
        "dispute_clause_text": {"value": "向工程所在地人民法院起诉", "src": "《虚构主合同.pdf》"},
    }
    out = asyncio.run(nodes_mod.ocr_augment_node({"extracted_fields": fields, "files": [strategic]}))
    assert out == {}
    ocr.assert_not_awaited()
    chat.assert_not_awaited()


def test_analyze_rejects_unknown_type_value():
    res = TestClient(app).post(
        "/api/analyze",
        json={"files": [{"filename": "a.pdf", "text": "x", "identified_type": "随便写"}]},
    )
    assert res.status_code == 422


def test_type_override_logged_without_filename(tmp_path, monkeypatch):
    log_path = tmp_path / "run_log.jsonl"
    monkeypatch.setattr(run_log, "RUN_LOG_PATH", str(log_path))
    monkeypatch.setattr(run_log, "RUN_LOG_ENABLED", True)
    _log_type_overrides(
        [
            FileInput(filename="某被告公司战略合同.pdf", text="", identified_type="战略合同", detected_type="合同"),
            FileInput(filename="审批表.pdf", text="", identified_type="审批表", detected_type="审批表"),
            FileInput(filename="旧客户端.pdf", text="", identified_type="合同"),
        ]
    )
    lines = log_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["event"] == "file_type_override"
    assert record["changes"] == [{"from": "合同", "to": "战略合同"}]
    assert "某被告" not in lines[0]


# ── 扫描件文件名认不出类型时，识别第 1 页标题（OCR 打桩，不触网）───────────────
def _blank_pdf() -> bytes:
    import fitz

    doc = fitz.open()
    doc.new_page()
    return doc.tobytes()


def _parse(monkeypatch, filename, ocr):
    import asyncio

    from app.services import file_parser, ocr_engine

    monkeypatch.setattr(ocr_engine, "ocr_page", ocr)
    return asyncio.run(file_parser._parse_pdf(filename, _blank_pdf(), file_parser._identify_type(filename)))


def test_scanned_unknown_name_identified_by_first_page_title(monkeypatch):
    from unittest.mock import AsyncMock

    ocr = AsyncMock(return_value="电梯安装合同\n甲方：虚构置业有限公司\n乙方：某电梯公司")
    out = _parse(monkeypatch, "001.pdf", ocr)
    assert out["is_scanned"] and out["identified_type"] == "合同"
    assert out["text"] == "" and out["pages"] == []  # 首页文字不保留，按需读取仍从第 1 页读
    ocr.assert_awaited_once()
    assert ocr.await_args.args[1] == 1


def test_scanned_named_file_skips_title_ocr(monkeypatch):
    from unittest.mock import AsyncMock

    ocr = AsyncMock(return_value="不应调用")
    assert _parse(monkeypatch, "某某诉讼审批表.pdf", ocr)["identified_type"] == "审批表"
    ocr.assert_not_awaited()


def test_scanned_title_ocr_failure_leaves_unknown(monkeypatch):
    from unittest.mock import AsyncMock

    ocr = AsyncMock(side_effect=RuntimeError("OCR 不可用"))
    assert _parse(monkeypatch, "扫描0001.pdf", ocr)["identified_type"] == "未知"
