# 扫描验收报告先读哪些页、台数不够时接着读哪些页（#610）、怎么分批读、识别服务不可用时什么时候停（#601），以及读了多少、
# 没读到多少：report_ocr 节点逐份记下没读到的页和原因、数出台数没有，台数断点据此告诉律师（#597）。
#
# 律师反馈：60 份报告只数出一部分，断点只问「有无漏传」，律师以为自己漏传，重传后还是一样。所以没读完时
# 要在问题里直接说，并分清是页数用完、数够台数后没有再读、识别失败、没认全、空白页、识别服务暂时不可用还是上传材料取不到。
# 数量一律由这里的记录算，不从出处文字里解析。
#
# 分批、重读与停止的规则（read_in_batches）上传时按首页标题认扫描件类型也用（title_ocr，#604）。
from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Awaitable, Callable, Container, Iterable
from typing import TypeVar

from app.config import OCR_MAX_CONCURRENCY
from app.services.derived_fields import OCR_BUDGET_HINT
from app.services.ocr_reuse import cost, within_budget
from app.services.page_reads import is_fully_read, known_pages

# 记在材料上的键：没读到的页 → 原因，[[页码, 原因], ...]，按页码升序；读完的不记
_KEY = "report_unread"
_COUNTED = "report_counted"  # 这份报告数出了台数、已算进验收报告台数（nodes._count_acceptance）
OVER_LIMIT = OCR_BUDGET_HINT
ENOUGH = "数够台数后没有再读"  # 台数不够、接着读时数够了就停，后面没再读的页（#610）；不是到了页数上限
FAILED = "识别失败"
UNAVAILABLE = "识别服务暂时不可用"  # 一批多页隔几秒重读后仍全部失败：那一批和后面没再去读的页（#601）
# 写进验收日期 / 台数出处的说法：台数对得上时不停断点，律师只在出处里看得到。预览页也显示出处，那里没有「补充材料」按钮，
# 所以按页面顶部步骤条上的名称写明在哪一步点（断点页、审核页都属于「核对信息」）
UNAVAILABLE_SRC = f"{UNAVAILABLE}，可稍后在「核对信息」一步点「补充材料」重新分析"
LOST = "上传材料取不到"
PARTIAL = "没认全"
BLANK = "空白页"  # 只在整份都是空白页（多半是扫坏了）时记：夹在中间的空白页算读过

# 每份扫描报告先读的页数：首页有设备品种 / 设备代码 / 报告编号 / 批准日期，个别报告的编号在第 2 页。先读完各份的第 1 页、
# 再读各份的第 2 页，最后才读其余页，预算不会被前几份报告的后页用完，后几份连首页都没读到、漏数台数
REPORT_HEAD_PAGES = 2
# 一批多页全部失败时，隔这么久把这一批再读一次：断网几秒不至于让后面几十份都没读
RETRY_WAIT_S = 5

_Target = TypeVar("_Target")
_Result = TypeVar("_Result")

# 材料没有改动也能在「补充材料」里重新分析（#598）：没识别成功的页会再识别，识别过的不重复识别
_RETRY_HINT = "建议稍后点「补充材料」，不用改动材料，直接重新分析一次。"


def plan_pages(
    unread: list[list[int]],
    left: int,
    rest_cap: int,
    reused: Container[tuple[int, int]] = (),
    cap_counts_reused: bool = True,
) -> list[tuple[int, int]]:
    """
    各份扫描报告（没读过的页码，升序，按份排）这次读哪些页，按读的先后排：（第几份，页码）。先读各份第 1 页，只受全案剩余页数
    left 约束：台数按首页数，60 份报告就要读 60 页。再读各份的第 2 页，最后读其余页，这两类合计不超过 rest_cap，也不超过 left。
    第 1 页已有文字的报告，剩下的页不算首页，排在别的报告首页之后。
    reused 是重跑（见 ocr_reuse）之前识别过的页，不占 left；cap_counts_reused 决定它们占不占 rest_cap（什么时候占见 read_reports）。
    """
    heads = within_budget([(i, n) for i, pages in enumerate(unread) for n in pages if n == 1], reused, left)
    left -= cost(heads, reused)
    # 第几轮读（前 REPORT_HEAD_PAGES 页各算一轮，其余页都在最后一轮）、第几份、页码
    others = sorted(
        (min(turn, REPORT_HEAD_PAGES), i, n)
        for i, pages in enumerate(unread)
        for turn, n in enumerate(pages)
        if n != 1
    )
    rest = [(i, n) for _, i, n in others]
    if cap_counts_reused:
        return [*heads, *within_budget(rest[:rest_cap], reused, left)]
    return [*heads, *within_budget(rest, reused, min(rest_cap, left))]


async def read_reports(
    unread: list[list[int]],
    left: int,
    rest_cap: int,
    reserve: int,
    ocr_pages: Callable[[list[tuple[int, int]]], Awaitable[list[dict | None]]],
    enough: Callable[[list[tuple[int, int]], list[dict | None]], bool] | None,
    reused: Container[tuple[int, int]] = (),
) -> tuple[list[tuple[int, int]], list[dict | None], int, str]:
    """
    读各份扫描报告的页。先读 plan_pages 排的那些；读完台数还不够、又有因页数上限没读的页，就照同样的先后接着往后读，每批
    之后数一次，够了、读完或页数用完就停（#610：60 份报告合并成一个扫描 PDF，首页只算 1 页，按 rest_cap 读只数出 31 台）。
    接着读不受 rest_cap 约束，只受全案剩余页数 left 约束，并给后面的步骤留 reserve 页；第一段读的页不因此变少。
    enough(计划, 结果) 判断已读到的台数够不够；没有台数可比时为 None，读完第一段就停。

    reused 是重跑（见 ocr_reuse）之前识别过的页：ocr_pages 直接取用，不占页数。第一段仍按它们占 rest_cap 来排，读完才问 enough，
    停下的位置就与一次传齐相同；没有台数可比、只因 rest_cap 停下的，再用这次的新额度往后读到用满 rest_cap（#598）。

    返回计划读的页、逐项对应的结果（识别服务不可用、停下时没读到的不在里面，见 read_in_batches）、占用的页数，以及计划以外的页
    为什么没读：接着读时数够了就停的写 ENOUGH，其余写 OVER_LIMIT（第一段读完就够了的也是，那时停在 rest_cap）。服务不可用而
    停下的，本来还要接着读的页都算在计划里，记成服务不可用。
    """
    plan = plan_pages(unread, left, rest_cap, reused)
    results, tried = await read_in_batches(plan, ocr_pages)
    if enough is None:
        wanted = plan_pages(unread, left, rest_cap, reused, cap_counts_reused=False)
    elif enough(plan, results):
        return plan, results, cost(plan[:tried], reused), OVER_LIMIT
    else:
        room = max(left - reserve, 0)
        wanted = plan_pages(unread, room, room, reused, cap_counts_reused=False)
    planned = set(plan)
    full = [*plan, *(page for page in wanted if page not in planned)]
    if len(results) < len(plan):
        return full, results, cost(plan[:tried], reused), OVER_LIMIT

    def reached(pages: list[dict | None]) -> bool:
        return enough is not None and enough(full, [*results, *pages])

    more, more_tried = await read_in_batches(full[len(plan) :], ocr_pages, reached)
    asked = cost(full[: len(plan) + more_tried], reused)
    results = [*results, *more]
    if len(more) == more_tried and len(results) < len(full):
        return full[: len(results)], results, asked, ENOUGH
    return full, results, asked, OVER_LIMIT


async def read_in_batches(
    targets: list[_Target],
    ocr_pages: Callable[[list[_Target]], Awaitable[list[_Result | None]]],
    enough: Callable[[list[_Result | None]], bool] = lambda _pages: False,
) -> tuple[list[_Result | None], int]:
    """
    按 targets 的先后识别，每项一页，不分是哪一份，每批 OCR_MAX_CONCURRENCY 页（#601）。ocr_pages 识别一批，返回与这一批
    逐项对应的结果：超时 / 出错的为 None，读到了的（空白页也算）真值须为真，不能是空串。一批多页全部超时 / 出错时，隔几秒把
    这一批再读一次，还是全部失败就停：识别服务多半不可用，逐批等满超时要几个小时。每批之后问一次 enough（到目前为止的结果），
    够了也停；不传就一直读完。
    返回与 targets 逐项对应的结果（停下时后面没去读的不在里面）与读到第几页为止（重读不另算）。因识别失败停下的，最后那一批算
    读过、但不在结果里，结果比页数少。
    """
    pages: list[_Result | None] = []
    for start in range(0, len(targets), OCR_MAX_CONCURRENCY):
        batch = targets[start : start + OCR_MAX_CONCURRENCY]
        got = await ocr_pages(batch)
        if len(batch) > 1 and not any(got):
            await asyncio.sleep(RETRY_WAIT_S)
            got = await ocr_pages(batch)
            if not any(got):
                return pages, start + len(batch)
        pages.extend(got)
        if enough(pages):
            return pages, len(pages)
    return pages, len(targets)


def unread_reasons(
    unread: list[list[int]], plan: list[tuple[int, int]], results: list[dict | None], beyond: str
) -> list[dict[int, str]]:
    """
    读完后各份报告仍没读到的页：页码 → 原因，按份排。unread 是读之前没读过的页，plan 是计划读的页（read_reports）。results 是
    读的结果，与 plan 逐项对应，识别失败的为 None；比 plan 短的，后面那些是识别服务不可用、停下时没读到的。beyond 是
    计划以外的页没读的原因（read_reports）。
    """
    read = dict(zip(plan, results))
    stopped = set(plan[len(results) :])

    def why(key: tuple[int, int]) -> str | None:
        if key in read:
            page = read[key]
            return FAILED if page is None else None if is_fully_read(page) else PARTIAL
        return UNAVAILABLE if key in stopped else beyond

    return [{n: reason for n in pages if (reason := why((i, n)))} for i, pages in enumerate(unread)]


def record_unread(f: dict, pages: dict[int, str]) -> None:
    """记下这份扫描报告没读到的页（页码 → 原因）；都读到的不记。"""
    if pages:
        f[_KEY] = [[n, pages[n]] for n in sorted(pages)]


def _reasons(f: dict) -> list[str]:
    """这份扫描报告没读到的各页的原因，按页码升序；都读到的为空。"""
    return [why for _, why in f.get(_KEY) or []]


def record_lost(f: dict) -> None:
    """上传材料取不到：还没有文字的页都没读到。页数没记的只记第 1 页，说明里不写共几页。"""
    known = known_pages(f)
    record_unread(f, {n: LOST for n in range(1, (f.get("page_count") or 1) + 1) if n not in known})


def mark_counted(f: dict) -> None:
    """这份扫描报告数出了台数（与别份重复、没有再加的也算）。"""
    f[_COUNTED] = True


def _why(reasons: Iterable[str], unit: str) -> str:
    """没读到的原因；只有一种时不写数量，几种的各写多少份 / 页。"""
    counts = Counter(reasons).most_common()
    if len(counts) == 1:
        return f"（{counts[0][0]}）"
    return f"（{'，'.join(f'{why} {n} {unit}' for why, n in counts)}）"


def unread_reports_note(files: list[dict], counted: bool = True) -> str:
    """扫描报告没读完时，台数断点的问题里给律师看的说明（_unread_note）；材料上记着有页因识别服务暂时不可用没读到的，提示稍后重新分析。"""
    note = _unread_note(files, counted)
    stopped = any(UNAVAILABLE in _reasons(f) for f in files)
    return note + _RETRY_HINT if stopped else note


def _uncounted_reason(f: dict) -> str:
    """这份报告为什么没数出台数，只写一个原因（怎么选见 _unread_note）。"""
    reasons = _reasons(f)
    if UNAVAILABLE in reasons:
        return UNAVAILABLE
    return reasons[0] if reasons else "读到了但认不出台数"


def _unread_note(files: list[dict], counted: bool) -> str:
    """
    扫描报告没读完时，台数断点的问题里给律师看的说明；都读完了返回空串。counted：已经数出验收台数，要说明哪些没算进去。

    只有一份（常是多份报告合并成的一个扫描 PDF）时按页数说，份数说明不了问题。有几份时按「这份数出台数没有」说，不按首页
    读到没有说：首页可能是封面、台数在第 2 页，首页没认全或退回去用扫描文字层的又可能已经数进去了，按首页说会与台数对不上。
    没数出的份数 + 数出的份数 = 共几份。没数出的每份只写一个原因：有页因识别服务暂时不可用没读到的写这个，服务断掉时同一批里先失败的首页
    多半也是它造成的，稍后重新分析就可能读到；其余取最前面那页没读到的，台数通常在前面的页上，律师要知道的是那一页为什么没读到，
    后面的页因页数上限没读，不是数不出台数的原因。
    """
    reports = [f for f in files if f.get("identified_type") == "验收报告" and f.get("is_scanned")]
    unread = [why for f in reports for why in _reasons(f)]
    if not unread:
        return ""
    head = "系统没有读完扫描的验收报告："
    nothing_read = all(len(_reasons(f)) >= (f.get("page_count") or 1) for f in reports)

    if len(reports) == 1 or not counted:
        pages = reports[0].get("page_count")
        size = f"共 {len(reports)} 份，" if len(reports) > 1 else f"共 {pages} 页，" if pages else ""
        if nothing_read:
            return f"{head}{size}一页也没读到{_why(unread, '页')}。"
        read = f"读了 {pages - len(unread)} 页，" if len(reports) == 1 else ""
        note = f"{head}{size}{read}还有 {len(unread)} 页没读到{_why(unread, '页')}。"
        return note + ("没读到的页里如果还有别的电梯，可能没有算进验收报告台数。" if counted else "")

    missed = [f for f in reports if not f.get(_COUNTED)]
    later = [why for f in reports if f.get(_COUNTED) for why in _reasons(f)]
    more = f"还有 {len(later)} 页没读到{_why(later, '页')}。" if later else ""
    done = len(reports) - len(missed)
    if not missed:
        return (
            f"{head}共 {len(reports)} 份，每份都数出了台数，{more}"
            "一份只有一台电梯的，台数一般不受影响；几台合在一份里的，没读到的可能没有算进去。"
        )
    why = _why(map(_uncounted_reason, missed), "份")
    result = f"{done} 份数出了台数，还有 {len(missed)} 份没有数出" if done else "都没有数出台数"
    note = f"{head}共 {len(reports)} 份，{result}{why}，没有算进验收报告台数。"
    return note + (f"数出台数的 {done} 份里，{more}" if more else "")
