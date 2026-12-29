# 扫描验收报告先读哪些页，读了多少、没读到多少：report_ocr 节点逐份记下没读到的页和原因、数出台数没有，台数断点
# 据此告诉律师（#597）。
#
# 律师反馈：60 份报告只数出一部分，断点只问「有无漏传」，律师以为自己漏传，重传后还是一样。所以没读完时
# 要在问题里直接说，并分清是页数用完、识别失败、没认全、空白页、识别服务暂时不可用还是上传材料取不到。
# 数量一律由这里的记录算，不从出处文字里解析。
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

from app.services.derived_fields import OCR_BUDGET_HINT
from app.services.page_reads import is_fully_read, known_pages

# 记在材料上的键：没读到的页 → 原因，[[页码, 原因], ...]，按页码升序；读完的不记
_KEY = "report_unread"
_COUNTED = "report_counted"  # 这份报告数出了台数、已算进验收报告台数（nodes._merge_acceptance_qty）
OVER_LIMIT = OCR_BUDGET_HINT
FAILED = "识别失败"
UNAVAILABLE = "识别服务暂时不可用"  # 一批多页隔几秒重读后仍全部失败：那一批和后面没再去读的页（#601）
LOST = "上传材料取不到"
PARTIAL = "没认全"
BLANK = "空白页"  # 只在整份都是空白页（多半是扫坏了）时记：夹在中间的空白页算读过

# 每份扫描报告先读的页数：首页有设备品种 / 设备代码 / 报告编号 / 批准日期，个别报告的编号在第 2 页。先读完各份的第 1 页、
# 再读各份的第 2 页，最后才读其余页，预算不会被前几份报告的后页用完，后几份连首页都没读到、漏数台数
REPORT_HEAD_PAGES = 2
# 一批多页全部失败时，隔这么久把这一批再读一次：断网几秒不至于让后面几十份都没读
RETRY_WAIT_S = 5

# 停在台数断点上的案件没有「重新分析」，要重新识别只能重新上传
_RETRY_HINT = "建议稍后新建案件，重新上传全部材料再分析一次。"


def plan_pages(unread: list[list[int]], left: int, rest_cap: int) -> list[tuple[int, int]]:
    """
    各份扫描报告（没读过的页码，升序，按份排）这次读哪些页，按读的先后排：（第几份，页码）。先读各份第 1 页，只受全案剩余页数
    left 约束：台数按首页数，60 份报告就要读 60 页。再读各份的第 2 页，最后读其余页，这两类合计不超过 rest_cap，也不超过 left。
    第 1 页已有文字的报告，剩下的页不算首页，排在别的报告首页之后。
    """
    heads = [(i, n) for i, pages in enumerate(unread) for n in pages if n == 1][:left]
    # 第几轮读（前 REPORT_HEAD_PAGES 页各算一轮，其余页都在最后一轮）、第几份、页码
    others = sorted(
        (min(turn, REPORT_HEAD_PAGES), i, n)
        for i, pages in enumerate(unread)
        for turn, n in enumerate(pages)
        if n != 1
    )
    return [*heads, *((i, n) for _, i, n in others[: min(rest_cap, left - len(heads))])]


def unread_reasons(
    unread: list[list[int]], plan: list[tuple[int, int]], results: list[dict | None]
) -> list[dict[int, str]]:
    """
    读完后各份报告仍没读到的页：页码 → 原因，按份排。unread 是读之前没读过的页，plan 是计划读的页（plan_pages）。results 是
    读的结果，与 plan 逐项对应，识别失败的为 None；比 plan 短的，后面那些是识别服务不可用、停下时没读到的。
    """
    read = dict(zip(plan, results))
    stopped = set(plan[len(results) :])

    def why(key: tuple[int, int]) -> str | None:
        if key in read:
            page = read[key]
            return FAILED if page is None else None if is_fully_read(page) else PARTIAL
        return UNAVAILABLE if key in stopped else OVER_LIMIT

    return [{n: reason for n in pages if (reason := why((i, n)))} for i, pages in enumerate(unread)]


def record_unread(f: dict, pages: dict[int, str]) -> None:
    """记下这份扫描报告没读到的页（页码 → 原因）；都读到的不记。"""
    if pages:
        f[_KEY] = [[n, pages[n]] for n in sorted(pages)]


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
    """扫描报告没读完时，台数断点的问题里给律师看的说明（_unread_note）；写到识别服务暂时不可用的，提示稍后重新上传再分析。"""
    note = _unread_note(files, counted)
    return note + _RETRY_HINT if UNAVAILABLE in note else note


def _unread_note(files: list[dict], counted: bool) -> str:
    """
    扫描报告没读完时，台数断点的问题里给律师看的说明；都读完了返回空串。counted：已经数出验收台数，要说明哪些没算进去。

    只有一份（常是多份报告合并成的一个扫描 PDF）时按页数说，份数说明不了问题。有几份时按「这份数出台数没有」说，不按首页
    读到没有说：首页可能是封面、台数在第 2 页，首页没认全或退回去用扫描文字层的又可能已经数进去了，按首页说会与台数对不上。
    没数出的份数 + 数出的份数 = 共几份。没数出的每份只写一个原因，取最前面那页没读到的：台数通常在前面的页上，律师要知道的是
    那一页为什么没读到；后面的页因页数上限没读，不是数不出台数的原因。
    """
    reports = [f for f in files if f.get("identified_type") == "验收报告" and f.get("is_scanned")]
    unread = [why for f in reports for _, why in f.get(_KEY) or []]
    if not unread:
        return ""
    head = "系统没有读完扫描的验收报告："
    nothing_read = all(len(f.get(_KEY) or []) >= (f.get("page_count") or 1) for f in reports)

    if len(reports) == 1 or not counted:
        pages = reports[0].get("page_count")
        size = f"共 {len(reports)} 份，" if len(reports) > 1 else f"共 {pages} 页，" if pages else ""
        if nothing_read:
            return f"{head}{size}一页也没读到{_why(unread, '页')}。"
        read = f"读了 {pages - len(unread)} 页，" if len(reports) == 1 else ""
        note = f"{head}{size}{read}还有 {len(unread)} 页没读到{_why(unread, '页')}。"
        return note + ("没读到的页里如果还有别的电梯，可能没有算进验收报告台数。" if counted else "")

    missed = [f for f in reports if not f.get(_COUNTED)]
    later = [why for f in reports if f.get(_COUNTED) for _, why in f.get(_KEY) or []]
    more = f"还有 {len(later)} 页没读到{_why(later, '页')}。" if later else ""
    done = len(reports) - len(missed)
    if not missed:
        return (
            f"{head}共 {len(reports)} 份，每份都数出了台数，{more}"
            "一份只有一台电梯的，台数一般不受影响；几台合在一份里的，没读到的可能没有算进去。"
        )
    why = _why((f[_KEY][0][1] if f.get(_KEY) else "读到了但认不出台数" for f in missed), "份")
    result = f"{done} 份数出了台数，还有 {len(missed)} 份没有数出" if done else "都没有数出台数"
    note = f"{head}共 {len(reports)} 份，{result}{why}，没有算进验收报告台数。"
    return note + (f"数出台数的 {done} 份里，{more}" if more else "")
