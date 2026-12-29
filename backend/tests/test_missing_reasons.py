# 【待补充】的出处要说清为什么留空、该填哪一栏（#422）：预览页把它原样列给律师。只改出处，值与正文不变。数据均为虚构
import re

import pytest

from app.services import derived_fields
from app.services.branch_registry import PartyInfo
from app.services.complaint_renderer import missing_fields
from app.services.derived_fields import apply_derived_fields
from app.services.lawyer_source import is_lawyer_confirmed
from tests.test_document_kind_override import ARBITRATE, LAWYER, LITIGATE, _case, _node
from tests.test_repo_rules import FRONTEND_SRC

ASK_COURT = "「管辖法院（辖区）」未填，请律师填写"
ASK_BODY = "没有取到仲裁机构名称，请律师填写「仲裁机构」"
CHOSEN_ARBITRATION = "发生争议，选择第1种方式解决：1、提交仲裁；2、向工程所在地人民法院起诉。"
_AMOUNTS = {k: _node(v, "《虚构审批表.pdf》") for k, v in
            {"total_amount": 100000, "paid_amount": 60000, "unpaid_amount": 40000}.items()}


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


@pytest.mark.parametrize("value", ["。", "，、 "])
def test_court_with_only_punctuation_counts_as_unfilled(value):
    # 只剩标点的文书里按没填写【待补充】（#426），出处也要按没填说明
    court = {"court_district": _node(value, LAWYER)}
    fields = apply_derived_fields(_case(LITIGATE, project_site="南京市雨花台区虚构路88号") | court)
    kind_changed = apply_derived_fields(_case(ARBITRATE, document_kind="民事起诉状") | court)
    for key in ("jurisdiction_text", "addressee"):
        assert "【待补充】人民法院" in fields[key]["value"] and fields[key]["src"].startswith(ASK_COURT)
        assert "【待补充】人民法院" in kind_changed[key]["value"]
        assert "系统不代为推定，请律师填写「管辖法院（辖区）」" in kind_changed[key]["src"]


def test_full_court_name_is_not_asked_again():
    fields = apply_derived_fields(_case(LITIGATE, court_district="南京市雨花台区人民法院"))
    assert fields["addressee"]["value"] == "南京市雨花台区人民法院"
    for key in ("jurisdiction_text", "addressee"):
        assert "请律师确定管辖法院" not in fields[key]["src"]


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


@pytest.mark.parametrize(("dispute", "label"), [
    ("争议向工程所在地人民法院起诉。", "「工程地点」"),
    ("争议向交货地点人民法院起诉。", "「交货地点」"),
    ("争议向合同签订地人民法院起诉。", "「合同签订地（盖章页）」"),
])
def test_missing_place_says_which_field_to_fill(dispute, label):
    ask_place, ask_court = f"{label}未填，请律师填写；", "请律师确定管辖法院"
    fields = apply_derived_fields(_case(dispute))
    assert fields["jurisdiction_text"]["src"].startswith(ask_place)
    assert ask_court in fields["jurisdiction_text"]["src"] and ask_court in fields["court_district"]["src"]
    # 律师填了辖区：只差地点，不再请律师确定管辖法院
    fields = apply_derived_fields(fields | {"court_district": _node("南京市雨花台区", LAWYER)})
    assert "为【待补充】" in fields["jurisdiction_text"]["value"]
    assert fields["jurisdiction_text"]["src"].startswith(ask_place)
    assert fields["addressee"]["value"] == "南京市雨花台区人民法院"
    for key in ("jurisdiction_text", "addressee"):
        assert ask_court not in fields[key]["src"]


def test_missing_place_is_named_when_court_is_inferred():
    # 辖区按验收报告安装地点推断出来了，管辖句里仍缺工程所在地
    fields = apply_derived_fields(_case(LITIGATE, install_address="南京市玄武区虚构路1号"))
    assert fields["court_district"]["value"] == "南京市玄武区"
    src = fields["jurisdiction_text"]["src"]
    assert src.startswith("「工程地点」未填，请律师填写；") and "推断，待核实管辖" in src


def test_extracted_arbitration_body_not_in_chosen_option():
    # 机构没写在选定的那一项里，不采用：审核页「仲裁机构」有值，出处不能说没有取到
    fields = apply_derived_fields(_case(CHOSEN_ARBITRATION) | {"arbitration_institution": _node("虚构仲裁委员会")})
    assert fields["jurisdiction_text"]["value"] == "故申请人向【待补充】提请仲裁。"
    for key in ("jurisdiction_text", "addressee"):
        src = fields[key]["src"]
        assert "抽取到的「虚构仲裁委员会」不在选定的仲裁方式里，没有采用，请律师核对后填写「仲裁机构」" in src
        assert ASK_BODY not in src and "待核实" in src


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


@pytest.mark.parametrize(("edits", "key", "reason"), [
    ({"paid_amount": "六万元"}, "payable_amount", "「已付金额」的写法认不出，请填阿拉伯数字"),
    ({"claim_amount": "四万元"}, "payable_amount", "「诉请金额」的写法认不出，请填阿拉伯数字"),
    ({"unpaid_amount": "四万元"}, "claim_amount", "「未付金额」的写法认不出，请填阿拉伯数字"),
    ({"elevator_qty_by_contract": "五台"}, "elevator_qty_contract", "「台数（合同）」的写法认不出，请填阿拉伯数字"),
    ({"paid_amount": "六万元", "claim_amount": ""}, "payable_amount",
     "缺「诉请金额」，推不出这一项；「已付金额」的写法认不出，请填阿拉伯数字"),
])
def test_unreadable_upstream_is_not_called_missing(edits, key, reason):
    fields = apply_derived_fields(_case(LITIGATE) | _AMOUNTS | {"elevator_qty_by_contract": _node(5)})
    assert fields[key]["value"]
    node = apply_derived_fields(fields | {k: _node(v, LAWYER) for k, v in edits.items()})[key]
    assert (node["value"], node["src"]) == (None, f"{reason}，原自动填写的值已清除，待补充")


def test_upstream_missing_from_the_start():
    # 分析时上游就是空的：原因只写在预览页，审核页不多出行；没填过的不说「原自动填写的值已清除」
    fields = _case(LITIGATE)
    analysed = apply_derived_fields(dict(fields))
    reasons = missing_fields(fields)
    for key, lacking in {
        "claim_amount": "「未付金额」", "payable_amount": "「已付金额」「诉请金额」", "contract_total_stated": "「合同总价」",
        "elevator_qty_contract": "「台数（合同）」", "plaintiff_name_final": "「合同乙方（盖章页）」",
        "payment_cite_location": "「付款条款位置」", "payment_cite_text": "「付款条款原文」",
    }.items():
        assert reasons[key] == f"缺{lacking}，推不出这一项"
        assert key not in analysed and key not in fields
    assert reasons["paid_amount"] == ""  # 材料里没抽到的上游字段本身，说不出缺哪一栏


def test_other_cleared_value_only_says_basis_changed():
    # 不再是按日计的违约金：每日金额不适用了，没有哪一栏要补
    fields = _case(LITIGATE) | {"penalty_daily_text": _node("每日200元") | {"derived": True}}
    src = apply_derived_fields(fields)["penalty_daily_text"]["src"]
    assert src == "依据的内容已变更，原自动填写的值已清除，待补充"
    # 审核页给律师改过的这一栏看来源：值是律师填的，只写原因
    fields["penalty_daily_text"] = _node("每日200元") | {"derived": True}
    src = apply_derived_fields(fields, edited_key="penalty_daily_text")["penalty_daily_text"]["src"]
    assert src == "依据的内容已变更"


def test_required_basis_uses_review_page_labels():
    field_map = (FRONTEND_SRC / "lib" / "field-map.ts").read_text(encoding="utf-8")
    labels = dict(re.findall(r"^\s+(\w+): '([^']+)',", field_map, re.MULTILINE))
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
_BREACH = {"breach_interest_rate_text": _node("每日按应付未付款的万分之三支付违约金"),
           "breach_interest_clause_location": _node("第9.2条"),
           "breach_clause_text": _node("甲方逾期付款的，每日按应付未付款的万分之三支付违约金。")}
_PAYMENT = {"payment_clause_location": _node("第4.2条"), "payment_clause_text": _node("验收合格后付清合同款")}
_BRANCH = "日立电梯（中国）有限公司虚构分公司"


@pytest.mark.parametrize(("dispute", "extra", "blank", "filled", "keys"), [
    (LITIGATE, {"project_site": _node("南京市雨花台区虚构路88号")}, "court_district", "南京市玄武区",
     ("jurisdiction_text", "addressee")),
    ("发生争议，提交仲裁解决。", {}, "arbitration_institution", "虚构仲裁委员会", ("jurisdiction_text", "addressee")),
    (LITIGATE, {}, "project_site", "南京市雨花台区虚构路88号", ("jurisdiction_text", "addressee")),
    ("争议向交货地点人民法院起诉。", {}, "delivery_place", "南京市玄武区虚构路1号", ("jurisdiction_text", "addressee")),
    ("争议向合同签订地人民法院起诉。", {}, "contract_sign_place", "南京市玄武区", ("jurisdiction_text", "addressee")),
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


def test_correcting_the_value_derives_again():
    # 写法认不出、抽取的机构没采用的，律师改好后照样重新推出
    fields = apply_derived_fields(_case(LITIGATE) | _AMOUNTS)
    fields = apply_derived_fields(fields | {"paid_amount": _node("六万元", LAWYER)})
    assert not is_lawyer_confirmed(fields["payable_amount"])
    fields = apply_derived_fields(fields | {"paid_amount": _node("50000", LAWYER)})
    assert fields["payable_amount"]["value"] == "90000"

    fields = apply_derived_fields(_case(CHOSEN_ARBITRATION) | {"arbitration_institution": _node("虚构仲裁委员会")})
    assert not is_lawyer_confirmed(fields["addressee"]) and not is_lawyer_confirmed(fields["jurisdiction_text"])
    fields = apply_derived_fields(fields | {"arbitration_institution": _node("虚构第二仲裁委员会", LAWYER)})
    assert fields["addressee"]["value"] == "虚构第二仲裁委员会"
    assert fields["jurisdiction_text"]["value"] == "故申请人向虚构第二仲裁委员会提请仲裁。"
