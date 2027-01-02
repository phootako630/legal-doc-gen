# 初次抽取就取自战略合同的条款，主合同写了的改用主合同的，没写的照用战略合同的（#285）。虚构材料。
import asyncio
import copy
from unittest.mock import AsyncMock

import pytest

from app.agent import nodes as nodes_mod
from app.services import file_store

MAIN, STRATEGIC, APPROVAL = "虚构采购合同.pdf", "虚构集团战略合同.pdf", "虚构审批表.pdf"
PAYMENT = ("payment_clause_text", "payment_clause_location", "payment_clause_summary")
DISPUTE = ("dispute_clause_text", "dispute_clause_location", "arbitration_institution")

HEAD = "电梯采购合同\n合同编号：XN0001\n"
SIGN = "\n乙方（盖章）：虚构电梯公司\n签订日期：2024年2月26日"
MAIN_PAYMENT = "第五条 付款方式：到货后甲方支付合同总价的90%，验收后付清。"
MAIN_BREACH = "第七条 违约责任：甲方逾期付款的，按日万分之三支付违约金。"
MAIN_DISPUTE = "第九条 争议解决：向工程所在地人民法院提起诉讼。"
MAIN_WARRANTY = "第十条 质保期12个月，质保金为合同总价的3%。"
MAIN_REFERRAL = "第九条 争议的解决按战略合同执行。"
STRATEGIC_TEXT = (
    "电梯采购战略合同\n第三条 付款方式：签订后支付20%，验收后60日内付清。\n第六条 质保期24个月，质保金为合同总价的5%。\n"
    "第八条 违约责任：甲方逾期付款的，按日万分之一支付违约金。\n第十二条 争议解决：提交虚构仲裁委员会仲裁。"
)


def _nodes(name: str, **values) -> dict:
    return {key: {"value": value, "src": f"《{name}》"} for key, value in values.items()}


S_PAYMENT = _nodes(STRATEGIC, payment_clause_text="签订后支付20%，验收后60日内付清", payment_clause_location="第三条",
                   payment_clause_summary="签订后付20%，验收后60日内付清")
S_BREACH = _nodes(STRATEGIC, breach_clause_text="甲方逾期付款的，按日万分之一支付违约金", breach_interest_rate_text="按日万分之一",
                  breach_interest_clause_location="第八条")
S_DISPUTE = _nodes(STRATEGIC, dispute_clause_text="提交虚构仲裁委员会仲裁", dispute_clause_location="第十二条",
                   arbitration_institution="虚构仲裁委员会")
S_WARRANTY = _nodes(STRATEGIC, warranty_period="24个月", retention_ratio="5%", retention_clause_text="质保金为合同总价的5%")
M_PAYMENT = _nodes(MAIN, payment_clause_text="到货后甲方支付合同总价的90%，验收后付清", payment_clause_location="第五条")
M_BREACH = _nodes(MAIN, breach_clause_text="甲方逾期付款的，按日万分之三支付违约金", breach_interest_rate_text="按日万分之三",
                  breach_interest_clause_location="第七条")
M_DISPUTE = _nodes(MAIN, dispute_clause_text="向工程所在地人民法院提起诉讼", dispute_clause_location="第九条")
M_WARRANTY = _nodes(MAIN, warranty_period="12个月", retention_ratio="3%", retention_clause_text="质保金为合同总价的3%")
REFERRAL = _nodes(MAIN, dispute_clause_text="争议的解决按战略合同执行。", dispute_clause_location="第九条")


def _file(name: str, kind: str, text: str) -> dict:
    return {"filename": name, "identified_type": kind, "is_scanned": False, "text": text, "pages": [{"page": 1, "text": text}]}


def _scan(name: str, kind: str, pages: int) -> dict:
    return {"filename": name, "identified_type": kind, "is_scanned": True, "text": "", "pages": [], "page_count": pages,
            "file_id": file_store.put(name.encode())}


def _analyse(monkeypatch, files: list[dict], initial: dict, *directed: dict, pages: list[object] | None = None):
    """初次抽取返回 initial（签约日期、乙方取自主合同），再按需读取，依次返回 directed；返回（字段, LLM 调用次数, 识别页数）。"""
    signed = _nodes(MAIN, contract_sign_date="2024年2月26日", contract_party_b="虚构电梯公司")
    chat = AsyncMock(side_effect=[copy.deepcopy({**signed, **initial}), *copy.deepcopy(list(directed))])

    async def ocr(_pdf, page):
        text = (pages or [])[page - 1]
        if isinstance(text, Exception):
            raise text
        return text

    ocr_page = AsyncMock(side_effect=ocr)
    monkeypatch.setattr(nodes_mod, "chat", chat)
    monkeypatch.setattr(nodes_mod, "ocr_page", ocr_page)
    state = {"files": files, "checklist": {}}
    state["extracted_fields"] = asyncio.run(nodes_mod.extract_node(state))["extracted_fields"]
    before = copy.deepcopy(state["extracted_fields"])
    state.update(asyncio.run(nodes_mod.ocr_augment_node(state)))
    return state["extracted_fields"], before, chat.await_count, ocr_page.await_count


def _values(fields: dict, keys) -> list:
    return [(fields.get(key) or {}).get("value") for key in keys]


def _files(*clauses: str) -> list[dict]:
    return [_file(MAIN, "合同", HEAD + "\n".join(clauses) + SIGN), _file(STRATEGIC, "战略合同", STRATEGIC_TEXT)]


ALL = {**S_PAYMENT, **S_BREACH, **S_DISPUTE, **S_WARRANTY}


def test_every_clause_the_main_contract_has_comes_from_it(monkeypatch):
    main = {**M_PAYMENT, **M_BREACH, **M_DISPUTE, **M_WARRANTY}
    files = _files(MAIN_PAYMENT, MAIN_BREACH, MAIN_DISPUTE, MAIN_WARRANTY)
    got, _, calls, _ = _analyse(monkeypatch, files, ALL, main)
    assert calls == 2  # 主合同一次读齐，不再读战略合同
    assert _values(got, main) == _values(main, main)
    assert all(MAIN in got[key]["src"] and STRATEGIC not in got[key]["src"] for key in main)
    # 主合同没抽到的归纳、仲裁机构不留战略合同的
    assert _values(got, ("payment_clause_summary", "arbitration_institution")) == [None, None]


def test_clauses_missing_from_the_main_contract_stay_strategic(monkeypatch):
    # 主合同只写了付款；质保期、违约、争议都没写：原值、原出处放回
    got, before, calls, _ = _analyse(monkeypatch, _files(MAIN_PAYMENT, "逾期、保修、争议等事项另行协商。"), ALL, M_PAYMENT)
    assert calls == 2
    assert _values(got, PAYMENT) == ["到货后甲方支付合同总价的90%，验收后付清", "第五条", None]
    for key in (*S_BREACH, *S_DISPUTE, *S_WARRANTY):
        assert (got[key]["value"], got[key]["src"]) == (before[key]["value"], before[key]["src"])
        assert "待核实" not in got[key]["src"] and "未约定" not in got[key]["src"]


@pytest.mark.parametrize("clause, read", [
    ("付款、违约责任按战略合同内相关条款执行。", _nodes(MAIN, payment_clause_text="付款按战略合同内相关条款执行", breach_clause_text="违约责任按战略合同内相关条款执行")),
    ("付款另行协商。乙方逾期交货的，按日万分之五支付违约金。", _nodes(MAIN, breach_clause_text="乙方逾期交货的，按日万分之五支付违约金。")),
    ("付款另行协商。甲方逾期付款的，乙方工期顺延。", _nodes(MAIN, breach_clause_text="甲方逾期付款的，乙方工期顺延。", breach_interest_clause_location="第七条")),
], ids=["只是转引战略合同", "只写了乙方违约责任", "没写甲方要付什么"])
def test_main_clause_without_the_agreement_itself_does_not_count(monkeypatch, clause, read):
    got, _, _, _ = _analyse(monkeypatch, _files(clause), {**S_PAYMENT, **S_BREACH, **M_DISPUTE}, read)
    assert _values(got, {**S_PAYMENT, **S_BREACH}) == _values(ALL, {**S_PAYMENT, **S_BREACH})


def test_main_referral_keeps_both_clause_numbers(monkeypatch):
    got, _, calls, _ = _analyse(monkeypatch, _files(MAIN_REFERRAL), S_DISPUTE, REFERRAL, S_DISPUTE)
    assert calls == 3  # 抽取、主合同、战略合同
    assert _values(got, DISPUTE) == ["提交虚构仲裁委员会仲裁", "第九条及战略合同第十二条", "虚构仲裁委员会"]


def test_main_referral_falls_back_to_the_first_extraction(monkeypatch):
    got, _, _, _ = _analyse(monkeypatch, _files(MAIN_REFERRAL), S_DISPUTE, REFERRAL, {})
    assert _values(got, DISPUTE) == ["提交虚构仲裁委员会仲裁", "第九条及战略合同第十二条", "虚构仲裁委员会"]


def test_same_wording_in_both_contracts_uses_the_main_clause_number(monkeypatch):
    # 两份写得一样，出处写的是战略合同：条款号不同，照样从主合同读
    same = "验收后60日内付清"
    files = [_file(MAIN, "合同", f"{HEAD}第五条 付款：{same}。{SIGN}"), _file(STRATEGIC, "战略合同", f"战略合同\n第三条 付款：{same}。")]
    initial = {**_nodes(STRATEGIC, payment_clause_text=same, payment_clause_location="第三条"), **M_BREACH, **M_DISPUTE}
    got, before, _, _ = _analyse(monkeypatch, files, initial, _nodes(MAIN, payment_clause_text=same, payment_clause_location="第五条"))
    assert before["payment_clause_text"]["source_file"] is None  # 锚定说不清出自哪份
    assert _values(got, PAYMENT[:2]) == [same, "第五条"] and MAIN in got["payment_clause_text"]["src"]


def test_mixed_group_is_not_left_half_and_half(monkeypatch):
    # 违约条款取自主合同、费率取自战略合同：主合同里没读出费率，也不留战略合同的
    initial = {**M_BREACH, "breach_interest_rate_text": S_BREACH["breach_interest_rate_text"]}
    read = {key: M_BREACH[key] for key in ("breach_clause_text", "breach_interest_clause_location")}
    got, _, calls, _ = _analyse(monkeypatch, _files(MAIN_BREACH), {**initial, **M_PAYMENT, **M_DISPUTE}, read)
    assert calls == 2
    assert got["breach_clause_text"]["value"] == M_BREACH["breach_clause_text"]["value"]
    assert got["breach_interest_rate_text"]["value"] is None


@pytest.mark.parametrize("files, initial", [
    (lambda: _files(MAIN_PAYMENT, MAIN_BREACH, MAIN_DISPUTE), {**M_PAYMENT, **M_BREACH, **M_DISPUTE}),
    (lambda: _files(MAIN_PAYMENT, MAIN_BREACH, MAIN_DISPUTE), {**M_PAYMENT, **M_BREACH, **M_DISPUTE, **_nodes(STRATEGIC, warranty_period="24个月")}),
    (lambda: [_file(STRATEGIC, "战略合同", STRATEGIC_TEXT)], {**S_PAYMENT, **S_BREACH, **S_DISPUTE}),
    (lambda: [*_files(MAIN_PAYMENT, MAIN_BREACH, MAIN_DISPUTE), _file("虚构安装合同.pdf", "合同", "电梯安装合同\n付款：验收后付清。")],
     {**S_PAYMENT, **S_BREACH, **S_DISPUTE}),
], ids=["没有取自战略合同的", "主合同没有质保字样", "没有主合同", "几份合同认不准"])
def test_no_extra_reading(monkeypatch, files, initial):
    got, before, calls, _ = _analyse(monkeypatch, files(), initial)
    assert calls == 1 and got == before


def test_clauses_quoted_in_the_approval_keep_their_own_rule(monkeypatch):
    # 费率取自审批表引述、条款原文取自战略合同：这一组按引述的规则处理，不先置缺
    files = [*_files(MAIN_PAYMENT, MAIN_BREACH, MAIN_DISPUTE), _file(APPROVAL, "审批表", "诉讼审批表 沟通说明：违约金按年5%")]
    initial = {**M_PAYMENT, **M_DISPUTE, **S_BREACH, **_nodes(APPROVAL, breach_interest_rate_text="违约金按年5%")}
    got, _, _, _ = _analyse(monkeypatch, files, initial, {})
    assert got["breach_clause_text"]["value"] == S_BREACH["breach_clause_text"]["value"]
    assert got["breach_interest_rate_text"].get("quoted")


# ── 扫描的主合同：本来就排在战略合同前面读，置缺后才会去读它的条款 ──────────────────────────────
def test_scanned_main_contract_wins(monkeypatch):
    files = [_scan(MAIN, "合同", 1), _file(STRATEGIC, "战略合同", STRATEGIC_TEXT)]
    page = HEAD + MAIN_PAYMENT + MAIN_BREACH + MAIN_DISPUTE + SIGN
    signed = _nodes(MAIN, contract_sign_date="2024年2月26日", contract_party_b="虚构电梯公司")
    got, _, calls, pages = _analyse(
        monkeypatch, files, {**S_PAYMENT, **S_BREACH, **S_DISPUTE}, {**signed, **M_PAYMENT, **M_BREACH, **M_DISPUTE}, pages=[page])
    assert (calls, pages) == (2, 1)
    assert _values(got, {**M_PAYMENT, **M_BREACH, **M_DISPUTE}) == _values({**M_PAYMENT, **M_BREACH, **M_DISPUTE}, {**M_PAYMENT, **M_BREACH, **M_DISPUTE})


def test_unread_page_marks_the_strategic_clause_for_review(monkeypatch):
    # 主合同第 2 页识别失败：付款条款读到了用主合同的；违约条款暂用战略合同的，写明原因、标待核实
    files = [_scan(MAIN, "合同", 2), _file(STRATEGIC, "战略合同", STRATEGIC_TEXT)]
    page = HEAD + MAIN_PAYMENT + MAIN_DISPUTE + SIGN
    got, _, _, _ = _analyse(
        monkeypatch, files, {**S_PAYMENT, **S_BREACH, **S_DISPUTE}, {**M_PAYMENT, **M_DISPUTE}, pages=[page, RuntimeError("超时")])
    assert got["payment_clause_text"]["value"] == M_PAYMENT["payment_clause_text"]["value"]
    for key in S_BREACH:
        assert got[key]["value"] == S_BREACH[key]["value"]
        assert f"《{MAIN}》第2页因识别失败没有读到" in got[key]["src"] and got[key]["src"].endswith("待核实）")
    assert "不能确定本案合同" not in got["payment_clause_text"]["src"]


def test_page_limit_marks_the_strategic_clause_for_review(monkeypatch):
    monkeypatch.setattr(nodes_mod, "AGENT_MAX_OCR_PAGES", 1)
    files = [_scan(MAIN, "合同", 3), _file(STRATEGIC, "战略合同", STRATEGIC_TEXT)]
    got, _, _, pages = _analyse(monkeypatch, files, {**S_PAYMENT, **S_BREACH, **S_DISPUTE}, {}, pages=[HEAD + "第一条 供货范围：乘客电梯若干台，型号与规格见附件。"])
    assert pages == 1
    assert got["payment_clause_text"]["value"] == S_PAYMENT["payment_clause_text"]["value"]
    assert "没有全部识别（扫描识别页数已达上限）" in got["payment_clause_text"]["src"] and "待核实" in got["payment_clause_text"]["src"]


def test_main_scan_that_cannot_be_read_still_marks(monkeypatch):
    files = [{**_scan(MAIN, "合同", 3), "file_id": None}, _file(STRATEGIC, "战略合同", STRATEGIC_TEXT)]
    got, _, _, _ = _analyse(monkeypatch, files, _nodes(STRATEGIC, warranty_period="24个月") | S_PAYMENT | S_BREACH | S_DISPUTE)
    for key in ("warranty_period", "payment_clause_text", "dispute_clause_text"):
        assert got[key]["value"] and f"《{MAIN}》没有全部识别" in got[key]["src"]
