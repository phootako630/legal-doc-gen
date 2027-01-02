# 初次抽取就取自战略合同的条款，主合同写了的改用主合同的，没写的照用战略合同的（#285）。虚构材料。
import asyncio
import copy
from unittest.mock import AsyncMock

import pytest

from app.agent import nodes as nodes_mod
from app.services import file_store
from app.services.derived_fields import apply_derived_fields
from app.services.extraction import mark_strategic_supplement
from app.services.validators import run_all_checks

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
    (lambda: [_file(STRATEGIC, "战略合同", STRATEGIC_TEXT)], {**S_PAYMENT, **S_BREACH, **S_DISPUTE}),
], ids=["没有取自战略合同的", "没有主合同"])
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


@pytest.mark.parametrize("clause, initial, read", [
    ("第九条 协商不成的，向甲方所在地起诉。", S_DISPUTE,
     _nodes(MAIN, dispute_clause_text="协商不成的，向甲方所在地起诉", dispute_clause_location="第九条")),
    ("第五条 验收合格后付清全部余款。", S_PAYMENT,
     _nodes(MAIN, payment_clause_text="验收合格后付清全部余款", payment_clause_location="第五条")),
    ("第七条 甲方延期付款的，每日按欠款的万分之三计息。", S_BREACH,
     _nodes(MAIN, breach_clause_text="甲方延期付款的，每日按欠款的万分之三计息", breach_interest_rate_text="每日按欠款的万分之三")),
], ids=["争议", "付款", "违约"])
def test_main_clause_without_the_usual_words_is_still_read(monkeypatch, clause, initial, read):
    got, _, calls, _ = _analyse(monkeypatch, _files(clause), {**M_PAYMENT, **M_BREACH, **M_DISPUTE, **initial}, read)
    assert calls == 2
    assert _values(got, read) == _values(read, read)
    assert not any(STRATEGIC in str(got[key]["src"]) for key in initial if got[key]["value"])


def test_clause_only_in_the_strategic_contract_costs_one_more_reading(monkeypatch):
    initial = {**M_PAYMENT, **M_BREACH, **M_DISPUTE, **_nodes(STRATEGIC, warranty_period="24个月")}
    got, before, calls, _ = _analyse(monkeypatch, _files(MAIN_PAYMENT, MAIN_BREACH, MAIN_DISPUTE), initial, {})
    assert calls == 2
    assert got["warranty_period"]["value"] == "24个月" and got["warranty_period"]["src"] == before["warranty_period"]["src"]


# ── 主合同这一条提到了战略合同：写了自己的约定，还是只是转引 ──────────────────────────────────
RATE = "甲方逾期付款的，按{}向乙方支付利息，其他违约责任按战略合同执行"


@pytest.mark.parametrize("initial, text", [
    (S_BREACH, RATE.format("同期银行贷款利率")),
    (S_BREACH, RATE.format("LPR")),
    (S_BREACH, "甲方逾期付款的，应支付违约金，其他违约责任按战略合同执行"),
    (S_PAYMENT, "设备验收合格后甲方一次性支付全部合同价款，其他付款事项按战略合同执行"),
    (S_PAYMENT, "设备验收合格后甲方支付全部余款，其他付款事项按战略合同执行"),
])
def test_own_terms_beside_a_referral_come_from_the_main_contract(monkeypatch, initial, text):
    key = next(iter(initial))
    got, _, _, _ = _analyse(monkeypatch, _files(text), {**M_PAYMENT, **M_BREACH, **M_DISPUTE, **initial}, _nodes(MAIN, **{key: text}))
    assert got[key]["value"] == text and MAIN in got[key]["src"]
    assert _values(got, list(initial)[1:]) == [None] * (len(initial) - 1)


@pytest.mark.parametrize("initial, text", [
    (S_PAYMENT, "付款按双方2023年5月签订的《战略合作协议》执行"),
    (S_PAYMENT, "付款、违约等其他事项按战略合同执行"),
    (S_PAYMENT, "第五条 付款方式：按战略合同执行"),
    (S_PAYMENT, "付款按战略合同执行，其中到货后15日内支付60%"),
    (S_PAYMENT, "到货后甲方按战略合同约定支付合同总价的90%"),
    (S_PAYMENT, "本合同的供货范围、货款结算和支付、违约责任、争议的解决与其他约定按“战略合同”内相关条款执行，其中："),
    (S_BREACH, "甲方逾期付款的按战略合同约定以日万分之三支付违约金"),
    (S_BREACH, "甲方逾期付款的，按战略合同第八条承担违约责任"),
    (S_BREACH, "甲方逾期付款超过30日的，按战略合同约定支付违约金"),
    (S_BREACH, "甲方未在验收后7日内付款的，违约金标准按战略合同执行"),
    (S_BREACH, "违约金按战略合同约定执行，但不超过合同总价的5%"),
    (S_BREACH, "逾期付款累计达合同总价5%的，按战略合同约定支付违约金"),
])
@pytest.mark.parametrize("first", ["战略合同", "主合同"])
def test_clause_naming_the_strategic_contract_is_left_to_the_lawyer(monkeypatch, initial, text, first):
    # 不判断哪份优先：初次取自战略合同的放回原值，初次取自主合同的留原文和条款号、只补费率或归纳句；取自战略合同的都标待核实、引主合同原文
    leader, location = (key for key in initial if key.endswith(("clause_text", "_location")))
    extra = next(key for key in initial if key not in (leader, location))
    own = _nodes(MAIN, **{leader: text, location: "第五条"})
    others = {key: node for key, node in {**M_PAYMENT, **M_BREACH}.items() if key not in initial}
    if first == "战略合同":
        got, before, _, _ = _analyse(monkeypatch, _files(text), {**others, **M_DISPUTE, **initial}, own)
        assert _values(got, initial) == _values(before, initial)
        marked = list(initial)
    else:
        got, _, _, _ = _analyse(monkeypatch, _files(text, MAIN_REFERRAL), {**others, **REFERRAL, **own}, {**initial, **S_DISPUTE})
        assert _values(got, (leader, location, extra)) == [text, "第五条", initial[extra]["value"]]
        marked = [extra]
    for key in marked:
        assert STRATEGIC in got[key]["src"] and f"「{text}」" in got[key]["src"] and got[key]["src"].endswith("待核实）")
    if initial is S_BREACH:
        apply_derived_fields(got)
        assert got["interest_rate_basis"]["value"] == "按日万分之一"


@pytest.mark.parametrize("initial, text, extra", [
    (S_BREACH, "甲方逾期付款的，按战略合同约定支付违约金", "breach_interest_rate_text"),
    (S_PAYMENT, "付款按战略合同执行", "payment_clause_summary"),
], ids=["违约", "付款"])
@pytest.mark.parametrize("reread", [True, False], ids=["重读到同一句", "重读什么都没返回"])
def test_main_wording_and_number_survive_a_strategic_rate_or_summary(monkeypatch, initial, text, extra, reread):
    leader, location = (key for key in initial if key.endswith(("clause_text", "_location")))
    own = _nodes(MAIN, **{leader: text, location: "第七条"})
    others = {key: node for key, node in {**M_PAYMENT, **M_BREACH}.items() if key not in initial}
    got, _, _, _ = _analyse(monkeypatch, _files(text), {**others, **M_DISPUTE, **own, extra: initial[extra]}, own if reread else {})
    assert _values(got, (leader, location, extra)) == [text, "第七条", initial[extra]["value"]]
    assert MAIN in got[leader]["src"] and "待核实" in got[extra]["src"] and f"「{text}」" in got[extra]["src"]
    if initial is S_BREACH:
        apply_derived_fields(got)
        assert got["breach_clause_sentence"]["value"].startswith("依据合同第七条约定，被告逾期付款的，")


@pytest.mark.parametrize("first", [{}, {"payment_clause_location": S_PAYMENT["payment_clause_location"]}], ids=["初次取自主合同", "初次取到战略合同的条款号"])
def test_main_wording_without_anything_from_the_strategic_contract_is_marked(monkeypatch, first):
    text = "到货后甲方按战略合同约定支付合同总价的90%"
    own = _nodes(MAIN, payment_clause_text=text, payment_clause_location="第五条")
    got, _, _, _ = _analyse(monkeypatch, _files(text), {**M_BREACH, **M_DISPUTE, **(first or own)}, own)
    assert _values(got, PAYMENT) == [text, "第五条", None]
    assert "请对照战略合同的约定" in got["payment_clause_text"]["src"] and got["payment_clause_text"]["src"].endswith("待核实）")


@pytest.mark.parametrize("read, why", [
    (_nodes(MAIN, payment_clause_text="甲方应按时付款，付款按战略合同执行"), "「甲方应按时付款，付款按战略合同执行」"),
    (_nodes(MAIN, payment_clause_location="第五条", payment_clause_summary="到货后付90%"), "第五条可能写了这一条，没有读出原文"),
    (RuntimeError("模型超时"), f"重新读取《{MAIN}》的条款时失败"),
], ids=["看不出是不是都转引", "只读出条款号", "重读失败"])
def test_doubtful_clause_is_marked_for_review(monkeypatch, read, why):
    initial = {**S_PAYMENT, **M_BREACH, **M_DISPUTE}
    got, before, _, _ = _analyse(monkeypatch, _files("第五条 甲方应按时付款，付款按战略合同执行。"), initial, read)
    assert _values(got, PAYMENT) == _values(before, PAYMENT)
    for key in PAYMENT:
        assert why in got[key]["src"] and got[key]["src"].endswith("待核实）")


def test_failed_reread_of_quoted_clauses_still_raises(monkeypatch):
    files = [*_files(MAIN_PAYMENT, MAIN_BREACH, MAIN_DISPUTE), _file(APPROVAL, "审批表", "诉讼审批表 沟通说明：验收后付清")]
    quoted = _nodes(APPROVAL, payment_clause_text="验收后付清")
    with pytest.raises(RuntimeError):
        _analyse(monkeypatch, files, {**S_BREACH, **M_DISPUTE, **quoted}, RuntimeError("模型超时"))


# ── 按需读战略合同补缺：同一条款不混用两份 ────────────────────────────────────────────────
def test_follow_up_reading_does_not_mix_the_two_contracts(monkeypatch):
    # 付款、违约原文取自主合同、缺条款号和费率；为争议条款读战略合同时，不取它的条款号和费率
    own = _nodes(MAIN, payment_clause_text="到货后甲方支付合同总价的90%，验收后付清", breach_clause_text="甲方逾期付款的，应支付违约金")
    files = _files("到货后甲方支付合同总价的90%，验收后付清。甲方逾期付款的，应支付违约金。", MAIN_REFERRAL)
    got, _, _, _ = _analyse(monkeypatch, files, {**own, **REFERRAL}, {**S_PAYMENT, **S_BREACH, **S_DISPUTE})
    assert _values(got, (*S_PAYMENT, *S_BREACH)) == [
        own["payment_clause_text"]["value"], None, None, own["breach_clause_text"]["value"], None, None]
    assert got["dispute_clause_location"]["value"] == "第九条及战略合同第十二条"
    apply_derived_fields(got)
    cited = [str((got.get(key) or {}).get("value")) for key in ("payment_cite_location", "breach_clause_sentence", "interest_rate_basis")]
    assert "逾期付款的，应支付违约金" in cited[1]
    assert not any(word in said for said in cited for word in ("第三条", "第八条", "万分之一"))


def test_main_arbitration_without_institution_is_left_to_the_lawyer(monkeypatch):
    own = _nodes(MAIN, dispute_clause_text="争议提交仲裁", dispute_clause_location="第九条")
    got, _, _, _ = _analyse(monkeypatch, _files("第九条 争议提交仲裁。"), {**M_BREACH, **own}, {**S_PAYMENT, **S_DISPUTE})
    assert got["payment_clause_location"]["value"] == "第三条"  # 主合同没有付款条款，整组取战略合同的
    assert _values(got, DISPUTE) == ["争议提交仲裁", "第九条", None]


@pytest.mark.parametrize("own", [
    _nodes(MAIN, breach_clause_text="乙方逾期交货的，按日万分之五支付违约金", breach_interest_clause_location="第七条"),
    _nodes(MAIN, breach_interest_clause_location="第七条"),
], ids=["只写了乙方违约责任", "只有条款号"])
def test_group_without_its_own_terms_is_replaced_as_a_whole(monkeypatch, own):
    files = _files(MAIN_PAYMENT, "第七条 乙方逾期交货的，按日万分之五支付违约金。", MAIN_DISPUTE)
    got, _, _, _ = _analyse(monkeypatch, files, {**M_PAYMENT, **M_DISPUTE, **own}, S_BREACH)
    assert _values(got, S_BREACH) == _values(S_BREACH, S_BREACH)


def test_location_alone_is_not_paired_with_a_strategic_rate_less_clause(monkeypatch):
    # 战略合同也没读出付款原文：主合同的归纳句不配上战略合同的条款号
    own = _nodes(MAIN, payment_clause_summary="到货后付90%")
    got, _, _, _ = _analyse(monkeypatch, _files(MAIN_PAYMENT), {**M_BREACH, **M_DISPUTE, **own},
                            _nodes(STRATEGIC, payment_clause_location="第三条"))
    assert not (got.get("payment_clause_location") or {}).get("value")


def test_bare_referral_followed_by_a_place_takes_the_strategic_arbitration(monkeypatch):
    for text in ("争议的解决按战略合同执行。本合同履行地为工程所在地。", "争议解决遵循战略合同约定。"):
        own = _nodes(MAIN, dispute_clause_text=text, dispute_clause_location="第九条")
        got, _, _, _ = _analyse(monkeypatch, _files("第九条 " + text), {**M_PAYMENT, **M_BREACH, **own}, S_DISPUTE)
        apply_derived_fields(got)
        assert got["document_kind"]["value"] == "仲裁申请书", text
        assert got["dispute_clause_location"]["value"] == "第九条及战略合同第十二条"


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


def test_failed_page_is_named_when_the_filename_has_title_marks(monkeypatch):
    name = "《虚构采购合同》扫描.pdf"
    files = [_scan(name, "合同", 2), _file(STRATEGIC, "战略合同", STRATEGIC_TEXT)]
    got, _, _, _ = _analyse(monkeypatch, files, {**S_PAYMENT, **S_BREACH, **S_DISPUTE}, {},
                            pages=[HEAD + MAIN_PAYMENT + SIGN, RuntimeError("超时")])
    assert "第2页因识别失败没有读到" in got["breach_clause_text"]["src"]


# ── 拿不准时两边的依据都让律师看到 ────────────────────────────────────────────────────────
def test_unclear_main_contract_marks_the_strategic_clauses(monkeypatch):
    # 两份文字版合同认不准哪份是本案的：不重读、值不动，标待核实；取自合同的不标
    files = [*_files(MAIN_PAYMENT, MAIN_BREACH, MAIN_DISPUTE), _file("虚构安装合同.pdf", "合同", "电梯安装合同\n付款：验收后付清。")]
    initial = {**S_PAYMENT, **M_BREACH, **S_DISPUTE, "breach_interest_clause_location": S_BREACH["breach_interest_clause_location"]}
    got, before, calls, _ = _analyse(monkeypatch, files, initial)
    assert calls == 1 and _values(got, initial) == _values(before, initial)
    for key in (*S_PAYMENT, *S_DISPUTE, "breach_interest_clause_location"):
        assert "认不准哪份是本案的" in got[key]["src"] and got[key]["src"].endswith("待核实）")
    assert "认不准" not in got["breach_clause_text"]["src"]


@pytest.mark.parametrize("whole", [False, True], ids=["战略合同只返回原文", "战略合同整组返回"])
@pytest.mark.parametrize("scanned", [False, True], ids=["只读出条款号", "有页识别失败"])
@pytest.mark.parametrize("group, location", [(S_PAYMENT, "payment_clause_location"), (S_BREACH, "breach_interest_clause_location")],
                         ids=["付款", "违约"])
def test_replaced_after_being_put_back_is_still_marked(monkeypatch, group, location, scanned, whole):
    # 初次只从战略合同取到条款号，先放回、后来又被按需读到的整组替换
    leader = next(iter(group))
    second = group if whole else {leader: group[leader]}
    files = [_scan(MAIN, "合同", 2) if scanned else _files("第五条 其他。")[0], _file(STRATEGIC, "战略合同", STRATEGIC_TEXT)]
    others = {} if scanned else {key: node for key, node in {**M_PAYMENT, **M_BREACH, **M_DISPUTE}.items() if key not in group}
    got, _, _, _ = _analyse(monkeypatch, files, {**others, location: group[location]}, _nodes(MAIN, **{location: "第五条"}), second,
                            pages=[HEAD + "第五条 其他。" + SIGN, RuntimeError("超时")])
    for key in second:
        assert got[key]["value"] == group[key]["value"]
    for key in group:
        if (got.get(key) or {}).get("value"):
            assert "不能确定本案合同有没有写这一条" in got[key]["src"] and got[key]["src"].endswith("待核实）")


@pytest.mark.parametrize("text", ["甲方逾期付款的，按战略合同约定支付违约金", "违约责任按战略合同执行", "违约金利率按战略合同约定执行"])
@pytest.mark.parametrize("location", ["第七条", None])
def test_breach_referral_takes_only_the_rate_from_the_strategic_contract(monkeypatch, text, location):
    own = _nodes(MAIN, breach_clause_text=text, **({"breach_interest_clause_location": location} if location else {}))
    got, _, _, _ = _analyse(monkeypatch, _files(text), {**M_PAYMENT, **M_DISPUTE, **own}, S_BREACH)
    assert _values(got, S_BREACH) == [text, "按日万分之一", location]


def test_payment_referral_takes_only_the_summary_from_the_strategic_contract(monkeypatch):
    text = "本合同的货款结算和支付、争议的解决按“战略合同”内相关条款执行，其中："
    got, _, _, _ = _analyse(monkeypatch, _files(text, MAIN_REFERRAL), {**M_BREACH, **_nodes(MAIN, payment_clause_text=text), **REFERRAL},
                            {**S_PAYMENT, **S_DISPUTE})
    assert _values(got, PAYMENT) == [text, None, S_PAYMENT["payment_clause_summary"]["value"]]


OWN_COURT = "协商不成的，可依法向人民法院起诉"


@pytest.mark.parametrize("text, kind", [
    (f"{OWN_COURT}；其他未尽事宜，双方协商解决或按战略合同执行。", "民事起诉状"),
    ("协商不成的，向甲方所在地人民法院起诉。诉讼期间，双方应继续按战略合同执行。", None),
    ("双方应本着战略合作的原则友好协商解决，协商不成的，向甲方所在地人民法院起诉。", "民事起诉状"),
    ("双方发生争议时，应按照本合同及战略合同的约定友好协商解决；协商不成的，向甲方所在地人民法院提起诉讼。", None),
    ("质量争议按战略合同约定的检测机构鉴定；其他争议向甲方所在地人民法院起诉。", None),
    ("争议解决不适用战略合同的约定，双方协商不成的，向甲方所在地人民法院起诉。", None),
    ("由双方按战略合同约定的联络人先行沟通，沟通不成的，向甲方所在地人民法院起诉。", None),
    ("争议按战略合同执行，协商不成的，可依法起诉。", None),
    (f"{OWN_COURT}。本合同为《战略合作协议》项下的具体采购合同。", None),
    (f"{OWN_COURT}。本合同作为战略合同的附件。", None),
])
@pytest.mark.parametrize("first, uploaded", [("主合同", True), ("主合同", False), ("战略合同", True)])
def test_own_dispute_clause_is_never_replaced_when_unclear(monkeypatch, text, kind, first, uploaded):
    own = _nodes(MAIN, dispute_clause_text=text, dispute_clause_location="第九条")
    initial, read = ({**own, "arbitration_institution": S_DISPUTE["arbitration_institution"]}, []) if first == "主合同" else (S_DISPUTE, [own])
    if not uploaded:
        initial = own
    # 模型把战略合同的仲裁机构也抽出来时会多重读一次主合同
    read = read or [own]
    got, _, _, _ = _analyse(monkeypatch, _files("第九条 " + text)[: 2 if uploaded else 1], {**M_PAYMENT, **M_BREACH, **initial}, *read)
    src = got["dispute_clause_text"]["src"]
    assert _values(got, DISPUTE) == [text, "第九条", None] and src.startswith(f"《{MAIN}》")
    assert ("待核实" in src and f"请对照《{STRATEGIC}》的争议条款" in src) is (kind is None and uploaded)
    assert ("战略合同写的是「提交虚构仲裁委员会仲裁」" in src) is (kind is None and first == "战略合同")
    apply_derived_fields(got)
    assert got["document_kind"]["value"] == kind and "仲裁申请书" not in str(got["document_kind"]["value"])
    if kind is None:
        assert got["court_district"]["value"] is None and got["addressee"]["value"] is None
        check = next(c for c in run_all_checks(got) if c.key == "strategic_dispute")
        assert check.needs_review and "请对照战略合同的争议条款" in check.message and "没有上传战略合同的" in check.message


def test_dispute_number_taken_from_the_strategic_contract_is_reread(monkeypatch):
    # 原文取自主合同、看不出是不是转引，条款号却取自战略合同：出处里提醒对照的文件名不算出处，照样从主合同重读
    text = f"{OWN_COURT}。本合同作为战略合同的附件。"
    initial = {**_nodes(MAIN, dispute_clause_text=text), "dispute_clause_location": S_DISPUTE["dispute_clause_location"]}
    got, _, calls, _ = _analyse(monkeypatch, _files("第九条 " + text), {**M_PAYMENT, **M_BREACH, **initial},
                                _nodes(MAIN, dispute_clause_text=text, dispute_clause_location="第九条"))
    assert calls == 2
    src = got["dispute_clause_location"]["src"]
    assert got["dispute_clause_location"]["value"] == "第九条" and MAIN in src
    assert "战略合同的条款号是第十二条，没有读到原文" in src and src.endswith("待核实）")


def test_unclear_dispute_stays_when_the_strategic_contracts_are_read_for_payment(monkeypatch):
    # 出处里提醒对照的文件名不是出处：不当成取自补充协议而清空，也不拼上战略合同的条款号
    text = f"{OWN_COURT}。本合同作为战略合同的附件。"
    own = _nodes(MAIN, dispute_clause_text=text, dispute_clause_location="第九条")
    files = [*_files("第九条 " + text), _file("虚构战略合同补充协议.pdf", "战略合同", "战略合同补充协议\n争议提交虚构仲裁委员会仲裁。")]
    got, _, _, _ = _analyse(monkeypatch, files, {**M_BREACH, **own}, {**S_PAYMENT, **S_DISPUTE})
    mark_strategic_supplement(got, files)
    assert got["payment_clause_text"]["value"] == S_PAYMENT["payment_clause_text"]["value"]
    assert _values(got, DISPUTE) == [text, "第九条", None]
    assert "strategic_supplement" not in got["dispute_clause_text"]


@pytest.mark.parametrize("newline", ["\n", ""])
def test_line_break_after_the_referral_does_not_change_the_document(monkeypatch, newline):
    # 抽取把关看到的是带换行的原文，派生规则看到的去掉了空白，两处要得出同一个结论
    text = f"争议按战略合同执行{newline}因本合同引起的争议，向甲方所在地人民法院起诉"
    own = _nodes(MAIN, dispute_clause_text=text, dispute_clause_location="第九条")
    got, _, _, _ = _analyse(monkeypatch, _files("第九条 " + text), {**M_PAYMENT, **M_BREACH, **own})
    apply_derived_fields(got)
    assert got["dispute_clause_text"]["value"] == text
    assert got["document_kind"]["value"] == "民事起诉状"


@pytest.mark.parametrize("scanned", [False, True], ids=["重读主合同失败", "主合同有页识别失败"])
@pytest.mark.parametrize("second", ["原文", "条款号", "整组", "没有"])
@pytest.mark.parametrize("first", ["原文", "条款号", "整组"])
def test_strategic_values_never_lose_their_mark_or_get_mixed(monkeypatch, first, second, scanned):
    # 初次、按需各从战略合同取到一部分，主合同又没读全：不抛错，用了战略合同的都标待核实，不和主合同的混用
    def part(how: str) -> dict:
        taken = {}
        for group in (S_PAYMENT, S_BREACH):
            keys = list(group)
            picked = {"原文": keys[:1], "条款号": [key for key in keys if key.endswith("_location")], "整组": keys, "没有": []}[how]
            taken.update({key: group[key] for key in picked})
        return taken

    main = _scan(MAIN, "合同", 2) if scanned else _files(MAIN_DISPUTE)[0]
    read = _nodes(MAIN, payment_clause_location="第五条", breach_interest_clause_location="第七条") if scanned else RuntimeError("超时")
    got, _, _, _ = _analyse(monkeypatch, [main, _file(STRATEGIC, "战略合同", STRATEGIC_TEXT)], {**part(first), **M_DISPUTE}, read, part(second),
                            pages=[HEAD + MAIN_DISPUTE + SIGN, RuntimeError("超时")])
    for group in (S_PAYMENT, S_BREACH):
        present = [got[key] for key in group if (got.get(key) or {}).get("value")]
        assert present and {STRATEGIC in node["src"].partition("（")[0] for node in present} == {True}
        assert all(node["src"].endswith("待核实）") for node in present)
