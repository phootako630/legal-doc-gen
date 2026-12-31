# 合并文件的分段建议：客户把整案材料合成一份 PDF 传来时，按每页开头的标题与 PDF 书签猜各份材料的分界，
# 在材料确认页预先填好，由律师核对后再拆分（services/pdf_split）。纯规则，不调 OCR / LLM；没有文字的扫描页看不出标题，
# 不猜类型（宁缺勿造），由律师看缩略图划分。
# 认标题的规则（`title_type`、`is_unread_head` 等）也放在这里，认单份材料类型（services/material_type）共用。
from __future__ import annotations

import re
from collections.abc import Callable, Collection, Sequence
from itertools import takewhile

from pydantic import BaseModel, Field

from app.services.doc_types import UNREAD_TYPE, DocType


class Segment(BaseModel):
    """合并文件里的一段：第 start–end 页（1 起、两端都含）是一份 type 类材料。"""

    start: int = Field(ge=1)
    end: int = Field(ge=1)
    type: DocType = "未知"


# 签证、报价、结算资料的名称（#609）：文件名里含有、或整行标题以它结尾。
# 「签证的协议」「结算方式补充协议」不是。合同常附「报价单」，和合同名写在一起时说不准是哪一种，单独列出
_OWN_NAMES = r"(?:工程(?:施工)?|施工)联系单|签证(?:工程量)?(?:确认)?[单书]|签证资料|报价确认[单书]|结算(?:[单书]|资料)"
UNREAD_NAMES = rf"(?:{_OWN_NAMES}|报价[单书])"
# 「某某安装合同结算书」是一份材料的名称；「安装合同及报价单」「安装合同暨报价单」里还有合同，不算。文件名、标题同一口径
_AND = "及和与暨兼含附+＋&/／"
_JOINED = f"{_AND}、,，"
_CONTRACT_THEN = rf"(?:合同|协议)[^{_JOINED}]*"
CONTRACT_THEN_UNREAD = rf"{_CONTRACT_THEN}{UNREAD_NAMES}"
# 合同正文折行后也会以这些名称结尾（「竣工验收合格后30日内递交结算资料」）：带这些用语的不算标题
_UNREAD_BODY = r"报送|递交|上报|编制|办理|审核|审定|收到|凭|[日天]内|(?:合格|完成|完工|竣工)后|以(?:现场|工程|签证|结算|报价)"
# 整行就是标题才算。认单个文件类型的口径（开头 300 字含关键词）太宽：合同正文页常提到「验收报告」「合同」，
# 逐页套用会把一份合同切碎。顺序有意义：「战略合同补充协议」归战略合同，「安装合同补充协议」归补充协议
_TITLE_RULES: list[tuple[re.Pattern[str], DocType]] = [
    # 审批系统导出的表，页首标题常是流程名：「某某公司诉讼流程」「某某公司诉讼审批流程」
    (re.compile(r"审批表$|诉讼(?:审批)?流程(?:表)?$"), "审批表"),
    (re.compile(r"(?:战略|框架)(?:合作)?(?:合同|协议)(?:书|文件)?(?:之?补充(?:协议|合同)[一二三四五六七八九十\d]*)?$"), "战略合同"),
    (re.compile(r"(?:补充协议|合同修改单|变更协议)[一二三四五六七八九十\d]*$"), "补充协议"),
    (re.compile(r"(?:检验|验收|检测)报告(?:书)?$"), "验收报告"),
    (
        re.compile(
            rf"^(?!.*(?:{_UNREAD_BODY}))(?:(?!.*(?:合同|协议))|(?=.*{_CONTRACT_THEN}(?:{_OWN_NAMES})))"
            rf".*{UNREAD_NAMES}[一二三四五六七八九十\d]*$"
        ),
        UNREAD_TYPE,
    ),
    (re.compile(r"合同(?:书)?$"), "合同"),
]
# 「工程施工联系单 编号：XXXX-011」：编号与标题印在同一行，去掉再比
_NO_TAIL = r"(?:编号|N[oO][.．]?)[：:]?[^：:]*$"
_UNREAD_NO_RE = re.compile(rf"({UNREAD_NAMES}){_NO_TAIL}")
# 移交清单的名称（#621），见 `is_handover_head`。「验收移交单」「验收合格移交单」可能就是验收材料，说不准，不算
_HANDOVER_NAMES = r"(?:移交|交接)清?单"
_HANDOVER_NO_RE = re.compile(rf"({_HANDOVER_NAMES}){_NO_TAIL}")
_HANDOVER_TITLE_RE = re.compile(
    rf"^(?!.*(?:{_UNREAD_BODY}))(?!.*(?:验收|检验)(?:合格)?{_HANDOVER_NAMES})"
    rf".*{_HANDOVER_NAMES}[一二三四五六七八九十\d]*$"
)
# 说到别的材料的词；「台同」是扫描识别错的「合同」
_MATERIAL_WORDS = r"[合台]同|协议|报告|审批|验收|检验|检测"
# 「安装合同及资料移交清单」「检验报告、移交单」里可能还有真的合同、报告，不算；「合同、图纸移交清单」「电梯部件及资料移交清单」算
_JOINED_HANDOVER_RE = re.compile(rf"(?:{_MATERIAL_WORDS}).*(?:[{_AND}].*|[{_JOINED}]){_HANDOVER_NAMES}")
# 标题前面的行先去掉同一行的编号：「安装合同编号：1」是栏目，去掉后不剩材料名；「检验报告 报告编号：1」是标题
_SAME_LINE_NO_RE = re.compile(r"(?:合同|报告)?(?:编号|N[oO][.．：:\d]).*$")
# 检验报告、合同的正文才有的写法：和清单写在同一页
_OTHER_BODY_RE = re.compile(r"检[验测]结论|第[一二三四五六七八九十百\d]+条")
# Word 清单里写成一段的一行：「2 电梯监督检验报告 2 份 原件」
_LISTED_ROW_RE = re.compile(r"^\d.*\d[份张本套]")
# 移交清单标题下面出现这样的行，就到了清单：再往下写的「电梯监督检验报告」「安装合同」是列着的材料，不是标题。
# 序号行（「3号……」「2099年度……」不是）、没有冒号的表头，和「移交日期：」「现移交以下资料」。「项目名称：」哪种材料都有，不算
_LISTING_RE = re.compile(
    r"^[\d①-⑳]+(?![\d号#栋年])|^[^：:]*(?:序号|名称|数量|份数|备注)[^：:]*$"
    r"|移交.*(?:[：:]|以下|下列)|(?:以下|下列).*移交"
)
# 说到材料的栏目：「合同名称：」「验收日期：」「检验单位（盖章）：」。「电梯安装合同：」是标题
_COLUMN_RE = re.compile(
    r"^[^：:]*(?:名称|编?号|日期|时间|单位|人员?|甲方|乙方|金额)(?:[（(][^（）()]*[）)])?[：:]"
)
# 合同、协议的名称，比 `_TITLE_RULES` 宽：「安装协议」「安装合同文件」「安装合同及报价单」「安装合同 2024版」
# 「安装合同 No.GC-001」也算，「安装合同签证单及结算书」不算
_CONTRACT_NAME_RE = re.compile(
    r"(?:合同|协议)(?:(?:书|文件|文本|条款)?(?:第?[^一-鿿]+(?:年?版|号)?)?$"
    rf"|(?!-?(?:{_OWN_NAMES})).*[{_JOINED}].*{UNREAD_NAMES}$)"
)
# 后面跟着的编号先去掉。「安装合同 编号：1」的「合同」是合同名的，留下；「合同编号：1」「虚构小区 合同编号：1」的是栏目名。
# 编号后面还写着「结算书」的，不去掉
_CONTRACT_NO_RE = re.compile(
    r"[（(]?(?:(?<!安装|买卖|采购|供应|供货|销售|购销|订货|承揽|承包|分包|施工|工程|设备|电梯|改造|维修|维保|保养)合同)?"
    rf"(?!.*{UNREAD_NAMES}$)(?:(?:编号|号|N[oO][.．]?)[：:][^：:]*|编号[^一-鿿：:]+)$"
)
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
# 标题上面的页眉：没有汉字的行（商标、标语）、表单编号「XG-XX00-GC-0000 第1版」、单独一行公司名
_LETTERHEAD_RE = re.compile(r"^[^一-鿿]*(?:第[\d一二三四五六七八九十]+版)?$|^[^：:。；;，,]+公司$")
_TITLE_LINES = 3  # 标题在页首；前面最多有公司名、编号这样的短行
_MAX_TITLE_CHARS = 40
_FILE_EXT_RE = re.compile(r"\.(?:pdf|docx?|jpe?g|png)$", re.IGNORECASE)


def _title_text(line: str) -> str:
    """一行标题去掉末尾的括注；不像标题的返回空串。"""
    if len(line) > _MAX_TITLE_CHARS or _NOT_A_TITLE_RE.search(line) or _BODY_WORDS_RE.search(line):
        return ""
    return TRAILING_NOTE_RE.sub("", line)


def names_contract(line: str) -> bool:
    """
    一行（`head_lines`）是不是合同、协议的名称。只用来挡住归入签证、报价、结算资料，不用来认「合同」（#609），所以比
    `title_type` 宽：「虚构小区的电梯安装合同」也算。
    """
    return bool(_CONTRACT_NAME_RE.search(_title_text(_CONTRACT_NO_RE.sub("", line).replace("的", ""))))


def title_type(line: str) -> DocType | None:
    """一行文字是不是某类材料的标题。"""
    text = _title_text(_UNREAD_NO_RE.sub(r"\1", re.sub(r"\s+", "", line)))
    if not text:
        return None
    for pattern, doc_type in _TITLE_RULES:
        if pattern.search(text):
            return doc_type
    return None


def head_lines(text: str) -> list[str]:
    """
    各非空行，去掉空白和首页 OCR 带的 markdown 记号；字距拉得很开、一字一行的标题（「结\\n算\\n书」，
    中间可能有空行）合成一行。
    """
    lines: list[str] = []
    in_run = False
    for raw in text.splitlines():
        line = re.sub(r"[\s#*]+", "", raw)
        if not line:
            continue
        single = re.fullmatch(r"[\u4e00-\u9fff]", line) is not None
        if single and in_run:
            lines[-1] += line
        else:
            lines.append(line)
        in_run = single
    return lines


def title_area(lines: Sequence[str]) -> list[str]:
    """
    找签证、报价、结算资料标题的几行（`head_lines`）：先去掉最前面的页眉（`_LETTERHEAD_RE`），再取 `_TITLE_LINES` 行，
    多给一行供合同名后面的「结算书」用。报价确认书的标题常排在商标、标语、表单编号、公司名后面，是第 5 行；
    直接放宽行数会把合同目录、正文里列的「报价单」当成标题。
    """
    start = next((i for i, line in enumerate(lines) if not _LETTERHEAD_RE.search(line)), len(lines))
    return list(lines[start : start + _TITLE_LINES + 1])


def _is_inner_line(line: str) -> bool:
    """标题前出现这样的行，下面的就不是标题。「甲方：某某公司」这样的栏目行可以排在标题前面，不算正文。"""
    return bool(_INNER_PAGE_RE.search(line) or (_BODY_WORDS_RE.search(line) and not re.search(r"[：:]", line)))


def is_unread_head(lines: Sequence[str], *, paged: bool = True) -> bool | None:
    """
    开头几行（`head_lines`）的标题是不是签证、报价、结算资料（#609）：是为真；是合同或别的材料为假；看不出、说不准为 None，
    由文件名定（`material_type`）。合同名和紧接着的名称当成一个标题看，写在一行、换行、中间隔着「合同编号：」都一样。

    说不准的有三种：标题里既有合同名又有「报价单」（合同常附报价单）；paged 为假（Word 看不出分页，合同名可能是
    单独一页的封面）时，合同名换行后才写「结算书」；「合同名 + 结算书」排在目录、附件编号、正文句子下面。这些行下面
    只列着「结算书」、没有合同名的，不是标题，算看不出。
    """
    area = title_area(lines)
    listed = False  # 前面出现过目录、附件编号、正文句子
    for i, line in enumerate(area):
        found = title_type(line)
        if found == UNREAD_TYPE and not listed and i < _TITLE_LINES:
            return True if _clear_after_contract(line) or not any(map(names_contract, area)) else None
        if found not in (None, UNREAD_TYPE, "合同"):
            return False
        if names_contract(line):
            after = next((ln for ln in area[i + 1 :] if _CONTRACT_NO_RE.sub("", ln)), "")
            if title_type(after) != UNREAD_TYPE or after[0] in _JOINED:  # 「及结算资料」里还有合同
                return False
            return True if _clear_after_contract(after) and paged and not listed else None
        listed = listed or "目录" in line or _is_inner_line(line)
    return None


def _clear_after_contract(line: str) -> bool:
    """这一行接在合同名后面，仍写明是签证、报价、结算资料：「结算书」是，「报价单」说不准。"""
    return title_type("合同" + line) == UNREAD_TYPE


def _mentions_material(line: str) -> bool:
    """
    移交清单标题前面、标题到清单之间的一行说到别的材料：「检验报告 第1页 共6页」「安装合同：虚构小区」「报价单」都算；
    冒号后面才说到的（「项目名称：……」）、栏目（`_COLUMN_RE`）不算。
    """
    name = _SAME_LINE_NO_RE.sub("", line)
    in_name = re.search(_MATERIAL_WORDS, re.split(r"[：:]", name)[0]) and not _COLUMN_RE.search(name)
    return title_type(line) is not None or bool(in_name)


def is_handover_head(lines: Sequence[str], *, paged: bool = True) -> bool:
    """
    只有一页的材料，开头几行（`head_lines`）的标题是不是移交清单（#621）：整行以「移交清单」「移交单」「交接清单」「交接单」
    结尾。清单里列着「电梯监督检验报告」「安装合同」，按正文开头的关键词会认成验收报告、合同（`material_type.identify`）。

    认错会把真的验收报告、合同排除掉，说不准的都不算：
    - 标题里、标题前面说到别的材料，或标题在目录、附件编号、正文句子下面；
    - 标题后面、列出清单（`_LISTING_RE`）之前说到别的材料，或同一页写着检验报告、合同的正文（`_OTHER_BODY_RE`）；
    - paged 为假（Word 看不出有几页）时，标题后面说到别的材料，清单行（`_LISTED_ROW_RE`）除外。
    """
    if any(map(_OTHER_BODY_RE.search, lines)):
        return False
    area = title_area(lines)
    for i, line in enumerate(area[:_TITLE_LINES]):
        title = _HANDOVER_NO_RE.sub(r"\1", line.rstrip("：:")).replace("的", "")
        above = area[i - 1] if i and not re.search(r"[：:]", area[i - 1]) else ""  # 标题可能折成两行，栏目行不算
        if _JOINED_HANDOVER_RE.search(above + title):
            return False
        if _HANDOVER_TITLE_RE.search(_title_text(title)):
            after = lines[lines.index(line) + 1 :]
            if not paged:
                return not any(re.search(_MATERIAL_WORDS, ln) and not _LISTED_ROW_RE.search(ln) for ln in after)
            before_list = takewhile(lambda ln: not _LISTING_RE.search(ln), after)
            return not any(map(_mentions_material, before_list))
        if _mentions_material(line) or "目录" in line or _is_inner_line(line):
            return False
    return False


def page_title_type(text: str) -> DocType | None:
    """一页开头几行里有没有材料标题；返回第一个认出的类型。"""
    if is_unread_head(head_lines(text)):
        return UNREAD_TYPE
    lines = [re.sub(r"\s+", "", ln) for ln in text.splitlines() if ln.strip()][:_TITLE_LINES]
    for line in lines:
        if (found := title_type(line)) and found != UNREAD_TYPE:  # 这一类上面已经判过，说不准的不算
            return found
        if _is_inner_line(line):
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
    scan_layer_pages: Collection[int] = (),
) -> list[Segment]:
    """
    猜各份材料的分界。类型变了才另起一段：合同每页页眉都印着合同名、一份份检验报告连着放，都不切碎；
    认不出类型的文件名书签说不清与前一份是否同类，各自成段。不到两段时返回空列表（看不出是合并文件）。
    第一个标题之前的页单列一段「未知」，交律师归类。只认出一个标题时，前面都是扫描图页、标题页是文字版，
    或分界是文件名书签，才算合并文件：前面是空白页或有文字的页（哪怕只有几个字），多半是同一份材料的封面，不提示。

    审批表是审批系统导出的文字版：它后面第一张扫描图页多半是另一份扫描材料，另起一段「未知」，免得把几十页
    扫描合同算进审批表；中间夹着文字版签证、报价、结算资料的也切，免得扫描合同跟着不读（#609）。别的类型不这样切：
    文字版合同里夹着扫描的签字页、扫描的结算书里有认不出字的附图都很常见。空白页、字很少的末页也不切。

    合同后面（或看不出类型的页后面）标题或书签是「报价单」的一页，常是合同自己的附件，不另起一段：
    拆出去就不读了（#609）。书签是文件名（「报价单.pdf」）的除外。

    page_texts：逐页文字（乱码页给空串）；outline：PDF 书签（层级, 标题, 页码）；
    file_type：按文件名关键词认类型的函数；image_pages：没有文字层的扫描图页（空白页不算）；
    scan_layer_pages：文字是扫描仪识别出来的页。
    """
    total = len(page_texts)
    titles = {
        i: t for i, text in enumerate(page_texts, 1)
        if (t := page_title_type(text)) and not _continues_previous(text)
    }
    marked, whole_files = _bookmark_starts(outline, file_type)
    starts = titles | {p: titles.get(p, t) if t == "未知" else t for p, t in marked.items() if p <= total}
    quotes = {i for i in titles if any("报价" in line for line in title_area(head_lines(page_texts[i - 1])))}
    quotes |= {page for level, title, page in outline if level == 1 and "报价" in title}
    bounds: list[tuple[int, DocType]] = []
    for page in range(1, total + 1):
        found = starts.get(page)
        after_contract = bounds[-1][1] in ("合同", "未知") if bounds else page > 1
        if found == UNREAD_TYPE and after_contract and page in quotes - whole_files:
            found = None
        if found is None:
            last = bounds[-1:]
            if last and last[0][1] == UNREAD_TYPE and last[0][0] not in {*image_pages, *scan_layer_pages}:
                last = bounds[-2:-1]
            in_text_approval = last and last[0][1] == "审批表" and last[0][0] not in image_pages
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
