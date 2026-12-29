# 合同全部读完、抽到的违约条款只写了乙方（原告）的违约责任时，不当成被告的（#569）：叫法、费率、违约金金额、上限、引用都
# 不用这一条，按合同没约定甲方逾期付款利率写逾期付款利息 + 一年期 LPR，标待核实。认不准写的是哪一方的照旧。条款为虚构。
import pytest

from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import (
    CLAUSE_QUOTED_HINT,
    LPR_INTEREST_BASIS,
    apply_derived_fields,
    is_lump_sum_penalty,
)

_SRC = "《虚构安装合同.pdf》第2页"
_NOTE = "抽到的违约条款只写了乙方的违约责任，没有采用，请律师核对合同有没有甲方逾期付款的约定，待核实"
_DAILY = "乙方未按约定期限竣工的，每逾期一日，按合同总价的万分之三向甲方支付违约金。"


def _derived(clause: str, rate: str | None = None, **extra) -> dict:
    fields = {
        "contract_kind": {"value": "安装", "src": "《虚构审批表.pdf》"},
        "total_amount": {"value": 100000, "src": "《虚构审批表.pdf》"},
        "paid_amount": {"value": 50000, "src": "《虚构审批表.pdf》"},
        "unpaid_amount": {"value": 50000, "src": "《虚构审批表.pdf》"},
        "breach_clause_text": {"value": clause, "src": _SRC, "page": 2},
        "breach_interest_clause_location": {"value": "第4.2条", "src": _SRC},
        "breach_interest_rate_text": {"value": rate, "src": _SRC if rate else ""},
        **extra,
    }
    return apply_derived_fields(fields)


def _breach_lines(fields: dict) -> str:
    return "\n".join(ln for ln in render_complaint(fields).splitlines() if "逾期" in ln or "违约" in ln)


def _assert_not_agreed(fields: dict) -> None:
    """按合同没约定甲方逾期付款利率写，正文里没有乙方的约定。"""
    assert fields["interest_term"]["value"] == "逾期付款利息"
    assert fields["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS
    for key in ("interest_term", "interest_rate_basis"):
        assert _NOTE in fields[key]["src"] and fields[key]["src"].startswith(_SRC)
    assert fields["breach_clause_sentence"]["value"] == "" and "只写了乙方" in fields["breach_clause_sentence"]["src"]
    assert fields["penalty_cap"]["value"] == ""
    assert not is_lump_sum_penalty(fields)
    for key in ("penalty_amount", "penalty_daily_text", "penalty_start_date", "penalty_until_date"):
        assert not (fields.get(key) or {}).get("value"), key
    text = _breach_lines(fields)
    assert "违约金" not in text and "依据合同" not in text and "⚠️ 待核实：逾期付款利息" in text


@pytest.mark.parametrize(
    ("clause", "rate"),
    [
        (_DAILY, None),
        (_DAILY, "每逾期一日，按合同总价的万分之三"),
        (_DAILY, "每日0.03%"),  # 与「万分之三」是同一个标准，只是写法不同
        ("乙方逾期竣工的，应一次性支付合同总价5%的违约金，造成甲方损失的，还应赔偿甲方的全部损失。", "合同总价5%的违约金"),
        ("因乙方原因导致工期延误的，乙方应向甲方一次性支付违约金5,000元。", "违约金5000元"),
        ("乙方逾期竣工的，每逾期一日向甲方支付违约金200元。", "每日200元"),
        ("乙方逾期竣工的，每逾期一日按合同总价的万分之三支付违约金。违约金总额不超过合同总价的5%。", "每逾期一日万分之三"),
        ("乙方逾期竣工的，每逾期一日按合同总价的万分之三支付违约金，最高不超过合同总价的5%。", "每逾期一日万分之三，最高不超过合同总价的5%"),
        ("乙方逾期竣工的，按同期贷款利率向甲方支付违约金。", "同期贷款利率"),
        ("乙方逾期竣工的，按同期贷款利率的1.5倍向甲方支付违约金。", None),
        ("乙方未按期竣工的，每逾期一日\n按合同总价的千分之一支付违约金，甲方有权从工程款中扣除；逾期超过30日的，甲方有权解除合同。", None),
    ],
)
def test_plaintiff_penalty_is_not_the_defendants(clause, rate):
    fields = _derived(clause, rate)
    _assert_not_agreed(fields)
    assert fields["breach_clause_text"]["value"] == clause  # 抽到的原文照旧给律师看
    assert fields["breach_interest_rate_text"]["value"] == rate
    again = {k: dict(v) for k, v in fields.items()}
    assert apply_derived_fields(fields) == again


@pytest.mark.parametrize(
    "clause",
    [
        "乙方逾期竣工的，每逾期一日按合同总价的万分之三支付违约金；甲方违约的，参照执行。",
        "乙方逾期竣工的，每逾期一日按合同总价的万分之三支付违约金，甲方逾期付款的同。",
        "乙方逾期竣工的，每逾期一日按合同总价的万分之三支付违约金，反之亦然。",
        "任何一方逾期履行的，每逾期一日按合同总价的万分之三向对方支付违约金。",
        "违约方应按合同总价的5%支付违约金。",
        # 没写谁付：可能是甲方逾期付款
        "每逾期一日，按合同总价的万分之三支付违约金。",
        "乙方未按约定期限竣工的，应承担违约责任。每逾期一日，按合同总价的万分之三支付违约金。",
        "乙方完成安装并经验收合格的，每逾期一日，按合同总价的万分之三支付违约金。",
        "乙方未收到工程款的，每逾期一日，按合同总价的万分之三支付违约金。",
    ],
)
def test_unsure_clause_is_handled_as_before(clause):
    fields = _derived(clause)
    assert fields["interest_term"]["value"] == "违约金"
    assert fields["breach_clause_sentence"]["value"].startswith("依据合同第4.2条约定，")
    assert not any(_NOTE in str(n.get("src")) for n in fields.values())


def test_postponement_only_clause_is_handled_as_before():
    # 只说顺延、没写谁付什么：不是「只写了乙方的违约责任」，出处不变
    fields = _derived("甲方逾期付款的，工期相应顺延。")
    assert "未写具体计付标准" in fields["interest_rate_basis"]["src"]


def test_lawyer_values_are_kept():
    # 律师改过的条款：照用、照引用
    edited = {"value": _DAILY, "src": "律师人工确认修改"}
    fields = _derived(_DAILY, "每日万分之三", breach_clause_text=edited)
    assert fields["interest_term"]["value"] == "违约金" and "依据合同" in fields["breach_clause_sentence"]["value"]
    # 律师填的费率：照用，只是不引用乙方那一条、不用那一条里的上限
    clause = "乙方逾期竣工的，每逾期一日按合同总价的万分之三支付违约金，最高不超过合同总价的5%。"
    rate = {"value": "每日万分之三", "src": "律师人工确认修改"}
    fields = _derived(clause, breach_interest_rate_text=rate)
    assert fields["interest_rate_basis"]["value"] == "每日万分之三"
    assert fields["breach_clause_sentence"]["value"] == "" and fields["penalty_cap"]["value"] == ""
    # 律师填的上限照律师的
    cap = {"value": "，最高不超过欠款的10%", "src": "律师人工确认修改"}
    fields = _derived(clause, breach_interest_rate_text=rate, penalty_cap=cap)
    assert "每日万分之三" in _breach_lines(fields) and "最高不超过欠款的10%" in _breach_lines(fields)


@pytest.mark.parametrize("rate", ["每日万分之五", "甲方逾期付款的，每日万分之三", "按欠款的万分之三每日计付"])
def test_rate_from_elsewhere_is_kept_but_the_clause_is_not_quoted(rate):
    # 费率的标准与乙方那句不同，或自己写到甲方付款：不是乙方的，照用；乙方那句仍不引用
    fields = _derived(_DAILY, rate)
    assert fields["interest_rate_basis"]["value"] == rate
    assert fields["breach_clause_sentence"]["value"] == ""


def test_quoted_breach_is_still_left_to_the_lawyer():
    # 审批表引述过违约费率、合同里只抽到乙方那一条：说明合同里多半另有约定，不写成未约定
    quoted = {"value": None, "src": f"《虚构审批表.pdf》引述「每日万分之五」（{CLAUSE_QUOTED_HINT}）"}
    fields = _derived(_DAILY, breach_interest_rate_text=quoted)
    assert fields["interest_term"]["value"] is None and fields["interest_rate_basis"]["value"] is None
