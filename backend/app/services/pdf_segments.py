# 合并文件的分段建议：客户把整案材料合成一份 PDF 传来时，按每页开头的标题与 PDF 书签猜各份材料的分界，
# 在材料确认页预先填好，由律师核对后再拆分（services/pdf_split）。纯规则，不调 OCR / LLM；没有文字的扫描页看不出标题，
# 不猜（宁缺勿造），由律师看缩略图划分。
from __future__ import annotations

import re
from collections.abc import Callable, Sequence

from pydantic import BaseModel, Field

from app.services.doc_types import DocType


class Segment(BaseModel):
    """合并文件里的一段：第 start–end 页（1 起、两端都含）是一份 type 类材料。"""

    start: int = Field(ge=1)
    end: int = Field(ge=1)
    type: DocType = "未知"


# 整行就是标题才算。认单个文件类型的口径（开头 300 字含关键词）太宽：合同正文页常提到「验收报告」「合同」，
# 逐页套用会把一份合同切碎。顺序有意义：「战略合同补充协议」归战略合同，「安装合同补充协议」归补充协议
_TITLE_RULES: list[tuple[re.Pattern[str], DocType]] = [
    (re.compile(r"审批表$"), "审批表"),
    (re.compile(r"(?:战略|框架)(?:合作)?(?:合同|协议)(?:书|文件)?(?:之?补充(?:协议|合同)[一二三四五六七八九十\d]*)?$"), "战略合同"),
    (re.compile(r"(?:补充协议|合同修改单|变更协议)[一二三四五六七八九十\d]*$"), "补充协议"),
    (re.compile(r"(?:检验|验收|检测)报告(?:书)?$"), "验收报告"),
    (re.compile(r"合同(?:书)?$"), "合同"),
]
# 标题后常跟的括注（「安装合同（正本）」）去掉再比
_TRAILING_NOTE_RE = re.compile(r"[（(][^（）()]*[）)]$")
# 附件页的标题（「附件三 电梯验收报告」）是所在材料的一部分；目录行带点线和页码
_NOT_A_TITLE_RE = re.compile(r"^(?:附件|附表|附录|第[一二三四五六七八九十百\d]+[条章节])|[：:。；;，,]|\.{3}|…")
_TITLE_LINES = 3  # 标题在页首；前面最多有公司名、编号这样的短行
_MAX_TITLE_CHARS = 40
_FILE_EXT_RE = re.compile(r"\.(?:pdf|docx?|jpe?g|png)$", re.I)


def title_type(line: str) -> DocType | None:
    """一行文字是不是某类材料的标题。"""
    text = re.sub(r"\s+", "", line)
    if not text or len(text) > _MAX_TITLE_CHARS or _NOT_A_TITLE_RE.search(text):
        return None
    text = _TRAILING_NOTE_RE.sub("", text)
    for pattern, doc_type in _TITLE_RULES:
        if pattern.search(text):
            return doc_type
    return None


def page_title_type(text: str) -> DocType | None:
    """一页开头几行里有没有材料标题；返回第一个认出的类型。"""
    lines = [ln for ln in text.splitlines() if ln.strip()][:_TITLE_LINES]
    return next((t for t in map(title_type, lines) if t), None)


def _bookmark_starts(
    outline: Sequence[tuple[int, str, int]], file_type: Callable[[str], DocType]
) -> dict[int, DocType]:
    """
    顶层书签：合并工具常把每份原文件名写成一个书签。书签带扩展名的就是文件名，按文件名关键词认；
    否则按标题口径认，免得把合同自己的章节书签（「第三章 合同价款」）当成另一份材料。
    """
    starts: dict[int, DocType] = {}
    for level, title, page in outline:
        if level != 1 or page < 1:
            continue
        found = file_type(title) if _FILE_EXT_RE.search(title.strip()) else title_type(title)
        if found and found != "未知":
            starts.setdefault(page, found)
    return starts


def suggest_segments(
    page_texts: Sequence[str],
    outline: Sequence[tuple[int, str, int]],
    file_type: Callable[[str], DocType],
) -> list[Segment]:
    """
    猜各份材料的分界。类型变了才另起一段：合同每页页眉都印着合同名、一份份检验报告连着放，都不切碎。
    认出的类型不到两种时返回空列表（看不出是合并文件）。第一个标题之前的页单列一段「未知」，交律师归类。

    page_texts：逐页文字（乱码页给空串）；outline：PDF 书签（层级, 标题, 页码）；
    file_type：按文件名关键词认类型的函数。
    """
    starts = {i: t for i, text in enumerate(page_texts, 1) if (t := page_title_type(text))}
    starts |= {p: t for p, t in _bookmark_starts(outline, file_type).items() if p <= len(page_texts)}
    bounds: list[tuple[int, DocType]] = []
    for page in sorted(starts):
        if not bounds or bounds[-1][1] != starts[page]:
            bounds.append((page, starts[page]))
    if len({t for _, t in bounds}) < 2:
        return []
    if bounds[0][0] > 1:
        bounds.insert(0, (1, "未知"))
    ends = [page - 1 for page, _ in bounds[1:]] + [len(page_texts)]
    return [Segment(start=p, end=end, type=t) for (p, t), end in zip(bounds, ends)]
