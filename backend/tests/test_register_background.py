# 后台分析（#373）时的起诉登记表（#392）：分析中、分析失败、重新分析、满两个被拒的案件，开始时间、状态、到期时间都对。
# 经 HTTP 接口测，同 test_register。账号、名称、编号均为虚构。
import pytest

from app import config
from app.agent import checkpoint, runner
from app.services import register_store
from tests.conftest import CHECKED
from tests.test_background_analysis import (
    _FAULT,
    _by_kind,
    _failed,
    _finished,
    _reanalyze,
    _reanalyzed,
    _start,
)
from tests.test_my_cases import (
    _age,
    _async_client,
    _client,
    _fields,
    _generate,
    _listed,
    _play,
    _until,
)
from tests.test_register import (  # noqa: F401
    NO,
    OTHER_NO,
    _add,
    _day,
    _entries,
    _purge,
    launched,
)


async def _row(boss) -> tuple[str, float | None, float | None]:
    """登记表上唯一一条登记的状态、开始时间、生成时间。"""
    reg = (await boss.get("/api/register")).json()
    assert reg["synced"] is True
    [e] = reg["entries"]
    return e["status"], e["started_at"], e["generated_at"]


def _brief():
    """抄进登记库的唯一一个案件。"""
    view = register_store.load_view()
    [case] = [c for cases in view.assigned.values() for c in cases] + view.unmatched
    return case


def test_entry_follows_an_analysis_running_in_the_background(model):
    _add()

    def reply(*_a, json_mode: bool = False, **_k):
        """抽取完字段就再停住：停在后面一步时，编号已经读得出。"""
        if json_mode:
            model.hold()
        return _fields(contract_no=NO) if json_mode else CHECKED

    model.reply = reply

    async def scenario():
        model.hold()
        async with _async_client() as c, _async_client("boss") as boss:
            run_id = (await _start(c)).json()["run_id"]
            await _until(lambda: model.waiting)
            unread = await _row(boss)
            model.release()
            # 抽取放行后停在校验：旧的那次等待结束、新的开始
            await _until(lambda: model._gate and not model._gate.is_set() and model.waiting)
            running = await _row(boss)
            [listed] = (await c.get("/api/cases")).json()
            model.release()
            case = await _finished(c, run_id)
            return unread, running, listed, case, await _row(boss)

    unread, running, listed, case, finished = _play(scenario())
    assert unread == ("not_started", None, None)  # 编号还没读出来，对不上
    assert listed["status"] == "analyzing"
    assert running == finished == ("in_progress", listed["created_at"], None)
    assert _brief().expires_at == listed["expires_at"]
    assert _generate(_client(), case, version=0).status_code == 200
    assert _entries()[0]["status"] == "generated"


@pytest.mark.parametrize(
    ("before", "failed_as", "after"),
    [
        ([_FAULT], "not_started", [_fields(contract_no=NO), CHECKED]),  # 抽取时失败：编号还没读出来
        ([_fields(contract_no=NO), _FAULT], "in_progress", [CHECKED]),  # 抽取完才失败
    ],
)
def test_reanalyzed_case_keeps_its_start_and_expiry(model, before, failed_as, after):
    """失败时抄过一遍的，重新分析后版本号没变，也要抄到新内容；开始和到期都从第一次发起算起。"""
    _add(days_ago=4)
    c = _client()
    run_id = _failed(c, model, before)
    _age(run_id, 3)
    [listed] = _listed(c)
    assert (listed["status"], _entries()[0]["status"]) == ("failed", failed_as)
    assert _brief().expires_at == listed["expires_at"]

    model.replies = [*after]
    case = _play(_reanalyzed(run_id))
    [e] = _entries()
    assert (e["status"], e["started_at"]) == ("in_progress", listed["created_at"])
    assert _brief().expires_at == listed["expires_at"]
    assert listed["expires_at"] == listed["created_at"] + config.CASE_RETENTION_DAYS * 86400

    assert _generate(c, case, version=0).status_code == 200
    [e] = _entries()
    assert (e["status"], e["started_at"]) == ("generated", listed["created_at"])


def test_case_expiring_during_reanalysis_is_shown_as_expired(model):
    """重新分析不延长保留期：跑着时到期照常清除，登记表留下已抄的，不再变。"""
    _add(days_ago=9)
    c = _client()
    run_id = _failed(c, model, [_fields(contract_no=NO), _FAULT])
    _age(run_id, 6.9)
    assert _entries()[0]["status"] == "in_progress"
    model.reply = _by_kind

    async def scenario():
        model.hold()
        async with _async_client() as c, _async_client("boss") as boss:
            assert (await _reanalyze(c, run_id)).status_code == 204
            await _until(lambda: model.waiting)
            await checkpoint._conn.execute("UPDATE run_meta SET created_at = created_at - 86400")
            await checkpoint._conn.commit()
            await runner.purge_expired_cases()
            purged = await _row(boss)
            task = runner._running[run_id].task
            model.release()
            await task
            return purged, await _row(boss)

    purged, later = _play(scenario())
    assert purged == later and purged[0] == "expired" and purged[1]
    _purge()  # 流程在清除之后又写下的内容，下一次清掉；登记表不受影响
    assert _entries()[0]["status"] == "expired"


def test_refused_analysis_leaves_no_trace_until_it_is_accepted(model):
    """没有排队：同时满两个时第三个直接被拒，不留下案件；再点一次受理了，从受理时算开始。"""
    _add()
    texts = iter([OTHER_NO, OTHER_NO, NO])
    model.reply = lambda *_a, json_mode=False, **_k: (
        _fields(contract_no=next(texts)) if json_mode else CHECKED
    )

    async def scenario():
        model.hold()
        async with _async_client() as c, _async_client("boss") as boss:
            started = [await _start(c, n) for n in "123"]
            refused = await _row(boss)
            model.release()
            for s in started[:2]:
                await _finished(c, s.json()["run_id"])
            run_id = (await _start(c, "3")).json()["run_id"]
            await _finished(c, run_id)
            cases = (await c.get("/api/cases")).json()
            [accepted] = [row for row in cases if row["run_id"] == run_id]
            return [s.status_code for s in started], refused, accepted, await _row(boss)

    codes, refused, accepted, row = _play(scenario())
    assert codes == [200, 200, 429]
    assert refused == ("not_started", None, None)
    assert row == ("in_progress", accepted["created_at"], None)
