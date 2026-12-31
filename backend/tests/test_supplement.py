# 补充材料（#598）：在原案件里增加、去掉材料或改类型后从头重跑，结果等于一次传齐，成功才替换，失败时原案件不变。
# 经 HTTP 接口测，见 supplement_case.py；识别额度、停在哪一页见 test_supplement_ocr.py。材料、名称均为虚构。
import asyncio
import json
import os
import sqlite3
import time
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from langgraph.graph.state import CompiledStateGraph

from app import config
from app.agent import checkpoint, runner, supplement_swap
from app.agent.graph import reset_graph
from app.services import case_snapshot, derived_fields, file_store, run_log
from app.services.doc_types import UNREAD_TYPE
from app.services.supplement_changes import system_values
from tests import supplement_case as sc
from tests.supplement_case import (
    DEFENDANT,
    World,
    analyze,
    approval,
    contract_pages,
    events,
    fail,
    materials,
    opened,
    play,
    post,
    report_text,
    request,
    result,
    staged,
    supplement,
    word,
)
from tests.test_my_cases import (
    EDITED,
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

_DOWN = RuntimeError("虚构的模型故障")
_NEW_KEYS = ("supplement_failed", "supplement_failure", "supplement_changes", "generated_before_supplement")


@pytest.fixture
def world(monkeypatch, model) -> World:
    return World(monkeypatch, model)


def _partial(world: World) -> tuple[list[dict], list[dict]]:
    """合同 4 台、先传 2 份报告（停在台数断点），和漏传的 2 份。"""
    return [approval(), world.contract(), world.report(1), world.report(2)], [world.report(3), world.report(4)]


def _asked(case: dict) -> list[str]:
    assert case["status"] == "pending", case["status"]
    return case["pending"]["field_keys"]


def _db(sql: str, *args) -> list[tuple]:
    asyncio.run(reset_graph())
    with sqlite3.connect(config.CHECKPOINT_DB_PATH) as con:
        return con.execute(sql, args).fetchall()


def _threads() -> set[str]:
    return {row[0] for row in _db("SELECT thread_id FROM checkpoints UNION SELECT thread_id FROM writes")}


def _stable(case: dict) -> dict:
    """补充没成功后原案件应当一样的部分。"""
    return {k: v for k, v in case.items() if k not in _NEW_KEYS}


# ── 结果等于一次传齐 ─────────────────────────────────────────────────────────


def test_adding_the_missing_reports_equals_uploading_everything_at_once(world):
    first, missing = _partial(world)
    case = analyze(first)
    run_id = case["run_id"]
    assert _asked(case) == ["elevator_qty"] and "合同约定 4 台，验收报告 2 台" in case["pending"]["question"]
    before = _listed(_client())[0]
    read = world.take_calls()
    assert len(read) == len(set(read)) == 14  # 台数对不上，补读了合同全部 12 页

    world.prompts.clear()
    done = supplement(run_id, add=missing)
    supplement_prompts = list(world.prompts)
    assert done["run_id"] == run_id and done["status"] == "review"
    assert done["extracted_fields"]["elevator_qty"]["value"] == 4
    assert world.take_calls() == [("3号梯报告.pdf", 1), ("4号梯报告.pdf", 1)]  # 已识别的一页也没再送

    # 与一次传齐相同：每次提示词逐字相同（第一次抽取看不到上次识别的文字），案件详情与材料文字相同
    world.prompts.clear()
    full = analyze([*_partial(world)[0], *_partial(world)[1]])
    assert supplement_prompts == world.prompts
    assert result(done) == result(full)
    after = _listed(_client())[1]
    assert {k: after[k] for k in ("run_id", "created_at", "expires_at")} == {
        k: before[k] for k in ("run_id", "created_at", "expires_at")
    }
    assert "ocr_done" not in sc.graph_values(full["run_id"])


def test_clearer_copy_replacing_the_contract_is_recognized(world):
    """两份合同认不准本案那一份；去掉旧的、换成更清楚的，就认得准。"""
    blurred = world.scan("旧安装合同.pdf", "合同", {n: "" if n > 1 else "模糊" for n in range(1, 4)})
    other = world.contract("买卖合同.pdf", no="XX9000051")
    scans = [approval(), blurred, other]
    case = analyze(scans)
    assert case["contract_unclear"]
    world.take_calls()
    done = supplement(case["run_id"], add=[world.contract("安装合同.pdf")], drop={"旧安装合同.pdf"})
    assert done["contract_unclear"] is None
    assert done["extracted_fields"]["elevator_qty_by_contract"]["value"] == "4"
    assert {name for name, _ in world.take_calls()} == {"安装合同.pdf"}
    full = analyze([approval(), world.contract("买卖合同.pdf", no="XX9000051"), world.contract("安装合同.pdf")])
    assert result(done) == result(full)


def test_changing_a_type_reruns_without_reading_the_pages_again(world):
    wrong = {**world.report(1), "identified_type": "合同"}
    case = analyze([approval(), world.contract(qty=1), wrong])
    world.take_calls()
    done = supplement(case["run_id"], retype={"1号梯报告.pdf": "验收报告"})
    assert done["extracted_fields"]["elevator_qty"]["value"] == 1
    # 上次当合同识别过它的第 1 页，这次当验收报告读，直接用；合同上次没往后读，这次才读
    assert ("1号梯报告.pdf", 1) not in world.take_calls()
    full = analyze([approval(), world.contract(qty=1), world.report(1)])
    assert result(done) == result(full)


_MARK = "结算书独有的虚构字样"


def _settlement(world: World, kind: str) -> dict:
    """一份结算资料，先被当成别的类型：扫描的验收报告（数得出 1 台）、扫描的合同（编号是另一份的），或文字版的其他材料。"""
    if kind == "未知":
        return word("结算书.docx", text=f"{_MARK}，审定台数 9 台")
    pages = {1: report_text(9)} if kind == "验收报告" else contract_pages(qty=9, no="XX9000059", total=4)
    return world.scan("结算书.pdf", kind, {n: f"{text}{_MARK}" for n, text in pages.items()})


def _never_read(world: World, case: dict) -> None:
    """提示词、案件详情、图里的材料文字都没有它的内容。Word 的文字是上传时就有的，仍留在材料里，只是不取用。"""
    shown, files = result(case)
    scanned = [f for f in files if f.get("is_scanned")]
    assert _MARK not in "".join(world.prompts) + json.dumps([shown, scanned], ensure_ascii=False)


@pytest.mark.parametrize("kind", ["验收报告", "合同", "未知"])
def test_material_changed_to_the_unread_type_and_back(world, kind):
    settlement = _settlement(world, kind)
    first = analyze([approval(), world.contract(qty=2), world.report(1), settlement])
    run_id, name, at_first = first["run_id"], settlement["filename"], result(first)
    recognized = {page for page in world.take_calls() if page[0] == name}
    assert bool(recognized) == settlement.get("is_scanned", False)
    first_prompts = list(world.prompts)
    assert kind != "未知" or _MARK in first_prompts[0]

    # 改成不读的一类：与一次传齐时就是这一类相同，它的内容哪里都没有
    world.prompts.clear()
    unread = supplement(run_id, retype={name: UNREAD_TYPE})
    prompts = list(world.prompts)
    _never_read(world, unread)
    assert not {page for page in world.take_calls() if page[0] == name}
    unread_at_once = {**_settlement(world, kind), "identified_type": UNREAD_TYPE}
    world.prompts.clear()
    full = analyze([approval(), world.contract(qty=2), world.report(1), unread_at_once])
    assert (result(unread), prompts) == (result(full), world.prompts)
    assert result(unread) != at_first

    # 改回来：与最初相同，以前识别过的页还记着，不再送识别
    world.take_calls()
    world.prompts.clear()
    back = supplement(run_id, retype={name: kind})
    assert (result(back), world.prompts) == (at_first, first_prompts)
    assert not recognized & set(world.take_calls())


@pytest.mark.parametrize("kind", ["验收报告", "合同", "未知"])
def test_added_material_of_the_unread_type_is_not_read(world, kind):
    added = {**_settlement(world, kind), "identified_type": UNREAD_TYPE}
    run_id = analyze([approval(), world.contract(qty=1), world.report(1)])["run_id"]
    world.take_calls()
    world.prompts.clear()
    done = supplement(run_id, add=[added])
    prompts = list(world.prompts)
    _never_read(world, done)
    assert world.take_calls() == [] and done["extracted_fields"]["elevator_qty"]["value"] == 1
    world.prompts.clear()
    again = {**_settlement(world, kind), "identified_type": UNREAD_TYPE}
    full = analyze([approval(), world.contract(qty=1), world.report(1), again])
    assert (result(done), prompts) == (result(full), world.prompts)


def test_same_name_is_numbered_and_the_kept_one_keeps_its_name(world):
    case = analyze([approval(), word("说明.docx")])
    supplement(case["run_id"], add=[word("说明.docx", text="另一份")])
    listed = materials(case["run_id"])["materials"]
    assert [m["filename"] for m in listed] == ["审批表.docx", "说明.docx", "说明(2).docx"]


def test_internet_switch_is_carried_over(world):
    case = analyze([approval()], internet=False)
    supplement(case["run_id"], add=[word("说明.docx")])
    assert sc.graph_values(case["run_id"])["internet_allowed"] is False


def test_resubmitting_without_changes_reads_only_failed_pages(world):
    world.fail = {("1号梯报告.pdf", 1)}
    world.partial = {("2号梯报告.pdf", 1)}  # 没认全
    case = analyze([approval(), world.contract(qty=2), world.report(1), world.report(2)])
    world.fail, world.partial = set(), set()
    world.take_calls()
    done = supplement(case["run_id"])
    assert world.take_calls() == [("1号梯报告.pdf", 1), ("2号梯报告.pdf", 1)]
    assert (done["status"], done["extracted_fields"]["elevator_qty"]["value"]) == ("review", 2)


def test_second_supplement_uses_pages_from_every_earlier_run(world):
    first, missing = _partial(world)
    run_id = analyze(first)["run_id"]
    assert _asked(supplement(run_id, add=missing[:1])) == ["elevator_qty"]
    world.take_calls()
    done = supplement(run_id, add=missing[1:])
    assert (done["status"], world.take_calls()) == ("review", [("4号梯报告.pdf", 1)])
    # 第三次只去掉一份：什么都不用再识别，第一次识别的合同后几页也还记着
    assert _asked(supplement(run_id, drop={"4号梯报告.pdf"})) == ["elevator_qty"]
    assert world.take_calls() == []


# ── 失败时原案件不变 ─────────────────────────────────────────────────────────


def test_failure_keeps_the_case_and_a_retry_needs_no_upload(world, monkeypatch):
    monkeypatch.setattr(config, "SNAPSHOT_ENABLED", True)
    first, missing = _partial(world)
    run_id = analyze(first)["run_id"]
    assert _save(_client(), run_id, 0, {"defendant_name": EDITED}).status_code == 200
    before, snapshot, threads = opened(run_id), case_snapshot.load(run_id), _threads()

    failed = fail(world, run_id, missing)
    assert _stable(failed) == _stable(before) and (failed["status"], failed["version"]) == ("pending", 1)
    assert (failed["supplement_failed"], failed["can_supplement"], failed["failure"]) == (True, True, None)
    [row] = _listed(_client())
    assert (row["status"], row["supplement_failed"], row["can_supplement"]) == ("pending", True, True)
    assert case_snapshot.load_current(run_id) == snapshot  # 失败的补充不留痕迹
    assert _threads() > threads

    # 先改字段再试也行；材料按那次的列出，不用重新上传，那次识别过的页也不再送
    assert _save(_client(), run_id, 1, {"defendant_name": EDITED, "contract_no": "XX-改"}).status_code == 200
    listed = materials(run_id)["materials"]
    assert [(m["filename"], m["in_case"], m["included"]) for m in listed] == [
        ("审批表.docx", True, True), ("安装合同.pdf", True, True), ("1号梯报告.pdf", True, True),
        ("2号梯报告.pdf", True, True), ("3号梯报告.pdf", False, True), ("4号梯报告.pdf", False, True),
    ]
    world.take_calls()
    done = supplement(run_id)
    assert world.take_calls() == []
    assert (done["status"], done["supplement_failed"], done["version"]) == ("review", False, 3)
    assert done["edits"] == {"defendant_name": EDITED, "contract_no": "XX-改"}
    assert len(_threads()) == 1  # 旧的、没成功的都删了


def test_failure_reason_is_shown_and_does_not_turn_the_case_into_a_failed_one(world, monkeypatch):
    run_id = analyze([approval()])["run_id"]
    monkeypatch.setattr(runner, "lawyer_reason", lambda _exc: "模型服务繁忙")
    failed = fail(world, run_id, [word("说明.docx")])
    assert (failed["status"], failed["failure"], failed["supplement_failure"]) == ("review", None, "模型服务繁忙")
    assert _listed(_client())[0]["supplement_failure"] == "模型服务繁忙"
    assert supplement(run_id)["supplement_failure"] is None


def test_original_dropped_in_the_failed_attempt_is_listed_unchecked(world):
    run_id = analyze([approval(), word("甲.docx"), word("乙.docx")])["run_id"]
    world.last_step = _DOWN
    supplement(run_id, drop={"甲.docx"}, retype={"乙.docx": "补充协议"})
    world.last_step = None
    listed = materials(run_id)["materials"]
    assert [(m["filename"], m["included"], m["identified_type"]) for m in listed] == [
        ("审批表.docx", True, "审批表"), ("甲.docx", False, "未知"), ("乙.docx", True, "补充协议"),
    ]
    supplement(run_id)
    assert [m["filename"] for m in materials(run_id)["materials"]] == ["审批表.docx", "乙.docx"]


def _killed_while_rerunning(world: World, model, run_id: str, add) -> None:
    """补充的分析停在模型调用时，进程被杀。"""
    body = request(run_id, add)

    async def go():
        model.hold()
        async with _async_client() as c:
            assert (await c.post(f"/api/case/{run_id}/supplement", json=body)).status_code == 204
            await _until(lambda: model.waiting)

    play(go())
    model._gate = None
    asyncio.run(reset_graph())
    runner._running.clear()  # 新进程里没有进行中的分析
    runner.supplement_failures.clear()


def test_restart_in_the_middle_keeps_the_case(world, model):
    first, missing = _partial(world)
    before = analyze(first)
    run_id = before["run_id"]
    _killed_while_rerunning(world, model, run_id, missing)
    after = opened(run_id)
    assert _stable(after) == _stable(before)
    assert (after["supplement_failed"], after["supplement_failure"]) == (True, None)
    assert supplement(run_id)["extracted_fields"]["elevator_qty"]["value"] == 4


def test_kept_answer_followed_by_an_error_leaves_the_case_as_it_was(world):
    """沿用上次的断点答案接着跑，最后一步出错：不能停在那个断点上，也不能换掉原来的结果。"""
    run_id = analyze(_partial(world)[0])["run_id"]
    before = _answer(_client(), run_id, {"elevator_qty": "2"}, version=0).json()
    assert before["status"] == "review"
    failed = fail(world, run_id, [word("说明.docx")])
    assert _stable(failed) == _stable(before) and failed["supplement_failed"]


# ── 断点答案与律师的修改 ─────────────────────────────────────────────────────


def test_unchanged_question_keeps_the_answer_and_later_edits(world, monkeypatch):
    monkeypatch.setattr(config, "SNAPSHOT_ENABLED", True)
    run_id = analyze(_partial(world)[0])["run_id"]
    _answer(_client(), run_id, {"elevator_qty": "2"}, version=0)
    _save(_client(), run_id, 1, {"elevator_qty": "3"})
    done = supplement(run_id, add=[word("说明.docx")])
    assert (done["status"], done["pending"], done["version"]) == ("review", None, 3)
    assert done["extracted_fields"]["elevator_qty"]["value"] == "2"
    assert done["edits"] == {"elevator_qty": "3"}
    [decision] = case_snapshot.load(run_id)["decisions"]
    assert decision["answers"] == {"elevator_qty": "2"}


def test_answers_given_before_the_upgrade_come_from_the_snapshot(world, monkeypatch):
    monkeypatch.setattr(config, "SNAPSHOT_ENABLED", True)
    run_id = analyze(_partial(world)[0])["run_id"]
    _answer(_client(), run_id, {"elevator_qty": "2"}, version=0)
    _db("UPDATE run_meta SET answers = NULL")
    assert supplement(run_id, add=[word("说明.docx")])["status"] == "review"


def test_changed_question_is_asked_again_and_the_new_answer_wins(world):
    first, missing = _partial(world)
    run_id = analyze(first)["run_id"]
    _answer(_client(), run_id, {"elevator_qty": "2"}, version=0)
    asked = supplement(run_id, add=missing[:1])
    assert _asked(asked) == ["elevator_qty"] and "验收报告 3 台" in asked["pending"]["question"]
    assert asked["pending"]["previous_values"] == {"elevator_qty": "2"}
    done = _answer(_client(), run_id, {"elevator_qty": "3"}, version=2).json()
    assert (done["status"], done["extracted_fields"]["elevator_qty"]["value"]) == ("review", "3")

    # 审核页又改过：重新问时写审核页的值，答完删掉那一栏的旧修改，别的修改还在
    _save(_client(), run_id, 3, {"elevator_qty": "9", "defendant_name": EDITED})
    asked = supplement(run_id, drop={"2号梯报告.pdf", "3号梯报告.pdf"})
    assert asked["pending"]["previous_values"] == {"elevator_qty": "9"}
    assert asked["edits"] == {"elevator_qty": "9", "defendant_name": EDITED}
    done = _answer(_client(), run_id, {"elevator_qty": "1"}, version=asked["version"]).json()
    assert done["edits"] == {"defendant_name": EDITED}
    assert done["extracted_fields"]["elevator_qty"]["value"] == "1"
    [change] = [c for c in done["supplement_changes"] if c["key"] == "elevator_qty"]
    assert (change["old"], change["new"], change["lawyer_value"]) == ("3", "1", None)


def test_blank_answer_and_a_field_edited_but_never_asked(world):
    first, missing = _partial(world)
    asked_before = analyze(first)["run_id"]
    _answer(_client(), asked_before, {"elevator_qty": ""}, version=0)
    assert supplement(asked_before, add=missing[:1])["pending"]["previous_values"] == {"elevator_qty": ""}

    never_asked = analyze([*_partial(world)[0], *_partial(world)[1]])
    assert never_asked["status"] == "review"
    _save(_client(), never_asked["run_id"], 0, {"elevator_qty": "7"})
    pending = supplement(never_asked["run_id"], drop={"4号梯报告.pdf"})["pending"]
    assert pending["previous_values"] == {"elevator_qty": "7"}


def test_first_question_of_a_case_has_no_previous_values(world):
    first, missing = _partial(world)
    case = analyze(first)
    assert case["pending"]["previous_values"] == {}
    assert supplement(case["run_id"], add=missing[:1])["pending"]["previous_values"] == {}  # 一直没答过


def _two_questions(world: World) -> str:
    """台数、质保金两个断点都答过，再补充一份报告：只有台数的问题变了。返回停在台数断点的案件。"""
    world.fields = {"retention_ratio": "5%"}
    first, missing = _partial(world)
    run_id = analyze(first)["run_id"]
    _answer(_client(), run_id, {"elevator_qty": "2"}, version=0)
    assert _answer(_client(), run_id, {"payable_ratio": "95%"}, version=1).json()["status"] == "review"
    assert _asked(supplement(run_id, add=missing[:1])) == ["elevator_qty"]
    return run_id


def test_later_unchanged_question_is_answered_by_itself(world, monkeypatch):
    monkeypatch.setattr(config, "SNAPSHOT_ENABLED", True)
    run_id = _two_questions(world)
    done = _answer(_client(), run_id, {"elevator_qty": "3"}, version=3).json()
    assert (done["status"], done["version"]) == ("review", 4)
    assert done["extracted_fields"]["payable_ratio"]["value"] == "95%"
    assert [d["answers"] for d in case_snapshot.load(run_id)["decisions"]] == [
        {"elevator_qty": "3"}, {"payable_ratio": "95%"},
    ]


def test_error_after_an_automatic_answer_returns_to_the_question_the_lawyer_saw(world):
    run_id = _two_questions(world)
    world.last_step = _DOWN
    assert _answer(_client(), run_id, {"elevator_qty": "3"}, version=3).status_code == 500
    world.last_step = None
    case = opened(run_id)
    assert (_asked(case), case["version"]) == (["elevator_qty"], 3)
    done = _answer(_client(), run_id, {"elevator_qty": "1"}, version=3).json()  # 答案也可以换
    assert (done["status"], done["extracted_fields"]["elevator_qty"]["value"]) == ("review", "1")


def _same_field_asked_twice(world: World, ratio: bool = False) -> str:
    """审批表 3 台、合同 4 台、没有报告：台数断点留空，最后的冲突断点再问到台数，答 3。返回案件。"""
    world.fields = {"elevator_qty_by_approval": "3"} | ({"retention_ratio": "5%"} if ratio else {})
    case = analyze([approval(), world.contract()])
    run_id = case["run_id"]
    case = _answer(_client(), run_id, {"elevator_qty": ""}, version=0).json()
    if ratio:
        case = _answer(_client(), run_id, {"payable_ratio": "95%"}, version=1).json()
    assert case["pending"]["kind"] == "conflict" and "elevator_qty" in _asked(case)
    known = {"elevator_qty_by_approval": "3", "elevator_qty_by_contract": "4", "elevator_qty": "3"}
    given = {key: known.get(key, "") for key in _asked(case)}
    case = _answer(_client(), run_id, given, version=case["version"]).json()
    assert (case["status"], case["extracted_fields"]["elevator_qty"]["value"]) == ("review", "3")
    return run_id


def _illegible(world: World) -> dict:
    return world.scan("模糊报告.pdf", "验收报告", {1: "电梯监督检验报告 模糊，看不清设备代码"})


def _left_blank_again(run_id: str, asked: dict) -> dict:
    """台数断点变了，律师仍留空：冲突断点要重新问，不能用旧答案把台数填回去。"""
    assert (asked["pending"]["kind"], _asked(asked)) == ("confirm", ["elevator_qty"])
    return _answer(_client(), run_id, {"elevator_qty": ""}, version=asked["version"]).json()


def _asks_the_conflict_again(case: dict) -> None:
    assert case["pending"]["kind"] == "conflict" and "elevator_qty" in _asked(case)
    assert case["extracted_fields"]["elevator_qty"]["value"] is None
    assert case["pending"]["previous_values"]["elevator_qty"] == ""


def test_blank_is_not_overwritten_by_an_older_answer_to_another_question(world):
    run_id = _same_field_asked_twice(world)
    case = _left_blank_again(run_id, supplement(run_id, add=[_illegible(world)]))
    _asks_the_conflict_again(case)
    # 重新问的冲突断点作答后出错：仍停在它上面，等律师再答
    world.last_step = _DOWN
    given = dict.fromkeys(_asked(case), "") | {"elevator_qty": "4"}
    assert _answer(_client(), run_id, given, version=case["version"]).status_code == 500
    world.last_step = None
    _asks_the_conflict_again(opened(run_id))


def test_blank_also_holds_with_another_question_in_between(world):
    run_id = _same_field_asked_twice(world, ratio=True)
    world.fields["retention_ratio"] = "3%"
    case = _left_blank_again(run_id, supplement(run_id, add=[_illegible(world)]))
    assert _asked(case) == ["payable_ratio"]
    _asks_the_conflict_again(_answer(_client(), run_id, {"payable_ratio": "97%"}, version=case["version"]).json())


def test_blank_after_an_edit_on_the_review_page(world):
    run_id = _same_field_asked_twice(world)
    _save(_client(), run_id, 2, {"elevator_qty": "8"})
    asked = supplement(run_id, add=[_illegible(world)])
    assert asked["pending"]["previous_values"] == {"elevator_qty": "8"}
    case = _left_blank_again(run_id, asked)
    _asks_the_conflict_again(case)
    assert case["edits"] == {}


# ── 「补充材料后有变化」 ─────────────────────────────────────────────────────


def test_only_real_changes_are_listed_and_edited_fields_come_first(world):
    world.fields = {"project_site": "虚构市梧桐路1号", "contract_title": "虚构安装合同", "contract_sign_place": "虚构市"}
    run_id = analyze([approval()])["run_id"]
    edits = {"defendant_name": EDITED, "contract_no": "XX9000060", "contract_title": "李四改的标题"}
    _save(_client(), run_id, 0, edits)
    world.fields = {
        "project_site": "虚构市 梧桐路１号。", "total_amount": "400,000.00", "contract_title": "虚构买卖合同",
        "contract_sign_place": None, "contract_no": "XX9000060", "delivery_place": "虚构仓库",
    }
    done = supplement(run_id, add=[word("说明.docx")])
    assert done["edits"] == edits  # 律师的值一律保留
    assert done["extracted_fields"]["project_site"]["value"] == "虚构市 梧桐路１号。"
    assert done["extracted_fields"]["delivery_place"]["value"] == "虚构仓库"
    changes = [(c["key"], c["old"], c["new"], c["lawyer_value"]) for c in done["supplement_changes"]]
    # 被告没变、合同编号的新值与律师的一样、地点和金额只是写法不同：都不列；以前没有这一栏的列
    assert changes == [
        ("contract_title", "虚构安装合同", "虚构买卖合同", "李四改的标题"), ("contract_sign_place", "虚构市", None, None),
        ("delivery_place", None, "虚构仓库", None),
    ]
    assert opened(run_id)["supplement_changes"] == done["supplement_changes"]
    # 下次补充后重新算
    assert supplement(run_id)["supplement_changes"] == []


_PENALTY = {
    "breach_clause_text": "甲方逾期付款的，每逾期一日支付违约金500元", "breach_interest_rate_text": "每逾期一日支付违约金500元",
    "breach_interest_clause_location": "第六条", "payment_clause_text": "验收合格后30日内支付合同总价的95%",
    "payment_clause_location": "第五条", "dispute_clause_text": "向工程所在地人民法院提起诉讼",
    "contract_sign_date": "2022年2月26日", "elevator_qty_by_contract": "4",
}


def _penalty_contract() -> dict:
    return word("安装合同.docx", "合同", "虚构安装合同\n质保期满一年支付5%\n" + "\n".join(_PENALTY.values()))


def _listed_changes(case: dict) -> dict:
    assert case["status"] == "review"
    return {c["key"]: (c["old"], c["new"]) for c in case["supplement_changes"]}


def test_amounts_that_appear_with_the_added_contract_are_listed(world):
    """先只传审批表、跑完；补合同后诉请多出违约金：以前没有这几栏，也要列出来。"""
    run_id = analyze([approval()])["run_id"]
    assert _listed_changes(supplement(run_id, add=[word("说明.docx")])) == {}  # 只加无关材料
    assert _listed_changes(supplement(run_id)) == {}
    world.fields = _PENALTY
    reports = [world.report(k) for k in (1, 2, 3, 4)]
    agreement = word("补充协议.docx", "补充协议", "虚构补充协议：总价不变，工期顺延。")
    done = supplement(run_id, add=[_penalty_contract(), agreement, *reports])
    listed = _listed_changes(done)
    shown = system_values(done["extracted_fields"])
    for key in ("penalty_amount", "penalty_daily_text", "penalty_start_date", "supplement_agreement"):
        assert listed[key] == (None, shown[key]) and shown[key]
    assert shown["penalty_amount"].isdigit()  # 整数金额不带「.0」
    assert "penalty_until_date" not in listed


def _integrated_contract(name: str, total: str = "") -> dict:
    text = (
        "虚构设备及安装一体化合同\n合同编号：XX9000050\n设备价格表\n设备总价（元）\n小计 | 300000\n"
        f"安装价格表\n安装总价（元）\n小计 | 100000\n{total}"
    )
    return {**word(name, "合同", text), "pages": [{"page": 1, "text": text}]}


def test_edits_of_a_column_missing_from_the_new_result_still_reach_the_complaint(world):
    """
    一体化合同换成没写总计的一份：安装款推不出来，结果里没有这一栏。律师改过的由审核页补回来（前端 withEditedKeys），
    起诉状按律师的数写，不能悄悄换掉。
    """
    world.fields = {"total_amount": 100000, "paid_amount": 20000, "unpaid_amount": 80000}
    case = analyze([approval(), _integrated_contract("旧合同.docx", "总计（元） | 400000\n")])
    edits = {"contract_equipment_amount": "310000", "contract_install_amount": "120000"}
    assert all(key in case["extracted_fields"] for key in edits)
    _save(_client(), case["run_id"], case["version"], edits)
    done = supplement(case["run_id"], add=[_integrated_contract("新合同.docx")], drop={"旧合同.docx"})
    assert done["edits"] == edits
    assert "contract_install_amount" not in done["extracted_fields"]
    assert {c["key"]: c["lawyer_value"] for c in done["supplement_changes"]}["contract_install_amount"] == "120000"

    kept = {key: {"value": value, "src": "律师人工确认修改"} for key, value in edits.items()}
    body = {
        "validated_json": {**done["extracted_fields"], **kept},
        "run_id": done["run_id"],
        "version": opened(done["run_id"])["version"],
    }
    text = _client().post("/api/generate", json=body).json()["complaint_text"]
    assert "⚠️ 待核实：430000⟧元" in text
    assert "设备款¥310000元 + 安装款¥120000元" in text


def test_days_passing_between_two_runs_lists_nothing(world, monkeypatch):
    world.fields = _PENALTY
    case = analyze([approval(), _penalty_contract(), *(world.report(k) for k in (1, 2, 3, 4))])
    later = derived_fields._today() + timedelta(days=3)
    monkeypatch.setattr(derived_fields, "_today", lambda: later)
    done = supplement(case["run_id"])
    was, now = (c["extracted_fields"]["penalty_amount"]["value"] for c in (case, done))
    assert now == was + 1500
    assert _listed_changes(done) == {}


def test_blanks_before_a_question_was_answered_are_not_changes(world):
    """停在冲突断点时派生字段还空着：只加无关材料、答完断点，不能说它们变了；真的变了的照列。"""
    world.fields = _PENALTY | {
        "paid_amount": 200000, "plaintiff_name_final": None, "plaintiff_phone": None, "contract_title": "虚构安装合同",
    }
    files = [approval(), _penalty_contract(), *(world.report(k) for k in (1, 2, 3, 4))]
    case = analyze(files)
    assert case["pending"]["kind"] == "conflict"
    world.fields = world.fields | {"contract_title": "虚构买卖合同"}
    asked = supplement(case["run_id"], add=[word("说明.docx")])
    answer = {"total_amount": "400000", "paid_amount": "200000", "unpaid_amount": "200000"}
    done = _answer(_client(), case["run_id"], answer, version=asked["version"]).json()
    assert done["extracted_fields"]["plaintiff_phone"]["value"]
    listed = _listed_changes(done)
    assert not {"plaintiff_name_final", "plaintiff_phone"} & listed.keys()
    assert listed["contract_title"] == ("虚构安装合同", "虚构买卖合同")


def _edited_then_stopped(world: World, **extra) -> tuple[str, dict]:
    """只传审批表跑完、律师改过标题；补合同（4 台）和 2 份报告，停在台数断点。返回案件编号与停住的案件。"""
    world.fields = {"contract_title": "旧标题"}
    run_id = analyze([approval()])["run_id"]
    _save(_client(), run_id, 0, {"contract_title": "律师标题", "elevator_qty": "8"})
    world.fields = _PENALTY | {"contract_title": "新标题", "defendant_name": EDITED} | extra
    asked = supplement(run_id, add=[_penalty_contract(), world.report(1), world.report(2)])
    assert _asked(asked) == ["elevator_qty"]
    return run_id, asked


def test_supplementing_again_at_a_question_still_lists_the_earlier_changes(world):
    run_id, _ = _edited_then_stopped(world)
    twice = supplement(run_id, add=[world.report(3), world.report(4)])

    world.fields = {"contract_title": "旧标题"}
    other = analyze([approval()])["run_id"]
    _save(_client(), other, 0, {"contract_title": "律师标题", "elevator_qty": "8"})
    world.fields = _PENALTY | {"contract_title": "新标题", "defendant_name": EDITED}
    once = supplement(other, add=[_penalty_contract(), *(world.report(k) for k in (1, 2, 3, 4))])
    assert twice["supplement_changes"] == once["supplement_changes"]
    listed = {c["key"]: (c["old"], c["new"], c["lawyer_value"]) for c in twice["supplement_changes"]}
    assert listed["contract_title"] == ("旧标题", "新标题", "律师标题")
    assert listed["defendant_name"] == (DEFENDANT, EDITED, None) and listed["penalty_amount"][1]
    assert _listed_changes(supplement(run_id)) == {}  # 列过了，下次从这次比起


def test_edit_saved_at_the_question_is_the_lawyers_value(world):
    """停在断点时又改了一次标题，再补充：旧值仍从更早那次比起，律师的值用后存的。"""
    run_id, asked = _edited_then_stopped(world)
    assert _save(_client(), run_id, asked["version"], {"contract_title": "后来改的标题"}).status_code == 200
    done = supplement(run_id, add=[world.report(3), world.report(4)])
    [title] = [c for c in done["supplement_changes"] if c["key"] == "contract_title"]
    assert (title["old"], title["new"], title["lawyer_value"]) == ("旧标题", "新标题", "后来改的标题")


def test_supplementing_again_after_answering_one_of_two_questions(world):
    run_id, asked = _edited_then_stopped(world, retention_ratio="5%", retention_clause_text="质保期满一年支付5%")
    case = _answer(_client(), run_id, {"elevator_qty": "2"}, version=asked["version"]).json()
    assert _asked(case) == ["payable_ratio"] and case["edits"] == {"contract_title": "律师标题"}
    case = supplement(run_id, add=[word("说明.docx")])
    assert _asked(case) == ["payable_ratio"]
    done = _answer(_client(), run_id, {"payable_ratio": "95%"}, version=case["version"]).json()
    listed = {c["key"]: c["lawyer_value"] for c in done["supplement_changes"]}
    assert listed["contract_title"] == "律师标题" and {"defendant_name", "penalty_amount"} <= listed.keys()
    assert listed["elevator_qty"] is None  # 答断点时已删掉那条审核页修改


def test_taking_the_new_materials_out_again_lists_nothing(world):
    run_id, _ = _edited_then_stopped(world)
    world.fields = {"contract_title": "旧标题"}
    done = supplement(run_id, drop={"安装合同.docx", "1号梯报告.pdf", "2号梯报告.pdf"})
    assert _listed_changes(done) == {}


def test_case_that_never_finished_keeps_the_first_values_over_two_stops(world):
    world.fields = _PENALTY | {"contract_title": "旧标题"}
    run_id = analyze([approval(), _penalty_contract(), world.report(1)])["run_id"]
    world.fields = world.fields | {"contract_title": "新标题"}
    assert _asked(supplement(run_id, add=[world.report(2)])) == ["elevator_qty"]
    done = supplement(run_id, add=[world.report(3), world.report(4)])
    assert _listed_changes(done)["contract_title"] == ("旧标题", "新标题")


def test_clause_numbers_rewritten_at_the_last_step_are_not_changes(world):
    """条款用「5.1」编号，抽取写「第五条」、最后一步才统一成「第5.1条」：补充前停在断点的，不能说它变了。"""
    text = (
        "虚构安装合同\n5.1 验收合格后30日内支付合同总价的95%\n6.1 甲方逾期付款的，每逾期一日支付违约金500元\n"
        "7.1 向工程所在地人民法院提起诉讼\n签订日期：2022年2月26日\n4台"
    )
    world.fields = _PENALTY | {"dispute_clause_location": "第七条", "paid_amount": 200000}
    reports = [world.report(k) for k in (1, 2, 3, 4)]
    case = analyze([approval(), word("安装合同.docx", "合同", text), *reports])
    assert case["pending"]["kind"] == "conflict"
    assert case["extracted_fields"]["payment_clause_location"]["value"] == "第五条"
    asked = supplement(case["run_id"], add=[word("说明.docx")])
    # 只用来比，断点页上的字段不动
    assert asked["extracted_fields"]["payment_clause_location"]["value"] == "第五条"
    answer = {"total_amount": "400000", "paid_amount": "200000", "unpaid_amount": "200000"}
    done = _answer(_client(), case["run_id"], answer, version=asked["version"]).json()
    assert done["extracted_fields"]["payment_clause_location"]["value"] == "第5.1条"
    assert not {k for k in _listed_changes(done) if k.endswith("_location")}


def test_answer_that_never_took_effect_is_not_shown_as_the_old_value(world):
    first, missing = _partial(world)
    run_id = analyze(first)["run_id"]
    world.last_step = _DOWN
    assert _answer(_client(), run_id, {"elevator_qty": "9"}, version=0).status_code == 500
    world.last_step = None
    assert (opened(run_id)["extracted_fields"].get("elevator_qty") or {}).get("value") is None
    assert "elevator_qty" not in _listed_changes(supplement(run_id, add=missing))


def test_changes_wait_until_the_run_is_finished(world):
    first, missing = _partial(world)
    run_id = analyze(first)["run_id"]
    _answer(_client(), run_id, {"elevator_qty": "2"}, version=0)
    world.fields = {"defendant_name": EDITED}
    asked = supplement(run_id, add=missing[:1])
    assert (asked["status"], asked["supplement_changes"]) == ("pending", [])
    done = _answer(_client(), run_id, {"elevator_qty": "3"}, version=2).json()
    assert ("defendant_name", DEFENDANT, EDITED) in [(c["key"], c["old"], c["new"]) for c in done["supplement_changes"]]


# ── 生成过的案件：快照与定稿 ─────────────────────────────────────────────────


@pytest.fixture
def drafts(monkeypatch):
    monkeypatch.setattr(config, "SNAPSHOT_ENABLED", True)
    monkeypatch.setattr(config, "FINAL_DRAFT_ENABLED", True)


def _sourced(f: dict, digit: str) -> dict:
    return {**f, "source_id": digit * 64}


def test_generated_case_goes_back_to_review_and_the_draft_still_belongs_to_the_old_text(world, drafts):
    first, missing = _partial(world)
    run_id = analyze([_sourced(f, str(i)) for i, f in enumerate(first)])["run_id"]
    reviewed = _answer(_client(), run_id, {"elevator_qty": "2"}, version=0).json()
    assert _generate(_client(), reviewed, version=1).status_code == 200
    old = case_snapshot.load(run_id)
    [generated] = _db("SELECT generated_at, first_generated_at FROM run_meta")

    done = supplement(run_id, add=[_sourced(f, "a") for f in missing])
    assert (done["status"], done["generated_version"], done["generated_before_supplement"]) == ("review", None, True)
    [row] = _listed(_client())
    assert (row["status"], row["generated_before_supplement"], row["changed_since_generated"]) == ("review", True, False)
    assert _db("SELECT generated_at, first_generated_at FROM run_meta") == [generated]

    # 重新生成前：案件快照还是上次的，定稿交得上、对的是上次生成的全文；新材料也算有人用，不会被当成没人要的清掉
    assert case_snapshot.load(run_id) == old
    assert {str(i) * 64 for i in range(1, 4)} | {"a" * 64} <= case_snapshot._used_materials()
    assert _client().post(f"/api/case/{run_id}/final-draft/unmodified").json()["status"] == "unmodified"
    with open(os.path.join(case_snapshot.case_dir(run_id), "final_draft.json"), encoding="utf-8") as fh:
        assert json.load(fh)["system_text"] == old["system_text"]

    # 重新生成后：材料、答案、字段属于同一次分析
    assert _generate(_client(), done, version=done["version"]).status_code == 200
    new = case_snapshot.load(run_id)
    assert [f["filename"] for f in new["files"]] == [m["filename"] for m in materials(run_id)["materials"]]
    assert [f["source_id"] for f in new["files"]] == [None if f is None else f * 64 for f in (*"0123", "a", "a")]
    assert new["decisions"] == [] and new["final"]["elevator_qty"]["value"] == 4
    assert (new["started_at"], new["owner"]) == (old["started_at"], "jia")
    assert os.listdir(case_snapshot.case_dir(run_id)).count("case_supplement.json") == 0
    after = opened(run_id)
    assert (after["status"], after["generated_before_supplement"]) == ("generated", False)
    assert _client().get("/api/cases").json()[0]["final_draft"]["status"] == "outdated"


def test_never_generated_case_replaces_its_snapshot_at_once(world, drafts):
    run_id = analyze([approval(), word("甲.docx")])["run_id"]
    started = case_snapshot.load(run_id)["started_at"]
    supplement(run_id, add=[word("乙.docx")], drop={"甲.docx"})
    case = case_snapshot.load(run_id)
    assert [f["filename"] for f in case["files"]] == ["审批表.docx", "乙.docx"]
    assert (case["started_at"], case["generated_at"]) == (started, None)


def test_answers_after_the_swap_wait_together_with_the_new_materials(world, drafts):
    first, missing = _partial(world)
    run_id = analyze(first)["run_id"]
    reviewed = _answer(_client(), run_id, {"elevator_qty": "2"}, version=0).json()
    _generate(_client(), reviewed, version=1)
    asked = supplement(run_id, add=missing[:1])
    done = _answer(_client(), run_id, {"elevator_qty": "3"}, version=asked["version"]).json()
    assert [d["answers"] for d in case_snapshot.load(run_id)["decisions"]] == [{"elevator_qty": "2"}]
    _generate(_client(), done, version=done["version"])
    assert [d["answers"] for d in case_snapshot.load(run_id)["decisions"]] == [{"elevator_qty": "3"}]


# ── 保存期限与清除 ───────────────────────────────────────────────────────────


def _days_pass(run_id: str, days: float) -> None:
    """过了几天：案件的发起时间与各份暂存文件的时间一起往前拨。"""
    [(created,)] = _db("SELECT created_at FROM run_meta WHERE thread_id = ?", run_id)
    _age(run_id, (time.time() - created) / 86400 + days)
    for name in os.listdir(file_store.UPLOAD_DIR):
        path = os.path.join(file_store.UPLOAD_DIR, name)
        os.utime(path, (time.time(), os.path.getmtime(path) - days * 86400))


def test_supplemented_files_expire_with_the_case_and_dropped_ones_go_at_once(world):
    first = _partial(world)[0]
    run_id = analyze(first)["run_id"]
    _days_pass(run_id, 6)
    missing = [world.report(3), world.report(4)]  # 第 6 天才上传
    supplement(run_id, add=missing, drop={"1号梯报告.pdf"})
    assert staged(*first[1:], *missing) == [True, False, True, True, True]
    _days_pass(run_id, 1.01)
    asyncio.run(runner.purge_expired_cases())
    assert staged(*first[1:], *missing) == [False] * 5
    assert _threads() == set() and _db("SELECT * FROM supplements") == []


def test_staged_time_is_the_start_of_the_case(world):
    first, missing = _partial(world)
    run_id = analyze(first)["run_id"]
    _age(run_id, 6)
    supplement(run_id, add=missing)
    [(created,)] = _db("SELECT created_at FROM run_meta")
    for f in [*first[1:], *missing]:
        assert os.path.getmtime(os.path.join(file_store.UPLOAD_DIR, f["file_id"])) == pytest.approx(created, abs=0.01)


def test_files_added_and_dropped_across_failed_attempts_are_removed_on_success(world):
    run_id = analyze([approval()])["run_id"]
    extra = world.report(1)
    fail(world, run_id, [extra])
    _fail_dropping = request(run_id, drop={"1号梯报告.pdf"})
    world.last_step = _DOWN

    async def go(body):
        async with _async_client() as c:
            return await sc.post_and_wait(c, run_id, body)

    play(go(_fail_dropping))
    assert staged(extra) == [True]  # 没成功：什么都不删
    world.last_step = None
    supplement(run_id)
    assert staged(extra) == [False]


def test_file_shared_with_another_case_is_neither_removed_nor_shortened(world):
    shared = world.report(1)
    run_id = analyze([approval(), shared])["run_id"]
    other = analyze([approval(), shared])["run_id"]
    _age(run_id, 6)
    supplement(run_id, add=[word("说明.docx")])
    assert os.path.getmtime(os.path.join(file_store.UPLOAD_DIR, shared["file_id"])) > time.time() - 86400
    supplement(run_id, drop={"1号梯报告.pdf"})
    assert staged(shared) == [True]
    supplement(other, drop={"1号梯报告.pdf"})
    assert staged(shared) == [False]


def test_missing_scan_refuses_instead_of_replacing_with_a_worse_result(world):
    first, missing = _partial(world)
    run_id = analyze(first)["run_id"]
    os.remove(os.path.join(file_store.UPLOAD_DIR, first[1]["file_id"]))
    refused = post(run_id, request(run_id, missing))
    assert refused.status_code == 422 and "《安装合同.pdf》的扫描件已到期清除" in refused.json()["detail"]
    assert opened(run_id)["supplement_failed"] is False
    assert supplement(run_id, add=[*missing, world.contract("安装合同.pdf")], drop={"安装合同.pdf"})["status"] == "review"


def test_hourly_cleaning_spares_a_running_supplement(world, model):
    first, missing = _partial(world)
    run_id = analyze(first)["run_id"]
    body = request(run_id, missing)

    async def go():
        model.hold()
        async with _async_client() as c:
            assert (await c.post(f"/api/case/{run_id}/supplement", json=body)).status_code == 204
            await _until(lambda: model.waiting)
            await runner.purge_expired_cases()
            model.release()
            return await sc.wait(c, run_id)

    assert play(go())["status"] == "review"


def test_case_expiring_during_the_rerun_discards_the_new_result(world, model):
    first, missing = _partial(world)
    run_id = analyze(first)["run_id"]
    body = request(run_id, missing)

    async def go():
        model.hold()
        async with _async_client() as c:
            assert (await c.post(f"/api/case/{run_id}/supplement", json=body)).status_code == 204
            await _until(lambda: model.waiting)
            task = runner._running[run_id].task
            await checkpoint._conn.execute("UPDATE run_meta SET created_at = 0")
            await checkpoint._conn.commit()
            await runner.purge_expired_cases()
            model.release()
            await task
            return (await c.get(f"/api/case/{run_id}")).status_code

    assert play(go()) == 404
    assert _threads() == set() and _db("SELECT * FROM supplements") == []
    assert [e["result"] for e in events("supplement_done")] == ["expired"]


# ── 换好之后的收尾 ───────────────────────────────────────────────────────────


def _swapped_but_untidied(monkeypatch, run_id: str, **change) -> dict:
    """补充成功、换好之后还没收尾就被打断。"""
    with monkeypatch.context() as m:
        settle = supplement_swap.settle

        async def interrupted(i):
            if runner.is_running(i):
                raise OSError("虚构的中断")
            await settle(i)

        m.setattr(supplement_swap, "settle", interrupted)
        return supplement(run_id, **change)


def _generated(world: World) -> tuple[str, list[dict], list[dict]]:
    """停过台数断点、生成过起诉状的案件。"""
    first, missing = _partial(world)
    run_id = analyze(first)["run_id"]
    reviewed = _answer(_client(), run_id, {"elevator_qty": "2"}, version=0).json()
    assert _generate(_client(), reviewed, version=1).status_code == 200
    return run_id, first, missing


def _snapshot_files(run_id: str) -> list[str]:
    return [f["filename"] for f in case_snapshot.load(run_id)["files"]]


def test_interrupted_tidying_is_finished_by_the_cleaning(world, monkeypatch, drafts):
    first, missing = _partial(world)
    run_id = analyze(first)["run_id"]
    done = _swapped_but_untidied(monkeypatch, run_id, add=missing, drop={"1号梯报告.pdf"})
    # 结果已经换好：不算没成功
    assert (done["status"], done["supplement_failed"], done["version"]) == ("pending", False, 1)
    assert staged(first[2]) == [True] and len(_threads()) == 2
    asyncio.run(runner.purge_expired_cases())
    assert staged(first[2]) == [False] and len(_threads()) == 1
    assert "3号梯报告.pdf" in _snapshot_files(run_id)
    assert opened(run_id)["pending"] == done["pending"]
    assert _db("SELECT * FROM supplements") == []


def test_next_supplement_finishes_the_tidying_even_if_it_fails_itself(world, monkeypatch, drafts):
    run_id, first, missing = _generated(world)
    extra = world.report(5)
    done = _swapped_but_untidied(monkeypatch, run_id, add=[*missing, extra], drop={"1号梯报告.pdf"})
    assert done["status"] == "review"
    failed = fail(world, run_id, [word("说明.docx")])
    assert (failed["status"], failed["supplement_failed"]) == ("review", True)
    assert staged(first[2]) == [False]
    assert _generate(_client(), failed, version=failed["version"]).status_code == 200
    case = case_snapshot.load(run_id)
    assert "1号梯报告.pdf" not in _snapshot_files(run_id) and "5号梯报告.pdf" in _snapshot_files(run_id)
    assert (case["final"]["elevator_qty"]["value"], case["decisions"]) == (4, [])


def test_cleaning_that_overlaps_the_next_supplement_leaves_the_case_alone(world, monkeypatch):
    """
    受理第二次补充时上一次没能收尾完；登记第二次之前，清理读到上一次的登记、停住，等第二次登记好再往下做：只能删上一次写明的东西。
    """
    run_id = analyze([approval(), word("甲.docx")])["run_id"]
    extra = world.scan("附件.pdf", "未知", {1: "附件"})
    before = _swapped_but_untidied(monkeypatch, run_id, add=[extra])
    body = request(run_id, drop={"附件.pdf"})
    world.last_step = _DOWN
    reading, registered = asyncio.Event(), asyncio.Event()
    tasks = []
    register, load_supplement = checkpoint.register_supplement, checkpoint.load_supplement
    delete_thread = checkpoint.delete_thread

    def cleaning() -> bool:
        return asyncio.current_task().get_name() == "清理"

    async def wait_if_cleaning():
        if cleaning():
            reading.set()
            await registered.wait()

    async def register_during_cleaning(attempt):
        if not tasks:
            tasks.append(asyncio.create_task(runner._settle_supplements(), name="清理"))
            await reading.wait()
        await register(attempt)
        registered.set()

    async def load_attempt_late(i):
        await wait_if_cleaning()
        return await load_supplement(i)

    async def delete_late(thread):
        await wait_if_cleaning()
        if not tasks:
            raise OSError("虚构的删除失败")  # 受理时的那次收尾没做完
        await delete_thread(thread)

    monkeypatch.setattr(checkpoint, "register_supplement", register_during_cleaning)
    monkeypatch.setattr(checkpoint, "load_supplement", load_attempt_late)
    monkeypatch.setattr(checkpoint, "delete_thread", delete_late)

    async def go():
        async with _async_client() as c:
            case = await sc.post_and_wait(c, run_id, body)
            await tasks[0]
            return case

    after = play(go())
    assert after["supplement_failed"] and _stable(opened(run_id)) == _stable(before)
    assert staged(extra) == [True]
    world.last_step = None
    assert supplement(run_id)["status"] == "review"  # 没成功的那次还能再试
    assert staged(extra) == [False]


def test_two_tidyings_at_once_do_not_wipe_an_answer(world, monkeypatch, drafts):
    """清理读到「快照还没换」之后停住；律师这时作答，自己也要收尾。清理再往下走，不能用没有答案的快照盖掉。"""
    first, missing = _partial(world)
    run_id = analyze(first)["run_id"]
    asked = _swapped_but_untidied(monkeypatch, run_id, add=missing[:1])
    load, read, answered = checkpoint.load_swapped, asyncio.Event(), asyncio.Event()

    def lawyer_is_waiting() -> bool:
        lock = getattr(supplement_swap, "_locks", {}).get(run_id)
        return bool(lock and lock._waiters)

    async def stop_after_reading(i):
        done = await load(i)
        if asyncio.current_task().get_name() == "清理":
            read.set()
            await _until(lambda: answered.is_set() or lawyer_is_waiting())
        return done

    monkeypatch.setattr(checkpoint, "load_swapped", stop_after_reading)

    async def go():
        cleaning = asyncio.create_task(runner._settle_supplements(), name="清理")
        await read.wait()
        body = {"run_id": run_id, "decisions": {"elevator_qty": "3"}, "version": asked["version"]}
        async with _async_client() as c:
            res = await c.post("/api/resume", json=body)
        answered.set()
        await cleaning
        return res.status_code

    assert play(go()) == 200
    assert [d["answers"] for d in case_snapshot.load_current(run_id)["decisions"]] == [{"elevator_qty": "3"}]
    assert _db("SELECT * FROM supplements") == [] and not supplement_swap._locks


def test_tidying_finished_while_being_accepted_is_not_a_conflict(world, monkeypatch):
    run_id = analyze([approval(), word("甲.docx")])["run_id"]
    _swapped_but_untidied(monkeypatch, run_id, add=[word("乙.docx")])
    body = request(run_id)
    settle, load_run = supplement_swap.settle, checkpoint.load_run
    done = []

    async def settle_only_when_asked(i):
        """受理时那次没做成；登记为进行中之后，清理才收完尾。"""

    async def tidy_first(i):
        if runner.is_running(i) and not done:
            done.append(i)
            await settle(i)
        return await load_run(i)

    monkeypatch.setattr(supplement_swap, "settle", settle_only_when_asked)
    monkeypatch.setattr(checkpoint, "load_run", tidy_first)

    async def go():
        async with _async_client() as c:
            return await sc.post_and_wait(c, run_id, body)

    assert play(go())["status"] == "review" and done == [run_id]


def _unreadable(monkeypatch, run_id: str) -> None:
    """这个案件的 checkpoint 读不出来。"""
    read = CompiledStateGraph.aget_state

    async def broken(self, config, **kwargs):
        if config["configurable"]["thread_id"] == run_id:
            raise ValueError("虚构的损坏")
        return await read(self, config, **kwargs)

    monkeypatch.setattr(CompiledStateGraph, "aget_state", broken)


def test_another_unreadable_case_does_not_get_in_the_way(world, monkeypatch, drafts):
    monkeypatch.setattr(run_log, "RUN_LOG_ENABLED", True)
    first, missing = _partial(world)
    run_id = analyze(first)["run_id"]
    _unreadable(monkeypatch, analyze([approval()])["run_id"])
    uploaded = os.path.getmtime(os.path.join(file_store.UPLOAD_DIR, missing[0]["file_id"]))
    _age(run_id, 1)
    asked = supplement(run_id, add=missing, drop={"1号梯报告.pdf"})
    assert _asked(asked) == ["elevator_qty"]
    # 不知道别处用没用：不删、不改期限，留着登记等以后再收尾
    assert staged(first[2]) == [True]
    assert os.path.getmtime(os.path.join(file_store.UPLOAD_DIR, missing[0]["file_id"])) == uploaded
    assert _answer(_client(), run_id, {"elevator_qty": "3"}, version=1).status_code == 200
    case = opened(run_id)
    assert _generate(_client(), case, version=case["version"]).status_code == 200
    assert staged(first[2]) == [True] and len(_db("SELECT * FROM supplements")) == 1


def test_failing_deletion_blocks_nothing_and_keeps_the_answer(world, monkeypatch, drafts):
    run_id, first, missing = _generated(world)
    with monkeypatch.context() as m:
        def deny(_file_id):
            raise PermissionError("虚构的权限错误")

        m.setattr(file_store, "remove", deny)
        asked = supplement(run_id, add=missing, drop={"1号梯报告.pdf"})
        done = _answer(_client(), run_id, {"elevator_qty": "3"}, version=asked["version"])
        assert done.status_code == 200
        asyncio.run(runner._settle_supplements())  # 再收尾一次，不能冲掉刚记进去的答案
        assert [d["answers"] for d in case_snapshot.load_current(run_id)["decisions"]] == [{"elevator_qty": "3"}]
        assert _generate(_client(), done.json(), version=done.json()["version"]).status_code == 200
        assert staged(first[2]) == [True]
        # 还没删成又补充：不拒绝，要删的并进新的登记
        supplement(run_id, add=[word("说明.docx")])
    asyncio.run(runner.purge_expired_cases())
    assert staged(first[2]) == [False]
    assert _db("SELECT * FROM supplements") == [] and len(_threads()) == 1


def test_snapshot_that_could_not_be_written_is_written_next_time(world, monkeypatch, drafts):
    first, missing = _partial(world)
    run_id = analyze(first)["run_id"]
    with monkeypatch.context() as m:
        def full(*_args):
            raise OSError("虚构的磁盘已满")

        m.setattr(case_snapshot, "write_text", full)
        done = supplement(run_id, add=missing)
    assert done["status"] == "review" and "3号梯报告.pdf" not in _snapshot_files(run_id)
    assert _generate(_client(), done, version=done["version"]).status_code == 200
    assert "3号梯报告.pdf" in _snapshot_files(run_id)
    assert _db("SELECT * FROM supplements") == []


def test_one_failing_case_does_not_stop_the_others_from_being_tidied(world, monkeypatch):
    ids = [analyze([approval(), word("甲.docx")])["run_id"] for _ in range(2)]
    for run_id in ids:
        _swapped_but_untidied(monkeypatch, run_id, add=[word("乙.docx")])
    settle = supplement_swap.settle
    [bad, good] = asyncio.run(checkpoint.unsettled_supplements())

    async def fail_first(run_id):
        if run_id == bad:
            raise OSError("虚构的磁盘错误")
        await settle(run_id)

    monkeypatch.setattr(supplement_swap, "settle", fail_first)
    asyncio.run(runner.purge_expired_cases())
    assert good and asyncio.run(checkpoint.unsettled_supplements()) == [bad]


def test_someone_elses_request_does_not_trigger_the_tidying(world, monkeypatch):
    case = analyze([approval()])
    settled = []
    monkeypatch.setattr(supplement_swap, "settle", AsyncMock(side_effect=settled.append))
    assert _generate(_client("yi"), case, version=0).status_code == 404
    assert _generate(_client("yi"), case).status_code == 200  # 旧页面不带版本号：照常生成，不动这个案件
    assert settled == [] and opened(case["run_id"])["generated_version"] is None
    assert _generate(_client(), case, version=0).status_code == 200
    assert settled == [case["run_id"]]


def test_case_cleared_while_a_supplement_is_being_accepted_leaves_nothing(world, monkeypatch):
    first, missing = _partial(world)
    run_id = analyze(first)["run_id"]
    body = request(run_id, missing)
    register = checkpoint.register_supplement

    async def expire_first(attempt):
        await checkpoint._conn.execute("UPDATE run_meta SET created_at = 0")
        await checkpoint._conn.commit()
        await runner.purge_expired_cases()
        await register(attempt)

    monkeypatch.setattr(checkpoint, "register_supplement", expire_first)
    world.last_step = _DOWN

    async def go():
        async with _async_client() as c:
            assert (await c.post(f"/api/case/{run_id}/supplement", json=body)).status_code == 204
            await runner._running[run_id].done.wait()

    play(go())
    asyncio.run(runner.purge_expired_cases())
    assert _db("SELECT * FROM supplements") == [] and _threads() == set()


def test_original_added_in_a_failed_attempt_is_kept_for_the_retry(world, drafts):
    run_id = analyze([approval()])["run_id"]
    source = case_snapshot.put_material(b"fictional")
    fail(world, run_id, [{**word("乙.docx"), "source_id": source}])
    path, yesterday = case_snapshot.material_path(source), time.time() - 1.1 * 86400
    os.utime(path, (yesterday, yesterday))
    asyncio.run(runner.purge_expired_cases())
    supplement(run_id)
    assert os.path.exists(path)
    assert case_snapshot.load(run_id)["files"][1]["source_id"] == source


# ── 拒绝 ─────────────────────────────────────────────────────────────────────


def test_others_expired_and_unfinished_cases_are_refused(world):
    run_id = analyze([approval(), word("甲.docx")])["run_id"]
    body = request(run_id)
    for user in ("yi", "boss"):
        assert _client(user).get(f"/api/case/{run_id}/materials").status_code == 404
        refused = post(run_id, body, user)
        assert refused.status_code == 404 and refused.json() == post("0" * 32, body, user).json()
    _age(run_id, 7.01)
    assert _client().get(f"/api/case/{run_id}/materials").status_code == 410
    assert post(run_id, body).status_code == 410

    world.last_step = _DOWN
    with pytest.raises(RuntimeError):
        runner_result = asyncio.run(runner.run_analyze([approval()], True, "jia"))
        raise AssertionError(runner_result)
    failed = next(r for r in _listed(_client()) if r["status"] == "failed")
    assert (failed["can_supplement"], failed["can_reanalyze"]) == (False, True)
    assert _client().get(f"/api/case/{failed['run_id']}/materials").status_code == 422
    assert post(failed["run_id"], {**body, "version": 0}).status_code == 422


def test_lost_materials_are_explained(world):
    run_id = analyze([approval()])["run_id"]
    body = request(run_id)
    _db("DELETE FROM checkpoints WHERE json_extract(metadata, '$.step') <= 0")
    for refused in (_client().get(f"/api/case/{run_id}/materials"), post(run_id, body)):
        assert refused.status_code == 422 and "没有保存下来" in refused.json()["detail"]


def test_stale_version_unknown_material_and_nothing_kept_are_refused(world):
    run_id = analyze([approval(), word("甲.docx")])["run_id"]
    body = request(run_id)
    _save(_client(), run_id, 0, {"contract_no": "改"})
    stale = post(run_id, body)
    assert stale.status_code == 409 and stale.json()["case"]["version"] == 1
    body = request(run_id)
    unknown = post(run_id, {**body, "kept": [*body["kept"], {"id": "f" * 32, "identified_type": "合同"}]})
    assert unknown.status_code == 409
    nothing = post(run_id, {**body, "kept": [], "added": [word("乙.docx")]})
    assert nothing.status_code == 422 and "至少要保留一份" in nothing.json()["detail"]
    assert opened(run_id)["supplement_failed"] is False

    # 上次没成功的那次加的不算原有材料
    failed = fail(world, run_id, [word("乙.docx")])
    assert failed["supplement_failed"]
    only_new = [m for m in request(run_id)["kept"] if m["id"] == materials(run_id)["materials"][-1]["id"]]
    assert len(only_new) == 1 and post(run_id, {**request(run_id), "kept": only_new}).status_code == 422


def test_nothing_else_can_change_the_case_while_it_reruns(world, model):
    first, missing = _partial(world)
    case = analyze(first)
    run_id, body = case["run_id"], request(case["run_id"], missing)

    async def go():
        model.hold()
        async with _async_client() as c:
            url = f"/api/case/{run_id}"
            results = await asyncio.gather(*(c.post(f"{url}/supplement", json=body) for _ in range(2)))
            await _until(lambda: model.waiting)
            shown = (await c.get(url)).json()
            [row] = (await c.get("/api/cases")).json()
            generate = {"validated_json": case["extracted_fields"], "run_id": run_id}
            refused = [
                await c.put(f"{url}/edits", json={"version": 0, "edits": {"contract_no": "改"}}),
                await c.post("/api/generate", json=generate | {"version": 0}),
                await c.post("/api/generate", json=generate),  # 不带版本号的旧页面
                await c.post("/api/resume", json={"run_id": run_id, "decisions": {"elevator_qty": "2"}, "version": 0}),
                await c.post(f"{url}/supplement", json=body),
                await c.get(f"{url}/materials"),
            ]
            model.release()
            return results, shown, row, refused, await sc.wait(c, run_id)

    results, shown, row, refused, done = play(go())
    assert sorted(r.status_code for r in results) == [204, 409]
    assert (shown["status"], shown["supplement_failed"], shown["can_supplement"]) == ("analyzing", False, False)
    assert (row["status"], row["supplement_failed"], row["can_supplement"]) == ("analyzing", False, False)
    assert [r.status_code for r in refused] == [409] * 6
    assert (done["status"], done["edits"], done["version"], done["generated_version"]) == ("review", {}, 1, None)


def test_running_case_tells_whether_it_is_a_supplement_or_an_answer(world, model):
    """补充没成功后又回答断点（#625）：两次分析中都登记着没换进来的补充，要分得清这次在跑哪一种；跑完仍提示上次没成功。"""
    first, missing = _partial(world)
    run_id = analyze(first)["run_id"]
    body = request(run_id, missing)
    answer = {"run_id": run_id, "decisions": {"elevator_qty": "2"}, "version": 0}

    async def shown(c) -> list[tuple]:
        cases = (await c.get(f"/api/case/{run_id}")).json(), (await c.get("/api/cases")).json()[0]
        return [(case["status"], case["supplementing"], case["supplement_failed"]) for case in cases]

    async def go():
        async with _async_client() as c:
            model.hold()
            world.last_step = _DOWN
            assert (await c.post(f"/api/case/{run_id}/supplement", json=body)).status_code == 204
            await _until(lambda: model.waiting)
            seen = [await shown(c)]
            model.release()
            await sc.wait(c, run_id)
            seen.append(await shown(c))
            model.hold()
            world.last_step = None
            answering = asyncio.create_task(c.post("/api/resume", json=answer))
            await _until(lambda: model.waiting)
            seen.append(await shown(c))
            model.release()
            assert (await answering).status_code == 200
            return [*seen, await shown(c)]

    assert play(go()) == [
        [("analyzing", True, False)] * 2,
        [("pending", False, True)] * 2,
        [("analyzing", False, False)] * 2,
        [("review", False, True)] * 2,
    ]


def test_supplement_that_ends_while_the_case_is_being_read_is_still_told_as_a_supplement(world, model, monkeypatch):
    """读案件、列案件的途中补充恰好跑完：这次仍报「分析中」，也要说得出跑的是补充材料，不然结束时的提醒会说错。"""
    run_id = analyze([approval()])["run_id"]
    body = request(run_id, [word("说明.docx")])
    load_run, list_runs = checkpoint.load_run, checkpoint.list_runs
    ending = False

    def ends_after(read):
        async def wrapped(*args):
            found = await read(*args)
            if ending:
                model.release()
                await _until(lambda: not runner.is_running(run_id))
            return found

        return wrapped

    monkeypatch.setattr(checkpoint, "load_run", ends_after(load_run))
    monkeypatch.setattr(checkpoint, "list_runs", ends_after(list_runs))

    async def go(url: str) -> dict | list:
        nonlocal ending
        async with _async_client() as c:
            model.hold()
            assert (await c.post(f"/api/case/{run_id}/supplement", json=body)).status_code == 204
            await _until(lambda: model.waiting)
            ending = True
            return (await c.get(url)).json()

    world.last_step = _DOWN
    detail = play(go(f"/api/case/{run_id}"))
    ending = False
    body = request(run_id)
    [row] = play(go("/api/cases"))
    assert [(c["status"], c["supplementing"]) for c in (detail, row)] == [("analyzing", True)] * 2


def test_supplement_accepted_while_a_complaint_is_being_generated(world, model, monkeypatch):
    """生成先查过没有在跑，收尾的途中补充才受理：不能把就要换掉的结果记成已生成。"""
    case = analyze([approval()])
    run_id, body = case["run_id"], request(case["run_id"], [word("说明.docx")])
    settle, accepted = supplement_swap.settle, []

    async def go():
        model.hold()
        async with _async_client() as c:

            async def accept_meanwhile(i):
                await settle(i)
                if not accepted:  # 受理补充时自己也要收尾，只在生成这一次插进去
                    accepted.append(None)
                    accepted[0] = (await c.post(f"/api/case/{run_id}/supplement", json=body)).status_code

            monkeypatch.setattr(supplement_swap, "settle", accept_meanwhile)
            generate = {"validated_json": case["extracted_fields"], "run_id": run_id, "version": 0}
            refused = await c.post("/api/generate", json=generate)
            record = await checkpoint.load_run(run_id)
            model.release()
            return refused, record, await sc.wait(c, run_id)

    refused, record, done = play(go())
    assert accepted == [204]
    assert refused.status_code == 409 and refused.json()["case"]["status"] == "analyzing"
    assert (record.generated_version, record.first_generated_at) == (None, None)
    assert (done["status"], done["generated_before_supplement"]) == ("review", False)


def test_supplement_takes_a_place_and_waits_for_an_update(world, model, monkeypatch):
    monkeypatch.setattr(runner, "_draining", False)
    ids = [analyze([approval()])["run_id"] for _ in range(3)]
    bodies = [request(i) for i in ids]

    async def go():
        model.hold()
        async with _async_client() as c:
            started = [
                (await c.post(f"/api/case/{i}/supplement", json=b)).status_code for i, b in zip(ids, bodies)
            ]
            assert (await c.post("/drain")).json()["running"] == 2
            draining = (await c.post(f"/api/case/{ids[2]}/supplement", json=bodies[2])).status_code
            model.release()
            for i in ids[:2]:
                await sc.wait(c, i)
            return started, draining

    assert play(go()) == ([204, 204, 429], 429)
    assert post(ids[2], bodies[2]).status_code == 503


# ── 日志 ─────────────────────────────────────────────────────────────────────


def test_log_counts_pages_and_names_nothing(world, monkeypatch):
    monkeypatch.setattr(run_log, "RUN_LOG_ENABLED", True)
    first, missing = _partial(world)
    first[1] = {**first[1], "filename": f"{DEFENDANT}合同.pdf"}
    run_id = analyze(first)["run_id"]
    fail(world, run_id, missing)
    supplement(run_id, drop={"1号梯报告.pdf"}, retype={"审批表.docx": "未知"})
    keys = ("kept", "added", "removed", "retyped", "files")
    assert [[e[k] for k in keys] for e in events("supplement")] == [[4, 2, 0, 0, 6], [3, 2, 1, 1, 5]]
    done = [(e["result"], e["ocr_sent"], e["ocr_reused"]) for e in events("supplement_done")]
    # 复用：第一次合同前 5 页和 2 份报告；第二次另有那次识别的 2 份、去掉 1 份，台数又对不上，合同其余 7 页也用上。签署栏每次都另识别 1 页
    assert done == [("failed", 3, 7), ("ok", 1, 15)]
    assert len(events("run_start")) == 1  # 补充不算又分析了一个案件
    with open(run_log.RUN_LOG_PATH, encoding="utf-8") as f:
        raw = f.read()
    assert not [s for s in (DEFENDANT, "号梯报告", "审批表.docx", "XX9000050", "400000") if s in raw]
