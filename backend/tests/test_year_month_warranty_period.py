# 质保期写成「几年几个月」「几年半」「1.5年」（#432）：折成完整的月数再推算届满日、诉请金额、质保期句和质保金起算日；
# 同一期限写两遍的不相加，分不清的按读不出处理、由律师核对。全部虚构数据
import re
from datetime import date

import pytest

from app.services import derived_fields
from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import apply_derived_fields

_EIGHTEEN = [
    "一年六个月", "1年6个月", "１年６个月", "1年6月", "一年零六个月", "1年零6个月", "1年又6个月", "一年加六个月", "一年另6个月",
    "1 年 6 个 月", "一年\n六个月", "1年6\n个月", "1年\n零 6个月", "一年零\n六个月",
    "一年半", "1年半", "１年半", "1 年 半", "一年\n半", "1.5年", "１．５年", "1.5 年",
    "验收合格后一年六个月", "自验收合格之日起1年6个月内", "一年半（自验收合格之日起算）", "验收合格后1.5年内",
    "第2条 1年6个月", "2、1年6个月", "13.1 一年六个月", "第1条 一年半",
    # 同一期限写两遍
    "一年六个月（自2025年8月1日至2027年1月31日止）", "一年半，至２０２７年１月３１日止", "18个月（自 2025 年 8 月 1 日起）",
    "一年六个月（18个月）", "18个月（一年六个月）", "一年半（即18个月）", "1.5年（18个月）",
]

_UNCLEAR = "质保期里有几段期限、小数或日期，分不清一共多久"


@pytest.fixture(autouse=True)
def _filing_day(monkeypatch):
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 12, 23))


def _case(period: str, **extra: str) -> dict:
    """验收 2025-08-01、未付款 50000 元，其中质保金 5000 元：满 12 个月已届满，满 18 个月未届满。"""
    values = {
        "total_amount": "100,000.00",
        "paid_amount": "50,000.00",
        "unpaid_amount": "50,000.00",
        "retention_unpaid_amount": "5,000.00",
        "acceptance_latest_date": "2025年8月1日",
        "warranty_period": period,
        **extra,
    }
    return {k: {"value": v, "src": "《虚构材料》"} for k, v in values.items()}


def _penalty_start(period: str) -> dict:
    """欠款就是质保金、违约金按日计：起算日 = 验收 + 质保期的次日。"""
    fields = _case(
        period,
        unpaid_amount="5,000.00",
        paid_amount="95,000.00",
        breach_clause_text="甲方逾期付款的，每逾期一日应向乙方支付违约金100元",
        retention_clause_text="预留合同金额5%的质保金，质保期满后无息返还",
    )
    return apply_derived_fields(fields)["penalty_start_date"]


def _expiry_note(period: str) -> str:
    return apply_derived_fields(_case(period))["claim_amount"]["src"]


@pytest.mark.parametrize("period", _EIGHTEEN)
def test_year_and_month_are_read_whole(period):
    claim = apply_derived_fields(_case(period))["claim_amount"]
    assert claim["value"] == "45000"
    assert "质保期至 2027年2月1日 才届满" in claim["src"] and "待核实" in claim["src"]
    assert _penalty_start(period)["value"] == "2027-02-02"


@pytest.mark.parametrize("period", ["壹佰贰拾个月", "贰（2）年", "24（贰拾肆）个月"])
def test_unreadable_numerals_are_left_to_lawyer(period):
    # 不只读后半截（「壹佰贰拾个月」不是 20 个月）
    claim = apply_derived_fields(_case(period))["claim_amount"]
    assert claim["value"] == "50000" and "待核实" in claim["src"]


def test_complaint_does_not_say_expired():
    text = render_complaint(_case("一年六个月"))
    assert "¥⚠️ 待核实：45000元" in text
    assert "届满" not in text


@pytest.mark.parametrize(
    ("period", "expiry"),
    [
        ("两年半", "2028年2月1日"),
        ("2.5年", "2028年2月1日"),
        ("二年零六个月", "2028年2月1日"),
        ("半年", "2026年2月1日"),
        ("验收合格后半年", "2026年2月1日"),
        ("0.5年", "2026年2月1日"),
        ("一年十一个月", "2027年7月1日"),
        ("一年零十一个月", "2027年7月1日"),
        # 大写数字
        ("壹年", "2026年8月1日"),
        ("壹年（12个月）", "2026年8月1日"),
        ("壹年（1年）", "2026年8月1日"),
        ("壹拾贰个月", "2026年8月1日"),
        ("贰年", "2027年8月1日"),
        ("贰拾肆个月", "2027年8月1日"),
        ("两年（贰拾肆个月）", "2027年8月1日"),
        ("壹年陆个月", "2027年2月1日"),
        ("壹年六个月", "2027年2月1日"),
        ("壹年半", "2027年2月1日"),
    ],
)
def test_other_year_month_forms(period, expiry):
    assert expiry in _expiry_note(period)


@pytest.mark.parametrize(
    ("period", "expiry"),
    [
        # 同一期限写两遍：不相加
        ("一年（12个月）", "2026年8月1日"),
        ("一年12个月", "2026年8月1日"),
        ("二年即24个月", "2027年8月1日"),
        ("24个月（二年）", "2027年8月1日"),
        ("24个月或二年", "2027年8月1日"),
        # 序号、条款号不是年数、月数的一部分
        ("13.1 二年", "2027年8月1日"),
        ("13.1. 2年", "2027年8月1日"),
        ("13.1. 5年", "2030年8月1日"),
        ("1. 2年", "2027年8月1日"),
        ("4. 24个月", "2027年8月1日"),
        ("2、12个月", "2026年8月1日"),
        ("第2条 12个月", "2026年8月1日"),
        # 只写年或只写月的多处期限，取第一处
        ("三年，其中部件一年", "2028年8月1日"),
        ("二年（730天）", "2027年8月1日"),
        # 期限后面写着起止日期
        ("二年（自2025年8月1日至2027年7月31日止）", "2027年8月1日"),
        ("二年（自验收合格之日2025年8月1日起）", "2027年8月1日"),
        ("24个月，至2027年8月1日止", "2027年8月1日"),
        ("2\n4个月（自2025年8月1日至2027年7月31日止）", "2027年8月1日"),
        ("24 个月（自2025年8月1日起）", "2027年8月1日"),
        ("2 年（自2025年8月1日至2027年7月31日止）", "2027年8月1日"),
        ("二年（自2025年8月起）", "2027年8月1日"),
        ("二年（自2025年8月1日至2027年7月）", "2027年8月1日"),
        ("一年（自2025年8月1日至次年7月31日）", "2026年8月1日"),
        # 「次月」「每年」「年限」里的年、月不是期限
        ("24个月，每年6月检测", "2027年8月1日"),
        ("一年（自2025年1月1日至当年12月31日）", "2026年8月1日"),
        ("二年（自验收合格次月起算）", "2027年8月1日"),
        ("自验收合格次月起二年", "2027年8月1日"),
        ("24个月，每年保养一次", "2027年8月1日"),
        ("二年，每个月保养两次", "2027年8月1日"),
        ("质保年限为24个月", "2027年8月1日"),
        ("自验收合格当月起二年，按月保养，含年检、年度检测", "2027年8月1日"),
        # 「两个年度」就是两年
        ("两个年度", "2027年8月1日"),
        ("24个月（两个年度）", "2027年8月1日"),
        ("两个年度，每月保养一次", "2027年8月1日"),
        ("两个年度（自2025年8月1日至2027年7月31日止）", "2027年8月1日"),
        ("二年，每个年度保养12次", "2027年8月1日"),
        # 数量后面的「每年」「10个工作日」不是「两个质保年度」一类
        ("24个月，2个人每年保养", "2027年8月1日"),
        ("24个月，10个工作日内年检", "2027年8月1日"),
        # 「加装」「再次验收」「延期」不是相加
        ("24个月，加装部件、再次验收及甲方延期的除外", "2027年8月1日"),
        ("质保期二年，自加装电梯验收合格之日起24个月", "2027年8月1日"),
        ("二年（自加装电梯验收合格之日起二年）", "2027年8月1日"),
        ("质保期延长至二年", "2027年8月1日"),
    ],
)
def test_other_forms_are_read_as_before(period, expiry):
    assert expiry in _expiry_note(period)


@pytest.mark.parametrize(
    "period",
    [
        # 年、月之间夹着别的字，又不是写两遍
        "质保年限自次年8月起", "一年，次年6个月", "壹年度六个月", "质保年限自2025年8月1日起二年",
        "一年，六个月", "一年或六个月", "六个月至一年", "1年（6个月）", "一年至一年六个月", "1年+6个月",
        "二年，每6个月保养一次", "三年，其中部件6个月", "1.5年或2年", "二年，加装部分一年", "年度六个月",
        # 「两个年度」后面另有短期限，不能只取后面那段
        "两个年度，质保期满后一个月内返还", "质保期为二个年度（自验收合格之日起），期满后三个月内返还",
        "两个年度，再延长半年", "两个年检周期，期满后1个月内返还", "贰个年度，期满后壹个月内返还",
        "两个年度半", "两个年度半（自2025年8月1日起）", "两个年度零15天（自2025年8月1日起）",
        "两个质保年度，期满后一个月内返还", "两个完整的质保年度，期满后一个月内返还", "两整年度，期满后一个月内返还",
        # 小数接出来不是整月，或分不清是小数还是序号
        "1.2年", "1.5个月", "2.12个月", "2．12个月", "1. 5年", "1.\n5年", "13.1.5年", "13.1.2年", "1.5年6个月", "一点五年",
        "1. 1年6个月", "1 1年6个月", "1年1 0个月",
        # 后面还有零头，或没写完整
        "一年零15天", "一年六个月15天", "一年半个月", "一年两个半月", "1年6个半月", "十二个月半", "一年又半年", "1年6个", "1年6",
        "1年18个月", "第一年6个月", "一年半数返还",
        # 有连接字是相加，不是写了两遍
        "1年加12个月", "一年零12个月", "一年另12个月", "一年，另加12个月", "半年，另延长半年", "半年后再延长半年",
        "一年半，延长一年半", "1.5年+1.5年", "二年，另延长二年", "12个月，延长12个月",
        "一年加质保一年", "一年再续一年", "1年+质保1年", "1+1年", "1＋1年", "12个月，再加12个月",
        # 不是期限：保养周期、上下半年；「半年」只是数的一部分
        "每半年保养一次", "前半年", "上半年", "下半年", "大半年", "一个半年",
        # 前面的年数读不出来，不能只读月数
        "两周年六个月",
        # 日期写在期限前面，或日期前后的期限不一样
        "一年，自2025年8月1日起六个月", "2025年6月起至2027年8月1日止二年",
        "2025年6月1日起", "2025年6月起24个月", "自2025年8月1日起二年", "自2025年8月1日起一年半", "8月1日起二年",
        "质保年限自2025年8月1日起二年",
        "25年6月1日起一年", "二〇二五年六月一日起二年", "二零二五年六月一日起一年六个月",
    ],
)
def test_ambiguous_period_is_left_to_lawyer(period):
    """分不清的不取其中一段：诉请金额标待核实，质保期句不断言已届满，质保金起算日留空，都写明原因。"""
    fields = _case(period, payable_ratio="100%")
    claim = apply_derived_fields(fields)["claim_amount"]
    assert claim["value"] == "50000"
    assert f"但{_UNCLEAR}，" in claim["src"] and "待核实" in claim["src"]
    text = render_complaint(fields)
    assert "质保期已经届满" not in text and "案涉电梯质保期【待补充】" in text
    start = _penalty_start(period)
    assert start["value"] is None and f"但{_UNCLEAR}，" in start["src"]


# ── 质保金分期返还的期限 ─────────────────────────────────────────────────────
def _staged(first: str) -> dict:
    """质保金分两期、只诉第一期（支付至 98%），质保期三年。"""
    return _case(
        "三年",
        payable_ratio="98%",
        retention_ratio="5%",
        retention_clause_text=f"质保金5%分二次支付，{first}无质量问题支付3%，满三年后无质量问题支付2%",
    )


@pytest.mark.parametrize("first", ["满一年六个月后", "满1年6个月后", "满一年 6 个 月后", "满一年半后", "满1.5年后", "满1年6月后", "满一年六个月后十日内", "一年六个月期满后", "一年6月期满后",
                                   "满一年零六个月后", "满一年另六个月后", "满1年6月时", "满1年6月之日起", "满一年六个月，十日内", "满一年 半后"])
def test_stage_with_year_and_month(monkeypatch, first):
    node = apply_derived_fields(_staged(first))["warranty_expiry_sentence"]
    assert node["value"] == "" and "质保期到 2027年2月1日 才满" in node["src"]
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2027, 2, 1))
    label = "满" + re.sub(r"^满|(期满)?(后|时|之日起|，)(十日内)?$| ", "", first)
    assert apply_derived_fields(_staged(first))["warranty_expiry_sentence"]["value"].endswith(f"案涉电梯质保期已经{label}")


@pytest.mark.parametrize(
    "first",
    [
        # 满一年后六个月内，还是满一年半，分不清
        "满一年六个月内", "满一年六个月 内", "满一年六个月以内", "满一年六个月之内", "满一年六个月的期限内", "满1年6月内",
        "满一年半个月内", "满一年半月内", "满一年半年后", "满一年又半年后", "满一年六个半月后",
        "13.2.5年期满后", "13.2.12个月期满后", "1.5年期满后",  # 分不清序号、条款号与小数
    ],
)
def test_ambiguous_stage_is_left_to_lawyer(first):
    node = apply_derived_fields(_staged(first))["warranty_expiry_sentence"]
    assert node["value"].endswith("质保期【待补充】") and "待核实" in node["src"]


@pytest.mark.parametrize("lead", ["", "满5年后付清。"])  # 前面另写着期限的：不能少取一期，拿别的期限凑数
@pytest.mark.parametrize("last", ["；2.5年期满后", "； 2.5年期满后", "；\n　　2.5年期满后", "，2.5年期满后", "；2.36个月期满后"])
def test_item_number_is_not_part_of_stage_period(last, lead):
    # 「2.5年」：第 2 项、5 年，不是两年半
    clause = f"质保金分两期，{lead}1.满2年后支付3%{last}支付2%"
    fields = _case("三年", payable_ratio="100%", retention_ratio="5%", retention_clause_text=clause)
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"].endswith("质保期【待补充】") and "待核实" in node["src"]


@pytest.mark.parametrize(
    "first",
    [
        "满一年后", "满1年后", "满一年内", "满一年30日内", "满一年5月31日前", "满一年半数返还，", "满一年半价款", "满1年1 0个月后",
        "13.2 1年期满后", "13.1.一年期满后",
    ],
)
def test_whole_year_stage_is_read_as_before(first):
    assert apply_derived_fields(_staged(first))["warranty_expiry_sentence"]["value"].endswith("质保期已经满一年")
