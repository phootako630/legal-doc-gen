# 付款节点匹配（确认单（五）第 3 题 + 律师反馈「支付至 95%」）：解析、比例匹配、欠款节点引用。虚构数据。
import asyncio

import pytest

from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import PAYABLE_FROM_STAGES, apply_derived_fields
from app.services.payment_nodes import (
    match_cumulative,
    owed_stages,
    parse_payment_stages,
)
from app.services.validators import check_payment_progress

# 定金 5% → 排产 25% → 提货 55% → 验收移交付至 95% → 余款 5%（质保期满后支付）
SALE_CLAUSE = (
    "7.3 甲方自合同签订生效后十五天内向乙方支付本合同总价(除运输费外)的5%作为定金，"
    "此款在每批货款付到85%时直接抵扣货款。"
    "7.4 甲方通知乙方排产时，甲方按排产需求计划支付对应每批总价的25%作为排产款。"
    "7.5 甲方在发货前十五天支付该批次电梯总价的55%作为提货款。"
    "7.6 每批电梯验收合格后，乙方应向甲方移交电梯设备，甲方在收到移交文件后一个月内，"
    "向乙方付至该批次总货款的95%(含前期已支付的定金)。"
    "7.8 余款5%在免费质保期(24个月)满后十五个工作日内甲方支付乙方余下全部货款(无息)。"
)


def _f(**kw):
    return {k: {"value": v, "src": "《审批表》"} for k, v in kw.items()}


def _case(clause, total, paid, unpaid, **extra):
    fields = _f(total_amount=total, paid_amount=paid, unpaid_amount=unpaid, **extra)
    fields["payment_clause_text"] = {"value": clause, "src": "《合同》第七条"}
    fields["payment_clause_location"] = {"value": "第七条", "src": "《合同》"}
    fields["payment_clause_summary"] = {"value": "AI 归纳的付款条款", "src": "AI 归纳，待核实"}
    return fields


# ── 解析 ──────────────────────────────────────────────────────────────────────
def test_parse_stages_cumulative_and_stage_ratios():
    stages = parse_payment_stages(SALE_CLAUSE)
    assert [(s.no, s.start, s.end) for s in stages] == [
        ("7.3", 0, 5), ("7.4", 5, 30), ("7.5", 30, 85), ("7.6", 85, 95), ("7.8", 95, 100),
    ]  # 「付到85%时」是抵扣条件，不算累计节点


def test_guarantee_percentage_and_day_counts_are_not_payments():
    clause = (
        "4.2.1、预付款：甲方向乙方支付安装总金额的50%；"
        "4.2.2、验收款：验收合格后25个工作日内，甲方向乙方支付安装总金额的40%的验收款；"
        "4.2.3、结算款：办理结算完成后25个工作日内，甲方向乙方支付至安装结算金额的100%，"
        "同时乙方向甲方开具安装结算金额5%的银行质保保函。"
    )
    assert [(s.no, s.end) for s in parse_payment_stages(clause)] == [
        ("4.2.1", 50), ("4.2.2", 90), ("4.2.3", 100),
    ]


def test_items_after_ellipsis_and_semicolon_sub_stages():
    clause = "3.1 本合同所订货物分期付款……3.2 交货前甲方支付本批货物价款的20%。3.3 验收后支付至100%。"
    assert [s.no for s in parse_payment_stages(clause)] == ["3.2", "3.3"]
    items = "1. 进度款：安装进场后，支付合同总价的20%；安装完成后，30个工作日内支付合同总价的60%；\n2. 验收款：验收合格后支付合同总价的20%。"
    stages = parse_payment_stages(items)
    assert [(s.no, s.end) for s in stages] == [("1", 20), ("1", 80), ("2", 100)]
    assert stages[1].text == "安装完成后，30个工作日内支付合同总价的60%"
    fields = apply_derived_fields(_case(items, 1000000, 700000, 300000))
    assert fields["payment_cite_location"]["value"] == "第七条第1项、第2项"


def test_parse_gives_up_when_ratios_exceed_total():
    assert parse_payment_stages("1、支付合同总价的60%；2、支付合同总价的60%。") == []
    assert parse_payment_stages("验收合格后按月支付工程款。") == []
    # 只抽到最后一期：累计到不了 100%，不拿来匹配（免得把原来正确的 100% 变成待补充）
    assert parse_payment_stages("验收合格后支付合同总价的20%。") == []


def test_penalty_percentage_is_not_a_payment_stage():
    clause = "1、验收前支付合同总价的90%；2、结算后支付至100%；甲方逾期支付的，按欠款的0.05%每日支付违约金。"
    assert [s.end for s in parse_payment_stages(clause)] == [90, 100]


def test_owed_stages_span_partial_and_retention():
    stages = parse_payment_stages(SALE_CLAUSE)
    assert match_cumulative(stages, 100).no == "7.8"
    assert [s.no for s in owed_stages(stages, 92.39, 100)] == ["7.6", "7.8"]
    assert match_cumulative(stages, 85.37) is None


# ── 派生字段 ──────────────────────────────────────────────────────────────────
def test_paid_plus_unpaid_matches_last_node_cites_owed_items_verbatim():
    fields = apply_derived_fields(_case(SALE_CLAUSE, "1,000,000.00", "923,900.00", "76,100.00"))
    assert fields["payable_ratio"]["value"] == "100%"
    assert fields["payable_ratio"]["src"].startswith(PAYABLE_FROM_STAGES)
    assert fields["payment_cite_location"]["value"] == "第7.6条、第7.8条"
    text = fields["payment_cite_text"]["value"]
    assert text.startswith("“每批电梯验收合格后") and text.endswith("余下全部货款(无息)”")
    assert "待核实" in fields["payment_cite_text"]["src"]


def test_due_ratio_95_matches_node_and_skips_retention_question():
    # 律师反馈：本次欠款只需付至 95%，原来默认写成 100%
    clause = (
        "1、预付款：支付合同总价的5%；2、排产款：支付合同总价的5%；3、发货款：支付合同总价的60%；"
        "4、验收款：验收合格后支付合同总价的25%；5、质保金：质保期满后支付合同总价的5%。"
    )
    raw = _case(clause, 1000000, 700000, 250000, retention_ratio="5%", retention_clause_text="质保金5%，质保期满后支付")
    # 正常图里 retention 在派生字段之前运行：用未派生的原始字段调用，比例已对上节点就不暂停
    assert _retention_asks(raw) == []
    fields = apply_derived_fields(raw)
    assert fields["payable_ratio"]["value"] == "95%"
    assert fields["payment_cite_location"]["value"] == "第七条第4项"
    assert fields["payment_cite_text"]["value"] == "“验收合格后支付合同总价的25%”"  # 小标题「验收款：」不抄


def _retention_asks(fields):
    from app.agent import nodes

    asked = []

    def fake_interrupt(payload):
        asked.append(payload)
        return {}

    orig = nodes.interrupt
    nodes.interrupt = fake_interrupt
    try:
        asyncio.run(nodes.retention_node({"extracted_fields": fields}))
    finally:
        nodes.interrupt = orig
    return asked


def test_unmatched_ratio_with_retention_still_asks_lawyer():
    clause = "1、支付合同总价的70%；2、验收后支付至95%；3、质保金：质保期满后支付合同总价的5%。"
    raw = _case(clause, 1000000, 600000, 250000, retention_ratio="5%", retention_clause_text="质保金5%，质保期满后支付")
    asked = _retention_asks(raw)
    assert asked and asked[0]["pending"]["field_keys"] == ["payable_ratio"]


def test_unmatched_ratio_with_guarantee_only_left_blank_without_asking():
    # 合同的 5% 只是乙方另开的银行质保保函、比例又对不上节点：不暂停问质保金，也不写 100%，留空并说明原因
    clause = "1、支付合同总价的70%；2、验收后支付至95%；3、结算后支付至100%。"
    guarantee = "乙方向甲方开具合同总价5%的银行质保保函"
    raw = _case(clause, 1000000, 600000, 250000, retention_ratio="5%", retention_clause_text=guarantee)
    assert _retention_asks(raw) == []
    node = apply_derived_fields(raw)["payable_ratio"]
    assert node["value"] is None
    assert "手动核对" in node["src"]


def test_retention_amount_without_ratio_pays_full_for_review_without_asking():
    # 质保金条款只写了金额、没有比例，付款节点又拆不出：不暂停，写 100%、标待核实
    raw = _case("验收合格后付清全部款项。", 1000000, 900000, 100000,
                retention_clause_text="质保金人民币50000元，质保期满后支付")
    assert _retention_asks(raw) == []
    node = apply_derived_fields(raw)["payable_ratio"]
    assert node["value"] == "100%" and "待核实" in node["src"]


def test_guarantee_under_retention_heading_is_not_a_payment():
    clause = "1、验收后支付至合同总价的95%；2、质保金：乙方向甲方开具合同总价5%的银行质保保函。"
    assert parse_payment_stages(clause) == []  # 保函不算付款，累计到不了 100%，不拿来匹配
    fields = apply_derived_fields(_case(clause, 1000000, 950000, 50000))
    assert "保函" not in str(fields["payment_cite_text"]["value"])
    # 同一节点里保函之外还有真实付款义务时照常解析
    real = "1、支付合同总价的95%；2、乙方提交合同总价5%的银行保函后15日内甲方支付合同总价的5%。"
    assert [s.end for s in parse_payment_stages(real)] == [95, 100]
    # 余款在前、保函只是付款前提的写法也照常解析
    remainder = "1、验收后甲方向乙方支付至合同总价的95%；2、余款5%在甲方收到乙方银行质保保函后支付。"
    assert [s.end for s in parse_payment_stages(remainder)] == [95, 100]
    assert apply_derived_fields(_case(remainder, 1000000, 700000, 250000))["payable_ratio"]["value"] == "95%"


def test_matched_ratio_keeps_source_risk_in_complaint():
    from app.services.complaint_renderer import render_complaint

    clause = "1、支付合同总价的70%；2、验收后支付至95%；3、质保期满后支付合同总价的5%。"
    for note in ("《合同》第七条（原文未找到，待核实）", "《合同》第七条（OCR识别，待核实）"):
        fields = _case(clause, 1000000, 700000, 250000)
        fields["payment_clause_text"]["src"] = note
        apply_derived_fields(fields)
        assert fields["payable_ratio"]["value"] == "95%"
        assert "待核实" in fields["payable_ratio"]["src"] or "请核实" in fields["payable_ratio"]["src"]
        text = render_complaint(fields, template="支付至{{payable_ratio}}合同款")
        assert text == "支付至⚠️ 待核实：95%合同款"


def test_unmatched_ratio_left_for_lawyer_with_reason():
    clause = "1、支付合同总价的5%；2、支付合同总价的5%；3、支付合同总价的60%；4、支付合同总价的25%；5、支付合同总价的5%。"
    fields = apply_derived_fields(_case(clause, 1000000, 600000, 250000))
    node = fields["payable_ratio"]
    assert node["value"] is None
    assert "85%" in node["src"] and "手动核对" in node["src"] and "5%、10%、70%、95%、100%" in node["src"]
    # 对不上时不按节点引用，退回 AI 归纳与原条款位置
    assert fields["payment_cite_text"]["value"] == "AI 归纳的付款条款"
    assert fields["payment_cite_location"]["value"] == "第七条"
    check = check_payment_progress(1000000, 600000, 250000, clause)
    assert check.passed and check.needs_review and "手动核对" in check.message


def test_no_parsable_nodes_keeps_previous_behaviour():
    fields = apply_derived_fields(_case("验收合格后付清全部款项。", 1000000, 900000, 100000))
    assert fields["payable_ratio"]["value"] == "100%"
    assert fields["payment_cite_text"]["value"] == "AI 归纳的付款条款"
    assert not check_payment_progress(1000000, 900000, 100000, "验收合格后付清全部款项。").applicable


@pytest.mark.parametrize("summary", ["。", " ", "1.", "\u200b"])
def test_summary_without_any_word_falls_back_to_original_text(summary):
    # 归纳里没有一个文字，等于没有归纳：同样写付款条款原文（确认单第 8 题）
    from app.services.complaint_renderer import render_complaint

    fields = _case("验收合格后付清全部款项。", 1000000, 900000, 100000)
    fields["payment_clause_summary"]["value"] = summary
    assert render_complaint(fields, template="约定，{{payment_cite_text}}。") == "约定，验收合格后付清全部款项。"


def test_ocr_payment_clause_keeps_review_mark_on_citation():
    fields = _case(SALE_CLAUSE, 1000000, 923900, 76100)
    fields["payment_clause_text"]["src"] = "《合同》第七条（OCR识别，待核实）"
    apply_derived_fields(fields)
    assert "OCR" in fields["payment_cite_location"]["src"]
    assert "OCR" in fields["payment_cite_text"]["src"]


def test_lawyer_edit_is_kept():
    fields = _case(SALE_CLAUSE, 1000000, 923900, 76100)
    fields["payment_cite_text"] = {"value": "律师改写的付款条款", "src": "律师修改"}
    apply_derived_fields(fields)
    assert fields["payment_cite_text"]["value"] == "律师改写的付款条款"


# ── 表格形式的付款条款（律师反馈：付款条款写在表格里，OCR 输出 Markdown / HTML 表格）──────
MD_TABLE = """付款方式如下表：
| 序号 | 付款节点 | 付款比例 | 付款条件 |
|---|---|---|---|
| 1 | 预付款 | 30% | 合同签订后7日内 |
| 2 | 到货款 | 40% | 设备到货验收后15日内 |
| 3 | 验收款 | 25% | 政府验收合格后30日内 |
| 4 | 质保金 | 5% | 质保期满后无息支付 |
"""

HTML_TABLE = (
    "<table><tr><td>期次</td><td>付款条件</td><td>累计付款比例</td></tr>"
    "<tr><td>第1期</td><td>进场后支付</td><td>20%</td></tr>"
    "<tr><td>第2期</td><td>安装完成后支付</td><td>80%</td></tr>"
    "<tr><td>第3期</td><td>验收合格、办理结算后支付</td><td>100%</td></tr></table>"
)


def test_markdown_table_rows_are_stages():
    stages = parse_payment_stages(MD_TABLE)
    assert [(s.no, s.start, s.end) for s in stages] == [("1", 0, 30), ("2", 30, 70), ("3", 70, 95), ("4", 95, 100)]
    assert stages[2].text == "验收款，25%，政府验收合格后30日内"


def test_html_table_with_cumulative_column():
    stages = parse_payment_stages(HTML_TABLE)
    assert [(s.no, s.end) for s in stages] == [("1", 20), ("2", 80), ("3", 100)]


def test_table_with_penalty_row_and_incomplete_table():
    with_penalty = MD_TABLE + "| 5 | 逾期付款违约金 | 0.05% | 每日按欠款计 |\n"
    assert [s.end for s in parse_payment_stages(with_penalty)][-1] == 100
    partial = "| 序号 | 付款比例 |\n|---|---|\n| 1 | 30% |\n| 2 | 40% |\n"
    assert parse_payment_stages(partial) == []  # 只抽到部分行：累计不到 100%，不拿来匹配


def test_table_clause_matches_and_cites_owed_rows():
    fields = apply_derived_fields(_case(MD_TABLE, 1000000, 800000, 150000))  # 已付 80%，付至 95%
    assert fields["payable_ratio"]["value"] == "95%"
    assert fields["payment_cite_location"]["value"] == "第七条第3项"
    assert fields["payment_cite_text"]["value"] == "“验收款，25%，政府验收合格后30日内”"


def test_table_total_row_is_not_a_stage():
    md = MD_TABLE + "| 合计 |  | 100% |  |\n"
    assert [s.end for s in parse_payment_stages(md)] == [30, 70, 95, 100]
    html = HTML_TABLE.replace("</table>", "<tr><td>总计</td><td></td><td>100%</td></tr></table>")
    assert [s.end for s in parse_payment_stages(html)] == [20, 80, 100]


def test_table_guarantee_row_is_not_a_payment():
    table = "| 节点 | 比例 | 条件 |\n|---|---|---|\n| 验收款 | 95% | 验收后支付 |\n| 银行质保保函 | 5% | 乙方向甲方开具保函 |\n"
    assert parse_payment_stages(table) == []  # 保函不算付款，累计到不了 100%，交律师核对
    fields = apply_derived_fields(_case(table, 1000000, 950000, 50000))
    assert "保函" not in str(fields["payment_cite_text"]["value"])
    paid_after = table.replace("乙方向甲方开具保函", "收到乙方保函后支付")
    assert [s.end for s in parse_payment_stages(paid_after)] == [95, 100]


# ── 「第一期：……。第二期：……」写法（#127）──────────────────────────────────────
PERIOD_CLAUSE = (
    "甲方分三期向乙方支付安装费用，具体如下：第一期：甲方在安装前 7 日向乙方支付本批电梯安装总价的 40%作为动工款；"
    "第二期：经验收合格后 15 日内，乙方向甲方移交全部资料后，甲方支付已安装完电梯总价的 55%作为验收款。"
    "该笔款最晚不超过出厂之日起 6 个月。第三期：余款 5%为质保金，质保期满后 30 日内无息付清。"
)


def test_period_markers_split_stages_even_with_full_stops():
    stages = parse_payment_stages(PERIOD_CLAUSE.replace("；", "。"))
    assert [(s.start, s.end) for s in stages] == [(0, 40), (40, 95), (95, 100)]
    assert stages[1].text.startswith("第二期：经验收合格后")


def test_single_period_marker_does_not_split():
    # 只出现一次「第X期」不算分期写法，按原来的分号切
    stages = parse_payment_stages("第一期：签约后支付合同总价的30%；验收后支付至合同总价的100%。")
    assert [(s.start, s.end) for s in stages] == [(0, 30), (30, 100)]


def _period_case():
    fields = _case(PERIOD_CLAUSE, 1000000, 400000, 550000)
    fields["payment_clause_text"]["src"] = "《虚构安装合同.pdf》第4.2条（OCR识别，请核实）"
    fields["payment_clause_location"] = {"value": "第4条", "src": "《虚构安装合同.pdf》第4条付款条件"}
    return fields


def test_period_clause_cites_refined_location_and_owed_period_text():
    fields = apply_derived_fields(_period_case())
    assert fields["payable_ratio"]["value"] == "95%"
    # 位置只写到「第4条」，付款条款原文出自「第4.2条」：引用写到第4.2条（律师写「依据合同第4.2条项下约定」）
    loc = fields["payment_cite_location"]
    assert loc["value"] == "第4.2条"
    assert "第4.2条" in loc["src"] and "OCR" not in loc["value"]
    # 细化依据的付款条款原文是 OCR：位置原本没有 OCR 标记，也要带上（#132 评审）
    assert "OCR" in loc["src"]
    # 只照抄欠款对应的第二期，「第二期：」小标题不抄
    assert fields["payment_cite_text"]["value"].startswith("“经验收合格后 15 日内")
    assert "质保金" not in fields["payment_cite_text"]["value"]


def test_location_not_refined_when_numbers_disagree():
    # 原文出处是第5.2条、位置是第4条：编号对不上，不替换
    fields = _period_case()
    fields["payment_clause_text"]["src"] = "《虚构安装合同.pdf》第5.2条"
    assert apply_derived_fields(fields)["payment_cite_location"]["value"] == "第4条"
    # 文件名里的数字不算（「《第4.9期工程合同》」）
    fields = _period_case()
    fields["payment_clause_text"]["src"] = "《第4.9条工程合同.pdf》付款条款"
    assert apply_derived_fields(fields)["payment_cite_location"]["value"] == "第4条"


@pytest.mark.parametrize(
    "location",
    [
        "第4条及第6条",
        "第4条、第6条",
        "第4条及第6条（付款方式）",
        "第4条第3款",
        "第4条第（二）款",
        "第4条（二）",  # 括号里是编号，不是附注
        "第4条（二）（付款方式）",
        "第4条4.1、4.2",
    ],
)
def test_location_with_other_content_is_not_replaced(location):
    # 位置里还写着别的条或款项：整个换成「第4.2条」会丢内容，照旧写抽取的位置（#423）
    fields = _period_case()
    fields["payment_clause_location"]["value"] = location
    loc = apply_derived_fields(fields)["payment_cite_location"]
    assert loc["value"] == location
    assert "更具体" not in loc["src"]
    assert f"依据合同{location}约定，" in render_complaint(fields)


@pytest.mark.parametrize(
    "location", ["第4条", " 第 4 条 ", "第4条（付款方式）", "第4条 (付款条件)", "第4条（付款方式）（OCR识别，请核实）"]
)
def test_single_article_location_with_note_is_still_refined(location):
    fields = _period_case()
    fields["payment_clause_location"]["value"] = location
    loc = apply_derived_fields(fields)["payment_cite_location"]
    assert loc["value"] == "第4.2条"
    assert "比抽取的位置「第" in loc["src"]


@pytest.mark.parametrize(
    "cited",
    ["第四条第4.1条、第4.2条", "第4.1条及第4.2条", "第4.1条至第4.3条", "第4.1条及第6.2条", "第4．1条、第4.2条"],
)
def test_location_not_refined_when_source_cites_several_sub_items(cited):
    # 付款条款原文出自几个子项：只取第一个会丢掉其余的，照旧写「第4条」（#427）
    fields = _period_case()
    fields["payment_clause_text"]["src"] = f"《虚构安装合同.pdf》{cited}（OCR识别，请核实）"
    loc = apply_derived_fields(fields)["payment_cite_location"]
    assert loc["value"] == "第4条"
    assert "更具体" not in loc["src"]


@pytest.mark.parametrize("cited", ["第4.2条（见第4.2条）", "第4.2条、第4．2条", "第四条第4.2条"])
def test_location_refined_when_source_repeats_one_sub_item(cited):
    # 同一编号重复出现（全角点与半角点算同一编号）仍是一处，照样细化
    fields = _period_case()
    fields["payment_clause_text"]["src"] = f"《虚构安装合同.pdf》{cited}"
    assert apply_derived_fields(fields)["payment_cite_location"]["value"] == "第4.2条"


def test_unmatched_ratio_fallback_explains_why_and_flags_review():
    # 已付 40% + 欠款 50% = 90%，节点累计 40/95/100% 对不上：退回条款位置时写明原因、标待核实（#132 评审）
    fields = _period_case()
    fields["payment_clause_text"]["src"] = "《虚构安装合同.pdf》第4.2条"
    fields["unpaid_amount"]["value"] = 500000
    loc = apply_derived_fields(fields)["payment_cite_location"]
    assert loc["value"] == "第4.2条"
    assert "都对不上" in loc["src"] and "待核实" in loc["src"]


def test_retention_ratio_written_before_name():
    # 「留合同总价的5%作为质保金」先写比例、后写名称（核对表 Q23）：认作末期 5%，累计到 100%，
    # 欠款对上 95% 节点时照抄原文，「该笔款支付最晚不超过产品出厂之日起6个月」这类期限不会被归纳掉
    text = (
        "6.1、甲方在合同签订后支付设备价款的5%作为定金，交货期40日前甲方向乙方付至电梯总价的80%作为提货款。"
        "6.2、经技术监督部门验收合格后15日内，甲方应向乙方付至电梯总价的95%，该笔款支付最晚不超过产品出厂之日起6个月。"
        "6.3、留合同总价的5%作为质保金，质保期满后无质量问题30天内无息付清。"
    )
    stages = parse_payment_stages(text)
    assert [(s.no, s.end) for s in stages] == [("6.1", 80.0), ("6.2", 95.0), ("6.3", 100.0)]
    assert "最晚不超过产品出厂之日起6个月" in match_cumulative(stages, 95).text


def test_filename_stripped_from_clause_locations():
    # 条款位置里混进文件名（新案卷核对：「依据合同《….pdf》第五条约定」）：取值去掉文件名，文件名记进出处
    from app.services.extraction import apply_rule_guards

    fields = {
        "payment_clause_location": {
            "value": "《AH9000099 设备 虚构项目（2020-8-27）(OCR).pdf》第五条5.2",
            "src": "《AH9000099 设备 虚构项目（2020-8-27）(OCR).pdf》第3页",
        },
        "dispute_clause_location": {"value": "《虚构合同.PDF》第十七条第2款及第一条第1.3款", "src": "x"},
        "breach_interest_clause_location": {"value": "第十四条第4款", "src": "x"},
    }
    apply_rule_guards(fields, [])
    assert fields["payment_clause_location"] == {
        "value": "第五条5.2",
        "src": "《AH9000099 设备 虚构项目（2020-8-27）(OCR).pdf》第3页",
    }
    assert fields["dispute_clause_location"]["value"] == "第十七条第2款及第一条第1.3款"
    assert fields["breach_interest_clause_location"]["value"] == "第十四条第4款"


def test_integrated_contract_cites_install_section_only():
    # 一体化合同付款条款分设备 / 安装两段、本案诉安装款（审批表合同总额 = 安装款）：只按安装段拆节点、
    # 引用写「第六条第（二）款安装付款方式第N项」（核对表 Q18 / Q22）
    clause = (
        "设备付款方式：1. 合同签订后支付设备价款的20%作为定金；2. 发货前支付设备总价的55%；"
        "3. 验收合格后支付设备总价的10%；4. 结算完成后支付至结算总价的97%；5. 质保金：保修期满后支付至结算总价的100%。"
        "安装付款方式：1. 安装进场后支付安装费用的20%。2. 安装完毕验收合格后支付安装合同价的50%。"
        "3. 政府部门验收合格后支付安装合同价的15%。4. 办理移交并审计确认结算总价后，支付至安装工程结算价的97%。"
        "5. 质保金：保修期满后支付至结算总价的100%。"
    )
    fields = {
        "payment_clause_text": {"value": clause, "src": "《合同.pdf》第六条第（二）款"},
        "payment_clause_location": {"value": "第六条第（二）款", "src": "《合同.pdf》"},
        "contract_type": {"value": "安装合同", "src": "《审批表》"},
        "total_amount": {"value": 100000, "src": "《审批表》"},
        "paid_amount": {"value": 85000, "src": "《审批表》"},
        "unpaid_amount": {"value": 12000, "src": "《审批表》"},
        "contract_equipment_amount": {"value": 200000.0, "src": "《合同》"},
        "contract_install_amount": {"value": 100000.0, "src": "《合同》"},
    }
    out = apply_derived_fields(fields)
    assert out["payment_cite_location"]["value"] == "第六条第（二）款安装付款方式第4项"
    assert out["payment_cite_text"]["value"] == "“办理移交并审计确认结算总价后，支付至安装工程结算价的97%”"


def test_filename_kept_when_location_spans_several_files():
    # 条款位置涉及两份文件时，文件名区分各条款属于哪份合同：取值原样保留（#173 评审）
    from app.services.extraction import strip_filename_from_locations

    value = "《主合同.pdf》第五条及《战略协议.pdf》第八条"
    fields = {"dispute_clause_location": {"value": value, "src": ""}}
    strip_filename_from_locations(fields)
    assert fields["dispute_clause_location"] == {"value": value, "src": ""}


def test_filename_moved_into_src_when_missing():
    # 只涉及一份文件：取值去掉文件名；出处没写这份文件时补到出处开头，来源锚定仍能优先匹配它（#173 评审）
    from app.services.extraction import strip_filename_from_locations
    from app.services.provenance import _src_filename

    fields = {
        "payment_clause_location": {"value": "《战略协议.pdf》第八条", "src": "第3页"},
        "breach_interest_clause_location": {"value": "《主合同.pdf》第十条", "src": ""},
        "dispute_clause_location": {"value": "《主合同.pdf》第五条", "src": "《主合同.pdf》第2页"},
    }
    strip_filename_from_locations(fields)
    assert fields["payment_clause_location"] == {"value": "第八条", "src": "《战略协议.pdf》第3页"}
    assert _src_filename(fields["payment_clause_location"]["src"]) == "战略协议.pdf"
    assert fields["breach_interest_clause_location"] == {"value": "第十条", "src": "《主合同.pdf》"}
    assert fields["dispute_clause_location"] == {"value": "第五条", "src": "《主合同.pdf》第2页"}


_TWO_SECTION_CLAUSE = (
    "设备付款方式：1. 合同签订后支付设备价款的30%；2. 发货前支付至设备总价的95%；3. 质保期满后支付至100%。"
    "安装付款方式：1. 安装进场后支付安装费用的20%。2. 验收合格后支付至安装合同价的95%。3. 质保期满后支付至100%。"
)


def test_equal_section_amounts_follow_contract_type():
    # 设备款与安装款恰好相等时金额区分不了：买卖合同取设备段、安装合同取安装段（#173 评审）
    from app.services.payment_nodes import case_payment_section

    text, part = case_payment_section(_TWO_SECTION_CLAUSE, "买卖合同", 100000, 100000, 100000)
    assert part == "设备" and text.startswith("1. 合同签订后支付设备价款")
    text, part = case_payment_section(_TWO_SECTION_CLAUSE, "安装合同", 100000, 100000, 100000)
    assert part == "安装" and text.startswith("1. 安装进场后")
    # 合同类型也分不清（一体化）时不选段，也不拿全文去匹配付款节点（#173 复审）
    text, part = case_payment_section(_TWO_SECTION_CLAUSE, "买卖及安装合同", 100000, 100000, 100000)
    assert part is None and text is None


def test_equal_section_amounts_undetermined_falls_back_with_note():
    # 两段金额相等、合同类型也分不清：引用退回条款位置，出处提示律师核对哪一段（#173 评审）
    fields = {
        "payment_clause_text": {"value": _TWO_SECTION_CLAUSE, "src": "《合同.pdf》第六条"},
        "payment_clause_location": {"value": "第六条", "src": "《合同.pdf》"},
        "contract_type": {"value": "买卖及安装合同", "src": "《审批表》"},
        "total_amount": {"value": 100000, "src": "《审批表》"},
        "paid_amount": {"value": 30000, "src": "《审批表》"},
        "unpaid_amount": {"value": 65000, "src": "《审批表》"},
        "contract_equipment_amount": {"value": 100000.0, "src": "《合同》"},
        "contract_install_amount": {"value": 100000.0, "src": "《合同》"},
    }
    out = apply_derived_fields(fields)
    assert out["payment_cite_location"]["value"] == "第六条"
    assert "判断不出本案诉哪一段" in out["payment_cite_location"]["src"]


def test_multilevel_stage_label_carries_section_name():
    # 两段都用多级编号（6.1 / 6.2）时，引用也要带段名，与设备段的同号节点区分（#173 评审）
    clause = (
        "设备付款方式：6.1 合同签订后支付设备价款的30%；6.2 发货前支付至设备总价的95%；6.3 质保期满后支付至100%。"
        "安装付款方式：6.1 安装进场后支付安装费用的20%。6.2 验收合格后支付至安装合同价的95%。6.3 质保期满后支付至100%。"
    )
    fields = {
        "payment_clause_text": {"value": clause, "src": "《合同.pdf》第六条"},
        "payment_clause_location": {"value": "第六条", "src": "《合同.pdf》"},
        "contract_type": {"value": "安装合同", "src": "《审批表》"},
        "total_amount": {"value": 100000, "src": "《审批表》"},
        "paid_amount": {"value": 20000, "src": "《审批表》"},
        "unpaid_amount": {"value": 80000, "src": "《审批表》"},
        "contract_equipment_amount": {"value": 200000.0, "src": "《合同》"},
        "contract_install_amount": {"value": 100000.0, "src": "《合同》"},
    }
    out = apply_derived_fields(fields)
    assert out["payment_cite_location"]["value"] == "安装付款方式第6.2条、第6.3条"


def test_filename_kept_when_src_names_another_file():
    # 条款位置写《B》、出处写《A》：来源冲突，取值保留文件名，不当成已核实的条款位置（#173 复审）
    from app.services.extraction import strip_filename_from_locations

    fields = {"dispute_clause_location": {"value": "《B.pdf》第五条", "src": "《A.pdf》第五条"}}
    strip_filename_from_locations(fields)
    assert fields["dispute_clause_location"] == {"value": "《B.pdf》第五条", "src": "《A.pdf》第五条"}


def test_undetermined_section_never_matches_whole_clause():
    # 两段金额相等、合同类型分不清时，全文可能只解析出设备段（安装段只写金额），不能把设备段节点当本案引用；
    # 付款引用与进度校验一致退回（#173 复审）
    from app.services.validators import run_all_checks

    clause = (
        "设备付款方式：1. 合同签订后支付设备价款的30%；2. 验收合格后支付设备价款的70%。"
        "安装付款方式：安装费人民币100000元，安装完成后付清。"
    )
    fields = {
        "payment_clause_text": {"value": clause, "src": "《合同.pdf》第六条"},
        "payment_clause_location": {"value": "第六条", "src": "《合同.pdf》"},
        "contract_type": {"value": "一体化合同", "src": "《审批表》"},
        "total_amount": {"value": 100000, "src": "《审批表》"},
        "paid_amount": {"value": 30000, "src": "《审批表》"},
        "unpaid_amount": {"value": 70000, "src": "《审批表》"},
        "contract_equipment_amount": {"value": 100000.0, "src": "《合同》"},
        "contract_install_amount": {"value": 100000.0, "src": "《合同》"},
    }
    out = apply_derived_fields(fields)
    assert out["payment_cite_location"]["value"] == "第六条"
    assert "判断不出本案诉哪一段" in out["payment_cite_location"]["src"]
    progress = next(c for c in run_all_checks(out) if c.key == "payment_progress")
    assert progress.applicable is False


def test_retention_paid_in_two_halves_counts_as_one_stage():
    # 末期「合同价的3%为质保金……一年后支付1.5%，期满后支付1.5%」只用逗号分隔：按 3% 算一期，累计到 100%
    # （新案件核对：原来只取到第一个 1.5%，合计 98.5% 解析失败，引用退回整条条款）
    from app.services.payment_nodes import parse_payment_stages

    clause = (
        "5.2.1 合同签订后十五天内甲方支付供货总价的5%；5.2.2 排产前十五天内甲方支付供货总价的15%；"
        "5.2.3 电梯运达现场验收后十五日内甲方支付合同总价的60%（分批次履行时按当批货物的60%支付）；"
        "5.2.4 验收付款，付款额为合同价的17%；"
        "5.2.5 最终付款，合同价的3%为质保金(无息)。在保修期开始一年后的十五天内，甲方支付供货总价的1.5%，"
        "在保修期满后的十五天内，甲方支付供货总价的1.5%。"
    )
    stages = parse_payment_stages(clause)
    assert [(s.no, s.end) for s in stages] == [
        ("5.2.1", 5.0), ("5.2.2", 20.0), ("5.2.3", 80.0), ("5.2.4", 97.0), ("5.2.5", 100.0)
    ]
    # 分期加起来不等于质保金比例时不合并（仍取第一次支付的比例）
    assert parse_payment_stages(clause.replace("期满后的十五天内，甲方支付供货总价的1.5%", "期满后的十五天内，甲方支付供货总价的2%")) == []


# ── 父编号直接接项号（「3.1」下印成 3.11 … 3.14）：按律师写法引成「第3.1.4条」（确认单（五）第 17 题）──────
CONCAT_CLAUSE = (
    "3.11 排产款：排产前甲方向乙方支付本批设备总金额的20%；"
    "3.12 发货款：交货前甲方向乙方支付本批设备总金额的50%；"
    "3.13 验收款：验收合格后甲方向乙方支付本批设备总金额的20%；"
    "3.14 结算款：办理结算完成后甲方向乙方支付至设备结算金额的100%。"
)


def _concat_case(clause, location):
    fields = _case(clause, "1,000,000.00", "900,000.00", "100,000.00")
    fields["payment_clause_location"] = {"value": location, "src": "《虚构设备合同.pdf》"}
    return apply_derived_fields(fields)


def test_items_numbered_by_concatenation_cite_as_third_level():
    fields = _concat_case(CONCAT_CLAUSE, "第3.1条")
    assert fields["payment_cite_location"]["value"] == "第3.1.4条"
    assert "合同原文编号为「3.14」" in fields["payment_cite_location"]["src"]
    # 引用原文照抄，不改编号
    assert "办理结算完成后" in fields["payment_cite_text"]["value"]


def test_concatenation_needs_parent_location_and_consecutive_numbers():
    # 条款位置不是「第3.1条」：照原文编号写
    assert _concat_case(CONCAT_CLAUSE, "第三条")["payment_cite_location"]["value"] == "第3.14条"
    # 编号不从 3.11 起连续（真实的第 3 章第 12、13 条）：照原文编号写
    clause = (
        "3.12 交货前甲方向乙方支付合同总价的90%；"
        "3.13 结算后甲方向乙方支付至合同总价的100%。"
    )
    fields = _case(clause, "1,000,000.00", "900,000.00", "100,000.00")
    fields["payment_clause_location"] = {"value": "第3.1条", "src": "《虚构设备合同.pdf》"}
    assert apply_derived_fields(fields)["payment_cite_location"]["value"] == "第3.13条"


def test_concatenation_with_parent_heading_kept_in_clause_text():
    # 条款原文保留了父标题「3.1 设备合同付款方式：」：父编号不算分项（#177 评审）
    fields = _concat_case("3.1 设备合同付款方式：" + CONCAT_CLAUSE, "第3.1条")
    assert fields["payment_cite_location"]["value"] == "第3.1.4条"
    # 位置末尾的附注括号去掉后仍是单一父条款
    assert _concat_case(CONCAT_CLAUSE, "第3.1条（付款方式）")["payment_cite_location"]["value"] == "第3.1.4条"


def test_concatenation_needs_single_parent_location():
    # 复合位置不是单一父条款：照原文编号写（#177 评审）
    for loc in ("第3.1条及第3.2条", "第3.1条第（二）款"):
        assert _concat_case(CONCAT_CLAUSE, loc)["payment_cite_location"]["value"] == "第3.14条", loc


def test_concatenation_parent_from_heading_when_location_is_chapter():
    # 位置只写到「第3条」：条款原文开头保留了父标题「3.1」才认（虚构项号连写案T 的抽取结果即如此）
    with_heading = "3.1 设备合同付款方式：" + CONCAT_CLAUSE
    assert _concat_case(with_heading, "第3条")["payment_cite_location"]["value"] == "第3.1.4条"
    # 没有父标题：父编号无出处，照原文编号写
    assert _concat_case(CONCAT_CLAUSE, "第3条")["payment_cite_location"]["value"] == "第3.14条"
    # 父标题不属于该章：不认
    assert _concat_case(with_heading, "第4条")["payment_cite_location"]["value"] == "第3.14条"


def test_unmatched_section_amounts_follow_contract_type():
    # 审批表合同总额与设备款、安装款都对不上：安装合同取安装段、买卖合同取设备段（核对表 Q18 / Q22）
    from app.services.payment_nodes import case_payment_section

    assert case_payment_section(_TWO_SECTION_CLAUSE, "安装合同", 90000, 200000, 100000)[1] == "安装"
    assert case_payment_section(_TWO_SECTION_CLAUSE, "买卖合同", 90000, 200000, 100000)[1] == "设备"
    assert case_payment_section(_TWO_SECTION_CLAUSE, None, 90000, 200000, 100000) == (None, None)


def test_concatenation_up_to_nine_items():
    # 「3.1」下印成 3.11 … 3.19（九项）仍按父编号连写：引成「第3.1.9条」
    items = "".join(f"3.1{i} 第{i}期：甲方支付合同总价的10%；" for i in range(1, 9))
    clause = items + "3.19 第9期：结算完成后甲方支付至合同总价的100%。"
    fields = _concat_case(clause, "第3.1条")
    assert fields["payment_cite_location"]["value"] == "第3.1.9条"


def test_unmatched_ratio_falls_back_to_original_text_without_summary():
    # 节点对不上、又没有 AI 归纳句：引用退回付款条款原文（确认单第 8 题）
    clause = "1、支付合同总价的70%；2、验收后支付至95%；3、质保期满后支付合同总价的5%。"
    fields = _case(clause, 1000000, 600000, 250000)
    fields.pop("payment_clause_summary")
    assert apply_derived_fields(fields)["payment_cite_text"]["value"] == clause


def test_location_note_bracket_dropped_from_item_citation():
    # 条款位置末尾的附注括号不写进引用：「第七条（付款方式）」下的一级编号引成「第七条第4项」
    clause = (
        "1、预付款：支付合同总价的5%；2、排产款：支付合同总价的5%；3、发货款：支付合同总价的60%；"
        "4、验收款：验收合格后支付合同总价的25%；5、质保金：质保期满后支付合同总价的5%。"
    )
    fields = _case(clause, 1000000, 700000, 250000)
    fields["payment_clause_location"]["value"] = "第七条（付款方式）"
    assert apply_derived_fields(fields)["payment_cite_location"]["value"] == "第七条第4项"


def test_deduction_condition_with_cumulative_wording_is_not_a_stage():
    # 「预付款在货款支付至85%时抵扣」是抵扣条件，不是累计付至 85% 的节点
    clause = "1、合同签订后支付合同总价的30%作为预付款，预付款在货款支付至85%时抵扣；2、验收合格后支付至100%。"
    assert [s.end for s in parse_payment_stages(clause)] == [30, 100]


def test_penalty_percentage_next_to_pay_verb_is_not_a_stage():
    # 「逾期付款按欠款每日0.5%计付违约金」紧挨着「付款」二字，也不算付款节点
    clause = "1、验收前支付合同总价的90%；2、结算后支付至100%；甲方逾期付款按欠款每日0.5%计付违约金。"
    assert [s.end for s in parse_payment_stages(clause)] == [90, 100]
