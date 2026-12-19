# 违约金计付方式专用识别（#334 原型）单测：模型返回用 mock，覆盖原文核对、不对称组合（变体 D）各支、
# 开关关 / 没有识别结果时与改动前一致、按笔 / 按次触发（#306）优先，以及 agent 节点的调用与失败处理。
# 条款全是虚构的，取自 #334 对比试验报告与 #305 / #306 / #307 / #317–#319 / #323 / #329 一族 issue 的示例写法。
import asyncio
import copy
from unittest.mock import AsyncMock

import pytest

from app import config
from app.agent import nodes
from app.services import penalty_mode
from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import (
    LPR_INTEREST_BASIS,
    _penalty_period,
    apply_derived_fields,
    is_daily_amount_penalty,
    is_lump_sum_penalty,
)


@pytest.fixture
def mode_on(monkeypatch):
    monkeypatch.setattr(config, "PENALTY_MODE_LLM", True)


def _case(clause: str, rate: str | None = None, mode: dict | None = None) -> dict:
    """虚构案件：欠款 45000、合同总价 100000；mode 是模型返回（json_mode 解析后的 dict）。"""
    fields = {
        k: {"value": v, "src": "《合同》第3页"}
        for k, v in dict(
            breach_clause_text=clause,
            breach_interest_clause_location="第9.2条",
            total_amount="100000",
            paid_amount="55000",
            unpaid_amount="45000",
        ).items()
    }
    if rate:
        fields["breach_interest_rate_text"] = {"value": rate, "src": "《合同》第3页"}
    if mode is not None:
        fields[penalty_mode.PENALTY_MODE_KEY] = penalty_mode.result_field(mode)
    return fields


def _periodic(qty, unit, text, standard, evidence) -> dict:
    return {
        "mode": "按期",
        "period": {"qty": qty, "unit": unit, "text": text},
        "standard_text": standard,
        "evidence": evidence,
        "reason": "",
    }


def _lump(standard, evidence) -> dict:
    return {"mode": "一次性", "period": None, "standard_text": standard, "evidence": evidence, "reason": ""}


def _unsure(evidence) -> dict:
    return {"mode": "看不出", "period": None, "standard_text": None, "evidence": evidence, "reason": ""}


def _basis(fields: dict) -> dict:
    return apply_derived_fields(copy.deepcopy(fields))["interest_rate_basis"]


def _claim(fields: dict) -> str:
    text = render_complaint(copy.deepcopy(fields))
    return text.split("2、判令被告向原告支付", 1)[1].split("；", 1)[0]


# ── 原文核对 ─────────────────────────────────────────────────────────────────


_CLAUSE_DAILY = "甲方逾期付款的，应按欠款的1%向乙方支付违约金，按日累加至付清之日止。"


def test_checked_mode_is_none_when_switch_off_or_field_missing(monkeypatch):
    fields = _case(_CLAUSE_DAILY, mode=_periodic(1, "日", "按日", "欠款的1%", "按日累加"))
    assert penalty_mode.checked_mode(fields) is None  # 开关默认关
    monkeypatch.setattr(config, "PENALTY_MODE_LLM", True)
    assert penalty_mode.checked_mode(_case(_CLAUSE_DAILY)) is None  # 老案件没有识别结果


def test_checked_mode_accepts_verbatim_evidence_ignoring_whitespace(mode_on):
    # 条款原文中间断行（PDF 抽出的文字常这样）：依据片段去空白后命中即可
    clause = "甲方逾期付款的，应按欠款的1%向乙方支付违约金，按日累加\n至付清之日止。"
    mode = penalty_mode.checked_mode(
        _case(clause, mode=_periodic(1, "日", "按日", "欠款的1%", "应按欠款的1%向乙方支付违约金，按日累加至付清之日止"))
    )
    assert mode is not None and mode.mode == "按期" and (mode.qty, mode.unit) == (1, "日")


@pytest.mark.parametrize(
    "raw",
    [
        # 依据片段改写了原文（不是照抄）
        _periodic(1, "日", "按日", "欠款的1%", "按欠款百分之一按日累加"),
        # 周期原文不在依据片段里
        _periodic(1, "日", "每日", "欠款的1%", "应按欠款的1%向乙方支付违约金，按日累加至付清之日止"),
        # 标准原文不在依据片段里
        _periodic(1, "日", "按日", "欠款的2%", "应按欠款的1%向乙方支付违约金，按日累加至付清之日止"),
        # 单位不在约定的几种里、数量不是正数
        _periodic(1, "小时", "按日", "欠款的1%", "按欠款的1%向乙方支付违约金，按日累加"),
        _periodic(0, "日", "按日", "欠款的1%", "按欠款的1%向乙方支付违约金，按日累加"),
        _periodic("一", "日", "按日", "欠款的1%", "按欠款的1%向乙方支付违约金，按日累加"),
        # 一次性的标准原文不在片段里；计付方式不是三个值之一；返回不是对象
        _lump("合同总价5%", "按日累加至付清之日止"),
        {"mode": "按月", "evidence": "按日累加"},
        "按期",
    ],
)
def test_unverifiable_answers_count_as_unrecognizable(mode_on, raw):
    mode = penalty_mode.checked_mode(_case(_CLAUSE_DAILY, mode=raw))
    assert mode is not None and mode.mode == "看不出" and "核对不上" in mode.note


def test_lawyer_edit_of_clause_invalidates_old_answer(mode_on):
    # 律师在审核页改了违约条款原文：旧的依据片段在新原文里找不到，按看不出处理，不沿用旧结论
    fields = _case(_CLAUSE_DAILY, mode=_periodic(1, "日", "按日", "欠款的1%", "按日累加至付清之日止"))
    fields["breach_clause_text"] = {"value": "甲方逾期付款的，应按欠款的1%向乙方支付违约金。", "src": "律师确认修改"}
    assert penalty_mode.checked_mode(fields).mode == "看不出"


@pytest.mark.parametrize(
    ("qty", "unit", "label"),
    [(1, "日", "每日"), (1, "工作日", "每个工作日"), (2, "周", "每2周"), (0.5, "月", "每半个月"), (3, "月", "每3个月"),
     (30, "日", "每30日"), (1, "季度", "每季度")],
)
def test_period_label(qty, unit, label):
    assert penalty_mode.period_label(penalty_mode.PenaltyMode("按期", qty=qty, unit=unit)) == label


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # 没写数字的记 1
        ("每日", (1, "日")), ("每天", (1, "日")), ("按日", (1, "日")), ("逐月", (1, "月")), ("每个月", (1, "月")),
        ("/日", (1, "日")), ("0.1%/d", (1, "日")), ("按逾期天数", (1, "日")), ("一月一计", (1, "月")),
        # 中文数字、阿拉伯数字（含全角）、括注、「半个月」「一个季度」「工作日」
        ("每逾期十日", (10, "日")), ("每两周", (2, "周")), ("每半个月", (0.5, "月")), ("半个月一计", (0.5, "月")),
        ("每一个季度", (1, "季度")), ("每季", (1, "季度")), ("每逾期一个工作日", (1, "工作日")),
        ("每逾期十五（15）日", (15, "日")), ("每延误一（1）周", (1, "周")), ("超过30日", (30, "日")),
        ("每逾期１５日", (15, "日")), ("以一个月为计算周期", (1, "月")),
        # 读不出：「一个半月」只认得到「半」、本模块不换算「一百」、括注与数量不同、没有单位、几处数量不同
        ("每逾期一个半月", None), ("每一百日", None), ("每逾期十五（16）日", None), ("每期", None),
        ("每十日按日", None), (None, None),
    ],
)
def test_period_quantity_reads_text(text, expected):
    assert penalty_mode.period_quantity(text) == expected


@pytest.mark.parametrize(
    ("clause", "raw"),
    [
        # 数量对不上：「每十日」读成每 1 日（PR #341 Codex 评审）、「每两周」读成每 1 周、括注写法读成括注外的数
        ("甲方逾期付款的，每十日按欠款的1%支付违约金。",
         _periodic(1, "日", "每十日", "欠款的1%", "每十日按欠款的1%支付违约金")),
        ("甲方逾期付款的，每两周按欠款的1%支付违约金。",
         _periodic(1, "周", "每两周", "欠款的1%", "每两周按欠款的1%支付违约金")),
        ("甲方逾期付款的，每逾期十五（16）日，按欠款的1%支付违约金。",
         _periodic(15, "日", "每逾期十五（16）日", "欠款的1%", "每逾期十五（16）日，按欠款的1%支付违约金")),
        # 读不出数量：「一个半月」、「一百日」
        ("甲方逾期付款的，每逾期一个半月，按欠款的5%支付违约金。",
         _periodic(1.5, "月", "每逾期一个半月", "欠款的5%", "每逾期一个半月，按欠款的5%支付违约金")),
        ("甲方逾期付款的，每一百日按欠款的5%支付违约金。",
         _periodic(100, "日", "每一百日", "欠款的5%", "每一百日按欠款的5%支付违约金")),
        # 单位对不上：「每逾期一日」读成每月
        ("甲方逾期付款的，每逾期一日，按欠款的万分之五支付违约金。",
         _periodic(1, "月", "每逾期一日", "欠款的万分之五", "每逾期一日，按欠款的万分之五支付违约金")),
    ],
)
def test_period_text_misread_is_unverifiable(mode_on, clause, raw):
    mode = penalty_mode.checked_mode(_case(clause, mode=raw))
    assert mode is not None and mode.mode == "看不出" and "核对不上" in mode.note


def test_period_qty_misread_writes_lpr_not_daily(mode_on):
    # PR #341 Codex 评审：周期原文「每十日」、标准与依据照抄原文，模型给 qty=1。核对前写成「每日欠款的1%」（频率放大
    # 十倍）；现在核对不上 → 认不出，写了费率先写 LPR、待核实（确认单（九）第 4 题）
    fields = _case(
        "甲方逾期付款的，每十日按欠款的1%支付违约金。",
        mode=_periodic(1, "日", "每十日", "欠款的1%", "每十日按欠款的1%支付违约金"),
    )
    assert _penalty_period(fields) == "认不出"
    basis = _basis(fields)
    assert basis["value"] == LPR_INTEREST_BASIS and "核对不上" in basis["src"] and "待核实" in basis["src"]
    claim = _claim(fields)
    assert "每日" not in claim and "一年期贷款市场报价利率" in claim


# ── D：识别为按期 ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("clause", "raw", "value"),
    [
        # 按日累加（正则认不出）：按识别的周期写合同费率
        (_CLAUSE_DAILY, _periodic(1, "日", "按日", "欠款的1%", "应按欠款的1%向乙方支付违约金，按日累加至付清之日止"),
         "每日欠款的1%"),
        # #329：「每迟付一日」正则认不出
        ("甲方逾期付款的，每迟付一日，按欠款的1%支付违约金，最高不超过合同总价的10%。",
         _periodic(1, "日", "每迟付一日", "欠款的1%", "每迟付一日，按欠款的1%支付违约金"), "每日欠款的1%"),
        # #319：「半个月一计」
        ("甲方逾期付款的，按欠款的1%半个月一计支付违约金。",
         _periodic(0.5, "月", "半个月一计", "欠款的1%", "按欠款的1%半个月一计支付违约金"), "每半个月欠款的1%"),
        # #318：标准原文自带周期的照抄，不重复补周期
        ("甲方逾期付款的，按万分之五/日支付违约金。",
         _periodic(1, "日", "/日", "万分之五/日", "按万分之五/日支付违约金"), "万分之五/日"),
        # 周期原文读出的数量与识别一致（PR #341 Codex 评审后核对数量）
        ("甲方逾期付款的，每两周按欠款的1%支付违约金。",
         _periodic(2, "周", "每两周", "欠款的1%", "每两周按欠款的1%支付违约金"), "每2周欠款的1%"),
        ("甲方逾期付款的，每半个月按欠款的1%支付违约金。",
         _periodic(0.5, "月", "每半个月", "欠款的1%", "每半个月按欠款的1%支付违约金"), "每半个月欠款的1%"),
        ("甲方逾期付款的，每一个季度按欠款的3%支付违约金。",
         _periodic(1, "季度", "每一个季度", "欠款的3%", "每一个季度按欠款的3%支付违约金"), "每季度欠款的3%"),
        ("甲方逾期付款的，每逾期十日，按欠款的1%支付违约金。",
         _periodic(10, "日", "每逾期十日", "欠款的1%", "每逾期十日，按欠款的1%支付违约金"), "每10日欠款的1%"),
    ],
)
def test_periodic_rate_uses_recognized_period(mode_on, clause, raw, value):
    fields = _case(clause, mode=raw)
    assert _penalty_period(fields) == "按期"
    basis = _basis(fields)
    assert basis["value"] == value
    assert "待核实" in basis["src"] and "系统" in basis["src"] and "第3页" in basis["src"]
    assert "模型" not in basis["src"]
    assert f"按照⚠️ 待核实：{value}计至实际付清之日止" in _claim(fields)


def test_periodic_rate_keeps_cap(mode_on):
    fields = _case(
        "甲方逾期付款的，每迟付一日，按欠款的1%支付违约金，最高不超过合同总价的10%。",
        mode=_periodic(1, "日", "每迟付一日", "欠款的1%", "每迟付一日，按欠款的1%支付违约金"),
    )
    assert apply_derived_fields(copy.deepcopy(fields))["penalty_cap"]["value"] == "，最高不超过合同总价的10%"


def test_periodic_rate_already_recognized_by_regex_is_unchanged(mode_on):
    # 正则也认出按日、抽出的费率自带周期：与开关关时同一个写法
    clause, rate = "甲方逾期付款的，每逾期一日，按欠款的万分之五支付违约金。", "每日万分之五的标准"
    raw = _periodic(1, "日", "每逾期一日", "欠款的万分之五", "每逾期一日，按欠款的万分之五支付违约金")
    on = _basis(_case(clause, rate, raw))
    assert on["value"] == rate
    config.PENALTY_MODE_LLM = False
    assert _basis(_case(clause, rate, raw)) == on


def test_periodic_unit_disagreeing_with_regex_is_unrecognizable(mode_on):
    # 正则在费率旁认出按日，识别却取了条款里管结清的「按月」：冲突 → 认不出，写了费率先写 LPR、待核实（确认单（九）第 4 题）
    clause = "甲方逾期付款的，每逾期一日，按欠款的万分之五支付违约金，按月结清。"
    fields = _case(
        clause,
        "每日万分之五的标准",
        _periodic(1, "月", "按月", "欠款的万分之五", "每逾期一日，按欠款的万分之五支付违约金，按月结清"),
    )
    assert penalty_mode.checked_mode(fields).mode == "按期"  # 原文核对能过，冲突由正则否决
    assert _penalty_period(fields) == "认不出"
    basis = _basis(fields)
    assert basis["value"] == LPR_INTEREST_BASIS and "费率旁写的计算周期对不上" in basis["src"] and "待核实" in basis["src"]


def test_periodic_qty_disagreeing_with_regex_is_unrecognizable(mode_on):
    # 单位相同、数量不同：正则在费率旁认出「每逾期一日」，识别却取了管结算的「每十日」→ 冲突 → 认不出
    fields = _case(
        "甲方逾期付款的，每逾期一日，按欠款的万分之五支付违约金，每十日结算一次。",
        mode=_periodic(
            10, "日", "每十日", "欠款的万分之五", "每逾期一日，按欠款的万分之五支付违约金，每十日结算一次"
        ),
    )
    assert penalty_mode.checked_mode(fields).mode == "按期"
    assert _penalty_period(fields) == "认不出"
    basis = _basis(fields)
    assert basis["value"] == LPR_INTEREST_BASIS and "费率旁写的计算周期对不上" in basis["src"]


def test_periodic_without_any_regex_period_trace_is_unrecognizable(mode_on):
    # 正则在条款里找不到任何周期迹象（判「无」）而识别为按期：算冲突，不按识别结果写
    fields = _case(
        "甲方逾期付款的，应支付合同总价5%的违约金。",
        mode=_periodic(1, "日", "违约金", "合同总价5%", "应支付合同总价5%的违约金"),
    )
    assert _penalty_period(fields) == "认不出"
    assert _basis(fields)["value"] == LPR_INTEREST_BASIS


def test_periodic_fixed_daily_amount_when_regex_agrees(mode_on):
    # 每期固定金额：识别为每 1 日、正则也认出按日 → 按日累计（补充答复 Q6）
    fields = _case(
        "甲方每逾期付款一日，应向乙方支付违约金100元。",
        mode=_periodic(1, "日", "每逾期付款一日", "100元", "甲方每逾期付款一日，应向乙方支付违约金100元"),
    )
    assert is_daily_amount_penalty(fields)
    assert apply_derived_fields(copy.deepcopy(fields))["penalty_daily_text"]["value"] == "每日100元"


def test_periodic_fixed_amount_left_blank_when_regex_does_not_see_daily(mode_on):
    # 识别为每日，但正则只认出「逐日」（未必管着金额，PR #321 评审）：不按日累计出金额，留【待补充】
    fields = _case(
        "甲方逾期付款的，应支付违约金100元，逐日计付。",
        mode=_periodic(1, "日", "逐日", "100元", "应支付违约金100元，逐日计付"),
    )
    assert _penalty_period(fields) == "按期"
    assert not is_daily_amount_penalty(fields) and not is_lump_sum_penalty(fields)
    basis = _basis(fields)
    assert basis["value"] is None and "固定金额" in basis["src"] and "每日" in basis["src"]
    assert "按照【待补充】计至实际付清之日止" in _claim(fields)


def test_periodic_fixed_amount_by_month_left_blank(mode_on):
    # 按月计的固定金额：识别与正则一致也留【待补充】（补充答复 Q6 只定了按日）
    fields = _case(
        "甲方每逾期付款一个月，应支付违约金5000元。",
        mode=_periodic(1, "月", "每逾期付款一个月", "5000元", "甲方每逾期付款一个月，应支付违约金5000元"),
    )
    assert not is_daily_amount_penalty(fields)
    assert _basis(fields)["value"] is None


def test_periodic_daily_answer_cannot_turn_monthly_amount_into_daily(mode_on):
    # 识别取了管结清的「按日」、正则在金额旁认出的是每月：冲突 → 认不出，固定金额留【待补充】，不按日累计
    fields = _case(
        "甲方每逾期付款一个月，应支付违约金5000元，按日结清。",
        mode=_periodic(1, "日", "按日", "5000元", "甲方每逾期付款一个月，应支付违约金5000元，按日结清"),
    )
    assert penalty_mode.checked_mode(fields).mode == "按期"
    assert _penalty_period(fields) == "认不出" and not is_daily_amount_penalty(fields)
    basis = _basis(fields)
    assert basis["value"] is None and "费率旁写的计算周期对不上" in basis["src"]


# ── D：识别为一次性 ──────────────────────────────────────────────────────────


def test_lump_sum_when_regex_sees_no_period(mode_on):
    fields = _case("甲方逾期付款的，应支付合同总价5%的违约金。", mode=_lump("合同总价5%", "应支付合同总价5%的违约金"))
    assert is_lump_sum_penalty(fields)
    assert apply_derived_fields(copy.deepcopy(fields))["penalty_amount"]["value"] == 5000


@pytest.mark.parametrize(
    "clause",
    [
        # 结算族（#293 / PR #316 定为交律师）：试验里模型会自信地判一次性、两次运行还会翻
        "甲方逾期付款的，违约金为欠款的1%，按月对账结清。",
        "甲方逾期付款的，违约金为欠款的1%，按月付款。",
        "双方按日结算，逐日累计，甲方逾期付款的，应支付欠款1%的违约金。",
    ],
)
def test_lump_sum_vetoed_by_period_trace_writes_lpr(mode_on, clause):
    fields = _case(clause, mode=_lump("欠款1%" if "欠款1%" in clause else "欠款的1%", clause.split("，", 1)[1].rstrip("。")))
    assert _penalty_period(fields) == "认不出" and not is_lump_sum_penalty(fields)
    basis = _basis(fields)
    assert basis["value"] == LPR_INTEREST_BASIS
    assert "一次性" in basis["src"] and "待核实" in basis["src"]


def test_lump_sum_answer_stops_silent_daily_accrual(mode_on):
    # #323：「违约金5000元，按日计算付款期限」正则当成每日 5000 元按日累计；识别为一次性 → 冲突 → 认不出，留【待补充】
    clause = "甲方逾期付款的，应支付违约金5000元，按日计算付款期限。"
    assert is_daily_amount_penalty(_case(clause))  # 开关关：现有正则的行为
    fields = _case(clause, mode=_lump("5000元", "应支付违约金5000元"))
    assert not is_daily_amount_penalty(_case(clause, mode=_lump("5000元", "应支付违约金5000元")))
    basis = _basis(fields)
    assert basis["value"] is None and "一次性" in basis["src"]
    assert "按照【待补充】计至实际付清之日止" in _claim(fields)


# ── D：看不出、核对失败、调用失败 ─────────────────────────────────────────────


@pytest.mark.parametrize(
    ("clause", "raw", "why"),
    [
        ("甲方逾期付款的，违约金为欠款的1%，按月结算。", _unsure("违约金为欠款的1%，按月结算"), "判断不了"),
        # 没写周期的低费率（H18）：正则按一次性算，识别看不出 → 不按一次性算金额
        ("甲方逾期付款的，违约金按逾期付款额的千分之五计算。", _unsure("违约金按逾期付款额的千分之五计算"), "判断不了"),
        ("甲方逾期付款的，应支付合同总价5%的违约金。", _lump("合同总价百分之五", "应付合同总价百分之五违约金"), "核对不上"),
    ],
)
def test_unrecognizable_rate_writes_lpr(mode_on, clause, raw, why):
    fields = _case(clause, mode=raw)
    assert _penalty_period(fields) == "认不出" and not is_lump_sum_penalty(fields)
    basis = _basis(fields)
    assert basis["value"] == LPR_INTEREST_BASIS and why in basis["src"] and "确认单（九）第 4 题" in basis["src"]


def test_call_failure_is_unrecognizable_with_reason(mode_on):
    fields = _case("甲方逾期付款的，应支付合同总价5%的违约金。")
    fields[penalty_mode.PENALTY_MODE_KEY] = penalty_mode.failed_field("AI 服务暂不可用，请稍后重试")
    assert _penalty_period(fields) == "认不出"
    basis = _basis(fields)
    assert basis["value"] == LPR_INTEREST_BASIS and "AI 服务暂不可用" in basis["src"]


def test_call_failure_with_fixed_amount_left_blank(mode_on):
    fields = _case("甲方逾期付款的，应支付违约金5000元。")
    fields[penalty_mode.PENALTY_MODE_KEY] = penalty_mode.failed_field("AI 服务暂不可用")
    basis = _basis(fields)
    assert basis["value"] is None and "AI 服务暂不可用" in basis["src"]
    assert "penalty_amount" not in apply_derived_fields(copy.deepcopy(fields))


def test_clause_without_any_standard_is_unchanged(mode_on):
    # 条款没写费率也没写金额：没有可算的标准，识别结果不改变写法
    clause = "甲方逾期付款的，应承担违约责任，支付违约金。"
    on = _basis(_case(clause, mode=_unsure("支付违约金")))
    config.PENALTY_MODE_LLM = False
    assert on == _basis(_case(clause))


# ── #306 优先、开关关时与改动前一致 ────────────────────────────────────────────


@pytest.mark.parametrize(
    "raw",
    [
        _lump("合同总价5%", "甲方应按合同总价5%支付违约金"),
        _periodic(30, "日", "超过30日", "合同总价5%", "每笔款项逾期超过30日的，甲方应按合同总价5%支付违约金"),
        _unsure("每笔款项逾期超过30日的"),
    ],
)
def test_per_item_trigger_still_takes_priority(mode_on, raw):
    fields = _case("每笔款项逾期超过30日的，甲方应按合同总价5%支付违约金。", mode=raw)
    basis = _basis(fields)
    assert basis["value"] is None and "按笔 / 按次触发" in basis["src"]


_SAMPLES = [
    (_CLAUSE_DAILY, None, _periodic(1, "日", "按日", "欠款的1%", "按日累加至付清之日止")),
    ("甲方逾期付款的，违约金为欠款的1%，按月对账结清。", None, _lump("欠款的1%", "违约金为欠款的1%")),
    ("甲方逾期付款的，应支付违约金5000元，按日计算付款期限。", None, _lump("5000元", "应支付违约金5000元")),
    ("甲方逾期付款的，应支付合同总价5%的违约金。", None, _unsure("应支付合同总价5%的违约金")),
    ("甲方逾期付款的，每逾期一日，按欠款的万分之五支付违约金。", "每日万分之五的标准",
     _periodic(1, "月", "每逾期一日", "欠款的万分之五", "每逾期一日，按欠款的万分之五支付违约金")),
]


@pytest.mark.parametrize(("clause", "rate", "raw"), _SAMPLES)
def test_switch_off_ignores_stored_answer(clause, rate, raw):
    # 开关关：即使字段里有识别结果（开关打开时分析的案件），派生字段与起诉状也与没有识别结果时完全一样
    with_answer, without = _case(clause, rate, raw), _case(clause, rate)
    derived_with, derived_without = apply_derived_fields(copy.deepcopy(with_answer)), apply_derived_fields(without)
    derived_with.pop(penalty_mode.PENALTY_MODE_KEY)
    assert derived_with == derived_without
    assert render_complaint(with_answer) == render_complaint(_case(clause, rate))


@pytest.mark.parametrize(("clause", "rate", "raw"), _SAMPLES)
def test_switch_on_without_answer_matches_switch_off(mode_on, clause, rate, raw):
    # 开关打开前分析的老案件（没有识别结果）：完全走现有正则
    on = render_complaint(_case(clause, rate))
    config.PENALTY_MODE_LLM = False
    assert on == render_complaint(_case(clause, rate))


# ── agent 节点 ───────────────────────────────────────────────────────────────


def test_node_does_nothing_when_switch_off(monkeypatch):
    chat = AsyncMock()
    monkeypatch.setattr(nodes, "chat", chat)
    assert asyncio.run(nodes.penalty_mode_node({"extracted_fields": _case(_CLAUSE_DAILY)})) == {}
    chat.assert_not_called()


def test_node_skips_case_without_breach_clause(mode_on, monkeypatch):
    chat = AsyncMock()
    monkeypatch.setattr(nodes, "chat", chat)
    fields = {"total_amount": {"value": "100000", "src": "《审批表》"}}
    assert asyncio.run(nodes.penalty_mode_node({"extracted_fields": fields})) == {}
    chat.assert_not_called()


def test_node_calls_model_once_with_clause_and_stores_answer(mode_on, monkeypatch):
    raw = _periodic(1, "日", "按日", "欠款的1%", "按日累加至付清之日止")
    chat = AsyncMock(return_value=raw)
    monkeypatch.setattr(nodes, "chat", chat)
    state = {"extracted_fields": _case(_CLAUSE_DAILY)}
    update = asyncio.run(nodes.penalty_mode_node(state))
    chat.assert_awaited_once()
    messages, kwargs = chat.await_args.args[0], chat.await_args.kwargs
    assert kwargs == {"json_mode": True}
    assert messages == penalty_mode.messages(_CLAUSE_DAILY) and _CLAUSE_DAILY in messages[0]["content"]
    node = update["extracted_fields"][penalty_mode.PENALTY_MODE_KEY]
    assert node["value"] == "按期" and node["period"] == raw["period"]
    assert penalty_mode.PENALTY_MODE_KEY not in state["extracted_fields"]  # 不改输入状态


def test_node_records_failure_reason(mode_on, monkeypatch):
    monkeypatch.setattr(nodes, "chat", AsyncMock(side_effect=RuntimeError("AI 服务暂不可用，请稍后重试")))
    update = asyncio.run(nodes.penalty_mode_node({"extracted_fields": _case(_CLAUSE_DAILY)}))
    node = update["extracted_fields"][penalty_mode.PENALTY_MODE_KEY]
    assert node["failed"] and "AI 服务暂不可用" in node["src"]


def test_validate_prose_does_not_see_internal_field(monkeypatch):
    chat = AsyncMock(return_value="说明---HIGHLIGHT---")
    monkeypatch.setattr(nodes, "chat", chat)
    fields = _case(_CLAUSE_DAILY, mode=_unsure("按日累加"))
    asyncio.run(nodes._validate_prose(fields, []))
    assert penalty_mode.PENALTY_MODE_KEY not in chat.await_args.args[0][0]["content"]


def test_full_analysis_calls_model_once_and_derives_from_answer(mode_on, monkeypatch):
    # 走完整个图：抽取 → 专用识别（一次）→ 校验；审核页字段按识别结果推出，内部字段保留在字段里供生成时用
    extracted = {
        "breach_clause_text": {"value": _CLAUSE_DAILY, "src": "《安装合同.pdf》第3页"},
        "unpaid_amount": {"value": 45000, "src": "《审批表.pdf》"},
    }
    raw = _periodic(1, "日", "按日", "欠款的1%", "应按欠款的1%向乙方支付违约金，按日累加至付清之日止")
    chat = AsyncMock(side_effect=[extracted, raw, "说明\n---HIGHLIGHT---\n"])
    monkeypatch.setattr(nodes, "chat", chat)
    from app.agent.runner import run_analyze

    files = [{"filename": "安装合同.pdf", "text": _CLAUSE_DAILY, "identified_type": "合同"}]
    state = asyncio.run(run_analyze(files, True))
    assert chat.await_count == 3
    assert chat.await_args_list[1].args[0] == penalty_mode.messages(_CLAUSE_DAILY)  # 抽取之后、校验说明之前
    assert state.extracted_fields[penalty_mode.PENALTY_MODE_KEY]["value"] == "按期"
    assert state.extracted_fields["interest_rate_basis"]["value"] == "每日欠款的1%"
