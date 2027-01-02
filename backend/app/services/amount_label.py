# 金额旁边写的是哪一栏：合同总价、已付款、未付款、质保金（#303）
#
# 为什么要看：金额等价比对（anchoring._match_amount）只比数值，同一页的「已付款金额：45,000.00」会让丢了小数的未付款
# 「45000」也算命中。数值相等的那一处，旁边的栏名要与字段对得上才算。
# 怎么看：先去掉空白、表格竖线、星号（OCR 的字间空格、换行、表格写法都归成一样）和说明括号（「（含增值税）」「（税率9%）」），
# 再取金额前面最近的栏名：
#   - 栏名整段认：「未付款总金额」是未付款，不会拆出「付款」「总金额」；
#   - 只看最近的一个，它是别的款项（首付款、税额、结算价……）就算对不上，不越过它认到再前面的栏名；
#   - 栏名与金额之间只许有「：」「为人民币」「（大写）壹拾万元整（小写）¥」「3台」这类字样（_GAP_RE），出现别的文字，金额说的
#     就可能是另一笔钱（「未付款原因：甲方仅付……」「合同总价的50%即……」），算对不上；
#   - 横排表格里几栏的表头排在一行、金额在下一行，分不清金额是哪一栏的，算对不上（_in_header_row）；
#   - 价格表的「合计 / 总计」行有不含税、税额、含税几个数，只有最大的（含税）才是合同总价：后面不远处还有更大的金额就算对不上，
#     不管中间夹着什么文字，读对的也可能因此标待核实（_largest_in_row）。
# 金额后面紧跟着「元未付」「元已付清」的，按后面这句认（_TRAILING_RE）；说的是相反的一栏时，前面的栏名不算（_VETO_RE，写法
# 认得宽些：错认了只是多标一处待核实）。
# 认不出时按对不上处理，字段标待核实，由律师看原件。
from __future__ import annotations

import re
from decimal import Decimal
from typing import Literal

AmountKind = Literal["amount_total", "amount_paid", "amount_unpaid", "amount_retention"]

_AMOUNT_KINDS: dict[str, AmountKind] = {
    "total_amount": "amount_total",
    "contract_total_in_contract": "amount_total",
    "paid_amount": "amount_paid",
    "unpaid_amount": "amount_unpaid",
    "retention_unpaid_amount": "amount_retention",
}


def amount_kind(key: str) -> AmountKind | None:
    """
    模型从栏名旁读出来的金额字段对应哪一栏；其余字段返回 None。
    一体化合同的设备款、安装款（contract_equipment_amount、contract_install_amount）不在内：它们由代码从价格表「小计」行读出
    （extraction.find_integrated_prices），读的时候已经按表头认过是哪一项、并与总计核对过；表头离小计隔着好几个数，按这里的
    规则会全部对不上。
    """
    return _AMOUNT_KINDS.get(key)


# 「未付」「已付」后面连着的款项名：「未付款总金额」「尚欠安装款」「已付款合计」。「合同」「安装」等后面必须有「款」，
# 空着的「已付」栏后面接着「合同总额」时不会被连成一个栏名
_SUM = r"(?:合计|共计|总计)?总?(?:金额|余额|额)?(?:合计|共计|总计)?"
_OF = rf"清?的?(?:(?:合同|设备|安装|工程|货|尾)?(?:价款|款项?))?{_SUM}"
_LABEL_RE = re.compile(
    rf"(?P<amount_unpaid>(?:未付|未支付|未收|未回款|未结清|欠付?(?:原告|申请人|乙方|我司|我方)?){_OF})"
    # 实付、实收：实际付出、实际收到的钱，买方付给我方的就是已付款，只是从付款方、收款方两头说
    rf"|(?P<amount_paid>(?:累计|合计)?(?:已付|已支付|已收|已回款|实付|实收){_OF}|累计(?:付款|支付|收款|回款){_SUM})"
    r"|(?P<amount_retention>质保金|质保款|质量保证金|质量保修金|保修金)"
    r"|(?P<amount_total>(?:合同|设备|安装|工程|买卖|销售|采购|供货|暂定|含税|签约|货款|工程款|安装款|设备款)*"
    r"(?:总价款?|总额|总金额|总造价|合同价款?|合同金额|合同价格|合同造价)|价税合计|合计|总计|共计)"
    # 别的款项和数字：离金额最近的是它们时，金额不是上面四栏的。结算价与合同总价是两个概念，不一定相等：结算价由办案律师
    # 核对后自行修改（确认单（七）第 4 题，见 validators.check_contract_total），不能拿来证实合同总价
    r"|(?:结算(?:总?价款?|总?金额|总额|总造价|款)"
    # 「不含税合同总价」整段认，不拆出后面的「合同总价」
    r"|(?:不含|未含|除)(?:增值)?税(?:(?:合同|设备|安装|工程)*"
    r"(?:总价款?|总额|总金额|总造价|合同价款?|合同金额|合同价格|合同造价)|价)?"
    r"|应付款?项?|应收款?|首付款?|首期款?|预付款?|定金|订金|进度款|提货款|发货款|到货款|验收款|尾款|余款"
    r"|安装款|设备款|工程款|货款|税额|税款|税金|增值税|单价|小计|违约金|赔偿金|滞纳金|利息|押金|保证金|运费|运杂费|开票|发票|诉讼费|律师费"
    rf"|保全费|优惠|折扣|减免|增补|变更|注册资本|账号|帐号|编号|电话|付款|支付){_SUM}"
)
# 说明括号：里面的「增值税」「质保金」「总价」说的是栏名的口径，不是另一栏。「（不含税）」改变了是哪个数，不去掉
_NOTE_RE = re.compile(r"\((?:(?:已|包)?含|税率|以下简称|固定|暂定)[^()]*\)")
# 栏名与金额之间允许出现的全部内容（已去掉空白和说明括号）；「即」只许紧跟中文大写金额（「壹拾万元整（即¥100,000.00」），
# 「总价的50%即」说的是另一笔钱；最后可以是列表序号（「已付款：1. 100,000.00元」）
_GAP_RE = re.compile(
    r"(?:[:,;()¥$\[\]【】]|大写|小写|暂定|[为是计]|单位|人民币(?:/元)?|RMB|CNY|金额|\d{1,3}台"
    r"|[零〇一二三四五六七八九十百千壹贰叁肆伍陆柒捌玖拾佰仟万萬亿元圆角分整正]|(?<=[元角分整正])\(?即)*(?:(?<![\d.])\d{1,2}\.)?",
    re.IGNORECASE,
)
# 「质保金（5%）」：括号里是质保金的比例。合同总价等后面的比例不行，「合同总价（50%）」说的是总价的一半
_RETENTION_RATIO_RE = re.compile(r"^\(\d+(?:\.\d+)?%\)")
# 看得出是金额的数：有千分位、有两位小数，或四位以上（年份、日期不算）；分隔符旁都容忍 OCR 多出的空格
# （「100, 000.00」「800. 00」）
_MONEY = (
    r"(?:\d{1,3}(?:\s*,(?:\s*\d){3})+(?:\s*\.\s*\d+)?"
    r"|\d+\s*\.\s*\d{2}(?!\d)|\d{4,}(?:\s*\.\s*\d+)?(?![\d./-]|\s*年))"
)
# 金额后面紧跟的另一个金额，在保留空白的原文上看，免得后面几个数连成一串
_NEXT_MONEY_RE = re.compile(rf"\s*(?:元整?)?[\s|¥$/*-]*{_MONEY}")
# 表格里换了一行，或隔着空格子
_CELL_BREAK_RE = re.compile(r"\|\s*\|")
# 栏名前面隔着空白、竖线或「/」「、」还有别的文字（栏名自己可以带前缀，「买方已付款」）：它可能是表头里靠后的一栏。
# 前面是金额（「90,000.00元」「90,000.00 元」）的不算
_HEADER_BEFORE_RE = re.compile(
    r"(?:[^\W\d_元]|(?<!\d)(?<!\d\s)元)[()%\]】*-]{0,4}[\s|/、][\s|/、*-]*[^\W\d_]{0,8}$"
)
# 合计行：栏名到金额之间只有数字、标点、单位、台数
_ROW_RE = re.compile(r"(?:[^\u4e00-\u9fff]|人民币|单位|[万元整台])*")
# 合计行的金额后面看这么多个原文字符，里面有更大的金额就不认
_ROW_SPAN = 60
# 金额写在前面：「45,000元未付」。后面要有标点，审批表里下一栏的「已付款金额」不算
_TRAILING_RE = re.compile(
    r"(?:元整?|万元)(?:\([^()]*\))?(?:至今|尚|仍|均)*"
    r"(?:(?P<amount_unpaid>未付清?|未支付|未付款)|(?P<amount_paid>已付清?|已支付|已付款))[,。;、)]"
)
# 只用来否决的宽写法：「元」可以没有，中间可以有「已经」「业已」「已于5月」；一样要有标点
_VETO_RE = re.compile(
    r"(?:元整?|万元)?(?:\([^()]*\))?(?:至今|尚|仍|均|业)*"
    r"(?:(?P<amount_unpaid>未(?:支?付|付款|结清|付清))"
    r"|(?P<amount_paid>已经?(?:于[^,。;、]{1,12}?)?(?:支?付|付款|付清|结清)))清?[,。;、)]"
)
_IGNORED_RE = re.compile(r"[\s|*_#]+")
# 前后各看这么多个原文字符（去空白前）
_CONTEXT_SPAN = 300


def _squeeze(raw: str) -> tuple[str, list[int]]:
    """去掉空白、表格符号和说明括号；另返回留下的每个字在 raw 里的下标。"""
    kept = [i for i, ch in enumerate(raw) if not _IGNORED_RE.match(ch)]
    text = "".join(raw[i] for i in kept)
    notes = {k for m in _NOTE_RE.finditer(text) for k in range(*m.span())}
    return "".join(ch for k, ch in enumerate(text) if k not in notes), [i for k, i in enumerate(kept) if k not in notes]


def _in_header_row(before_label: str, to_amount: str, after: str) -> bool:
    """
    最近的栏名是不是横排表格表头里的一栏：「已付款 | 未付款」下一行「45,000.00 | 45,000.50」，离前一个金额最近的是表头末栏，
    不是它自己那一栏。要同时满足两条：栏名前面还有别的文字格（before_label 是栏名前的原文，不管那一格写的是什么栏）；金额
    后面紧跟另一个金额（after），或栏名与金额之间换了一行、隔着空格子（to_amount）。三段都是保留空白、竖线的原文。
    只满足前一条的不算：「已付款金额（空）未付款金额 45,000.00」只是前一栏没填。
    """
    return bool(_HEADER_BEFORE_RE.search(before_label)) and bool(
        _CELL_BREAK_RE.search(to_amount) or _NEXT_MONEY_RE.match(after)
    )


def _number(raw: str) -> Decimal:
    """原文里的一个金额（可带千分位、OCR 的字间空格）转成数值。"""
    return Decimal(re.sub(r"[\s,]", "", raw))


def _largest_in_row(amount: str, row: str) -> bool:
    """row（合计行的栏名到金额后面不远处，保留空白的原文，数字不会连成一串）里没有比 amount 更大的金额。"""
    others = (_number(m.group()) for m in re.finditer(rf"(?<![\d.])(?<!\d,){_MONEY}", row))
    return all(_number(amount) >= other for other in others)


def beside_own_label(kind: AmountKind, text: str, start: int, end: int) -> bool:
    """text[start:end] 这处金额，旁边的栏名是不是 kind 这一栏（规则见文件头）。text 要先做过 NFKC 归一（全角竖线、冒号等）。"""
    raw_before, raw_after = text[max(0, start - _CONTEXT_SPAN) : start], text[end : end + _CONTEXT_SPAN]
    after = _IGNORED_RE.sub("", raw_after)
    trailing = _TRAILING_RE.match(after)
    if trailing and trailing.lastgroup == kind:
        return True
    opposite = {"amount_paid": "amount_unpaid", "amount_unpaid": "amount_paid"}.get(kind)
    veto = _VETO_RE.match(after)
    if veto and veto.lastgroup == opposite:
        return False

    before, owner = _squeeze(raw_before)
    labels = list(_LABEL_RE.finditer(before))
    if not labels or labels[-1].lastgroup != kind:
        return False
    label = labels[-1]
    gap = before[label.end() :]
    to_amount = raw_before[owner[label.end() - 1] + 1 :]
    if kind == "amount_total" and label.group().endswith("计") and _ROW_RE.fullmatch(gap):
        return _largest_in_row(text[start:end], to_amount + text[start:end] + raw_after[:_ROW_SPAN])
    if kind == "amount_retention":
        gap = _RETENTION_RATIO_RE.sub("", gap)
    if not _GAP_RE.fullmatch(gap):
        return False
    # 两个栏名连写（OCR 漏了空白的「已付款未付款」）时补一个空白，照样当两格看
    joined = len(labels) > 1 and labels[-2].end() == label.start()
    before_label = raw_before[: owner[label.start()]] + (" " if joined else "")
    return not _in_header_row(before_label, to_amount, raw_after)
