# 后台分析（#373）：受理后立即返回、每个账号最多同时两个、分析失败的案件从中断处重新分析、失败后重试不多出一个案件。
# 经 HTTP 接口测，同 test_my_cases：真实的 SQLite 与 agent 流程，只打桩模型与 OCR。账号、材料、名称均为虚构。
import asyncio
import json
import os
import sqlite3
import time
from unittest.mock import AsyncMock

import pytest

from app import config
from app.agent import checkpoint, runner
from app.agent import nodes as nodes_mod
from app.agent.graph import reset_graph
from app.services import case_snapshot, file_store, run_log
from tests.conftest import CHECKED, Model
from tests.test_my_cases import (
    _BODY,
    DEFENDANT,
    FILE,
    _age,
    _analyze,
    _answer,
    _async_client,
    _client,
    _conflict,
    _drop_last_checkpoint,
    _fields,
    _listed,
    _play,
    _ratio,
    _retention,
    _until,
)

pytestmark = pytest.mark.usefixtures("accounts")

OTHER_BODY = {"files": [{"filename": "虚构桂花苑审批表.pdf", "text": "另一案"}]}
_FAULT = RuntimeError(f"虚构的模型故障，材料里写着{DEFENDANT}")


def _by_kind(*_a, json_mode: bool = False, **_k):
    """几个分析同时要回复：按请求类型给，不按先后。"""
    return _fields() if json_mode else CHECKED


def _key(name: str) -> dict:
    return {"Idempotency-Key": f"key-background-{name}"}


def _start(client, name: str = "1", body: dict = _BODY):
    return client.post("/api/analyze/start", json=body, headers=_key(name))


def _reanalyze(client, run_id: str):
    return client.post(f"/api/case/{run_id}/reanalyze")


async def _finished(client, run_id: str) -> dict:
    """按页面的做法轮询进度，跑完后取案件。"""
    for _ in range(1000):
        if not (await client.get(f"/api/case/{run_id}/progress")).json()["active"]:
            return (await client.get(f"/api/case/{run_id}")).json()
        await asyncio.sleep(0.01)
    raise AssertionError("等待超时")


async def _reanalyzed(run_id: str, user: str = "jia") -> dict:
    async with _async_client(user) as c:
        res = await _reanalyze(c, run_id)
        assert res.status_code == 204, res.text
        return await _finished(c, run_id)


def _failed(client, model: Model, replies: list, body: dict = _BODY, name: str = "1") -> str:
    """分析到一半失败的案件，replies 的最后一个是异常；返回会话编号。"""
    model.replies = [*replies]
    assert client.post("/api/analyze", json=body, headers=_key(name)).status_code == 500
    assert model.replies == []
    return _listed(client)[0]["run_id"]


def _scan(monkeypatch) -> tuple[dict, AsyncMock]:
    """一份两页的扫描审批表，和数得出调用次数的 OCR。"""
    ocr = AsyncMock(return_value="虚构审批表第一部分：合同总价八十九万四千九百三十四元整。")
    monkeypatch.setattr(nodes_mod, "ocr_page", ocr)
    scan = {
        "filename": FILE,
        "text": "",
        "is_scanned": True,
        "identified_type": "审批表",
        "page_count": 2,
        "file_id": file_store.put(b"%PDF-1.4 fictional"),
    }
    return {"files": [scan]}, ocr


def _events() -> list[dict]:
    with open(run_log.RUN_LOG_PATH, encoding="utf-8") as f:
        return [json.loads(line) for line in f]


# ── 受理 ──────────────────────────────────────────────────────────────────────


def test_start_returns_the_case_at_once_and_another_case_can_be_edited_meanwhile(model):
    ready = _analyze(_client(), model, _fields())["run_id"]
    model.replies = [_fields(), CHECKED]

    async def scenario():
        model.hold()
        async with _async_client() as c, _async_client("yi") as other:
            started = await _start(c)  # 模型停着不放：等结果的话这里会超时
            run_id = started.json()["run_id"]
            await _until(lambda: model.waiting)
            progress = (await c.get(f"/api/case/{run_id}/progress")).json()
            hidden = (await other.get(f"/api/case/{run_id}")).status_code
            edits = {"version": 0, "edits": {"contract_no": "XG-改"}}
            saved = await c.put(f"/api/case/{ready}/edits", json=edits)
            busy = (await c.get("/busy")).json()["running"]
            model.release()
            return started, progress, hidden, saved, busy, await _finished(c, run_id)

    started, progress, hidden, saved, busy, case = _play(scenario())
    assert (started.status_code, started.json().keys()) == (200, {"run_id"})
    assert (progress["active"], progress["stage"]) == (True, "字段抽取")
    assert (hidden, saved.json(), busy) == (404, {"version": 1}, 1)
    assert (case["status"], case["extracted_fields"]["defendant_name"]["value"]) == ("review", DEFENDANT)
    assert _client().get("/busy").json()["running"] == 0


def test_start_requires_a_request_key(model):
    c = _client()
    assert c.post("/api/analyze/start", json=_BODY).status_code == 422
    bad = c.post("/api/analyze/start", json=_BODY, headers={"Idempotency-Key": "short"})
    assert bad.status_code == 400
    assert _listed(c) == []


def test_repeated_start_joins_the_same_case(model):
    model.replies = [_fields(), CHECKED]  # 只够一次

    async def scenario():
        model.hold()
        async with _async_client() as c:
            both = await asyncio.gather(_start(c), _start(c))
            later = await _start(c)
            clash = await _start(c, body=OTHER_BODY)
            model.release()
            run_id = later.json()["run_id"]
            await _finished(c, run_id)
            return [r.json()["run_id"] for r in (*both, later, await _start(c))], clash

    run_ids, clash = _play(scenario())
    assert len(set(run_ids)) == 1
    assert clash.status_code == 409 and "case" not in clash.json()
    assert len(_listed(_client())) == 1


def _slow_registration(monkeypatch, fault: Exception | None = None) -> asyncio.Event:
    """登记案件时停住，直到返回的事件放行；fault 是放行后登记失败的原因。"""
    gate = asyncio.Event()
    record = checkpoint.record_run

    async def slow(*args, **kwargs):
        await gate.wait()
        if fault:
            raise fault
        await record(*args, **kwargs)

    monkeypatch.setattr(checkpoint, "record_run", slow)
    return gate


def test_joining_waits_until_the_case_is_registered(model, monkeypatch):
    """编号先交出去的话，页面马上查进度会得到 404，以为案件已清除。"""
    model.replies = [_fields(), CHECKED]

    async def scenario():
        gate = _slow_registration(monkeypatch)
        async with _async_client() as c:
            first = asyncio.create_task(_start(c))
            await _until(lambda: runner._running)
            second = asyncio.create_task(_start(c))
            await asyncio.sleep(0.2)
            early = second.done()
            gate.set()
            run_id = (await second).json()["run_id"]
            progress = await c.get(f"/api/case/{run_id}/progress")
            assert (await first).json()["run_id"] == run_id
            await _finished(c, run_id)
            return early, progress.status_code

    assert _play(scenario()) == (False, 200)


def test_registration_failure_reaches_everyone_waiting_and_leaves_nothing(model, monkeypatch):
    async def scenario():
        gate = _slow_registration(monkeypatch, RuntimeError("虚构的写库失败"))
        both = [
            asyncio.create_task(runner.accept_analysis("key-registration", [], False, "jia"))
            for _ in range(2)
        ]
        await asyncio.sleep(0.2)
        gate.set()
        results = await asyncio.gather(*both, return_exceptions=True)
        return [type(r).__name__ for r in results]

    assert _play(scenario()) == ["RuntimeError"] * 2
    assert (runner._running, runner._inflight, runner.active_runs()) == ({}, {}, 0)
    assert _listed(_client()) == []


def test_half_written_registration_leaves_only_one_case_after_a_retry(model, monkeypatch):
    """登记的第二条写入失败：同一编号再来，不会多出一个接不下去的案件。"""

    async def scenario():
        await checkpoint.get_saver()
        conn, writes = checkpoint._conn, 0
        execute = conn.execute

        def fail_second_write(sql, *args):
            nonlocal writes
            writes += sql.startswith("INSERT") and ("run_meta" in sql or "analyze_keys" in sql)
            if writes == 2:
                writes += 1
                raise sqlite3.OperationalError("disk I/O error")
            return execute(sql, *args)

        monkeypatch.setattr(conn, "execute", fail_second_write)
        with pytest.raises(sqlite3.OperationalError):
            await runner.accept_analysis("key-half-written", _BODY["files"], False, "jia")
        await conn.commit()  # 共用一个连接：写成的那条会随别处的提交落盘
        run_id = await runner.accept_analysis("key-half-written", _BODY["files"], False, "jia")
        async with _async_client() as c:
            return run_id, await _finished(c, run_id)

    model.replies = [_fields(), CHECKED]
    run_id, case = _play(scenario())
    assert (case["run_id"], case["status"]) == (run_id, "review")
    assert [row["run_id"] for row in _listed(_client())] == [run_id]


def test_draining_lets_an_accepted_analysis_finish(model, monkeypatch):
    monkeypatch.setattr(runner, "_draining", False)
    model.replies = [_fields(), CHECKED]

    async def scenario():
        model.hold()
        async with _async_client() as c:
            run_id = (await _start(c)).json()["run_id"]
            drained = (await c.post("/drain")).json()
            refused = [await _start(c, "2"), await _reanalyze(c, run_id)]
            model.release()
            return drained, refused, await _finished(c, run_id), (await c.get("/busy")).json()

    drained, refused, case, busy = _play(scenario())
    assert drained == {"draining": True, "running": 1}
    assert refused[0].status_code == 503 and "系统正在更新" in refused[0].json()["detail"]
    assert (case["status"], busy["running"]) == ("review", 0)


# ── 每个账号最多同时两个 ─────────────────────────────────────────────────────


def test_third_analysis_is_refused_until_one_finishes(model):
    model.reply = _by_kind

    async def scenario():
        model.hold()
        async with _async_client() as c, _async_client("yi") as other:
            # 三个同时到：受理要等写库，不能因此都放进来
            results = await asyncio.gather(*(_start(c, n) for n in "123"))
            again = await _start(c, "123"[[r.status_code for r in results].index(200)])
            others = await _start(other, "4")
            listed = (await c.get("/api/cases")).json()
            model.release()
            for row in listed:
                await _finished(c, row["run_id"])
            refused_key = "123"[[r.status_code for r in results].index(429)]
            retried = await _start(c, refused_key)  # 同一份请求，不用重新上传
            done = await _finished(c, retried.json()["run_id"])
            await _finished(other, others.json()["run_id"])
            return results, again, others, listed, retried, done

    results, again, others, listed, retried, done = _play(scenario())
    assert sorted(r.status_code for r in results) == [200, 200, 429]
    [refused] = [r for r in results if r.status_code == 429]
    assert refused.json()["detail"] == "已有 2 个案件在分析，请等其中一个完成"
    assert again.status_code == 200  # 重复请求是接回，不算第三个
    assert others.status_code == 200  # 别的账号不受影响
    assert [r["status"] for r in listed] == ["analyzing", "analyzing"]  # 被拒的不留下案件
    assert (retried.status_code, done["status"]) == (200, "review")


def test_answering_a_breakpoint_takes_no_place_and_is_never_refused(model):
    c = _client()
    first, second = (_analyze(c, model, _retention())["run_id"] for _ in range(2))
    model.reply = _by_kind

    async def scenario():
        model.hold()
        async with _async_client() as c:
            def answer(run_id):
                body = {"run_id": run_id, "decisions": _ratio("95%"), "version": 0}
                return asyncio.create_task(c.post("/api/resume", json=body))

            answers = [answer(first)]
            await _until(lambda: model.waiting == 1)
            started = [await _start(c, n) for n in "12"]  # 正在作答的不占名额
            answers.append(answer(second))  # 名额满了照样能作答
            await _until(lambda: model.waiting == 4)
            model.release()
            for s in started:
                await _finished(c, s.json()["run_id"])
            return started, [await a for a in answers]

    started, answers = _play(scenario())
    assert [r.status_code for r in started] == [200, 200]
    assert [a.json()["status"] for a in answers] == ["review", "review"]


def test_reanalysis_takes_a_place(model):
    c = _client()
    run_id = _failed(c, model, [_FAULT])
    model.reply = _by_kind

    async def scenario():
        model.hold()
        async with _async_client() as c:
            assert (await _reanalyze(c, run_id)).status_code == 204
            started = [await _start(c, n) for n in "23"]
            model.release()
            await _finished(c, run_id)
            await _finished(c, started[0].json()["run_id"])
            again = await _start(c, "3")
            await _finished(c, again.json()["run_id"])
            return [r.status_code for r in (*started, again)]

    assert _play(scenario()) == [200, 429, 200]


def test_full_house_refuses_reanalysis(model):
    c = _client()
    run_id = _failed(c, model, [_FAULT])
    model.reply = _by_kind

    async def scenario():
        model.hold()
        async with _async_client() as c:
            started = [(await _start(c, n)).json()["run_id"] for n in "23"]
            refused = [await _reanalyze(c, run_id), await _start(c, "1")]  # 同一编号重试等于重新分析
            opened = (await c.get(f"/api/case/{run_id}")).json()
            model.release()
            for s in started:
                await _finished(c, s)
            return refused, opened

    refused, opened = _play(scenario())
    assert [r.status_code for r in refused] == [429, 429]
    assert (opened["status"], opened["can_reanalyze"]) == ("failed", True)


def test_without_accounts_there_is_no_limit(model, monkeypatch):
    # 本地开发、eval 未开启登录：没有账号可以分开计，不限制
    monkeypatch.setattr(config, "AUTH_ENABLED", False)
    model.reply = _by_kind

    async def scenario():
        model.hold()
        async with _async_client() as c:
            started = [await _start(c, n) for n in "123"]
            model.release()
            for s in started:
                await _finished(c, s.json()["run_id"])
            return [s.status_code for s in started]

    assert _play(scenario()) == [200, 200, 200]


# ── 重新分析 ──────────────────────────────────────────────────────────────────


def test_reanalysis_continues_the_same_case_without_repeating_finished_steps(model, monkeypatch):
    monkeypatch.setattr(config, "SNAPSHOT_ENABLED", True)
    body, ocr = _scan(monkeypatch)
    c = _client()
    run_id = _failed(c, model, [_fields(), _FAULT], body)  # 识别、抽取完，校验时出错
    [before] = _listed(c)
    snapshot = case_snapshot.load(run_id)
    pages = ocr.await_count
    assert pages == 2 and (before["status"], before["can_reanalyze"]) == ("failed", True)

    model.replies = [CHECKED]  # 只够剩下的一步：抽取再调一次模型就会取到它、随后不够用
    case = _play(_reanalyzed(run_id))
    assert (case["status"], case["can_reanalyze"], model.replies) == ("review", False, [])
    assert case["extracted_fields"]["defendant_name"]["value"] == DEFENDANT
    assert ocr.await_count == pages
    [after] = _listed(c)
    assert {k: after[k] for k in ("run_id", "created_at", "expires_at")} == {
        k: before[k] for k in ("run_id", "created_at", "expires_at")
    }
    assert case_snapshot.load(run_id) == snapshot
    assert _reanalyze(_client("yi"), run_id).status_code == 404  # 归属不变


def test_progress_and_logs_of_a_reanalysis_belong_to_the_case(model):
    c = _client()
    run_id = _failed(c, model, [_FAULT])
    model.replies = [_fields(), CHECKED]

    async def scenario():
        model.hold()
        async with _async_client() as c:
            assert (await _reanalyze(c, run_id)).status_code == 204
            await _until(lambda: model.waiting)
            progress = (await c.get(f"/api/case/{run_id}/progress")).json()
            model.release()
            await _finished(c, run_id)
            return progress

    progress = _play(scenario())
    assert (progress["active"], progress["stage"]) == (True, "字段抽取")
    events = [e for e in _events() if e["event"] in ("run_start", "reanalyze", "node", "run_pass")]
    assert {e["run_id"] for e in events} == {run_id}
    names = [e["event"] for e in events]
    # run_start 只记一次：用量统计以它计分析次数，审核时长以它为分析开始
    assert (names.count("run_start"), names.count("reanalyze"), names.count("run_pass")) == (1, 1, 1)
    assert [e["node"] for e in events if e["event"] == "node"].count("intake") == 1


def test_failed_again_can_be_tried_again(model):
    c = _client()
    run_id = _failed(c, model, [_FAULT])
    model.replies = [TimeoutError("虚构的超时原文")]
    case = _play(_reanalyzed(run_id))
    expected = ("failed", True, "模型响应超时")
    assert (case["status"], case["can_reanalyze"], case["failure"]) == expected
    model.replies = [_fields(), CHECKED]
    case = _play(_reanalyzed(run_id))
    assert (case["status"], case["failure"]) == ("review", None)
    assert len(_listed(c)) == 1


def test_analysis_cut_short_by_a_restart_can_be_reanalyzed(model):
    async def killed():
        model.hold()
        async with _async_client() as c:
            await _start(c)
            await _until(lambda: model.waiting)  # 事件循环随后关闭，分析半路停下

    _play(killed())
    asyncio.run(reset_graph())
    model.release()
    [row] = _listed(_client())
    assert (row["status"], row["can_reanalyze"]) == ("failed", True)
    assert _client().get(f"/api/case/{row['run_id']}").json()["failure"] is None
    model.replies = [_fields(), CHECKED]
    assert _play(_reanalyzed(row["run_id"]))["status"] == "review"


@pytest.mark.parametrize("dropped", [1, 8])
def test_killed_between_a_result_and_its_checkpoint_can_be_reanalyzed(model, monkeypatch, dropped):
    """一步的结果已写下、下一份 checkpoint 还没写：退掉 8 份就是停在抽取、结果已写下，不重新抽取。"""
    body, ocr = _scan(monkeypatch)
    c = _client()
    model.replies = [_fields(), CHECKED]
    run_id = c.post("/api/analyze", json=body).json()["run_id"]
    pages = ocr.await_count
    for _ in range(dropped):
        _drop_last_checkpoint()
    [row] = _listed(c)
    assert (row["status"], row["can_reanalyze"]) == ("failed", True)
    model.replies = [CHECKED] if dropped == 8 else []  # 差最后一份的：校验也已经写下
    case = _play(_reanalyzed(run_id))
    assert (case["status"], model.replies, ocr.await_count) == ("review", [], pages)
    assert case["extracted_fields"]["defendant_name"]["value"] == DEFENDANT


def test_reanalysis_may_stop_at_a_breakpoint_and_the_answer_may_fail(model):
    c = _client()
    run_id = _failed(c, model, [_FAULT])
    model.replies = [_retention()]
    case = _play(_reanalyzed(run_id))
    assert (case["status"], case["pending"]["field_keys"]) == ("pending", ["payable_ratio"])
    model.replies = [_FAULT]
    assert _answer(c, run_id, _ratio("95%"), version=0).status_code == 500
    [row] = _listed(c)
    assert (row["status"], row["can_reanalyze"]) == ("pending", False)  # 退回断点重新选，不是分析失败
    assert _reanalyze(c, run_id).status_code == 409
    model.replies = [CHECKED]
    done = _answer(c, run_id, _ratio("100%"), version=0).json()
    assert (done["status"], done["extracted_fields"]["payable_ratio"]["value"]) == ("review", "100%")


def test_joining_a_continuation_that_was_already_done_elsewhere(model, monkeypatch):
    """同一编号接着跑，受理前的核对发现别处已经分析完：两个请求都拿到这个案件，不报错。"""
    run_id = _failed(_client(), model, [_FAULT])

    async def scenario():
        gate = asyncio.Event()

        async def finished_elsewhere(*_a):
            await gate.wait()
            raise runner.CaseChanged(run_id)

        monkeypatch.setattr(runner, "_continue_analysis", finished_elsewhere)
        async with _async_client() as c:
            both = [asyncio.create_task(_start(c)) for _ in range(2)]
            await asyncio.sleep(0.2)
            gate.set()
            return [(await t).json() for t in both]

    assert _play(scenario()) == [{"run_id": run_id}] * 2


def test_only_one_of_two_simultaneous_reanalyses_runs(model):
    c = _client()
    run_id = _failed(c, model, [_FAULT])
    model.replies = [_fields(), CHECKED]  # 只够一处

    async def scenario():
        model.hold()
        async with _async_client() as c:
            both = await asyncio.gather(_reanalyze(c, run_id), _reanalyze(c, run_id))
            await _until(lambda: model.waiting)
            later = await _reanalyze(c, run_id)
            model.release()
            return both, later, await _finished(c, run_id)

    both, later, case = _play(scenario())
    assert sorted(r.status_code for r in both) == [204, 409]
    assert (later.status_code, later.json()["case"]["status"]) == (409, "analyzing")
    assert "已经在重新分析" in later.json()["detail"]
    assert case["status"] == "review"


def test_only_failed_cases_can_be_reanalyzed(model):
    c = _client()
    for fields, status in ((_fields(), "review"), (_conflict(), "pending")):
        case = _analyze(c, model, fields)
        assert case["can_reanalyze"] is False
        refused = _reanalyze(c, case["run_id"])  # 没有给模型准备回复：真跑了会报错
        assert (refused.status_code, refused.json()["case"]["status"]) == (409, status)


def test_reanalysis_only_for_the_owner_and_before_expiry(model, monkeypatch):
    c = _client()
    run_id = _failed(c, model, [_FAULT])
    for other in ("yi", "boss"):
        refused = _reanalyze(_client(other), run_id)
        assert refused.status_code == 404
        assert refused.json() == _reanalyze(_client(other), "0" * 32).json()
    assert _client(None).post(f"/api/case/{run_id}/reanalyze").status_code == 401
    monkeypatch.setattr(runner, "_draining", True)
    assert _reanalyze(c, run_id).status_code == 503
    monkeypatch.setattr(runner, "_draining", False)
    _age(run_id, 7.01)
    assert _reanalyze(c, run_id).status_code == 410


def test_case_without_saved_materials_can_only_be_uploaded_again(model):
    # 登记过，但连第一份 checkpoint 都没写下就被杀
    asyncio.run(checkpoint.record_run("e" * 32, "jia"))
    c = _client()
    [row] = _listed(c)
    assert (row["status"], row["can_reanalyze"]) == ("failed", False)
    assert c.get(f"/api/case/{'e' * 32}").json()["can_reanalyze"] is False
    refused = _reanalyze(c, "e" * 32)
    assert refused.status_code == 422 and "重新上传材料" in refused.json()["detail"]
    assert _listed(c)[0]["status"] == "failed"


def test_missing_scans_are_reported_not_skipped(model, monkeypatch):
    body, ocr = _scan(monkeypatch)
    c = _client()
    path = file_store.path(body["files"][0]["file_id"])
    halfway = _failed(c, model, [_FAULT], body)  # 停在抽取：后面几步还要读扫描件
    assert _listed(c)[0]["can_reanalyze"] is True
    # 换一个几乎跑完的：剩下的步骤不读原件，缺了也不影响
    almost = _failed(c, model, [_fields(), _FAULT], body, name="2")
    os.utime(path, (time.time() - 8 * 86400,) * 2)
    flags = {r["run_id"]: r["can_reanalyze"] for r in _listed(c)}
    assert flags == {halfway: False, almost: True}
    pages = ocr.await_count
    for refused in (_reanalyze(c, halfway), _start(c, "1", body)):
        assert refused.status_code == 422 and "扫描件已到期清除" in refused.json()["detail"]
    assert ocr.await_count == pages
    model.replies = [CHECKED]
    assert _play(_reanalyzed(almost))["status"] == "review"


# ── 失败后用同一请求编号重试 ─────────────────────────────────────────────────


@pytest.mark.parametrize("path", ["/api/analyze", "/api/analyze/start"], ids=["旧页面", "新页面"])
def test_retry_after_a_failure_continues_the_same_case(model, path):
    c = _client()
    run_id = _failed(c, model, [_fields(), _FAULT])
    model.replies = [CHECKED]  # 不重新抽取

    async def retry():
        async with _async_client() as c:
            res = await c.post(path, json=_BODY, headers=_key("1"))
            assert res.json()["run_id"] == run_id
            return await _finished(c, run_id)

    assert _play(retry())["status"] == "review"
    assert (len(_listed(c)), model.replies) == (1, [])


def test_retry_brings_back_materials_that_were_never_saved(model, monkeypatch):
    # 登记之后、第一份 checkpoint 之前失败：重试带来了材料，在同一个案件上从头分析
    broken = AsyncMock(side_effect=OSError("虚构的磁盘故障"))
    with monkeypatch.context() as m:
        m.setattr(runner, "get_graph", broken)
        with pytest.raises(OSError):
            _client().post("/api/analyze", json=_BODY, headers=_key("1"))
    c = _client()
    [row] = _listed(c)
    assert (row["status"], row["can_reanalyze"]) == ("failed", False)
    model.replies = [_fields(), CHECKED]

    async def retry():
        async with _async_client() as c:
            return await _finished(c, (await _start(c)).json()["run_id"])

    case = _play(retry())
    assert (case["run_id"], case["status"]) == (row["run_id"], "review")
    assert len(_listed(c)) == 1


# ── 保密 ──────────────────────────────────────────────────────────────────────


def test_failure_outside_the_nodes_is_logged_with_its_types(model, monkeypatch):
    """写进度库失败这类不在节点里的错误，没有节点出错的记录，只能看 analyze_failed 这一条。"""

    async def broken_steps(*_a, **_k):
        try:
            raise TimeoutError(f"虚构的写库超时，材料里写着{DEFENDANT}")
        except TimeoutError as e:
            raise RuntimeError("虚构的写库失败") from e

    async def scenario():
        saver = await checkpoint.get_saver()
        monkeypatch.setattr(saver, "aput", broken_steps)
        async with _async_client() as c:
            return await _finished(c, (await _start(c)).json()["run_id"])

    model.replies = [_fields(), CHECKED]
    assert _play(scenario())["status"] == "failed"
    [failed] = [e for e in _events() if e["event"] == "analyze_failed"]
    types = (failed["error"], failed["error_category"], failed["cause"])
    assert types == ("RuntimeError", "llm_timeout", "TimeoutError")
    assert not [e for e in _events() if e["event"] == "node" and e["outcome"] == "error"]
    assert "写库" not in json.dumps(failed, ensure_ascii=False)


def test_logs_have_no_names_or_reasons(model, caplog):
    c = _client()
    run_id = _failed(c, model, [_FAULT])
    model.replies = [_FAULT]
    _play(_reanalyzed(run_id))
    with open(run_log.RUN_LOG_PATH, encoding="utf-8") as f:
        log = f.read() + caplog.text
    assert [e["error"] for e in _events() if e["event"] == "analyze_failed"] == ["RuntimeError"] * 2
    assert not [s for s in (DEFENDANT, FILE, "模型故障") if s in log]
