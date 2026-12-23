# 仲裁申请书里系统自己拼的句子用仲裁措辞（申请人 / 被申请人、提请仲裁）；材料原文、合同条款引文、律师改过的值不动。
# 依据：补充确认单第 6 题、第三轮确认单第 15 题（仲裁措辞），确认单（五）第 6 题（移交对象）、第 13 题（违约条款引用换称谓）。
from __future__ import annotations

import re

import pytest

from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import apply_derived_fields
from tests.test_complaint_renderer import _SAMPLE

ARBITRATION = "提交南京仲裁委员会仲裁"
LITIGATION = "向工程所在地人民法院提起诉讼"
LAWYER = "律师人工确认修改"
# 仲裁申请书里不该由系统写出的诉讼用语（「被申请人」「申请人」不含这些字样）
_LITIGATION_WORDS = re.compile(r"原告|被告|起诉|诉讼|诉至|贵院|法院|判决|判令|祈判")


def _case(**values: object) -> dict:
    """样例案件（合同约定仲裁）加上指定字段；值为 dict 的原样放入，其余当作合同抽取值。"""
    fields = {**_SAMPLE, "dispute_clause_text": {"value": ARBITRATION, "src": "《合同》"}}
    for key, value in values.items():
        fields[key] = value if isinstance(value, dict) else {"value": value, "src": "《合同》"}
    return fields


def _render(fields: dict) -> str:
    return render_complaint(fields).replace("⚠️ 待核实：", "")


_PENALTY = {
    "breach_clause_text": "甲方逾期付款的，每逾期一日按欠款的万分之五向乙方支付违约金，最高不超过合同总价的10%",
    "breach_interest_rate_text": "每日万分之五",
    "breach_interest_clause_location": "第11.4条",
}


def test_handover_sentence_uses_respondent():
    out = _render(_case())
    assert "案涉电梯已全部移交被申请人并办理结算，被申请人应按合同约定支付至" in out
    assert "移交被告" not in out


@pytest.mark.parametrize(
    "extra",
    [
        {},
        _PENALTY,
        {**_PENALTY, "breach_clause_text": "甲方逾期付款的，应向乙方支付违约金5000元", "breach_interest_rate_text": "5000元"},
        {**_PENALTY, "breach_clause_text": "甲方逾期付款的，每逾期一日支付违约金100元", "breach_interest_rate_text": "每日100元"},
        {"contract_type": "买卖合同"},
        {"supplement_agreement": "《补充协议》", "contract_total_in_contract": "900000元"},
        {"retention_unpaid_amount": "44746.7元", "retention_ratio": "5%", "warranty_period": "12个月"},
        {"payment_clause_text": {"value": None, "src": ""}},
    ],
    ids=["样例", "按日费率违约金", "一次性违约金", "按日固定金额", "买卖合同", "补充协议", "含质保金", "付款条款未读到"],
)
def test_no_litigation_wording_left_in_application(extra):
    # 样例的材料原文里没有诉讼用语，正文出现的都是系统写的
    out = _render(_case(**extra))
    assert out.startswith("仲 裁 申 请 书")
    assert _LITIGATION_WORDS.findall(out) == []


def test_breach_clause_quote_uses_arbitration_parties():
    fields = apply_derived_fields(_case(**_PENALTY))
    node = fields["breach_clause_sentence"]
    assert node["value"].startswith("依据合同第11.4条约定，被申请人逾期付款的，")
    assert "向申请人支付违约金" in node["value"]
    assert "甲方 / 乙方换成被申请人 / 申请人" in node["src"]


def test_contract_wording_is_not_replaced():
    # 条款原文自己写的「被告」「原告」「起诉」照抄，只换甲方 / 乙方
    clause = "甲方逾期付款的，每逾期一日按欠款的万分之五支付违约金，乙方起诉的，原告、被告各自承担律师费"
    dispute = "提交被告所在地仲裁委员会仲裁，不得向法院提起诉讼"
    out = _render(_case(**{**_PENALTY, "breach_clause_text": clause}, dispute_clause_text=dispute))
    assert "申请人起诉的，原告、被告各自承担律师费。" in out
    assert f"约定，{dispute}。" in out
    assert "故申请人向被告所在地仲裁委员会提请仲裁。" in out


def test_lawyer_edited_values_are_kept():
    edited = {
        "handover_text": "已于2024年11月移交被告",
        "breach_clause_sentence": "依据合同第11.4条约定，被告应支付违约金。",
        "jurisdiction_text": "故原告依约提请仲裁。",
    }
    out = _render(_case(**_PENALTY, **{k: {"value": v, "src": LAWYER} for k, v in edited.items()}))
    for value in edited.values():
        assert value in out


@pytest.mark.parametrize(
    ("dispute", "party", "other"), [(ARBITRATION, "被申请人", "被告"), (LITIGATION, "被告", "被申请人")]
)
def test_review_page_value_matches_document(dispute, party, other):
    # 审核页显示的是派生字段的值：与文书同一写法，出处说明也用同一称谓
    fields = apply_derived_fields(_case(dispute_clause_text=dispute, payment_clause_text={"value": None, "src": ""}))
    node = fields["handover_text"]
    assert node["value"] == f"已全部移交{party}"
    assert f"按移交{party}写" in node["src"] and other not in node["src"]
    assert node["value"] in _render(fields)


def test_party_terms_follow_changed_dispute_clause():
    # 分析后律师把争议条款改成诉讼：移交句、违约条款引用随文书类型刷新，不残留「被申请人」
    fields = apply_derived_fields(_case(**_PENALTY))
    fields["dispute_clause_text"] = {"value": LITIGATION, "src": LAWYER}
    out = _render(fields)
    assert out.startswith("民 事 起 诉 状") and "已全部移交被告" in out
    assert "依据合同第11.4条约定，被告逾期付款的" in out and "申请人" not in out


def test_lawyer_changes_kind_to_arbitration():
    # 条款按诉讼判、律师在审核页把文书类型改为仲裁申请书：系统拼的句子都跟着改，仲裁机构不猜
    fields = apply_derived_fields(_case(dispute_clause_text="协商解决", **_PENALTY))
    assert "提起诉讼" in fields["jurisdiction_text"]["value"]
    fields["document_kind"] = {"value": "仲裁申请书", "src": LAWYER}
    out = _render(fields)
    assert _LITIGATION_WORDS.findall(out) == []
    assert "故申请人向【待补充】提请仲裁。" in out and "此致\n【待补充】" in out

    fields["arbitration_institution"] = {"value": "南京仲裁委员会", "src": LAWYER}
    out = _render(fields)
    assert "故申请人向南京仲裁委员会提请仲裁。" in out and "此致\n南京仲裁委员会" in out


def test_lawyer_changes_kind_to_complaint():
    # 反过来：条款约定仲裁、律师改为民事起诉状，不残留仲裁措辞，受理法院不猜
    fields = apply_derived_fields(_case(**_PENALTY))
    fields["document_kind"] = {"value": "民事起诉状", "src": LAWYER}
    out = _render(fields)
    assert out.startswith("民 事 起 诉 状") and "申请人" not in out and "提请仲裁" not in out
    assert "故原告向【待补充】人民法院提起诉讼。" in out and "此致\n【待补充】人民法院" in out
