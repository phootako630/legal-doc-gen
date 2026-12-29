# 文件解析调度：PDF 用 PyMuPDF、Word（.docx）用 python-docx；扫描件只暂存上传材料，交给 agent 按需 OCR；
# 文字版 PDF 在开关 TEXT_PDF_STAGING_ENABLED 打开时也暂存（#245），Word 不暂存
from __future__ import annotations

import asyncio
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Literal, NamedTuple

from fastapi import UploadFile

from app import config
from app.config import SCANNED_PAGE_TEXT_THRESHOLD, SCANNED_PDF_TEXT_THRESHOLD
from app.services import case_snapshot, file_store, ocr_engine
from app.services.doc_types import DocType, PleadingKind
from app.services.error_category import UnsupportedFileError
from app.services.pdf_segments import suggest_segments, title_type
from app.services.text_layer import PageKind, is_image_page, page_kind

logger = logging.getLogger(__name__)


def unreadable_file(filename: str, exc: BaseException) -> UnsupportedFileError:
    """
    文件本身读不了（损坏、截断、扩展名与内容不符）：上传页把异常原文给律师看，解析库的英文报错
    （「File is not a zip file」「Failed to open stream」）换成中文说明；异常类名只写日志（排查用），
    不进给律师看的文字。只给按解析库列出的格式异常用；磁盘写满（OSError）、内存不足
    （MemoryError）等环境故障照常抛出，不说成文件损坏误导律师。
    """
    # 不记文件名：案卷名常含当事人名称（#84 评审）
    logger.warning("文件无法读取：%s", type(exc).__name__)
    return UnsupportedFileError(f"文件《{filename}》无法读取：文件可能已损坏，或内容与扩展名不符")


def legacy_word_file(filename: str) -> UnsupportedFileError:
    """旧版 Word（.doc）是另一种格式，python-docx 读不了：按扩展名直接说明，不去读了再说成「文件损坏」。"""
    return UnsupportedFileError(
        f"文件《{filename}》是旧版 Word（.doc）格式，系统不支持：请用 Word 打开后「另存为」.docx 再上传"
    )


# PDF / Word 解析是同步的 CPU 活（上百页的合同要几秒）：放进专用线程，不卡住事件循环，
# 一位律师上传大文件时其他律师的页面照常响应；2 核服务器给 2 个线程
_PARSE_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="parse")

# 文件名关键词 → 文件类型（简单规则，后续可升级为 LLM 判断）
# 顺序有意义（按插入顺序匹配）：《XX合同补充协议》《合同修改单》也含「合同」，须先判补充协议
_TYPE_KEYWORDS: dict[str, str] = {
    # 战略 / 框架合同排在补充协议前：《某集团战略协议补充协议七》是战略合同的补充，仲裁条款就在里面，
    # 不能当成本案合同的补充协议（律师新案例：一件买卖案）
    "战略合同": "战略合同",
    "战略合作": "战略合同",
    "战略协议": "战略合同",
    "框架合同": "战略合同",
    "框架协议": "战略合同",
    # 确认单（五）第 8 题：补充协议较常见，常见文件名《XXX补充协议》《合同修改单》《设备补协》。
    # 单独成一类：不当作合同去按需 OCR，只提醒律师并写「双方签订补充协议……」一句
    "补充协议": "补充协议",
    "补协": "补充协议",
    "修改单": "补充协议",
    "变更协议": "补充协议",
    "审批": "审批表",
    # 律师反馈：审批表常以「诉讼流程」命名，扫描件读不到正文时只能靠文件名
    "诉讼流程": "审批表",
    # 战略 / 框架合同（见本表开头）：律师反馈，主合同写「争议解决……按战略合同执行」，
    # 条款在另一份战略 / 框架合同里。单独成一类：不当主合同取当事人、签约日期、台数，只在主合同引用时去里面找条款
    "合同": "合同",
    "验收": "验收报告",
    # 实务中验收材料多为《电梯监督检验报告》（每台电梯一份），与验收报告归为同一类
    "检验": "验收报告",
}


# 文件名认不出时看正文开头（标题所在处）：实务中审批表常以流程名命名
# （「AH0000001某某公司安装诉讼流程.pdf」），正文标题才是「KA大客户收款不良合同诉讼审批表」。
# 顺序有意义：审批表正文里也有「合同」二字，须先判审批表。
_CONTENT_KEYWORDS: list[tuple[str, str]] = [
    ("审批表", "审批表"),
    ("检验报告", "验收报告"),
    ("验收报告", "验收报告"),
    ("合同", "合同"),
]
_CONTENT_HEAD_CHARS = 300  # 只看开头：正文后文提到「验收报告」「合同」不代表文件类型

# 标题区判战略 / 框架合同、补充协议用的关键词（`_identify`）；水印单元不能含它们（`_is_watermark_line`），
# 也用来判断标题行，遇到就停止去水印（`_without_watermark_lines`）
_STRATEGIC_TITLE = re.compile(r"战略合同|战略合作|战略协议|框架合同|框架协议")
_SUPPLEMENT_TITLE = "补充协议"
_WATERMARK_MIN_REPEATS = 3  # 完整的水印单元一行里至少出现几次
_HAS_WORD_CHAR = re.compile(r"[\u4e00-\u9fffA-Za-z]")


def _names_a_type(text: str) -> bool:
    """
    文字里有认类型用的关键词（文件名、正文开头、标题区三处的关键词）：这种行可能就是标题，不当水印；
    也用来判断标题行，遇到就停止去水印。
    """
    return (
        any(k in text for k in _TYPE_KEYWORDS)
        or any(k in text for k, _ in _CONTENT_KEYWORDS)
        or bool(_STRATEGIC_TITLE.search(text))
        or _SUPPLEMENT_TITLE in text
    )


def _is_watermark_line(line: str) -> bool:
    """
    电子签章平台的水印行（#343）：一行按空白切成若干段，同一个短词（水印单元）重复，如
    「万象签   万象签   万象签」。文字层按版面换行，首尾两段可能被截断：「签   万象签   万象签   万象签   万象」也算。

    判定从严，以下都满足才算：
    - 第 2 段作水印单元，单元 2–10 字、含汉字或字母（「———— ———— ————」这类分隔线不算）；
    - 中间各段都等于单元；首段等于单元或是单元的后缀，末段等于单元或是单元的前缀（行首、行尾截断）；
    - 完整单元至少出现 `_WATERMARK_MIN_REPEATS` 次（「万象签 万象签」只有 2 次，不算）；
    - 单元不含任何认类型的关键词（「合同审批表 合同审批表 合同审批表」可能是标题，照留）。
    不按空白分段的「合同审批表合同审批表」、单独一行的「合同书」「电梯安装合同」都不是水印行；
    没有空格的水印、水印和正文在同一行的情况不处理。
    """
    segs = line.split()
    if len(segs) < _WATERMARK_MIN_REPEATS:
        return False
    unit = segs[1]
    if not 2 <= len(unit) <= 10 or not _HAS_WORD_CHAR.search(unit) or _names_a_type(unit):
        return False
    # 首段可以是单元的后缀、末段可以是单元的前缀（等于单元时 endswith / startswith 也成立）
    edges_ok = (
        all(seg == unit for seg in segs[1:-1])
        and unit.endswith(segs[0])
        and unit.startswith(segs[-1])
    )
    return edges_ok and sum(seg == unit for seg in segs) >= _WATERMARK_MIN_REPEATS


def _without_watermark_lines(text: str) -> str:
    """
    去掉电子签章平台的水印行（`_is_watermark_line`），只给认类型用（#343）。文字版合同在签章平台盖过章，
    每页文字层开头是一行行「万象签   万象签   万象签」，几十处水印排在标题前，把标题挤出 `_title_lines` 的
    标题区和正文开头 `_CONTENT_HEAD_CHARS` 字，文件名又是「XX0000000-A_20240101000000.pdf」这类编号，
    就认成「未知」。

    只去标题前面的：从上往下看，遇到第一行含认类型关键词的行（`_names_a_type`，一般就是标题）就停，
    该行及以后的行原样保留；判断前先去空白（标题字间可能有空格，如「合 同 审 批 表」），与 `_identify`
    看正文开头的口径一致。标题后面「同意 同意 同意」「合格 合格 合格」这类整行重复是表格里的正文，
    删了会让后面的行挤进标题区和正文开头，认成别的类型。也不能只去开头连续的水印行：水印前面可能还有
    页眉一类的行，第 1 行不是水印、水印从第 2 行开始。

    只影响认类型：`text` / `pages` 原样保留，出处定位照旧按原文。文字版、半扫描、扫描文字层、扫描件首页 OCR、
    Word 认类型都经 `_identify`，在那里去一次即可。
    """
    kept: list[str] = []
    titled = False
    for line in text.splitlines():
        titled = titled or _names_a_type(re.sub(r"\s+", "", line))
        if titled or not _is_watermark_line(line):
            kept.append(line)
    return "\n".join(kept)


def _title_lines(text: str) -> str:
    """
    标题区：开头最多 3 个非空短行，遇到「甲方：」这类当事人行或「第一条」就停。补充协议只按标题
    判断——主合同正文写「未尽事宜，双方另行签订补充协议」不能把整份合同当成补充协议（#53 复审）。
    """
    title = []
    for line in (ln.strip() for ln in text.splitlines()):
        if not line:
            continue
        if len(title) >= 3 or len(line) > 40 or re.search(r"[:：]|^第[一二三四五六七八九十\d]+[条章]", line):
            break
        title.append(line)
    return "".join(title)


# 起诉状、仲裁申请书是律师写的文书，不是案件材料（#572）。「上诉状」「反诉状」不是起诉状，不认
_PLEADING_WORDS: list[tuple[str, PleadingKind]] = [
    (r"(?<![上反])诉状", "起诉状"),
    ("仲裁申请书", "仲裁申请书"),
]
# 文件名「起诉状附件2-安装合同.pdf」「起诉状-证据一.pdf」说的是随诉状提交的材料，不是诉状本身
_PLEADING_ENCLOSURE = r"(?![-—_－、（()）]*[及和与]?的?(?:附件|证据))"
_CAUSE = re.compile(r"(?:合同|协议)纠纷")  # 案由，不是材料名
_APPROVAL_FILENAME = re.compile(r"审批|诉讼流程")
_TRAILING_NOTE = re.compile(r"[（(][^（）()]*[）)]$")  # 标题后的括注：「民事起诉状（正本）」
# 标题字距拉得很开时，PDF 文字层一字一行（「民\n事\n起\n诉\n状」）：连着的单字行合成一行再看
_ONE_CHAR_LINES = re.compile(r"(?m)^[ \t\u3000]*([\u4e00-\u9fff])[ \t\u3000]*\n(?=[ \t\u3000]*[\u4e00-\u9fff][ \t\u3000]*$)")


def _pleading_in_filename(filename: str) -> PleadingKind | None:
    name = re.sub(r"\s+", "", filename)
    return next((k for word, k in _PLEADING_WORDS if re.search(word + _PLEADING_ENCLOSURE, name)), None)


def _head_lines(text: str) -> list[str]:
    """
    开头 3 个非空行，去掉空白和首页 OCR 带的 markdown 记号。认诉状标题用：不像 `_title_lines` 遇到冒号就停，
    「案号：」「合同编号：」这样的栏目行常排在标题前面。
    """
    lines = (re.sub(r"[\s#*]+", "", line) for line in _ONE_CHAR_LINES.sub(r"\1", text).splitlines())
    return [line for line in lines if line][:3]


def _pleading_in_title(head: list[str]) -> PleadingKind | None:
    """
    开头几行（`_head_lines`）里有没有整行就是起诉状 / 仲裁申请书的标题：「民事起诉状」「民 事 起 诉 状」
    「民事起诉状：」。「附件：起诉状」这样冒号后面还有字的是栏目，不是标题。
    """
    for line in head:
        title = _TRAILING_NOTE.sub("", line.rstrip(":："))
        if len(title) > 40 or re.search(r"[:：]", title):
            continue
        for word, kind in _PLEADING_WORDS:
            if re.search(word + "$", title):
                return kind
    return None


class _Identified(NamedTuple):
    """认出的材料类型；pleading：看着是律师写的文书，类型归「未知」，上传页据此提醒律师移除。"""

    type: DocType
    pleading: PleadingKind | None = None


def _names_another_material(filename: str) -> bool:
    """
    写着「诉状」的文件名，是不是还写着别的材料。这里「协议」也算（「起诉状附安装协议.pdf」）；`_TYPE_KEYWORDS`
    不收单独的「协议」，认类型时仍不认。
    """
    rest = _CAUSE.sub("", filename)
    return "协议" in rest or _names_a_type(rest)


def _identify(filename: str, text: str = "", *, first_page_unread: bool = False) -> _Identified:
    """
    先认起诉状、仲裁申请书，归「未知」（#572）：文件名常带案由「安装合同纠纷」，正文开头也写着合同名，按下面的
    关键词会认成合同。认错会劝律师移除真正的材料，所以：
    - 文件名写明是审批表的不看这一步；
    - 开头几行里有别的材料标题（整行才算，`pdf_segments.title_type`）时一律不算诉状，文件名写着「诉状」的也以标题
      为准：「安装合同-附起诉状.pdf」里是合同，审批表标题前后的表格里会列「起诉状」；
    - 文件名除了「诉状」还写着别的材料（「起诉状及安装合同.pdf」），标题又看不出时，只归「未知」，不说像诉状；
    - 第一页是没有文字的扫描图（first_page_unread）时，text 开头其实是后面页的，前面的扫描页可能是合同：不凭这个标题
      认诉状；文件名写着「诉状」的只归「未知」，也不说像诉状。
    再按文件名关键词（`_TYPE_KEYWORDS`），认不出时看正文标题区：标题写战略 / 框架合同的归战略合同，
    写「补充协议」的归补充协议（先判战略合同，同 `_TYPE_KEYWORDS` 的顺序），再看正文开头。
    看正文前先去掉签章平台的水印行（`_without_watermark_lines`），免得水印把标题挤出标题区和正文开头。
    """
    text = _without_watermark_lines(text)
    if not _APPROVAL_FILENAME.search(filename):
        head = _head_lines(text)
        material = next((found for line in head if (found := title_type(line))), None)
        named = _pleading_in_filename(filename)
        if not first_page_unread and material is None and (titled := _pleading_in_title(head)):
            return _Identified("未知", titled)
        if named and material:
            return _Identified(material)
        if named:
            unsure = first_page_unread or _names_another_material(filename)
            return _Identified("未知", None if unsure else named)
    for keyword, doc_type in _TYPE_KEYWORDS.items():
        if keyword in filename:
            return _Identified(doc_type)
    title = _title_lines(text)
    if _STRATEGIC_TITLE.search(title):
        return _Identified("战略合同")
    if _SUPPLEMENT_TITLE in title:
        return _Identified("补充协议")
    head = re.sub(r"\s+", "", text)[:_CONTENT_HEAD_CHARS]
    for keyword, doc_type in _CONTENT_KEYWORDS:
        if keyword in head:
            return _Identified(doc_type)
    return _Identified("未知")


def _identify_type(filename: str, text: str = "") -> DocType:
    """只要材料类型时用，口径见 `_identify`。"""
    return _identify(filename, text).type


async def parse_file(upload_file: UploadFile) -> dict[str, Any]:
    """解析单个上传文件，返回符合 ParsedFile 结构的字典。"""
    filename = upload_file.filename or "未知文件"
    content = await upload_file.read()

    if filename.lower().endswith(".pdf"):
        result = await _parse_pdf(filename, content)
    elif filename.lower().endswith(".doc"):
        raise legacy_word_file(filename)
    elif filename.lower().endswith(".docx"):
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(_PARSE_POOL, _parse_docx, filename, content)
    else:
        raise UnsupportedFileError(f"不支持的文件格式：{filename}，仅支持 PDF 和 Word（.docx）文件")
    # 线上案件快照（#157）：原件按内容存一份，source_id 随材料交给分析接口；未开启时为 None。
    # 算哈希与写盘放线程池：一份可达 200MB，不能卡住其他律师的请求
    result["source_id"] = await asyncio.get_running_loop().run_in_executor(
        _PARSE_POOL, case_snapshot.put_material, content
    )
    return result


PdfLayout = Literal["text", "scanned", "partial"]


def pdf_layout(per_page: list[str]) -> PdfLayout:
    """
    按逐页文字层字数判断 PDF 形态：
      scanned —— 全文字数不到扫描件阈值，整份按扫描件按需 OCR
      partial —— 半数以上页是扫描页（单页字数不到阈值），按扫描件处理、有文字层的页照用
      text    —— 文字版
    """
    if len("".join(per_page).strip()) < SCANNED_PDF_TEXT_THRESHOLD:
        return "scanned"
    blank_pages = sum(1 for t in per_page if len(t.strip()) < SCANNED_PAGE_TEXT_THRESHOLD)
    if len(per_page) >= 2 and blank_pages * 2 >= len(per_page):
        return "partial"
    return "text"


def _pdf_page_texts(content: bytes) -> list[tuple[str, PageKind]]:
    """逐页取文字层，并判定文字层来源（同步，在 _PARSE_POOL 里跑）。字数不到扫描页阈值的页不必细看。"""
    import fitz  # PyMuPDF

    with fitz.open(stream=content, filetype="pdf") as doc:
        out: list[tuple[str, PageKind]] = []
        for page in doc:
            text = page.get_text()
            out.append((text, page_kind(page, text)))
        return out


def _outline_and_image_pages(
    content: bytes, blank_pages: list[int]
) -> tuple[list[tuple[int, str, int]], list[int]]:
    """（PDF 书签, blank_pages 里其实是扫描图的页码）。同步，在 _PARSE_POOL 里跑。"""
    import fitz  # PyMuPDF

    with fitz.open(stream=content, filetype="pdf") as doc:
        outline = [(level, title, page) for level, title, page, *_ in doc.get_toc()]
        return outline, [n for n in blank_pages if is_image_page(doc[n - 1])]


async def parse_pdf_piece(filename: str, content: bytes, doc_type: DocType) -> dict[str, Any]:
    """
    解析从合并文件拆出的一份（services/pdf_split）。律师定了类型就照用；没定的只按这一份自己的标题认，
    不看文件名——文件名沿用合并文件的，「某某安装合同全套材料」会把每一份都认成合同。
    """
    return await _parse_pdf(filename, content, doc_type, name_for_type="")


async def _parse_pdf(
    filename: str, content: bytes, doc_type: DocType = "未知", name_for_type: str | None = None
) -> dict[str, Any]:
    """doc_type：已经定下的材料类型，「未知」时由系统认；name_for_type：认类型时用的文件名，缺省就是 filename。"""
    import fitz  # PyMuPDF

    name_for_type = filename if name_for_type is None else name_for_type

    loop = asyncio.get_running_loop()
    # 逐页文本单独保留（pages），用于抽取值回原文定位到具体页码（出处可追溯）；
    # text 仍按原方式拼接，保持与既有抽取链路的输入字节一致。
    try:
        traced = await loop.run_in_executor(_PARSE_POOL, _pdf_page_texts, content)
    except fitz.FileDataError as exc:
        # PyMuPDF 打不开的文件（不是 PDF、截断、空文件 EmptyFileError）；页面内部的小损坏 MuPDF 自行修复、不抛
        raise unreadable_file(filename, exc) from exc
    # 扫描文字层、乱码文字层的页按扫描页处理（#202）：文字不当原文用，判形态时也按没有文字层算。
    # 扫描文字层另存为 scan_layer_pages：按需 OCR 最终没读到（页数上限、识别失败）的页才退回去用，出处照样标 OCR 待核实
    per_page = [t if kind in ("text", "no_text") else "" for t, kind in traced]
    scan_layer_pages = [
        {"page": i + 1, "text": t} for i, (t, kind) in enumerate(traced) if kind == "scan_layer"
    ]
    if any(kind in ("scan_layer", "garbled") for _, kind in traced):
        # 只记页数，不记文件名（文件名常含当事人名称）
        logger.info(
            "文字层不是原文的页按扫描页处理：扫描文字层 %d 页、乱码文字层 %d 页",
            len(scan_layer_pages),
            sum(1 for _, kind in traced if kind == "garbled"),
        )
    page_count = len(per_page)
    text = "".join(per_page)
    pages = [{"page": i + 1, "text": t} for i, t in enumerate(per_page)]
    # 认材料类型只看标题和关键词，扫描文字层够用（认错了律师在材料确认页改）；不为认类型多花一页 OCR
    title_text = "".join(t for t, _ in traced)

    layout = pdf_layout(per_page)
    # 没有文字层的页里分出扫描图页：真正的空白页、只有几个字的文字页不是另一份材料，也不用提醒律师「没有识别」
    blank = [i for i, (_, kind) in enumerate(traced, 1) if kind == "no_text"]
    outline, image_pages = await loop.run_in_executor(
        _PARSE_POOL, _outline_and_image_pages, content, blank
    )
    # 合并文件：猜各份材料的分界，律师在材料确认页核对后再拆（扫描文字层认标题够用，乱码不用；水印行先去掉）
    suggested = suggest_segments(
        ["" if kind == "garbled" else _without_watermark_lines(t) for t, kind in traced],
        outline,
        _identify_type,
        image_pages,
    )
    # 扫描件暂存原始字节，供 agent 按需 OCR；文字版只供审核时查看（#245），由开关决定。写盘放线程池（同上传快照）
    file_id = None
    if layout != "text" or config.TEXT_PDF_STAGING_ENABLED:
        file_id = await loop.run_in_executor(_PARSE_POOL, file_store.put, content)
    if doc_type != "未知":
        identified = _Identified(doc_type)
    elif layout == "scanned" and not scan_layer_pages:
        identified = await _identify_scanned(name_for_type, content)
    else:
        # 第一个非空白页（真正的空白页跳过）是不是没有文字的扫描图
        first = next((i for i, (t, _) in enumerate(traced, 1) if t.strip() or i in image_pages), None)
        identified = _identify(name_for_type, title_text, first_page_unread=first in image_pages)
    if layout == "partial":
        # 大部分页是扫描页、少数页有文字层（如合同正文扫描、附件是电子版）：按扫描件交给 agent 按需 OCR，
        # 有文字层的页先放进 pages，OCR 时直接用、不占页数预算
        return {
            "filename": filename,
            "identified_type": identified.type,
            "pleading": identified.pleading,
            "text": text,
            "is_scanned": True,
            "page_count": page_count,
            "pages": [p for p in pages if len(p["text"].strip()) >= SCANNED_PAGE_TEXT_THRESHOLD],
            "scan_layer_pages": scan_layer_pages,
            "file_id": file_id,
            "suggested_segments": suggested,
        }
    if layout == "scanned":
        # 扫描件不再在上传时整份 OCR（成本高、且多数条款字段可由审批表/验收报告补全）。
        # 只返回暂存的 file_id，交给 agent 在缺条款字段时按需逐页 OCR。
        return {
            "filename": filename,
            "identified_type": identified.type,
            "pleading": identified.pleading,
            "text": "",  # 暂无文本；build_combined_text 会以占位文案呈现
            "is_scanned": True,
            "page_count": page_count,
            "pages": [],  # 按需 OCR 后由 agent 回填
            "scan_layer_pages": scan_layer_pages,
            "file_id": file_id,
            "suggested_segments": suggested,
        }

    if not text.strip():
        raise UnsupportedFileError(
            f"文件《{filename}》内容为空，无法提取有效文本（可能为空白页或图像质量过低）"
        )
    # 文字版材料里零星的扫描文字层 / 乱码文字层页已在 per_page 里清空：和没有文字层的扫描页一样不识别，
    # 上面的值宁缺勿造，不再以「正常」写进起诉状（#202，真实案卷里尚未见到这种文件）。
    # unread_pages / image_pages 交给上传接口提醒律师这几页要对照原件核对（PR #204 评审），不进 ParsedFile
    return {
        "filename": filename,
        "identified_type": identified.type,
        "pleading": identified.pleading,
        "text": text,
        "is_scanned": False,
        "page_count": page_count,
        "pages": pages,
        # 文字版 PDF 暂存（#245）只供审核时查看，不改变按需 OCR：OCR 路径都同时判断 is_scanned 与 file_id
        "file_id": file_id,
        "unread_pages": [
            i + 1 for i, (_, kind) in enumerate(traced) if kind in ("scan_layer", "garbled")
        ],
        "image_pages": image_pages,
        "suggested_segments": suggested,
    }


async def _identify_scanned(filename: str, content: bytes) -> _Identified:
    """
    扫描件先看文件名，认得出（含起诉状）就不花 OCR；认不出（如「001.pdf」「起诉状及安装合同.pdf」）时，
    只 OCR 第 1 页、按标题再认一次：每份这样的扫描件多花一页识别费用，换来材料确认页少让律师手选。OCR 不可用
    或失败时仍为「未知」，交给律师在材料确认页选择。识别出的文字不保留：按需读取时仍从第 1 页读（扫描件 text
    为空是后续节点判断「还没读过」的依据）。
    """
    by_name = _identify(filename)
    if by_name != _Identified("未知"):
        return by_name
    try:
        first_page = await ocr_engine.ocr_page(content, 1)
    except (RuntimeError, TimeoutError) as exc:
        # 不记文件名与异常原文：案卷名常含当事人名称（#84 评审）
        logger.warning("扫描件首页识别失败（%s），类型留给律师选择", type(exc).__name__)
        return by_name
    return _identify(filename, first_page or "")


def _parse_docx(filename: str, content: bytes) -> dict[str, Any]:
    import io
    import zipfile

    from docx import Document

    try:
        doc = Document(io.BytesIO(content))
    except (zipfile.BadZipFile, KeyError, ValueError, SyntaxError) as exc:
        # 只包住打开文档这一步，以下都是 python-docx 读到坏文件时的报错：BadZipFile —— 不是 zip
        # （截断、乱码、旧版 .doc 改了扩展名）；KeyError —— zip 里缺 [Content_Types].xml 等部件；ValueError ——
        # 别的 Office 文件改了扩展名（如 .xlsx）；SyntaxError —— lxml 的 XMLSyntaxError，内部 XML 损坏
        raise unreadable_file(filename, exc) from exc
    text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())

    if not text.strip():
        raise UnsupportedFileError(f"文件《{filename}》内容为空，无法提取有效文本")
    identified = _identify(filename, text)

    return {
        "filename": filename,
        "identified_type": identified.type,
        "pleading": identified.pleading,
        "text": text,
        "is_scanned": False,
        "page_count": 1,
        # Word 无固定分页概念，整体作第 1 页
        "pages": [{"page": 1, "text": text}],
        "file_id": None,
    }
