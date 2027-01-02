# anchoring.py 单测：覆盖精确/金额等价/日期等价/去空白 fuzzy/未命中/反幻觉/台数上下文
import random

import pytest

from app.services.anchoring import (
    anchor_value,
    digit_bounded,
    document_for,
    field_value_kind,
    literal_hits,
)


def test_exact_substring_hit():
    r = anchor_value("北京虚构电梯工程有限公司", "被告：北京虚构电梯工程有限公司，住所地……")
    assert r.hit is True
    assert r.quality == "exact"
    assert r.position is not None


def test_amount_equivalence_with_thousands_and_currency():
    # 抽取值 894934，原文写作带千分位与货币符号 → 数值等价，精确命中
    r = anchor_value(894934, "合同总价为 ￥894,934.00 元")
    assert r.hit is True
    assert r.quality == "exact"


def test_amount_decimal_equivalence():
    r = anchor_value("638667.2", "第一期款 638,667.20")
    assert r.hit is True
    assert r.quality == "exact"


def test_date_equivalence_across_formats():
    # 抽取值中文写法，原文 ISO 写法 → 日期等价命中
    r = anchor_value("2023年5月1日", "验收合格日期：2023-05-01")
    assert r.hit is True
    assert r.quality == "exact"


def test_date_equivalence_slash_format():
    r = anchor_value("2023-05-01", "签订日期 2023/5/1")
    assert r.hit is True
    assert r.quality == "exact"


def test_fuzzy_hit_after_stripping_whitespace():
    # 原文里值被空白/换行打断 → 精确失败，去空白后命中为 fuzzy
    r = anchor_value("虚构电梯", "虚构\n 电梯")
    assert r.hit is True
    assert r.quality == "fuzzy"


def test_no_hit_is_hallucination_signal():
    r = anchor_value("上海某某科技公司", "被告：北京虚构电梯工程有限公司")
    assert r.hit is False
    assert r.quality == "none"
    assert r.position is None


def test_wrong_amount_does_not_match():
    r = anchor_value(999999, "合同总价 894934 元")
    assert r.hit is False


def test_none_and_empty_inputs():
    assert anchor_value(None, "任意文本").hit is False
    assert anchor_value("值", "").hit is False
    assert anchor_value("   ", "有内容").hit is False


def test_fullwidth_normalization():
    # 全角数字/字母经 NFKC 归一后应命中
    r = anchor_value("ABC123", "编号：ＡＢＣ１２３")
    assert r.hit is True
    assert r.quality == "exact"


def test_literal_hits_ignore_amount_equivalence():
    # 按来源判断用字面命中：门牌号不按金额等价算命中；全角、断行照样认，返回每一处命中位置
    page = "注册资本 1200万元\n成立日期 2012-03-12\n住所 虚构市乙区\n另一路９号\n变更后：虚构市乙区另一路9号"
    assert literal_hits("虚构市甲区虚构路12号", page)[1] == []
    stripped, hits = literal_hits("虚构市乙区另一路9号", page)
    assert len(hits) == 2 and all(stripped[h:].startswith("虚构市乙区另一路9号") for h in hits)
    assert literal_hits("", page)[1] == []


# ── 金额 / 日期等价只给整段是金额、日期的值；台数要挨着「台 / 部 / 数量」（#231）──────────────────────
# 虚构的企查查 / 审批表页面：到处是日期、注册资本、序号里的数字
_NUMBER_PAGE = "注册资本 39万元\n成立日期 2012-03-12\n序号 88\n住所 虚构市乙区另一路9号\n验收日期：2024年3月7日"


@pytest.mark.parametrize("value", ["虚构市甲区虚构大道39号", "虚构路88号", "第12条", "５％"])
def test_value_with_digits_is_not_amount_matched(value):
    # 地址、条款号、百分比里的数字不按金额等价：原文里有同一个数字不算命中
    assert anchor_value(value, _NUMBER_PAGE).hit is False


def test_address_still_matched_literally():
    r = anchor_value("虚构市乙区另一路９号", _NUMBER_PAGE)
    assert r.hit is True and r.quality == "exact"
    assert anchor_value("虚构市乙区另一路9号", "住所：虚构市乙区\n另一路9号").quality == "fuzzy"


@pytest.mark.parametrize(
    "value", ["894,934.00元", "￥894,934.00", "人民币894934元", "894934.00", 894934]
)
def test_whole_amount_values_still_amount_matched(value):
    r = anchor_value(value, "合同总价为 ￥894,934.00 元（大写：捌拾玖万肆仟玖佰叁拾肆元整）")
    assert r.hit is True and r.quality == "exact"


def test_date_inside_longer_text_is_not_date_matched():
    # 整段值是日期才按日期等价；「签订于……」这类带别的字的值只按字面
    assert anchor_value("2023年5月1日", "签订日期 2023/5/1").hit is True
    assert anchor_value("签订于2023年5月1日", "签订日期 2023/5/1").hit is False


def test_field_value_kind():
    for key in ("elevator_qty", "elevator_qty_by_approval", "elevator_qty_by_contract",
                "elevator_qty_by_acceptance", "elevator_qty_vge"):
        assert field_value_kind(key) == "qty"
    for key in ("claim_amount", "defendant_address", "qty_consistency", None):
        assert field_value_kind(key) == "text"
    for key in ("contract_no", "defendant_credit_code", "plaintiff_credit_code", "phone", "plaintiff_phone"):
        assert field_value_kind(key) == "code"


@pytest.mark.parametrize("value", [3, "3", "3台", "3 部", 3.0])
def test_qty_in_date_is_not_a_hit(value):
    # 台数 3 不因验收报告日期「2024年3月7日」、条款号「第3条」里的 3 就算命中
    page = "电梯监督检验报告\n第3条 检验依据\n批准：虚构检验员 日期：2024年3月7日"
    assert anchor_value(value, page, "qty").hit is False


def test_bare_number_outside_qty_fields_unchanged():
    # 不是台数字段的整段数字照旧按数值等价（金额等）
    assert anchor_value(3, "批准日期：2024年3月7日").hit is True


@pytest.mark.parametrize(
    "page",
    ["乙方负责安装电梯3台。", "电梯数量：3", "签约台数\n3\n实际履行台数", "共计 3 部", "设备 3\n台", "数量（台）３"],
)
def test_qty_next_to_unit_words_is_a_hit(page):
    for value in (3, "3台"):
        r = anchor_value(value, page, "qty")
        assert r.hit is True and r.quality == "exact"


@pytest.mark.parametrize("page", ["乙方负责安装电梯13台。", "电梯数量：3.5", "安装电梯30台", "共2台，2024年3月7日验收"])
def test_qty_must_be_the_whole_number(page):
    # 13、30、3.5 里的 3 不算；「2台」后面日期里的 3 离「台」太远
    assert anchor_value(3, page, "qty").hit is False


@pytest.mark.parametrize("page", ["乘客电梯 VGE 数量 2 300000", "数量\n2\n2023年5月1日"])
def test_qty_not_glued_to_next_number(page):
    # 整数按保留空白的原文取：去空白后「2300000」「22023」会把 2 和后面的数字拼成一个数
    assert anchor_value(2, page, "qty").hit is True


@pytest.mark.parametrize("page", ["签约台数共计：3", "电梯数量合计：3", "台数为3", "电梯总数：3"])
def test_qty_after_total_words_is_a_hit(page):
    # 标签和数字之间隔「共计 / 合计 / 为 / ：」不占窗口
    assert anchor_value(3, page, "qty").hit is True


@pytest.mark.parametrize("page", ["安装电梯2台，2024年3月7日验收", "签约台数共计：3月7日", "台数：3日内", "数量 3. 其他"])
def test_qty_in_date_after_qty_still_not_a_hit(page):
    # 数字后面紧跟「年 / 月 / 日 / .」的是日期或编号，不是台数
    assert anchor_value(3, page, "qty").hit is False


def test_qty_table_header_on_previous_line_known_miss():
    # 已知遗留：表头「数量」和数值不在同一行，按字数窗口判不了，命不中（多报待核实）
    assert anchor_value(2, "型号 数量 单价 总价\nVGE 2 150000 300000", "qty").hit is False


def test_non_numeric_qty_falls_back_to_text():
    assert anchor_value("两台", "乙方负责安装电梯两台。", "qty").hit is True


# ── 条款位置按条号核对（clause_no）────────────────────────────────────────────────
_CONTRACT_PAGE = (
    "第四条 违约责任\n4.1 甲方逾期付款的，每逾期一日按应付未付款的万分之五支付逾期付款利息。\n"
    "4.2 乙方逾期完工的，按合同价款的万分之三支付违约金。\n第五条 争议解决\n5.1 因本合同发生的争议，向工程所在地法院起诉。\n"
    "5.2 争议期间合同其他部分继续履行。"
)


def test_clause_location_keys_are_clause_no():
    for key in ("payment_clause_location", "breach_interest_clause_location", "dispute_clause_location",
                "payment_cite_location"):
        assert field_value_kind(key) == "clause_no"
    assert field_value_kind("payment_clause_text") == "text"


@pytest.mark.parametrize(
    ("value", "page"),
    [
        ("第四条第4.1条", _CONTRACT_PAGE),
        ("第四条4.1", _CONTRACT_PAGE),
        ("第五条5.1及第四条", _CONTRACT_PAGE),
        ("第二条第2.2款", "一、总则\n二、合同价格及付款方式\n2.1 合同总价70,000元。\n2.2 电梯验收合格后15日内付清。"),
        ("第12.1条", "第十二条 争议\n12.1所有因本合同引起的争议提交仲裁。"),
        ("第十四条", "第十三条 保密\n第十四条 违约责任 甲方逾期付款的……"),
        ("第2条", "1. 供货范围见附件。\n2. 本合同争议按战略合同执行。"),
        ("第3条", "1 以下文件为本合同的组成部分：\n3 购货方逾期付款的，应按日支付利息"),
        ("分包合同专用条件第19条", "19. 争端的解决\n本合同争议提交仲裁。"),
        ("第四条（争议解决）", "三、违约责任\n四、争议解决\n4.1 向工程所在地法院起诉。"),
        ("第五条5.1、5.2", _CONTRACT_PAGE),
    ],
)
def test_clause_number_in_clause_form_hits(value, page):
    r = anchor_value(value, page, "clause_no")
    assert r.hit is True and r.quality == "exact"


@pytest.mark.parametrize(
    "page",
    [
        "第四条 违约责任\n签订日期：2024.4.1\n合同总价4.1万元，逾期按4.1%计",  # 日期、金额、百分比里的 4.1
        "第四条 违约责任\n规格 3.4.1 型\n第4.12条 其他",  # 4.1 连着别的数字
    ],
)
def test_clause_number_inside_date_or_amount_is_not_a_hit(page):
    # 同一个 4.1 不能只是一串数字；页上补上真正的条款 4.1 后才命中
    assert anchor_value("第四条第4.1条", page, "clause_no").hit is False
    assert anchor_value("第四条第4.1条", f"{page}\n4.1 甲方逾期付款的……", "clause_no").hit is True


@pytest.mark.parametrize("page", ["规格 4.1 米 第4条", "规格\n4.1 米", "增长 4.1 %", "金额 4.1 万元", "第四条\n4.1米"])
def test_clause_number_followed_by_unit_after_space_is_not_a_hit(page):
    # 条号后面隔着空白、再往后是单位的，是数量不是条号（在行首也一样）
    assert anchor_value("第4.1条", page, "clause_no").hit is False
    assert anchor_value("第4.1条", f"{page}\n4.1 甲方逾期付款的……", "clause_no").hit is True


@pytest.mark.parametrize(
    ("value", "page"),
    [("第4.1条", "4.1\n日常维护"), ("第4.1条", "4.1 台数及型号"), ("第5.2条", "5.2 月度付款"), ("第4.1条", "4.1 年度检验")],
)
def test_clause_heading_starting_with_unit_word_is_a_hit(value, page):
    # 单位字后面还接着汉字的是条款标题（「日常维护」「台数及型号」），下一行的字不往回看
    assert anchor_value(value, page, "clause_no").hit is True


@pytest.mark.parametrize(
    ("value", "page"),
    [
        ("第4.1条", "第4.1 条 甲方应于验收后付款。"),
        ("第4.1条", "第 4.1 条 甲方应于验收后付款。"),
        ("第4.1条", "第　4.1　条 甲方应于验收后付款。"),
        ("第四条", "第四 条 违约责任"),
    ],
)
def test_clause_number_with_spaces_inside_is_a_hit(value, page):
    # 「第」与条号、条号与「条」之间隔着空格（文字版 PDF 常见）：同一行内跳过空白
    r = anchor_value(value, page, "clause_no")
    assert r.hit is True and r.quality == "exact"


def test_clause_number_split_across_lines_falls_back_to_literal():
    # 「第4.1」和「条」被断到两行：按条号不跨行核对不中，去空白后字面包含 → fuzzy
    r = anchor_value("第4.1条", "第4.1\n条 甲方应于验收后付款。", "clause_no")
    assert r.hit is True and r.quality == "fuzzy"
    # 字面兜底不做金额 / 日期等价：「4.1 万元」「2024.4.1」照样不算
    assert anchor_value("第4.1条", "金额 4.1 万元\n签订日期 2024.4.1", "clause_no").hit is False


def test_clause_number_missing_from_page_is_not_a_hit():
    # 原文没有 5.3、没有第六条 → 未命中；同页的 5.2 命中
    assert anchor_value("第五条第5.2条", _CONTRACT_PAGE, "clause_no").hit is True
    assert anchor_value("第五条第5.3条", _CONTRACT_PAGE, "clause_no").hit is False
    assert anchor_value("第六条", _CONTRACT_PAGE, "clause_no").hit is False
    # 中文数字条号也要找到：页上只有「4.1」没有第四条 / 四、
    assert anchor_value("第四条第4.1条", "4.1 甲方逾期付款的……", "clause_no").hit is False
    assert anchor_value("第4.1条", "4.1 甲方逾期付款的……", "clause_no").hit is True


def test_clause_location_with_unreadable_parts_checked_literally():
    # 认不出的写法（「第（2）项」「第十九章」、条号后面的说明原文里没有）不按条号放宽
    page = "第二条 付款\n(1) 预付30%；\n(2) 验收后付清。\n第五条 争议解决"
    assert anchor_value("第2条第（2）项", page, "clause_no").hit is False
    assert anchor_value("第五条及合同首部合同签订地约定", page, "clause_no").hit is False
    assert anchor_value("第五条（争议解决）", page, "clause_no").hit is True


def test_strategic_combo_location_not_widened():
    # 「第2条及战略合同第10条」两个条号在两份文件里：逐页核对不了，按字面（同改动前，不放宽）
    page = "第二条 本合同争议按战略合同执行。\n第十条 争议解决"
    assert anchor_value("第2条及战略合同第10条", page, "clause_no").hit is False
    assert anchor_value("第2条及框架协议第10条", page, "clause_no").hit is False
    assert anchor_value("战略合同第十条第10.1条", "第十条 争议解决\n10.1 提交仲裁。", "clause_no").hit is True


def test_document_for_only_clause_locations():
    pages = [{"page": 1, "text": "第四条 付款"}, {"page": 2, "text": None}, {"page": 3, "text": "4.1 验收后付清"}]
    assert document_for("clause_no", pages) == "第四条 付款\n\n4.1 验收后付清"
    assert document_for("text", pages) is None and document_for("qty", pages) is None


@pytest.mark.parametrize(
    ("value", "source", "kind", "quality", "literal"),
    [
        # 按字面命中：命中片段原样出现在原文里（审核工作区只给这类值画框，#252）
        ("北京虚构电梯工程有限公司", "被告：北京虚构电梯工程有限公司", "text", "exact", True),
        ("长林路 88号", "安装地址：虚构长林路88号", "text", "fuzzy", True),
        ("第4.1条", "按第4.1\n条约定", "clause_no", "fuzzy", True),
        # 按等价规则命中：命中片段只是值本身，原文不这样写
        ("90000", "合同总价：人民币90,000.00元", "text", "exact", False),
        ("2026-08-15", "签订日期：2026年8月15日", "text", "exact", False),
        ("3台", "签约台数：3", "qty", "exact", False),
        ("第4.1条", "4.1 甲方应于验收合格后付款", "clause_no", "exact", False),
    ],
)
def test_anchor_result_records_whether_match_is_literal(value, source, kind, quality, literal):
    r = anchor_value(value, source, kind)
    assert (r.hit, r.quality, r.literal) == (True, quality, literal)


# ── 等价命中里只差空白的金额、日期（#280）：其实就是逐字相同，按字面命中，审核工作区照样画框 ──────────
@pytest.mark.parametrize(
    ("value", "source"),
    [
        ("2026年8月15日", "签订日期：2026 年 8 月 15 日"),
        ("2026年8月15日", "签订日期：2026年 8月15 日。"),
        ("90000.00", "总价 90000 .00 元"),
        ("90000.00元", "合同总价：90000 .00 元整"),
    ],
)
def test_equivalent_hit_differing_only_in_whitespace_is_literal(value, source):
    r = anchor_value(value, source)
    assert (r.hit, r.quality, r.literal) == (True, "exact", True)
    # 只影响画不画框：命中位置仍是等价命中的位置（归一化原文里的下标）
    assert r.position == " ".join(source.split()).index(value[:4])


@pytest.mark.parametrize(
    ("value", "source"),
    [
        # 值带货币前缀：等价命中落在数字起点，逐字命中从「¥」「人民币」起，命中处落在逐字命中的范围内即可
        ("¥90000.00", "合同总价：¥ 90000 .00"),
        ("人民币90000.00元", "合同总价：人民币 90000 .00 元"),
    ],
)
def test_equivalent_hit_with_currency_prefix_differing_only_in_whitespace_is_literal(value, source):
    r = anchor_value(value, source)
    assert (r.hit, r.quality, r.literal) == (True, "exact", True)
    assert r.position == " ".join(source.split()).index("90000")
    _stripped, hits = literal_hits(value, source)
    assert hits


@pytest.mark.parametrize(
    ("value", "source"),
    [
        # 写法真的不同：仍按等价命中，不画框
        ("2026-08-15", "签订日期：2026 年 8 月 15 日"),
        ("2026年8月15日", "签订日期：2026-08-15"),
        ("90000", "合同总价：人民币90,000.00元"),
        # 字面命中挡在小数部分上（#289）：「90000」对「90000.00」只按金额等价命中
        ("90000", "合同总价：90000.00元"),
        # 去空白后的字面命中只在别处（按空格分组的账号里），不在等价命中的总价上：不按字面，框不画到账号上
        ("90000", "乙方开户账号：6222 0219 0000 1234；合同总价：90,000.00元"),
        # 等价命中处写法不同，只差空白的同一日期在后面另一处：只看等价命中的这一处，不按字面
        ("2026年8月15日", "签订日期：2026-8-15；落款：2026 年 8 月 15 日"),
        # 带前缀的值、原文没有前缀：逐字命中不存在，不按字面
        ("人民币90000.00元", "合同总价：90000 .00 元"),
        # 带前缀的值、等价命中在别处：逐字命中的范围不含等价命中处，不按字面（只看等价命中的这一处）
        ("¥90000.00", "合同总价：90,000.00；押金：¥ 90000 .00"),
        # 逐字命中只在等价命中之前的另一处（「1,90000 .00」里，金额等价按 190000 看、不命中）：命中处不在它的范围内
        ("90000.00", "编号：1,90000 .00；合同总价：90,000.00"),
        # 等价命中前面连着别的数字：守数字边界，不按字面
        ("2026年8月15日", "编号12026 年 8 月 15 日"),
    ],
)
def test_equivalent_hit_with_different_wording_stays_non_literal(value, source):
    r = anchor_value(value, source)
    assert (r.hit, r.quality, r.literal) == (True, "exact", False)


def test_spaced_total_is_literal_at_the_total_not_the_account():
    # 同页有总价「90000 .00」和按空格分组的账号：账号去空白后含「90000」，但字面命中只认等价命中的那一处
    source = "乙方开户账号：6222 0219 0000 1234\n合同总价：90000 .00 元"
    r = anchor_value("90000.00", source)
    assert (r.hit, r.quality, r.literal) == (True, "exact", True)
    norm = " ".join(source.split())
    assert r.position == norm.index("90000 .00")
    stripped, hits = literal_hits("90000.00", source)
    assert hits == [stripped.index("总价:") + 3]


def test_miss_is_not_literal():
    assert anchor_value("虚构不存在", "合同编号：WTAZ20260815").literal is False


# ── 数字边界（#278）：值首尾是数字时，按字面命中的片段前后不能紧连着数字 ─────────────────────────
# 账号、身份证号、手机号均为虚构
_ACCOUNT = "乙方开户账号：6222021900001234"


@pytest.mark.parametrize(
    ("value", "source", "kind"),
    [
        # 金额在账号里：子串不算命中，模型编造的 190000 也不算
        ("90000", _ACCOUNT, "text"),
        ("190000", _ACCOUNT, "text"),
        # 全角数字的账号：按 NFKC 归一后的文本判断，同样不算
        ("90000", "乙方开户账号：６２２２０２１９００００１２３４", "text"),
        # 按空格分组的账号：去空白后（fuzzy 一步）拼出的子串也不算
        ("90000", "乙方开户账号：6222 0219 0000 1234", "text"),
        # 身份证号里的出生日期、手机号里的一段
        ("19900307", "法定代表人身份证号：110101199003071234", "text"),
        ("12345", "联系电话：13812345678", "text"),
        # 日期「2026-8-1」不在「2026-8-15」里字面命中
        ("2026-8-1", "签订日期：2026-8-15", "text"),
        # 条款号按字面兜底时同样看边界
        ("4.1", "按14.15万元计", "clause_no"),
    ],
)
def test_digit_value_inside_longer_number_is_not_a_hit(value, source, kind):
    r = anchor_value(value, source, kind)
    assert (r.hit, r.quality, r.literal) == (False, "none", False)


@pytest.mark.parametrize(
    ("value", "source"),
    [
        ("90000", "合同总价：90000。"),
        ("90000", "90000元"),
        ("2024", "2024年3月7日"),
        ("AH9000012", "编号AH9000012号"),
        ("90000", "价款 90000"),
        # 值首尾不是数字：照旧按子串命中（前面连着数字也不管）
        ("号梧桐花园", "长林路88号梧桐花园"),
        ("某某大道39号", "住所：虚构某某大道39号"),
    ],
)
def test_digit_value_with_non_digit_neighbours_still_hits(value, source):
    r = anchor_value(value, source)
    assert (r.hit, r.quality, r.literal) == (True, "exact", True)


def test_later_bounded_occurrence_is_used_when_first_is_inside_a_number():
    # 原文先出现账号、后出现合同总价：命中后一处，位置也指向后一处
    source = f"{_ACCOUNT}；合同总价90000元"
    r = anchor_value("90000", source)
    assert (r.hit, r.quality, r.literal) == (True, "exact", True)
    assert r.position == source.index("90000元")


def test_fuzzy_later_bounded_occurrence_is_used():
    # 去空白后才命中的一步同样跳过前一处（后面连着数字），位置按去空白后的文本
    source = "旧编号 HT9 00001\n新编号 HT9 0000 号"
    r = anchor_value("HT90000", source)
    assert (r.hit, r.quality, r.literal) == (True, "fuzzy", True)
    stripped = "".join(source.split())
    assert r.position == stripped.index("HT90000号")


@pytest.mark.parametrize(
    ("text", "start", "end", "bounded"),
    [
        ("账号6222021900001234", 8, 13, False),  # 前后都是数字
        ("190000元", 1, 6, False),  # 前面是数字
        ("90000123", 0, 5, False),  # 后面是数字
        ("总价90000元", 2, 7, True),
        ("90000", 0, 5, True),  # 文本边界
        ("188号", 1, 3, False),  # 「88」前面是「1」
        ("长林路88号", 3, 6, True),  # 「88号」：首字前面是汉字，尾字「号」不是数字
        ("长林路88号", 4, 6, False),  # 「8号」首字前面是「8」
        ("６２２２０", 1, 3, False),  # 全角数字同样算数字
        # 小数部分也算数字的一部分（#289）：尾字后面是「.数字」、首字前面是「数字.」都不守边界
        ("90000.50元", 0, 5, False),  # 「90000」后面是「.5」
        ("90000.50元", 6, 8, False),  # 「50」前面是「0.」
        ("９００００．５０", 0, 5, False),  # 全角句点「．」与全角数字同样算
        ("９００００．５０", 6, 8, False),
        ("90000.元", 0, 5, True),  # 句点后面不是数字
        ("90000.", 0, 5, True),  # 句末半角句点
        ("90000。50", 0, 5, True),  # 中文句号不是小数点
        ("第.50", 2, 4, True),  # 句点前面不是数字
        ("90000.50", 5, 8, True),  # 片段首字是「.」不是数字：不看前文（只收紧首尾是数字的情形）
        # 小数点旁夹着空白的同样按小数看（#302）：空格、换行、全角空格与句点，首尾两个方向一样
        ("90000. 50元", 0, 5, False),
        ("90000 .50元", 0, 5, False),
        ("90000 . 50元", 0, 5, False),
        ("90000.\n50元", 0, 5, False),
        ("９００００．　５０元", 0, 5, False),
        ("90000. 50元", 7, 9, False),
        ("90000 .50元", 7, 9, False),
        ("90000 . 50元", 8, 10, False),
        ("90000\n.50元", 7, 9, False),
        ("0. 5%", 3, 5, False),  # 「5%」不是独立的比例
        ("90000. ", 0, 5, True),  # 句末句点加空格，后面没有数字
        ("90000. 付款方式", 0, 5, True),
        ("90000 50", 0, 5, True),  # 没有小数点：空格隔开的是两个数
        ("90000。 50", 0, 5, True),  # 中文句号不是小数点
        ("90000.. 50", 0, 5, True),  # 两个点是省略号，不是小数点
        ("2. 30个工作日内支付", 3, 12, True),  # 列表序号后面的一段话，不是小数
    ],
)
def test_digit_bounded(text, start, end, bounded):
    assert digit_bounded(text, start, end) is bounded


# ── 小数部分（#289）：值首尾是数字时，原文紧挨着的「.数字」（之后）或「数字.」（之前）也不能接着 ──────────
@pytest.mark.parametrize(
    ("value", "source"),
    [
        # 整数部分不是完整的金额：90000 ≠ 90000.50，金额等价也接不住 → 原文未找到
        ("90000", "合同总价：90000.50元"),
        ("90000", "合同总价：９００００．５０元"),
        ("90,000", "合同总价：90,000.50元"),
        # 小数部分也不是独立的值
        ("50", "合同总价：90000.50元"),
        ("50元", "合同总价：90000.50元"),
    ],
)
def test_digit_value_next_to_decimal_part_is_not_a_hit(value, source):
    r = anchor_value(value, source)
    assert (r.hit, r.quality, r.literal) == (False, "none", False)


def test_decimal_boundary_skips_to_later_bounded_occurrence():
    # 原文先有「90000.50」、后有「90000元」：跳过前一处，命中后一处（沿用跳过逻辑）
    source = "合同总价：90000.50元；首付款：90000元"
    r = anchor_value("90000", source)
    assert (r.hit, r.quality, r.literal) == (True, "exact", True)
    assert r.position == source.index("90000元")


def test_fuzzy_step_also_respects_decimal_boundary():
    # 去空白后才命中的一步同样看小数：「HT9 0000.5」去空白后是「HT90000.5」，不算；后一处「HT9 0000号」算
    source = "旧编号 HT9 0000.5\n新编号 HT9 0000 号"
    r = anchor_value("HT90000", source)
    assert (r.hit, r.quality, r.literal) == (True, "fuzzy", True)
    assert r.position == "".join(source.split()).index("HT90000号")


# ── 小数点旁夹空白（#302）：OCR 多出来的空格，仍是一个小数 ──────────────────────────────────────────
@pytest.mark.parametrize("value", ["90000", "90,000", "¥90000", "90000元", "50", "50元"])
@pytest.mark.parametrize("point", [". ", " .", " . ", ".\n", "\n.", "．　", "． "])
def test_amount_next_to_spaced_decimal_part_is_not_a_hit(value, point):
    # 按字面不命中；金额等价也不能从「90000. 50」里切出「90000」来
    for whole in ("90000", "90,000", "９００００"):
        r = anchor_value(value, f"合同总价：¥{whole}{point}50元")
        assert (r.hit, r.quality, r.literal) == (False, "none", False), (whole, point)


@pytest.mark.parametrize("source", ["合同总价：90000. 50元", "合同总价：90000 .50元", "合同总价：90000.\n50元"])
def test_amount_read_right_from_spaced_decimal_is_a_literal_hit(source):
    # 值读对了、原文只多了空白：算按字面命中，审核工作区照样画框（与 #280 同一口径）
    r = anchor_value("90000.50", source)
    assert (r.hit, r.quality, r.literal) == (True, "exact", True)
    # 只写法不同（少写末位的 0）：同一个金额，按等价命中
    r = anchor_value("90000.5", source)
    assert (r.hit, r.quality, r.literal) == (True, "exact", False)


@pytest.mark.parametrize(
    ("value", "source"),
    [
        # 句末句点后面正好是数字：与夹空格的小数分不清，标待核实
        ("90000", "合同总价为90000. 5台设备另行报价"),
        ("90000", "合同总价为90000.\n2. 付款方式"),
        # 列表序号后面直接是整数金额：同样分不清
        ("100000", "付款安排：\n2. 100000元于验收后支付"),
    ],
)
def test_period_then_digit_is_treated_as_decimal(value, source):
    assert anchor_value(value, source).hit is False


@pytest.mark.parametrize(
    ("value", "amount"),
    [("100000", "100,000"), ("100000", "100,000.00"), ("50000.50", "50000.50"), ("100", "100.00"), ("234500", "234,500.00"),
     ("260000", "260,00 0"), ("300000", "3 0 0 ,0 0 0")],
)
@pytest.mark.parametrize("number", ["1. ", "12. ", "1 . ", "1.\n", "１．　"])
def test_amount_with_its_own_separator_after_list_number_is_whole(value, amount, number):
    # 点后面的数自带千分位或小数点：前面是列表序号，金额整个认，不从中间切出 0、50、500
    source = f"已付款：\n{number}{amount}元"
    assert anchor_value(value, source, "amount_paid").hit is True
    for part in ("0", "50", "500"):
        if part not in amount.split():
            assert anchor_value(part, source).hit is False, part


@pytest.mark.parametrize("gap", [" ", "\n"])
@pytest.mark.parametrize(
    ("amounts", "hits", "misses"),
    [
        # 两位小数后面隔着空白又是一个带千分位的金额：不能连成「505,000」，把「.50」当成另一个数
        (("45,000.50", "5,000.00"), ("45000.50", "5000"), ("45000", "45,000", "50")),
        (("97,087.38", "2,912.62", "100,000.00"), ("97087.38", "2912.62", "100000"), ("97087", "97,087", "2912")),
        (("45,000. 50", "5,000.00"), ("45000.50", "5000"), ("45000", "45,000")),
        (("12.50", "5,000.00"), ("12.5", "5000"), ("12",)),
        (("1.5", "5,000.00"), ("1.50", "5000"), ("1", "55000")),
    ],
)
def test_neighbouring_amounts_stay_separate(amounts, hits, misses, gap):
    source = f"小计{gap}{gap.join(amounts)}"
    for value in hits:
        assert anchor_value(value, source).hit is True, value
    for value in misses:
        assert anchor_value(value, source).hit is False, value


def test_spaced_decimal_before_another_amount():
    source = "总价45,000. 50，300,000.00元"
    assert anchor_value("45000.50", source).hit is True
    assert anchor_value("300000", source).hit is True
    assert anchor_value("45000", source).hit is False


@pytest.mark.parametrize("part", ["0", "50"])
def test_pieces_of_amounts_written_together_are_not_hits(part):
    # 两格金额连写、中间没有空白：剩下的「,000.50」不当成金额 0 或 50
    assert anchor_value(part, "5,000.0045,000.50").hit is False


def test_small_spaced_decimal_at_sentence_end_is_not_a_list_number():
    # 「80.」与下一行的「2」不连成「80.2」，「35.」也就不是列表序号
    source = "合同总价：35. 80.\n2. 付款方式"
    assert anchor_value("35", source).hit is False
    assert anchor_value("35.80", source).hit is True


def test_list_number_after_a_page_number_line():
    source = "3\n1. 100,000.00元"
    assert anchor_value("100000", source).hit is True
    assert anchor_value("0", source).hit is False


def test_every_whole_amount_in_a_row_hits():
    # 固定种子：金额用空格、换行隔开（前面可有列表序号），每个完整金额都命中；整数部分不算，除非另有同样的金额
    rng = random.Random(7)
    for _ in range(500):
        amounts = [
            (rng.choice([rng.randint(1, 99), rng.randint(100, 999), rng.randint(1000, 9999999)]), f"{rng.randint(1, 99):02d}")
            for _ in range(rng.randint(2, 4))
        ]
        numbers = rng.choice([("",), ("1. ", "12. ", "3.2. ")])
        source = "小计 " + "".join(f"{rng.choice(numbers)}{n:,}.{cents}{rng.choice([' ', chr(10)])}" for n, cents in amounts)
        for n, cents in amounts:
            assert anchor_value(f"{n}.{cents}", source).hit is True, (n, cents, source)
            if n >= 1000:
                assert anchor_value(str(n), source).hit is False, (n, source)


def test_thousands_right_after_list_number_without_space():
    source = "已付款：1.100,000.00元"
    assert anchor_value("0", source).hit is False
    assert anchor_value("100000", source, "amount_paid").hit is True


@pytest.mark.parametrize(
    ("value", "source"),
    [
        ("5‰/天", "按欠款的0. 5‰/天支付违约金"),
        ("5‰/日", "按欠款的3. 5‰/日支付违约金"),
        ("5元/天", "每台0 .5元/天"),
        ("5%的违约金", "支付欠款0. 5%的违约金"),
        # 点前面像列表序号，但片段以金额、比率开头：分不清，按小数处理
        ("5万元整", "未付质保金：2. 5万元整"),
        ("5‰每天", "违约金标准：1. 5‰每天"),
        ("5%的违约金", "违约金：1. 5%的违约金"),
        ("5%的违约金作为赔偿", "按3. 5%的违约金作为赔偿"),  # 点前面的 3 紧跟在文字后面，不是序号
        ("5%的违约金作为赔偿", "支付100. 5%的违约金作为赔偿"),
    ],
)
def test_rate_after_spaced_point_is_not_a_hit(value, source):
    # 比率的小数部分不是独立的比率，差十倍
    assert anchor_value(value, source).hit is False


@pytest.mark.parametrize("number", ["1. ", "（1. ", "3.2. ", "付款。12. "])
@pytest.mark.parametrize("clause", ["30%预付款于签约后付清", "30个工作日内支付", "15个工作日内支付"])
def test_clause_starting_with_number_after_list_number_hits(number, clause):
    # 防误报：序号后面以数字开头的条款原文照常命中。末位是 0 的比例不会是小数部分（不写「1.30%」）
    assert anchor_value(clause, f"{number}{clause}").literal is True


def test_sentence_after_list_number_still_hits():
    # 「2. 」是列表序号，后面的条款原文以数字开头、是一段话，不是小数：照常按字面命中
    clause = "30个工作日内支付至合同总价的60%"
    r = anchor_value(clause, f"付款方式：\n1. 预付。\n2. {clause}")
    assert (r.hit, r.quality, r.literal) == (True, "exact", True)


def test_spaced_period_then_number_still_counts_as_quantity():
    # 台数走自己的规则，不受影响：「90000. 5台设备」里的 5 仍是台数
    assert anchor_value("5", "合同总价为90000. 5台设备另行报价", "qty").hit is True


@pytest.mark.parametrize(
    "source",
    ["合同总价：90000。", "合同总价：90000.", "合同总价：90000元", "合同总价：90000.元", "合同总价：90000. 付款方式见下"],
)
def test_amount_followed_by_period_without_digits_still_hits(source):
    r = anchor_value("90000", source)
    assert (r.hit, r.quality, r.literal) == (True, "exact", True)


@pytest.mark.parametrize(
    "source", ["合同总价：90000.00元", "合同总价：90,000.00元", "合同总价：９００００．００元"]
)
def test_integer_amount_against_zero_decimals_is_still_verified_by_equivalence(source):
    # 字面命中被小数部分挡掉，但同一个金额：按金额等价命中（literal=False，审核工作区只跳页）
    r = anchor_value("90000", source)
    assert (r.hit, r.quality, r.literal) == (True, "exact", False)


@pytest.mark.parametrize(
    ("value", "source", "literal"),
    [
        # 点分日期：日期值整体命中，不受小数边界影响
        ("2024.8.15", "签订日期：2024.8.15", True),
        ("2024.8.15", "签订日期：2024.8.15。", True),
        ("2024年8月15日", "签订日期：2024.8.15", False),
        ("2024-08-15", "签订日期：2024.8.15", False),
    ],
)
def test_dotted_date_values_still_hit(value, source, literal):
    r = anchor_value(value, source)
    assert (r.hit, r.quality, r.literal) == (True, "exact", literal)


def test_year_alone_inside_dotted_date_is_not_a_hit():
    # 只有年份「2024」：原文是点分日期「2024.8.15」的一部分，不再按字面命中（受影响情形，见 PR #289 说明）
    r = anchor_value("2024", "签订日期：2024.8.15")
    assert r.hit is False


@pytest.mark.parametrize(
    ("value", "source"),
    [
        # 条号核对不变：多级号、中文条号
        ("第四条第4.1条", "第四条 付款方式\n4.1 甲方应于验收合格后付款"),
        ("第4.1条", "逾期付款按第4.1条约定计付"),
        ("4.1", "4.1 甲方应于验收合格后付款"),
    ],
)
def test_clause_no_matching_unchanged(value, source):
    r = anchor_value(value, source, "clause_no")
    assert (r.hit, r.quality) == (True, "exact")


@pytest.mark.parametrize(
    ("value", "source"),
    [
        # 条款号字面兜底受影响的情形（#289）：值首尾的数字后面接着「.数字」，原是在更细一级的号里字面命中
        ("4", "按第4.1条约定"),
        ("4.1", "按4.1.2项约定"),
        ("4.1", "见第4.1.2条"),
    ],
)
def test_clause_literal_fallback_inside_finer_clause_no_is_not_a_hit(value, source):
    r = anchor_value(value, source, "clause_no")
    assert (r.hit, r.quality, r.literal) == (False, "none", False)


# ── 编号、代码、电话只按字面核对；金额逐分比（#474）。编号、代码、电话均为虚构 ─────────────────────────
_FULLWIDTH_CODE = "911100000000000017".translate(str.maketrans("0123456789", "０１２３４５６７８９"))


@pytest.mark.parametrize(
    ("value", "source"),
    [
        # 末位不同：18 位信用代码、17 位合同编号
        ("911100000000000018", "统一社会信用代码：911100000000000017"),
        ("20240000000000018", "合同编号：20240000000000017"),
        (911100000000000018, "统一社会信用代码：" + _FULLWIDTH_CODE),
        # 开头多一个、少一个 0，末尾少一个 0：按金额是相等的，按编号不是同一个
        ("00123456", "合同编号：0123456"),
        ("123456", "合同编号：0123456"),
        ("2024.1", "合同编号：2024.10"),
        # 编号碰上同样大小的金额、写成日期样子的编号碰上同一天的日期
        ("90000", "合同总价：90,000.00元"),
        ("2024-08-15", "签订日期：2024年8月15日"),
    ],
)
def test_code_is_checked_literally_only(value, source):
    r = anchor_value(value, source, "code")
    assert (r.hit, r.quality, r.literal) == (False, "none", False)


@pytest.mark.parametrize(
    ("value", "source", "quality"),
    [
        ("911100000000000017", "统一社会信用代码：911100000000000017", "exact"),
        ("911100000000000017", "统一社会信用代码：" + _FULLWIDTH_CODE, "exact"),
        (911100000000000017, "统一社会信用代码：911100000000000017", "exact"),
        # 按空格分组、断行：去空白后逐字相同
        ("911100000000000017", "统一社会信用代码：9111 0000 0000 0000 17", "fuzzy"),
        ("13800000001", "联系电话：138 0000\n0001", "fuzzy"),
        ("AH9000012", "合同编号：AH9000012", "exact"),
    ],
)
def test_code_written_in_source_still_hits(value, source, quality):
    r = anchor_value(value, source, "code")
    assert (r.hit, r.quality, r.literal) == (True, quality, True)


@pytest.mark.parametrize(
    ("value", "source"),
    [
        ("90000.01", "合同总价：90,000.00元"),
        ("90000", "合同总价：￥90,000.01"),
        ("0.05", "质保金比例：0.06"),
        # 浮点数分不出末位的长数字
        ("911100000000000018", "账号：911100000000000017"),
    ],
)
def test_amount_off_by_a_cent_is_not_a_hit(value, source):
    assert anchor_value(value, source).hit is False


@pytest.mark.parametrize(
    ("value", "source"),
    [
        (894934.1, "合同总价：894,934.10元"),
        ("0.30", "单价 0.3"),
        ("￥９００００．５０", "合同总价：90,000.5元"),
        ("1234567890123.45", "合计：1,234,567,890,123.450元"),
    ],
)
def test_equal_amounts_written_differently_still_hit(value, source):
    r = anchor_value(value, source)
    assert (r.hit, r.quality) == (True, "exact")
