# 起诉登记表（#392）的规则：案件对上哪条登记、登记是什么状态、该不该提醒。纯函数，不读写数据库。
#
# 状态不落盘，每次由「登记 + 案件信息」现算：律师改了合同编号、管理员后来才登记、补登了更早的日期，
# 都会重新对上，不会留下过时的状态。
#
# 案件对上登记：
#   1. 管理员人工对上的优先，自动规则不覆盖；
#   2. 合同编号一致（不计空格、大小写、全角半角），且收到日期不晚于案件开始的那一天；管理员确认过「不是同一件」的
#      除外：之后删除、撤销、改编号引起重新对，也不自动算到那一条，要算只能人工对上；
#   3. 同一编号有多条登记（先诉到期款，以后再诉质保金）：算到案件开始时还没完成的登记里收到日期最近的一条；
#      都已完成的算重做，归到最近的一条，不改它的生成时间。
#      只在案件开始时已经登记了的里面选；都是后来补登的，在最早补登的里面选（同一批导入的算同时登记）。
#      之后再登记的不拿走已经算好的案件，先登记的保持原状；照上面本来会算到它的，由管理员核对是不是同一件；
#   4. 照第 3 条该算到的那条，管理员已经另有决定的，不自动算到任何一条，由管理员核对：
#      - 那条上人工对上的案件，与这个案件的办理时间（开始到生成或到期）有重叠；
#      - 那条在这个案件还没做完时标为「不用处理」，而且另有没完成的登记（多半是登重了）。
#      标为「未用系统，已完成」的不在此列：案件多半就是那一件，留在原处。
# 管理员标记、对应一条登记，因此最多让别的登记变成「请核对」，不会让没人做过的变成「已生成」；新增一条登记，不改变
# 别的登记，只有一种例外：别的登记正列着「请核对」的案件（如只有被告相同），编号对得上新登记的这条，就不用再核对了
# （测试见 tests/test_register_invariants.py）。
# 只看案件开始、生成、到期和管理员操作的时间，不看现在几点，也不看传入的先后。
from __future__ import annotations

import math
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Literal

CN_TZ = timezone(timedelta(hours=8))
# 收到超过这么多天（自然日）还没开始的要提醒；前端 lib/register.ts 的 OVERDUE_DAYS 与此一致
OVERDUE_DAYS = 3

Mark = Literal["external", "ignored"]
Status = Literal["not_started", "in_progress", "generated", "expired", "check", "external", "ignored"]
STATUS_LABELS: dict[Status, str] = {  # 前端 lib/register.ts 的 STATUS_LABEL 与此一致
    "not_started": "未开始",
    "in_progress": "进行中",
    "generated": "已生成起诉状",
    "expired": "案件已过期，需重做",
    "check": "请核对",
    "external": "未用系统，已完成",
    "ignored": "不用处理",
}


@dataclass
class Entry:
    """一条登记：管理员填的内容与手动标记。"""

    id: str
    defendant: str
    contract_no: str
    received_on: date
    note: str = ""
    mark: Mark | None = None
    marked_at: float | None = None
    created_at: float = 0
    updated_at: float = 0
    updated_by: str | None = None
    version: int = 1
    assignee: str | None = None  # 指派律师的账号：只决定哪位律师看得到，不参与对应案件
    acknowledged_at: float | None = None  # 现在的指派律师点「已收到」的时间，同样不参与对应案件、不影响状态


@dataclass
class CaseBrief:
    """一个案件留在登记库里的几项信息（律所同意的范围，见 docs/adr/0002）。ref 是对外的编号，不是案件编号。"""

    ref: str
    owner: str | None
    contract_no: str
    defendant: str
    project_site: str
    started_at: float
    expires_at: float
    generated_at: float | None = None  # 第一次生成起诉状的时间
    linked_entry: str | None = None  # 管理员人工对上的登记
    linked_at: float | None = None  # 什么时候对上的；补登时顺带对上的为空


@dataclass
class EntryView:
    """一条登记当前的样子。case 是状态所依据的案件；candidates 是要管理员核对是不是同一件的案件。"""

    entry: Entry
    status: Status
    case: CaseBrief | None = None
    candidates: list[CaseBrief] = field(default_factory=list)
    overdue: bool = False

    @property
    def unconfirmed(self) -> bool:
        """指派了、律师还没点「已收到」，不管账号停没停用（见 Lawyers.awaits_receipt）。只有「未开始」的要确认：「请核对」的该由管理员先核对，其余的已经有结果。"""
        e = self.entry
        return self.status == "not_started" and e.assignee is not None and e.acknowledged_at is None


@dataclass
class RegisterView:
    entries: list[EntryView]
    assigned: dict[str, list[CaseBrief]]  # 登记编号 → 对上的案件
    unmatched: list[CaseBrief]  # 没对上任何登记的案件
    held: dict[str, list[CaseBrief]]  # 登记编号 → 因为这一条（第 4 条）而没对上的案件，都在 unmatched 里

    def counted_on(self, ref: str) -> Entry | None:
        """案件现在算在哪条登记上；要核对的案件可能已经算在先登记的一条上（第 3 条）。"""
        on = next((i for i, cases in self.assigned.items() if any(c.ref == ref for c in cases)), None)
        return next((v.entry for v in self.entries if v.entry.id == on), None)


def strip_invisible(text: str, keep: str = "") -> str:
    """
    去掉看不见的字符：控制字符、零宽空格等格式字符、不成对的代理字符、\\ufffe 与 \\uffff。它们从网页、PDF 或
    别的软件里带出来，人看不到，却会让编号对不上、表格导不出。keep 里的保留；普通空格与全角空格不在此列。
    """
    return "".join(
        ch for ch in text
        if ch in keep or (unicodedata.category(ch) not in {"Cc", "Cf", "Cs"} and ch not in "\ufffe\uffff")
    )


def normalize_key(text: str) -> str:
    """比对用的写法：全角转半角，去空白与看不见的字符，不计大小写。只用来比，不改登记里的原文。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", strip_invisible(text or ""))).upper()


def cn_date(ts: float) -> date:
    return datetime.fromtimestamp(ts, CN_TZ).date()


def completed_at(entry: Entry, cases: list[CaseBrief]) -> float | None:
    """登记完成的时间：手动标记，或对上的案件第一次生成起诉状，取早的；没完成为 None。"""
    times = [c.generated_at for c in cases if c.generated_at is not None]
    if entry.mark and entry.marked_at is not None:
        times.append(entry.marked_at)
    return min(times, default=None)


def _ended_at(c: CaseBrief) -> float:
    """案件做完的时间：第一次生成；没生成的是到期清除。"""
    return c.expires_at if c.generated_at is None else c.generated_at


def _done_at(entry: Entry, cases: list[CaseBrief]) -> float:
    """
    分案件时，登记从什么时候起算完成；没完成为无穷大。人工对上的案件从对上那一刻起才算：否则把早先做完的案件
    对到这条，会把后来已经算在这条的案件挤到另一条没人做的登记上，误显示已生成。状态与清除不用这个时间，用
    completed_at。
    """
    times = [max(c.generated_at, c.linked_at or 0) for c in cases if c.generated_at is not None]
    if entry.mark and entry.marked_at is not None:
        times.append(entry.marked_at)
    return min(times, default=math.inf)


def _decided_by_admin(entry: Entry, cases: list[CaseBrief], c: CaseBrief, others: bool) -> bool:
    """
    案件 c 该算到这条，但管理员已经另有决定（文件头第 4 条）。cases 是这条上已有的案件；others：另有 c 开始时还没
    完成的登记。例：甲的案件人工对到这条、还在做，乙又做了编号一致的，以甲的为准；重复登记了两条，把后一条标为
    「不用处理」，后一条上正在做的案件多半是前一条的。
    """
    linked = (x for x in cases if x.linked_entry == entry.id)
    if any(x.started_at < _ended_at(c) and c.started_at < _ended_at(x) for x in linked):
        return True
    ignored_at = entry.marked_at if entry.mark == "ignored" else None
    return others and ignored_at is not None and c.started_at < ignored_at < _ended_at(c)


def _rank(e: Entry) -> tuple[date, float, str]:
    """同一编号的几条登记，案件算到最大的一条：收到日期最近的，同一天的取后登记的。"""
    return e.received_on, e.created_at, e.id


@dataclass
class _Assignment:
    """前三项见 RegisterView。"""

    assigned: dict[str, list[CaseBrief]] = field(default_factory=lambda: defaultdict(list))
    unmatched: list[CaseBrief] = field(default_factory=list)
    held: dict[str, list[CaseBrief]] = field(default_factory=lambda: defaultdict(list))
    # 后登记的登记 → 本来会算到它、但已经算在先登记的一条上的案件（第 3 条）
    asked: dict[str, list[CaseBrief]] = field(default_factory=lambda: defaultdict(list))


def _assign(
    entries: list[Entry], cases: list[CaseBrief], dismissed: set[tuple[str, str]]
) -> _Assignment:
    """按开始时间先后把案件逐个分给登记，规则见文件头。"""
    ids = {e.id for e in entries}
    by_no: dict[str, list[Entry]] = defaultdict(list)
    for e in entries:
        by_no[normalize_key(e.contract_no)].append(e)
    result = _Assignment()
    assigned = result.assigned
    # 人工对上的先放好：它们完成了登记，后面自动分的才知道该跳过
    auto = []
    for c in sorted(cases, key=lambda c: (c.started_at, c.ref)):
        if c.linked_entry in ids:
            assigned[c.linked_entry].append(c)
        else:
            auto.append(c)
    for c in auto:
        key = normalize_key(c.contract_no)
        numbered = [e for e in by_no.get(key, []) if e.received_on <= cn_date(c.started_at)] if key else []
        same = [e for e in numbered if (e.id, c.ref) not in dismissed]
        if not same:
            result.unmatched.append(c)
            continue
        registered_by = max(c.started_at, min(e.created_at for e in same))
        early = [e for e in same if e.created_at <= registered_by]
        unfinished = [e for e in early if _done_at(e, assigned[e.id]) > c.started_at]
        target = max(unfinished or early, key=_rank)
        # 确认过不是同一件的也数进去：否认了这一条，不等于案件就是标为「不用处理」的那一条
        others = [
            e for e in numbered
            if e is not target and e.created_at <= registered_by and _done_at(e, assigned[e.id]) > c.started_at
        ]
        if _decided_by_admin(target, assigned[target.id], c, others=bool(others)):
            result.unmatched.append(c)
            result.held[target.id].append(c)
            continue
        assigned[target.id].append(c)
        for e in same:
            # 逐条与现在的归属比，不在后登记的几条之间比：再登记一条，不影响别的
            if e.created_at > registered_by and (not unfinished or _rank(e) > _rank(target)):
                result.asked[e.id].append(c)
    return result


def _candidates(
    entries: list[Entry], found: _Assignment, dismissed: set[tuple[str, str]]
) -> dict[str, list[CaseBrief]]:
    """
    登记编号 → 可能是同一件、要管理员核对的案件：编号相同但没有自动对上（开始得早，日期可能登错；或第 4 条）；编号
    相同、已经算在先登记的一条上（第 3 条）；或被告名称相同、编号不是任何一条登记的（可能登错或认错）。同一被告常有
    几份合同，案件的编号对得上另一条登记，就不是这一条的。
    """
    numbers = {normalize_key(e.contract_no) for e in entries}
    by_no: dict[str, list[CaseBrief]] = defaultdict(list)
    by_name: dict[str, list[CaseBrief]] = defaultdict(list)
    for c in found.unmatched:
        no = normalize_key(c.contract_no)
        if no in numbers:
            by_no[no].append(c)
        else:
            by_name[normalize_key(c.defendant)].append(c)
    return {
        e.id: sorted(
            (
                c
                for c in by_no.get(normalize_key(e.contract_no), [])
                + by_name.get(normalize_key(e.defendant), [])
                + found.asked.get(e.id, [])
                if (e.id, c.ref) not in dismissed
            ),
            key=lambda c: (c.started_at, c.ref),
        )
        for e in entries
    }


def _view(entry: Entry, cases: list[CaseBrief], candidates: list[CaseBrief], now: float) -> EntryView:
    generated = [c for c in cases if c.generated_at is not None]
    # 生成过的优先，取最早生成的；都没生成的取最新开始的
    case = min(generated, key=lambda c: c.generated_at or 0) if generated else (cases[-1] if cases else None)
    if entry.mark:
        return EntryView(entry, entry.mark, case)
    if case is not None:
        if case.generated_at is not None:
            return EntryView(entry, "generated", case)
        return EntryView(entry, "in_progress" if now < case.expires_at else "expired", case)
    if candidates:
        return EntryView(entry, "check", candidates=candidates)
    overdue = (cn_date(now) - entry.received_on).days > OVERDUE_DAYS
    return EntryView(entry, "not_started", overdue=overdue)


def build_view(
    entries: list[Entry], cases: list[CaseBrief], dismissed: set[tuple[str, str]], now: float
) -> RegisterView:
    """整张表当前的样子，收到日期最近的在前。dismissed 是管理员确认过「不是同一件」的（登记, 案件）。"""
    found = _assign(entries, cases, dismissed)
    candidates = _candidates(entries, found, dismissed)
    ordered = sorted(entries, key=_rank, reverse=True)
    views = [
        _view(
            e,
            sorted(found.assigned.get(e.id, []), key=lambda c: (c.started_at, c.ref)),
            candidates[e.id],
            now,
        )
        for e in ordered
    ]
    return RegisterView(views, found.assigned, found.unmatched, found.held)


def unregistered(view: RegisterView) -> list[CaseBrief]:
    """系统里生成过起诉状、登记表里没有的案件，最近生成的在前。"""
    generated = [c for c in view.unmatched if c.generated_at is not None]
    return sorted(generated, key=lambda c: c.generated_at or 0, reverse=True)
