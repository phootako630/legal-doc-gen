# 起诉登记表（#392）经 HTTP 接口测：状态跟着案件走、对上规则、权限与不外泄的内容、人工对应、标记、导入导出、
# 保留期、登记库出错不影响律师。真实的 SQLite 与 agent 流程，只打桩模型；账号、名称、编号均为虚构。
import asyncio
import io
import json
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from app import config
from app.agent import checkpoint, runner
from app.services import auth_store, register_excel, register_store, run_log
from app.services.register_match import CN_TZ
from tests.test_my_cases import (
    DEFENDANT,
    SITE,
    _age,
    _analyze,
    _client,
    _conflict,
    _fields,
    _generate,
    _save,
)

NO = "AH9000001"
OTHER_NO = "AH9000002"


@pytest.fixture(autouse=True)
def launched(accounts):
    """登记表 30 天前上线：之后开始的案件都计入。"""
    register_store.launched_at()
    _sql(config.REGISTER_DB_PATH, "UPDATE launched SET at = ?", time.time() - 30 * 86400)
    auth_store.set_profile("jia", "虚构甲律师", "")


def _day(days_ago: int = 0) -> str:
    return (datetime.now(CN_TZ).date() - timedelta(days=days_ago)).isoformat()


def _boss() -> TestClient:
    return _client("boss")


def _add(contract_no: str = NO, days_ago: int = 0, status: int = 204, **extra) -> dict | None:
    body = {"defendant": DEFENDANT, "contract_no": contract_no, "received_on": _day(days_ago)} | extra
    res = _boss().post("/api/register/entries", json=body)
    assert res.status_code == status, res.text
    return res.json() if res.content else None


def _register() -> dict:
    res = _boss().get("/api/register")
    assert res.status_code == 200, res.text
    return res.json()


def _entries() -> list[dict]:
    return _register()["entries"]


def _act(entry: dict, action: str, status: int = 204, **body):
    res = _boss().post(
        f"/api/register/entries/{entry['id']}/{action}", json={"version": entry["version"]} | body
    )
    assert res.status_code == status, res.text
    return res


def _case(model, no: str | None = NO, user: str = "jia", generate: bool = False, **extra) -> dict:
    c = _client(user)
    case = _analyze(c, model, _fields(contract_no=no, **extra))
    if generate:
        assert _generate(c, case, version=0).status_code == 200
    return case


def _sql(path: str, sql: str, *args) -> None:
    with sqlite3.connect(path) as con:
        con.execute(sql, args)


def _purge() -> None:
    asyncio.run(runner.purge_expired_cases())


# ── 状态跟着案件走 ─────────────────────────────────────────────────────────────


def test_entry_follows_the_case_without_extra_steps(model):
    _add()
    [e] = _entries()
    assert (e["status"], e["lawyer"], e["started_at"], e["generated_at"]) == ("not_started", None, None, None)
    assert e["updated_by"] == "boss"

    c = _client()
    case = _analyze(c, model, _fields(contract_no=NO))
    [e] = _entries()
    assert (e["status"], e["lawyer"], e["project_site"]) == ("in_progress", "虚构甲律师", SITE)
    assert e["started_at"] and e["generated_at"] is None

    assert _generate(c, case, version=0).status_code == 200
    [e] = _entries()
    first = e["generated_at"]
    assert e["status"] == "generated" and first

    # 再次生成：生成时间仍是第一次的；中间没打开过登记表也一样
    assert _save(c, case["run_id"], 0, {"project_site": "虚构新工地"}).status_code == 200
    assert _generate(c, case, version=1).status_code == 200
    [e] = _entries()
    assert (e["generated_at"], e["project_site"]) == (first, "虚构新工地")


def test_first_generation_time_survives_regeneration_before_any_look(model):
    c = _client()
    case = _case(model, generate=True)
    [run] = asyncio.run(checkpoint.all_runs())
    first = run.first_generated_at
    time.sleep(0.01)
    assert _generate(c, case, version=0).status_code == 200
    _add()  # 律师先做、管理员后登记
    [e] = _entries()
    assert (e["status"], e["generated_at"]) == ("generated", first)


def test_pending_and_failed_analysis_count_as_in_progress(model):
    _add()
    model.replies = [_conflict() | {"contract_no": {"value": NO, "src": "《审批表》"}}]
    assert _client().post("/api/analyze", json={"files": [{"filename": "虚构.pdf", "text": "虚构"}], "internet_allowed": True}).json()["status"] == "pending"
    assert _entries()[0]["status"] == "in_progress"


def test_status_outlives_the_case(model):
    _add(days_ago=9)
    _add(OTHER_NO, days_ago=9)
    done = _case(model, generate=True)
    unfinished = _case(model, OTHER_NO)
    for case in (done, unfinished):
        _age(case["run_id"], 8)
    _purge()
    assert asyncio.run(checkpoint.all_runs()) == []
    status = {e["contract_no"]: e for e in _entries()}
    assert status[NO]["status"] == "generated" and status[NO]["generated_at"]
    assert (status[OTHER_NO]["status"], status[OTHER_NO]["lawyer"]) == ("expired", "虚构甲律师")


def test_overdue_after_three_days_and_the_sidebar_count(model):
    _add(days_ago=3)
    _add(OTHER_NO, days_ago=4)
    overdue = {e["contract_no"]: e["overdue"] for e in _entries()}
    assert overdue == {NO: False, OTHER_NO: True}
    assert _boss().get("/api/register/summary").json() == {"overdue": 1}
    _case(model, OTHER_NO)
    assert _boss().get("/api/register/summary").json() == {"overdue": 0}


# ── 对上哪一行 ─────────────────────────────────────────────────────────────────


def test_number_matches_whatever_the_width_case_and_spaces(model):
    _add("ａｈ 9000001")
    _case(model)
    [e] = _entries()
    assert (e["status"], e["contract_no"]) == ("in_progress", "ａｈ 9000001")  # 登记的原文不改


def test_invisible_characters_in_the_case_number_do_not_matter(model):
    _add()
    _case(model, "AH90\u200b00001\ufeff")
    assert _entries()[0]["status"] == "in_progress"


def test_edited_number_moves_the_case(model):
    _add(defendant="虚构壬癸置业有限公司")
    _add(OTHER_NO, defendant="虚构壬癸置业有限公司")
    case = _case(model)
    assert {e["contract_no"]: e["status"] for e in _entries()} == {NO: "in_progress", OTHER_NO: "not_started"}
    assert _save(_client(), case["run_id"], 0, {"contract_no": OTHER_NO}).status_code == 200
    assert {e["contract_no"]: e["status"] for e in _entries()} == {NO: "not_started", OTHER_NO: "in_progress"}
    assert _save(_client(), case["run_id"], 1, {"contract_no": ""}).status_code == 200  # 清空也算改
    assert {e["status"] for e in _entries()} == {"not_started"}


def test_repeated_number_warns_and_new_case_takes_the_latest_unfinished(model):
    _add(days_ago=2)
    assert _add(status=409)["duplicate"] is True
    _add(allow_duplicate=True)
    _case(model, generate=True)
    status = {e["received_on"]: e["status"] for e in _entries()}
    assert status == {_day(0): "generated", _day(2): "not_started"}
    _case(model, generate=True)
    done = {e["received_on"]: e["generated_at"] for e in _entries()}
    assert all(done.values())
    _case(model)  # 都已完成后又做一次：算重做，两行都不变
    assert {e["received_on"]: e["generated_at"] for e in _entries()} == done


def test_case_older_than_the_request_needs_checking(model):
    """收到日期之前就开始的案件不自动算数：可能是上一次的，也可能是日期登错了。"""
    case = _case(model, generate=True)
    _age(case["run_id"], 2)
    _add()
    [e] = _entries()
    assert (e["status"], e["generated_at"], len(e["candidates"])) == ("check", None, 1)


def test_same_defendant_is_only_a_question_until_confirmed(model):
    _add()
    _case(model, OTHER_NO, generate=True)
    [e] = _entries()
    [c] = e["candidates"]
    assert (e["status"], e["generated_at"], c["contract_no"], c["lawyer"]) == (
        "check", None, OTHER_NO, "虚构甲律师",
    )
    _act(e, "link", case_ref=c["ref"])
    [e] = _entries()
    assert (e["status"], e["linked"]) == ("generated", True)
    # 人工对上的优先：后来登记了编号一致的，也不挪走
    _add(OTHER_NO)
    assert {x["contract_no"]: x["status"] for x in _entries()} == {NO: "generated", OTHER_NO: "not_started"}
    _act(e, "unlink")
    assert {x["contract_no"]: x["status"] for x in _entries()} == {NO: "not_started", OTHER_NO: "generated"}


def test_not_the_same_case_stops_the_question(model):
    _add()
    _case(model, OTHER_NO)
    [e] = _entries()
    _act(e, "dismiss", case_ref=e["candidates"][0]["ref"])
    [e] = _entries()
    assert (e["status"], e["candidates"]) == ("not_started", [])


def test_generated_but_unregistered_cases_are_listed_and_registered(model):
    _case(model, OTHER_NO)  # 没生成的不列
    _case(model, generate=True)
    reg = _register()
    [c] = reg["unregistered"]
    assert (reg["entries"], c["contract_no"], c["defendant"]) == ([], NO, DEFENDANT)
    # 按今天补登，或改了编号写法，都对到这个案件
    _add("虚构登记编号1", case_ref=c["ref"])
    reg = _register()
    assert ([e["status"] for e in reg["entries"]], reg["unregistered"]) == (["generated"], [])


# ── 权限与内容 ─────────────────────────────────────────────────────────────────


def test_lawyers_are_refused_everywhere(model, api_routes):
    _add()
    [e] = _entries()
    paths = {
        (method, path)
        for route, path in api_routes
        if path.startswith("/api/register")
        for method in route.methods
    }
    assert len(paths) == 13
    for method, path in paths:
        url = path.replace("{entry_id}", e["id"])
        assert _client().request(method, url, json={}).status_code == 403, path
        assert _client(None).request(method, url, json={}).status_code == 401, path
    assert _entries() == [e]


def test_admin_gets_the_agreed_items_and_nothing_else(model):
    _add()
    case = _case(model, generate=True)
    _case(model, OTHER_NO, defendant_name="虚构另一家有限公司", generate=True)
    register = _register()
    # 可以指派的账号名单本来就要给管理员看；其余地方只有姓名，几个账号同名时才带账号名
    assert {"username": "jia", "name": "虚构甲律师"} in register.pop("lawyers")
    text = json.dumps(register, ensure_ascii=False)
    assert set(_register()["unregistered"][0]) == {
        "ref", "contract_no", "defendant", "project_site", "lawyer", "started_at", "generated_at",
    }
    for secret in (case["run_id"], "894934", "638667", "256266", "审批表", '"jia"'):
        assert secret not in text
    assert _boss().get(f"/api/case/{case['run_id']}").status_code == 404
    ref = _register()["unregistered"][0]["ref"]
    assert _boss().get(f"/api/case/{ref}").status_code == 404


def test_cases_before_launch_or_without_account_are_left_out(model, monkeypatch):
    _case(model, generate=True)
    monkeypatch.setattr(config, "AUTH_ENABLED", False)
    case = _analyze(_client(None), model, _fields(contract_no=OTHER_NO))
    assert _generate(_client(None), case, version=0).status_code == 200
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    _sql(config.REGISTER_DB_PATH, "UPDATE launched SET at = ?", time.time())
    assert _register()["unregistered"] == []


def test_log_never_holds_register_content(model):
    note = "虚构备注子丑寅卯"
    _add(note=note)
    _case(model, generate=True)
    _entries()
    _purge()
    log = Path(run_log.RUN_LOG_PATH).read_text(encoding="utf-8")
    assert "purge_register" in log
    for text in (NO, DEFENDANT, SITE, note):
        assert text not in log


# ── 登记的增删改与标记 ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"defendant": " "}, "请填写被告名称"),
        ({"contract_no": "　"}, "请填写合同编号"),
        ({"received_on": _day(-2)}, "不能晚于今天"),
        ({"note": "字" * 1001}, "备注不能超过"),
    ],
)
def test_bad_input_is_refused_in_chinese(change, reason):
    assert reason in _add(status=400, **change)["detail"]
    assert _entries() == []


# ── 批量登记 ──────────────────────────────────────────────────────────────────


def _add_many(*items: dict, status: int = 204) -> dict | None:
    base = {"defendant": DEFENDANT, "contract_no": NO, "received_on": _day()}
    res = _boss().post("/api/register/entries/batch", json={"items": [base | i for i in items]})
    assert res.status_code == status, res.text
    return res.json() if res.content else None


def test_batch_adds_all_with_their_own_lawyer_and_day():
    _add_many({"assignee": "jia"}, {"contract_no": OTHER_NO, "received_on": _day(3)})
    got = {e["contract_no"]: (e["received_on"], (e["assignee"] or {}).get("username")) for e in _entries()}
    assert got == {NO: (_day(), "jia"), OTHER_NO: (_day(3), None)}
    [assigned] = [e for e in _entries() if e["contract_no"] == NO]
    assert [a["assignee"] for a in assigned["assignments"]] == ["虚构甲律师"]


@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        ({"defendant": " "}, "第 2 条：请填写被告名称"),
        ({"received_on": _day(-2)}, "第 2 条：收到邮件日期不能晚于今天"),
        ({"assignee": "nobody"}, "第 2 条：指派的律师账号已停用或不存在"),
    ],
)
def test_batch_saves_nothing_when_one_is_refused(bad, reason):
    assert reason in _add_many({}, {"contract_no": OTHER_NO} | bad, status=400)["detail"]
    assert _entries() == []


def test_batch_number_registered_before_or_twice_in_the_batch_needs_confirming():
    _add(days_ago=5)
    [seen] = [e["id"] for e in _entries()]
    # 收到日期不同也要问：可能是同一封邮件又登记了一遍
    body = _add_many({"contract_no": OTHER_NO}, {"contract_no": "ah 9000001"}, status=409)
    assert body["duplicate"] is True and body["detail"].startswith("第 2 条：") and _day(5) in body["detail"]
    body = _add_many({"contract_no": OTHER_NO}, {"contract_no": OTHER_NO}, status=409)
    assert body["detail"].startswith("第 2 条：")
    assert len(_entries()) == 1
    _add_many(
        {"confirmed_duplicates": [seen]},
        {"contract_no": OTHER_NO},
        {"contract_no": OTHER_NO, "confirmed_duplicates": []},
    )
    assert len(_entries()) == 4


def test_batch_confirmation_covers_only_the_entries_seen_then():
    _add(days_ago=5)
    [seen] = [e["id"] for e in _entries()]
    _add(days_ago=2, allow_duplicate=True)  # 确认之后，别人又登记了一条
    body = _add_many({"contract_no": OTHER_NO}, {"confirmed_duplicates": [seen]}, status=409)
    assert body["duplicate"] is True and body["detail"].startswith("第 2 条：")
    assert _day(2) in body["detail"] and _day(5) not in body["detail"]
    # 只确认过与同一批前面的重复：登记表里已有的仍要问
    body = _add_many({"confirmed_duplicates": []}, status=409)
    assert _day(2) in body["detail"] and _day(5) in body["detail"]
    assert len(_entries()) == 2


def test_batch_ignores_confirmed_entries_that_are_gone():
    _add(days_ago=5)
    [seen] = _entries()
    res = _boss().post(f"/api/register/entries/{seen['id']}/delete", json={"version": seen["version"]})
    assert res.status_code == 204
    _add_many({"confirmed_duplicates": [seen["id"], "nobody"]})
    assert len(_entries()) == 1


def test_batch_has_a_limit():
    _add_many(*[{"contract_no": f"AH91{n:05}"} for n in range(101)], status=422)
    _add_many(status=422)
    assert _entries() == []


# 垂直制表符、控制字符、零宽空格、不成对的代理字符：从网页、PDF 里粘贴时会带进来，人看不到
INVISIBLE = ["\x0b", "\x02", "\u200b", "\ud800"]


def _post_ascii(path: str, body: dict):
    """请求体按 JSON 转义写：不成对的代理字符编不成 UTF-8，浏览器也是这样发的。"""
    return _boss().post(path, content=json.dumps(body), headers={"Content-Type": "application/json"})


@pytest.mark.parametrize("ch", INVISIBLE)
def test_invisible_characters_are_dropped(ch):
    values = {
        "defendant": f"{ch}虚构{ch}丁置业有限公司",
        "contract_no": f"AH9{ch}000001",
        "received_on": _day(),
        "note": f"虚构第一行\n虚构{ch}　第二行{ch}",
    }
    clean = {
        "defendant": "虚构丁置业有限公司", "contract_no": NO, "received_on": _day(), "note": "虚构第一行\n虚构　第二行",
    }
    assert _post_ascii("/api/register/entries", values).status_code == 204
    [e] = _entries()
    assert {k: e[k] for k in clean} == clean
    res = _boss().post("/api/register/export", json={"ids": [e["id"]]})
    assert res.status_code == 200
    assert [r["kind"] for r in _preview(res.content)["rows"]] == ["same"]

    _act(e, "delete")
    res = _post_ascii("/api/register/import", {"items": [{"values": values}]})
    assert (res.status_code, res.json()) == (200, {"added": 1, "updated": 0})
    [e] = _entries()
    assert {k: e[k] for k in clean} == clean


def test_number_of_only_invisible_characters_is_missing():
    assert "请填写合同编号" in _add("\u200b\x02", status=400)["detail"]


def test_edit_and_delete_respect_other_admins():
    _add()
    [e] = _entries()
    values = {"defendant": "虚构改名有限公司", "contract_no": NO, "received_on": _day(1), "note": "虚构备注"}
    url = f"/api/register/entries/{e['id']}"
    assert _boss().put(url, json=values | {"version": e["version"]}).status_code == 204
    stale = _boss().put(url, json=values | {"version": e["version"]})
    assert stale.status_code == 409 and "duplicate" not in stale.json()
    _act(e, "delete", status=409)
    [now] = _entries()
    assert (now["defendant"], now["note"], now["received_on"]) == ("虚构改名有限公司", "虚构备注", _day(1))
    _act(now, "delete")
    assert _entries() == []
    _act(now, "mark", status=404, mark="ignored")


def test_mark_can_be_undone():
    _add(days_ago=5)
    [e] = _entries()
    _act(e, "mark", mark="external")
    [e] = _entries()
    assert (e["status"], e["overdue"]) == ("external", False)
    _act(e, "mark", mark=None)
    assert _entries()[0]["status"] == "not_started"


# ── 导入导出 ───────────────────────────────────────────────────────────────────


def _xlsx(rows: list[list], header=("被告名称", "合同编号", "收到邮件日期", "备注")) -> bytes:
    book = Workbook()
    book.active.append(["虚构律所起诉登记"])  # 表头上面有标题行
    book.active.append(list(header))
    for r in rows:
        book.active.append(r)
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue()


def _preview(content: bytes, status: int = 200) -> dict:
    res = _boss().post("/api/register/import/preview", files={"file": ("虚构.xlsx", content)})
    assert res.status_code == status, res.text
    return res.json()


def _import(items: list[dict], status: int = 200) -> dict:
    res = _boss().post("/api/register/import", json={"items": items})
    assert res.status_code == status, res.text
    return res.json()


def test_import_previews_then_adds_and_updates_but_never_deletes():
    _add(note="虚构原备注")
    _add("AH9000009")
    _act(next(e for e in _entries() if e["contract_no"] == "AH9000009"), "mark", mark="ignored")
    today = datetime.fromisoformat(_day())
    preview = _preview(
        _xlsx(
            [
                ["虚构改名有限公司", NO, today, None],
                [DEFENDANT, OTHER_NO, _day(1).replace("-", "/"), "虚构新备注"],
                [None, None, None, None],
                [DEFENDANT, "AH9000009", _day(), None],
                [DEFENDANT, NO, _day(3), None],
                [DEFENDANT, "", _day(), None],
                [DEFENDANT, "AH9000010", "上周三", None],
                ["虚构另写有限公司", OTHER_NO, _day(1), None],
            ]
        )
    )
    rows = {r["row"]: r for r in preview["rows"]}
    kinds = {n: r["kind"] for n, r in rows.items()}
    assert kinds == {3: "update", 4: "add", 6: "same", 7: "choose", 8: "error", 9: "error", 10: "error"}
    [target] = rows[3]["targets"]
    # 表格里备注留空不删掉原来的
    assert target["changes"] == [{"label": "被告名称", "old": DEFENDANT, "new": "虚构改名有限公司"}]
    assert "上周三" in rows[9]["message"] and "第 4 行" in rows[10]["message"]
    assert len(_entries()) == 2  # 预览不保存

    items = [{"values": rows[4]["values"]}, {k: target[k] for k in ("values", "entry_id", "version")}]
    assert _import(items) == {"added": 1, "updated": 1}
    after = {e["contract_no"]: e for e in _entries()}
    assert len(after) == 3 and after["AH9000009"]["status"] == "ignored"
    assert (after[NO]["defendant"], after[NO]["note"]) == ("虚构改名有限公司", "虚构原备注")
    # 预览后被别人改过、加过：整批不保存
    _import([{"values": rows[7]["values"]}, items[1]], status=409)
    _import([items[0]], status=409)
    assert len(_entries()) == 3


def test_import_drops_invisible_characters_in_cells():
    # xlsx 里控制字符写成 _x000B_ 这样的转义，读出来是控制字符
    rows = [["虚构丁_x000B_置业有限公司", "AH90\u200b00001", _day(), "虚构_x0002_备注"]]
    [row] = _preview(_xlsx(rows))["rows"]
    assert row["kind"] == "add"
    _import([{"values": row["values"]}])
    [e] = _entries()
    assert (e["defendant"], e["contract_no"], e["note"]) == ("虚构丁置业有限公司", NO, "虚构备注")


def test_import_accepts_exported_rows_registered_twice_the_same_day():
    """同一编号同一天登记过两条（管理员选过「仍然保存」）：原样导回都是「相同」，不算表格里重复。"""
    _add(note="虚构甲")
    _add(note="虚构乙", allow_duplicate=True)
    ids = [e["id"] for e in _entries()]
    exported = _boss().post("/api/register/export", json={"ids": ids}).content
    assert [r["kind"] for r in _preview(exported)["rows"]] == ["same", "same"]


def _import_same_day(*notes: str) -> list[dict]:
    """导入同一编号同一天的几行，只有备注不同。"""
    return _preview(_xlsx([[DEFENDANT, NO, _day(), note] for note in notes]))["rows"]


def _target_notes(row: dict) -> set[str]:
    by_id = {e["id"]: e["note"] for e in _entries()}
    return {by_id[t["entry_id"]] for t in row["targets"]}


@pytest.mark.parametrize("notes", [("虚构甲", "虚构乙"), ("虚构甲", ""), ("", "虚构甲")])
def test_import_asks_which_to_update_when_registered_twice_the_same_day(notes):
    """同一天登记过两条，导出后改了一行：不替管理员猜是哪一条，登记先后、备注空着都一样。"""
    for note in notes:
        _add(note=note, allow_duplicate=True)
    other = next(n for n in notes if n != "虚构甲")
    for table in (("虚构甲，已催", other), (other, "虚构甲，已催")):
        rows = {r["values"]["note"]: r for r in _import_same_day(*table)}
        assert (rows[other]["kind"], rows["虚构甲，已催"]["kind"]) == ("same", "choose")
        assert _target_notes(rows["虚构甲，已催"]) == set(notes)


def test_import_keeps_both_rows_changed_to_the_same_content():
    """两条都改成一样的内容（被告名称都登错了）：两行都列出来，不当成表格里重复。"""
    _add(note="虚构甲")
    _add(note="虚构乙", allow_duplicate=True)
    assert [r["kind"] for r in _import_same_day("虚构丙", "虚构丙")] == ["choose", "choose"]


def test_import_asks_which_to_update_when_several_same_day_rows_changed():
    _add(note="虚构甲")
    _add(note="虚构乙", allow_duplicate=True)
    _add(note="虚构另一天", days_ago=1, allow_duplicate=True)
    rows = _import_same_day("虚构丙", "虚构丁")
    assert [(r["kind"], r["can_add"]) for r in rows] == [("choose", False)] * 2
    # 收到日期不同的仍可选
    assert [_target_notes(r) for r in rows] == [{"虚构甲", "虚构乙", "虚构另一天"}] * 2
    chosen = [
        {k: next(t for t in r["targets"] if t["entry_id"] == e)[k] for k in ("values", "entry_id", "version")}
        for r, e in zip(rows, [e["id"] for e in _entries() if e["received_on"] == _day()])
    ]
    assert _import(chosen) == {"added": 0, "updated": 2}
    assert {e["note"] for e in _entries()} == {"虚构丙", "虚构丁", "虚构另一天"}


def test_import_refuses_two_rows_for_the_same_entry():
    """同一天已登记过的行没有「新增」可选，提示里不能叫人改为新增。"""
    _add(note="虚构甲")
    _add(note="虚构乙", allow_duplicate=True)
    rows = _import_same_day("虚构丙", "虚构丁")
    entry_id = rows[0]["targets"][0]["entry_id"]
    chosen = [
        {k: next(t for t in r["targets"] if t["entry_id"] == entry_id)[k] for k in ("values", "entry_id", "version")}
        for r in rows
    ]
    message = _import(chosen, status=400)["detail"]
    assert "改选另一条" in message and "新增" not in message
    assert {e["note"] for e in _entries()} == {"虚构甲", "虚构乙"}


def test_import_refuses_more_changed_rows_than_entries():
    _add(note="虚构甲")
    _add(note="虚构乙", allow_duplicate=True)
    kept, changed, extra = _import_same_day("虚构甲", "虚构丙", "虚构丁")
    assert [r["kind"] for r in (kept, changed, extra)] == ["same", "choose", "error"]
    assert "登记只有 2 条" in extra["message"]
    assert [r["kind"] for r in _import_same_day("虚构丙", "虚构丁", "虚构戊")] == ["choose", "choose", "error"]


def test_import_counts_two_identical_entries_separately():
    """两条登记内容完全一样：改了一行的由管理员选；两行都没改，多出来的一行就没有可更新的。"""
    _add(note="虚构甲")
    _add(note="虚构甲", allow_duplicate=True)
    assert [r["kind"] for r in _import_same_day("虚构甲", "虚构丙")] == ["same", "choose"]
    assert [r["kind"] for r in _import_same_day("虚构甲", "虚构甲", "虚构丙")] == ["same", "same", "error"]


def test_import_never_offers_an_add_that_would_be_refused():
    _add(note="虚构甲")
    _add(note="虚构乙", allow_duplicate=True)
    rows = [[DEFENDANT, NO, _day(), "虚构丙"], [DEFENDANT, NO, _day(1), None], [DEFENDANT, OTHER_NO, _day(), None]]
    same_day, other_day, new = _preview(_xlsx(rows))["rows"]
    assert [(r["kind"], r["can_add"], len(r["targets"])) for r in (same_day, other_day, new)] == [
        ("choose", False, 2), ("choose", True, 2), ("add", True, 0),
    ]
    _import([{"values": same_day["values"]}], status=409)
    target = {k: same_day["targets"][0][k] for k in ("values", "entry_id", "version")}
    assert _import([{"values": other_day["values"]}, target]) == {"added": 1, "updated": 1}


def test_import_limit_counts_rows_with_content_only(monkeypatch):
    monkeypatch.setattr(register_excel, "MAX_IMPORT_ROWS", 2)
    rows = [[DEFENDANT, NO, _day(), None], [None] * 4, ["", " ", None, None], [DEFENDANT, OTHER_NO, _day(), None]]
    assert len(_preview(_xlsx(rows))["rows"]) == 2
    assert "最多导入 2 行" in _preview(_xlsx([*rows, [DEFENDANT, "", None, None]]), status=400)["detail"]


@pytest.mark.parametrize(
    "header",
    [
        ("原告公司名称", "被告", "合同编号", "收到邮件日期"),
        ("原告公司名称", "公司名称", "合同号", "收件日期"),
        ("被告地址", "被告名称", "合同编号", "收到邮件日期"),
        ("被告地址", "被告", "合同编号", "收到邮件日期"),
        ("原合同编号", "被告名称", "合同编号", "收到日期"),
        ("原合同编号", "买方名称", "安装合同编号", "收到日期"),
        ("是否收到原件", "被告名称", "合同编号", "收到邮件日期"),
        ("是否收到原件", "被告名称", "合同编号", "收到日期"),
        ("收件人", "客户名称", "合同编号", "收件日期"),
    ],
)
def test_import_header_is_not_fooled_by_similar_columns(header):
    [row] = _preview(_xlsx([["虚构左边一列", DEFENDANT, NO, _day()]], header=header))["rows"]
    assert (row["kind"], row["values"]) == (
        "add", {"defendant": DEFENDANT, "contract_no": NO, "received_on": _day(), "note": "", "assignee": None},
    )


def test_import_update_needs_the_version_it_was_compared_with():
    _add()
    [e] = _entries()
    values = {"defendant": "虚构改名有限公司", "contract_no": NO, "received_on": _day(), "note": ""}
    _import([{"values": values, "entry_id": e["id"]}], status=422)
    _import([{"values": values, "version": e["version"]}], status=422)
    assert _entries() == [e]


def test_import_compares_by_index_in_its_own_thread(monkeypatch):
    """解析在专用线程里跑；每条已有登记的编号只规范化一次，不随表格行数翻倍。"""
    for n in range(20):
        _add(f"AH900{n:04}")
    calls, threads = 0, set()
    normalize = register_excel.normalize_key

    def counted(text: str) -> str:
        nonlocal calls
        calls += 1
        threads.add(threading.current_thread().name.rsplit("_", 1)[0])
        return normalize(text)

    monkeypatch.setattr(register_excel, "normalize_key", counted)
    assert len(_preview(_xlsx([[DEFENDANT, f"AH800{n:04}", _day(), None] for n in range(20)]))["rows"]) == 20
    assert calls <= 60 and threads == {"register-import"}


def test_import_without_header_or_bad_file_is_refused():
    assert "未找到表头" in _preview(_xlsx([], header=("名称", "电话")), status=400)["detail"]
    assert "无法读取" in _preview(b"not excel", status=400)["detail"]


def test_export_has_the_chosen_rows_and_can_be_imported_again(model):
    _add(note="=1+1")
    _add(OTHER_NO, days_ago=1)
    _add("AH9000003")
    _case(model, generate=True)
    ids = {e["contract_no"]: e["id"] for e in _entries()}
    res = _boss().post("/api/register/export", json={"ids": [ids[OTHER_NO], ids[NO]]})
    sheet = load_workbook(io.BytesIO(res.content)).active
    rows = list(sheet.iter_rows(values_only=True))
    assert [r[1] for r in rows] == ["合同编号", OTHER_NO, NO]
    entry = next(e for e in _entries() if e["contract_no"] == NO)
    started, generated = (
        datetime.fromtimestamp(entry[k], CN_TZ).strftime("%Y-%m-%d %H:%M") for k in ("started_at", "generated_at")
    )
    assert (rows[0][3], rows[2][3]) == ("指派律师", None)
    assert rows[0][6:8] == ("开始时间", "起诉状生成时间")
    assert rows[2][:3] + rows[2][4:] == (DEFENDANT, NO, _day(), "已生成起诉状", "虚构甲律师", started, generated, "=1+1")
    assert [c or "" for c in rows[1][3:]] == ["", "未开始", "", "", "", ""]
    assert sheet["I3"].data_type == "s"  # 不当公式
    assert {r["kind"] for r in _preview(res.content)["rows"]} == {"same"}


def test_export_never_fails_on_control_characters():
    """旧数据或别处来的文字里有控制字符也导得出：openpyxl 的异常信息带着原文，会进容器日志。"""
    content = register_excel.to_xlsx([["虚构\x0b丁\ud800公司\ufffe", "AH\x021"] + [""] * 5 + ["一\n二"]])
    [_, row] = load_workbook(io.BytesIO(content)).active.iter_rows(values_only=True)
    assert (row[0], row[1], row[7]) == ("虚构丁公司", "AH1", "一\n二")


# ── 保留期与出错 ────────────────────────────────────────────────────────────────


def test_deleted_content_is_wiped_from_the_file():
    _add(defendant="虚构已删除置业有限公司")
    [e] = _entries()
    secret = "虚构已删除".encode()
    with open(config.REGISTER_DB_PATH, "rb") as f:
        assert secret in f.read()
    _act(e, "delete")
    with open(config.REGISTER_DB_PATH, "rb") as f:
        assert secret not in f.read()


def _later(days: float) -> None:
    register_store.purge(time.time() + days * 86400)


def test_finished_entries_go_after_180_days_and_the_rest_stay(model):
    for n in range(1, 6):
        _add(f"AH900000{n}", defendant=f"虚构第{n}家有限公司")
    by_no = {e["contract_no"]: e for e in _entries()}
    _act(by_no["AH9000002"], "mark", mark="external")
    _act(by_no["AH9000003"], "mark", mark="ignored")
    _case(model, "AH9000001", generate=True)
    _case(model, "AH9000004")
    _entries()
    _later(179)
    assert len(register_store.list_entries()) == 5
    _later(181)
    left = {e.contract_no for e in register_store.list_entries()}
    assert left == {"AH9000004", "AH9000005"}


def test_entry_added_long_after_generation_counts_from_the_generation(model):
    """生成 100 天后才补登记的，仍从首次生成那天算 180 天，不从补登记那天算。"""
    case = _case(model, generate=True)
    _age(case["run_id"], 8)
    _purge()  # 案件已到期清除，登记库里只剩它的几项信息
    _sql(
        config.REGISTER_DB_PATH,
        "UPDATE case_briefs SET started_at = started_at - ?1, expires_at = expires_at - ?1, "
        "generated_at = generated_at - ?1",
        100 * 86400,
    )
    [c] = _register()["unregistered"]
    _add(case_ref=c["ref"])
    assert _entries()[0]["status"] == "generated"
    _later(79)
    assert len(register_store.list_entries()) == 1
    _later(81)
    view = register_store.load_view()
    assert (view.entries, view.unmatched) == ([], [])


def test_unmatched_cases_go_with_the_case_or_after_180_days(model):
    def left():
        view = register_store.load_view()
        return {c.contract_no for c in view.unmatched}

    _case(model, generate=True)
    _case(model, OTHER_NO)
    _register()
    assert left() == {NO, OTHER_NO}
    _later(8)
    assert left() == {NO}
    _later(181)
    assert left() == set()


def test_broken_register_never_blocks_lawyers_and_catches_up(model, monkeypatch, tmp_path):
    good = config.REGISTER_DB_PATH
    _add()
    broken = tmp_path / "broken.sqlite"
    broken.write_bytes(b"not a database, just some bytes" * 40)
    monkeypatch.setattr(config, "REGISTER_DB_PATH", str(broken))
    _case(model, generate=True)
    old = _case(model, OTHER_NO)
    _age(old["run_id"], 8)
    _purge()  # 案件照常到期清除
    assert [r.run_id for r in asyncio.run(checkpoint.all_runs())] != []
    assert old["run_id"] not in [r.run_id for r in asyncio.run(checkpoint.all_runs())]
    monkeypatch.setattr(config, "REGISTER_DB_PATH", good)
    assert _entries()[0]["status"] == "generated"


def test_one_unreadable_case_does_not_hide_the_others(model, monkeypatch):
    _add()
    _add(OTHER_NO)
    bad = _case(model, OTHER_NO)
    _case(model, generate=True)
    from app.agent import register_sync

    read = register_sync._read

    async def flaky(record, unchanged):
        if record.run_id == bad["run_id"]:
            raise ValueError("虚构的读取故障")
        return await read(record, unchanged)

    monkeypatch.setattr(register_sync, "_read", flaky)
    reg = _register()
    assert reg["synced"] is False
    assert {e["contract_no"]: e["status"] for e in reg["entries"]}[NO] == "generated"


def test_dates_are_chinese_dates():
    assert _register()["today"] == datetime.now(CN_TZ).date().isoformat()
    assert isinstance(date.fromisoformat(_day()), date)
