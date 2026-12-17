# 值回原文命中/定位：把抽取值拿回来源文本里精确比对，反幻觉的硬信号来源
#
# 设计意图（对应 AGENTS.md「出处可追溯 / 宁缺勿造」）：
#   LLM 抽出的每个 value 必须能在原文里命中，否则一律判为幻觉并置空。
#   这里只做确定性的字符串定位，不调用任何 LLM。匹配分三档：
#     exact —— 归一化后原文包含该值，或按金额 / 日期等价形式命中（可直接高亮跳转）
#     fuzzy —— 去掉空白后才命中（需降权，可能有噪声）
#     none  —— 完全找不到（→ 反幻觉置空）
#   金额 / 日期等价只给整段值本身是金额、日期的值用：地址里的门牌号不当金额（#231）。
#   台数是小整数，到处都有同一个数字（日期、条款号），只认前后带「台 / 部 / 数量」的（ValueKind "qty"）。
#   条款位置（「第四条第4.1条」）是系统拼的写法、原文里没有这几个字，按条款号是否以条款编号的形态出现核对
#   （ValueKind "clause_no"）。
#   按字面命中（exact、fuzzy 两步）要守数字边界（#278，`digit_bounded`）：值首尾是数字时，原文里紧挨着的字不能
#   也是数字，否则「90000」会在账号「6222021900001234」里命中、模型编造的数字也会被判为已核实；小数部分也算在
#   数字里（#289）：「90000」不按字面命中在「90000.50」里。
#   金额 / 日期按等价命中、而命中处与值只差空白（「2026 年 8 月 15 日」）时也算按字面命中（#280），同样守数字边界。
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from app.services.cn_numerals import CN_NUMERAL_CHARS, cn_int

AnchorQuality = Literal["exact", "fuzzy", "none"]
# 值的种类：qty 是台数（字段 key 以 elevator_qty 开头），clause_no 是条款位置（*_clause_location、
# payment_cite_location），其余都按 text 看，金额 / 日期看值本身的写法
ValueKind = Literal["text", "qty", "clause_no"]


def field_value_kind(key: str | None) -> ValueKind:
    """
    按字段 key 定值的种类：台数字段（elevator_qty、elevator_qty_by_approval 等）为 qty；条款位置
    （payment_clause_location、breach_interest_clause_location、dispute_clause_location、payment_cite_location）
    为 clause_no；其余为 text。
    """
    if not key:
        return "text"
    if key.startswith("elevator_qty"):
        return "qty"
    if key.endswith("_clause_location") or key == "payment_cite_location":
        return "clause_no"
    return "text"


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
_AMOUNT_TOKEN_RE = re.compile(r"\d[\d,\s]*(?:\.\d+)?")


def _to_number(raw: str) -> float | None:
    """把带千分位/货币符号/单位的字符串转成数值，失败返回 None。"""
    cleaned = re.sub(r"[，,\s]", "", unicodedata.normalize("NFKC", str(raw)))
    cleaned = re.sub(r"[^\d.\-]", "", cleaned)
    if cleaned in ("", "-", ".", "-."):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


# 整段值本身是金额：数字（可带千分位、小数），前后只许货币符号 / 「人民币」与「元 / 万元」之类单位。
# 「某某大道39号」「第4.3条」「5%」都不是：它们只按字面核对
_AMOUNT_VALUE_RE = re.compile(
    r"(?:人民币|RMB|CNY)?[:：]?[¥$]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:元整?|万元|万)?", re.IGNORECASE
)


def _is_amount_value(raw: str) -> bool:
    """值整段是金额（见 `_AMOUNT_VALUE_RE`），才做金额数值等价比对。"""
    return bool(_AMOUNT_VALUE_RE.fullmatch(_strip_all_ws(raw)))


def _numbers_equal(a: float, b: float) -> bool:
    """金额按分（0.01）容差比较，规避浮点误差。"""
    return abs(a - b) <= 0.01


def _match_amount(value_num: float, source: str) -> int | None:
    """在原文里扫描所有数字 token，命中数值相等者返回其位置。"""
    for m in _AMOUNT_TOKEN_RE.finditer(source):
        token_num = _to_number(m.group())
        if token_num is not None and _numbers_equal(token_num, value_num):
            return m.start()
    return None


# ── 日期等价匹配 ──────────────────────────────────────────────────────────────
# "2023年5月1日" 与 "2023-05-01" / "2023/5/1" 等价，抽取值与原文写法常不一致。
_DATE_RE = re.compile(
    r"(\d{4})\s*[年\-/.]\s*(\d{1,2})\s*[月\-/.]\s*(\d{1,2})\s*[日号]?"
)


def _date_key(raw: str) -> tuple[int, int, int] | None:
    """把任意常见写法的日期归一成 (年, 月, 日)，失败返回 None。"""
    m = _DATE_RE.search(unicodedata.normalize("NFKC", str(raw)))
    if not m:
        return None
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    return (year, month, day)


def _is_date_value(raw: str) -> bool:
    """值整段是一个日期（「2023年5月1日」「2023-05-01」），才做日期等价比对。"""
    return bool(_DATE_RE.fullmatch(_strip_all_ws(raw)))


def _match_date(value_key: tuple[int, int, int], source: str) -> int | None:
    """在原文里扫描所有日期，命中同一 (年,月,日) 者返回其位置。"""
    norm = unicodedata.normalize("NFKC", source)
    for m in _DATE_RE.finditer(norm):
        key = (int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if key == value_key:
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


# ── 条款号匹配 ────────────────────────────────────────────────────────────────
# 条款位置是系统拼的写法（「第四条第4.1条」「第二条第2.2款」「第五条5.1及第一条」），原文写的是「第四条」标题与
# 行首「4.1 甲方……」，按字面找不到。取出各级条款号，到原文里找「条款编号」形态的同一个号：
#   - 「第N条 / 款 / 项」（中文或阿拉伯数字）；
#   - 行首的「N.」「N、」「N 汉字」、中文标题「四、」；
#   - 多级号「4.1」：「第4.1条」，或位于行首，或后面紧跟顿号、句点、冒号、空白、汉字；同一行内后面第一个非空白字是
#     「万 / 元 / % / 米 / 年 / 月 / 日」等单位的不算（「4.1 万元」「4.1 米」是金额、数量，行首的也一样），单位字后面
#     还紧接别的汉字的是条款标题（「4.1 日常维护」「4.1 台数及型号」），照算条号（`_unit_follows`）。前后连着别的数字
#     或小数点的不算（日期「2024.4.1」、「4.1.2」里的 4.1）。
# 最细一级的号必须找到；写成中文数字的条号（「第四条」）也要找到同一个条号。
_CLAUSE_TOKEN_RE = re.compile(rf"第?(\d+(?:\.\d+)+)[条款项]?|第([{CN_NUMERAL_CHARS}\d]+)[条款项]")
# 组合位置：「第五条5.1及第一条」按「及」后面跟着条号的地方切开；「第二条（合同价格及付款方式）」不切
_CLAUSE_PART_SPLIT_RE = re.compile(r"及(?=[^及]*第)")
# 去掉条号后剩下的字里不许再有数字、「第」「章」「节」：「第（2）项」「第十九章」这类认不出的写法整段按字面核对
_CLAUSE_LEFTOVER_BAD_RE = re.compile(r"[\d第章节]")
_CLAUSE_PUNCT_RE = re.compile(r"[（）()【】〔〕\[\]、，,。.:：;；\s“”\"'‘’《》]")
_ARTICLE_IN_TEXT_RE = re.compile(rf"第\s*([{CN_NUMERAL_CHARS}\d]+)\s*[条款项]")
_CN_HEADING_RE = re.compile(rf"(?m)^[ \t　]*([{CN_NUMERAL_CHARS}]+)[ \t　]*、")
_UNIT_AFTER_NO = "万元%‰台年月日天个倍号米亿千百"


@dataclass(frozen=True)
class _ClauseNo:
    """条款位置值里的一个条号：nums 是各级数字（「4.1」→ (4, 1)），cn 表示值里写的是中文数字条号。"""

    nums: tuple[int, ...]
    cn: bool = False


def _spans_other_contract(value: str) -> bool:
    """
    条款位置是不是跨了另一份合同（「第2条及战略合同第10条」「第2条及框架协议第10条」）：主合同条号与战略 / 框架
    合同条号在两份文件里，逐页核对不了。只看条款位置里有没有「战略」「框架」字样，与争议条款原文是否只转引
    战略合同（doc_search.refers_to_strategic）不是一回事。
    """
    return ("战略" in value or "框架" in value) and len(_CLAUSE_PART_SPLIT_RE.split(value)) > 1


def _clause_parts(raw: str) -> list[tuple[list[_ClauseNo], str]] | None:
    """
    把条款位置拆成各段（「及」连接的组合位置），每段取出条号与条号后面的说明文字（「第一条总则」的「总则」）。
    取不出条号、或剩下的字里还有认不出的编号时返回 None（调用方按字面核对）。条号前面的文件名（「战略合同」
    「分包合同专用条件」）不核对：来源文件由锚定按页定。
    """
    value = _strip_all_ws(raw)
    if _spans_other_contract(value):
        return None  # 按字面（同改动前）
    parts = []
    for part in _CLAUSE_PART_SPLIT_RE.split(value):
        tokens = list(_CLAUSE_TOKEN_RE.finditer(part))
        if not tokens:
            return None
        nos = []
        for m in tokens:
            if m.group(1):
                nos.append(_ClauseNo(tuple(int(x) for x in m.group(1).split("."))))
            else:
                n = cn_int(m.group(2))
                if n is None:
                    return None
                nos.append(_ClauseNo((n,), cn=not m.group(2).isdigit()))
        after_first = _CLAUSE_TOKEN_RE.sub("", part[tokens[0].start() :])
        if _CLAUSE_LEFTOVER_BAD_RE.search(_CLAUSE_TOKEN_RE.sub("", part)):
            return None
        parts.append((nos, _CLAUSE_PUNCT_RE.sub("", after_first)))
    return parts


def _is_finest(nums: tuple[int, ...], others: list[tuple[int, ...]]) -> bool:
    """nums 是不是最细一级：不是 others 里别的条号的上级（「4」是「4.1」的上级）。"""
    return not any(len(o) > len(nums) and o[: len(nums)] == nums for o in others)


def _required(nos: list[_ClauseNo]) -> list[tuple[int, ...]]:
    """要在原文里找到的条号：最细一级，加上写成中文数字的条号；按值里的顺序。"""
    all_nums = [o.nums for o in nos]
    out: list[tuple[int, ...]] = []
    for no in nos:
        if (_is_finest(no.nums, all_nums) or no.cn) and no.nums not in out:
            out.append(no.nums)
    return out


def _unit_follows(text: str, end: int) -> bool:
    """
    多级号后面（同一行内跳过空白）是不是单位：「4.1米」「4.1 %」「4.1 万元」是数量，不是条号（在行首也一样）。
    不跨换行（「4.1\n日常维护」的下一行是条款标题）；单位字后面还紧接别的汉字时是标题的头一个字，不算单位
    （「台数及型号」「日常维护」「月度付款」「年度」），紧接的是另一个单位字（「万元」「个月」）仍算单位。
    """
    line_end = text.find("\n", end)
    rest = text[end : line_end if line_end != -1 else len(text)].lstrip(" \t　")
    if not rest or rest[0] not in _UNIT_AFTER_NO:
        return False
    following = rest[1:2]
    return not ("一" <= following <= "鿿" and following not in _UNIT_AFTER_NO)


def _find_clause_no(nums: tuple[int, ...], text: str) -> int | None:
    """条号 nums 以条款编号的形态出现在 text（已 NFKC）里的位置；没有返回 None。"""
    if len(nums) == 1:
        n = nums[0]
        for m in _ARTICLE_IN_TEXT_RE.finditer(text):
            if cn_int(m.group(1)) == n:
                return m.start()
        for m in _CN_HEADING_RE.finditer(text):
            if cn_int(m.group(1)) == n:
                return m.start(1)
        m = re.search(rf"(?m)^[ \t　]*({n})(?:[、.:](?![ \t]?\d)|[ \t　]+(?=[一-鿿]))", text)
        return m.start(1) if m else None
    body = r"[ \t]?\.[ \t]?".join(str(x) for x in nums)
    for m in re.finditer(rf"(?<![\d.])(第[ \t　]*)?{body}(?!\d)(?![ \t]?\.[ \t]?\d)", text):
        line_start = text.rfind("\n", 0, m.start()) + 1
        nxt = text[m.end() : m.end() + 1]
        if m.group(1):
            # 「第4.1 条」「第 4.1 条」：同一行内跳过空白再看是不是条 / 款 / 项（不跨换行）
            ok = text[m.end() :].lstrip(" \t　")[:1] in ("条", "款", "项")
        else:
            ok = not _unit_follows(text, m.end()) and (
                text[line_start : m.start()].strip() == ""
                or nxt in ("", "、", ".", ":", " ", "\t", "\n", "　")
                or "一" <= nxt <= "鿿"
            )
        if ok:
            return m.start()
    return None


def _match_clause_no(
    parts: list[tuple[list[_ClauseNo], str]], page: str, document: str
) -> int | None:
    """
    条款位置在这一页命中的位置：第一段最细一级的条号要在这一页（页码按它定）；其余条号（中文数字条号、
    组合位置的后几段）与条号后面的说明文字在同一份文件里找到即可（「第五条及第一条」两条常在不同页）。
    """
    page_n = unicodedata.normalize("NFKC", page)
    doc_n = unicodedata.normalize("NFKC", document)
    doc_stripped = _strip_all_ws(document)
    first = _required(parts[0][0])
    finest_first = next((n for n in first if _is_finest(n, first)), first[0])
    pos = _find_clause_no(finest_first, page_n)
    if pos is None:
        return None
    for nos, note in parts:
        if note and note not in doc_stripped:
            return None
        if any(_find_clause_no(n, doc_n) is None for n in _required(nos) if n != finest_first):
            return None
    return pos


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


def _is_point(ch: str) -> bool:
    """半角或全角句点（按 NFKC 归一后是「.」）；中文句号「。」不是。"""
    return unicodedata.normalize("NFKC", ch) == "."


def digit_bounded(text: str, start: int, end: int) -> bool:
    """
    text[start:end] 这处命中守不守数字边界（#278）：片段首字是数字时，前一个字不能是数字；尾字是数字时，后一个字
    不能是数字。全角、半角数字都算。text 要与命中用同一口径处理过（NFKC 归一、折叠或去掉空白）：去掉空白后
    「6222 0219 0000」里的「90000」前后连着数字，不算。片段首尾不是数字时总是 True。
    小数部分也算在数字里（#289，与台数 `_QTY_TOKEN_RE` 同一口径）：尾字是数字时后面不能紧跟「.数字」
    （「90000」不命中在「90000.50」里），首字是数字时前面不能紧挨「数字.」（「50」不命中在「90000.50」里）；
    句点全角、半角都算，后面不跟数字的句点（句末「90000.」）照常命中。金额「90000」对原文「90000.00」由金额等价
    接住（不按字面）；点分日期、多级条款号里的一段（「2024.8.15」里的「2024」、「第4.1条」里的「4」）同样不按字面命中。
    锚定的字面命中与审核工作区画框（services/material_highlight）都用它，两边判断一致。
    """
    if start >= end:
        return True
    if _is_digit(text[start]) and start > 0:
        if _is_digit(text[start - 1]):
            return False
        if start > 1 and _is_point(text[start - 1]) and _is_digit(text[start - 2]):
            return False
    if _is_digit(text[end - 1]) and end < len(text):
        if _is_digit(text[end]):
            return False
        if end + 1 < len(text) and _is_point(text[end]) and _is_digit(text[end + 1]):
            return False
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
    value: str | int | float | None,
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
    kind="clause_no"（条款位置）且值里取得出条号时先按条号核对（`_match_clause_no`）→ exact：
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

    parts = _clause_parts(raw_value) if kind == "clause_no" else None
    if parts is not None:
        pos = _match_clause_no(parts, source_text, document_text or source_text)
        if pos is not None:
            return AnchorResult(True, "exact", raw_value, pos)
        # 条号核对不中时按字面兜底（只做第 1、4 步，不做金额 / 日期等价）：原文就写着这几个字（「第4.1\n条」被断行）
        return _exact_hit(raw_value, source_text) or _fuzzy_hit(raw_value, source_text) or AnchorResult(False, "none")

    norm_source = _normalize(source_text)

    # 1) 精确子串
    exact = _exact_hit(raw_value, source_text)
    if exact is not None:
        return exact

    # 2) 金额数值等价（整段值是金额才做）
    value_num = _to_number(raw_value) if _is_amount_value(raw_value) else None
    if value_num is not None:
        pos = _match_amount(value_num, norm_source)
        if pos is not None:
            return AnchorResult(True, "exact", raw_value, pos, literal=_same_but_whitespace(raw_value, norm_source, pos))

    # 3) 日期等价（整段值是日期才做）
    date_key = _date_key(raw_value) if _is_date_value(raw_value) else None
    if date_key is not None:
        pos = _match_date(date_key, norm_source)
        if pos is not None:
            return AnchorResult(True, "exact", raw_value, pos, literal=_same_but_whitespace(raw_value, norm_source, pos))

    # 4) 去空白宽松包含
    return _fuzzy_hit(raw_value, source_text) or AnchorResult(hit=False, quality="none")


def _same_but_whitespace(raw_value: str, norm_source: str, pos: int) -> bool:
    """
    金额 / 日期等价命中在 norm_source 的 pos 处时，那里是不是逐字写着值、只差空白（#280）：把 pos 换算成去空白原文
    里的下标，要落在 `literal_hits` 某一处命中的范围内、且那一处守数字边界。等价命中落在数字起点，值带货币前缀
    （「¥90000.00」「人民币90000.00元」）时逐字命中从前缀起，所以看范围、不要求起点相等。只看等价命中的这一处，
    不另找别处：账号「6222 0219 0000 1234」去空白后含「90000」，先走去空白比对会把框画到账号上。
    """
    stripped, hits = literal_hits(raw_value, norm_source)
    at = len(_strip_all_ws(norm_source[:pos]))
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
