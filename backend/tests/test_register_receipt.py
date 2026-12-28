# 指派律师确认收到与指派记录（#438）经 HTTP 接口测：谁能确认、什么时候要确认、改派后作废、不影响状态与管理员的
# 编辑、旧库照常打开。真实的 SQLite 与 agent 流程，只打桩模型；账号、名称、编号均为虚构。
import json
import sqlite3
import time
from pathlib import Path

import pytest

from app import config
from app.services import auth_store, register_store, run_log
from tests.test_my_cases import DEFENDANT, _client
from tests.test_register import (
    NO,
    OTHER_NO,
    _act,
    _add,
    _case,
    _entries,
    _import,
    _purge,
    launched,  # noqa: F401 — 自动生效：登记表 30 天前上线，jia 的姓名是「虚构甲律师」
)
from tests.test_register_assignee import JIA, _edit, _mine, _rows


def _receive(entry_id: str, user: str | None = "jia", status: int = 204) -> str:
    res = _client(user).post(f"/api/my-entries/{entry_id}/receipt")
    assert res.status_code == status, res.text
    return res.json()["detail"] if res.content else ""


def _only() -> dict:
    [e] = _entries()
    return e


def _history(entry: dict) -> list[tuple]:
    return [(a["before"], a["assignee"], a["by"]) for a in entry["assignments"]]


# ── 确认收到 ───────────────────────────────────────────────────────────────────


def test_admin_sees_who_has_not_confirmed_and_when_they_do():
    _add(assignee="jia", days_ago=4)
    _add(OTHER_NO)  # 没指派，没有人要确认
    entry, unassigned = sorted(_entries(), key=lambda e: e["contract_no"])
    assert entry["awaiting_receipt"] is True and entry["acknowledged_at"] is None
    assert unassigned["awaiting_receipt"] is False
    assert _mine()[0]["awaiting_receipt"] is True

    _receive(entry["id"])
    after = next(e for e in _entries() if e["id"] == entry["id"])
    assert after["awaiting_receipt"] is False and after["acknowledged_at"] == pytest.approx(time.time(), abs=60)
    # 除了确认本身，什么都没变：状态、标红、版本、最后修改人都一样
    assert after == entry | {"awaiting_receipt": False, "acknowledged_at": after["acknowledged_at"]}
    assert after["status"] == "not_started" and after["overdue"] is True
    assert _mine()[0]["awaiting_receipt"] is False


def test_confirming_twice_keeps_the_first_time():
    _add(assignee="jia")
    _receive(_only()["id"])
    first = _only()["acknowledged_at"]
    _receive(_only()["id"])
    assert _only()["acknowledged_at"] == first


def test_admin_can_still_save_what_was_open_when_the_lawyer_confirmed():
    _add(assignee="jia")
    opened = _only()
    _receive(opened["id"])
    _edit(opened, note="虚构新备注", assignee="jia")
    assert _only()["note"] == "虚构新备注" and _only()["acknowledged_at"] is not None


def test_only_the_assigned_lawyer_can_confirm(monkeypatch):
    _add(assignee="jia")
    _add(OTHER_NO)
    before = _entries()
    for e in before:
        for user in ("yi", "boss"):  # 管理员也不能代点
            detail = _receive(e["id"], user, status=404)
            # 别人的登记与不存在的，说法一样
            assert detail == _receive("nothing", user, status=404) and "已不在您名下" in detail
        _receive(e["id"], None, status=401)
    assert _entries() == before
    monkeypatch.setattr(config, "AUTH_ENABLED", False)  # 本地未开启登录：没指派的不能算成自己的
    for e in before:
        _receive(e["id"], None, status=404)


def test_reassigned_while_the_page_was_open():
    _add(assignee="jia")
    opened = _only()
    _edit(opened, assignee="yi")
    assert "已改派" in _receive(opened["id"], status=404)
    assert _only()["awaiting_receipt"] is True and _only()["acknowledged_at"] is None


def test_every_new_assignment_needs_its_own_confirmation():
    _add(assignee="jia")
    _receive(_only()["id"])
    _edit(_only(), note="虚构新备注")  # 没改派：确认保留
    _edit(_only(), defendant="虚构改名有限公司", assignee="jia")
    assert _only()["awaiting_receipt"] is False

    _edit(_only(), assignee="yi")
    assert _only()["awaiting_receipt"] is True
    _receive(_only()["id"], "yi")
    _edit(_only(), assignee="jia")  # 改回原来的律师
    assert _only()["awaiting_receipt"] is True and _only()["acknowledged_at"] is None
    assert _mine()[0]["awaiting_receipt"] is True
    _receive(_only()["id"])
    _edit(_only(), assignee=None)
    _edit(_only(), assignee="jia")  # 取消后再指派同一位
    assert _only()["awaiting_receipt"] is True


def test_only_entries_not_started_ask_for_confirmation(model):
    _add(assignee="jia")
    for generate in (False, True):
        _case(model, generate=generate)
        assert _only()["awaiting_receipt"] is _mine()[0]["awaiting_receipt"] is False


def test_marked_entries_do_not_ask_until_the_mark_is_undone():
    _add(assignee="jia")
    for mark in ("external", "ignored"):
        _act(_only(), "mark", mark=mark)
        assert _only()["awaiting_receipt"] is _mine()[0]["awaiting_receipt"] is False
    _act(_only(), "mark", mark=None)
    assert _only()["awaiting_receipt"] is True


@pytest.mark.parametrize("confirmed", [False, True])
def test_entry_to_be_checked_asks_only_after_the_check(model, confirmed):
    _add(assignee="jia")
    if confirmed:
        _receive(_only()["id"])
    _case(model, OTHER_NO, user="yi", generate=True)  # 只有被告相同，要管理员核对
    entry = _only()
    assert entry["status"] == "check"
    assert entry["awaiting_receipt"] is _mine()[0]["awaiting_receipt"] is False
    _act(entry, "dismiss", case_ref=entry["candidates"][0]["ref"])
    assert _only()["status"] == "not_started"
    assert _only()["awaiting_receipt"] is not confirmed


def test_deactivated_lawyer_is_not_waited_for():
    """停用的账号点不了「已收到」：要改派，不算还没确认。"""
    _add(assignee="jia")
    auth_store.set_active("jia", False)
    assert _only()["awaiting_receipt"] is False


# ── 指派记录 ───────────────────────────────────────────────────────────────────


def test_history_tells_who_was_assigned_by_whom_and_when():
    _add(assignee="jia")
    _edit(_only(), note="虚构新备注")  # 没换人，不记
    _edit(_only(), assignee="yi")
    _edit(_only(), assignee=None)
    assert _history(_only()) == [(None, JIA, "boss"), (JIA, "yi", "boss"), ("yi", None, "boss")]
    times = [a["at"] for a in _only()["assignments"]]
    assert times == sorted(times) and times[0] == pytest.approx(time.time(), abs=60)


def test_history_includes_changes_made_by_import():
    _add(assignee="jia")
    [row] = _rows("yi")
    [target] = row["targets"]
    _import([{k: target[k] for k in ("values", "entry_id", "version")}])
    [_, new] = _rows(None, JIA)
    _import([{"values": new["values"]}])
    histories = {e["contract_no"]: _history(e) for e in _entries()}
    assert histories == {NO: [(None, JIA, "boss"), (JIA, "yi", "boss")], OTHER_NO: [(None, JIA, "boss")]}


def test_lawyer_never_sees_the_history():
    _add(assignee="yi")
    _edit(_only(), assignee="jia")
    text = json.dumps(_client().get("/api/my-entries").json(), ensure_ascii=False)
    assert "assignments" not in text and '"yi"' not in text and "boss" not in text


@pytest.mark.parametrize("older_code", [False, True])
def test_deleted_with_the_entry(older_code):
    """回滚到旧代码后删除的也不留下（数据存放说明写了「随登记一起删除」）；别的登记的不受影响。"""
    _add(OTHER_NO, assignee="yi")
    _receive(_only()["id"], "yi")
    _add(assignee="jia")
    entry = next(e for e in _entries() if e["contract_no"] == NO)
    _receive(entry["id"])
    if older_code:
        with sqlite3.connect(config.REGISTER_DB_PATH) as con:
            con.execute("DELETE FROM entries WHERE id = ?", (entry["id"],))
    else:
        _act(entry, "delete")
    with sqlite3.connect(config.REGISTER_DB_PATH) as con:
        for table in ("receipts", "assignments"):
            assert con.execute(f"SELECT entry_id FROM {table}").fetchall() == [(_only()["id"],)]


# ── 旧库与日志 ─────────────────────────────────────────────────────────────────


def test_register_from_before_this_feature():
    _add(assignee="jia", note="虚构备注")
    _add(OTHER_NO)
    before = _entries()
    with sqlite3.connect(config.REGISTER_DB_PATH) as con:
        con.executescript(
            "DROP TRIGGER reassigned; DROP TRIGGER entry_deleted; DROP TABLE receipts; DROP TABLE assignments"
        )
    after = _entries()
    assert after == [e | {"assignments": []} for e in before]
    entry = next(e for e in after if e["contract_no"] == NO)
    assert entry["awaiting_receipt"] is True  # 上线前指派的也要点一次，不替律师补记
    _edit(entry, assignee="yi")  # 上线后第一次改派，记得下原来是谁
    assert _history(next(e for e in _entries() if e["contract_no"] == NO)) == [(JIA, "yi", "boss")]


def test_confirmation_is_not_passed_on_when_older_code_reassigns():
    """回滚到不认识 receipts 的旧代码后改派：前一位的确认不能算成后一位的。"""
    _add(assignee="jia")
    _receive(_only()["id"])
    with sqlite3.connect(config.REGISTER_DB_PATH) as con:
        con.execute("UPDATE entries SET assignee = 'yi'")
    assert _only()["awaiting_receipt"] is True
    _receive(_only()["id"], "yi")
    assert _only()["awaiting_receipt"] is False


def test_older_code_reassigning_back_still_voids_the_confirmation():
    """旧代码期间甲→乙→甲：甲以前的确认也作废；只改别的内容的保留。"""
    _add(assignee="jia")
    _receive(_only()["id"])
    with sqlite3.connect(config.REGISTER_DB_PATH) as con:
        con.execute("UPDATE entries SET note = '虚构新备注', assignee = 'jia'")
    assert _only()["awaiting_receipt"] is False
    with sqlite3.connect(config.REGISTER_DB_PATH) as con:
        con.execute("UPDATE entries SET assignee = 'yi'")
        con.execute("UPDATE entries SET assignee = 'jia'")
    assert _only()["awaiting_receipt"] is True and _only()["acknowledged_at"] is None


def test_log_never_holds_what_was_confirmed():
    _add(assignee="jia")
    _receive(_only()["id"])
    _purge()
    log = Path(run_log.RUN_LOG_PATH).read_text(encoding="utf-8")
    for text in (NO, DEFENDANT, JIA):
        assert text not in log


def test_confirming_does_not_change_which_case_counts():
    _add(assignee="jia")
    before = register_store.load_view()
    _receive(_only()["id"])
    after = register_store.load_view()
    assert (after.assigned, after.unmatched, after.held) == (before.assigned, before.unmatched, before.held)
