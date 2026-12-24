# 仲裁申请书里系统写出的称谓：移交句、违约条款引用写「被申请人 / 申请人」，照抄的原文不改（#412，虚构数据）
import pytest

from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import apply_derived_fields

ARBITRATE = "发生争议，提交虚构仲裁委员会仲裁。"
LITIGATE = "发生争议，向工程所在地人民法院起诉。"
BREACH = "甲方逾期付款的，每逾期一日按欠款的万分之五向乙方支付违约金。"


def _node(value, src="《虚构合同.pdf》第3页"):
    return {"value": value, "src": src}


def _case(dispute=ARBITRATE, **overrides):
    values = {
        "contract_type": "安装合同",
        "contract_party_a": "虚构置业有限公司",
        "payment_clause_text": "验收合格后支付全部价款",
        "handover_clause_text": "电梯验收合格后移交甲方",
        "breach_interest_clause_location": "第9.2条",
        "breach_clause_text": BREACH,
        "breach_interest_rate_text": "每日万分之五",
        "dispute_clause_text": dispute,
        **overrides,
    }
    return {k: _node(v) for k, v in values.items()}


def _written(fields):
    return fields["handover_text"]["value"], fields["breach_clause_sentence"]["value"]


ARBITRATION_WORDS = (
    "已全部移交被申请人",
    "依据合同第9.2条约定，被申请人逾期付款的，每逾期一日按欠款的万分之五向申请人支付违约金。",
)
LAWSUIT_WORDS = (
    "已全部移交被告",
    "依据合同第9.2条约定，被告逾期付款的，每逾期一日按欠款的万分之五向原告支付违约金。",
)


def test_arbitration_application_has_no_lawsuit_terms():
    fields = apply_derived_fields(_case())
    assert _written(fields) == ARBITRATION_WORDS
    assert "换成被申请人 / 申请人" in fields["breach_clause_sentence"]["src"]
    text = render_complaint(_case())
    assert text.startswith("仲 裁 申 请 书")
    assert "被告" not in text and "原告" not in text
    assert all(words in text for words in ARBITRATION_WORDS)


def test_unread_handover_clause_src_uses_same_term():
    fields = apply_derived_fields({"dispute_clause_text": _node(ARBITRATE)})
    assert fields["handover_text"]["value"] == "已全部移交被申请人"
    assert "按移交被申请人写，待核实" in fields["handover_text"]["src"]


def test_handover_to_property_unchanged_in_arbitration():
    fields = apply_derived_fields(_case(handover_clause_text="验收合格后移交甲方指定的物业单位"))
    assert fields["handover_text"]["value"] == "已全部移交物业"


def test_lawsuit_terms_unchanged():
    fields = apply_derived_fields(_case(LITIGATE))
    assert _written(fields) == LAWSUIT_WORDS
    assert "换成被告 / 原告" in fields["breach_clause_sentence"]["src"]


def test_copied_text_keeps_its_own_words():
    # 公司名称、条款原文里本来就写着的「被告」「原告」照抄
    dispute = "提交被告所在地的虚构仲裁委员会仲裁。"
    clause = "甲方逾期付款的，每逾期一日按欠款的万分之五向乙方支付违约金，原告的律师费由被告承担。"
    text = render_complaint(_case(dispute, contract_party_a="虚构原告被告有限公司", breach_clause_text=clause))
    assert "被申请人：虚构原告被告有限公司" in text
    assert "提交被告所在地的虚构仲裁委员会仲裁" in text
    assert "被申请人逾期付款的" in text and "向申请人支付违约金，原告的律师费由被告承担。" in text


@pytest.mark.parametrize(("first", "then", "expected"), [
    (ARBITRATE, LITIGATE, LAWSUIT_WORDS),
    (LITIGATE, ARBITRATE, ARBITRATION_WORDS),
])
def test_terms_follow_dispute_clause_edited_by_lawyer(first, then, expected):
    fields = apply_derived_fields(_case(first))
    fields["dispute_clause_text"] = _node(then, "律师人工确认修改")
    assert _written(apply_derived_fields(fields)) == expected


@pytest.mark.parametrize(("dispute", "kind", "expected"), [
    (ARBITRATE, "民事起诉状", LAWSUIT_WORDS),
    (LITIGATE, "仲裁申请书", ARBITRATION_WORDS),
    # 律师清空或写了认不出的文书类型：模板按民事起诉状，称谓跟着模板
    (ARBITRATE, "", LAWSUIT_WORDS),
    (ARBITRATE, "其他文书", LAWSUIT_WORDS),
])
def test_terms_follow_document_kind_edited_by_lawyer(dispute, kind, expected):
    fields = apply_derived_fields(_case(dispute))
    fields["document_kind"] = _node(kind, "律师人工确认修改")
    assert _written(apply_derived_fields(fields)) == expected
    title = "仲 裁 申 请 书" if expected is ARBITRATION_WORDS else "民 事 起 诉 状"
    assert render_complaint(fields).startswith(title)


def test_lawyer_edited_sentences_are_kept():
    fields = apply_derived_fields(_case(LITIGATE))
    edited = ("已移交被告指定的单位", "依据合同第9条约定，被告应付违约金。")
    for key, value in zip(("handover_text", "breach_clause_sentence"), edited, strict=True):
        fields[key] = _node(value, "律师人工确认修改")
    fields["dispute_clause_text"] = _node(ARBITRATE, "律师人工确认修改")
    assert _written(apply_derived_fields(fields)) == edited


def test_unresolved_document_kind_uses_lawsuit_terms():
    # 争议条款转引战略合同而没读到：文书类型留【待补充】，模板按民事起诉状
    fields = apply_derived_fields(_case("本合同争议的解决方式按战略合作协议执行。"))
    assert fields["document_kind"]["value"] is None
    assert _written(fields) == LAWSUIT_WORDS
