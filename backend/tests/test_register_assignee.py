# 指派律师（#413）经 HTTP 接口测：律师只看到指派给自己的登记和律所同意的几项、管理员指派与改派、导入时认人、
# 旧库升级。真实的 SQLite 与 agent 流程，只打桩模型；账号、名称、编号均为虚构。
import io
import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app import config
from app.main import app
from app.services import auth_store, register_store, run_log
from tests.test_my_cases import DEFENDANT, SITE, _client
from tests.test_register import (
    NO,
    OTHER_NO,
    _act,
    _add,
    _boss,
    _case,
    _day,
    _entries,
    _import,
    _preview,
    _purge,
    _register,
    _xlsx,
    launched,  # noqa: F401 — 自动生效：登记表 30 天前上线，jia 的姓名是「虚构甲律师」
)

JIA = "虚构甲律师"
HEADER = ("被告名称", "合同编号", "收到邮件日期", "指派律师")


def _mine(user: str = "jia") -> list[dict]:
    res = _client(user).get("/api/my-entries")
    assert res.status_code == 200, res.text
    return res.json()["entries"]


def _edit(entry: dict, status: int = 204, **change) -> dict | None:
    """照旧页面的样子编辑：不在 change 里写 assignee，请求里就没有这一项。"""
    body = {k: entry[k] for k in ("defendant", "contract_no", "received_on", "note", "version")} | change
    res = _boss().put(f"/api/register/entries/{entry['id']}", json=body)
    assert res.status_code == status, res.text
    return res.json() if res.content else None


def _put(entry: dict, status: int = 204) -> None:
    """entry 原样提交。按 JSON 转义写：不成对的代理字符编不成 UTF-8（故用 content= 而非 json=）。
    手动发裸体须自带 Content-Type：fastapi 0.132+ 起无此头的 JSON 体一律 422（真实前端请求都带）。"""
    res = _boss().put(
        f"/api/register/entries/{entry['id']}",
        content=json.dumps(entry),
        headers={"Content-Type": "application/json"},
    )
    assert res.status_code == status, res.text


def _assigned() -> str | None:
    [e] = _entries()
    return e["assignee"] and e["assignee"]["username"]


def _namesake() -> None:
    """另一位同名的律师。"""
    auth_store.set_profile("yi", JIA, "")


# ── 律师看到什么 ───────────────────────────────────────────────────────────────


def test_only_the_assigned_lawyer_sees_the_entry():
    _add(assignee="jia")
    _add(OTHER_NO)  # 没指派
    assert [e["contract_no"] for e in _mine()] == [NO]
    assert _mine("yi") == _mine("boss") == []

    entry = next(e for e in _entries() if e["contract_no"] == NO)
    assert entry["assignee"] == {"username": "jia", "name": JIA, "active": True}
    _edit(entry, assignee="yi")
    assert _mine() == [] and [e["contract_no"] for e in _mine("yi")] == [NO]


def test_nothing_is_shown_without_an_account(monkeypatch):
    _add()
    assert _client(None).get("/api/my-entries").status_code == 401
    monkeypatch.setattr(config, "AUTH_ENABLED", False)
    res = TestClient(app).get("/api/my-entries")
    assert res.status_code == 200 and res.json()["entries"] == []


def test_lawyer_sees_the_same_status_as_the_admin(model):
    _add(assignee="jia", days_ago=4)
    keys = ("status", "started_at", "generated_at", "overdue")
    for status, generate in (("not_started", None), ("in_progress", False), ("generated", True)):
        if generate is not None:
            _case(model, generate=generate)
        [mine], [entry] = _mine(), _entries()
        assert mine["status"] == status and mine["overdue"] is (status == "not_started")
        assert {k: mine[k] for k in keys} == {k: entry[k] for k in keys}
        assert mine["by_other"] is False


def test_lawyer_learns_that_someone_else_did_it_but_not_who(model):
    _add(assignee="jia", note="虚构备注子丑")
    case = _case(model, user="yi", generate=True)
    body = _client().get("/api/my-entries").json()
    assert set(body) == {"today", "synced", "entries"}
    [mine] = body["entries"]
    assert set(mine) == {
        "id", "defendant", "contract_no", "received_on", "status", "started_at", "generated_at", "overdue",
        "by_other", "awaiting_receipt",
    }
    assert mine["by_other"] is True and mine["status"] == "generated"
    text = json.dumps(body, ensure_ascii=False)
    for secret in ("虚构备注", SITE, case["run_id"], '"yi"', "boss"):
        assert secret not in text


def test_case_to_be_checked_is_not_described_to_the_lawyer(model):
    _add(OTHER_NO, assignee="jia")
    _case(model, user="yi", generate=True)  # 只有被告相同
    [entry] = _entries()
    assert entry["status"] == "check" and entry["candidates"]
    [mine] = _mine()
    assert mine["status"] == "check"
    assert (mine["started_at"], mine["generated_at"], mine["by_other"]) == (None, None, False)


def test_assignment_never_decides_which_case_counts(model):
    _add(assignee="yi")
    _case(model, generate=True)
    [entry] = _entries()
    assert (entry["status"], entry["lawyer"]) == ("generated", JIA)


def test_assigned_lawyer_still_cannot_use_the_register():
    _add(assignee="jia")
    [e] = _entries()
    assert _client().get("/api/register").status_code == 403
    res = _client().post(f"/api/register/entries/{e['id']}/mark", json={"version": 1, "mark": "ignored"})
    assert res.status_code == 403 and _entries() == [e]


def test_log_never_holds_who_is_assigned_what():
    _add(assignee="jia")
    _mine()
    _purge()
    log = Path(run_log.RUN_LOG_PATH).read_text(encoding="utf-8")
    assert "purge_register" in log
    for text in (NO, DEFENDANT, JIA):
        assert text not in log


# ── 指派、改派、停用 ────────────────────────────────────────────────────────────


def test_edit_keeps_the_lawyer_unless_told_otherwise():
    _add(assignee="jia")
    _edit(_entries()[0], note="虚构新备注")  # 部署时还开着的旧页面不带这一项
    assert _assigned() == "jia" and _entries()[0]["note"] == "虚构新备注"
    _edit(_entries()[0], assignee=None)
    assert _assigned() is None and _mine() == []


def test_old_page_can_submit_the_whole_entry_it_read():
    """指派律师功能上线前打开的页面，把读到的登记整条提交，指派律师是一个对象。"""
    _add(assignee="jia")
    _add(OTHER_NO)
    for note in ("虚构新备注", "虚构又一备注"):
        before = _entries()
        for e in before:
            _put(e | {"note": note, "allow_duplicate": False})
        after = _entries()
        assert [e["note"] for e in after] == [note] * 2
        assert [e["assignee"] for e in after] == [e["assignee"] for e in before]
        auth_store.set_active("jia", False)  # 第二遍：现任账号已停用
    assert {e["contract_no"]: e["assignee"] and e["assignee"]["active"] for e in after} == {
        NO: False, OTHER_NO: None,
    }


def test_account_inside_an_object_is_still_checked():
    _add(assignee="jia")
    [e] = _entries()
    for username in (None, "", " ", "\u200b", "\ud800", 1, "x" * 101):
        _put(e | {"assignee": {"username": username}}, status=422)
    _put(e | {"assignee": {"name": JIA}}, status=422)
    _put(e | {"assignee": {"username": "nobody"}}, status=400)
    assert _entries() == [e]
    _put(e | {"assignee": {"username": "y\u200bi\ud800"}})
    assert _assigned() == "yi"


def test_only_active_accounts_can_be_assigned():
    for name in ("nobody", "\ud800x"):
        res = _boss().post(
            "/api/register/entries",
            content=json.dumps(
                {"defendant": DEFENDANT, "contract_no": NO, "received_on": _day(), "assignee": name}
            ),
            headers={"Content-Type": "application/json"},
        )
        assert res.status_code == 400 and "请重新选择" in res.json()["detail"]
    auth_store.set_active("yi", False)
    assert "已停用" in _add(status=400, assignee="yi")["detail"]
    _import(
        [{"values": {"defendant": DEFENDANT, "contract_no": NO, "received_on": _day(), "assignee": "yi"}}],
        status=400,
    )
    assert _entries() == []
    assert [x["username"] for x in _register()["lawyers"]] == ["boss", "jia"]


def test_deactivated_lawyer_stays_until_reassigned():
    _add(assignee="jia")
    auth_store.set_active("jia", False)
    [e] = _entries()
    assert e["assignee"] == {"username": "jia", "name": JIA, "active": False}
    _edit(e, assignee="jia", note="虚构新备注")
    assert _assigned() == "jia"
    _edit(_entries()[0], assignee="yi")
    assert "已停用" in _edit(_entries()[0], status=400, assignee="jia")["detail"]


def test_who_handled_it_is_told_apart_from_a_namesake(model):
    """指派的本人办理时，两处名字相同；同名的另一位办理时不同。管理员的页面和导出都靠名字分辨是不是同一人。"""
    _namesake()
    _add(assignee="jia")
    _case(model, generate=True)
    [entry] = _entries()
    assert entry["lawyer"] == entry["assignee"]["name"] == f"{JIA}（jia）"

    _edit(entry, assignee="yi")
    [entry] = _entries()
    assert (entry["lawyer"], entry["assignee"]["name"]) == (f"{JIA}（jia）", f"{JIA}（yi）")


def test_cases_to_check_or_register_name_the_namesake(model):
    _namesake()
    _add(OTHER_NO)
    _case(model, user="yi", generate=True)  # 只有被告相同，要核对
    _case(model, "AH9000003", defendant_name="虚构另一家有限公司", generate=True)
    register = _register()
    [candidate] = register["entries"][0]["candidates"]
    assert candidate["lawyer"] == f"{JIA}（yi）"
    assert {c["contract_no"]: c["lawyer"] for c in register["unregistered"]}["AH9000003"] == f"{JIA}（jia）"


def test_lawyers_with_the_same_name_are_told_apart():
    _namesake()
    _add(assignee="yi")
    assert _entries()[0]["assignee"]["name"] == f"{JIA}（yi）"
    names = {x["username"]: x["name"] for x in _register()["lawyers"]}
    assert names == {"boss": "boss", "jia": f"{JIA}（jia）", "yi": f"{JIA}（yi）"}


# ── 导入导出 ───────────────────────────────────────────────────────────────────


def _rows(*lawyers: str | None, header=HEADER) -> list[dict]:
    """几行只有编号与指派律师不同的表格，编号依次为 AH9000001、AH9000002……"""
    rows = [[DEFENDANT, f"AH900000{n}", _day(), who] for n, who in enumerate(lawyers, start=1)]
    return _preview(_xlsx(rows, header=header))["rows"]


def test_import_recognises_the_lawyer_and_never_guesses():
    rows = _rows("虚构甲 律师", "yi", "虚构丙律师", None)
    assert [r["kind"] for r in rows] == ["add"] * 4
    assert [r["values"]["assignee"] for r in rows] == ["jia", "yi", None, None]
    assert [r["assignee_text"] for r in rows] == [None, None, "虚构丙律师", None]

    _namesake()
    rows = _rows(JIA, f"{JIA}(yi)")
    assert [(r["values"]["assignee"], r["assignee_text"]) for r in rows] == [(None, JIA), ("yi", None)]

    auth_store.set_active("yi", False)  # 停用的也算同名：只写姓名时，指的可能是停用的那位
    rows = _rows(JIA, f"{JIA}（yi）", f"{JIA}（jia）")
    assert [(r["values"]["assignee"], r["assignee_text"]) for r in rows] == [
        (None, JIA), (None, f"{JIA}（yi）"), ("jia", None),
    ]


@pytest.mark.parametrize("label", ["承办律师", "分配律师"])
def test_import_knows_other_names_for_the_column(label):
    [row] = _rows(JIA, header=(*HEADER[:3], label))
    assert row["values"]["assignee"] == "jia"


def test_import_never_takes_the_former_lawyer():
    base = HEADER[:3]
    for former in ("原承办律师", "原指派律师", "原分配律师", "前承办律师", "变更前承办律师", "承办律师（原）"):
        content = _xlsx([[DEFENDANT, NO, _day(), JIA, "yi"]], header=(*base, former, "现承办律师"))
        [row] = _preview(content)["rows"]
        assert (row["values"]["assignee"], row["assignee_text"]) == ("yi", None)
        for who in (JIA, "虚构丙律师"):  # 只有这一列：不指派，也不问
            [row] = _rows(who, header=(*base, former))
            assert (row["values"]["assignee"], row["assignee_text"]) == (None, None)
    for current in ("原告承办律师", "当前承办律师", "目前承办律师", "变更后承办律师"):
        [row] = _rows(JIA, header=(*base, current))
        assert row["values"]["assignee"] == "jia"


def test_import_ignores_who_actually_handled_the_case():
    [row] = _rows(JIA, header=(*HEADER[:3], "经办律师"))
    assert (row["values"]["assignee"], row["assignee_text"]) == (None, None)


def test_import_only_fills_in_the_lawyer():
    _add(assignee="jia")
    assert [r["kind"] for r in _rows(None)] == ["same"]  # 留空不取消指派
    assert [r["kind"] for r in _rows(JIA)] == ["same"]
    [row] = _rows("yi")
    [target] = row["targets"]
    assert row["kind"] == "update"
    assert target["changes"] == [{"label": "指派律师", "old": JIA, "new": "yi"}]
    _import([{k: target[k] for k in ("values", "entry_id", "version")}])
    assert _assigned() == "yi"


def test_unknown_lawyer_is_a_question_even_when_nothing_else_changed():
    _add(assignee="jia")
    [row] = _rows("虚构丙律师")
    [target] = row["targets"]
    assert (row["kind"], row["assignee_text"], target["changes"]) == ("update", "虚构丙律师", [])
    assert target["values"]["assignee"] == "jia"


def test_current_lawyer_is_no_change_even_when_deactivated_or_not_unique():
    _add(assignee="jia")
    _namesake()
    assert [r["kind"] for r in _rows(JIA)] == ["same"]
    auth_store.set_active("jia", False)
    assert [r["kind"] for r in _rows(f"{JIA}（jia）")] == ["same"]


def test_new_account_with_the_name_of_a_deactivated_one():
    """旧账号停用、同名新账号启用：现任是哪一位都认得出，导出的再导入都算没改。"""
    _add(assignee="jia")
    _add(OTHER_NO, assignee="yi")
    _namesake()
    auth_store.set_active("jia", False)
    content = _boss().post("/api/register/export", json={"ids": [e["id"] for e in _entries()]}).content
    assert [r["kind"] for r in _preview(content)["rows"]] == ["same"] * 2
    # _rows 的前两行就是这两条登记，第三行没登记过
    rows = _rows(JIA, JIA, f"{JIA}（yi）")
    assert [r["kind"] for r in rows] == ["same", "same", "add"]
    assert (rows[2]["values"]["assignee"], rows[2]["assignee_text"]) == ("yi", None)


def test_import_with_two_entries_the_same_day_asks_which():
    _add(note="虚构甲", assignee="jia")
    _add(note="虚构乙", allow_duplicate=True)
    [row] = _rows("虚构丙律师")
    assert (row["kind"], row["assignee_text"], row["can_add"]) == ("choose", "虚构丙律师", False)
    assert {t["values"]["note"]: t["values"]["assignee"] for t in row["targets"]} == {
        "虚构甲": "jia", "虚构乙": None,
    }


def test_rows_differing_only_in_an_unknown_lawyer_are_not_merged():
    rows = [[DEFENDANT, NO, _day(), who] for who in ("虚构丙律师", "虚构丁律师", "虚构丙律师")]
    preview = _preview(_xlsx(rows, header=HEADER))["rows"]
    assert [r["kind"] for r in preview] == ["add", "error"]


def test_old_page_import_keeps_the_lawyer():
    _add(assignee="jia")
    [e] = _entries()
    values = {"defendant": DEFENDANT, "contract_no": NO, "received_on": _day(), "note": "虚构新备注"}
    _import([{"values": values, "entry_id": e["id"], "version": e["version"]}])
    assert _assigned() == "jia" and _entries()[0]["note"] == "虚构新备注"


def test_exported_lawyers_can_be_imported_again():
    _namesake()
    _add(assignee="jia")
    _add(OTHER_NO, assignee="yi")
    _add("AH9000003")
    entries = _entries()
    content = _boss().post("/api/register/export", json={"ids": [e["id"] for e in entries]}).content
    rows = list(load_workbook(io.BytesIO(content)).active.iter_rows(values_only=True))
    who = {r[1]: r[rows[0].index("指派律师")] for r in rows[1:]}
    assert who == {NO: f"{JIA}（jia）", OTHER_NO: f"{JIA}（yi）", "AH9000003": None}
    assert {r["kind"] for r in _preview(content)["rows"]} == {"same"}

    for e in entries:
        _act(e, "delete")
    _import([{"values": r["values"]} for r in _preview(content)["rows"]])
    assert {e["contract_no"]: e["assignee"] and e["assignee"]["username"] for e in _entries()} == {
        NO: "jia", OTHER_NO: "yi", "AH9000003": None,
    }


def test_exported_handler_is_told_apart_from_a_namesake(model):
    _namesake()
    _add(assignee="yi")
    _case(model, generate=True)
    content = _boss().post("/api/register/export", json={"ids": [_entries()[0]["id"]]}).content
    head, row = load_workbook(io.BytesIO(content)).active.iter_rows(values_only=True)
    who = dict(zip(head, row))
    assert (who["指派律师"], who["经办律师"]) == (f"{JIA}（yi）", f"{JIA}（jia）")
    assert [r["kind"] for r in _preview(content)["rows"]] == ["same"]


# ── 旧库升级 ───────────────────────────────────────────────────────────────────


def test_register_from_before_this_feature_keeps_everything(model):
    _add(note="虚构备注")
    _case(model, generate=True)
    _add(OTHER_NO)
    _act(next(e for e in _entries() if e["contract_no"] == OTHER_NO), "mark", mark="external")
    _add("AH9000003")
    _case(model, "AH9000004", generate=True)
    [extra] = _register()["unregistered"]
    _act(next(e for e in _entries() if e["contract_no"] == "AH9000003"), "link", case_ref=extra["ref"])
    before = _entries()
    with sqlite3.connect(config.REGISTER_DB_PATH) as con:
        con.executescript("DROP TRIGGER reassigned; ALTER TABLE entries DROP COLUMN assignee")  # 那时也没有触发器

    assert _entries() == before and all(e["assignee"] is None for e in before)
    _edit(next(e for e in _entries() if e["contract_no"] == NO), assignee="jia")
    assert [e["contract_no"] for e in _mine()] == [NO]

    # 回滚到旧代码：按原来的列名照常新增
    with sqlite3.connect(config.REGISTER_DB_PATH) as con:
        con.execute(
            "INSERT INTO entries (id, defendant, contract_no, received_on, note, mark, marked_at, created_at, "
            "updated_at, updated_by, version) VALUES ('旧', '虚构', 'AH9000009', ?, '', NULL, NULL, 0, 0, NULL, 1)",
            (date.today().isoformat(),),
        )
    assert register_store.load_view().entries and len(_entries()) == len(before) + 1
