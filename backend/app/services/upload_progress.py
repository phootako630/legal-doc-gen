# 上传解析进度（第几个文件、正在解析哪个），按 progress_id 隔离，供前端上传期间轮询
#
# 路由用 track(progress_id, total_files) 包住一次上传。上传时不做 OCR（扫描件交给 agent 按需逐页识别），
# 所以 stage 只会是「解析中」；done_pages / total_pages 恒为 0，只为与前端 UploadProgress 类型保持一致。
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
        "stage": "",  # '解析中'（上传时不做 OCR，见文件头）
        "done_pages": 0,  # 恒为 0（上传时不做 OCR）
        "total_pages": 0,  # 恒为 0（上传时不做 OCR）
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


def snapshot(task_id: str | None) -> dict[str, Any]:
    """某次上传的当前进度；未知/已结束任务返回非活跃默认值。"""
    return _table.snapshot(task_id)
