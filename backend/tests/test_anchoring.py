# anchoring.py 单测：覆盖精确/金额等价/日期等价/去空白 fuzzy/未命中/反幻觉/台数上下文
import pytest

from app.services.anchoring import anchor_value, field_value_kind, literal_hits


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
    for key in ("total_amount", "defendant_address", "qty_consistency", None):
        assert field_value_kind(key) == "text"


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


def test_non_numeric_qty_falls_back_to_text():
    assert anchor_value("两台", "乙方负责安装电梯两台。", "qty").hit is True
