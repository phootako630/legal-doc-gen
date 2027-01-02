# 值回原文命中/定位：把抽取值拿回来源文本里精确比对，反幻觉的硬信号来源
#
# 设计意图（对应 AGENTS.md「出处可追溯 / 宁缺勿造」）：
#   LLM 抽出的每个 value 必须能在原文里命中，否则一律判为幻觉并置空。
#   这里只做确定性的字符串定位，不调用任何 LLM。匹配分三档：
#     exact —— 归一化后原文包含该值，或按金额 / 日期等价形式命中（可直接高亮跳转）
#     fuzzy —— 去掉空白后才命中（需降权，可能有噪声）
#     none  —— 完全找不到（→ 反幻觉置空）
#   金额 / 日期等价只给整段值本身是金额、日期的值用：地址里的门牌号不当金额（#231）。
#   合同总价、已付款、未付款、质保金按数值等价命中时，还要看命中处旁边的栏名对不对得上（ValueKind "amount_*"，#303，
#   见 services/amount_label）：同一页有两个相等的金额时，不会拿已付款那一处证实未付款。
#   台数是小整数，到处都有同一个数字（日期、条款号），只认前后带「台 / 部 / 数量」的（ValueKind "qty"）。
#   编号、代码、电话（合同编号、统一社会信用代码等）按字面核对，不当金额比：开头多个 0、末尾差一个 0 就不是同一个
#   编号了（ValueKind "code"，#474）。
#   条款位置（「第四条第4.1条」）是系统拼的写法、原文里没有这几个字，按条款号是否以条款编号的形态出现核对
#   （ValueKind "clause_no"）。
#   按字面命中（exact、fuzzy 两步）要守数字边界（#278，`digit_bounded`）：值首尾是数字时，原文里紧挨着的字不能
#   也是数字，否则「90000」会在账号「6222021900001234」里命中、模型编造的数字也会被判为已核实；小数部分也算在
#   数字里（#289）：「90000」不按字面命中在「90000.50」里；小数点旁夹着空白的（OCR 多出来的，「90000. 50」）一样按
#   小数看（#302），原文和抽取值都不改。
#   金额 / 日期按等价命中、而命中处与值只差空白（「2026 年 8 月 15 日」）时也算按字面命中（#280），同样守数字边界。
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Literal, get_args

from app.services.amount_label import AmountKind, amount_kind, beside_own_label
from app.services.clause_no import clause_parts, find_clause_parts
from app.services.validators import DATE_PATTERN, date_from_match, parse_date

AnchorQuality = Literal["exact", "fuzzy", "none"]
# 值的种类：qty 是台数（字段 key 以 elevator_qty 开头），clause_no 是条款位置（*_clause_location、
# payment_cite_location），code 是编号、代码、电话（见 _CODE_KEYS），amount_* 是合同总价、已付款、未付款、质保金
# （amount_label.amount_kind），其余都按 text 看，金额 / 日期看值本身的写法
ValueKind = Literal["text", "qty", "clause_no", "code"] | AmountKind

# 逐位都有意义的字段：整段是数字也不是金额，只按字面核对（#474）。phone 是联系人里的电话
_CODE_KEYS = frozenset({"contract_no", "defendant_credit_code", "plaintiff_credit_code", "phone", "plaintiff_phone"})


def field_value_kind(key: str | None) -> ValueKind:
    """
    按字段 key 定值的种类：台数字段（elevator_qty、elevator_qty_by_approval 等）为 qty；条款位置
    （payment_clause_location、breach_interest_clause_location、dispute_clause_location、payment_cite_location）
    为 clause_no；合同编号、统一社会信用代码、电话为 code；合同总价、已付款、未付款、质保金为 amount_*；其余为 text。
    """
    if not key:
        return "text"
    if key.startswith("elevator_qty"):
        return "qty"
    if key.endswith("_clause_location") or key == "payment_cite_location":
        return "clause_no"
    if key in _CODE_KEYS:
        return "code"
    return amount_kind(key) or "text"


@dataclass(frozen=True)
class AnchorResult:
    """单次锚定结果。position 为归一化文本中的字符下标，仅用于粗定位。"""

    hit: bool
    quality: AnchorQuality
    matched_text: str | None = None
    position: int | None = None
    # 是否按字面命中（#252）：归一化后的子串（_exact_hit）或去空白后包含（_fuzzy_hit）为 True，matched_text 原样出现在
    # 原文里；台数、条款号、金额、日期按等价规则命中为 False，matched_text 只是值本身，原文里不一定这样写。
    # 例外：金额、日期的等价命中处与值只差空白时为 True（#280，`_same_but_whitespace`）。
    # 只记录命中方式，不影响 hit / quality；审核工作区只给字面命中的值画框（services/material_highlight）
    literal: bool = False


# ── 文本归一化 ────────────────────────────────────────────────────────────────
# 统一全角/半角、大小写、连续空白，降低"看起来一样但字节不同"导致的漏配。
_WS_RE = re.compile(r"\s+")


def _normalize(text: str) -> str:
    """NFKC 归一（全角→半角等）+ 折叠连续空白，不改变可见字符序。"""
    norm = unicodedata.normalize("NFKC", text)
    return _WS_RE.sub(" ", norm).strip()


def _strip_all_ws(text: str) -> str:
    """去掉所有空白字符，用于 fuzzy 阶段的宽松包含判断。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


# ── 金额等价匹配 ──────────────────────────────────────────────────────────────
# 抽取值可能是 894934，而原文写作 "894,934.00 元" / "￥894934"，需数值等价而非字面。
# 小数点两侧夹着空白的也当一个数（「90000. 50」「90000 . 50」= 90000.50，#302），否则会从里面切出「90000」来按等价命中。
# 不从「00」起、不从「数字.」后面起，免得把拆散的「,000.50」当成金额 0 或 50。取之前先用 _mask_list_points 去掉列表序号后面的点
_AMOUNT_TOKEN_RE = re.compile(r"(?<!\d)(?<!\d\.)(?!00)\d[\d,\s]*(?:\.\s*\d+)?")
# 列表序号后面的点不是小数点（「1. 100,000.00元」），否则会切出「1.100」和「000.00」。要同时满足两条：
#   - 点前面单独是 1–99（「45,000.50」里点前面的「000」不是）；
#   - 点后面的数自带千分位或小数点。点后没有空白的只认写得整齐的千分位（「1.100,000元」），否则「1.5 5,000」会被看成 1 和
#     55,000；有空白的容忍 OCR 的字间空格（「260,00 0」「3 0 0 ,0 0 0」），但第一段要么连写、要么逐字隔开，「50 5,000」是两个数
_SEPARATED = r"(?:\d{1,3}|\d(?:\s+\d){1,2})\s*,(?:\s*\d){3}(?!\d)|\d+\.\d|\d{3,}\s*\.\s*\d"
_LIST_POINT_RE = re.compile(
    rf"(?<!\d)(?<!\d,)([1-9]\d?\s*)\.(?=\s+(?:{_SEPARATED})|\d{{1,3}}(?:,\d{{3}})+(?!\d))"
)


def _mask_list_points(text: str) -> str:
    """把列表序号后面的点换成顿号，长度不变；剩下的点，两边都是数字（可隔空白）的就是小数点。取数字与数字边界共用。"""
    return _LIST_POINT_RE.sub(r"\1、", text)


def _to_number(raw: str) -> Decimal | None:
    """
    把带千分位/货币符号/单位的字符串转成数值，失败返回 None。用 Decimal 不用 float：十七八位的数字（账号、代码）
    转成 float 会丢末一两位，末位不同也判相等（#474）。
    """
    cleaned = re.sub(r"[，,\s]", "", unicodedata.normalize("NFKC", str(raw)))
    cleaned = re.sub(r"[^\d.\-]", "", cleaned)
    if cleaned in ("", "-", ".", "-."):
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


# 整段值本身是金额：数字（可带千分位、小数），前后只许货币符号 / 「人民币」与「元 / 万元」之类单位。
# 「某某大道39号」「第4.3条」「5%」都不是：它们只按字面核对
_AMOUNT_VALUE_RE = re.compile(
    r"(?:人民币|RMB|CNY)?[:：]?[¥$]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:元整?|万元|万)?", re.IGNORECASE
)


def _is_amount_value(raw: str) -> bool:
    """值整段是金额（见 `_AMOUNT_VALUE_RE`），才做金额数值等价比对。"""
    return bool(_AMOUNT_VALUE_RE.fullmatch(_strip_all_ws(raw)))


def _match_amount(value_num: Decimal, source: str, raw_value: str, label: AmountKind | None) -> int | None:
    """
    在原文里扫描所有数字 token，命中数值相等者返回其位置；差一分也不算相等。label 不为空时（#303）逐处看：数值相等、且
    旁边的栏名对得上的才算（`beside_own_label`）；原文逐字写着这个值、只差空白的（`_same_but_whitespace`）不是「只有
    数值相等」，与按字面命中一样不看栏名。
    """
    for m in _AMOUNT_TOKEN_RE.finditer(_mask_list_points(source)):
        if _to_number(m.group()) != value_num:
            continue
        end = m.start() + len(m.group().rstrip())
        if (
            label is None
            or beside_own_label(label, source, m.start(), end)
            or _same_but_whitespace(raw_value, source, m.start())
        ):
            return m.start()
    return None


# ── 日期等价匹配 ──────────────────────────────────────────────────────────────
# "2023年5月1日" 与 "2023-05-01" / "2023/5/1" 等价，抽取值与原文写法常不一致。
_DATE_RE = re.compile(DATE_PATTERN)


def _is_date_value(raw: str) -> bool:
    """值整段是一个日期（「2023年5月1日」「2023-05-01」），才做日期等价比对。"""
    return bool(_DATE_RE.fullmatch(_strip_all_ws(raw)))


def _match_date(value_key: tuple[int, int, int], source: str) -> int | None:
    """在原文里扫描所有日期，命中同一 (年,月,日) 者返回其位置。"""
    norm = unicodedata.normalize("NFKC", source)
    for m in _DATE_RE.finditer(norm):
        if date_from_match(m) == value_key:
            return m.start()
    return None


# ── 台数匹配 ──────────────────────────────────────────────────────────────────
# 台数是小整数：日期「2024年3月7日」、条款号、金额里到处有同一个数字。只认整数（前后不连着别的数字或小数），
# 且去空白后前后 `_QTY_CONTEXT_WINDOW` 个字内有「台 / 部 / 数量」的（「3台」「数量：3」「签约台数 6」）；
# 标签和数字之间隔着「共计 / 合计 / 总计 / 为 / ：」的不占窗口（「签约台数共计：3」）；数字后面紧跟「年 / 月 / 日 / .」
# 的是日期，不算（「签约台数共计：3月7日」）
_QTY_TOKEN_RE = re.compile(r"(?<!\d)(?<!\d\.)\d+(?!\d)(?!\.\d)")
_QTY_CONTEXT_RE = re.compile(r"台|部|数量|总数")
_QTY_CONTEXT_WINDOW = 4
_QTY_LINK_TAIL_RE = re.compile(r"(?:共计|合计|总计|为|[:：])+$")
_QTY_DATE_NEXT = "年月日."
# 前后文最多看这么多个原文字符（去空白前），够凑出窗口的字数
_QTY_CONTEXT_SPAN = 40


def _match_qty(qty: int, source: str) -> int | None:
    """
    在原文里找等于 qty、且前后挨着台数字样的整数，返回其（NFKC 原文里的）位置；没有返回 None。
    整数按保留空白的原文取（「数量 2 300000」「数量\n2\n2023年…」里的 2 不和后面的数字拼成一个数），
    前后文在去空白后的片段上看。
    已知遗留（往多报待核实的方向）：表头和数值不在同一行的表格（「型号 数量 单价 总价\nVGE 2 150000 300000」）
    按字数窗口判不了，命不中；断行拆开的数字（「1\n2台」原是 12 台）会按 2 看。
    """
    norm = unicodedata.normalize("NFKC", source)
    for m in _QTY_TOKEN_RE.finditer(norm):
        if int(m.group()) != qty:
            continue
        before = _QTY_LINK_TAIL_RE.sub("", _strip_all_ws(norm[max(0, m.start() - _QTY_CONTEXT_SPAN) : m.start()]))
        after = _strip_all_ws(norm[m.end() : m.end() + _QTY_CONTEXT_SPAN])
        if after[:1] and after[:1] in _QTY_DATE_NEXT:
            continue
        if _QTY_CONTEXT_RE.search(before[-_QTY_CONTEXT_WINDOW:]) or _QTY_CONTEXT_RE.search(
            after[:_QTY_CONTEXT_WINDOW]
        ):
            return m.start()
    return None


def _qty_of(raw: str) -> int | None:
    """台数值里的整数：「3」「3台」「3 部」→ 3；不是这种写法（如「两台」）返回 None，按普通文本核对。"""
    m = re.fullmatch(r"(\d+)(?:\.0+)?(?:台|部)?", _strip_all_ws(raw))
    return int(m.group(1)) if m else None


# ── 条款位置 ──────────────────────────────────────────────────────────────────
def document_for(kind: ValueKind, pages: Iterable[dict]) -> str | None:
    """
    条款位置（kind="clause_no"）核对时要的同一份文件全文：各页文字按换行拼起来，作为 `anchor_value` 的
    document_text（上级条号、组合位置的后几段可以在别的页）；别的种类不需要，返回 None。应用锚定
    （provenance.resolve_provenance）与 eval 归因都用它，两边不会分叉。
    """
    if kind != "clause_no":
        return None
    return "\n".join(p.get("text") or "" for p in pages)


# ── 数字边界 ──────────────────────────────────────────────────────────────────
def _is_digit(ch: str) -> bool:
    """半角或全角阿拉伯数字（按 NFKC 归一后是 0–9）。"""
    return len(ch) == 1 and "0" <= unicodedata.normalize("NFKC", ch) <= "9"


# 命中前面是「数字.」、后面是「.数字」，中间都允许有空白
_POINT_BEFORE_RE = re.compile(r"\d(\s*\.\s*)$")
_FRACTION_AFTER_RE = re.compile(r"\s*\.\s*\d")
# 片段是一个数，不是一段话：后面最多带两个字（「50」「24个月」），或以金额、比率开头（「5万元整」「5‰每天」「5%的违约金」）。
# 末位是 0 的百分比除外：付款比例多是整十，「1. 30%预付款」前面的按序号看；代价是末位为 0 的利率（「3. 10%」）认不出是小数
_NUMBER_LIKE_RE = re.compile(r"[\d,.]+(?:\D{0,2}$|[万亿]?元|万|‰|(?<!0)%)")
# 列表序号：1–99，前面是开头、空白或标点（在点前面的最后三个字里看）
_LIST_NO_RE = re.compile(r"(?:.*[\W_])?[1-9]\d?", re.DOTALL)
# 判断小数点、列表序号时前后各看这么多个字
_POINT_SPAN = 60


def _halfwidth(text: str) -> str:
    """逐字转半角，不改变长度（归一后变成几个字的保留原字），下标照旧可用。"""
    chars = (unicodedata.normalize("NFKC", ch) for ch in text)
    return "".join(n if len(n) == 1 else ch for n, ch in zip(chars, text))


def digit_bounded(text: str, start: int, end: int) -> bool:
    """
    text[start:end] 这处命中守不守数字边界（#278）：片段首字是数字时，前一个字不能是数字；尾字是数字时，后一个字
    不能是数字。全角、半角数字都算。text 要与命中用同一口径处理过（NFKC 归一、折叠或去掉空白）：去掉空白后
    「6222 0219 0000」里的「90000」前后连着数字，不算。片段首尾不是数字时总是 True。
    小数部分也算在数字里（#289，与台数 `_QTY_TOKEN_RE` 同一口径）：尾字是数字时后面不能紧跟「.数字」
    （「90000」不命中在「90000.50」里），首字是数字时前面不能紧挨「数字.」（「50」不命中在「90000.50」里）；
    句点全角、半角都算，后面不跟数字的句点（句末「90000.」）照常命中。金额「90000」对原文「90000.00」由金额等价
    接住（不按字面）；点分日期、多级条款号里的一段（「2024.8.15」里的「2024」、「第4.1条」里的「4」）同样不按字面命中。
    小数点旁夹着空白的同样算（#302）：「90000」不命中在「90000. 50」「90000 .50」「90000 . 50」里，「50」也不命中。空白
    包括换行：锚定比的文字里换行已折叠成空格，画框与 Word 标出传的是保留换行的原文，两边结论要一样。
    句末句点后面正好接着数字的（「90000. 5台设备」「90000.」下一行「2. 付款方式」）与夹空格的小数分不清，按小数处理，
    宁可标待核实；列表序号后面直接是整数金额的（「2. 100000元」）也一样。
    两种情形前面的是列表序号，照常命中：点后面的数自带千分位或小数点（「2. 100,000元」，见 `_LIST_POINT_RE`）；片段是以数字
    开头的一段话、点前面又像序号（「2. 30个工作日内支付……」，见 `_LIST_NO_RE`）。以金额、比率开头的不算一段话：「2. 5万元整」
    里的「5万元整」、「3. 5‰/天」里的「5‰/天」仍是小数部分。
    锚定的字面命中与审核工作区画框（services/material_highlight）都用它，两边判断一致。
    """
    if start >= end:
        return True
    at = max(0, start - _POINT_SPAN)
    near = _halfwidth(text[at : end + _POINT_SPAN])
    start, end = start - at, end - at
    if _is_digit(near[start]) and start > 0:
        if _is_digit(near[start - 1]):
            return False
        # 前面是小数点的不算；是列表序号的照常算：点后面的数自带分隔符（已换成顿号），或片段是以数字开头的一段话
        point = _POINT_BEFORE_RE.search(_mask_list_points(near)[:start])
        if point and not (
            len(point.group(1)) > 1
            and _LIST_NO_RE.fullmatch(near[: point.start(1)][-3:])
            and not _NUMBER_LIKE_RE.match(_strip_all_ws(near[start:end]))
        ):
            return False
    if _is_digit(near[end - 1]) and end < len(near):
        return not _is_digit(near[end]) and not _FRACTION_AFTER_RE.match(near, end)
    return True


def _first_bounded(text: str, part: str) -> int | None:
    """part 在 text 里第一处守数字边界的命中位置（前面的命中不守边界时接着往后找）；没有返回 None。"""
    pos = text.find(part)
    while pos != -1:
        if digit_bounded(text, pos, pos + len(part)):
            return pos
        pos = text.find(part, pos + 1)
    return None


# ── 主入口 ────────────────────────────────────────────────────────────────────
def literal_hits(value: str, source_text: str) -> tuple[str, list[int]]:
    """
    值按字面在原文里出现的各处位置：原文与值都做 NFKC 归一、去掉全部空白后比，返回（处理后的原文，各处命中的
    起始下标）。不做金额 / 日期等价，也不做 fuzzy 以外的放宽：按来源判断时要的是值本身在哪儿出现，
    调用方可按命中位置看前后文（如是不是变更记录里的旧值、后面还有没有幢室号）。值为空时没有命中。
    不看数字边界（数字值也会命中在更长的数字串里）：要守边界的调用方用 `digit_bounded` 过滤命中位置。
    """
    stripped_value = _strip_all_ws(str(value or "").strip())
    stripped_source = _strip_all_ws(source_text or "")
    if not stripped_value:
        return stripped_source, []
    hits: list[int] = []
    pos = stripped_source.find(stripped_value)
    while pos != -1:
        hits.append(pos)
        pos = stripped_source.find(stripped_value, pos + 1)
    return stripped_source, hits


def anchor_value(
    value: str | float | None,
    source_text: str,
    kind: ValueKind = "text",
    document_text: str | None = None,
) -> AnchorResult:
    """
    判断抽取值 value 是否能在 source_text 里命中，并给出命中质量。

    命中顺序（先严后宽，取第一个成功者）：
      1. 归一化后精确子串包含        → exact（第 1、3 步都守数字边界，见 `digit_bounded`）
      2. 金额数值等价 / 日期等价      → exact（语义等价视为精确命中）；只在整段值本身是金额 / 日期时做，
         「某某大道39号」不因原文有「39」就命中
      3. 去空白后包含                → fuzzy
    全部失败 → none（调用方据此反幻觉置空）。
    第 2 步的等价命中与值只差空白时（「2026年8月15日」对「2026 年 8 月 15 日」）记为按字面命中（`literal`，#280），
    见 `_same_but_whitespace`。
    kind="qty"（台数）且值是「3」「3台」这类整数时不走上面三步，只认前后有「台 / 部 / 数量」的同一整数
    （`_match_qty`）→ exact；日期「2024年3月7日」里的 3 不算命中台数 3。
    kind="code"（编号、代码、电话）只做第 1、3 步，不做金额 / 日期等价（#474）。
    kind="amount_*"（合同总价、已付款、未付款、质保金）照上面三步，金额等价那一步另要求命中处旁边的栏名对得上（#303）。
    kind="clause_no"（条款位置）且值里取得出条号时先按条号核对（`clause_no.find_clause_parts`）→ exact：
    第一段最细一级的条号要在 source_text 这一页，其余条号在 document_text（同一份文件全文，缺省为这一页）里；
    条号核对不中时再按字面兜底，只做第 1、3 步（精确子串 → exact，去空白后包含 → fuzzy），不做金额 / 日期等价。
    取不出条号的（「关于本战略合同争议的解决」）照上面三步按字面核对。
    空值 / 空文本一律 none。
    """
    if value is None or source_text is None:
        return AnchorResult(hit=False, quality="none")

    raw_value = str(value).strip()
    if raw_value == "" or source_text.strip() == "":
        return AnchorResult(hit=False, quality="none")

    qty = _qty_of(raw_value) if kind == "qty" else None
    if qty is not None:
        pos = _match_qty(qty, source_text)
        if pos is None:
            return AnchorResult(hit=False, quality="none")
        return AnchorResult(True, "exact", raw_value, pos)

    parts = clause_parts(raw_value) if kind == "clause_no" else None
    if parts is not None:
        pos = find_clause_parts(parts, source_text, document_text or source_text)
        if pos is not None:
            return AnchorResult(True, "exact", raw_value, pos)
        # 条号核对不中时按字面兜底（只做第 1、4 步，不做金额 / 日期等价）：原文就写着这几个字（「第4.1\n条」被断行）
        return _exact_hit(raw_value, source_text) or _fuzzy_hit(raw_value, source_text) or AnchorResult(False, "none")

    if kind == "code":
        return _exact_hit(raw_value, source_text) or _fuzzy_hit(raw_value, source_text) or AnchorResult(False, "none")

    norm_source = _normalize(source_text)

    # 1) 精确子串
    exact = _exact_hit(raw_value, source_text)
    if exact is not None:
        return exact

    # 2) 金额数值等价（整段值是金额才做）
    value_num = _to_number(raw_value) if _is_amount_value(raw_value) else None
    if value_num is not None:
        label = kind if kind in get_args(AmountKind) else None
        pos = _match_amount(value_num, norm_source, raw_value, label)
        if pos is not None:
            return AnchorResult(True, "exact", raw_value, pos, literal=_same_but_whitespace(raw_value, norm_source, pos))

    # 3) 日期等价（整段值是日期才做）
    date_key = parse_date(raw_value) if _is_date_value(raw_value) else None
    if date_key is not None:
        pos = _match_date(date_key, norm_source)
        if pos is not None:
            return AnchorResult(True, "exact", raw_value, pos, literal=_same_but_whitespace(raw_value, norm_source, pos))

    # 4) 去空白宽松包含
    return _fuzzy_hit(raw_value, source_text) or AnchorResult(hit=False, quality="none")


# 看等价命中处是不是逐字写着值时，前后各取这么多个字：金额、日期连同空白远短于它，不必每处都扫全文
_NEAR_SPAN = 200


def _same_but_whitespace(raw_value: str, norm_source: str, pos: int) -> bool:
    """
    金额 / 日期等价命中在 norm_source 的 pos 处时，那里是不是逐字写着值、只差空白（#280）：把 pos 换算成去空白原文
    里的下标，要落在 `literal_hits` 某一处命中的范围内、且那一处守数字边界。等价命中落在数字起点，值带货币前缀
    （「¥90000.00」「人民币90000.00元」）时逐字命中从前缀起，所以看范围、不要求起点相等。只看等价命中的这一处，
    不另找别处：账号「6222 0219 0000 1234」去空白后含「90000」，先走去空白比对会把框画到账号上。
    """
    start = max(0, pos - _NEAR_SPAN)
    stripped, hits = literal_hits(raw_value, norm_source[start : pos + _NEAR_SPAN])
    at = len(_strip_all_ws(norm_source[start:pos]))
    length = len(_strip_all_ws(raw_value))
    return any(h <= at < h + length and digit_bounded(stripped, h, h + length) for h in hits)


def _exact_hit(raw_value: str, source_text: str) -> AnchorResult | None:
    """第 1 步：归一化后精确子串包含、且守数字边界（取第一处守边界的）→ exact；不中返回 None。"""
    norm_value = _normalize(raw_value)
    pos = _first_bounded(_normalize(source_text), norm_value)
    return AnchorResult(True, "exact", norm_value, pos, literal=True) if pos is not None else None


def _fuzzy_hit(raw_value: str, source_text: str) -> AnchorResult | None:
    """第 4 步：去掉全部空白后包含、且守数字边界（按去空白后的文本判断）→ fuzzy；不中返回 None。"""
    stripped_value = _strip_all_ws(raw_value)
    if not stripped_value:
        return None
    pos = _first_bounded(_strip_all_ws(source_text), stripped_value)
    return AnchorResult(True, "fuzzy", raw_value, pos, literal=True) if pos is not None else None
