# 扫描验收报告读了多少、没读到多少：report_ocr 节点逐份记下没读到的页和原因，台数断点据此告诉律师（#597）。
#
# 律师反馈：60 份报告只数出一部分，断点只问「有无漏传」，律师以为自己漏传，重传后还是一样。所以没读完时
# 要在问题里直接说，并分清是页数用完、识别失败还是上传材料取不到。数量一律由这里的记录算，不从出处文字里解析。
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

from app.services.derived_fields import OCR_BUDGET_HINT
from app.services.page_reads import known_pages

# 记在材料上的键：没读到的页 → 原因，[[页码, 原因], ...]，按页码升序；读完的不记
_KEY = "report_unread"
OVER_LIMIT = OCR_BUDGET_HINT
FAILED = "识别失败"
LOST = "上传材料取不到"


def record_unread(f: dict, pages: dict[int, str]) -> None:
    """记下这份扫描报告没读到的页（页码 → 原因）；都读到的不记。"""
    if pages:
        f[_KEY] = [[n, pages[n]] for n in sorted(pages)]


def record_lost(f: dict) -> None:
    """上传材料取不到：还没有文字的页都没读到。页数没记的只记第 1 页，说明里不写共几页。"""
    known = known_pages(f)
    record_unread(f, {n: LOST for n in range(1, (f.get("page_count") or 1) + 1) if n not in known})


def _why(reasons: Iterable[str], unit: str) -> str:
    """没读到的原因；只有一种时不写数量，几种的各写多少份 / 页。"""
    counts = Counter(reasons).most_common()
    if len(counts) == 1:
        return f"（{counts[0][0]}）"
    return f"（{'，'.join(f'{why} {n} {unit}' for why, n in counts)}）"


def unread_reports_note(files: list[dict], counted: bool = True) -> str:
    """
    扫描报告没读完时，台数断点的问题里给律师看的说明；都读完了返回空串。counted：已经数出验收台数、要说明
    没读到的可能没算进去；没数出台数的断点不必再说。

    有整份没读到的按份数说；只有一份（常是多份报告合并成的一个扫描 PDF）、或每份都读到了一部分的按页数说，
    份数说明不了问题。每份首页都读到时，台数多半已数全，不能让律师以为漏数了；但系统不知道一份材料里有没有
    合着几台的报告，也不能说一定数全。退回去用扫描文字层的页也算没读到，里面的台数可能已数进去，所以都说「可能」。
    """
    reports = [f for f in files if f.get("identified_type") == "验收报告" and f.get("is_scanned")]
    unread = [(f.get("page_count") or 0, f[_KEY]) for f in reports if f.get(_KEY)]
    if not unread:
        return ""
    whole = [pages for total, pages in unread if len(pages) >= total]
    rest = [p for total, pages in unread if len(pages) < total for p in pages]
    rest_why = _why((why for _, why in rest), "页") if rest else ""
    head = "系统没有读完扫描的验收报告："

    if len(reports) == 1:
        total, pages = unread[0]
        if whole:
            pages_in_all = f"共 {total} 页，" if total else ""
            return f"{head}{pages_in_all}一页也没读到{_why((why for _, why in pages), '页')}。"
        note = f"{head}共 {total} 页，读了 {total - len(pages)} 页，还有 {len(pages)} 页没读到{rest_why}。"
        return note + ("没读到的页里如果还有别的电梯，可能没有算进验收报告台数。" if counted else "")

    if whole:
        done = len(reports) - len(whole)
        why = _why((pages[0][1] for pages in whole), "份")
        read = f"读了 {done} 份，还有 {len(whole)} 份一页也没读到" if done else "一页也没读到"
        note = f"{head}共 {len(reports)} 份，{read}{why}。"
        if counted:
            note += f"这 {len(whole)} 份里的电梯可能没有算进验收报告台数。"
        return note + (f"读了的 {done} 份里，还有 {len(rest)} 页没读到{rest_why}。" if rest else "")

    no_first = sum(pages[0][0] == 1 for _, pages in unread)
    if no_first:
        note = f"{head}共 {len(reports)} 份，还有 {len(rest)} 页没读到{rest_why}，其中 {no_first} 份的首页没读到。"
        return note + (f"这 {no_first} 份里的电梯可能没有算进验收报告台数。" if counted else "")
    note = f"{head}共 {len(reports)} 份，每份的首页都读了，后面还有 {len(rest)} 页没读到{rest_why}。"
    if counted:
        note += "一份只有一台电梯的，台数一般不受影响；几台合在一份里的，后面的可能没有算进去。"
    return note
