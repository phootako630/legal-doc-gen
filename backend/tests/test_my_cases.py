# 我的案件（#359）与两个标签页换账号（#365）：列表与归属、五种状态、保存修改、版本冲突、到期清除、日志保密、旧库升级。
# 经 HTTP 接口测：真实的 SQLite 与 agent 流程，只打桩模型。账号、材料、名称均为虚构。
import asyncio
import json
import sqlite3
import time
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from app import config
from app.agent import checkpoint, runner
from app.agent.graph import reset_graph
from app.main import app
from app.routers import generate as generate_router
from app.services import auth_store, case_snapshot, run_log
from tests.conftest import CHECKED, Model

FILE = "虚构梧桐公寓审批表.pdf"
DEFENDANT = "虚构丁戊己置业有限公司"
SITE = "虚构省虚构市梧桐公寓项目"
EDITED = "虚构庚辛壬置业有限公司"
_BODY = {"files": [{"filename": FILE, "text": "虚构审批表"}], "internet_allowed": True}

pytestmark = pytest.mark.usefixtures("accounts")


def _fields(total: float = 894934, **extra) -> dict:
    """total 为 894934 时金额勾稽、一次跑完；其他值触发冲突断点。"""
    values = {
        "defendant_name": DEFENDANT,
        "project_site": SITE,
        "total_amount": total,
        "paid_amount": 638667.2,
        "unpaid_amount": 256266.8,
    } | extra
    return {k: {"value": v, "src": "《审批表》"} for k, v in values.items()}


def _conflict() -> dict:
    return _fields(900000)


def _retention(**extra) -> dict:
    """停在质保金断点；作答后节点就跑完了，出错的是后面的校验。"""
    return _fields(retention_ratio="5%", **extra)


def _qty_then_retention() -> dict:
    """先停在台数断点，答完再停在质保金断点。"""
    return _retention(elevator_qty_by_contract="10", elevator_qty_by_acceptance="8")


def _client(user: str | None = "jia") -> TestClient:
    cookies = {"session": auth_store.create_session(user)} if user else {}
    return TestClient(app, cookies=cookies)


def _analyze(client: TestClient, model: Model, fields: dict) -> dict:
    model.replies += [fields, CHECKED]
    res = client.post("/api/analyze", json=_BODY)
    assert res.status_code == 200, res.text
    if res.json()["pending"]:
        model.replies.pop()  # 停在断点：校验还没用到
    return res.json()


def _save(client: TestClient, run_id: str, version: int, edits: dict):
    return client.put(f"/api/case/{run_id}/edits", json={"version": version, "edits": edits})


def _generate(client: TestClient, case: dict, **extra):
    body = {"validated_json": case["extracted_fields"], "run_id": case["run_id"]}
    return client.post("/api/generate", json=body | extra)


def _answer(client: TestClient, run_id: str, decisions: dict | None = None, **extra):
    body = {"run_id": run_id, "decisions": decisions or {"total_amount": 894934}}
    return client.post("/api/resume", json=body | extra)


def _ratio(percent: str) -> dict:
    return {"payable_ratio": percent}


def _asked(case: dict) -> tuple[str, list[str], int]:
    return case["status"], case["pending"]["field_keys"], case["version"]


def _listed(client: TestClient) -> list[dict]:
    res = client.get("/api/cases")
    assert res.status_code == 200
    return res.json()


def _age(run_id: str, days: float) -> None:
    """把案件的发起时间往前拨。"""
    asyncio.run(checkpoint.close())
    with sqlite3.connect(config.CHECKPOINT_DB_PATH) as con:
        con.execute(
            "UPDATE run_meta SET created_at = ? WHERE thread_id = ?",
            (time.time() - days * 86400, run_id),
        )


@asynccontextmanager
async def _async_client(user: str = "jia"):
    """同一事件循环里并发请求用。"""
    cookies = {"session": auth_store.create_session(user)}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t", cookies=cookies) as c:
        yield c


async def _until(cond) -> None:
    for _ in range(1000):
        if cond():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("等待超时")


async def _killed(model: Model, path: str, body: dict) -> None:
    """请求停在模型调用时，进程被杀。"""
    model.hold()
    async with _async_client() as c:
        task = asyncio.create_task(c.post(path, json=body))
        await _until(lambda: model.waiting)
        task.cancel()


def _drop_last_checkpoint() -> None:
    """退回「一步的结果已写下、下一份 checkpoint 还没写下」时被杀的样子。"""
    asyncio.run(reset_graph())
    with sqlite3.connect(config.CHECKPOINT_DB_PATH) as con:
        last = con.execute("SELECT MAX(checkpoint_id) FROM checkpoints").fetchone()
        for table in ("checkpoints", "writes"):
            con.execute(f"DELETE FROM {table} WHERE checkpoint_id = ?", last)


def _play(scenario):
    """跑一段并发场景；假模型停着不放时，本该立即被拒的请求会一直等，超时算失败。"""
    return asyncio.run(asyncio.wait_for(scenario, timeout=15))


# ── 归属 ──────────────────────────────────────────────────────────────────────


def test_only_the_owner_sees_and_uses_a_case(model):
    case = _analyze(_client(), model, _conflict())
    run_id = case["run_id"]
    [mine] = _listed(_client())
    assert (mine["run_id"], mine["defendant_name"], mine["project_site"]) == (run_id, DEFENDANT, SITE)
    assert mine["expires_at"] - mine["created_at"] == 7 * 86400

    for other in ("yi", "boss"):
        c = _client(other)
        assert _listed(c) == []
        refused = [
            c.get(f"/api/case/{run_id}"),
            c.get(f"/api/case/{run_id}/progress"),
            _save(c, run_id, 0, {"defendant_name": EDITED}),
            _generate(c, case, version=0),
            _answer(c, run_id, version=0),
        ]
        assert [r.status_code for r in refused] == [404] * 5
        # 与真的不存在的案件，回答完全一样
        assert refused[0].json() == c.get(f"/api/case/{'0' * 32}").json()
        assert DEFENDANT not in "".join(r.text for r in refused)
    assert _client(None).get("/api/cases").status_code == 401
    after = _client().get(f"/api/case/{run_id}").json()
    assert (after["status"], after["version"], after["edits"]) == ("pending", 0, {})


def test_case_without_account_is_listed_for_nobody(model, monkeypatch):
    monkeypatch.setattr(config, "AUTH_ENABLED", False)
    run_id = _analyze(_client(None), model, _fields())["run_id"]
    assert [c["run_id"] for c in _listed(_client(None))] == [run_id]  # 未开启登录：列出全部
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    assert [_listed(_client(u)) for u in ("jia", "yi", "boss")] == [[], [], []]
    assert _client().get(f"/api/case/{run_id}").status_code == 200  # 原有的访问规则不变


def test_newest_first_and_same_materials_make_two_cases(model):
    c = _client()
    first, second = (_analyze(c, model, _fields())["run_id"] for _ in range(2))
    assert [x["run_id"] for x in _listed(c)] == [second, first]


# ── 状态 ──────────────────────────────────────────────────────────────────────


def test_pending_review_generated_and_changed_after(model):
    c = _client()
    case = _analyze(c, model, _conflict())
    run_id = case["run_id"]
    assert (case["status"], _listed(c)[0]["status"]) == ("pending", "pending")

    model.replies = [CHECKED]
    done = _answer(c, run_id, version=0).json()
    assert (done["status"], done["version"], done["pending"]) == ("review", 1, None)
    assert _listed(c)[0]["status"] == "review"

    assert _generate(c, done, version=1).status_code == 200
    [row] = _listed(c)
    assert (row["status"], row["changed_since_generated"]) == ("generated", False)

    assert _save(c, run_id, 1, {"defendant_name": EDITED}).json() == {"version": 2}
    [row] = _listed(c)
    assert (row["status"], row["changed_since_generated"]) == ("generated", True)
    again = c.get(f"/api/case/{run_id}").json()
    assert (again["status"], again["generated_version"], again["version"]) == ("generated", 1, 2)

    assert _generate(c, again, version=2).status_code == 200
    assert _listed(c)[0]["changed_since_generated"] is False


def test_failed_word_file_means_not_generated(model, monkeypatch, caplog):
    def broken(*_args):
        raise ValueError(DEFENDANT)

    monkeypatch.setattr(run_log, "RUN_LOG_ENABLED", True)
    c = _client()
    case = _analyze(c, model, _fields())
    with monkeypatch.context() as m, caplog.at_level("INFO"):
        m.setattr(generate_router, "build_complaint_docx", broken)
        res = _generate(c, case, version=0)
    assert res.status_code == 500 and set(res.json()) == {"detail"}
    assert "Word 文件生成失败" in res.json()["detail"]
    assert DEFENDANT not in res.text and DEFENDANT not in caplog.text
    # 没有生成：状态、版本、统计都没动
    after = c.get(f"/api/case/{case['run_id']}").json()
    assert (after["status"], after["generated_version"]) == ("review", None)
    with open(run_log.RUN_LOG_PATH, encoding="utf-8") as f:
        raw = f.read()
    assert "lawyer_edits" not in raw and DEFENDANT not in raw

    assert _generate(c, case, version=0).status_code == 200  # 恢复后再点一次就行
    assert _listed(c)[0]["status"] == "generated"


def test_generated_is_known_without_snapshots(model, monkeypatch):
    monkeypatch.setattr(config, "SNAPSHOT_ENABLED", False)
    c = _client()
    case = _analyze(c, model, _fields())
    assert _generate(c, case, version=0).status_code == 200
    assert case_snapshot.load(case["run_id"]) is None
    assert _listed(c)[0]["status"] == "generated"


def test_running_analysis_can_be_reopened_until_it_finishes(model):
    model.replies = [_fields(), CHECKED]

    async def scenario():
        model.hold()
        async with _async_client() as c, _async_client("yi") as other:
            first = asyncio.create_task(
                c.post("/api/analyze", json=_BODY, headers={"Idempotency-Key": "key-mycases-01"})
            )
            await _until(lambda: model.waiting)
            [row] = (await c.get("/api/cases")).json()
            url = f"/api/case/{row['run_id']}"
            opened = (await c.get(url)).json()
            progress = (await c.get(f"{url}/progress")).json()
            hidden = (await other.get(f"{url}/progress")).status_code
            blocked = await c.put(f"{url}/edits", json={"version": 0, "edits": {"contract_no": "改"}})
            model.release()
            assert (await first).status_code == 200
            finished = (await c.get(f"{url}/progress")).json()
            return row, opened, progress, hidden, blocked, finished, (await c.get(url)).json()

    row, opened, progress, hidden, blocked, finished, after = _play(scenario())
    assert (row["status"], row["defendant_name"], row["first_file"]) == ("analyzing", None, FILE)
    assert (opened["status"], opened["extracted_fields"]) == ("analyzing", {})
    assert (progress["active"], progress["stage"]) == (True, "字段抽取")
    assert hidden == 404 and blocked.status_code == 409
    assert finished["active"] is False
    assert (after["status"], after["edits"]) == ("review", {})


def test_failed_analysis_does_not_open_as_an_empty_case(model):
    c = _client()
    model.replies = [_fields(), ValueError("虚构的模型故障")]  # 抽取完、校验时出错
    with pytest.raises(ValueError):
        c.post("/api/analyze", json=_BODY)
    [row] = _listed(c)
    assert (row["status"], row["defendant_name"], row["first_file"]) == ("failed", DEFENDANT, FILE)
    opened = c.get(f"/api/case/{row['run_id']}").json()
    assert (opened["status"], opened["extracted_fields"]) == ("failed", {})


def test_analysis_cut_short_by_a_restart_is_failed(model):
    _play(_killed(model, "/api/analyze", _BODY))
    asyncio.run(reset_graph())
    # 很早就被杀掉的：登记过，但连第一份 checkpoint 都没写下
    asyncio.run(checkpoint.record_run("e" * 32, "jia"))
    c = _client()
    rows = _listed(c)
    assert [r["status"] for r in rows] == ["failed", "failed"]
    assert c.get(f"/api/case/{'e' * 32}").json()["status"] == "failed"


def test_analysis_killed_between_a_result_and_its_checkpoint_is_failed(model):
    c = _client()
    run_id = _analyze(c, model, _fields())["run_id"]
    _drop_last_checkpoint()
    assert _listed(c)[0]["status"] == "failed"
    assert c.get(f"/api/case/{run_id}").json()["status"] == "failed"


def test_failed_answer_stays_pending_and_can_be_retried(model):
    c = _client()
    run_id = _analyze(c, model, _conflict())["run_id"]
    model.replies = [RuntimeError("虚构的模型故障")]
    assert _answer(c, run_id, version=0).status_code == 500
    assert _listed(c)[0]["status"] == "pending"
    opened = c.get(f"/api/case/{run_id}").json()
    assert (opened["status"], opened["pending"]["kind"], opened["version"]) == ("pending", "conflict", 0)
    model.replies = [CHECKED]
    assert _answer(c, run_id, version=0).json()["status"] == "review"  # 同一版本就能重试


# 质保金、台数断点在各自的节点里：作答后节点已跑完，后面出错时要退回断点，不能让前面的识别白费


@pytest.mark.parametrize("page", [{"version": 0}, {}], ids=["带版本号", "旧页面"])
def test_failed_retention_answer_can_be_answered_differently(model, page):
    c = _client()
    run_id = _analyze(c, model, _retention())["run_id"]
    for percent in ("95%", "97%"):  # 连续失败两次也一样
        model.replies = [RuntimeError("虚构的模型故障")]
        assert _answer(c, run_id, _ratio(percent), **page).status_code == 500
        assert _listed(c)[0]["status"] == "pending"
        opened = c.get(f"/api/case/{run_id}").json()
        assert _asked(opened) == ("pending", ["payable_ratio"], 0)
        assert opened["extracted_fields"]["defendant_name"]["value"] == DEFENDANT
    model.replies = [CHECKED]
    done = _answer(c, run_id, _ratio("100%"), **page).json()
    assert (done["status"], done["version"]) == ("review", 1)
    assert done["extracted_fields"]["payable_ratio"]["value"] == "100%"


def test_failure_after_the_second_breakpoint_keeps_the_first_answer(model):
    c = _client()
    run_id = _analyze(c, model, _qty_then_retention())["run_id"]
    second = _answer(c, run_id, {"elevator_qty": "8"}, version=0).json()
    assert _asked(second) == ("pending", ["payable_ratio"], 1)
    model.replies = [RuntimeError("虚构的模型故障")]
    assert _answer(c, run_id, _ratio("95%"), version=1).status_code == 500
    opened = c.get(f"/api/case/{run_id}").json()
    assert _asked(opened) == ("pending", ["payable_ratio"], 1)
    assert opened["extracted_fields"]["elevator_qty"]["value"] == "8"
    model.replies = [CHECKED]
    done = _answer(c, run_id, _ratio("100%"), version=1).json()
    values = {k: done["extracted_fields"][k]["value"] for k in ("elevator_qty", "payable_ratio")}
    assert (done["status"], values) == ("review", {"elevator_qty": "8", "payable_ratio": "100%"})


@pytest.mark.parametrize("answer_written", [False, True], ids=["断点节点已跑完", "答案刚写下"])
def test_answer_cut_short_by_a_restart_can_be_answered_again(model, answer_written):
    c = _client()
    run_id = _analyze(c, model, _retention())["run_id"]
    body = {"run_id": run_id, "decisions": _ratio("95%"), "version": 0}
    _play(_killed(model, "/api/resume", body))
    if answer_written:
        _drop_last_checkpoint()
    asyncio.run(reset_graph())
    model.release()
    assert _asked(c.get(f"/api/case/{run_id}").json()) == ("pending", ["payable_ratio"], 0)
    model.replies = [CHECKED]
    done = _answer(c, run_id, _ratio("100%"), version=0).json()
    assert (done["status"], done["extracted_fields"]["payable_ratio"]["value"]) == ("review", "100%")


def test_only_one_of_two_simultaneous_retries_runs(model):
    c = _client()
    run_id = _analyze(c, model, _retention())["run_id"]
    model.replies = [RuntimeError("虚构的模型故障")]
    _answer(c, run_id, _ratio("95%"), version=0)
    model.replies = [CHECKED]  # 只够一处

    async def scenario():
        model.hold()
        async with _async_client() as c:
            def retry(percent):
                body = {"run_id": run_id, "decisions": _ratio(percent), "version": 0}
                return c.post("/api/resume", json=body)

            first = asyncio.create_task(retry("100%"))
            await _until(lambda: model.waiting)
            second = await retry("97%")
            model.release()
            return (await first).json(), second

    first, second = _play(scenario())
    assert (first["status"], first["extracted_fields"]["payable_ratio"]["value"]) == ("review", "100%")
    assert (second.status_code, second.json()["case"]["status"]) == (409, "analyzing")


@pytest.mark.parametrize("page", [{"version": 0}, {}], ids=["带版本号", "旧页面"])
def test_answering_a_failed_analysis_is_refused_without_calling_the_model(model, page):
    c = _client()
    model.replies = [ValueError("虚构的模型故障")]
    with pytest.raises(ValueError):
        c.post("/api/analyze", json=_BODY)
    model.replies = [_retention(), CHECKED]
    refused = _answer(c, _listed(c)[0]["run_id"], _ratio("95%"), **page)
    assert (refused.status_code, refused.json()["case"]["status"]) == (409, "failed")
    assert len(model.replies) == 2


def test_a_case_that_cannot_be_read_right_now_is_not_called_failed(model, monkeypatch):
    c = _client()
    unreadable, fine = (_analyze(c, model, _fields())["run_id"] for _ in range(2))
    read = runner.read_case

    async def busy(record):
        if record.run_id == unreadable:
            raise sqlite3.OperationalError("database is locked")
        return await read(record)

    monkeypatch.setattr(runner, "read_case", busy)
    assert {r["run_id"]: r["status"] for r in _listed(c)} == {unreadable: "unreadable", fine: "review"}
    monkeypatch.setattr(runner, "read_case", read)
    assert [r["status"] for r in _listed(c)] == ["review", "review"]


# ── 名称 ──────────────────────────────────────────────────────────────────────


def test_names_follow_the_lawyers_edits(model):
    c = _client()
    run_id = _analyze(c, model, _fields())["run_id"]
    _save(c, run_id, 0, {"defendant_name": EDITED, "project_site": "虚构省改过的项目"})
    [row] = _listed(c)
    assert (row["defendant_name"], row["project_site"]) == (EDITED, "虚构省改过的项目")
    _save(c, run_id, 1, {"defendant_name": " "})  # 律师清空：按没有处理，靠文件名认
    [row] = _listed(c)
    assert (row["defendant_name"], row["project_site"], row["first_file"]) == (None, SITE, FILE)


# ── 版本 ──────────────────────────────────────────────────────────────────────


def test_edits_survive_a_new_login(model):
    run_id = _analyze(_client(), model, _fields())["run_id"]
    edits = {"defendant_name": EDITED, "contract_no": ""}
    assert _save(_client(), run_id, 0, edits).json() == {"version": 1}
    asyncio.run(reset_graph())  # 服务重启后也在
    case = _client().get(f"/api/case/{run_id}").json()
    assert (case["edits"], case["version"]) == (edits, 1)
    assert case["extracted_fields"]["defendant_name"]["value"] == DEFENDANT  # 抽取值原样保留


def test_old_page_cannot_save_or_generate_over_newer_edits(model):
    c = _client()
    case = _analyze(c, model, _fields())
    run_id = case["run_id"]
    _save(c, run_id, 0, {"defendant_name": EDITED})

    refused = [
        _save(c, run_id, 0, {"defendant_name": "旧页面改的"}),
        _generate(c, case, version=0),
        _answer(c, run_id, version=0),
    ]
    for res in refused:
        assert res.status_code == 409
        latest = res.json()["case"]
        assert (latest["edits"], latest["version"]) == ({"defendant_name": EDITED}, 1)
    now = c.get(f"/api/case/{run_id}").json()
    assert (now["edits"], now["version"], now["status"]) == ({"defendant_name": EDITED}, 1, "review")
    assert "final" not in (case_snapshot.load(run_id) or {})  # 被拒绝的生成也不算律师的最终结果


def test_only_one_of_two_simultaneous_saves_wins(model):
    run_id = _analyze(_client(), model, _fields())["run_id"]

    async def scenario():
        async with _async_client() as c:
            url = f"/api/case/{run_id}/edits"
            sends = [
                c.put(url, json={"version": 0, "edits": {"contract_no": f"第{i}处"}}) for i in range(8)
            ]
            results = await asyncio.gather(*sends)
            return results, (await c.get(f"/api/case/{run_id}")).json()

    results, case = _play(scenario())
    codes = [r.status_code for r in results]
    assert sorted(codes) == [200] + [409] * 7
    assert (case["edits"], case["version"]) == ({"contract_no": f"第{codes.index(200)}处"}, 1)


def test_only_one_of_two_simultaneous_answers_runs(model):
    run_id = _analyze(_client(), model, _conflict())["run_id"]
    model.replies = [CHECKED]  # 只够一处作答

    async def scenario():
        model.hold()
        async with _async_client() as c:
            body = {"run_id": run_id, "decisions": {"total_amount": 894934}, "version": 0}
            first = asyncio.create_task(c.post("/api/resume", json=body))
            await _until(lambda: model.waiting)
            second = await c.post("/api/resume", json=body)
            [row] = (await c.get("/api/cases")).json()
            progress = (await c.get(f"/api/case/{run_id}/progress")).json()
            model.release()
            return (await first).json(), second, row, progress, await c.post("/api/resume", json=body)

    first, second, row, progress, late = _play(scenario())
    assert (first["status"], first["version"]) == ("review", 1)
    assert (second.status_code, second.json()["case"]["status"]) == (409, "analyzing")
    assert row["status"] == "analyzing" and progress["active"] is True
    # 处理完才到的旧答案：不悄悄忽略，告诉它已经变了
    assert (late.status_code, late.json()["case"]["status"]) == (409, "review")


def test_answering_a_finished_case_is_refused(model):
    c = _client()
    run_id = _analyze(c, model, _fields())["run_id"]
    res = _answer(c, run_id, version=0)
    assert (res.status_code, res.json()["case"]["status"]) == (409, "review")


def test_answer_to_the_previous_breakpoint_is_refused(model):
    c = _client()
    run_id = _analyze(c, model, _qty_then_retention())["run_id"]
    assert _answer(c, run_id, {"elevator_qty": "8"}, version=0).json()["version"] == 1
    late = _answer(c, run_id, {"elevator_qty": "10"}, version=0)  # 别处还停在台数断点
    assert late.status_code == 409
    for case in (late.json()["case"], c.get(f"/api/case/{run_id}").json()):
        assert _asked(case) == ("pending", ["payable_ratio"], 1)
        assert case["extracted_fields"]["elevator_qty"]["value"] == "8"


def test_answer_replaces_the_older_edit_of_the_same_field_only(model):
    """停在断点时先在审核页改过这一栏，后来答的断点才算数：旧修改不能盖住新答案。"""
    c = _client()
    run_id = _analyze(c, model, _conflict())["run_id"]
    _save(c, run_id, 0, {"total_amount": "1", "defendant_name": EDITED})
    model.replies = [CHECKED]
    done = _answer(c, run_id, version=1).json()
    assert (done["version"], done["edits"]) == (2, {"defendant_name": EDITED})


def test_complaint_cannot_be_generated_while_the_case_is_being_processed(model):
    """包括不带版本号的旧页面：结果马上要变，生成的会对不上。"""
    case = _analyze(_client(), model, _conflict())
    run_id = case["run_id"]
    model.replies = [CHECKED]

    async def scenario():
        model.hold()
        async with _async_client() as c:
            body = {"run_id": run_id, "decisions": {"total_amount": 894934}, "version": 0}
            answering = asyncio.create_task(c.post("/api/resume", json=body))
            await _until(lambda: model.waiting)
            generate = {"validated_json": case["extracted_fields"], "run_id": run_id}
            refused = [await c.post("/api/generate", json=generate | extra) for extra in ({"version": 0}, {})]
            model.release()
            await answering
            return [(r.status_code, r.json()["case"]["status"]) for r in refused]

    assert _play(scenario()) == [(409, "analyzing")] * 2
    assert _listed(_client())[0]["status"] == "review"


def test_answer_is_not_taken_for_the_next_question_when_the_version_was_not_bumped(model, monkeypatch):
    c = _client()
    run_id = _analyze(c, model, _qty_then_retention())["run_id"]
    with monkeypatch.context() as m:
        m.setattr(checkpoint, "bump_version", AsyncMock(side_effect=sqlite3.OperationalError("locked")))
        with pytest.raises(sqlite3.OperationalError):
            _answer(c, run_id, {"elevator_qty": "8"}, version=0)
    again = _answer(c, run_id, {"elevator_qty": "10"}, version=0)  # 流程已停在质保金，版本还是 0
    assert again.status_code == 409
    for case in (again.json()["case"], c.get(f"/api/case/{run_id}").json()):
        assert _asked(case) == ("pending", ["payable_ratio"], 0)
        assert case["extracted_fields"]["elevator_qty"]["value"] == "8"
        assert not (case["extracted_fields"].get("payable_ratio") or {}).get("value")
    model.replies = [CHECKED]
    done = _answer(c, run_id, _ratio("95%"), version=0).json()
    assert (done["status"], done["version"]) == ("review", 1)
    assert done["extracted_fields"]["payable_ratio"]["value"] == "95%"


# ── 升级时开着的旧页面（不带版本号）─────────────────────────────────────────────


def test_pages_opened_before_the_upgrade_keep_working(model):
    c = _client()
    case = _analyze(c, model, _conflict())
    model.replies = [CHECKED]
    done = _answer(c, case["run_id"])
    assert (done.status_code, done.json()["pending"]) == (200, None)
    late = _answer(c, case["run_id"])  # 断点已回答过：返回最新结果，不重复提交
    assert (late.status_code, late.json()["version"]) == (200, 1)
    assert _generate(c, done.json()).status_code == 200
    [row] = _listed(c)
    assert (row["status"], row["changed_since_generated"]) == ("generated", False)


def test_old_page_repeating_the_previous_answer_gets_the_current_question(model):
    c = _client()
    run_id = _analyze(c, model, _qty_then_retention())["run_id"]
    for qty in ("8", "10"):
        res = _answer(c, run_id, {"elevator_qty": qty})
        assert res.status_code == 200 and _asked(res.json()) == ("pending", ["payable_ratio"], 1)
        assert res.json()["extracted_fields"]["elevator_qty"]["value"] == "8"
    model.replies = [CHECKED]
    blank = _answer(c, run_id, {"payable_ratio": None}).json()  # 留空也是回答
    assert (blank["status"], blank["version"]) == ("review", 2)


def test_old_page_generating_without_the_saved_edits_is_flagged(model):
    c = _client()
    case = _analyze(c, model, _fields())
    _save(c, case["run_id"], 0, {"defendant_name": EDITED})
    assert _generate(c, case).status_code == 200  # 旧页面不知道服务器上有修改
    [row] = _listed(c)
    assert (row["status"], row["changed_since_generated"]) == ("generated", True)


# ── 到期 ──────────────────────────────────────────────────────────────────────


def test_expired_case_is_gone_together_with_the_edits(model):
    c = _client()
    case = _analyze(c, model, _fields())
    run_id = case["run_id"]
    _save(c, run_id, 0, {"defendant_name": EDITED})
    _age(run_id, days=7.01)

    assert _listed(c) == []
    assert c.get(f"/api/case/{run_id}").status_code == 404
    for res in (_save(c, run_id, 1, {}), _generate(c, case, version=1), _answer(c, run_id, version=1)):
        assert res.status_code == 410 and "已到期清除" in res.json()["detail"]
    # 到期的案件属于谁不透露给别人
    assert _save(_client("yi"), run_id, 1, {}).status_code == 404

    asyncio.run(runner.purge_expired_cases())
    late = _save(c, run_id, 1, {"defendant_name": EDITED})  # 清除之后才保存，也说得清是到期
    assert late.status_code == 404 and "已到期清除" in late.json()["detail"]
    asyncio.run(checkpoint.close())
    with sqlite3.connect(config.CHECKPOINT_DB_PATH) as con:
        assert EDITED not in "\n".join(con.iterdump())


def _stored_rows() -> dict[str, int]:
    asyncio.run(checkpoint.close())
    with sqlite3.connect(config.CHECKPOINT_DB_PATH) as con:
        tables = ("run_meta", "checkpoints", "writes")
        return {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}


def test_nothing_is_left_when_a_case_expires_while_being_answered(model):
    run_id = _analyze(_client(), model, _retention())["run_id"]
    model.replies = [CHECKED]

    async def scenario():
        model.hold()
        async with _async_client() as c:
            body = {"run_id": run_id, "decisions": _ratio("95%"), "version": 0}
            answering = asyncio.create_task(c.post("/api/resume", json=body))
            await _until(lambda: model.waiting)
            await checkpoint._conn.execute("UPDATE run_meta SET created_at = 0")
            await runner.purge_expired_cases()
            model.release()
            return await answering

    assert _play(scenario()).status_code == 404
    assert _stored_rows()["checkpoints"] > 0  # 清除之后流程又写回了案件内容
    asyncio.run(runner.purge_expired_cases())
    assert _stored_rows() == {"run_meta": 0, "checkpoints": 0, "writes": 0}


def test_purge_leaves_running_cases_alone(model):
    pending = _analyze(_client(), model, _retention())["run_id"]
    model.replies = [_fields(), CHECKED]

    async def scenario():
        model.hold()
        async with _async_client() as c:
            analyzing = asyncio.create_task(c.post("/api/analyze", json=_BODY))
            await _until(lambda: model.waiting)
            await runner.purge_expired_cases()
            model.release()
            return (await analyzing).json(), (await c.get(f"/api/case/{pending}")).json()

    analyzed, still_pending = _play(scenario())
    assert (analyzed["status"], still_pending["status"]) == ("review", "pending")


def test_every_checkpoint_belongs_to_a_registered_case(model, monkeypatch):
    """清除时按「没有登记」删 checkpoint，前提是登记总在第一份 checkpoint 之前写好。"""
    unregistered = []
    aput = AsyncSqliteSaver.aput

    async def checked(self, cfg, *args):
        if not await checkpoint.run_exists(cfg["configurable"]["thread_id"]):
            unregistered.append(cfg)
        return await aput(self, cfg, *args)

    monkeypatch.setattr(AsyncSqliteSaver, "aput", checked)
    _analyze(_client(), model, _fields())
    assert unregistered == []


def test_edits_do_not_extend_the_retention(model):
    c = _client()
    before = _analyze(c, model, _fields())
    _save(c, before["run_id"], 0, {"contract_no": "改"})
    assert _listed(c)[0]["expires_at"] == before["expires_at"]


# ── 旧库升级 ──────────────────────────────────────────────────────────────────


def test_cases_from_before_the_upgrade_are_listed_and_can_be_saved(model):
    run_id = _analyze(_client(), model, _fields())["run_id"]
    asyncio.run(reset_graph())
    with sqlite3.connect(config.CHECKPOINT_DB_PATH) as con:  # 退回升级前的表结构
        con.executescript(
            "CREATE TABLE old (thread_id TEXT PRIMARY KEY, created_at REAL NOT NULL, owner TEXT);"
            "INSERT INTO old SELECT thread_id, created_at, owner FROM run_meta;"
            "DROP TABLE run_meta; ALTER TABLE old RENAME TO run_meta;"
        )
    c = _client()
    [row] = _listed(c)
    assert (row["run_id"], row["status"], row["defendant_name"]) == (run_id, "review", DEFENDANT)
    assert _save(c, run_id, 0, {"defendant_name": EDITED}).status_code == 200
    assert _listed(c)[0]["defendant_name"] == EDITED


# ── 日志保密 ──────────────────────────────────────────────────────────────────


def test_logs_have_no_edits_names_or_filenames(model, monkeypatch, caplog):
    monkeypatch.setattr(run_log, "RUN_LOG_ENABLED", True)
    c = _client()
    with caplog.at_level("INFO"):
        case = _analyze(c, model, _fields())
        run_id = case["run_id"]
        for version, edits in ((0, {"defendant_name": EDITED}), (0, {"contract_no": "冲突的修改"})):
            _save(c, run_id, version, edits)
        _save(c, run_id, 1, {"BAD KEY": EDITED})
        _listed(c)
        _generate(c, case, version=0)
        _generate(c, c.get(f"/api/case/{run_id}").json(), version=1)
        monkeypatch.setattr(runner, "read_case", _unreadable)
        assert _listed(c)[0]["status"] == "unreadable"
    with open(run_log.RUN_LOG_PATH, encoding="utf-8") as f:
        raw = f.read()
    assert {"lawyer_edits", "case_unreadable"} <= {json.loads(x)["event"] for x in raw.splitlines()}
    for secret in (DEFENDANT, SITE, EDITED, FILE, "冲突的修改"):
        assert secret not in raw and secret not in caplog.text


async def _unreadable(_record):
    raise ValueError(DEFENDANT)


# ── 两个标签页登录不同账号（#365）──────────────────────────────────────────────


def test_page_of_another_account_cannot_act_as_the_new_one(model):
    # 标签页一是甲的，标签页二换乙登录后共用乙的登录状态：标签页一发出的请求都不执行
    yi = _client("yi")
    stale = {"X-Page-Account": "jia"}
    refused = yi.post("/api/analyze", json=_BODY, headers=stale)
    assert (refused.status_code, refused.headers["X-Account-Changed"]) == (401, "1")
    assert "X-Login-Required" not in refused.headers
    upload = {"files": [("files", ("虚构.pdf", b"x", "application/pdf"))]}
    assert yi.post("/api/upload", headers=stale, **upload).status_code == 401
    assert _listed(yi) == [] and model.replies == []
    assert yi.get("/api/auth/me", headers=stale).json()["username"] == "yi"  # 查当前账号不受影响
    assert yi.get("/api/cases", headers={"X-Page-Account": "yi"}).status_code == 200

