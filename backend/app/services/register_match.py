# 起诉登记表（#392）的规则：案件对上哪条登记、登记是什么状态、该不该提醒。纯函数，不读写数据库。
#
# 状态不落盘，每次由「登记 + 案件信息」现算：律师改了合同编号、管理员后来才登记、补登了更早的日期，
# 都会重新对上，不会留下过时的状态。
#
# 案件对上登记：
#   1. 管理员人工对上的优先，自动规则不覆盖；
#   2. 合同编号一致（不计空格、大小写、全角半角），且收到日期不晚于案件开始的那一天；
#   3. 同一编号有多条登记（先诉到期款，以后再诉质保金）：算到案件开始时还没完成的登记里收到日期最近的一条；
#      都已完成的算重做，归到最近的一条，不改它的生成时间；
#   4. 登记上人工对上的案件还没做完（没生成、没到期）时开始的案件，不自动算到这条：没有别的未完成的登记（第 5 条
#      说的标记过的也不算）就算没对上，生成后列进「登记表里没有的」，由管理员决定。人工对上的案件做完或到期
#      之后开始的，照第 3 条；
#   5. 登记被标为「系统外完成」「不用处理」时案件还没生成的，这个案件改算到别的未完成的登记，没有才留在原处。
# 只看案件开始、生成、到期和标记的时间，不看现在几点，也不看传入的先后。
from __future__ import annotations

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
    "expired": "到期未完成",
    "check": "请核对",
    "external": "系统外完成",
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


@dataclass
class EntryView:
    """一条登记当前的样子。case 是状态所依据的案件；candidates 是要管理员核对是不是同一件的案件。"""

    entry: Entry
    status: Status
    case: CaseBrief | None = None
    candidates: list[CaseBrief] = field(default_factory=list)
    overdue: bool = False


@dataclass
class RegisterView:
    entries: list[EntryView]
    assigned: dict[str, list[CaseBrief]]  # 登记编号 → 对上的案件
    unmatched: list[CaseBrief]  # 没对上任何登记的案件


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


def _waits_for_linked(entry: Entry, cases: list[CaseBrief], c: CaseBrief) -> bool:
    """
    案件 c 开始时，这条登记上人工对上的案件还没做完。例：甲的案件人工对到这条、还在做，乙又做了编号一致的：
    仍以甲的为准。甲的到期都没生成，之后重做的不算在内，否则这条会一直停在「到期未完成」。
    """
    return any(
        x.linked_entry == entry.id
        and (x.expires_at if x.generated_at is None else x.generated_at) > c.started_at
        for x in cases
    )


def _marked_before_generated(entry: Entry, c: CaseBrief) -> bool:
    """
    标记登记时案件 c 还没生成。例：重复登记了两条，案件算在后一条；管理员把后一条标为「不用处理」，案件就该算到
    前一条。先生成、后标记的不算：案件做的就是这一条，挪走会让另一条误显示已生成。
    """
    if not entry.mark or entry.marked_at is None:
        return False
    return c.generated_at is None or c.generated_at > entry.marked_at


def _assign(entries: list[Entry], cases: list[CaseBrief]) -> tuple[dict[str, list[CaseBrief]], list[CaseBrief]]:
    """按开始时间先后把案件逐个分给登记（规则见文件头），返回 (登记编号 → 案件, 没对上的案件)。"""
    ids = {e.id for e in entries}
    by_no: dict[str, list[Entry]] = defaultdict(list)
    for e in entries:
        by_no[normalize_key(e.contract_no)].append(e)
    assigned: dict[str, list[CaseBrief]] = defaultdict(list)
    loose: list[CaseBrief] = []
    # 人工对上的先放好：它们完成了登记，后面自动分的才知道该跳过
    auto = []
    for c in sorted(cases, key=lambda c: (c.started_at, c.ref)):
        if c.linked_entry in ids:
            assigned[c.linked_entry].append(c)
        else:
            auto.append(c)
    for c in auto:
        key = normalize_key(c.contract_no)
        same = [e for e in by_no.get(key, []) if e.received_on <= cn_date(c.started_at)] if key else []
        if not same:
            loose.append(c)
            continue
        waiting = [e for e in same if _waits_for_linked(e, assigned[e.id], c)]
        unfinished = [
            e for e in same
            if e not in waiting
            and ((done := completed_at(e, assigned[e.id])) is None or done > c.started_at)
        ]
        suitable = [e for e in unfinished if not _marked_before_generated(e, c)]
        if waiting and not suitable:
            loose.append(c)
            continue
        target = max(suitable or unfinished or same, key=lambda e: (e.received_on, e.created_at, e.id))
        assigned[target.id].append(c)
    return assigned, loose


def _candidates(
    entries: list[Entry], loose: list[CaseBrief], dismissed: set[tuple[str, str]]
) -> dict[str, list[CaseBrief]]:
    """
    登记编号 → 可能是同一件、要管理员核对的案件：编号相同但在收到日期之前就开始了（日期可能登错）；或被告名称
    相同、编号不是任何一条登记的（可能登错或认错）。同一被告常有几份合同，案件的编号对得上另一条登记，就不是
    这一条的。
    """
    numbers = {normalize_key(e.contract_no) for e in entries}
    by_no: dict[str, list[CaseBrief]] = defaultdict(list)
    by_name: dict[str, list[CaseBrief]] = defaultdict(list)
    for c in loose:
        no = normalize_key(c.contract_no)
        if no in numbers:
            by_no[no].append(c)
        else:
            by_name[normalize_key(c.defendant)].append(c)
    return {
        e.id: sorted(
            (
                c for c in by_no.get(normalize_key(e.contract_no), []) + by_name.get(normalize_key(e.defendant), [])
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
    assigned, loose = _assign(entries, cases)
    candidates = _candidates(entries, loose, dismissed)
    ordered = sorted(entries, key=lambda e: (e.received_on, e.created_at, e.id), reverse=True)
    views = [
        _view(
            e,
            sorted(assigned.get(e.id, []), key=lambda c: (c.started_at, c.ref)),
            candidates[e.id],
            now,
        )
        for e in ordered
    ]
    return RegisterView(views, assigned, loose)


def unregistered(view: RegisterView) -> list[CaseBrief]:
    """系统里生成过起诉状、登记表里没有的案件，最近生成的在前。"""
    generated = [c for c in view.unmatched if c.generated_at is not None]
    return sorted(generated, key=lambda c: c.generated_at or 0, reverse=True)
