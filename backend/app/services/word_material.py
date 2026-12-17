# 审核工作区里的 Word 材料（#247）：Word 不转 PDF、不暂存，材料面板显示系统解析出的文字，并标出字段值所在的位置。
#
# 哪些是 Word：扩展名 .docx、没有暂存编号的材料（file_parser._parse_docx 的输出：整份解析成一页，page_count 为 1）。
# 能不能在面板查看 PDF 仍只看 material_location.is_viewable，本模块不改它；Word 走这里的独立判断。
#
# 材料引用：Word 没有暂存编号，按会话编号与它在本会话材料里的序号单向散列得出（与 PDF 的材料引用同样不透明、
# 不含文件名）；会话里的材料列表落在 checkpoint 里、不再变，序号稳定。引用只在本会话的 Word 材料里比对。
#
# 标出位置（word_mark）的口径同文字页画框（material_highlight，#252 维护者决定）：只标与字段值逐字相同的文字。
#   标出   —— 锚定按字面命中（anchor_literal 为 True），命中片段（anchor）按锚定的比对口径（anchoring.literal_hits：
#             NFKC 归一、去掉全部空白）在解析文字里找到、守数字边界（anchoring.digit_bounded，口径随锚定的命中步骤：
#             空白写法相同的按原文判，其余按去空白后的文字判，见 _literal_spans）。
#             同一片段出现多处时标锚定取的那一处，其余处数放 others，面板提示
#             「文中另有 N 处相同文字」；相互重叠的命中是同一串字，只算一处。锚定先按折叠空白后的精确子串找
#             （_exact_hit），找不到才按去掉全部空白找（_fuzzy_hit），所以「锚定取的那一处」是第一处空白写法也相同的
#             命中，没有这样的命中时才是第一处（值「甲 乙」在原文「甲乙……甲 乙」里标后一处）。
#   不标   —— 等价命中（金额、日期、台数、条款号写法不同，unmarked 为 equivalent）：命中片段只是值本身，按字面找会
#             标到别处；字面命中却找不到、或升级前的字段没有 anchor_literal（unmarked 为 not_located）。
# 位置按 UTF-16 下标给出：前端按 JavaScript 字符串下标切文字，扩展区汉字占两个单位。
# 不改 Word 解析，也不改锚定：这里只按锚定已经得出的命中片段在同一段文字里找位置。
from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Literal

from app.services.anchoring import digit_bounded, literal_hits

Unmarked = Literal["equivalent", "not_located"]


def is_word(file: dict) -> bool:
    """解析自 Word（.docx）、没有暂存编号的材料。"""
    name = str(file.get("filename") or "").lower()
    return name.endswith(".docx") and not file.get("file_id") and not file.get("is_scanned")


def word_ref(run_id: str, index: int) -> str:
    """会话内 Word 材料的不透明引用：由会话编号与材料序号单向散列得出，不含文件名。"""
    return hashlib.sha256(f"{run_id}:word:{index}".encode()).hexdigest()[:32]


def word_ref_of(run_id: str, file: dict, files: list[dict]) -> str | None:
    """本会话材料里这份 Word 的引用；不是 Word 返回 None。按对象找序号，同名材料也分得清。"""
    if not is_word(file):
        return None
    for i, f in enumerate(files):
        if f is file:
            return word_ref(run_id, i)
    return None


def word_text(file: dict) -> str:
    """面板显示的文字：锚定比对用的同一段（解析出的第 1 页，即整份 Word）。"""
    pages = file.get("pages") or []
    if pages and isinstance(pages[0], dict) and isinstance(pages[0].get("text"), str):
        return pages[0]["text"]
    return str(file.get("text") or "")


def find_word(run_id: str, ref: str, files: list[dict]) -> str | None:
    """本会话 Word 材料里与引用对应的那份的文字；对不上任何 Word 返回 None。"""
    for i, f in enumerate(files):
        if is_word(f) and word_ref(run_id, i) == ref:
            return word_text(f)
    return None


def _utf16(text: str, index: int) -> int:
    """Python 下标换成 UTF-16 下标（前端 JavaScript 字符串的下标）。"""
    return len(text[:index].encode("utf-16-le")) // 2


def _collapsed(text: str) -> str:
    """NFKC 归一、折叠连续空白（同锚定 _normalize 的口径）。"""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()


def _literal_spans(text: str, anchor: str) -> list[tuple[int, int]]:
    """命中片段在原文里逐字命中的各处 [start, end)（原文下标），守数字边界，重叠的只算最前面那一处。"""
    stripped, hits = literal_hits(anchor, text)
    if not hits:
        return []
    # 处理后文字的第 i 个字来自原文的哪个字：逐字做与 literal_hits 相同的 NFKC 归一、去空白
    owner = [
        i
        for i, c in enumerate(text)
        for n in unicodedata.normalize("NFKC", c)
        if not n.isspace()
    ]
    if len(owner) != len(stripped):
        return []  # 逐字归一与整段归一结果不同（组合字符等），对不准位置
    length = len(literal_hits(anchor, anchor)[0])
    wanted = _collapsed(anchor)
    spans: list[tuple[int, int]] = []
    next_free = 0
    for h in hits:
        if h < next_free:
            continue
        start, end = owner[h], owner[h + length - 1] + 1
        # 数字边界按锚定认这一处的口径判（PR #315 Codex 评审）：空白写法也相同的（_exact_hit，折叠空白后比）看原文里
        # 紧挨着的字，空白、换行隔开数字；其余（_fuzzy_hit，去掉全部空白后比）按去空白后的文字判，
        # 账号「6222 900\n00AZ」里的「90000AZ」去空白后紧连数字，锚定不取，这里也不标、不算另一处
        exact = _collapsed(text[start:end]) == wanted and digit_bounded(text, start, end)
        if not (exact or digit_bounded(stripped, h, h + length)):
            continue
        spans.append((start, end))
        next_free = h + length
    return spans


def word_mark(text: str, anchor: str | None, literal: bool | None) -> dict:
    """
    Word 文字里标出的位置：{mark: {start, end} 或 None, others: 其余相同文字的处数, unmarked: 不标的原因或 None}。
    """
    if literal is not True or not anchor:
        reason: Unmarked = "equivalent" if literal is False else "not_located"
        return {"mark": None, "others": 0, "unmarked": reason}
    spans = _literal_spans(text, anchor)
    if not spans:
        return {"mark": None, "others": 0, "unmarked": "not_located"}
    # 锚定先认空白写法也相同的那一处（_exact_hit），没有才认第一处（_fuzzy_hit）
    wanted = _collapsed(anchor)
    start, end = next(
        ((s, e) for s, e in spans if _collapsed(text[s:e]) == wanted), spans[0]
    )
    return {
        "mark": {"start": _utf16(text, start), "end": _utf16(text, end)},
        "others": len(spans) - 1,
        "unmarked": None,
    }


def word_log(word: dict) -> dict:
    """
    Word 标注的运行日志字段（PR #315 维护者决定第 3 点）：与 PDF 画框的 material_highlight 同一口径，只有类别与计数，
    不含取值、文件名。result 为 marked（逐字命中、标出了）/ equivalent（写法不同）/ not_located（未能标出）；
    hits 为标出时文中相同文字的处数（标出的那一处加其余处），没标出为 0；material 固定为 word，页码固定为 1。
    """
    marked = word.get("mark") is not None
    return {
        "material": "word",
        "page": 1,
        "result": "marked" if marked else (word.get("unmarked") or "not_located"),
        "hits": 1 + int(word.get("others") or 0) if marked else 0,
    }


def word_location(
    run_id: str, file: dict, files: list[dict], node: dict, reason: str
) -> dict | None:
    """
    字段出处是这份 Word 时的材料定位：{material, page: 1, reason, word}。值命中的标出位置；原文未找到（not_found）
    的只显示文字、不标（这段文字里没有找到这个值）。不是 Word 返回 None。
    """
    ref = word_ref_of(run_id, file, files)
    if ref is None:
        return None
    if reason == "not_found":
        word = {"mark": None, "others": 0, "unmarked": None}
    else:
        anchor = node.get("anchor")
        literal = node.get("anchor_literal")
        word = word_mark(
            word_text(file),
            anchor if isinstance(anchor, str) else None,
            literal if isinstance(literal, bool) else None,
        )
    return {"material": ref, "page": 1, "reason": reason, "word": word}
