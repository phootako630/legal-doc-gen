# 上传解析进度（第几个文件、正在解析哪个、首页识别了几份），按 progress_id 隔离，供前端上传期间轮询
#
# 路由用 track(progress_id, total_files) 包住一次上传。先逐份解析（「解析中」，页数为 0）；有要看首页标题
# 才能认出类型的扫描件时，再合在一起识别首页（「OCR识别中」，每份一页，见 title_ocr）。其余页不在上传时识别，由 agent 按需逐页识别。
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from app.services.progress_table import ProgressTable


def _idle() -> dict[str, Any]:
    return {
        "filename": None,  # 当前正在处理的文件名
        "file_index": 0,  # 当前文件序号（从 1 开始）
        "total_files": 0,  # 本次上传的文件总数
        "stage": "",  # '解析中' | 'OCR识别中'
        "done_pages": 0,  # 已识别的首页数，无论成败；解析中为 0
        "total_pages": 0,  # 要识别首页的份数；解析中为 0
    }


_table = ProgressTable("upload_progress", _idle)


@contextmanager
def track(task_id: str | None, total_files: int) -> Iterator[None]:
    """包住一次上传请求：with 块内的进度更新记到 task_id 名下，结束自动复位。"""
    with _table.track(task_id, total_files=total_files):
        yield


def start_file(filename: str, file_index: int) -> None:
    """开始处理第 file_index 个文件（从 1 开始）。"""
    _table.update(
        filename=filename, file_index=file_index, stage="解析中", done_pages=0, total_pages=0
    )


def reading_titles(filename: str, file_index: int, done_pages: int, total_pages: int) -> None:
    """正在识别扫描件首页：filename / file_index 是这一批第一份的（几份同时识别，只显示一份）。"""
    _table.update(
        filename=filename,
        file_index=file_index,
        stage="OCR识别中",
        done_pages=done_pages,
        total_pages=total_pages,
    )


def snapshot(task_id: str | None) -> dict[str, Any]:
    """某次上传的当前进度；未知/已结束任务返回非活跃默认值。"""
    return _table.snapshot(task_id)
