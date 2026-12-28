# 起诉登记表（#392）的对应规则：人工对上的不被盖掉、标记后案件留在原处还是交管理员核对、后登记的不拿走已算好的案件、
# 请核对的候选、不受传入先后影响。
# 前面的经 HTTP 接口走真实流程，最后几条直接测 register_match 的纯函数。账号、名称、编号均为虚构。
import itertools
from dataclasses import replace
from datetime import date, datetime

import pytest

from app.services import register_store
from app.services.register_match import (
    CN_TZ,
    CaseBrief,
    Entry,
    build_view,
    cn_date,
    unregistered,
)
from tests.test_my_cases import _age, _client, _generate, _save
from tests.test_register import (  # noqa: F401
    NO,
    OTHER_NO,
    _act,
    _add,
    _case,
    _day,
    _entries,
    _import,
    _later,
    _register,
    launched,
)

YI = "yi"  # 乙律师；甲律师是 jia


def _rows() -> dict[str, dict]:
    return {e["received_on"]: e for e in _entries()}


def _status() -> dict[str, str]:
    return {day: e["status"] for day, e in _rows().items()}


def _finish(case: dict, user: str = "jia") -> None:
    assert _generate(_client(user), case, version=0).status_code == 200


def _linked_entry(model, days_ago: int = 1, **extra) -> dict:
    """一条登记，人工对上甲正在做的案件（编号对不上、被告相同），返回甲的案件。"""
    _add(days_ago=days_ago, **extra)
    case = _case(model, "虚构登错编号1")
    entry = _rows()[_day(days_ago)]
    _act(entry, "link", case_ref=entry["candidates"][0]["ref"])
    return case


# ── 人工对上的案件优先 ──────────────────────────────────────────────────────────


def test_linked_case_is_not_replaced_by_a_later_one_with_the_same_number(model):
    _linked_entry(model)
    other = _case(model, user=YI)
    reg = _register()
    assert [(e["status"], e["lawyer"]) for e in reg["entries"]] == [("in_progress", "虚构甲律师")]
    assert reg["unregistered"] == []

    _finish(other, YI)
    reg = _register()
    [e], [c] = reg["entries"], reg["unregistered"]
    assert (e["status"], e["lawyer"], e["generated_at"]) == ("in_progress", "虚构甲律师", None)
    assert c["contract_no"] == NO

    _act(e, "link", case_ref=c["ref"])  # 管理员决定以乙的为准
    reg = _register()
    assert reg["unregistered"] == []
    assert [(e["status"], e["lawyer"]) for e in reg["entries"]] == [("generated", c["lawyer"])]


def test_linked_case_expired_then_redone(model):
    """人工对上的到期都没生成：之后重做的照常算到这条，不会一直停在「案件已过期，需重做」。"""
    case = _linked_entry(model, days_ago=9)
    _age(case["run_id"], 8)
    assert _status() == {_day(9): "expired"}
    _case(model, user=YI, generate=True)
    reg = _register()
    assert ([e["status"] for e in reg["entries"]], reg["unregistered"]) == (["generated"], [])


def test_linked_case_generated_then_redone(model):
    _finish(_linked_entry(model))
    [before] = _entries()
    _case(model, user=YI, generate=True)
    reg = _register()
    assert (reg["entries"], reg["unregistered"]) == ([before], [])


def test_later_case_leaves_the_other_unfinished_entry_to_the_admin(model):
    """另一条还没人做：乙的案件可能是它的，也可能是把甲的又做了一遍，只提示核对。"""
    _add(days_ago=3)
    _linked_entry(model, days_ago=1, allow_duplicate=True)
    _case(model, user=YI)
    rows = _rows()
    assert {day: e["status"] for day, e in rows.items()} == {_day(3): "check", _day(1): "in_progress"}
    assert rows[_day(1)]["lawyer"] == "虚构甲律师"
    [c] = rows[_day(3)]["candidates"]
    _act(rows[_day(3)], "link", case_ref=c["ref"])
    rows = _rows()
    assert (rows[_day(3)]["status"], rows[_day(3)]["lawyer"]) == ("in_progress", c["lawyer"])


def test_linking_a_later_case_keeps_the_earlier_one_in_place(model):
    """甲的早就做完、算在后一条；乙重做时编号认错，管理员把乙的对到同一条：前一条没人做，不受影响。"""
    _add(days_ago=5)
    _add(days_ago=1, allow_duplicate=True)
    _case(model, generate=True)
    _case(model, "虚构登错编号1", user=YI, generate=True)
    before = _rows()
    [c] = _register()["unregistered"]
    _act(before[_day(1)], "link", case_ref=c["ref"])
    reg = _register()
    after = {e["received_on"]: e for e in reg["entries"]}
    keep = ("status", "lawyer", "generated_at")
    assert [after[_day(1)][k] for k in keep] == [before[_day(1)][k] for k in keep]
    assert (after[_day(5)]["status"], after[_day(5)]["overdue"], reg["unregistered"]) == ("not_started", True, [])


def test_linked_first_then_a_new_case_goes_to_the_other(model):
    """先对上做完的案件，之后才开始的案件照常算到还没完成的那一条。"""
    _add(days_ago=2)
    _add(days_ago=1, allow_duplicate=True)
    _case(model, "虚构登错编号1", user=YI, generate=True)
    [c] = _register()["unregistered"]
    _act(_rows()[_day(1)], "link", case_ref=c["ref"])
    _case(model, generate=True)
    rows = _rows()
    assert {day: e["status"] for day, e in rows.items()} == {_day(2): "generated", _day(1): "generated"}
    assert rows[_day(2)]["lawyer"] == "虚构甲律师"
    # 撤销对应时连对上的时间一起清掉，回到按编号对
    _act(rows[_day(1)], "unlink")
    assert _status() == {_day(2): "check", _day(1): "generated"}
    cases = [c for cs in register_store.load_view().assigned.values() for c in cs] + _register_unmatched()
    assert [(c.linked_entry, c.linked_at) for c in cases] == [(None, None)] * 2


def test_registering_a_done_case_does_not_disturb_the_others(model):
    """补登的登记从那个案件做完起就算完成：之后开始、已经算在别的登记上的案件不会被它拿走。"""
    _add(days_ago=2)
    _case(model, "虚构登错编号1", user=YI, generate=True)
    _case(model, generate=True)
    assert _rows()[_day(2)]["lawyer"] == "虚构甲律师"
    [c] = _register()["unregistered"]
    _add(case_ref=c["ref"], allow_duplicate=True)
    rows = _rows()
    assert [(rows[d]["status"], rows[d]["lawyer"]) for d in (_day(2), _day(0))] == [
        ("generated", "虚构甲律师"), ("generated", c["lawyer"]),
    ]


# ── 标记之后案件算到哪一行 ───────────────────────────────────────────────────────


def _register_unmatched() -> list[CaseBrief]:
    _register()
    return register_store.load_view().unmatched


def _two_rows() -> None:
    _add(days_ago=2)
    _add(days_ago=1, allow_duplicate=True)


def test_ignoring_the_row_asks_whether_its_case_belongs_to_the_other(model):
    _two_rows()
    case = _case(model)
    assert _status() == {_day(2): "not_started", _day(1): "in_progress"}
    _act(_rows()[_day(1)], "mark", mark="ignored")
    assert _status() == {_day(2): "check", _day(1): "ignored"}
    _finish(case)
    reg = _register()
    [_c] = reg["unregistered"]
    assert _status() == {_day(2): "check", _day(1): "ignored"}
    _act(_rows()[_day(1)], "mark", mark=None)  # 撤销标记：回到原处
    assert _status() == {_day(2): "not_started", _day(1): "generated"}

    _act(_rows()[_day(1)], "mark", mark="ignored")  # 已经生成才标记：案件做的就是这一条
    assert _status() == {_day(2): "not_started", _day(1): "ignored"}


def test_confirmed_case_follows_the_other_row(model):
    _two_rows()
    case = _case(model)
    _entries()
    _act(_rows()[_day(1)], "mark", mark="ignored")
    row = _rows()[_day(2)]
    _act(row, "link", case_ref=row["candidates"][0]["ref"])
    assert _status() == {_day(2): "in_progress", _day(1): "ignored"}
    _finish(case)
    assert _status() == {_day(2): "generated", _day(1): "ignored"}
    assert _register()["unregistered"] == []


def test_case_of_an_ignored_row_goes_with_it_after_180_days(model):
    """没确认的案件随那条登记一起清除：留下来会自己算到另一条，让没人做过的显示已生成。"""
    _two_rows()
    case = _case(model)
    _entries()
    _act(_rows()[_day(1)], "mark", mark="ignored")
    _finish(case)
    [mark] = [e.marked_at for e in register_store.list_entries() if e.mark]
    [c] = _register_unmatched()
    # 登记满 180 天、案件从生成算起还差一点
    now = (mark + c.generated_at) / 2 + 180 * 86400
    assert register_store.purge(now) == (1, 1)
    view = register_store.load_view(now)
    assert [(v.entry.received_on.isoformat(), v.status) for v in view.entries] == [(_day(2), "not_started")]


def test_marking_after_generation_moves_nothing(model):
    _two_rows()
    _case(model, generate=True)
    _entries()
    _act(_rows()[_day(1)], "mark", mark="external")
    assert _status() == {_day(2): "not_started", _day(1): "external"}


def test_marking_keeps_the_case_when_no_other_row_needs_it(model):
    _add(days_ago=2)
    _age(_case(model, generate=True)["run_id"], 2)
    done = _rows()[_day(2)]
    _add(days_ago=1, allow_duplicate=True)
    # 前一条在这个案件开始之前就完成了
    case = _case(model, user=YI)
    _act(_rows()[_day(1)], "mark", mark="ignored")
    _finish(case, YI)
    rows = _rows()
    assert (rows[_day(2)]["generated_at"], rows[_day(2)]["lawyer"]) == (done["generated_at"], done["lawyer"])
    assert (rows[_day(1)]["status"], bool(rows[_day(1)]["generated_at"])) == ("ignored", True)
    assert _register()["unregistered"] == []


def test_marked_single_row_goes_with_its_case_after_180_days(model):
    """只有一行：标记之后案件才生成，也留在这一行，满 180 天一起清除。"""
    _add()
    case = _case(model)
    _entries()
    [e] = _entries()
    _act(e, "mark", mark="external")
    _finish(case)
    reg = _register()
    assert ([e["status"] for e in reg["entries"]], reg["unregistered"]) == (["external"], [])
    _later(179)
    assert len(register_store.list_entries()) == 1
    _later(181)
    view = register_store.load_view()
    assert (view.entries, view.unmatched) == ([], [])


# ── 后登记的一条不拿走已经算好的案件 ─────────────────────────────────────────────


def _registered_after(model, generate: bool = True) -> None:
    """9 天前收到、先登记的一条已经有案件；今天又登记同编号、今天收到的一条。"""
    _add(days_ago=9, note="到期款")
    _case(model, generate=generate)
    before = _rows()[_day(9)]
    _add(note="质保金", allow_duplicate=True)
    rows = _rows()
    assert rows[_day(9)] == before
    [c] = rows[_day()]["candidates"]
    assert (rows[_day()]["status"], c["counted_on"]) == ("check", {"received_on": _day(9), "note": "到期款"})


def _short(row: dict) -> tuple:
    return row["status"], row["overdue"], row["lawyer"], bool(row["generated_at"])


NOT_STARTED = ("not_started", False, None, False)


def test_later_entry_asks_instead_of_taking_a_done_case(model):
    _registered_after(model)
    rows = _rows()
    assert _short(rows[_day(9)]) == ("generated", False, "虚构甲律师", True)
    assert _register()["unregistered"] == []


def test_confirming_moves_the_case_to_the_later_entry(model):
    _registered_after(model)
    row = _rows()[_day()]
    _act(row, "link", case_ref=row["candidates"][0]["ref"])
    rows = _rows()
    assert _short(rows[_day()]) == ("generated", False, "虚构甲律师", True)
    assert _short(rows[_day(9)]) == ("not_started", True, None, False)  # 重新变成没人做，照常提醒
    _act(rows[_day()], "unlink")
    assert _status() == {_day(9): "generated", _day(): "check"}


def test_denying_leaves_the_later_entry_not_started(model):
    _registered_after(model)
    row = _rows()[_day()]
    _act(row, "dismiss", case_ref=row["candidates"][0]["ref"])
    rows = _rows()
    assert (_short(rows[_day()]), rows[_day()]["candidates"]) == (NOT_STARTED, [])
    assert rows[_day(9)]["status"] == "generated"
    _case(model, user=YI, generate=True)  # 确实是新的要求：再做的算到后登记的一条
    rows = _rows()
    assert [(rows[d]["status"], rows[d]["lawyer"]) for d in (_day(9), _day())] == [
        ("generated", "虚构甲律师"), ("generated", "yi"),
    ]


def test_later_entry_asks_while_the_case_is_in_progress(model):
    _registered_after(model, generate=False)
    assert _short(_rows()[_day(9)]) == ("in_progress", False, "虚构甲律师", False)


def test_deleting_the_earlier_entry_matches_by_number_again(model):
    _registered_after(model)
    _act(_rows()[_day(9)], "delete")
    assert _status() == {_day(): "generated"}


def test_denied_case_is_not_taken_when_the_earlier_entry_goes(model):
    """确认过不是同一件，之后删掉先登记的一条：不自动变「已生成」；案件列在「没有的」，还能人工对上。"""
    _registered_after(model)
    row = _rows()[_day()]
    _act(row, "dismiss", case_ref=row["candidates"][0]["ref"])
    _act(_rows()[_day(9)], "delete")
    reg = _register()
    [e], [c] = reg["entries"], reg["unregistered"]
    assert (_short(e), e["candidates"]) == (NOT_STARTED, [])
    _act(e, "link", case_ref=c["ref"])
    assert _status() == {_day(): "generated"}


def test_denied_case_is_not_taken_after_its_number_is_corrected(model):
    """编号认错时确认过不是同一件，律师后来改成登记的编号：仍不自动算上，由管理员决定。"""
    _add(days_ago=1)
    case = _case(model, "虚构登错编号1")
    [e] = _entries()
    _act(e, "dismiss", case_ref=e["candidates"][0]["ref"])
    assert _save(_client(), case["run_id"], 0, {"contract_no": NO}).status_code == 200
    assert _generate(_client(), case, version=1).status_code == 200
    reg = _register()
    assert ([e["status"] for e in reg["entries"]], len(reg["unregistered"])) == (["not_started"], 1)


def test_entries_imported_together_count_as_registered_at_once(model):
    """律师先做、之后一次导入两条：按收到日期算到最近的一条，与表格里谁先谁后无关，都不用核对。"""
    _case(model, generate=True)
    values = {"defendant": "虚构甲公司", "contract_no": NO, "note": ""}
    _import([{"values": values | {"received_on": _day(n)}} for n in (5, 0)])
    assert _status() == {_day(5): "not_started", _day(): "generated"}
    assert len({e.created_at for e in register_store.list_entries()}) == 1


# ── 请核对 ────────────────────────────────────────────────────────────────────


def test_case_with_another_entrys_number_is_not_a_question(model):
    """同一被告的两份合同：案件编号对得上另一条登记（只是开始得早），不让这一条也变成「请核对」。"""
    case = _case(model, OTHER_NO)
    _age(case["run_id"], 2)
    _add(days_ago=1)
    _add(OTHER_NO, days_ago=1)
    assert {e["contract_no"]: e["status"] for e in _entries()} == {NO: "not_started", OTHER_NO: "check"}


# ── 纯函数：不受传入先后与当前时间影响 ─────────────────────────────────────────────


def _ts(day: int, hour: int = 10) -> float:
    return datetime(2026, 12, day, hour, tzinfo=CN_TZ).timestamp()


def _entry(entry_id: str, day: int, mark=None, marked_day: int = 0) -> Entry:
    marked_at = _ts(marked_day) if mark else None
    return Entry(entry_id, "虚构甲公司", NO, date(2026, 12, day), mark=mark, marked_at=marked_at)


def _brief(
    ref: str, day: int, generated_day: int | None = None, linked: str | None = None, linked_day: int = 0
) -> CaseBrief:
    start = _ts(day)
    generated = _ts(generated_day, 20) if generated_day else None
    no = "虚构登错编号1" if linked else NO
    linked_at = _ts(linked_day, 22) if linked_day else None
    return CaseBrief(ref, "jia", no, "虚构甲公司", "", start, start + 7 * 86400, generated, linked, linked_at)


def _table(entries: list[Entry], cases: list[CaseBrief], day: int) -> dict[str, str]:
    """登记 → 「状态/案件」，标红的加「!」；第 day 天看。没对上的已生成案件列在「没有的」。"""
    view = build_view(entries, cases, set(), _ts(day, 23))
    rows = {
        v.entry.id: v.status + (f"/{v.case.ref}" if v.case else "") + ("!" if v.overdue else "") for v in view.entries
    }
    return rows | {"没有的": "".join(c.ref for c in unregistered(view))}


# 同一编号两条登记：E0 1 日收到、一直没人做，E1 8 日收到
E0, E1 = _entry("E0", 1), _entry("E1", 8)


@pytest.mark.parametrize(
    ("entries", "cases", "day", "expected"),
    [
        # 甲早就做完，乙后来重做、人工对到 E1
        ([E0, E1], [_brief("甲", 9, 10), _brief("乙", 12, 13, "E1", 14)], 14,
         {"E0": "not_started!", "E1": "generated/甲", "没有的": ""}),
        ([E1], [_brief("甲", 9, 10), _brief("乙", 12, 13, "E1", 14)], 14, {"E1": "generated/甲", "没有的": ""}),
        # 办理时间有重叠
        ([E0, E1], [_brief("甲", 9, 12), _brief("乙", 11, 13, "E1", 14)], 14,
         {"E0": "check", "E1": "generated/乙", "没有的": "甲"}),
        # 乙先做完，甲后来做、算在 E1，之后才把乙对到 E1
        ([E0, E1], [_brief("乙", 9, 10, "E1", 14), _brief("甲", 12, 13)], 14,
         {"E0": "not_started!", "E1": "generated/乙", "没有的": ""}),
        # 反面：先对上，甲后来才开始
        ([E0, E1], [_brief("乙", 9, 10, "E1", 11), _brief("甲", 12, 13)], 14,
         {"E0": "generated/甲", "E1": "generated/乙", "没有的": ""}),
    ],
)
def test_linking_never_finishes_the_other_entry(entries, cases, day, expected):
    assert _table(entries, cases, day) == expected


@pytest.mark.parametrize("mark", ["external", "ignored"])
def test_marking_after_expiry_moves_nothing(mark):
    """甲的案件到期都没生成，之后才标记 E1：E0 还是没人做，继续提醒。"""
    entries = [E0, _entry("E1", 8, mark, 17)]
    assert _table(entries, [_brief("甲", 9)], 18) == {"E0": "not_started!", "E1": f"{mark}/甲", "没有的": ""}


@pytest.mark.parametrize(("generated_day", "day"), [(None, 12), (13, 14), (None, 20)])
def test_done_outside_keeps_the_case_in_place(generated_day, day):
    """案件正在做时标「未用系统，已完成」：做的多半就是这一件，之后生成或到期，E0 都继续提醒。"""
    entries = [E0, _entry("E1", 8, "external", 11)]
    expected = {"E0": "not_started!", "E1": "external/甲", "没有的": ""}
    assert _table(entries, [_brief("甲", 9, generated_day)], day) == expected


def _late(entry_id: str, received: int, registered: int, hour: int = 9, **mark) -> Entry:
    """第 received 日收到、第 registered 日 hour 点登记的一条。"""
    return replace(_entry(entry_id, received, **mark), created_at=_ts(registered, hour))


# E1 1 日收到并登记；甲的案件 10 日 10 点开始
FIRST = _late("E1", 1, 1)


@pytest.mark.parametrize(
    ("entries", "cases", "expected"),
    [
        # 做完后补登 10 日收到的；8 日收到、12 日才登记
        ([FIRST, _late("E2", 10, 12)], [_brief("甲", 10, 11)], {"E1": "generated/甲", "E2": "check"}),
        ([FIRST, _late("E2", 8, 12)], [_brief("甲", 10, 11)], {"E1": "generated/甲", "E2": "check"}),
        # 当天做完，下午才登记
        ([FIRST, _late("E2", 10, 10, 15)], [_brief("甲", 10, 10)], {"E1": "generated/甲", "E2": "check"}),
        # 到期没生成的也一样
        ([FIRST, _late("E2", 8, 12)], [_brief("甲", 10)], {"E1": "expired/甲", "E2": "check"}),
        # 早上登记，当天就做：照旧自动算到新登记
        ([FIRST, _late("E2", 10, 10, 9)], [_brief("甲", 10, 11)], {"E1": "not_started!", "E2": "generated/甲"}),
        # 只有一条，律师先做、后补登：照旧自动对上
        ([_late("E1", 1, 12)], [_brief("甲", 10, 11)], {"E1": "generated/甲"}),
        # 都是后来登记的：算到最早登记的一条
        ([_late("E1", 1, 12), _late("E2", 8, 13)], [_brief("甲", 10, 11)], {"E1": "generated/甲", "E2": "check"}),
        # 同时登记（导入的一批）：照收到日期
        ([_late("E1", 1, 12), _late("E2", 8, 12)], [_brief("甲", 10, 11)], {"E1": "not_started!", "E2": "generated/甲"}),
        # 先登记的收到日期更近：后登记、收到较早的一条不受影响
        ([_late("E1", 8, 8), _late("E2", 1, 12)], [_brief("甲", 10, 11)], {"E1": "generated/甲", "E2": "not_started!"}),
        # 三条：再登记一条，不改变前两条
        ([FIRST, _late("E2", 8, 12), _late("E3", 9, 13)], [_brief("甲", 10, 11)],
         {"E1": "generated/甲", "E2": "check", "E3": "check"}),
        # 三条，确认是 E3 的：E1 重新算，E2 不再核对
        ([FIRST, _late("E2", 8, 12), _late("E3", 9, 13)], [replace(_brief("甲", 10, 11, "E3", 14), contract_no=NO)],
         {"E1": "not_started!", "E2": "not_started!", "E3": "generated/甲"}),
        # E1 早已完成，甲是重做；之后补登的一条即使收到得更早，也不直接显示已生成
        ([_late("E1", 5, 5), _late("E2", 3, 12)], [_brief("乙", 6, 7), _brief("甲", 10, 11)],
         {"E1": "generated/乙", "E2": "check"}),
        # E2 自己另有案件，不用核对
        ([FIRST, _late("E2", 8, 12)], [_brief("甲", 10, 11), _brief("乙", 13)],
         {"E1": "generated/甲", "E2": "in_progress/乙"}),
        # 先登记的一条在案件没做完时标为「不用处理」：后登记的不算「另有没完成的」，案件留在原处，仍由管理员核对
        ([_late("E1", 1, 1, mark="ignored", marked_day=11), _late("E2", 10, 10, 15)], [_brief("甲", 10, 12)],
         {"E1": "ignored/甲", "E2": "check"}),
        # E0、E1 之间已经要管理员决定（第 4 条）的案件：后登记的一条同样只是核对
        ([_late("E0", 1, 1), _late("E1", 5, 5, mark="ignored", marked_day=11), _late("E2", 10, 12)],
         [_brief("甲", 10, 12)], {"E0": "check", "E1": "ignored", "E2": "check"}),
    ],
)
def test_entry_registered_after_the_case_started(entries, cases, expected):
    got = _table(entries, cases, 18)
    held = "甲" if set(expected.values()) >= {"check", "ignored"} else ""
    assert got == expected | {"没有的": held}


@pytest.mark.parametrize(
    ("entries", "cases", "expected"),
    [
        # 人工甲在做，乙、丙同编号；另有一行未完成：都由管理员核对
        (
            [_entry("E1", 1), _entry("E2", 5)],
            [_brief("甲", 10, linked="E2"), _brief("乙", 11, 11), _brief("丙", 12)],
            {"E1": set(), "E2": {"甲"}, None: {"乙", "丙"}},
        ),
        # E3 早已完成；案件原在 E2，E2 被标记、E1 有人工案件在做：没有合适的，由管理员决定
        (
            [_entry("E1", 1), _entry("E2", 5, "ignored", 12), _entry("E3", 6, "external", 7)],
            [_brief("甲", 9, linked="E1"), _brief("乙", 10, 13)],
            {"E1": {"甲"}, "E2": set(), "E3": set(), None: {"乙"}},
        ),
        # 案件原在 E2，标记后没有合适的：留在 E2，不挪到早已完成、收到日期更近的 E3
        (
            [_entry("E2", 5, "ignored", 12), _entry("E3", 6, "external", 7)],
            [_brief("乙", 10, 13)],
            {"E2": {"乙"}, "E3": set(), None: set()},
        ),
        # 同一天收到的两行、同一刻开始的两个案件
        (
            [_entry("E1", 5), _entry("E2", 5)],
            [_brief("甲", 10, 11), _brief("乙", 10, 11)],
            {"E1": set(), "E2": {"甲", "乙"}, None: set()},
        ),
    ],
)
def test_same_result_whatever_the_order(entries, cases, expected):
    seen = []
    for es, cs in itertools.product(itertools.permutations(entries), itertools.permutations(cases)):
        view = build_view(list(es), list(cs), set(), _ts(13))
        got = {e.id: {c.ref for c in view.assigned.get(e.id, [])} for e in entries}
        assert got | {None: {c.ref for c in view.unmatched}} == expected
        seen.append(view.entries)
    assert all(v == seen[0] for v in seen)


def test_assignment_does_not_depend_on_the_current_time():
    entries = [_entry("E1", 1), _entry("E2", 5, "ignored", 11)]
    cases = [_brief("甲", 10, linked="E1"), _brief("乙", 9, 12)]
    views = [build_view(entries, cases, set(), _ts(day)) for day in (12, 13, 25)]
    assert all(v.assigned == views[0].assigned and v.unmatched == views[0].unmatched for v in views)


# ── 满 180 天清除，与随后的同步 ─────────────────────────────────────────────────


def _put_entry(entry_id: str, contract_no: str, day: float, registered: float | None = None) -> None:
    """第 day 天收到；registered 是哪天登记的，不填为当天。"""
    received = cn_date(_ts(1) + day * 86400).isoformat()
    created = _ts(1) + (day if registered is None else registered) * 86400
    with register_store._write() as conn:
        conn.execute(
            "INSERT INTO entries VALUES (?, '虚构甲公司', ?, ?, '', NULL, NULL, ?, ?, NULL, 1, NULL)",
            (entry_id, contract_no, received, created, created),
        )


def _sync_then_purge(cases: list[tuple[str, str, float, float]], day: float) -> dict[str, str]:
    """第 day 天：抄一遍还没到期的案件（编号, 合同编号, 哪天开始, 哪天生成）、清除、再抄一遍，返回整张表。"""
    now = _ts(1) + day * 86400

    def sync() -> None:
        register_store.save_cases([
            register_store.SyncedCase(
                ref, "jia", no, "虚构甲公司", "", _ts(1) + start * 86400, _ts(1) + (start + 7) * 86400,
                _ts(1) + generated * 86400 if generated <= day else None, 1, True,
            )
            for ref, no, start, generated in cases
            if start <= day < start + 7
        ])

    sync()
    register_store.purge(now)
    sync()
    view = register_store.load_view(now)
    rows = {v.entry.id: v.status + ("!" if v.overdue else "") for v in view.entries}
    return rows | {"没有的": str(len(unregistered(view)))}


def test_redone_case_does_not_come_back_after_its_entry_is_purged():
    """快满 180 天时重做：等重做的案件到期再清，不再单独冒出来，也不让同一被告的另一条从标红变成请核对。"""
    _put_entry("E1", NO, 0)
    cases = [("甲", NO, 1, 2), ("乙", NO, 177, 178)]
    assert _sync_then_purge(cases, 2) == {"E1": "generated", "没有的": "0"}
    _put_entry("另一份合同", OTHER_NO, 170)
    waiting = {"E1": "generated", "另一份合同": "not_started!", "没有的": "0"}
    for day in (178, 181, 182, 183.9):  # 第 2 天生成，满 180 天是第 182 天；乙第 184 天到期
        assert _sync_then_purge(cases, day) == waiting
    for day in (184, 185, 190, 400):
        assert _sync_then_purge(cases, day) == {"另一份合同": "not_started!", "没有的": "0"}


def test_entry_without_recent_cases_is_purged_on_time():
    _put_entry("E1", NO, 0)
    cases = [("甲", NO, 1, 2)]
    for day, left in ((2, 1), (181.9, 1), (182.1, 0)):
        _sync_then_purge(cases, day)
        assert len(register_store.list_entries()) == left


def test_entry_redone_again_and_again_is_purged_once_it_stops():
    """每 6 天重做一次，最后一次第 200 天开始：第 207 天案件到期就清，不再拖。"""
    _put_entry("E1", NO, 0)
    cases = [("甲", NO, 1, 2)] + [(f"重做{day}", NO, day, day + 1) for day in range(176, 201, 6)]
    for day in (2, 182.1, 188, 194, 200, 206.9):
        assert _sync_then_purge(cases, day)["E1"] == "generated"
    assert _sync_then_purge(cases, 207) == {"没有的": "0"}


def test_unanswered_later_entry_is_reminded_once_the_case_is_gone():
    """一直没核对：先登记的一条与案件满 180 天一起清除，后登记的不变「已生成」，回到未开始并标红。"""
    _put_entry("E1", NO, 0)
    cases = [("甲", NO, 9, 10)]
    assert _sync_then_purge(cases, 10) == {"E1": "generated", "没有的": "0"}
    _put_entry("E2", NO, 7, registered=11)
    for day in (11, 189.9):
        assert _sync_then_purge(cases, day) == {"E1": "generated", "E2": "check", "没有的": "0"}
    assert _sync_then_purge(cases, 190.1) == {"E2": "not_started!", "没有的": "0"}
