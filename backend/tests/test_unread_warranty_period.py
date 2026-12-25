# 少见的质保期写法（#456）：写法明确的读对，有歧义的按读不出处理、交律师，不只读后面的短期限、不把数字读错；
# 分期返还条款里的大写数字与普通数字读法一致。全部虚构数据
from datetime import date

import pytest

from app.services import derived_fields
from app.services.cn_numerals import cn_int
from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import apply_derived_fields

_UNCLEAR = "质保期里有几段期限、小数或日期，分不清一共多久"


@pytest.fixture(autouse=True)
def _filing_day(monkeypatch):
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 12, 25))


def _case(period: str, accepted: str = "2023年8月1日", **extra: str) -> dict:
    """未付款 50000 元，其中质保金 5000 元。"""
    values = {
        "total_amount": "100,000.00",
        "paid_amount": "50,000.00",
        "unpaid_amount": "50,000.00",
        "retention_unpaid_amount": "5,000.00",
        "acceptance_latest_date": accepted,
        "warranty_period": period,
        **extra,
    }
    return {k: {"value": v, "src": "《虚构材料》"} for k, v in values.items()}


def _months(period: str) -> int | None:
    return derived_fields._warranty_months(_case(period))[0]


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("一百", 100), ("一百零五", 105), ("一百一十", 110), ("一百十二", 112), ("一百二十", 120), ("两百四十", 240),
        ("壹佰贰拾", 120), ("壹佰零伍", 105), ("贰拾肆", 24), ("拾贰", 12), ("陆", 6),
        ("二十四", 24), ("十", 10), ("两", 2), ("120", 120),
        # 分不清或不是数
        ("一百五", None), ("百二十", None), ("一百零二十", None), ("一千二百", None), ("二五", None), ("百", None),
    ],
)
def test_cn_int(text, number):
    assert cn_int(text) == number


@pytest.mark.parametrize(
    ("period", "accepted", "expiry"),
    [
        ("一百二十个月", "2023年8月1日", "2033年8月1日"),
        ("壹佰贰拾个月", "2023年8月1日", "2033年8月1日"),
        ("十年（一百二十个月）", "2023年8月1日", "2033年8月1日"),
        ("一百零八个月，每年保养两次", "2023年8月1日", "2032年8月1日"),
        ("两质保年度", "2025年8月1日", "2027年8月1日"),
        ("两个质保年度", "2025年8月1日", "2027年8月1日"),
        ("两\n质保年度", "2025年8月1日", "2027年8月1日"),
        ("两个完整的质保年度（24个月）", "2025年8月1日", "2027年8月1日"),
        ("24个自然月", "2025年8月1日", "2027年8月1日"),
        ("24 个\n自然月", "2025年8月1日", "2027年8月1日"),
        # 几段都按月写的，取第一处（#432）
        ("24个自然月，期满后1个月内返还", "2025年8月1日", "2027年8月1日"),
        ("24个质保月度，期满后一个月内返还", "2025年8月1日", "2027年8月1日"),
        ("贰拾肆个自然月", "2025年8月1日", "2027年8月1日"),
        ("24个日历月", "2025年8月1日", "2027年8月1日"),
        ("两整年", "2025年8月1日", "2027年8月1日"),
        ("两个保修年度", "2025年8月1日", "2027年8月1日"),
    ],
)
def test_clear_forms_are_read(period, accepted, expiry):
    fields = _case(period, accepted)
    claim = apply_derived_fields(fields)["claim_amount"]
    assert claim["value"] == "45000"
    assert f"质保期至 {expiry} 才届满" in claim["src"] and "待核实" in claim["src"]
    assert "届满" not in render_complaint(fields)


@pytest.mark.parametrize(
    "period",
    [
        # 前面的期限认不出，不能只读后面的短期限；几年和几个月不同的，照 #432 交律师
        "两质保年度，期满后一个月内返还", "两周年度，期满后一个月内返还", "两周年，期满后一年内返还", "两周年度免费质保，期满后一个月内返还",
        "质保年度两个，期满后一个月内返还", "质保年度为两个，期满后1个月内返还", "质保月度24个，期满后1个月内返还",
        "两个自然年，期满后一个月内返还", "至次年同期，期满后一个月内返还", "到次年同期，期满后1个月内返还", "至次年，期满后1个月内返还", "验收次年同期，期满后1个月内返还",
        # 小数点认错，还是「1、5年」
        "1·5年", "1・5年", "1•5年", "1 · 5 年", "1·5个月", "1,5年", "1，5年", "1, 5年", "质保期为1,5年，每年保养两次",
        # 年份、起算点、第几年，不是期限
        "2025年起二年", "2025年起24个月", "2025年质保二年", "2025年", "二〇二五年起二年", "25年起二年",
        "第二个月起24个月", "移交后2个月起24个月", "第一年免费，质保期二年", "第二年",
        "第一质保年度免费，质保期二年", "第2个质保年度",
    ],
)
def test_ambiguous_forms_are_left_to_lawyer(period):
    """不悄悄读错：诉请金额标待核实、写明原因，质保期句不断言已届满。"""
    fields = _case(period, payable_ratio="100%")
    claim = apply_derived_fields(fields)["claim_amount"]
    assert claim["value"] == "50000"
    assert f"但{_UNCLEAR}，" in claim["src"] and "待核实" in claim["src"]
    text = render_complaint(fields)
    assert "质保期已经届满" not in text and "案涉电梯质保期【待补充】" in text


# 「自然年」可能指日历年，不折成 12 个月
@pytest.mark.parametrize("period", ["廿四个月", "一百五个月", "一百〇五个月", "一千二百个月", "两周年度", "两个自然年"])
def test_unreadable_number_is_not_guessed(period):
    claim = apply_derived_fields(_case(period))["claim_amount"]
    assert claim["value"] == "50000" and "质保期未识别" in claim["src"] and "待核实" in claim["src"]


@pytest.mark.parametrize(
    ("period", "months"),
    [
        # 序号、条款号不是年数
        ("2、质保年限：24个月", 24), ("2 质保年限：24个月", 24), ("2质保年限：24个月", 24), ("二、质保年限为二年", 24),
        ("13.1 质保年度：24个月", 24), ("2质保年度：36个月", 36), ("2质保年度为36个月", 36), ("2质保年限36个月", 36), ("第2条质保年限24个月", 24), ("13.1 二年", 24),
        ("1、5年", 60), ("2, 24个月", 24), ("第13.1，5年", 60), ("见附件1，2年", 24),
        # 期限前面的「年 / 月」不是期限
        ("质保年度：二年", 24), ("质保年数：二年", 24), ("质保期（年）：二年", 24), ("质保期（月）：24个月", 24), ("质保年度为二年", 24),
        ("自验收合格之月起24个月", 24), ("自验收合格之月次日起24个月", 24), ("自验收合格月底起24个月", 24), ("自验收合格次年起二年", 24), ("本年度验收合格后二年", 24),
        ("自验收合格次月1日起24个月", 24), ("自验收合格当月1日起24个月", 24), ("自验收合格月起24个月", 24), ("自验收合格月份起24个月", 24),
        ("验收合格月末开始24个月", 24), ("自验收合格年初计二年", 24), ("年度维保费另计，质保期二年", 24), ("年度巡检另计，质保期二年", 24),
        ("年度费用另计，质保期二年", 24), ("每年上门两次，质保期二年", 24), ("按年上门，质保期二年", 24), ("该年度验收合格后二年", 24), ("质保期(年)：二年", 24),
        ("自年检合格之日起二年", 24), ("自年审合格之日起二年", 24), ("年度检验合格后二年", 24), ("每年保养两次，质保期二年", 24),
        ("每个月保养两次，质保期24个月", 24), ("每个月上门一次，质保期24个月", 24), ("按月保养，质保期24个月", 24), ("月度保养免费，质保期24个月", 24),
        # 期限后面的不看
        ("二年（自2025年8月1日至2027年7月31日止）", 24), ("二年（2025年起）", 24), ("二年，至次年同期", 24), ("二年起算，每一年保养两次", 24),
        ("24个月（两个年度）", 24), ("二年，第一年免费", 24), ("三年，第二年起每一年保养两次", 36),
        ("24个月，每年保养两次", 24), ("24个月，2名维保人员每年巡检", 24), ("12个月（至次年同期）", 12),
    ],
)
def test_other_forms_are_read_as_before(period, months):
    assert _months(period) == months


# ── 质保金分期返还的期限 ─────────────────────────────────────────────────────
def _staged(first: str, accepted: str = "2023年8月1日") -> dict:
    """质保金分两期、只诉第一期（支付至 98%），质保期三年。"""
    return _case(
        "三年", accepted, payable_ratio="98%", retention_ratio="5%",
        retention_clause_text=f"质保金5%分二次支付，{first}无质量问题支付3%，满叁年后无质量问题支付2%",
    )


@pytest.mark.parametrize(
    ("first", "label"),
    [
        # 只写几年或几个月、十以内的换成普通数字（「满1年」→「满一年」），其余照条款原文
        ("满壹年后", "满一年"), ("壹年期满后", "满一年"), ("满贰年后", "满二年"), ("满陆个月后", "满六个月"),
        ("满拾贰个月后", "满拾贰个月"), ("满贰拾肆个月后", "满贰拾肆个月"), ("满24个月后", "满24个月"),
        ("壹年六个月期满后", "满壹年六个月"), ("满一年陆个月后", "满一年陆个月"), ("满壹年零陆个月后", "满壹年零陆个月"),
        ("满壹年 陆个月后", "满壹年陆个月"), ("满壹年半后", "满壹年半"),
    ],
)
def test_uppercase_stage(first, label):
    node = apply_derived_fields(_staged(first))["warranty_expiry_sentence"]
    assert node["value"].endswith(f"案涉电梯质保期已经{label}") and "待核实" in node["src"]


@pytest.mark.parametrize("first", ["壹年六个月期满后", "满一年陆个月后"])
def test_uppercase_stage_not_due(first):
    node = apply_derived_fields(_staged(first, "2025年8月1日"))["warranty_expiry_sentence"]
    assert node["value"] == "" and "质保期到 2027年2月1日 才满" in node["src"]


def test_hundred_months_stage_is_read_whole():
    node = apply_derived_fields(_staged("一百二十个月期满后"))["warranty_expiry_sentence"]
    assert node["value"] == "" and "质保期到 2033年8月1日 才满一百二十个月" in node["src"]


@pytest.mark.parametrize("first", ["满壹年陆个月内", "满壹年半个月内", "1·5年期满后", "1,5年期满后", "廿四个月期满后"])
def test_ambiguous_stage_is_left_to_lawyer(first):
    node = apply_derived_fields(_staged(first))["warranty_expiry_sentence"]
    assert node["value"].endswith("质保期【待补充】") and "待核实" in node["src"]
