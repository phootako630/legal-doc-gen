# 审核页改选本案合同（#640）：先选好新的，再把案件当前的全部材料从头重跑，成功才替换；没成功的，原案件和原来的选择都不变。
# 经 HTTP 接口走真实的图，打桩同 test_contract_choice.py，材料全部虚构。
import asyncio
import os
import sqlite3

import pytest

from app import config
from app.agent import checkpoint, nodes, runner
from app.agent.graph import reset_graph
from app.services import case_snapshot, file_store, run_log
from tests.supplement_case import (
    analyze,
    approval,
    events,
    fail,
    graph_values,
    materials,
    opened,
    play,
    result,
    staged,
    supplement,
    wait,
    word,
)
from tests.test_contract_choice import (
    DISPUTE,
    MAIN,
    ORDER1,
    ORDER2,
    _checks,
    _choose,
    _complaint,
    _materials,
    _src,
    _to_end,
    _value,
    _World,
)
from tests.test_my_cases import (
    _age,
    _answer,
    _async_client,
    _client,
    _generate,
    _listed,
    _save,
    _until,
)

pytestmark = pytest.mark.usefixtures("accounts")

MAIN_ORDERS = {"choice": "main_orders", "contract": MAIN, "orders": [ORDER1, ORDER2]}
ONLY_MAIN = {"choice": "single", "contract": MAIN}
ONLY_ORDER = {"choice": "single", "contract": ORDER1}
MERGE, UNSURE = {"choice": "merge"}, {"choice": "unsure"}
CHOICES = {"主合同加订单": MAIN_ORDERS, "只诉主合同": ONLY_MAIN, "只诉订单": ONLY_ORDER, "合并起诉": MERGE, "不确定": UNSURE}


@pytest.fixture
def world(monkeypatch, model) -> _World:
    world = _World(monkeypatch, model)
    world.fields = {"elevator_qty_by_approval": 5}
    return world


def _new(files: list[dict], answer: dict) -> dict:
    """新建案件，一开始就这样选，走到审核页。"""
    return _to_end(_choose(analyze(files), answer["choice"], answer.get("contract"), tuple(answer.get("orders", ()))))


def _post(case: dict, answer: object, user: str = "jia", version: int | None = None):
    body = {"version": case["version"] if version is None else version, "answer": answer}
    return _client(user).post(f"/api/case/{case['run_id']}/contract-choice", json=body)


def _rechoose(case: dict, answer: dict) -> dict:
    """改选并等到分析结束，返回案件（可能停在别的断点）。"""

    async def go():
        async with _async_client() as c:
            body = {"version": case["version"], "answer": answer}
            res = await c.post(f"/api/case/{case['run_id']}/contract-choice", json=body)
            assert res.status_code == 204, res.text
            return await wait(c, case["run_id"])

    return play(go())


def _rechoose_failing(world: _World, case: dict, answer: dict) -> dict:
    world.last_step = RuntimeError("虚构的模型故障")
    failed = _rechoose(case, answer)
    world.last_step = None
    return failed


def _refused(case: dict, answer: object, said: str) -> None:
    """不受理：写明原因，案件不变，也没有开始分析。"""
    before = opened(case["run_id"])
    res = _post(case, answer)
    assert res.status_code == 422 and said in res.json()["detail"], res.text
    assert opened(case["run_id"]) == before and not runner.is_running(case["run_id"])


_FAILURE_KEYS = ("supplement_failed", "supplement_failure", "failed_contract_choice")


def _stable(case: dict) -> dict:
    """改选没成功后原案件应当一样的部分，原来的选择在内。"""
    return {k: v for k, v in case.items() if k not in _FAILURE_KEYS}


# ── 结果等于一开始就这样选 ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "before, after", [(a, b) for a in CHOICES for b in CHOICES if a != b], ids=lambda name: name
)
def test_rechoosing_equals_choosing_it_from_the_start(world, before, after):
    files = _materials(world)
    case = _new(files, CHOICES[before])
    world.take_calls()
    world.prompts.clear()
    stopped = _rechoose(case, CHOICES[after])
    assert (stopped["pending"] or {}).get("kind") != "contract"  # 新的选择随重跑带进去，不停下来再问
    changed, prompts = _to_end(stopped), list(world.prompts)
    again = world.take_calls()
    assert changed["run_id"] == case["run_id"] and changed["contract_choice"] == CHOICES[after]

    world.prompts.clear()
    fresh = _new(files, CHOICES[after])
    # 字段、出处、校验结论、材料上的标记都相同，原来那份的条款和标记没有残留；每次提示词也逐字相同
    assert result(changed) == result(fresh)
    assert prompts == world.prompts
    assert _complaint(changed) == _complaint(fresh)
    # 原来识别过的页不再送，只识别原来没轮到的
    assert len(again) == len(set(again)) and not {(MAIN, n) for n in (1, 2, 3)} & set(again)


def test_page_gets_the_choice_and_the_contracts_to_choose_from(world):
    case = _new(_materials(world), MAIN_ORDERS)
    assert case["contract_choice"] == MAIN_ORDERS
    assert case["contract_options"] == [
        {"filename": MAIN, "is_scanned": True, "page_count": 6},
        {"filename": ORDER1, "is_scanned": False, "page_count": 1},
        {"filename": ORDER2, "is_scanned": False, "page_count": 1},
    ]
    never = _to_end(analyze([approval()]))
    assert (never["contract_choice"], never["contract_options"], never["edits_before_choice"]) == (None, [], {})


def test_merge_is_honoured_even_if_the_number_becomes_clear(world):
    """
    上次有一页没认出，认不准才问的；重跑时认出了，按编号只认得出其中一份。律师改选合并起诉，不能按编号只取那一份。之后再补充材料
    也一样；第一次就答不确定的仍按编号认，见 test_contract_choice.test_lawyers_contract_stands_even_if_the_number_becomes_clear。
    """
    world.fail = {("买卖合同.pdf", 1)}
    case = _new(
        [approval(), world.contract(), world.contract("买卖合同.pdf", no="XX9000051")],
        {"choice": "single", "contract": "买卖合同.pdf"},
    )
    world.fail = set()
    for changed in (lambda: _rechoose(case, MERGE), lambda: supplement(case["run_id"], add=[word("说明.docx")])):
        done = _to_end(changed())
        assert done["contract_choice"] == MERGE and _value(done, "payment_clause_text") is None
        assert done["contract_unclear"]["contracts"] == ["安装合同.pdf", "买卖合同.pdf"]
        assert "律师选了「几份合同合并起诉」" in _src(done, "payment_clause_text")
        assert not any(f.get("other_contract") for f in graph_values(case["run_id"])["files"])


# ── 没成功：原案件和原来的选择都不变 ─────────────────────────────────────────


def test_failure_keeps_the_case_and_says_which_choice_failed(world, monkeypatch):
    monkeypatch.setattr(config, "SNAPSHOT_ENABLED", True)
    monkeypatch.setattr(runner, "lawyer_reason", lambda _exc: "模型服务繁忙")
    case = _new(_materials(world), UNSURE)
    snapshot = case_snapshot.load(case["run_id"])
    failed = _rechoose_failing(world, case, MAIN_ORDERS)
    assert _stable(failed) == _stable(case) and failed["contract_choice"] == UNSURE
    assert [failed[k] for k in _FAILURE_KEYS] == [True, "模型服务繁忙", MAIN_ORDERS]
    [listed] = _listed(_client())
    assert (listed["supplement_failed"], listed["failed_contract_choice"]) == (True, MAIN_ORDERS)
    assert case_snapshot.load_current(case["run_id"]) == snapshot

    done = _to_end(_rechoose(failed, MAIN_ORDERS))  # 版本没变，直接再试
    assert done["contract_choice"] == MAIN_ORDERS and [done[k] for k in _FAILURE_KEYS] == [False, None, None]
    assert case_snapshot.load(case["run_id"])["decisions"][0]["answers"] == {"case_contract": MAIN_ORDERS}


def _running(model, case: dict, answer: dict, meanwhile):
    """改选的分析停在模型调用时，做 meanwhile(client)。"""

    async def go():
        model.hold()
        async with _async_client() as c:
            body = {"version": case["version"], "answer": answer}
            assert (await c.post(f"/api/case/{case['run_id']}/contract-choice", json=body)).status_code == 204
            await _until(lambda: model.waiting)
            return await meanwhile(c)

    return play(go())


def test_restart_in_the_middle_keeps_the_case(world, model):
    case = _new(_materials(world), UNSURE)

    async def killed(_client):
        pass

    _running(model, case, MAIN_ORDERS, killed)
    model._gate = None
    asyncio.run(reset_graph())
    runner._running.clear()  # 新进程里没有进行中的分析
    runner.supplement_failures.clear()
    after = opened(case["run_id"])
    assert _stable(after) == _stable(case)
    assert [after[k] for k in _FAILURE_KEYS] == [True, None, MAIN_ORDERS]
    assert _to_end(_rechoose(after, MAIN_ORDERS))["contract_choice"] == MAIN_ORDERS


def test_case_expiring_during_the_rerun_discards_the_new_result(world, model):
    case = _new(_materials(world), UNSURE)

    async def expired(c):
        task = runner._running[case["run_id"]].task
        await checkpoint._conn.execute("UPDATE run_meta SET created_at = 0")
        await checkpoint._conn.commit()
        model.release()
        await task
        return (await checkpoint.load_run(case["run_id"])).answers, await c.get(f"/api/case/{case['run_id']}")

    answers, res = _running(model, case, MAIN_ORDERS, expired)
    assert answers[0]["answers"] == {"case_contract": UNSURE} and res.status_code == 404
    assert [e["result"] for e in events("supplement_done")] == ["expired"]


@pytest.mark.parametrize("how", ["没有问", "又停下来问"])
def test_result_that_did_not_use_the_new_choice_is_not_swapped_in(world, monkeypatch, how):
    """万一重跑时没按新的选择走，算没成功：换进去的话，律师会以为结果是按新选择来的。"""
    case = _new(_materials(world), UNSURE)
    ask = nodes.contract_pending

    def other_question(*args):
        return None if how == "没有问" else {**ask(*args), "contracts": []}

    monkeypatch.setattr(nodes, "contract_pending", other_question)
    failed = _rechoose(case, MAIN_ORDERS)
    assert _stable(failed) == _stable(case) and failed["failed_contract_choice"] == MAIN_ORDERS


# ── 上次补充材料没有成功 ─────────────────────────────────────────────────────


@pytest.mark.parametrize("change", ["加了材料", "去掉了材料", "改了类型"])
def test_unfinished_supplement_is_finished_first(world, change):
    """不能悄悄漏掉那次的材料，也不能把它们当成不要了。"""
    case = _new([*_materials(world), word("甲.docx")], UNSURE)
    extra = world.report(1)
    given = {"加了材料": {"add": [extra]}, "去掉了材料": {"drop": {"甲.docx"}}, "改了类型": {"retype": {"甲.docx": "补充协议"}}}
    failed = fail(world, case["run_id"], **given[change])
    assert failed["failed_contract_choice"] is None
    listed = materials(case["run_id"])
    _refused(failed, MAIN_ORDERS, "请先到「补充材料」里重新分析")
    assert materials(case["run_id"]) == listed and staged(extra) == [True]
    # 照着做：先补充成功，再改选，那次的材料都用上了
    done = _to_end(_rechoose(_to_end(supplement(case["run_id"])), MAIN_ORDERS))
    assert done["contract_choice"] == MAIN_ORDERS
    names = [m["filename"] for m in materials(case["run_id"])["materials"]]
    assert ("1号梯报告.pdf" in names, "甲.docx" in names) == (change == "加了材料", change != "去掉了材料")


def test_unfinished_supplement_without_any_change_is_no_obstacle(world):
    case = _new(_materials(world), UNSURE)
    extra = world.report(1)
    fail(world, case["run_id"], add=[extra])
    failed = fail(world, case["run_id"], drop={"1号梯报告.pdf"})  # 又去掉了，与案件现在的材料相同
    assert _to_end(_rechoose(failed, MAIN_ORDERS))["contract_choice"] == MAIN_ORDERS
    assert staged(extra) == [False]  # 两次都没成功的那份，成功后照样删掉


def test_supplement_after_a_failed_choice_uses_the_old_choice(world):
    """页面写明仍按原来的选择；材料一份不少，补充成功后不再提改选没成功。"""
    case = _new(_materials(world), UNSURE)
    before = materials(case["run_id"])
    failed = _rechoose_failing(world, case, MAIN_ORDERS)
    assert materials(case["run_id"]) == before
    done = _to_end(supplement(failed["run_id"], add=[word("说明.docx")]))
    assert done["contract_choice"] == UNSURE and [done[k] for k in _FAILURE_KEYS] == [False, None, None]
    assert _value(done, "dispute_clause_text") is None
    assert _to_end(_rechoose(done, MAIN_ORDERS))["contract_choice"] == MAIN_ORDERS


# ── 不受理的 ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("now, again", [
    (MAIN_ORDERS, {**MAIN_ORDERS, "orders": [ORDER2, ORDER1]}),
    (MAIN_ORDERS, {**MAIN_ORDERS, "orders": [ORDER1, ORDER2, ORDER1]}),
    (ONLY_MAIN, {**ONLY_MAIN, "orders": []}),
    (UNSURE, {**UNSURE, "contract": MAIN}),
    (MERGE, MERGE),
])
def test_same_choice_is_not_analyzed_again(world, now, again):
    case = _new(_materials(world), now)
    world.prompts.clear()
    _refused(case, again, "和原来的选择相同")
    assert world.prompts == []


@pytest.mark.parametrize("answer, said", [
    (None, "没有收到"),
    ({"choice": "主合同"}, "没有收到"),
    ({"choice": "single"}, "请选择本案诉的是哪一份合同"),
    ({"choice": "single", "contract": "审批表.docx"}, "不在这个案件的材料里"),
    ({"choice": "main_orders", "contract": MAIN}, "至少选择一份订单"),
    ({"choice": "main_orders", "contract": MAIN, "orders": [MAIN]}, "不能既是主合同又是订单"),
])
def test_invalid_choice_is_refused(world, answer, said):
    _refused(_new(_materials(world), UNSURE), answer, said)


def test_case_that_was_not_asked_is_refused(world):
    _refused(_to_end(analyze([approval(), world.contract()])), UNSURE, "没有问过本案是哪份合同")
    # 问过，但之后去掉了两份，现在的结果没用上当时的选择：不再显示，也不能改选
    case = _new(_materials(world), MAIN_ORDERS)
    left = _to_end(supplement(case["run_id"], drop={ORDER1, ORDER2}))
    assert left["status"] == "review" and (left["contract_choice"], left["contract_options"]) == (None, [])
    _refused(left, UNSURE, "没有问过本案是哪份合同")


def test_case_changed_elsewhere_or_running_is_refused(world, model):
    case = _new(_materials(world), UNSURE)
    assert _save(_client(), case["run_id"], case["version"], {"contract_no": "XX-改"}).status_code == 200
    stale = _post(case, MAIN_ORDERS)
    assert stale.status_code == 409 and "在别处改过" in stale.json()["detail"]
    assert stale.json()["case"]["edits"] == {"contract_no": "XX-改"}
    case = opened(case["run_id"])

    async def again(c):
        res = await c.post(f"/api/case/{case['run_id']}/contract-choice", json={"version": case["version"], "answer": MERGE})
        model.release()
        return res, await wait(c, case["run_id"])

    running, done = _running(model, case, MAIN_ORDERS, again)
    assert running.status_code == 409 and "正在分析" in running.json()["detail"]
    assert (running.json()["case"]["status"], running.json()["case"]["supplementing"]) == ("analyzing", True)
    assert _to_end(done)["contract_choice"] == MAIN_ORDERS


def test_others_expired_and_unfinished_cases_are_refused(world, model):
    case = _new(_materials(world), UNSURE)
    assert _post(case, MAIN_ORDERS, user="yi").status_code == 404
    assert _post({**case, "run_id": "0" * 32}, MAIN_ORDERS).status_code == 404
    _age(case["run_id"], config.CASE_RETENTION_DAYS + 1)
    assert _post(case, MAIN_ORDERS).status_code == 410

    def broken_model(*_args, **_kwargs):
        raise RuntimeError("虚构的模型故障")

    model.reply = broken_model
    assert _client().post("/api/analyze", json={"files": [approval()], "internet_allowed": True}).status_code == 500
    [broken] = [c for c in _listed(_client()) if c["status"] == "failed"]
    res = _post({"run_id": broken["run_id"], "version": 0}, UNSURE)
    assert res.status_code == 422 and res.json()["detail"] == "这个案件还没有分析成功，不能改选本案合同"


def test_missing_scan_is_refused_like_a_supplement(world):
    files = _materials(world)
    case = _new(files, UNSURE)
    os.remove(os.path.join(file_store.UPLOAD_DIR, files[1]["file_id"]))
    _refused(case, MAIN_ORDERS, f"《{MAIN}》的扫描件已到期清除，请在「补充材料」里去掉这一份")


# ── 律师的修改、其他断点、之后的补充与生成 ───────────────────────────────────


def test_edits_are_kept_and_listed_for_checking(world):
    case = _new(_materials(world), ONLY_ORDER)
    edits = {"payment_clause_text": "虚构订单写的付款条款", "contract_no": "XX-改"}
    _save(_client(), case["run_id"], case["version"], edits)
    done = _to_end(_rechoose(opened(case["run_id"]), MAIN_ORDERS))
    assert done["edits"] == done["edits_before_choice"] == edits
    changes = {c["key"]: c for c in done["supplement_changes"]}
    assert changes["dispute_clause_text"]["new"] == DISPUTE
    assert changes["payment_clause_text"]["lawyer_value"] == "虚构订单写的付款条款"
    # 改选之后改的不算；又补充材料的接着提醒，只列改选之前改过的
    later = {**edits, "project_site": "虚构市虚构路1号"}
    _save(_client(), case["run_id"], done["version"], later)
    done = _to_end(supplement(case["run_id"], add=[word("说明.docx")]))
    assert (done["edits"], done["edits_before_choice"]) == (later, edits)
    # 生成过起诉状就算核对过了，之后再补充也不再提
    assert _generate(_client(), done).status_code == 200
    assert opened(case["run_id"])["edits_before_choice"] == {}
    assert _to_end(supplement(case["run_id"], add=[word("说明二.docx")]))["edits_before_choice"] == {}


def test_edits_are_still_listed_when_the_question_is_no_longer_needed(world):
    """改选之后去掉订单，只剩主合同，不用再选；按订单改的条款还在，照样要核对。"""
    case = _new(_materials(world), ONLY_ORDER)
    edits = {"payment_clause_text": "虚构订单写的付款条款"}
    _save(_client(), case["run_id"], case["version"], edits)
    _to_end(_rechoose(opened(case["run_id"]), MAIN_ORDERS))
    done = _to_end(supplement(case["run_id"], drop={ORDER1, ORDER2}))
    assert done["contract_choice"] is None
    assert done["edits"] == done["edits_before_choice"] == edits


@pytest.mark.parametrize(
    ("before", "generated", "expected"),
    [
        (None, None, {}),
        ({"fields": {}, "finished": True, "edits": {"contract_no": "XX-改"}}, None, {}),
        ({"edits_before_choice": {"contract_no": "XX-改"}}, None, {"contract_no": "XX-改"}),
        ({"edits_before_choice": {"contract_no": "XX-改"}}, 2, {}),
    ],
    ids=["没补充过", "旧数据没有这个键", "改选过", "生成过起诉状"],
)
def test_edits_to_check_on_the_record(before, generated, expected):
    record = checkpoint.RunRecord(
        run_id="a" * 32, created_at=0, owner=None, version=2, edits={}, generated_version=generated, before_supplement=before
    )
    assert record.edits_before_choice == expected


def _two_questions(world: _World) -> dict:
    """只诉安装合同（4 台）：验收报告 1 台对不上，问台数；再问质保金。两个都答了。"""
    world.fields = {"retention_ratio": "5%"}
    files = [approval(), world.contract(no="XX9000058"), world.contract("买卖合同.pdf", no="XX9000059", qty=9), world.report(1)]
    case = _choose(analyze(files), "single", "安装合同.pdf")
    assert case["pending"]["field_keys"] == ["elevator_qty"]
    case = _answer(_client(), case["run_id"], {"elevator_qty": "4"}, version=case["version"]).json()
    assert case["pending"]["field_keys"] == ["payable_ratio"]
    return _answer(_client(), case["run_id"], {"payable_ratio": "95%"}, version=case["version"]).json()


def test_changed_questions_are_asked_again_and_the_rest_are_kept(world):
    case = _two_questions(world)
    _save(_client(), case["run_id"], case["version"], {"elevator_qty": "3"})
    asked = _rechoose(opened(case["run_id"]), {"choice": "single", "contract": "买卖合同.pdf"})
    # 合同台数变了：台数重新问，写明之前定的；停在这里时新的选择已经换进来了
    assert asked["pending"]["field_keys"] == ["elevator_qty"] and "合同约定 9 台" in asked["pending"]["question"]
    assert asked["pending"]["previous_values"] == {"elevator_qty": "3"}
    assert asked["contract_choice"] == {"choice": "single", "contract": "买卖合同.pdf"}
    done = _answer(_client(), case["run_id"], {"elevator_qty": "9"}, version=asked["version"]).json()
    # 质保金的问题没变，沿用；重新答过的那一栏不用再核对
    assert done["status"] == "review" and _value(done, "payable_ratio") == "95%" and _value(done, "elevator_qty") == "9"
    assert done["edits"] == done["edits_before_choice"] == {}


def test_later_supplement_keeps_the_latest_choice(world):
    case = _to_end(_rechoose(_new(_materials(world), UNSURE), MAIN_ORDERS))
    kept = _to_end(supplement(case["run_id"], add=[world.report(1)]))
    assert kept["contract_choice"] == MAIN_ORDERS and _value(kept, "dispute_clause_text") == DISPUTE
    assert "读到 2 张订单" in _checks(kept)["order_amount"]["message"]
    back = _to_end(_rechoose(kept, UNSURE))
    assert _to_end(supplement(case["run_id"], add=[word("说明.docx")]))["contract_choice"] == back["contract_choice"] == UNSURE
    asked = supplement(case["run_id"], drop={ORDER2})
    assert asked["pending"]["kind"] == "contract" and asked["pending"]["previous_values"] == {"case_contract": "不确定"}
    assert asked["contract_choice"] is None


def test_generated_case_goes_back_to_review(world):
    case = _new(_materials(world), UNSURE)
    assert _generate(_client(), case).status_code == 200
    done = _to_end(_rechoose(opened(case["run_id"]), MAIN_ORDERS))
    assert (done["status"], done["generated_version"], done["generated_before_supplement"]) == ("review", None, True)
    assert _generate(_client(), done).status_code == 200
    assert opened(case["run_id"])["generated_before_supplement"] is False


# ── 其他 ─────────────────────────────────────────────────────────────────────


def test_log_says_it_was_a_choice_and_names_nothing(world):
    _rechoose(_new(_materials(world), UNSURE), MAIN_ORDERS)
    [started] = events("supplement")
    assert started["rechosen"] is True and (started["kept"], started["added"], started["removed"]) == (4, 0, 0)
    with open(run_log.RUN_LOG_PATH, encoding="utf-8") as f:
        log = f.read()
    assert not [name for name in ("虚构主合同", "虚构订单", "main_orders") if name in log]


def test_case_saved_before_the_upgrade(world):
    """旧库的登记表没有 choice 这一列：升级后照样列出没成功的补充，也能改选。"""
    case = _new(_materials(world), UNSURE)
    fail(world, case["run_id"])
    asyncio.run(reset_graph())
    with sqlite3.connect(config.CHECKPOINT_DB_PATH) as con:
        con.execute("ALTER TABLE supplements DROP COLUMN choice")
    old = opened(case["run_id"])
    assert (old["supplement_failed"], old["failed_contract_choice"]) == (True, None)
    assert _to_end(_rechoose(old, MAIN_ORDERS))["contract_choice"] == MAIN_ORDERS
