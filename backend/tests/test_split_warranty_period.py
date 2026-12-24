# 质保期的月数被换行 / 空格隔开（#407）：接成一个数再推算届满日、诉请金额和质保金起算日。全部虚构数据
from datetime import date

import pytest

from app.services import derived_fields
from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import apply_derived_fields

_SPLIT = [
    "2\n4个月",
    "2 4个月",
    "二十\n四个月",
    "2\r\n4 个 月",
    "2　4个月",  # 全角空格
    "二\n十四个月",
    "二 十 四个月",
    "自验收合格之日起2\n4个月",
]
_WHOLE = ["24个月", "24 个月", "24\n个月", "24月", "二十四个月", "二年", "2年", "2 年", "2\n年", "贰年", "两年"]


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
        # 两个本来独立的数不接，照旧读后一个
        ("1 2年", "2028年1月10日"),
        ("2025 2年", "2028年1月10日"),
        ("1 24个月", "2028年1月10日"),
        ("一 二年", "2028年1月10日"),
        ("一 二十四个月", "2028年1月10日"),
        ("第2 24个月", "2028年1月10日"),
        ("第2条 12个月", "2027年1月10日"),
        ("第2 6个月", "2026年7月10日"),
        ("第二 十八个月", "2027年7月10日"),
        ("2025 6个月", "2026年7月10日"),
        ("4.2 6个月", "2026年7月10日"),
        ("十二个月", "2027年1月10日"),
        ("十八个月", "2027年7月10日"),
        ("6个月", "2026年7月10日"),
    ],
)
def test_separate_numbers_are_not_joined(period, expiry):
    assert expiry in apply_derived_fields(_case(period))["claim_amount"]["src"]
