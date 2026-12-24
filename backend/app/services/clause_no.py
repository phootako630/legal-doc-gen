# 条款号的解析，各处共用：条款位置（「第四条第4.1条」「第二条第2.2款及第六条」）取条号、只写最细一级、到原文里找同一个号、
# 去掉引文开头重复的条号。用的地方：回原文核对（anchoring）、争议 / 付款条款位置的统一写法（clause_location）、
# 起诉状引用条款号（derived_fields）。数字换算在 cn_numerals；认标题、给合同或付款条款分段的正则不在这里。
from __future__ import annotations

import re
import unicodedata

from app.services.cn_numerals import CN_NUMERAL_CHARS, cn_int

_DOTTED = r"\d+(?:\.\d+)+"  # 分级编号「4.1」「14.1.2」
_LEVEL = rf"第\s*([{CN_NUMERAL_CHARS}\d]+)\s*[条款项]"  # 一级编号「第四条」「第2款」

# ── 只写最细一级 ──────────────────────────────────────────────────────────────
# 确认单（五）第 13 题：「第十条第10.2条」→「第10.2条」。两个函数口径不同，待统一（#292）：
#   - finest_clause_no（违约句、质保期条款）只取最后一个分级编号，不看上下级是否同号、写的是条还是款 / 项，前后的字
#     （「专用条款」「第3款」、用「和」连着的前一处）都丢掉；带「及」「、」的、写全角点「10．2」的整个不改；
#   - finest_segments（争议 / 付款句）只去掉同号的上级，逐处处理，其余的字都保留；全角点认，改写时换成半角。
_DOTTED_RE = re.compile(_DOTTED)
_PARENT_AND_SUB_RE = re.compile(
    rf"第\s*([{CN_NUMERAL_CHARS}百\d]{{1,4}})\s*条\s*第\s*(\d{{1,3}}(?:[.．]\d{{1,3}})+)\s*条"
)


def finest_clause_no(location: str | None) -> str | None:
    """取最后一个分级编号写成「第X.Y条」；没有分级编号（「第十一条第4款」）、带「及」「、」的原样返回，不猜层级。"""
    found = _DOTTED_RE.findall(location) if location else []
    if not found or "及" in location or "、" in location:
        return location
    return f"第{found[-1]}条"


def finest_segments(location: str) -> str:
    """「第十四条第14.1条及第六条第6.3条」→「第14.1条及第6.3条」：上下级都写「条」且同号才去掉上级，其余不动。"""

    def repl(m: re.Match[str]) -> str:
        no = m.group(2).replace("．", ".")
        return f"第{no}条" if cn_int(m.group(1)) == int(no.split(".")[0]) else m.group(0)

    return _PARENT_AND_SUB_RE.sub(repl, location)


# ── 单一条款号 ────────────────────────────────────────────────────────────────
_SINGLE_RE = re.compile(rf"第\s*(\d+(?:[.．]\d+)*|[{CN_NUMERAL_CHARS}百]+)\s*条")
# 条款正文常见的开头词：条号后面接这些词才算条款开头。只收不会接在数字后面当单位、数量的词——
# 「自」（9 自然日）、「对」（9 对）、「本」（9 本）、「（」（9（九）日）、裸「合同」（合同日）都不收；
# 「每 / 当 / 在 / 如 / 因」只收违约条款里的常见搭配，排除「9.2 每平方米」「9 当日内」「9 在建工程」
# 「9 如数支付」「9 因素」这类数量、期限写法
_CLAUSE_START = (
    r"(?:甲方|乙方|双方|任何一方|任一方|一方|买方|卖方|需方|供方|购货方|采购方|发包|承包|业主"
    r"|除|如(?!数)|若|因(?!素)|凡|当(?![日月年天])|在(?!建)|每(?:逾期|延期|迟延|延迟|拖延|延误|日|天)"
    r"|本合同|本协议|本条|逾期|违约)"
)


def single_article_no(location: str) -> str | None:
    """整个位置就是一个「第X条」（「第9.2条」「第十一条」）时返回条号的原写法，否则返回 None。"""
    m = _SINGLE_RE.fullmatch(location.strip())
    return m.group(1) if m else None


def strip_repeated_clause_no(text: str, location: str) -> tuple[str, str]:
    """
    违约条款原文开头带着与引用位置相同的条款号（「9.2 除不可抗力……」「第9.2条 甲方……」）时去掉，
    免得写成「依据合同第9.2条约定，9.2 除不可抗力……」（#282）。正面判断：条号（可带「条」，或写成「第X条」）
    加可选分隔（空白、顿号、点、冒号）之后，只有正文以条款常见开头词（甲方、除、如、逾期……）起头时才去掉；
    其余一律原样保留（「9 工作日内」「9.2亿元」「9. 5万元」「第9条约定的款项」），宁可重复写条号也不删原文。
    开头是别的号（「9.21」「9.2.1」）、位置不是单一条款号（「第11.3条及第2条」、【待补充】）时同样不动。
    返回（引用的原文, 去掉的条号原文）；没去掉时第二项为空串。
    """
    no = single_article_no(location)
    if not no:
        return text, ""
    no_re = re.sub(r"[.．]", "[.．]", no)
    numbered = rf"第\s*{no_re}\s*条"
    if no[0].isdigit():
        numbered = rf"(?:{numbered}|{no_re}(?:\s*条)?)"
    head = text.lstrip()
    hit = re.match(rf"({numbered})[\s、.．:：]*(?={_CLAUSE_START})", head)
    return (head[hit.end():], hit.group(1).strip()) if hit else (text, "")


# ── 到原文里找条款号 ──────────────────────────────────────────────────────────
# 条款位置是系统拼的写法（「第四条第4.1条」「第二条第2.2款」「第五条5.1及第一条」），原文写的是「第四条」标题与
# 行首「4.1 甲方……」，按字面找不到。取出各级条款号，到原文里找「条款编号」形态的同一个号：
#   - 「第N条 / 款 / 项」（中文或阿拉伯数字）；
#   - 行首的「N.」「N、」「N 汉字」、中文标题「四、」；
#   - 多级号「4.1」：「第4.1条」，或位于行首，或后面紧跟顿号、句点、冒号、空白、汉字；同一行内后面第一个非空白字是
#     「万 / 元 / % / 米 / 年 / 月 / 日」等单位的不算（「4.1 万元」「4.1 米」是金额、数量，行首的也一样），单位字后面
#     还紧接别的汉字的是条款标题（「4.1 日常维护」「4.1 台数及型号」），照算条号（`_unit_follows`）。前后连着别的数字
#     或小数点的不算（日期「2024.4.1」、「4.1.2」里的 4.1）。
# 最细一级的号必须找到；写成中文数字的条号（「第四条」）也要找到同一个条号。
_TOKEN_RE = re.compile(rf"第?({_DOTTED})[条款项]?|{_LEVEL}")
# 组合位置：「第五条5.1及第一条」按「及」后面跟着条号的地方切开；「第二条（合同价格及付款方式）」不切
_PART_SPLIT_RE = re.compile(r"及(?=[^及]*第)")
# 去掉条号后剩下的字里不许再有数字、「第」「章」「节」：「第（2）项」「第十九章」这类认不出的写法整段按字面核对
_LEFTOVER_BAD_RE = re.compile(r"[\d第章节]")
_PUNCT_RE = re.compile(r"[（）()【】〔〕\[\]、，,。.:：;；\s“”\"'‘’《》]")
_LEVEL_RE = re.compile(_LEVEL)
_CN_HEADING_RE = re.compile(rf"(?m)^[ \t　]*([{CN_NUMERAL_CHARS}]+)[ \t　]*、")
_UNIT_AFTER_NO = "万元%‰台年月日天个倍号米亿千百"

_Nums = tuple[int, ...]  # 一个条号的各级数字：「4.1」→ (4, 1)


def _is_finest(nums: _Nums, others: list[_Nums]) -> bool:
    """nums 是不是最细一级：不是 others 里别的条号的上级（「4」是「4.1」的上级）。"""
    return not any(len(o) > len(nums) and o[: len(nums)] == nums for o in others)


def clause_parts(value: str) -> list[tuple[list[_Nums], str]] | None:
    """
    把条款位置拆成各段（「及」连接的组合位置），每段给出要在原文里找到的条号（最细一级，加上写成
    中文数字的条号）与条号后面的说明文字（「第一条总则」的「总则」）。
    取不出条号、剩下的字里还有认不出的编号时返回 None（调用方按字面核对）；跨了另一份合同的（「第2条及战略合同第10条」
    「第2条及框架协议第10条」）两处条号在两份文件里、逐页核对不了，也返回 None——这里只看有没有「战略」「框架」字样，
    与争议条款原文是否只转引战略合同（doc_search.refers_to_strategic）不是一回事。
    条号前面的文件名（「战略合同」「分包合同专用条件」）不核对：来源文件由锚定按页定。
    """
    value = re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))
    segments = _PART_SPLIT_RE.split(value)
    if len(segments) > 1 and ("战略" in value or "框架" in value):
        return None
    parts = []
    for segment in segments:
        tokens = list(_TOKEN_RE.finditer(segment))
        leftover = _TOKEN_RE.sub("", segment)
        if not tokens or _LEFTOVER_BAD_RE.search(leftover):
            return None
        nos: list[tuple[_Nums, bool]] = []  # (各级数字, 是不是中文数字写的)
        for m in tokens:
            if m.group(1):
                nos.append((tuple(int(x) for x in m.group(1).split(".")), False))
            elif (n := cn_int(m.group(2))) is not None:
                nos.append(((n,), not m.group(2).isdigit()))
            else:
                return None
        all_nums = [nums for nums, _ in nos]
        required = list(dict.fromkeys(nums for nums, is_cn in nos if is_cn or _is_finest(nums, all_nums)))
        parts.append((required, _PUNCT_RE.sub("", leftover[tokens[0].start() :])))
    return parts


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


def _find_no(nums: _Nums, text: str) -> int | None:
    """条号 nums 以条款编号的形态出现在 text（已 NFKC）里的位置；没有返回 None。"""
    if len(nums) == 1:
        n = nums[0]
        for m in _LEVEL_RE.finditer(text):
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


def find_clause_parts(parts: list[tuple[list[_Nums], str]], page: str, document: str) -> int | None:
    """
    条款位置（`clause_parts` 的结果）在这一页命中的位置：第一段最细一级的条号要在这一页（页码按它定）；其余条号
    （中文数字条号、组合位置的后几段）与条号后面的说明文字在同一份文件里找到即可（「第五条及第一条」两条常在不同页）。
    """
    page_n = unicodedata.normalize("NFKC", page)
    doc_n = unicodedata.normalize("NFKC", document)
    doc_stripped = re.sub(r"\s+", "", doc_n)
    first = parts[0][0]
    finest_first = next((n for n in first if _is_finest(n, first)), first[0])
    pos = _find_no(finest_first, page_n)
    if pos is None:
        return None
    for required, note in parts:
        if note and note not in doc_stripped:
            return None
        if any(_find_no(n, doc_n) is None for n in required if n != finest_first):
            return None
    return pos
