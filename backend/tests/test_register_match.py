# 起诉登记表（#392）的对应规则：人工对上的不被盖掉、标记后案件改算到哪一行、请核对的候选、不受传入先后影响。
# 前面的经 HTTP 接口走真实流程，最后几条直接测 register_match 的纯函数。账号、名称、编号均为虚构。
import itertools
from datetime import date, datetime

import pytest

from app.services import register_store
from app.services.register_match import CN_TZ, CaseBrief, Entry, build_view
# ruff: noqa: F811 — 夹具从别的测试文件导入，用作参数名时会被当成重复定义
from tests.test_my_cases import _age, _client, _generate, accounts, model  # noqa: F401
from tests.test_register import (  # noqa: F401
    NO,
    OTHER_NO,
    _act,
    _add,
    _case,
    _day,
    _entries,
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
    """人工对上的到期都没生成：之后重做的照常算到这条，不会一直停在「到期未完成」。"""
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


def test_later_case_takes_the_other_unfinished_entry(model):
    _add(days_ago=3)
    _linked_entry(model, days_ago=1, allow_duplicate=True)
    _case(model, user=YI)
    rows = _rows()
    assert {day: e["status"] for day, e in rows.items()} == {_day(3): "in_progress", _day(1): "in_progress"}
    assert rows[_day(1)]["lawyer"] == "虚构甲律师" != rows[_day(3)]["lawyer"]


# ── 标记之后案件算到哪一行 ───────────────────────────────────────────────────────


def _two_rows() -> None:
    _add(days_ago=2)
    _add(days_ago=1, allow_duplicate=True)


def test_marking_the_row_hands_its_unfinished_case_to_the_other(model):
    _two_rows()
    case = _case(model)
    assert _status() == {_day(2): "not_started", _day(1): "in_progress"}
    _act(_rows()[_day(1)], "mark", mark="ignored")
    assert _status() == {_day(2): "in_progress", _day(1): "ignored"}
    _finish(case)
    assert _status() == {_day(2): "generated", _day(1): "ignored"}
    _act(_rows()[_day(1)], "mark", mark=None)
    assert _status() == {_day(2): "not_started", _day(1): "generated"}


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


def _brief(ref: str, day: int, generated_day: int | None = None, linked: str | None = None) -> CaseBrief:
    start = _ts(day)
    generated = _ts(generated_day, 20) if generated_day else None
    no = "虚构登错编号1" if linked else NO
    return CaseBrief(ref, "jia", no, "虚构甲公司", "", start, start + 7 * 86400, generated, linked)


@pytest.mark.parametrize(
    ("entries", "cases", "expected"),
    [
        # 人工甲在做，乙同编号；另有一行未完成
        (
            [_entry("E1", 1), _entry("E2", 5)],
            [_brief("甲", 10, linked="E2"), _brief("乙", 11, 11), _brief("丙", 12)],
            {"E1": {"乙"}, "E2": {"甲"}, None: {"丙"}},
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
