# 合并文件的分段建议：客户把整案材料合成一份 PDF 传来时，按每页开头的标题与 PDF 书签猜各份材料的分界，
# 在材料确认页预先填好，由律师核对后再拆分（services/pdf_split）。纯规则，不调 OCR / LLM；没有文字的扫描页看不出标题，
# 不猜类型（宁缺勿造），由律师看缩略图划分。
from __future__ import annotations

import re
from collections.abc import Callable, Collection, Sequence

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
    # 审批系统导出的表，页首标题常是流程名：「某某公司诉讼流程」「某某公司诉讼审批流程」
    (re.compile(r"审批表$|诉讼(?:审批)?流程(?:表)?$"), "审批表"),
    (re.compile(r"(?:战略|框架)(?:合作)?(?:合同|协议)(?:书|文件)?(?:之?补充(?:协议|合同)[一二三四五六七八九十\d]*)?$"), "战略合同"),
    (re.compile(r"(?:补充协议|合同修改单|变更协议)[一二三四五六七八九十\d]*$"), "补充协议"),
    (re.compile(r"(?:检验|验收|检测)报告(?:书)?$"), "验收报告"),
    (re.compile(r"合同(?:书)?$"), "合同"),
]
# 标题后常跟的括注（「安装合同（正本）」）去掉再比；material_type 认起诉状标题也用
TRAILING_NOTE_RE = re.compile(r"[（(][^（）()]*[）)]$")
# 附件页的标题（「附件三 电梯验收报告」）是所在材料的一部分；目录行带点线和页码
_NOT_A_TITLE_RE = re.compile(r"^(?:附件|附表|附录|第[一二三四五六七八九十百\d]+[条章节])|[：:。；;，,]|\.{3}|…")
# 正文折行后，后半句常正好以「检验报告」「补充协议」结尾，看着像标题：带正文用语的不算。
# 「应」「的」只认正文里的写法，「电梯供应及安装合同」「虚构美的置业项目安装合同」「安装合同的补充协议」不受影响
_BODY_WORDS_RE = re.compile(
    r"甲方|乙方|双方|提交|提供|出具|取得|签订|签署|涉及|根据|按照|依据|以及|有权|解除|履行"
    r"|[本该原]合同|[本该原]协议|应(?:当|在|于|向|按|由|将|自|先|提|取|付)"
    r"|(?<!美)的(?!补充|变更|修改)"
)
# 标题前面出现过附件编号（「附件三」单独一行）、条款号或写完的正文句子：这一页是某份材料的中间页，下面的不算标题
_INNER_PAGE_RE = re.compile(r"^(?:附件|附表|附录|第[一二三四五六七八九十百\d]+条)|[。；，]")
_PAGE_NO_RE = re.compile(r"^(\d{1,3})/(\d{1,3})$")  # 审批系统导出的页首第一行是「3/5」这样的页码
_TITLE_LINES = 3  # 标题在页首；前面最多有公司名、编号这样的短行
_MAX_TITLE_CHARS = 40
_FILE_EXT_RE = re.compile(r"\.(?:pdf|docx?|jpe?g|png)$", re.IGNORECASE)


def title_type(line: str) -> DocType | None:
    """一行文字是不是某类材料的标题。"""
    text = re.sub(r"\s+", "", line)
    if not text or len(text) > _MAX_TITLE_CHARS or _NOT_A_TITLE_RE.search(text):
        return None
    if _BODY_WORDS_RE.search(text):
        return None
    text = TRAILING_NOTE_RE.sub("", text)
    for pattern, doc_type in _TITLE_RULES:
        if pattern.search(text):
            return doc_type
    return None


def page_title_type(text: str) -> DocType | None:
    """一页开头几行里有没有材料标题；返回第一个认出的类型。"""
    lines = [re.sub(r"\s+", "", ln) for ln in text.splitlines() if ln.strip()][:_TITLE_LINES]
    for line in lines:
        if found := title_type(line):
            return found
        # 「甲方：某某公司」这样的栏目行可以排在标题前面，不算正文
        if _INNER_PAGE_RE.search(line) or (_BODY_WORDS_RE.search(line) and not re.search(r"[：:]", line)):
            return None
    return None


def _continues_previous(text: str) -> bool:
    """页首印着「3/5」：是同一份材料的第 3 页，页首的表格内容（审批表里列着「检验报告」「安装合同」）不是新材料的标题。"""
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    m = _PAGE_NO_RE.match(first)
    return bool(m) and 1 < int(m[1]) <= int(m[2])


def _bookmark_starts(
    outline: Sequence[tuple[int, str, int]], file_type: Callable[[str], DocType]
) -> tuple[dict[int, DocType], set[int]]:
    """
    顶层书签：合并工具常把每份原文件名写成一个书签。书签带扩展名的就是文件名，按文件名关键词认，认不出类型的
    （「001.pdf」）也是一处分界，类型写「未知」；否则按标题口径认，免得把合同自己的章节书签（「第三章 合同价款」）
    当成另一份材料。返回（各分界页的类型, 每个书签各是一份材料的页）：认不出类型的图片书签（「IMG_001.jpg」）常是
    一页一个，连着的合成一段，不各算一份。
    """
    starts: dict[int, DocType] = {}
    whole_files: set[int] = set()
    for level, title, page in outline:
        if level != 1 or page < 1:
            continue
        ext = _FILE_EXT_RE.search(title.strip())
        found = file_type(title) if ext else title_type(title)
        if found and starts.get(page, "未知") == "未知":
            starts[page] = found
        if ext and ext[0].lower() in (".pdf", ".doc", ".docx"):
            whole_files.add(page)
    return starts, whole_files


def suggest_segments(
    page_texts: Sequence[str],
    outline: Sequence[tuple[int, str, int]],
    file_type: Callable[[str], DocType],
    image_pages: Collection[int] = (),
) -> list[Segment]:
    """
    猜各份材料的分界。类型变了才另起一段：合同每页页眉都印着合同名、一份份检验报告连着放，都不切碎；
    认不出类型的文件名书签说不清与前一份是否同类，各自成段。不到两段时返回空列表（看不出是合并文件）。
    第一个标题之前的页单列一段「未知」，交律师归类。只认出一个标题时，前面都是扫描图页、标题页是文字版，
    或分界是文件名书签，才算合并文件：前面是空白页或有文字的页（哪怕只有几个字），多半是同一份材料的封面，不提示。

    审批表是审批系统导出的文字版：它后面第一张扫描图页多半是另一份扫描材料，另起一段「未知」，免得把几十页
    扫描合同算进审批表。别的类型不这样切——文字版合同里夹着扫描的签字页很常见。空白页、字很少的末页也不切。

    page_texts：逐页文字（乱码页给空串）；outline：PDF 书签（层级, 标题, 页码）；
    file_type：按文件名关键词认类型的函数；image_pages：没有文字层的扫描图页（空白页不算）。
    """
    total = len(page_texts)
    titles = {
        i: t for i, text in enumerate(page_texts, 1)
        if (t := page_title_type(text)) and not _continues_previous(text)
    }
    marked, whole_files = _bookmark_starts(outline, file_type)
    starts = titles | {p: titles.get(p, t) if t == "未知" else t for p, t in marked.items() if p <= total}
    bounds: list[tuple[int, DocType]] = []
    for page in range(1, total + 1):
        found = starts.get(page)
        if found is None:
            in_text_approval = bounds and bounds[-1][1] == "审批表" and bounds[-1][0] not in image_pages
            if in_text_approval and page in image_pages:
                bounds.append((page, "未知"))
        elif not bounds or bounds[-1][1] != found or (found == "未知" and page in whole_files):
            bounds.append((page, found))
    if not bounds:
        return []
    first = bounds[0][0]
    if len(bounds) == 1:
        scans_first = first in titles and all(p in image_pages for p in range(1, first))
        if first == 1 or not (scans_first or first in whole_files):
            return []
    if first > 1:
        bounds.insert(0, (1, "未知"))
    ends = [page - 1 for page, _ in bounds[1:]] + [total]
    return [Segment(start=p, end=end, type=t) for (p, t), end in zip(bounds, ends)]
