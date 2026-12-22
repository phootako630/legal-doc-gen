# 拆分合并文件：客户把审批表、合同、验收报告合成一份 PDF 传来时，按律师确认的划分拆成几份独立的 PDF，
# 每份当作单独上传的材料重新解析——类型、按需 OCR、出处、材料面板都按「一个文件一类材料」工作，拆开后照常用。
# 一份材料的页不一定连续：客户合并时常有错放的页（合同的一页夹在验收报告里），律师可把它归回所属的材料。
# 拆出的页在新文件里从第 1 页重新编号；MergedOrigin 记下每页在合并文件里的页码，审核页据此显示原页码。
from __future__ import annotations

import asyncio
import os
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from pydantic import BaseModel, Field

from app.services import case_snapshot, file_store
from app.services.doc_types import DocType
from app.services.error_category import UnsupportedFileError
from app.services.file_names import unique_filenames
from app.services.file_parser import parse_pdf_piece

# 切页要把整份合并文件读进内存（上限约 200MB）：一次只切一份，2 核 4G 的服务器上几位律师同时拆也不叠加
_SPLIT_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pdf-split")


class PageRange(BaseModel):
    """第 start–end 页，1 起、两端都含。"""

    start: int = Field(ge=1)
    end: int = Field(ge=1)


class SplitPiece(BaseModel):
    """律师划出的一份材料：类型与它在合并文件里的页（可以是不相连的几段）。"""

    type: DocType = "未知"
    ranges: list[PageRange] = Field(min_length=1)


class MergedOrigin(BaseModel):
    """拆出的材料来自哪份合并文件，以及它的每一页是合并文件的第几页。"""

    filename: str
    pages: list[int]


class SplitError(ValueError):
    """划分不合法；消息是给律师看的中文说明。"""


class StagedFileGone(Exception):
    """暂存的合并文件已过期清除（或编号不对），要律师重新上传。"""


def pages_of_pieces(pieces: Sequence[SplitPiece], page_count: int) -> list[list[int]]:
    """
    每份材料的页码（按合并文件里的先后）。每一页须恰好归入一份：漏掉的页系统不会读、律师也不会知道，
    重复的页会让同一份报告被数两次。
    """
    if len(pieces) < 2:
        raise SplitError("请至少分成两份材料")
    if any(r.end < r.start or r.end > page_count for p in pieces for r in p.ranges):
        raise SplitError(f"页码超出范围（这份文件共 {page_count} 页），请重新拆分")
    pages = [sorted(n for r in p.ranges for n in range(r.start, r.end + 1)) for p in pieces]
    if sorted(n for p in pages for n in p) != list(range(1, page_count + 1)):
        raise SplitError(f"有的页没有归入任何材料或重复归入，请重新拆分（这份文件共 {page_count} 页）")
    return pages


def page_ranges(pages: Sequence[int], dash: str = "–") -> str:
    """[3, 4, 5, 9] → 「3–5、9」。"""
    runs: list[list[int]] = []
    for n in pages:
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return "、".join(str(a) if a == b else f"{a}{dash}{b}" for a, b in runs)


_MAX_NAME_PAGES = 20


def piece_filename(merged_name: str, pages: Sequence[int]) -> str:
    """
    「案件材料.pdf」第 4–120 页 → 「案件材料(原4-120页).pdf」。不写成「第N页」：出处文字按「第N页」取页码
    （provenance.SRC_PAGE_RE），文件名里出现会被当成出处页。错放的页太零散时只写到第一段，免得文件名过长。
    """
    stem, ext = os.path.splitext(merged_name)
    label = page_ranges(pages, dash="-")
    if len(label) > _MAX_NAME_PAGES:
        label = f"{label.split('、')[0]}等{len(pages)}"
    return f"{stem}(原{label}页){ext}"


# 拆出的各份合计超过原文件这么多倍，说明每一份都带着别份的图片
_BLOATED_RATIO = 1.2


def _cut(content: bytes, pages: Sequence[int], drop_unused: bool) -> bytes:
    """
    留下 pages 这几页，存成一份 PDF。drop_unused：把每页内容里没用到的资源从资源字典里去掉——有的扫描 / 合并工具
    让所有页共用一个资源字典，留下任何一页都引用着全部图片。它会重写页面内容流，平时不用。
    """
    import fitz  # PyMuPDF

    with fitz.open(stream=content, filetype="pdf") as doc:
        # select 会顺着书签改页码：书签循环引用的损坏文件会一直转下去，占住唯一的拆分线程。各份用不到书签，先去掉
        doc.xref_set_key(doc.pdf_catalog(), "Outlines", "null")
        doc.select([n - 1 for n in pages])
        return doc.tobytes(garbage=2, clean=drop_unused)


def cut_pages(content: bytes, pieces: Sequence[SplitPiece]) -> list[tuple[bytes, list[int]]]:
    """
    切成几份 PDF，返回 [(字节, 在合并文件里的页码)]（同步，在 _SPLIT_POOL 里跑）。用 select 留页而不是把页
    复制进新文档：电子签章等批注、表单域原样保留。
    """
    import fitz  # PyMuPDF

    try:
        with fitz.open(stream=content, filetype="pdf") as doc:
            page_lists = pages_of_pieces(pieces, doc.page_count)
    except fitz.FileDataError as exc:
        raise UnsupportedFileError("合并文件无法读取，可能已损坏，请重新上传") from exc
    out: list[tuple[bytes, list[int]]] = []
    total = 0
    for pages in page_lists:
        cut = _cut(content, pages, drop_unused=False)
        total += len(cut)
        if total > _BLOATED_RATIO * len(content):
            # 一发现就停，不等全切完：150MB 的文件拆成 8 份，每份都带全部图片就要占 1.2GB 内存
            return [(_cut(content, p, drop_unused=True), p) for p in page_lists]
        out.append((cut, pages))
    return out


def _cut_and_snapshot(
    content: bytes | None, file_id: str | None, pieces: Sequence[SplitPiece]
) -> list[tuple[bytes, list[int], str | None]]:
    """
    取回暂存的合并文件（没有直接给字节时）、切页，并给每份存线上案件快照（#157，未开启时为 None）：回放按拆出的
    文件读，不按合并文件。
    """
    content = file_store.get(file_id) if content is None else content
    if content is None:
        raise StagedFileGone
    return [(cut, pages, case_snapshot.put_material(cut)) for cut, pages in cut_pages(content, pieces)]


async def split_pdf(
    merged_name: str,
    content: bytes | None,
    pieces: Sequence[SplitPiece],
    taken_names: Sequence[str] = (),
    file_id: str | None = None,
) -> list[dict[str, Any]]:
    """
    拆分并逐份解析，返回与上传解析（file_parser.parse_file）相同结构的结果，另带 origin。
    content：合并文件的字节；为 None 时凭 file_id 取回暂存的，取不到抛 StagedFileGone。
    taken_names：本次上传里其余材料的文件名，拆出的文件名不与它们重复（出处按文件名认文件，#121）。
    """
    loop = asyncio.get_running_loop()
    cuts = await loop.run_in_executor(_SPLIT_POOL, _cut_and_snapshot, content, file_id, pieces)
    wanted = [piece_filename(merged_name, pages) for _, pages, _ in cuts]
    names = unique_filenames([*taken_names, *wanted])[0][len(taken_names):]
    # 没选类型的扫描件要 OCR 首页认标题，并行着做；识别并发由 ocr_engine 统一限制
    parsed = await asyncio.gather(*(
        parse_pdf_piece(name, cut, piece.type) for piece, name, (cut, _, _) in zip(pieces, names, cuts)
    ))
    return [
        {
            **result,
            "source_id": piece_source,
            "origin": MergedOrigin(filename=merged_name, pages=pages),
            "suggested_segments": [],
        }
        for result, (_, pages, piece_source) in zip(parsed, cuts)
    ]
