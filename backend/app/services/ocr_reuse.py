# 补充材料（#598）、改选本案合同（#640）后从头重跑时，复用上次已经识别过的页（docs/adr/0004-supplement-reruns-whole-case.md）。
#
# 图状态里单放一个键 ocr_done：{暂存编号: [页, …]}，不写进材料，也不进提示词：先填进材料的话，第一次抽取会看到一次传齐时
# 看不到的正文，结果就不同了。识别那一层（nodes._ocr_pages）轮到某一页时才取用，当作这次识别成功，所以「整批失败就停」
# 「找到目标条款就停」「数够台数就停」的判断都与一次传齐相同。没有这样重跑过的案件没有这个键，一切照旧。
#
# 页数额度只算真正送识别的：复用的页成本为 0，其余为 1（cost、within_budget）。
from __future__ import annotations

from collections.abc import Container, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TypeVar

from app.services.page_reads import is_fully_read

DonePages = dict[str, list[dict]]
_Target = TypeVar("_Target")


def _recognized(f: dict, uploaded: dict[int, str]) -> Iterator[dict]:
    """
    这份材料里真正识别出来的页（空白页也算）：扫描仪自带的文字层、没认全的不算，要重新识别；uploaded 是上传时就有的文字层
    （页码 → 文字），原样还在的那些页也不算，它们没有送过识别。
    """
    for page in [*(f.get("head_pages") or []), *(f.get("pages") or [])]:
        if is_fully_read(page) and uploaded.get(page["page"]) != page.get("text"):
            yield {k: page[k] for k in ("page", "text", "blank") if k in page}


def collect_done(files: list[dict], uploaded: list[dict], carried: DonePages | None) -> DonePages:
    """一次分析里已识别的页：它开始时带来的（carried），加上它自己识别的。uploaded 是那次分析最初的材料。"""
    layers = {
        f["file_id"]: {p["page"]: p.get("text") for p in f.get("pages") or []} for f in uploaded if f.get("file_id")
    }
    own = {
        f["file_id"]: list(_recognized(f, layers.get(f["file_id"], {})))
        for f in files
        if f.get("is_scanned") and f.get("file_id")
    }
    return merge_done(carried or {}, own)


def merge_done(*parts: DonePages) -> DonePages:
    """并起来；同一页有几份的用后面的。"""
    merged: dict[str, dict[int, dict]] = {}
    for part in parts:
        for file_id, pages in part.items():
            merged.setdefault(file_id, {}).update({p["page"]: p for p in pages})
    return {file_id: [pages[n] for n in sorted(pages)] for file_id, pages in merged.items() if pages}


def done_pages(done: DonePages | None, f: dict) -> dict[int, dict]:
    """这份材料可以复用的页：页码 → 页。"""
    return {p["page"]: p for p in (done or {}).get(f.get("file_id") or "", [])}


def cost(targets: Iterable[_Target], reused: Container[_Target]) -> int:
    """读这些页占多少页数额度。"""
    return sum(t not in reused for t in targets)


def within_budget(targets: Iterable[_Target], reused: Container[_Target], budget: int) -> list[_Target]:
    """按先后取额度够读的页；复用的页不占额度，额度用完了也照取。"""
    taken = []
    for target in targets:
        if target not in reused:
            if budget <= 0:
                continue
            budget -= 1
        taken.append(target)
    return taken


@dataclass
class PageTally:
    """一次重跑真正送识别的页数、复用的页数，记进运行日志；中途失败时图状态里读不全，所以另外数。"""

    sent: int = 0
    reused: int = 0


_tally: ContextVar[PageTally | None] = ContextVar("ocr_page_tally", default=None)


@contextmanager
def tally_pages() -> Iterator[PageTally]:
    """with 块内（含其中启动的图节点）识别的页都数进来。"""
    tally = PageTally()
    token = _tally.set(tally)
    try:
        yield tally
    finally:
        _tally.reset(token)


def count_pages(sent: int, reused: int = 0) -> None:
    """识别了一批页；不在重跑里时不数。"""
    if (tally := _tally.get()) is not None:
        tally.sent += sent
        tally.reused += reused
