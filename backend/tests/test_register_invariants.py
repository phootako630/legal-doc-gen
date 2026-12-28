# 起诉登记表（#392）对应规则的不变量：随机造小规模的登记、案件与管理员操作（固定种子），比较操作前后的整张表。
# 要守住的是：管理员对应、补登、标记一条登记，以及到期清除，不能让另一条没人做过的登记自己变成「已生成」，或不再提醒；
# 新增、补登、导入登记，不改变任何别的登记；管理员确认过「不是同一件」的，之后怎么重新对都不自动算上。
# 不含编辑：改合同编号、收到日期就是要按编号重新对，别的登记跟着变是预期的（撤销、删除同理，见 REVERTS）。
# 名称、编号均为虚构。
import itertools
import random
from dataclasses import dataclass, replace
from datetime import datetime

from app import config
from app.services import register_store
from app.services.register_match import (
    CN_TZ,
    CaseBrief,
    Entry,
    EntryView,
    RegisterView,
    build_view,
    cn_date,
    completed_at,
    unregistered,
)

HOUR, DAY = 3600, 86400
START = datetime(2026, 12, 1, tzinfo=CN_TZ).timestamp()
NO, WRONG_NO, NAME = "AH9000001", "虚构登错编号1", "虚构甲公司"
ADDS = ("register", "add", "import")  # 补登一个案件、新增一条、导入两条
OPS = ("link", "link", "ignored", "ignored", "external", "dismiss", *ADDS, "unmark", "unlink", "delete")
# 这几种操作本来就是让案件重新按编号对，别的登记跟着变是预期的
REVERTS = ("unmark", "unlink", "delete")


@dataclass
class World:
    """全部登记与案件（含还没登记、还没开始的）。某一刻看得到什么由 view 决定。"""

    entries: list[Entry]
    cases: list[CaseBrief]
    dismissed: frozenset[tuple[str, str]] = frozenset()

    def known(self, now: float) -> list[Entry]:
        return [e for e in self.entries if e.created_at <= now]

    def seen(self, now: float) -> list[CaseBrief]:
        """now 时已开始的案件；那时还没生成的，看不到生成时间。"""
        return [
            c if c.generated_at is None or c.generated_at <= now else replace(c, generated_at=None)
            for c in self.cases
            if c.started_at <= now
        ]

    def view(self, now: float) -> RegisterView:
        return build_view(self.known(now), self.seen(now), set(self.dismissed), now)

    def rows(self, now: float) -> dict[str, EntryView]:
        return {v.entry.id: v for v in self.view(now).entries}

    def with_entry(self, entry: Entry, **change) -> "World":
        return replace(self, entries=[replace(e, **change) if e.id == entry.id else e for e in self.entries])

    def with_case(self, ref: str, **change) -> "World":
        return replace(self, cases=[replace(c, **change) if c.ref == ref else c for c in self.cases])


def _world(rnd: random.Random) -> World:
    """同一编号的 1–3 条登记、1–4 个案件；有的收到几天后才登记，有的案件编号认错，有的到期没生成。"""
    entries = []
    for i in range(rnd.randint(1, 3)):
        at = START + rnd.randrange(0, 9 * 24) * HOUR
        late = rnd.randrange(0, 8 * 24) * HOUR if rnd.random() < 0.4 else 0
        entries.append(Entry(f"E{i}", NAME, NO, cn_date(at), created_at=at + late))
    cases = []
    for ref in "甲乙丙丁"[: rnd.randint(1, 4)]:
        at = START + rnd.randrange(0, 18 * 24) * HOUR + rnd.randrange(1, HOUR)
        took = rnd.randrange(1, 6 * 24) * HOUR if rnd.random() < 0.65 else None
        no = NO if rnd.random() < 0.7 else WRONG_NO
        cases.append(CaseBrief(ref, "jia", no, NAME, "", at, at + 7 * DAY, at + took if took else None))
    return World(entries, cases)


def _operate(world: World, op: str, now: float, rnd: random.Random) -> tuple[World, str] | None:
    """在 now 做一次页面上做得到的操作，返回 (之后, 被操作的登记)；没有可操作的返回 None。"""
    view = world.view(now)
    if op in ("add", "import"):
        ids = [f"{op}{now:.0f}{x}" for x in ("a" if op == "add" else "ab")]
        days = [cn_date(START + rnd.randrange(0, int(now - START))) for _ in ids]
        added = [Entry(i, NAME, NO, day, created_at=now) for i, day in zip(ids, days)]
        return replace(world, entries=[*world.entries, *added]), ids[-1]
    if op in ("link", "register", "dismiss"):
        # 「对到已有登记」可以选任一条；「请核对」只能对到那一条
        pairs = [(v.entry, c) for v in view.entries for c in unregistered(view)] if op != "dismiss" else []
        if op != "register":
            pairs += [(v.entry, c) for v in view.entries for c in v.candidates if v.status == "check"]
        if not pairs:
            return None
        entry, case = rnd.choice(pairs)
        if op == "link":
            return world.with_case(case.ref, linked_entry=entry.id, linked_at=now), entry.id
        if op == "dismiss":
            return replace(world, dismissed=world.dismissed | {(entry.id, case.ref)}), entry.id
        added = Entry(f"补登{now:.0f}", NAME, NO, cn_date(START + rnd.randrange(0, int(now - START))), created_at=now)
        linked = world.with_case(case.ref, linked_entry=added.id)
        return replace(linked, entries=[*world.entries, added]), added.id
    marked = op == "unmark"
    pool = [v.entry for v in view.entries if bool(v.entry.mark) == marked or op in ("unlink", "delete")]
    if op == "unlink":
        pool = [e for e in pool if any(c.linked_entry == e.id for c in world.cases)]
    if not pool:
        return None
    entry = rnd.choice(pool)
    if op in ("unlink", "delete"):
        cases = [
            replace(c, linked_entry=None, linked_at=None) if c.linked_entry == entry.id else c for c in world.cases
        ]
        entries = [e for e in world.entries if op == "unlink" or e.id != entry.id]
        return replace(world, entries=entries, cases=cases), entry.id
    mark = None if marked else op
    return world.with_entry(entry, mark=mark, marked_at=None if marked else now), entry.id


def _histories(seed: int, count: int):
    """(操作前, 操作后, 操作, 被操作的登记, 时刻)：最后一次操作之前先做 0–2 次别的操作。"""
    rnd = random.Random(seed)
    while count:
        world = _world(rnd)
        now = START + rnd.randrange(2 * 24, 14 * 24) * HOUR + HOUR / 2  # 登记都在整点：操作不与别的登记同一刻
        for _ in range(rnd.randint(0, 2)):
            done = _operate(world, rnd.choice(OPS), now, rnd)
            world = done[0] if done else world
            now += rnd.randrange(1, 5 * 24) * HOUR
        op = rnd.choice(OPS)
        if done := _operate(world, op, now, rnd):
            count -= 1
            yield world, done[0], op, done[1], now


def _describe(world: World, now: float) -> str:
    def day(at: float | None) -> str:
        return "—" if at is None else f"{(at - START) / DAY + 1:.1f}"

    entries = " ".join(
        f"{e.id}(收 {e.received_on.day} 登 {day(e.created_at)}{f' {e.mark}@{day(e.marked_at)}' if e.mark else ''})"
        for e in world.entries
    )
    cases = " ".join(
        f"{c.ref}({day(c.started_at)}→{day(c.generated_at)}{'' if c.contract_no == NO else ' 编号错'}"
        f"{f' 对到 {c.linked_entry}@{day(c.linked_at)}' if c.linked_entry else ''})"
        for c in world.cases
    )
    dismissed = " ".join(f"{i}≠{ref}" for i, ref in sorted(world.dismissed))
    return f"{entries} | {cases} | {dismissed} | 看 {day(now)}"


def _worst(found: dict[str, str]) -> str:
    return "\n".join(f"{kind}：{example}" for kind, example in found.items())


def test_admin_action_never_finishes_or_silences_another_entry():
    """对应、补登、标记一条登记之后：另一条不会变「已生成」；原来标红的，最多变成「请核对」。"""
    found: dict[str, str] = {}
    for before, after, op, target, at in _histories(seed=1, count=3000):
        if op in REVERTS:
            continue
        for now in (at, at + DAY, at + 4 * DAY, at + 30 * DAY):
            old, view = before.rows(now), after.view(now)
            new = {v.entry.id: v for v in view.entries}
            done = completed_at(new[target].entry, view.assigned.get(target, []))
            for i in old.keys() - {target}:
                case = new[i].case
                # 操作之后才开始、那时被操作的一条已经完成的案件，照规则就该算到别的登记
                if case and done is not None and case.started_at > at and case.started_at >= done:
                    continue
                note = f"{_describe(before, now)} | {op}→{target}@{(at - START) / DAY + 1:.1f} | {i}"
                if new[i].status == "generated" and old[i].status != "generated":
                    found.setdefault("另一条变已生成", note)
                if old[i].overdue and not new[i].overdue and new[i].status != "check":
                    found.setdefault("另一条不再提醒", note)
    assert not found, _worst(found)


def test_adding_an_entry_changes_no_other_entry():
    """新增、导入、补登之后，操作时已有的案件：别的登记状态、案件、提醒都不变；新登记不会因为已经算在别处的变「已生成」。"""
    found: dict[str, str] = {}
    checked = 0
    for before, after, op, target, at in _histories(seed=5, count=5000):
        if op not in ADDS:
            continue
        # 之后才开始的案件，照规则就可能算到新登记上；之后才登记的，那时还没有。都不在这里比
        before, after = (
            replace(w, entries=w.known(at), cases=[c for c in w.cases if c.started_at <= at]) for w in (before, after)
        )
        for now in (at, at + DAY, at + 4 * DAY, at + 30 * DAY):
            old_view, view = before.view(now), after.view(now)
            old, new = ({v.entry.id: v for v in w.entries} for w in (old_view, view))
            note = f"{_describe(before, now)} | {op}→{_describe(replace(after, cases=[]), now)}"
            for i, was in old.items():
                gone = {c.ref for c in was.candidates} - {c.ref for c in new[i].candidates}
                on_new = {c.ref for j in new.keys() - old.keys() for c in view.assigned.get(j, [])}
                # 原来谁都没对上、列着「请核对」的案件，正好是新登记的：不用再核对
                if gone and gone <= on_new:
                    continue
                checked += 1
                if new[i] != was:
                    found.setdefault("别的登记变了", f"{note} | {i} {was.status}→{new[i].status}")
            counted = {c.ref for cases in old_view.assigned.values() for c in cases}
            for i in new.keys() - old.keys():
                if new[i].case and new[i].case.ref in counted:
                    found.setdefault("新登记拿走了已经算好的案件", f"{note} | {i}")
    assert not found, _worst(found)
    assert checked > 5000


def test_denied_case_is_never_counted_automatically():
    """确认过「不是同一件」的：之后删除、改收到日期、撤销人工对应、案件编号改对，都不自动算到那一条。否认本身不改变别的登记。"""
    found: dict[str, str] = {}
    checked = 0
    for before, world, op, target, at in _histories(seed=6, count=4000):
        if op == "dismiss":
            old, new = before.rows(at), world.rows(at)
            if any(new[i] != old[i] for i in old.keys() - {target}):
                found.setdefault("否认一条，别的登记变了", f"{_describe(world, at)} | {target}")
        if not world.dismissed:
            continue
        later = [replace(world, entries=[x for x in world.entries if x.id != e.id]) for e in world.entries]
        later += [world.with_case(c.ref, contract_no=NO) for c in world.cases if c.contract_no != NO]
        later += [world.with_entry(e, received_on=cn_date(START)) for e in world.entries]
        later += [world.with_case(c.ref, linked_entry=None, linked_at=None) for c in world.cases if c.linked_entry]
        for after in later:
            checked += 1
            for i, cases in after.view(at + 30 * DAY).assigned.items():
                if any((i, c.ref) in world.dismissed and c.linked_entry != i for c in cases):
                    found.setdefault("否认过的又自动算上", f"{_describe(after, at)} | {i}")
    assert not found, _worst(found)
    assert checked > 500


def test_table_stays_consistent():
    """任何操作之后：已生成的案件找得到、不自己退回，完成时间与状态一致，结果与传入先后、当前时间无关。"""
    found: dict[str, str] = {}
    rnd = random.Random(2)
    for _, world, _, _, at in _histories(seed=2, count=2000):
        times = (at, at + DAY, at + 4 * DAY, at + 30 * DAY)
        for now, later in itertools.pairwise(times):
            view, note = world.view(now), _describe(world, now)
            for c in world.seen(now):
                on_same_entry = next((cs for cs in view.assigned.values() if c in cs), [])
                # 列在「没有的」，或就在某条登记上（同一条先有别的生成过的，算重做）
                if c.generated_at and c not in unregistered(view) and not on_same_entry:
                    found.setdefault("已生成的案件找不到", note)
            for v in view.entries:
                done = completed_at(v.entry, view.assigned.get(v.entry.id, []))
                if (done is not None) != (v.status in ("generated", "external", "ignored")):
                    found.setdefault("完成时间与状态不一致", note)
                if v.status == "generated":
                    if v.case.generated_at != done:
                        found.setdefault("完成时间不是显示的生成时间", note)
                    then = world.rows(later)[v.entry.id]
                    if (then.status, then.case) != ("generated", v.case):
                        found.setdefault("没有操作，已生成的自己变了", note)
            entries, cases, dismissed = world.known(now), world.seen(now), set(world.dismissed)
            rnd.shuffle(entries)
            rnd.shuffle(cases)
            if build_view(entries, cases, dismissed, now) != view:
                found.setdefault("与传入先后有关", note)
            other_day = build_view(world.known(now), world.seen(now), dismissed, now + 100 * DAY)
            if (other_day.assigned, other_day.unmatched) != (view.assigned, view.unmatched):
                found.setdefault("对应与当前时间有关", note)
    assert not found, _worst(found)


def _store(world: World, now: float) -> None:
    """把这一刻的登记与案件写进空的登记库。"""
    with register_store._write() as conn:
        for table in ("entries", "case_briefs", "dismissed"):
            conn.execute(f"DELETE FROM {table}")
        for e in world.entries:
            conn.execute(
                "INSERT INTO entries VALUES (?, ?, ?, ?, '', ?, ?, ?, ?, NULL, 1, NULL)",
                (e.id, e.defendant, e.contract_no, e.received_on.isoformat(), e.mark, e.marked_at, e.created_at,
                 e.created_at),
            )
        conn.executemany("INSERT INTO dismissed VALUES (?, ?)", world.dismissed)
        for c in world.seen(now):
            conn.execute(
                "INSERT INTO case_briefs (run_id, ref, owner, contract_no, defendant, project_site, started_at, "
                "expires_at, generated_at, case_version, settled, linked_entry, linked_at) "
                "VALUES (?, ?, ?, ?, ?, '', ?, ?, ?, 1, 1, ?, ?)",
                (c.ref, c.ref, c.owner, c.contract_no, c.defendant, c.started_at, c.expires_at, c.generated_at,
                 c.linked_entry, c.linked_at),
            )


def test_purge_removes_only_finished_entries_and_changes_no_other(monkeypatch, tmp_path):
    """逐次清除到最后：完成满 180 天的清掉，没完成的都留着，留下的不会自己变成「已生成」。"""
    monkeypatch.setattr(config, "REGISTER_DB_PATH", str(tmp_path / "register.sqlite"))
    keep = config.REGISTER_RETENTION_DAYS * DAY
    found: dict[str, str] = {}
    for n, (_, world, _, _, at) in enumerate(_histories(seed=3, count=3000)):
        now = at + 30 * DAY
        # 写库慢：有案件因某条登记而没自动对上的都查，其余每 40 个查一个
        if n % 40 and not world.view(now).held:
            continue
        _store(world, now)
        view = register_store.load_view(now)
        done = {v.entry.id: completed_at(v.entry, view.assigned.get(v.entry.id, [])) for v in view.entries}
        status = {v.entry.id: v.status for v in view.entries}
        for when in sorted({now, *(d + keep + 60 for d in done.values() if d is not None)}):
            register_store.purge(when)
            left = {v.entry.id: v.status for v in register_store.load_view(when).entries}
            note = _describe(world, when)
            if left.keys() != {i for i, d in done.items() if d is None or d >= when - keep}:
                found.setdefault("清除的不是完成满 180 天的", note)
            if any(s == "generated" and status[i] != "generated" for i, s in left.items()):
                found.setdefault("清除后留下的自己变已生成", note)
    assert not found, _worst(found)


def _add_missing(world: World, now: float) -> None:
    """模拟下一次同步：会话登记里还在的案件（没到期），登记库里没有的抄回来；人工对应不在会话登记里，带不回来。"""
    with register_store._write() as conn:
        have = {row[0] for row in conn.execute("SELECT run_id FROM case_briefs")}
    register_store.save_cases([
        register_store.SyncedCase(
            c.ref, c.owner, c.contract_no, c.defendant, "", c.started_at, c.expires_at, c.generated_at, 1, True
        )
        for c in world.seen(now) if c.ref not in have and c.expires_at > now
    ])


def test_cases_synced_again_after_purge_change_no_entry(monkeypatch, tmp_path):
    """快满 180 天时同一合同又做了一件、管理员才做对应：清除、再同步之后，留下的登记不变「已生成」，标红的仍标红。"""
    monkeypatch.setattr(config, "REGISTER_DB_PATH", str(tmp_path / "register.sqlite"))
    keep = config.REGISTER_RETENTION_DAYS * DAY
    found: dict[str, str] = {}
    rnd = random.Random(4)
    for _, world, _, _, at in _histories(seed=4, count=400):
        ends = [c.generated_at for c in world.cases if c.generated_at is not None]
        if len(world.entries) < 2 or not ends:
            continue
        near = min(ends) + keep - rnd.randrange(1, 7 * 24) * HOUR  # 离最早清除还有几天
        late = CaseBrief("戊", "jia", NO, NAME, "", near, near + 7 * DAY, near + rnd.randrange(1, 48) * HOUR)
        world = replace(world, cases=[*world.cases, late])
        now = near + rnd.randrange(1, 72) * HOUR
        done = _operate(world, rnd.choice(("link", "ignored", "external")), now, rnd)
        world = done[0] if done else world
        _store(world, now)
        for when in range(int(now), int(now) + 16 * DAY, 2 * DAY):
            before = {v.entry.id: v for v in register_store.load_view(when).entries}
            register_store.purge(when)
            _add_missing(world, when)
            for v in register_store.load_view(when).entries:
                old, note = before[v.entry.id], _describe(world, when)
                if v.status == "generated" and old.status != "generated":
                    found.setdefault("清除后再同步，留下的变已生成", note)
                if old.overdue and not v.overdue:
                    found.setdefault("清除后再同步，标红的不再提醒", note)
    assert not found, _worst(found)
