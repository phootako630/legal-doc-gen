# 文件解析调度：PDF 用 PyMuPDF、Word（.docx）用 python-docx；扫描件只暂存上传材料，交给 agent 按需 OCR，
# 上传时只有要看标题才能认出类型的才识别首页（`identify_by_title`）；文字版 PDF 在开关 TEXT_PDF_STAGING_ENABLED 打开时也暂存（#245），
# Word 不暂存。认材料类型的规则在 material_type
from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Literal, NamedTuple

from fastapi import UploadFile

from app import config
from app.config import SCANNED_PAGE_TEXT_THRESHOLD, SCANNED_PDF_TEXT_THRESHOLD
from app.services import case_snapshot, file_store, ocr_engine
from app.services.doc_types import UNREAD_TYPE, DocType
from app.services.error_category import UnsupportedFileError
from app.services.material_type import (
    Identified,
    identify,
    identify_type,
    title_decides,
    without_watermark_lines,
)
from app.services.pdf_segments import page_title_type, suggest_segments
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


async def parse_file(upload_file: UploadFile, *, defer_title: bool = False) -> dict[str, Any]:
    """
    解析单个上传文件，返回符合 ParsedFile 结构的字典。
    defer_title：要识别首页才能认类型的先不识别，类型为识别不成时的类型（多为「未知」），并带 title_unread（`TitlePage`），
    由调用方合在一起并发识别（title_ocr，#604）。
    """
    filename = upload_file.filename or "未知文件"
    content = await upload_file.read()

    if filename.lower().endswith(".pdf"):
        result = await _parse_pdf(filename, content, defer_title=defer_title)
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
    filename: str,
    content: bytes,
    doc_type: DocType = "未知",
    name_for_type: str | None = None,
    defer_title: bool = False,
) -> dict[str, Any]:
    """
    doc_type：已经定下的材料类型，「未知」时由系统认；name_for_type：认类型时用的文件名，缺省就是 filename；
    defer_title 见 parse_file。
    """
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
    cleaned = [without_watermark_lines(t) for t, _ in traced]
    # 合并文件：猜各份材料的分界，律师在材料确认页核对后再拆（扫描文字层认标题够用，乱码不用；水印行先去掉）
    suggested = suggest_segments(
        ["" if kind == "garbled" else t for t, (_, kind) in zip(cleaned, traced)],
        outline,
        identify_type,
        image_pages,
        [p["page"] for p in scan_layer_pages],
    )
    # 扫描件暂存原始字节，供 agent 按需 OCR；文字版只供审核时查看（#245），由开关决定。写盘放线程池（同上传快照）
    file_id = None
    if layout != "text" or config.TEXT_PDF_STAGING_ENABLED:
        file_id = await loop.run_in_executor(_PARSE_POOL, file_store.put, content)
    title: TitlePage | None = None  # 还要识别哪一页的标题
    # 看不到内容的页给 None：扫描图、乱码、扫描图上只有签章水印；真正的空白页不算
    readable = [
        None if i in image_pages or kind == "garbled" or (kind != "no_text" and not t.strip()) else t
        for i, (t, (_, kind)) in enumerate(zip(cleaned, traced), 1)
    ]
    if doc_type != "未知":
        identified = Identified(doc_type)
    elif layout == "scanned" and not scan_layer_pages:
        # 先看文件名，认得出（含起诉状）就不花 OCR；认不出的、写成「某某安装合同结算书」的才看首页标题，看不成的仍按文件名
        identified = identify(name_for_type)
        if identified == Identified("未知") or (identified.type == "合同" and title_decides(name_for_type)):
            title = TitlePage(later_pages=tuple(readable[1:]))
    else:
        # 第一个非空白页（真正的空白页跳过）是不是没有文字的扫描图
        first = next((i for i, (t, _) in enumerate(traced, 1) if t.strip() or i in image_pages), None)
        first_page = cleaned[first - 1] if first else ""
        identified = identify(
            name_for_type,
            title_text,
            first_page=first_page,
            first_page_unread=first in image_pages,
            later_pages=readable[first:] if first else (),
        )
        # 首页没有可读的文字（扫描图，或只有签章水印），后面是报价单
        if first and not first_page.strip() and _unread_behind_scan(name_for_type, [t for t, _ in traced]):
            title = TitlePage(first, otherwise=identified)
    if title and not defer_title:
        identified = await identify_by_title(name_for_type, content, title) or identified
    # 只在推迟识别时带，交给上传接口，不进 ParsedFile
    deferred = {"title_unread": title} if title and defer_title else {}
    if layout == "partial":
        # 大部分页是扫描页、少数页有文字层（如合同正文扫描、附件是电子版）：按扫描件交给 agent 按需 OCR，
        # 有文字层的页先放进 pages，OCR 时直接用、不占页数预算
        return {
            "filename": filename,
            "identified_type": identified.type,
            "pleading": identified.pleading,
            "is_handover_list": identified.is_handover_list,
            "text": text,
            "is_scanned": True,
            "page_count": page_count,
            "pages": [p for p in pages if len(p["text"].strip()) >= SCANNED_PAGE_TEXT_THRESHOLD],
            "scan_layer_pages": scan_layer_pages,
            "file_id": file_id,
            "suggested_segments": suggested,
            **deferred,
        }
    if layout == "scanned":
        # 扫描件不再在上传时整份 OCR（成本高、且多数条款字段可由审批表/验收报告补全）。
        # 只返回暂存的 file_id，交给 agent 在缺条款字段时按需逐页 OCR。
        return {
            "filename": filename,
            "identified_type": identified.type,
            "pleading": identified.pleading,
            "is_handover_list": identified.is_handover_list,
            "text": "",  # 暂无文本；build_combined_text 会以占位文案呈现
            "is_scanned": True,
            "page_count": page_count,
            "pages": [],  # 按需 OCR 后由 agent 回填
            "scan_layer_pages": scan_layer_pages,
            "file_id": file_id,
            "suggested_segments": suggested,
            **deferred,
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
        "is_handover_list": identified.is_handover_list,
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
        **deferred,
    }


class TitlePage(NamedTuple):
    """要识别一页的标题才能定类型的：哪一页（1 起）；later_pages 见 `identify`，otherwise 见 identify_by_title。"""

    page: int = 1
    otherwise: Identified | None = None
    later_pages: tuple[str | None, ...] = ()


async def identify_by_title(filename: str, content: bytes, title: TitlePage) -> Identified | None:
    """
    只 OCR 一页、按标题认类型：每份这样的材料多花一页识别费用，换来材料确认页少让律师手选。有两种：
    - 扫描件的文件名认不出类型（如「001.pdf」「起诉状及安装合同.pdf」），或写成「某某安装合同结算书」要看标题
      （`title_decides`）：连同文件名再认一次；
    - 首页是扫描图（没有文字，或只有签章水印）、后面是报价单（`_unread_behind_scan`）：首页标题也是签证、报价、
      结算资料才归这一类，是别的、看不出的归 title.otherwise，首页可能是真合同（#609）。
    OCR 不可用或失败时返回 None，类型不变，交给律师在材料确认页选择；空白页算读到了。识别出的文字不保留：按需读取时
    仍从第 1 页读（扫描件 text 为空是后续节点判断「还没读过」的依据）。
    """
    try:
        text = await ocr_engine.ocr_page(content, title.page) or ""
    except (RuntimeError, TimeoutError) as exc:
        # 不记文件名与异常原文：案卷名常含当事人名称（#84 评审）
        logger.warning("扫描件首页识别失败（%s），类型留给律师选择", type(exc).__name__)
        return None
    if title.otherwise is None:
        return identify(filename, text, later_pages=title.later_pages)
    unread = page_title_type(without_watermark_lines(text)) == UNREAD_TYPE
    return Identified(UNREAD_TYPE) if unread else title.otherwise


def _unread_behind_scan(filename: str, page_texts: list[str]) -> bool:
    """
    首页没有可读的文字时，看着是不是几份报价单合成的一份 PDF（#609）：文件名看不出类型，且第一个有文字的页
    （只有水印的不算）标题是签证、报价、结算资料。是的才值得多识别首页。
    """
    texts = (without_watermark_lines(t) for t in page_texts)
    return (
        identify(filename) == Identified("未知")
        and page_title_type(next((t for t in texts if t.strip()), "")) == UNREAD_TYPE
    )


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
    identified = identify(filename, text, paged=False)

    return {
        "filename": filename,
        "identified_type": identified.type,
        "pleading": identified.pleading,
        "is_handover_list": identified.is_handover_list,
        "text": text,
        "is_scanned": False,
        "page_count": 1,
        # Word 无固定分页概念，整体作第 1 页
        "pages": [{"page": 1, "text": text}],
        "file_id": None,
    }
