# 【待补充】的出处要说清为什么留空、该填哪一栏（#422）：预览页把它原样列给律师。只改出处，值与正文不变。数据均为虚构
import re

import pytest

from app.services import derived_fields
from app.services.branch_registry import PartyInfo
from app.services.derived_fields import apply_derived_fields
from app.services.lawyer_source import is_lawyer_confirmed
from tests.test_document_kind_override import ARBITRATE, LAWYER, LITIGATE, _case, _node
from tests.test_repo_rules import FRONTEND_SRC

ASK_COURT = "「管辖法院（辖区）」未填，请律师填写"
ASK_BODY = "没有取到仲裁机构名称，请律师填写「仲裁机构」"


def test_cleared_court_says_which_field_to_fill():
    fields = _case(LITIGATE, project_site="南京市雨花台区虚构路88号")
    filled = apply_derived_fields(dict(fields))
    for key in ("jurisdiction_text", "addressee"):
        assert "南京市雨花台区" in filled[key]["value"] and "未填" not in filled[key]["src"]
    cleared = apply_derived_fields(fields | {"court_district": _node("", LAWYER)})
    assert cleared["addressee"]["value"] == "【待补充】人民法院"
    assert "【待补充】" in cleared["jurisdiction_text"]["value"]
    for key in ("jurisdiction_text", "addressee"):
        src = cleared[key]["src"]
        assert src.startswith(f"{ASK_COURT}；系统原来的推定依据：按工程所在地「南京市雨花台区虚构路88号」推定")
        assert "待核实" in src


def test_court_not_inferred_keeps_its_own_reason():
    # 本来就推不出辖区的，出处已写原因，不说「系统原来的推定依据」
    fields = apply_derived_fields(_case(LITIGATE))
    assert fields["court_district"]["value"] is None
    assert "请律师确定管辖法院" in fields["addressee"]["src"] and ASK_COURT not in fields["addressee"]["src"]


def test_missing_arbitration_body_says_which_field_to_fill():
    fields = apply_derived_fields(_case("发生争议，提交仲裁解决。"))
    assert fields["jurisdiction_text"]["value"] == "故申请人向【待补充】提请仲裁。"
    assert fields["addressee"]["value"] == "【待补充】"
    for key in ("jurisdiction_text", "addressee"):
        assert ASK_BODY in fields[key]["src"] and "待核实" in fields[key]["src"]
        assert ASK_BODY not in apply_derived_fields(_case(ARBITRATE))[key]["src"]


@pytest.mark.parametrize(("blank", "key", "label"), [
    ("paid_amount", "payable_amount", "「已付金额」"),
    ("claim_amount", "payable_amount", "「诉请金额」"),
    ("total_amount", "contract_total_stated", "「合同总价」"),
    ("unpaid_amount", "claim_amount", "「未付金额」"),
    ("contract_party_a", "defendant_name", "「合同甲方（盖章页）」"),
])
def test_cleared_upstream_is_named(blank, key, label):
    amounts = {"total_amount": 100000, "paid_amount": 60000, "unpaid_amount": 40000}
    fields = _case(LITIGATE) | {k: _node(v, "《虚构审批表.pdf》") for k, v in amounts.items()}
    fields = apply_derived_fields(fields)
    assert fields[key]["value"]
    node = apply_derived_fields(fields | {blank: _node("", LAWYER)})[key]
    assert node["value"] is None
    assert node["src"] == f"缺{label}，推不出这一项，原自动填写的值已清除，待补充"


def test_other_cleared_value_only_says_basis_changed():
    # 不再是按日计的违约金：每日金额不适用了，没有哪一栏要补
    fields = _case(LITIGATE) | {"penalty_daily_text": _node("每日200元") | {"derived": True}}
    src = apply_derived_fields(fields)["penalty_daily_text"]["src"]
    assert src == "依据的内容已变更，原自动填写的值已清除，待补充"


def test_required_basis_uses_review_page_labels():
    field_map = (FRONTEND_SRC / "lib" / "field-map.ts").read_text(encoding="utf-8")
    labels = dict(re.findall(r"^\s+(\w+): '([^']+)',", field_map, re.M))
    for basis in derived_fields._REQUIRED_BASIS.values():
        for key, label, _ in basis:
            assert labels[key].startswith(label), key


REGISTRY_KEYS = ("plaintiff_credit_code", "plaintiff_person_in_charge", "plaintiff_address")


@pytest.mark.parametrize(("party_b", "info", "reason"), [
    ("日立电梯（中国）有限公司虚构分公司", None, "《原告信息表》里没有查到「日立电梯（中国）有限公司虚构分公司」，请律师填写"),
    ("日立电梯（中国）有限公司虚构分公司", PartyInfo(None, None, None, "2026-01-01"),
     "《原告信息表》里「日立电梯（中国）有限公司虚构分公司」的这一项是空的，请律师填写"),
    ("", None, "原告名称未定，查不了《原告信息表》，请律师先填写「原告名称」"),
])
def test_registry_reason(monkeypatch, party_b, info, reason):
    monkeypatch.setattr(derived_fields, "lookup_plaintiff", lambda name: info)
    upstream = {"contract_type": _node("安装合同"), "contract_party_b": _node(party_b)}
    promised = {k: _node(None, "由系统从分公司信息表补充") for k in REGISTRY_KEYS}
    old = {k: _node("旧原告的", "《原告信息表》") | {"derived": True} for k in REGISTRY_KEYS}
    for before in ({}, promised, old):
        fields = apply_derived_fields(upstream | before)
        for key in REGISTRY_KEYS:
            assert (fields[key]["value"], fields[key]["src"]) == (None, reason)
    # 抽取模型从材料里读到的保留
    read = {k: _node("材料里写的") for k in REGISTRY_KEYS}
    fields = apply_derived_fields(upstream | read)
    assert {k: fields[k] for k in REGISTRY_KEYS} == read


@pytest.mark.parametrize(("location", "text", "lacking"), [
    ("第9.2条", None, "「违约条款原文」"),
    (None, "甲方逾期付款的，每日按应付未付款的万分之三支付违约金。", "「违约利率条款位置」"),
    (None, None, "「违约利率条款位置」、「违约条款原文」"),
    ("第9.2条", "甲方逾期付款的，每日按应付未付款的万分之三支付违约金。", None),
])
def test_breach_sentence_names_missing_part(location, text, lacking):
    fields = apply_derived_fields(_case(LITIGATE) | {
        "breach_interest_rate_text": _node("每日按应付未付款的万分之三支付违约金"),
        "breach_interest_clause_location": _node(location),
        "breach_clause_text": _node(text),
    })
    node = fields["breach_clause_sentence"]
    assert ("【待补充】" in node["value"]) is bool(lacking)
    assert "待核实" in node["src"]
    assert node["src"].endswith(f"；{lacking}没有取到，请律师填写") if lacking else "没有取到" not in node["src"]


# 系统写的出处不能以「律师」开头：会被当成律师已确认（lawyer_source），律师补上缺的那一栏后不再重新推出
_AMOUNTS = {k: _node(v, "《虚构审批表.pdf》") for k, v in
            {"total_amount": 100000, "paid_amount": 60000, "unpaid_amount": 40000}.items()}
_BREACH = {"breach_interest_rate_text": _node("每日按应付未付款的万分之三支付违约金"),
           "breach_interest_clause_location": _node("第9.2条"),
           "breach_clause_text": _node("甲方逾期付款的，每日按应付未付款的万分之三支付违约金。")}
_PAYMENT = {"payment_clause_location": _node("第4.2条"), "payment_clause_text": _node("验收合格后付清合同款")}
_BRANCH = "日立电梯（中国）有限公司虚构分公司"


@pytest.mark.parametrize(("dispute", "extra", "blank", "filled", "keys"), [
    (LITIGATE, {"project_site": _node("南京市雨花台区虚构路88号")}, "court_district", "南京市玄武区",
     ("jurisdiction_text", "addressee")),
    ("发生争议，提交仲裁解决。", {}, "arbitration_institution", "虚构仲裁委员会", ("jurisdiction_text", "addressee")),
    (LITIGATE, _AMOUNTS, "paid_amount", "50000", ("payable_amount",)),
    (LITIGATE, _AMOUNTS, "claim_amount", "30000", ("payable_amount",)),
    (LITIGATE, _AMOUNTS, "total_amount", "110000", ("contract_total_stated",)),
    (LITIGATE, _AMOUNTS, "unpaid_amount", "30000", ("claim_amount", "payable_amount")),
    (LITIGATE, {}, "contract_party_a", "虚构开发有限公司", ("defendant_name",)),
    (LITIGATE, {"contract_party_b": _node(_BRANCH)}, "contract_party_b", _BRANCH,
     ("plaintiff_name_final", *REGISTRY_KEYS)),
    (LITIGATE, {"elevator_qty_by_contract": _node(5)}, "elevator_qty_by_contract", "6", ("elevator_qty_contract",)),
    (LITIGATE, _PAYMENT, "payment_clause_location", "第5条", ("payment_cite_location",)),
    (LITIGATE, _PAYMENT, "payment_clause_text", "验收合格后三十日内付清", ("payment_cite_text",)),
    (LITIGATE, _BREACH, "breach_interest_clause_location", "第10.1条", ("breach_clause_sentence",)),
    (LITIGATE, _BREACH, "breach_clause_text", "甲方逾期付款的，按日支付万分之三违约金。", ("breach_clause_sentence",)),
])
def test_filling_the_missing_field_derives_again(monkeypatch, dispute, extra, blank, filled, keys):
    info = PartyInfo("91320000虚构", "虚构负责人", "虚构市虚构路1号", "2026-01-01")
    monkeypatch.setattr(derived_fields, "lookup_plaintiff", lambda name: info if name else None)
    analysed = apply_derived_fields(_case(dispute) | extra)
    lacking = apply_derived_fields(analysed | {blank: _node("", LAWYER)})
    for key in keys:
        assert not lacking[key]["value"] or "【待补充】" in lacking[key]["value"], key
        assert not is_lawyer_confirmed(lacking[key]) and lacking[key]["src"], key
    again = apply_derived_fields(lacking | {blank: _node(filled, LAWYER)})
    for key in keys:
        assert again[key]["value"] and "【待补充】" not in str(again[key]["value"]), key
        assert again[key]["src"] != lacking[key]["src"], key
