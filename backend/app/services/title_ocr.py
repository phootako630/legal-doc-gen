# 上传时，要看首页标题才能认出类型的材料（如扫描件「001.pdf」，见 file_parser.identify_by_title）合在一起识别首页、按标题
# 认材料类型（#604）。分批、重读与停止的规则同扫描验收报告（report_reads.read_in_batches）：一份接一份识别时，60 份要多等
# 几分钟，识别服务断掉时上传会先超时断开。识别不成的类型不变（多为「未知」），律师在材料确认页选择。
from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple, Protocol

from fastapi import UploadFile

from app.services import file_store, upload_progress
from app.services.doc_types import DocType, PleadingKind
from app.services.file_parser import TitlePage, identify_by_title
from app.services.material_type import Identified
from app.services.report_reads import read_in_batches

logger = logging.getLogger(__name__)

# 取回暂存的扫描件：一份可达 200MB，放专用线程，不卡住事件循环
_READ_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="title-read")


class UntypedScan(Protocol):
    """
    等着看首页标题的材料（上传接口的 ParsedFile）：多是扫描件，也可能是首页为扫描图的文字版 PDF，可能已有按文件名、文字
    认出的类型。认出后直接写回这三项（`Identified`）。
    """

    filename: str
    file_id: str | None
    upload_index: int | None
    identified_type: DocType
    pleading: PleadingKind | None
    is_handover_list: bool


class PendingTitle(NamedTuple):
    scan: UntypedScan
    title: TitlePage
    # 没有暂存的文字版 PDF（TEXT_PDF_STAGING_ENABLED 关闭）从上传请求里再读一遍，不为此扩大暂存范围
    upload: UploadFile


async def _content(pending: PendingTitle) -> bytes | None:
    if pending.scan.file_id is None:
        await pending.upload.seek(0)
        return await pending.upload.read()
    return await asyncio.get_running_loop().run_in_executor(
        _READ_POOL, file_store.get, pending.scan.file_id
    )


async def _read_title(pending: PendingTitle) -> Identified | None:
    """
    识别一份的首页。识别服务超时 / 报错返回 None，read_in_batches 据此判断服务是否可用。暂存的文件取不回、代码自己出错都与
    识别服务无关：只算这一份没认出来，类型不变，不因此停下，也不让已解析好的其他材料跟着丢。
    """
    scan = pending.scan
    try:
        # 轮到这一批才取回字节，识别完就放掉：一次上传的全部文件不同时留在内存里
        content = await _content(pending)
        if content is not None:
            return await identify_by_title(scan.filename, content, pending.title)
        logger.warning("暂存的扫描件取不回，没有识别首页，类型留给律师选择")
    except Exception as exc:  # noqa: BLE001 见上
        # 不记文件名与异常原文：案卷名常含当事人名称（#84 评审）
        logger.warning("按首页标题认类型出错（%s），类型留给律师选择", type(exc).__name__)
    return Identified(scan.identified_type, scan.pleading, scan.is_handover_list)


async def identify_scans(scans: list[PendingTitle]) -> None:
    """识别各份的首页，把认出的类型写回去；识别失败、服务不可用而没去识别的类型不变。"""
    done: set[int] = set()  # 识别过的是第几份；整批重读时不重复计入进度

    async def read_batch(batch: list[int]) -> list[Identified | None]:
        first = scans[batch[0]].scan

        def report() -> None:
            upload_progress.reading_titles(
                first.filename, (first.upload_index or 0) + 1, len(done), len(scans)
            )

        async def read(i: int) -> Identified | None:
            got = await _read_title(scans[i])
            done.add(i)
            report()
            return got

        report()
        return await asyncio.gather(*map(read, batch))

    titles, _ = await read_in_batches(list(range(len(scans))), read_batch)
    # 按先后对应，不按文件名：同名文件这时还没编号。停下时 titles 比 scans 短，后面的不动
    for (scan, _, _), title in zip(scans, titles):
        if title:
            scan.identified_type, scan.pleading, scan.is_handover_list = title
