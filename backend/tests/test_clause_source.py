# 合同条款取自审批表引述（#366）：审批表沟通说明里引述的一条合同条款不当作合同原文，仍从合同里取；合同读不到时留给律师。
# OCR 与 LLM 一律打桩，材料全部虚构。
import asyncio
from unittest.mock import AsyncMock

import pytest

from app.agent import nodes as nodes_mod
from app.services import file_store
from app.services.clause_absence import mark_breach_absent, mark_dispute_absent
from app.services.clause_source import drop_quoted_clauses, is_quoted
from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import CLAUSE_QUOTED_HINT, OCR_BUDGET_HINT, apply_derived_fields
from app.services.extraction import apply_rule_guards, enrich_provenance

APPROVAL, CONTRACT = "虚构诉讼审批表.pdf", "虚构安装合同.pdf"
QUOTE = "验收合格后１５日内，甲方支付合同总价的２０％"
APPROVAL_TEXT = f"诉讼审批表\n沟通说明：根据合同条款３.４：“{QUOTE}。”，甲方至今未付。\n质保期二年"
CLAUSES_TEXT = (
    "第三条　付款方式\n３.１ 合同签订后１５日内，甲方支付合同总价的８０％。\n"
    f"３.４ {QUOTE}。\n第四条　甲方逾期付款的，每逾期一日按未付款的万分之三支付违约金。\n"
    "第五条　争议：协商不成的，向工程所在地人民法院起诉。质保期为２４个月。（以下无正文）"
)
FULL = f"３.１ 合同签订后１５日内，甲方支付合同总价的８０％。３.４ {QUOTE}。"


def _file(name: str, kind: str, text: str = "", scanned: bool = False) -> dict:
    return {
        "filename": name, "identified_type": kind, "is_scanned": scanned, "text": text,
        "pages": [{"page": 1, "text": text}] if text else [], "page_count": 1,
        "file_id": file_store.put(f"%PDF-{name}".encode()) if scanned else None,
    }


def _files(contract_text: str = "", scanned: bool = True) -> list[dict]:
    return [_file(APPROVAL, "审批表", APPROVAL_TEXT), _file(CONTRACT, "合同", contract_text, scanned)]


def _node(value: str | None, name: str = APPROVAL, where: str = "") -> dict:
    return {"value": value, "src": f"《{name}》{where}"}


def _payment(name: str = APPROVAL) -> dict:
    return {
        "payment_clause_location": _node("第3.4条", name),
        "payment_clause_text": _node(QUOTE, name, "沟通说明引述合同条款3.4"),
        "payment_clause_summary": _node("验收合格后15日内支付20%", name),
    }


def _guarded(fields: dict, files: list[dict]) -> dict:
    enrich_provenance(fields, files)
    drop_quoted_clauses(fields, files)
    return fields


# 模型如实写出自审批表 / 写成出自还没识别的合同 / 照提示词的材料标题带上类型：都不是合同原文
@pytest.mark.parametrize("cited", [APPROVAL, CONTRACT, f"{APPROVAL}｜审批表"])
def test_quoted_payment_clause_is_dropped_with_the_quote_kept_in_source(cited):
    fields = _guarded(_payment(cited), _files())
    assert all(fields[k]["value"] is None and is_quoted(fields[k]) for k in fields)
    src = fields["payment_clause_text"]["src"]
    assert QUOTE in src and APPROVAL in src and CLAUSE_QUOTED_HINT in src


def test_value_unseen_anywhere_but_cited_to_unread_contract_is_dropped():
    fields = _guarded({"dispute_clause_text": _node("向仲裁委员会申请仲裁", CONTRACT)}, _files())
    assert fields["dispute_clause_text"]["value"] is None


def test_clause_from_contract_is_untouched():
    fields = _payment(CONTRACT)
    fields["payment_clause_location"]["value"] = "第3.4条"  # 合同印作「３.４」，这种写法可能只在审批表里逐字出现
    fields = _guarded(fields, [_file(APPROVAL, "审批表", "合同条款第3.4条"), _file(CONTRACT, "合同", CLAUSES_TEXT)])
    assert all(n["value"] and not is_quoted(n) for n in fields.values())


def test_other_contract_terms_are_kept_and_marked():
    fields = _guarded({"warranty_period": _node("二年")}, _files())
    assert fields["warranty_period"]["value"] == "二年" and "待核实" in fields["warranty_period"]["src"]


def test_fields_allowed_from_approval_are_untouched():
    fields = {"unpaid_amount": _node("20000"), "contract_sign_date": _node("2024年4月8日")}
    before = {k: dict(v) for k, v in fields.items()}
    drop_quoted_clauses(fields, _files())
    assert fields == before


def test_without_a_contract_the_quote_is_kept_and_marked():
    """整案合并成一份、被认成审批表时，里面可能就是合同正文：不清空。"""
    fields = _guarded(_payment(), _files()[:1])
    assert fields["payment_clause_text"]["value"] == QUOTE and "待核实" in fields["payment_clause_text"]["src"]


def _contract_nodes(**extra) -> dict:
    return {
        "payment_clause_location": _node("第三条", CONTRACT),
        "payment_clause_text": _node(FULL, CONTRACT, "第三条"),
        "warranty_period": _node("24个月", CONTRACT),
        **extra,
    }


def _augment(monkeypatch, files, fields, clauses, ocr_text=CLAUSES_TEXT) -> dict:
    monkeypatch.setattr(nodes_mod, "ocr_page", AsyncMock(return_value=ocr_text))
    monkeypatch.setattr(nodes_mod, "_extract_clauses", AsyncMock(return_value=clauses))
    return asyncio.run(nodes_mod.ocr_augment_node({"files": files, "extracted_fields": fields}))


def test_scanned_contract_supplies_the_whole_clause(monkeypatch):
    files = _files()
    fields = _guarded({**_payment(), "warranty_period": _node("二年")}, files)
    out = _augment(monkeypatch, files, fields, _contract_nodes())["extracted_fields"]
    assert out["payment_clause_text"]["value"] == FULL
    assert CONTRACT in out["payment_clause_text"]["src"] and APPROVAL not in out["payment_clause_text"]["src"]
    assert out["warranty_period"]["value"] == "24个月"  # 保留的引述值也以合同为准


def test_text_contract_is_reread_for_quoted_fields_only(monkeypatch):
    files = _files(CLAUSES_TEXT, scanned=False)
    fields = _guarded({**_payment(), "contract_title": _node("虚构项目安装合同", CONTRACT)}, files)
    out = _augment(monkeypatch, files, fields, _contract_nodes(contract_title=_node("安装合同", CONTRACT)))
    assert out["extracted_fields"]["payment_clause_text"]["value"] == FULL
    assert out["extracted_fields"]["contract_title"]["value"] == "虚构项目安装合同"


def test_reread_fills_missing_fields_of_the_same_clause(monkeypatch):
    """审批表只引述争议条款、没写机构：合同附录里的仲裁机构也要补上，否则文书类型会定成民事起诉状。"""
    files = _files(CLAUSES_TEXT, scanned=False)
    given = {
        "dispute_clause_text": _node("争议解决方式按附录一约定"),
        "arbitration_institution": {"value": None, "src": ""},
        "warranty_period": {"value": None, "src": ""},
    }
    clauses = _contract_nodes(
        dispute_clause_location=_node("第五条", CONTRACT),
        dispute_clause_text=_node("争议解决方式按附录一约定", CONTRACT),
        arbitration_institution=_node("虚构仲裁委员会", CONTRACT),
    )
    out = _augment(monkeypatch, files, _guarded(given, files), clauses)["extracted_fields"]
    assert out["arbitration_institution"]["value"] == "虚构仲裁委员会"
    assert out["dispute_clause_location"]["value"] == "第五条"
    assert out["warranty_period"]["value"] is None  # 与引述无关的缺失字段：上传时已读过合同全文，不动


def test_text_contract_without_quotes_is_not_reread(monkeypatch):
    assert _augment(monkeypatch, _files(CLAUSES_TEXT, scanned=False), {}, _contract_nodes()) == {}


def test_unread_contract_leaves_the_clause_to_the_lawyer():
    """合同没读到：引述不写进起诉状，也不按「合同未约定」写利息、定管辖。"""
    quoted = {
        **_payment(),
        "breach_clause_text": _node("每逾期一日按万分之三支付违约金"),
        "breach_interest_rate_text": _node("每日万分之三的标准"),
        "dispute_clause_text": _node("向工程所在地人民法院起诉"),
    }
    files = _files()
    fields = _guarded(quoted, files)
    files[1]["pages"] = [{"page": 1, "text": "第一条　工程概况：虚构小区电梯一台的安装、调试及验收工作。"}]
    mark_breach_absent(fields, files)
    mark_dispute_absent(fields, files)
    apply_derived_fields(fields)
    text = render_complaint(fields)
    assert "依据合同【待补充】（合同原文未读到，请查看合同）约定" in text
    assert QUOTE not in text and "验收合格后15日内支付20%" not in text
    assert fields["interest_rate_basis"]["value"] is None and fields["interest_term"]["value"] is None
    assert not (fields.get("court_district") or {}).get("value")


def test_budget_note_keeps_the_quote():
    fields = _guarded(_payment(), _files())
    nodes_mod._mark_ocr_budget_hit(fields, {"payment"}, False)
    src = fields["payment_clause_text"]["src"]
    assert OCR_BUDGET_HINT in src and QUOTE in src


def test_quoted_breach_clause_is_searched_for():
    assert nodes_mod._ocr_targets({"payment", "breach"}, False, False) == {"payment"}
    assert nodes_mod._ocr_targets({"payment", "breach"}, False, False, breach_quoted=True) == {"payment", "breach"}


@pytest.mark.parametrize("value, kept, remark", [
    ("验收后支付20%（合同扫描件暂未识别，其余付款节点待核实）", "验收后支付20%", "合同扫描件暂未识别"),
    ("验收后支付20%(据审批表引述条款)。", "验收后支付20%。", "据审批表引述条款"),
    ("验收后支付20%（须经付款审批表确认）", "验收后支付20%（须经付款审批表确认）", None),
    ("验收后支付20%（摘自审批表沟通说明）", "验收后支付20%", "摘自审批表"),
    ("验收合格（取得检验合格证）后支付20%（含税）", "验收合格（取得检验合格证）后支付20%（含税）", None),
])
def test_model_remark_moves_from_summary_to_source(value, kept, remark):
    fields = {"payment_clause_summary": _node(value, CONTRACT)}
    apply_rule_guards(fields)
    node = fields["payment_clause_summary"]
    assert node["value"] == kept
    assert (remark in node["src"]) if remark else "归纳时备注" not in node["src"]
