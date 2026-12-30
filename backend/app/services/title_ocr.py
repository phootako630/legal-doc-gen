# 上传时，文件名认不出类型的扫描件（如「001.pdf」）合在一起识别首页、按标题认材料类型（#604）。分批、重读与停止的规则同
# 扫描验收报告（report_reads.read_in_batches）：一份接一份识别时，60 份要多等几分钟，识别服务断掉时上传会先超时断开。
# 没认出来的类型留「未知」，律师在材料确认页选择。
from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol

from app.services import file_store, upload_progress
from app.services.doc_types import DocType, PleadingKind
from app.services.file_parser import identify_by_title
from app.services.material_type import Identified
from app.services.report_reads import read_in_batches

logger = logging.getLogger(__name__)

# 取回暂存的扫描件：一份可达 200MB，放专用线程，不卡住事件循环
_READ_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="title-read")


class UntypedScan(Protocol):
    """等着看首页标题的扫描件（上传接口的 ParsedFile）；认出后直接写回 identified_type 与 pleading。"""

    filename: str
    file_id: str | None
    upload_index: int | None
    identified_type: DocType
    pleading: PleadingKind | None


async def _read_title(scan: UntypedScan) -> Identified | None:
    """
    识别一份的首页。首页识别失败返回 None，read_in_batches 据此判断识别服务是否可用；暂存的文件取不回与识别服务无关，按
    「未知」返回，不算失败。已解析好的材料都在等这一步，所以任何异常都只算这一份没认出来。
    """
    # 轮到这一批才取回字节，识别完就放掉：一次上传的全部文件不同时留在内存里
    try:
        content = await asyncio.get_running_loop().run_in_executor(
            _READ_POOL, file_store.get, scan.file_id
        )
    except Exception as exc:  # noqa: BLE001 见上
        logger.warning("取回暂存的扫描件出错（%s）", type(exc).__name__)
        content = None
    if content is None:
        logger.warning("暂存的扫描件取不回，没有识别首页，类型留给律师选择")
        return Identified("未知")
    try:
        return await identify_by_title(scan.filename, content)
    except Exception as exc:  # noqa: BLE001 见上
        # 不记文件名与异常原文：案卷名常含当事人名称（#84 评审）
        logger.warning("按首页标题认类型出错（%s），类型留给律师选择", type(exc).__name__)
        return None


async def identify_scans(scans: list[UntypedScan]) -> None:
    """识别各份扫描件的首页，把认出的类型写回去；识别失败、服务不可用而没去识别的保持「未知」。"""
    done: set[int] = set()  # 识别过的是第几份；整批重读时不重复计入进度

    async def read_batch(batch: list[int]) -> list[Identified | None]:
        first = scans[batch[0]]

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
    for scan, title in zip(scans, titles):
        if title:
            scan.identified_type, scan.pleading = title
