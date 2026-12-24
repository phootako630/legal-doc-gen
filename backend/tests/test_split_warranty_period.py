# 质保期的月数被换行 / 空格隔开（#407）：接成一个数再推算届满日、诉请金额和质保金起算日。全部虚构数据
from datetime import date

import pytest

from app.services import derived_fields
from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import apply_derived_fields
from app.services.validators import parse_amount

_SPLIT = [
    "2\n4个月",
    "2 4个月",
    "二十\n四个月",
    "2\r\n4 个 月",
    "2　4个月",  # 全角空格
    "二\n十四个月",
    "二 十 四个月",
    "自验收合格之日起2\n4个月",
    "２\n4个月",  # 全角数字
    "２4个月",
    "2\n４个月",
]
_WHOLE = ["24个月", "24 个月", "24\n个月", "24月", "２４个月", "二十四个月", "二年", "2年", "2 年", "2\n年", "贰年", "两年"]


@pytest.fixture(autouse=True)
def _filing_day(monkeypatch):
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 12, 23))


def _case(period: str, **extra: str) -> dict:
    """验收 2026-01-10、未付款 50000 元，其中质保金 5000 元。"""
    values = {
        "total_amount": "100,000.00",
        "paid_amount": "50,000.00",
        "unpaid_amount": "50,000.00",
        "retention_unpaid_amount": "5,000.00",
        "acceptance_latest_date": "2026年1月10日",
        "warranty_period": period,
        **extra,
    }
    return {k: {"value": v, "src": "《虚构材料》"} for k, v in values.items()}


@pytest.mark.parametrize("period", _SPLIT + _WHOLE)
def test_claim_excludes_retention_not_due(period):
    claim = apply_derived_fields(_case(period))["claim_amount"]
    assert claim["value"] == "45000"
    assert "质保期至 2028年1月10日 才届满" in claim["src"] and "待核实" in claim["src"]


def test_complaint_claims_only_due_part():
    text = render_complaint(_case("2\n4个月"))
    assert "¥⚠️ 待核实：45000元" in text
    assert "届满" not in text


@pytest.mark.parametrize("period", _SPLIT + _WHOLE)
def test_retention_start_date_uses_whole_number(period):
    # 欠款就是质保金、违约金按日计：起算日 = 验收 + 24 个月的次日
    fields = _case(
        period,
        unpaid_amount="5,000.00",
        paid_amount="95,000.00",
        breach_clause_text="甲方逾期付款的，每逾期一日应向乙方支付违约金100元",
        retention_clause_text="预留合同金额5%的质保金，质保期满后无息返还",
    )
    assert apply_derived_fields(fields)["penalty_start_date"]["value"] == "2028-01-11"


@pytest.mark.parametrize(
    ("period", "expiry"),
    [
        ("第2条 12个月", "2027年1月10日"),
        ("2、12个月", "2027年1月10日"),
        ("13.1 二年", "2028年1月10日"),  # 阿拉伯数字与中文数字不会是同一个数断开的
        ("十二个月", "2027年1月10日"),
        ("十八个月", "2027年7月10日"),
        ("6个月", "2026年7月10日"),
    ],
)
def test_unsplit_period_is_read_as_before(period, expiry):
    assert expiry in apply_derived_fields(_case(period))["claim_amount"]["src"]


@pytest.mark.parametrize(
    "period",
    [
        "二\n四个月", "十\n五年", "1\n5年", "1 2年", "一 二年",
        "1 2 0个月", "1 20个月", "1 24个月", "一 二十四个月", "0 6个月", "2025 6个月", "2025 2年",
        "第2 6个月", "第 2 6个月", "第2 24个月", "第二 十八个月", "4.2 6个月", "13．1 6个月",
    ],
)
def test_ambiguous_split_is_left_to_lawyer(period):
    """分不清是断开的一个数还是两个数：不取后一段，按读不出质保期处理，诉请金额标待核实，不断言已届满。"""
    fields = _case(period, payable_ratio="100%")
    out = apply_derived_fields(fields)
    assert out["claim_amount"]["value"] == "50000"
    assert "分不清是几" in out["claim_amount"]["src"] and "待核实" in out["claim_amount"]["src"]
    text = render_complaint(fields)
    assert "质保期已经届满" not in text and "案涉电梯质保期【待补充】" in text
    # 欠款就是质保金时起算日留空，由律师填写
    debt = _case(
        period,
        unpaid_amount="5,000.00",
        paid_amount="95,000.00",
        breach_clause_text="甲方逾期付款的，每逾期一日应向乙方支付违约金100元",
        retention_clause_text="预留合同金额5%的质保金，质保期满后无息返还",
    )
    start = apply_derived_fields(debt)["penalty_start_date"]
    assert start["value"] is None and "分不清是几" in start["src"]


@pytest.mark.parametrize("retention", [None, "0.00"])
@pytest.mark.parametrize(
    ("period", "reason"),
    [
        ("13.1 24个月", "质保期数字中间有空白，分不清是几"),
        ("1 2年", "质保期数字中间有空白，分不清是几"),
        ("永久", "质保期未识别"),
        (None, "质保期未识别"),
    ],
)
def test_lawyer_ratio_below_full_claim_is_flagged(period, reason, retention):
    """未付质保金没读到（或为 0），律师选了 95%，质保期又读不出：诉请写全额但要标待核实，不能不作声。"""
    fields = _case(period, retention_unpaid_amount=retention, retention_ratio="5%")
    fields["payable_ratio"] = {"value": "95%", "src": "律师确认"}
    claim = apply_derived_fields(fields)["claim_amount"]
    assert claim["value"] == "50000"
    assert "合同总价 × 95% − 已付 = 45000" in claim["src"] and reason in claim["src"] and "待核实" in claim["src"]
    assert "合同款¥⚠️ 待核实：50000元；" in render_complaint(fields)


def test_lawyer_ratio_without_acceptance_date_is_flagged():
    # 质保期读得出、缺验收日期：同样推不出届满日
    fields = _case("24个月", retention_unpaid_amount=None, acceptance_latest_date=None)
    fields["payable_ratio"] = {"value": "95%", "src": "律师确认"}
    claim = apply_derived_fields(fields)["claim_amount"]
    assert claim["value"] == "50000"
    assert "验收日期或质保期未识别" in claim["src"] and "待核实" in claim["src"]


@pytest.mark.parametrize(
    ("period", "edits", "amount", "flagged"),
    [
        (None, {"warranty_period": "24个月"}, "45000", True),
        ("永久", {"warranty_period": "24个月"}, "45000", True),
        ("13.1 24个月", {"warranty_period": "24个月"}, "45000", True),
        (None, {"unpaid_amount": "40000", "paid_amount": "60000"}, "40000", True),
        (None, {"payable_ratio": "100%"}, "50000", False),
    ],
)
def test_claim_follows_lawyer_edits_on_review(period, edits, amount, flagged):
    """诉请金额的说明不能让它看起来像律师填的：律师在审核页改了质保期、未付款、比例，诉请金额要跟着重推。"""
    fields = _case(period, retention_unpaid_amount=None)
    fields["payable_ratio"] = {"value": "95%", "src": "律师确认"}
    assert apply_derived_fields(fields)["claim_amount"]["value"] == "50000"
    for key, value in edits.items():
        fields[key] = {"value": value, "src": "律师人工确认修改"}
    claim = apply_derived_fields(fields)["claim_amount"]
    assert parse_amount(claim["value"]) == float(amount)
    assert ("待核实" in claim["src"]) is flagged
    assert (f"合同款¥⚠️ 待核实：{amount}元；" in render_complaint(fields)) is flagged


def test_stage_matched_ratio_rounding_is_not_flagged():
    # 比例由付款节点匹配得出（差额只是四舍五入）：质保期读不出也不标
    fields = _case(
        "永久",
        total_amount="1,234,567.00",
        paid_amount="1,000,000.00",
        unpaid_amount="172,900.00",
        retention_unpaid_amount=None,
        payment_clause_text="3.1 电梯验收合格后30日内，甲方支付至合同总价的95%。3.2 余款5%为质保金，质保期满后无息返还。",
    )
    out = apply_derived_fields(fields)
    assert out["payable_ratio"]["value"] == "95%"
    assert out["claim_amount"]["value"] == "172,900.00" and "待核实" not in out["claim_amount"]["src"]
