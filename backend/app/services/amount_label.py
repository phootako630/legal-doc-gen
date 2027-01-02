# 金额旁边写的是哪一栏：合同总价、已付款、未付款、质保金（#303）
#
# 为什么要看：金额等价比对（anchoring._match_amount）只比数值，同一页的「已付款金额：45,000.00」会让丢了小数的未付款
# 「45000」也算命中。数值相等的那一处，旁边的栏名要与字段对得上才算。
# 怎么看：先去掉空白、表格竖线、星号（OCR 的字间空格、换行、表格写法都归成一样），再取离金额最近的栏名：
#   - 栏名整段认：「未付款总金额」是未付款，不会拆出「付款」「总金额」；
#   - 只看最近的一个，它是别的款项（首付款、税额、违约金……）就算对不上，不越过它认到再前面的栏名；
#   - 栏名与金额之间隔着句号、另一个金额、「的50%」时，金额说的已经不是这一栏，也算对不上；
#     例外：价格表的「合计 / 总计」行，后面一串只有数字（不含税、税额、含税），这一行的数都算这一栏的；
#   - 金额写在前面、后面紧跟「元未付」「元已付清」的也认。
# 认不出时按对不上处理，字段标待核实，由律师看原件。
from __future__ import annotations

import re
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
    rf"|(?P<amount_paid>(?:累计|合计)?(?:已付|已支付|已收|已回款|实付|实收){_OF}|累计(?:付款|支付|收款|回款){_SUM})"
    r"|(?P<amount_retention>质保金|质保款|质量保证金|质量保修金|保修金)"
    r"|(?P<amount_total>(?:合同|设备|安装|工程|买卖|销售|采购|供货|暂定|含税|签约|结算|货款|工程款|安装款|设备款)*"
    r"(?:总价款?|总额|总金额|总造价|合同价款?|合同金额|合同价格|合同造价|结算价款?|结算金额)|价税合计|合计|总计|共计)"
    # 别的款项和数字：离金额最近的是它们时，金额不是上面四栏的
    rf"|(?:不含税价?|未含税价?|除税价?|应付款?项?|应收款?|首付款?|首期款?|预付款?|定金|订金|进度款|提货款|发货款|到货款|验收款|结算款|尾款|余款"
    r"|安装款|设备款|工程款|货款|税额|税款|税金|增值税|单价|小计|违约金|赔偿金|滞纳金|利息|押金|保证金|运费|运杂费|开票|发票|诉讼费|律师费"
    rf"|保全费|优惠|折扣|减免|增补|变更|注册资本|账号|帐号|编号|电话|付款|支付){_SUM}"
)
# 栏名到金额最多隔这么多个字（去空白后）：够写下「为人民币（大写）……元整（小写）¥」
_LABEL_GAP = 40
# 栏名与金额之间出现这些，金额说的就不是这一栏了：句号、另一个金额（年份不算）、「的50%」
_LABEL_BREAK_RE = re.compile(r"。|\d{1,3}(?:,\d{3})+|\d+\.\d{2}(?!\d)|\d{4,}(?![\d年./-])|的(?:\d+(?:\.\d+)?%|百分之)")
# 价格表的合计行：栏名是「合计 / 总计 / 共计」，到金额之间没有别的文字
_TOTAL_ROW_RE = re.compile(r"[^\u4e00-\u9fff]*")
# 金额写在前面：「45,000元未付」。后面要有标点，审批表里下一栏的「已付款金额」不算
_TRAILING_RE = re.compile(
    r"(?:元整?|万元)(?:\([^()]*\))?(?:至今|尚|仍|均)*"
    r"(?:(?P<amount_unpaid>未付清?|未支付|未付款)|(?P<amount_paid>已付清?|已支付|已付款))[,。;、)]"
)
_IGNORED_RE = re.compile(r"[\s|*_#]+")
# 前后各看这么多个原文字符（去空白前），够凑出上面的字数
_CONTEXT_SPAN = 300


def beside_own_label(kind: AmountKind, text: str, start: int, end: int) -> bool:
    """text[start:end] 这处金额，旁边的栏名是不是 kind 这一栏（规则见文件头）。text 要先做过 NFKC 归一（全角竖线、冒号等）。"""
    after = _TRAILING_RE.match(_IGNORED_RE.sub("", text[end : end + _CONTEXT_SPAN]))
    if after and after.lastgroup == kind:
        return True
    before = _IGNORED_RE.sub("", text[max(0, start - _CONTEXT_SPAN) : start])
    labels = list(_LABEL_RE.finditer(before))
    label = labels[-1] if labels else None  # 离金额最近的
    if label is None or label.lastgroup != kind:
        return False
    gap = before[label.end() :]
    if len(gap) > _LABEL_GAP:
        return False
    return not _LABEL_BREAK_RE.search(gap) or (label.group().endswith("计") and bool(_TOTAL_ROW_RE.fullmatch(gap)))
