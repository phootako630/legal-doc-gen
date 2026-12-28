# 合同条款取自审批表引述（#366）：审批表沟通说明里引述的一条合同条款不当作合同原文，仍从合同里取；合同读不到时留给律师。
# OCR 与 LLM 一律打桩，材料全部虚构。
import asyncio
import copy
from datetime import date
from unittest.mock import AsyncMock

import pytest

from app.agent import nodes as nodes_mod
from app.services import derived_fields, file_store
from app.services.case_contract import case_files
from app.services.clause_absence import mark_breach_absent, mark_dispute_absent
from app.services.clause_source import drop_quoted_clauses, is_quoted
from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import (
    CLAUSE_QUOTED_HINT,
    OCR_BUDGET_HINT,
    apply_derived_fields,
)
from app.services.extraction import apply_rule_guards, enrich_provenance

UNCLEAR = "材料里有多份合同，分不清哪一份是本案合同"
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
    assert "依据合同【待补充】（未取得该条款的合同原文，请查看合同）约定" in text
    assert QUOTE not in text and "验收合格后15日内支付20%" not in text
    assert fields["interest_rate_basis"]["value"] is None and fields["interest_term"]["value"] is None
    assert not (fields.get("court_district") or {}).get("value")


def test_budget_note_keeps_the_quote():
    fields = _guarded({**_payment(), "warranty_period": _node("二年")}, _files())
    nodes_mod._mark_clauses_unread(fields, {"payment"}, True, OCR_BUDGET_HINT)
    src = fields["payment_clause_text"]["src"]
    assert OCR_BUDGET_HINT in src and QUOTE in src
    assert fields["warranty_period"]["value"] == "二年" and OCR_BUDGET_HINT in fields["warranty_period"]["src"]


def test_quoted_breach_clause_is_read_past_the_first_batch(monkeypatch):
    """付款、争议、签章页首批就读到，被引述的违约条款在第 6 页：要接着读到它。"""
    breach = "第九条　甲方逾期付款的，每逾期一日按未付款的万分之三支付违约金"
    head = CLAUSES_TEXT.replace("第四条　甲方逾期付款的，每逾期一日按未付款的万分之三支付违约金。\n", "")
    sign = "甲方（盖章）　乙方（盖章）　签订日期：2024年1月8日"
    pages = {CONTRACT: [head, sign, "附件", "附件", "附件", breach]}
    files = [_file(APPROVAL, "审批表", breach), {**_file(CONTRACT, "合同", scanned=True), "page_count": 6}]
    _, _, _, ocred = _run(monkeypatch, files, {"breach_clause_text": _node(breach)}, {CONTRACT: _contract_nodes()}, pages)
    assert 6 in ocred


def test_quoted_breach_clause_is_searched_for():
    assert nodes_mod._ocr_targets({"payment", "breach"}, False, False) == {"payment"}
    assert nodes_mod._ocr_targets({"payment", "breach"}, False, False, breach_quoted=True) == {"payment", "breach"}


@pytest.mark.parametrize("value, kept, remark", [
    ("验收后支付20%（合同扫描件暂未识别，其余付款节点待核实）", "验收后支付20%", "合同扫描件暂未识别"),
    ("验收后支付20%(据审批表引述条款)。", "验收后支付20%。", "据审批表引述条款"),
    ("验收后支付20%（须经付款审批表确认）", "验收后支付20%（须经付款审批表确认）", None),
    ("验收后支付20%（摘自审批表沟通说明）", "验收后支付20%", "摘自审批表"),
    ("验收合格（取得检验合格证）后支付20%（含税）", "验收合格（取得检验合格证）后支付20%（含税）", None),
    ("验收后支付20%（合同扫描件暂未识别）（据审批表引述）。", "验收后支付20%。", "合同扫描件暂未识别"),
    ("验收后支付20%【合同无法识别】", "验收后支付20%", "合同无法识别"),
    ("验收后支付20%（合同尚未读取）", "验收后支付20%", "合同尚未读取"),
    ("验收后支付20%（引述合同第3.4条）", "验收后支付20%", "引述合同第3.4条"),
    ("验收后支付20%（根据审批表沟通说明）", "验收后支付20%", "根据审批表沟通说明"),
    ("验收后支付20%（依据审批表）", "验收后支付20%", "依据审批表"),
    ("验收后支付20%（合同未识别，请律师确认）", "验收后支付20%", "合同未识别"),
    # 付款条件里的「待核实」「扫描件」「引述」「OCR」不是备注
    *((v, v, None) for v in (
        "支付至95%（工程量待核实后调整）", "支付至95%（以审计单位核定的工程量为准，待核实）",
        "验收后支付20%（凭验收报告扫描件付款）", "支付至95%（工程量引述审计报告）", "支付至95%（工程量引述验收条件）",
        "验收后支付20%（凭OCR设备验收单付款）", "验收后支付20%（据付款审批表支付）",
        "验收后支付20%（未能识别设备编号的除外）",
    )),
])
def test_model_remark_moves_from_summary_to_source(value, kept, remark):
    fields = {"payment_clause_summary": _node(value, CONTRACT)}
    apply_rule_guards(fields, [])
    node = fields["payment_clause_summary"]
    assert node["value"] == kept
    assert (remark in node["src"]) if remark else "归纳时备注" not in node["src"]


# ── 多份主合同：分不清引述的是哪一份 ──────────────────────────────────────────────
SALE = "虚构买卖合同.pdf"
SALE_TEXT = (
    "第五条　付款方式\n５.１ 合同签订后１０日内，甲方支付设备款的３０％。\n５.２ 发货前，甲方支付设备款的７０％。\n"
    "第九条　甲方逾期付款的，每逾期一日按未付款的万分之五支付违约金。\n"
    "第十条　争议：提交虚构仲裁委员会仲裁。质保期为６０个月。（以下无正文）"
)
SALE_NODES = {
    "payment_clause_location": _node("第五条", SALE),
    "payment_clause_text": _node("５.２ 发货前，甲方支付设备款的７０％。", SALE),
    "payment_clause_summary": _node("发货前支付设备款的70%", SALE),
    "dispute_clause_location": _node("第十条", SALE),
    "dispute_clause_text": _node("提交虚构仲裁委员会仲裁", SALE),
    "arbitration_institution": _node("虚构仲裁委员会", SALE),
    "warranty_period": _node("６０个月", SALE),
}


def _run(monkeypatch, files: list[dict], fields: dict, nodes: dict[str, dict], pages: dict[str, list[str]] | None = None):
    """从抽取结果跑到起诉状：nodes 是各文件定向抽取的结果，pages 是扫描件各页文字。返回字段、起诉状、抽取与识别记录。"""
    extracted: list[str] = []
    ocred: list[int] = []

    async def extract(file: dict) -> dict:
        extracted.append(file["filename"])
        text = file["text"]
        # 只给已经读到的页里有的条款，与真实抽取一致
        return {k: dict(n) for k, n in nodes.get(file["filename"], {}).items() if k != "warranty_period" or n["value"] in text}

    async def ocr(pdf: bytes, page: int) -> str:
        ocred.append(page)
        return (pages or {})[pdf.decode().removeprefix("%PDF-")][page - 1]

    monkeypatch.setattr(nodes_mod, "_extract_clauses", extract)
    monkeypatch.setattr(nodes_mod, "ocr_page", ocr)
    state = {"files": files}
    state |= asyncio.run(nodes_mod.case_contract_node(state))
    state["extracted_fields"] = _guarded(copy.deepcopy(fields), case_files(state["files"]))
    state |= asyncio.run(nodes_mod.ocr_augment_node(state))
    out = state["extracted_fields"]
    mark_dispute_absent(out, case_files(state["files"]))
    apply_derived_fields(out)
    return out, render_complaint(out), extracted, ocred


def _two_contracts(install_scanned: bool, sale_scanned: bool, sale_first: bool, approval: str = APPROVAL_TEXT) -> list[dict]:
    install = _file(CONTRACT, "合同", "" if install_scanned else CLAUSES_TEXT, install_scanned)
    sale = _file(SALE, "合同", "" if sale_scanned else SALE_TEXT, sale_scanned)
    return [_file(APPROVAL, "审批表", approval), *([sale, install] if sale_first else [install, sale])]


@pytest.mark.parametrize("layout", [(True, False, False), (False, False, True), (True, True, True)],
                         ids=["安装扫描加买卖文字版", "两份文字版", "两份扫描件"])
def test_two_contracts_leave_quoted_payment_to_the_lawyer(monkeypatch, layout):
    fields = {**_payment(), "payment_clause_location": {"value": None, "src": ""}, "warranty_period": _node("二年")}
    out, text, _, _ = _run(
        monkeypatch, _two_contracts(*layout), fields, {CONTRACT: _contract_nodes(), SALE: SALE_NODES},
        {CONTRACT: [CLAUSES_TEXT], SALE: [SALE_TEXT]},
    )
    assert all(out[k]["value"] is None for k in _payment())
    assert "多份合同" in out["payment_clause_text"]["src"] and QUOTE in out["payment_clause_text"]["src"]
    # 有扫描合同的，两份的编号都认不出来（审批表没写），写明分不清哪份是本案合同（#369）
    why = UNCLEAR if layout[0] else "未取得该条款的合同原文"
    assert "设备款" not in text and f"依据合同【待补充】（{why}" in text
    assert out["warranty_period"]["value"] == "二年" and "待核实" in out["warranty_period"]["src"]


def test_two_contracts_leave_quoted_dispute_to_the_lawyer(monkeypatch):
    given = {"dispute_clause_text": _node("向工程所在地人民法院起诉"), "arbitration_institution": {"value": None, "src": ""}}
    files = _two_contracts(False, False, True, "诉讼审批表　沟通说明：合同约定向工程所在地人民法院起诉")
    files[2]["text"] = files[2]["pages"][0]["text"] = "第五条　争议：协商解决。"
    out, text, _, _ = _run(monkeypatch, files, given, {CONTRACT: {}, SALE: SALE_NODES})
    assert out["dispute_clause_text"]["value"] is None and "多份合同" in out["dispute_clause_text"]["src"]
    assert out["arbitration_institution"]["value"] is None and "仲裁委员会" not in text


def test_two_contracts_do_not_fill_the_strategic_reference(monkeypatch):
    """另一份合同写着争议按战略合同执行：认不准本案合同时不去读，转引句不补进取自引述的争议条款。"""
    files = _two_contracts(True, True, True, "诉讼审批表　沟通说明：合同约定向工程所在地人民法院起诉")
    sale = "第二条　本合同争议按战略合同执行。（以下无正文）"
    out, _, _, ocred = _run(
        monkeypatch, files, {"dispute_clause_text": _node("向工程所在地人民法院起诉")}, {}, {SALE: [sale], CONTRACT: [_BLANK]}
    )
    assert not ocred and out["dispute_clause_text"]["value"] is None and "多份合同" in out["dispute_clause_text"]["src"]


@pytest.mark.parametrize("key, value", [("dispute_clause_location", "第八条"), ("breach_interest_clause_location", "第七条")])
def test_quoted_location_alone_is_not_taken_as_not_agreed(monkeypatch, key, value):
    """审批表只引述了条款位置：两份合同都读完也不能按「合同未约定」定管辖、写利息。"""
    files = _two_contracts(False, False, False, f"诉讼审批表　沟通说明：见合同{value}")
    out, _, _, _ = _run(monkeypatch, files, {key: _node(value)}, {})
    leader = "dispute_clause_text" if key.startswith("dispute") else "breach_clause_text"
    assert out[leader]["value"] is None and "多份合同" in out[leader]["src"]
    assert ("未见" not in out[leader]["src"]) if key.startswith("dispute") else out["interest_rate_basis"]["value"] is None


def test_quoted_location_keeps_the_strategic_reference():
    fields = {
        "dispute_clause_text": {"value": None, "src": "主合同约定按战略合同执行", "strategic_ref": True},
        "dispute_clause_location": _node("第3.4条"),
    }
    drop_quoted_clauses(fields, _files())
    assert fields["dispute_clause_text"]["strategic_ref"] and not is_quoted(fields["dispute_clause_text"])


# 前五页（一批）里有违约、争议条款和签章页，付款条款、质保期在第六页
_BLANK = "附件　技术规格表，设备主要参数及土建要求，本页仅列参数表格。"
_FIRST = "第四条　甲方逾期付款的，每逾期一日按未付款的万分之三支付违约金。第五条　争议：向工程所在地人民法院起诉。\n（以下无正文）甲方（盖章）　乙方（盖章）　签订日期：2024年1月8日"
_PAGES = [_FIRST, *[_BLANK] * 4, f"第三条　付款方式\n３.４ {QUOTE}。\n第六条　质保期为２４个月。", *[_BLANK] * 4]
_REST = {
    "breach_clause_text": _node("甲方逾期付款的，每逾期一日按未付款的万分之三支付违约金", CONTRACT),
    "breach_interest_rate_text": _node("每日万分之三的标准", CONTRACT),
    "dispute_clause_text": _node("向工程所在地人民法院起诉", CONTRACT),
    "dispute_clause_location": _node("第五条", CONTRACT),
    "contract_sign_date": _node("2024年1月8日", CONTRACT),
    "contract_party_b": _node("虚构电梯有限公司", CONTRACT),
}
_RETENTION_DEBT = {"unpaid_amount": _node("10000"), "retention_unpaid_amount": _node("10000")}


def _long_scan(name: str) -> dict:
    return {**_file(name, "合同", scanned=True), "page_count": len(_PAGES)}


def test_two_contracts_without_a_number_to_check_are_not_ocred(monkeypatch):
    """审批表没写合同编号：识别哪一份的开头几页都没有可对照的，一页也不识别。"""
    files = [_file(APPROVAL, "审批表", APPROVAL_TEXT), _long_scan(SALE), _long_scan(CONTRACT)]
    fields = {**_payment(), **_RETENTION_DEBT, "warranty_period": _node("二年")}
    _, _, extracted, ocred = _run(monkeypatch, files, fields, {SALE: _REST}, {SALE: _PAGES, CONTRACT: _PAGES})
    assert extracted == [] and ocred == []


def test_two_contracts_without_quotes_are_not_filled_from_the_scan(monkeypatch):
    out, _, _, _ = _run(
        monkeypatch, _two_contracts(True, False, False), {}, {CONTRACT: _contract_nodes(), SALE: SALE_NODES},
        {CONTRACT: [CLAUSES_TEXT]},
    )
    assert out["payment_clause_text"]["value"] is None and UNCLEAR in out["payment_clause_text"]["src"]


# ── 其余条款齐全、只有个别字段取自引述 ────────────────────────────────────────────
TEXT = (
    "第三条　付款方式\n３.１ 合同签订后１５日内，甲方支付合同总价的７５％。\n３.４ 验收合格后１５日内，甲方支付合同总价的２０％。\n"
    "３.５ 质保期满后１４日内支付合同总价的５％。\n第四条　甲方逾期付款的，每逾期一日按未付款的万分之三支付违约金。\n"
    "第五条　争议：向工程所在地人民法院起诉。\n第六条　"
)
_COMPLETE = {
    **_REST,
    "payment_clause_location": _node("第三条", CONTRACT),
    "payment_clause_text": _node(TEXT.split("\n", 1)[1].split("\n第四条")[0], CONTRACT),
    "retention_ratio": _node("5%", CONTRACT),
}
_AMOUNTS = {
    "total_amount": _node("200000"), "paid_amount": _node("150000"), "unpaid_amount": _node("50000"),
    "retention_unpaid_amount": _node("10000"), "acceptance_latest_date": _node("2024年10月10日"),
}


def _text_files(clause: str, approval: str = "诉讼审批表　沟通说明：质保期一年") -> list[dict]:
    strategic = _file(STRATEGIC, "战略合同", "战略合作协议　质保期为３６个月。")
    return [_file(APPROVAL, "审批表", approval), _file(CONTRACT, "合同", f"{TEXT}{clause}\n签订日期：2024年1月8日"), strategic]


def test_quoted_warranty_alone_rereads_the_text_contract(monkeypatch):
    """合同写 60 个月、审批表引述一年：只诉已到期部分（确认单（六）第 1 题）。"""
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 6, 1))
    fields = {**_COMPLETE, **_AMOUNTS, "warranty_period": _node("一年")}
    out, text, extracted, _ = _run(
        monkeypatch, _text_files("质保期为60个月。"), fields, {CONTRACT: {"warranty_period": _node("60个月", CONTRACT)}}
    )
    assert extracted == [CONTRACT]
    assert out["warranty_period"]["value"] == "60个月" and out["claim_amount"]["value"] == "40000"
    assert "质保期已经届满" not in text


@pytest.mark.parametrize("amounts", [_AMOUNTS, {**_AMOUNTS, **_RETENTION_DEBT}], ids=["欠款大于质保金", "欠款就是质保金"])
def test_quoted_warranty_stays_when_the_contract_has_none(monkeypatch, amounts):
    strategic = {STRATEGIC: {"warranty_period": _node("３６个月", STRATEGIC)}}
    # 违约金按每日固定金额计：欠款就是质保金时要用质保期推算起算日，也不为它去读战略合同
    daily = {k: _node("每逾期一日支付违约金100元", CONTRACT) for k in ("breach_clause_text", "breach_interest_rate_text")}
    fields = {**_COMPLETE, **daily, **amounts, "warranty_period": _node("一年")}
    files = _text_files("每逾期一日支付违约金100元。")
    out, _, extracted, _ = _run(monkeypatch, files, fields, strategic)
    assert extracted == [CONTRACT]
    assert out["warranty_period"]["value"] == "一年" and "待核实" in out["warranty_period"]["src"]


def test_complete_text_contract_without_quotes_is_not_reread(monkeypatch):
    fields = {**_COMPLETE, **_AMOUNTS, "warranty_period": _node("60个月", CONTRACT)}
    assert _run(monkeypatch, _text_files("质保期为60个月。"), fields, {})[2] == []


@pytest.mark.parametrize("key, quoted, stated, clause", [
    ("breach_interest_rate_text", "每日千分之五的标准", "每日万分之三的标准", {}),
    ("arbitration_institution", "虚构仲裁委员会", "另一虚构仲裁委员会",
     {"dispute_clause_text": _node("提交约定的仲裁机构仲裁", CONTRACT)}),
])
def test_quoted_rate_or_institution_yields_to_the_contract(monkeypatch, key, quoted, stated, clause):
    """条款原文取自合同，利率 / 仲裁机构取自审批表：保留、标待核实，合同里读到就换。"""
    files = _text_files("提交约定的仲裁机构仲裁。", f"诉讼审批表　沟通说明：{quoted}")
    fields = {**_COMPLETE, **clause, key: _node(quoted)}
    out, *_ = _run(monkeypatch, copy.deepcopy(files), fields, {CONTRACT: {}})
    assert out[key]["value"] == quoted and "待核实" in out[key]["src"]
    out, *_ = _run(monkeypatch, files, fields, {CONTRACT: {key: _node(stated, CONTRACT)}})
    assert out[key]["value"] == stated and CONTRACT in out[key]["src"]


@pytest.mark.parametrize("unpaid, pages, period", [("10000", 10, "２４个月"), ("50000", 5, "二年")])
def test_quoted_warranty_is_searched_only_when_the_debt_is_retention(monkeypatch, unpaid, pages, period):
    """欠款就是质保金时起算日要用质保期推算，接着读到后面的页；其他情形不为它多识别页。"""
    files = [_file(APPROVAL, "审批表", APPROVAL_TEXT), _long_scan(CONTRACT)]
    fields = {**_RETENTION_DEBT, "unpaid_amount": _node(unpaid), "warranty_period": _node("二年")}
    text = [_FIRST + f"第三条　付款方式：{QUOTE}。", *_PAGES[1:]]
    nodes = {CONTRACT: {**_contract_nodes(), **_REST, "warranty_period": _node("２４个月", CONTRACT)}}
    del nodes[CONTRACT]["breach_clause_text"], nodes[CONTRACT]["breach_interest_rate_text"]
    out, _, _, ocred = _run(monkeypatch, files, fields, nodes, {CONTRACT: text})
    assert len(ocred) == pages and out["warranty_period"]["value"] == period


@pytest.mark.parametrize("read, stated", [(True, "100000"), (False, None)])
def test_original_total_is_not_taken_from_approval(monkeypatch, read, stated):
    """有补充协议：原合同总价只取合同正文，没读到留空（确认单（五）第 8 题）。"""
    files = _text_files("合同总价为100000元。", "诉讼审批表　合同总额120000")
    fields = {
        **_COMPLETE, "total_amount": _node("120000"), "contract_total_in_contract": _node("120000"),
        "supplement_agreement": _node("虚构补充协议.pdf"),
    }
    nodes = {CONTRACT: {"contract_total_in_contract": _node("100000", CONTRACT)} if read else {}}
    out, _, _, _ = _run(monkeypatch, files, fields, nodes)
    assert out["contract_total_stated"]["value"] == stated


def test_sign_place_in_contract_replaces_the_approval_one(monkeypatch):
    approval, stamped = "河北省保定市莲池区", "江苏省南京市玄武区"
    files = _text_files(f"向合同签订地人民法院起诉。合同签订地：{stamped}", f"诉讼审批表　合同签订地：{approval}")
    fields = {
        **_COMPLETE, "dispute_clause_text": _node("向合同签订地人民法院起诉", CONTRACT),
        "contract_sign_place": _node(approval), "contract_sign_place_cover": _node(approval),
    }
    nodes = {CONTRACT: {k: _node(stamped, CONTRACT) for k in ("contract_sign_place", "contract_sign_place_cover")}}
    out, _, _, _ = _run(monkeypatch, files, fields, nodes)
    assert out["court_district"]["value"] == "南京市玄武区"


def test_sibling_taken_from_the_contract_keeps_its_own_source():
    """争议条款取自引述、仲裁机构取自合同：机构照旧一并清空，出处写原来的合同，不写成审批表引述。"""
    files = _text_files("仲裁机构：虚构仲裁委员会。", "诉讼审批表　沟通说明：争议解决方式按附录一处理")
    fields = _guarded({
        "dispute_clause_text": _node("争议解决方式按附录一处理"),
        "arbitration_institution": _node("虚构仲裁委员会", CONTRACT),
    }, files)
    node = fields["arbitration_institution"]
    assert node["value"] is None and is_quoted(node)
    assert f"清空前的来源：《{CONTRACT}》" in node["src"] and "引述：「虚构仲裁委员会」" not in node["src"]


@pytest.mark.parametrize("quoted, hinted", [
    ("提交虚构仲裁委员会仲裁", True), ("「争议解决」提交虚构仲裁委员会仲裁", True), ("向工程所在地人民法院起诉", False),
])
def test_document_kind_mentions_quoted_arbitration(quoted, hinted):
    fields = _guarded({"dispute_clause_text": _node(quoted)}, _files())
    apply_derived_fields(fields)
    kind = fields["document_kind"]
    assert kind["value"] == "民事起诉状" and ("可能应为仲裁申请书" in kind["src"]) is hinted


@pytest.mark.parametrize("fields, contract", [
    ({"dispute_clause_location": _node("第十条"), "arbitration_institution": _node("虚构仲裁委员会")}, "第一条　工程概况"),
    ({"dispute_clause_text": _node("按附录一处理"), "arbitration_institution": _node("虚构仲裁委员会", CONTRACT)},
     "仲裁机构：虚构仲裁委员会"),
])
def test_document_kind_mentions_the_cleared_institution(fields, contract):
    fields = _guarded(fields, _files(contract, scanned=False))
    apply_derived_fields(fields)
    assert "可能应为仲裁申请书" in fields["document_kind"]["src"]


# ── 取自引述的条款不用战略合同代替 ────────────────────────────────────────────────
STRATEGIC = "虚构战略合同.pdf"
STRATEGIC_TEXT = (
    "战略合作协议\n第八条　到货后支付合同总价的100%。\n第九条　甲方逾期付款的，每逾期一日按万分之五支付违约金。\n"
    "第十条　争议：提交虚构仲裁委员会仲裁。"
)
STRATEGIC_NODES = {
    "payment_clause_location": _node("第八条", STRATEGIC),
    "payment_clause_text": _node("到货后支付合同总价的100%", STRATEGIC),
    "breach_interest_clause_location": _node("第九条", STRATEGIC),
    "breach_clause_text": _node("甲方逾期付款的，每逾期一日按万分之五支付违约金", STRATEGIC),
    "breach_interest_rate_text": _node("每日万分之五的标准", STRATEGIC),
    "dispute_clause_location": _node("第十条", STRATEGIC),
    "dispute_clause_text": _node("提交虚构仲裁委员会仲裁", STRATEGIC),
    "arbitration_institution": _node("虚构仲裁委员会", STRATEGIC),
}
_QUOTED_BREACH = {
    "breach_clause_text": _node("逾期每日万分之三支付违约金"), "breach_interest_rate_text": _node("每日万分之三的标准"),
}
_QUOTED_DISPUTE = {"dispute_clause_text": _node("向工程所在地人民法院起诉")}
_QUOTING = f"诉讼审批表　沟通说明：合同3.4条：“{QUOTE}。”逾期每日万分之三支付违约金，向工程所在地人民法院起诉"
_SIGNED = {k: _REST[k] for k in ("contract_sign_date", "contract_party_b")}
_BY_STRATEGIC = "第二条　本合同争议按战略合同执行。（以下无正文）签订日期：2024年1月8日"


def _with_strategic(contract_text: str = "", scanned: bool = True) -> list[dict]:
    return [
        _file(APPROVAL, "审批表", _QUOTING), _file(CONTRACT, "合同", contract_text, scanned),
        _file(STRATEGIC, "战略合同", STRATEGIC_TEXT),
    ]


def test_unread_contract_is_not_replaced_by_the_strategic_one(monkeypatch):
    fields = {**_payment(), **_QUOTED_BREACH, **_QUOTED_DISPUTE}
    out, text, extracted, _ = _run(
        monkeypatch, _with_strategic(), fields, {STRATEGIC: STRATEGIC_NODES}, {CONTRACT: [""]}
    )
    assert STRATEGIC not in extracted and all(out[k]["value"] is None for k in fields)
    assert QUOTE in out["payment_clause_text"]["src"]
    assert out["document_kind"]["value"] == "民事起诉状" and "到货后" not in text


def test_text_contract_without_the_clause_is_not_replaced_by_the_strategic_one(monkeypatch):
    files = _with_strategic(f"{TEXT}\n签订日期：2024年1月8日", scanned=False)
    out, _, extracted, _ = _run(monkeypatch, files, {**_COMPLETE, **_payment()}, {STRATEGIC: STRATEGIC_NODES})
    assert extracted == [CONTRACT] and out["payment_clause_text"]["value"] is None


def test_scanned_strategic_contract_is_not_ocred_for_quoted_clauses(monkeypatch):
    files = [*_with_strategic()[:2], _file(STRATEGIC, "战略合同", scanned=True)]
    nodes = {CONTRACT: {**_contract_nodes(), **_SIGNED, "dispute_clause_text": _REST["dispute_clause_text"]}}
    fields = {**_payment(), **_QUOTED_BREACH, **_QUOTED_DISPUTE}
    pages = {CONTRACT: [CLAUSES_TEXT], STRATEGIC: [STRATEGIC_TEXT]}
    out, _, extracted, ocred = _run(monkeypatch, files, fields, nodes, pages)
    assert extracted == [CONTRACT] and len(ocred) == 1
    assert out["payment_clause_text"]["value"] == FULL and out["breach_interest_rate_text"]["value"] is None


def test_location_missing_after_reread_is_not_the_strategic_one(monkeypatch):
    """主合同补上了付款原文、没给位置；战略合同因争议条款缺失被读到，付款位置也不能写成它的条号。"""
    nodes = {
        CONTRACT: {
            **_SIGNED, "payment_clause_text": _node(FULL, CONTRACT),
            "payment_clause_summary": _node("验收合格后15日内支付20%", CONTRACT),
        },
        STRATEGIC: STRATEGIC_NODES,
    }
    fields = {**_payment(), "payment_clause_location": {"value": None, "src": ""}}  # 审批表也没写条号
    out, _, extracted, _ = _run(monkeypatch, _with_strategic(), fields, nodes, {CONTRACT: [CLAUSES_TEXT]})
    assert STRATEGIC in extracted and out["dispute_clause_text"]["value"] == "提交虚构仲裁委员会仲裁"
    assert out["payment_clause_text"]["value"] == FULL and out["payment_clause_location"]["value"] is None


def test_dispute_referring_to_the_strategic_contract_is_still_read_there(monkeypatch):
    """付款、争议都取自引述，主合同只写争议按战略合同执行：争议取战略合同、写两处条号，付款留空。"""
    fields = {**_payment(), **_QUOTED_DISPUTE}
    nodes = {CONTRACT: _SIGNED, STRATEGIC: STRATEGIC_NODES}
    out, _, _, _ = _run(monkeypatch, _with_strategic(), fields, nodes, {CONTRACT: [_BY_STRATEGIC]})
    assert out["dispute_clause_location"]["value"] == "第二条及战略合同第十条"
    assert out["arbitration_institution"]["value"] == "虚构仲裁委员会"
    assert out["payment_clause_text"]["value"] is None and out["payment_clause_location"]["value"] is None


def test_dispute_stays_released_for_the_strategic_supplement(monkeypatch):
    """战略合同原文填入争议条款后，仲裁机构仍可从随后读到的补充协议补上。"""
    supplement = "虚构战略合同补充协议.pdf"
    files = [*_with_strategic(), _file(supplement, "战略合同", "战略合作协议补充协议　仲裁机构：虚构仲裁委员会。")]
    original = {"dispute_clause_text": _node("提交虚构仲裁委员会仲裁", STRATEGIC)}
    nodes = {
        CONTRACT: _SIGNED, STRATEGIC: original,
        supplement: {"arbitration_institution": _node("虚构仲裁委员会", supplement)},
    }
    out, _, _, _ = _run(monkeypatch, files, _QUOTED_DISPUTE, nodes, {CONTRACT: [_BY_STRATEGIC]})
    assert out["arbitration_institution"]["value"] == "虚构仲裁委员会"


def test_without_quotes_the_strategic_contract_still_fills_missing_clauses(monkeypatch):
    nodes = {CONTRACT: {**_SIGNED, "dispute_clause_text": _REST["dispute_clause_text"]}, STRATEGIC: STRATEGIC_NODES}
    out, _, _, _ = _run(monkeypatch, _with_strategic(), {}, nodes, {CONTRACT: [_FIRST]})
    assert out["payment_clause_location"]["value"] == "第八条"
    assert out["breach_interest_rate_text"]["value"] == "每日万分之五的标准"


# ── 另有类型不明的材料 ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("scanned", [True, False], ids=["扫描件", "文字版"])
def test_unknown_material_marks_reread_clauses_for_review(monkeypatch, scanned):
    """安装合同没认出类型、另有一份买卖合同：取到的条款都标待核实，写明是哪份材料类型不明。"""
    unknown = _file("001.pdf", "未知", "" if scanned else CLAUSES_TEXT, scanned)
    files = [_file(APPROVAL, "审批表", _QUOTING), unknown, _file(SALE, "合同", SALE_TEXT)]
    out, text, _, _ = _run(monkeypatch, files, {**_payment(), **_QUOTED_DISPUTE}, {SALE: SALE_NODES})
    for key in ("payment_clause_text", "dispute_clause_location", "dispute_clause_text"):
        assert "类型不明的材料《001.pdf》" in out[key]["src"] and "待核实" in out[key]["src"]
    assert "依据合同⚠️ 待核实：第" in text
    assert "依据案涉合同⚠️ 待核实：第十条约定，⚠️ 待核实：提交虚构仲裁委员会仲裁" in text


@pytest.mark.parametrize("name, marked", [("虚构催款函.pdf", True), ("虚构企查查截图.pdf", False)])
def test_ordinary_unknown_material_does_not_stop_the_reread(monkeypatch, name, marked):
    files = [*_files(CLAUSES_TEXT, scanned=False), _file(name, "未知", scanned=True)]
    out, _, _, _ = _run(monkeypatch, files, _payment(), {CONTRACT: _contract_nodes()})
    node = out["payment_clause_text"]
    assert node["value"] == FULL and ("类型不明" in node["src"]) is marked


# 移交句、支付至比例按条款内容写出：条款待核实的，派生句也标待核实
_SETTLED = "电梯移交物业并办理结算后，甲方支付合同总价的１００％。"


@pytest.mark.parametrize("unknown", [True, False])
def test_handover_sentence_carries_the_unknown_material_note(monkeypatch, unknown):
    files = [_file(APPROVAL, "审批表", APPROVAL_TEXT), _file(SALE, "合同", _SETTLED)]
    files += [_file("001.pdf", "未知", scanned=True)] if unknown else []
    fields = {**_payment(), "handover_clause_text": _node("移交甲方")}
    clauses = {"payment_clause_text": _node(_SETTLED, SALE), "handover_clause_text": _node("电梯移交物业", SALE)}
    out, text, _, _ = _run(monkeypatch, files, fields, {SALE: clauses})
    assert out["handover_text"]["value"] == "已全部移交物业并办理结算"
    assert ("案涉电梯⚠️ 待核实：已全部移交物业并办理结算" in text) is unknown


def test_handover_sentence_carries_the_quote_note(monkeypatch):
    approval = _file(APPROVAL, "审批表", "沟通说明：电梯移交甲方指定的物业公司")
    files = [approval, _file(CONTRACT, "合同", CLAUSES_TEXT)]
    fields = {**_contract_nodes(), "handover_clause_text": _node("移交甲方指定的物业公司")}
    _, text, _, _ = _run(monkeypatch, files, fields, {CONTRACT: _contract_nodes()})
    assert "案涉电梯⚠️ 待核实：已全部移交物业" in text


def test_scanned_clause_alone_does_not_mark_the_handover_sentence(monkeypatch):
    _, text, _, _ = _run(monkeypatch, _files(), {}, {CONTRACT: _contract_nodes()}, {CONTRACT: [CLAUSES_TEXT]})
    assert "案涉电梯已全部移交被告" in text


@pytest.mark.parametrize("unknown", [True, False])
def test_no_retention_read_from_a_doubtful_contract_marks_the_ratio(monkeypatch, unknown):
    files = [_file(APPROVAL, "审批表", "沟通说明：质保金５％"), _file(SALE, "合同", "货到付款。质保金：无")]
    files += [_file("001.pdf", "未知", scanned=True)] if unknown else []
    out, _, _, _ = _run(monkeypatch, files, {"retention_ratio": _node("5%")}, {SALE: {"retention_ratio": _node("无", SALE)}})
    ratio = out["payable_ratio"]
    assert ratio["value"] == "100%" and ("待核实" in ratio["src"]) is unknown


def test_unknown_material_note_skips_fields_still_quoted(monkeypatch):
    files = [*_text_files("第三条　付款方式"), _file("001.pdf", "未知", scanned=True)]
    out, _, _, _ = _run(monkeypatch, files, {"warranty_period": _node("一年")}, {CONTRACT: {}})
    assert is_quoted(out["warranty_period"]) and "类型不明" not in out["warranty_period"]["src"]


def test_unknown_material_marks_everything_read_from_the_scan(monkeypatch):
    """没有引述时从扫描合同补到的字段同样提醒（#369 评论）；没有类型不明的材料时不提醒。"""
    files = [*_files(), _file("虚构催款函.pdf", "未知", scanned=True)]
    out, _, _, _ = _run(monkeypatch, files, {}, {CONTRACT: _contract_nodes()}, {CONTRACT: [CLAUSES_TEXT]})
    assert out["payment_clause_text"]["value"] == FULL and "类型不明" in out["payment_clause_text"]["src"]
    alone, _, _, _ = _run(monkeypatch, _files(), {}, {CONTRACT: _contract_nodes()}, {CONTRACT: [CLAUSES_TEXT]})
    assert "类型不明" not in alone["payment_clause_text"]["src"]


# ── 从合并文件拆出的材料：文件名沿用整案的名字，按类型认是不是引述，不看文件名 ────────────────────────
@pytest.mark.parametrize("merged", ["虚构项目审批表、合同、检验报告", "案件材料", "虚构项目｜案件材料"])
@pytest.mark.parametrize("typed", [True, False])
@pytest.mark.parametrize("quote", [QUOTE, "验收合格后甲方给付二成"])  # 后一种在原文里找不到，按出处写的文件判断
def test_split_pieces_are_judged_by_type(merged, typed, quote):
    files = [_file(f"{merged}(原1页).pdf", "审批表", APPROVAL_TEXT), _file(f"{merged}(原2-3页).pdf", "合同", CLAUSES_TEXT)]
    for f in files:
        f["origin"] = {"filename": f"{merged}.pdf", "pages": [1]}
    for f, quoted in zip(files, (True, False)):
        cited = f["filename"] + (f"｜{f['identified_type']}" if typed else "")
        fields = {k: {**n, "value": quote} if k == "payment_clause_text" else n for k, n in _payment(cited).items()}
        fields = _guarded(fields, files)
        assert [is_quoted(n) for n in fields.values()] == [quoted] * 3
        assert (fields["payment_clause_text"]["value"] is None) is quoted
