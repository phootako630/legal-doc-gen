# 补充材料（#598）：新增的和案件里保留的内容完全相同时只留一份；案件快照没更新时也不认错；
# 新增的原件已经没有、案件里有律师没看到过的材料时，不受理。
# 经 HTTP 接口测，见 supplement_case.py。材料、名称均为虚构。
import asyncio
import hashlib
import json
import os
import sqlite3
import time

import pytest

from app import config
from app.agent import checkpoint, runner
from app.services import case_snapshot, file_store, run_log
from tests import supplement_case as sc
from tests.supplement_case import (
    World,
    analyze,
    approval,
    events,
    fail,
    materials,
    opened,
    play,
    post,
    request,
    staged,
    supplement,
    word,
)
from tests.test_my_cases import _age, _async_client, _client

pytestmark = pytest.mark.usefixtures("accounts")


@pytest.fixture
def world(monkeypatch, model) -> World:
    monkeypatch.setattr(config, "SNAPSHOT_ENABLED", True)
    return World(monkeypatch, model)


def _kept_original(f: dict, content: str = "甲") -> dict:
    """上传时存下了原件的：source_id 是内容的 sha256。"""
    return {**f, "source_id": hashlib.sha256(content.encode()).hexdigest()}


def _names(run_id: str) -> list[str]:
    return [m["filename"] for m in materials(run_id)["materials"]]


def _counts() -> list[list[int]]:
    return [[e[k] for k in ("kept", "added", "removed", "files")] for e in events("supplement")]


# ── 内容相同只留一份 ─────────────────────────────────────────────────────────


def test_resubmitting_the_same_files_after_a_lost_answer_keeps_one_copy(world, monkeypatch):
    monkeypatch.setattr(run_log, "RUN_LOG_ENABLED", True)
    run_id = analyze([approval()])["run_id"]
    added = [_kept_original(world.report(1), "报告"), _kept_original(word("说明.docx"), "说明")]
    fail(world, run_id, add=added)
    # 页面上选好的还在，原样再交；其中一份在页面上已换了名称，仍用案件里的
    done = supplement(run_id, add=[added[0], {**added[1], "filename": "说明(2).docx"}])
    assert done["status"] == "review"
    assert _names(run_id) == ["审批表.docx", "1号梯报告.pdf", "说明.docx"]
    assert staged(added[0]) == [True]  # 两份是同一个暂存文件，不能当作多出来的删掉
    assert _counts() == [[1, 2, 0, 3], [1, 2, 0, 3]]


def test_uploading_a_file_of_the_case_again_keeps_the_old_copy_and_removes_the_new(world):
    old = _kept_original(world.report(1), "报告")
    run_id = analyze([approval(), old])["run_id"]
    _age(run_id, 6)
    again = _kept_original(world.scan("又传一次.pdf", "验收报告", world.texts["1号梯报告.pdf"]), "报告")
    fail(world, run_id, add=[again])
    assert _names(run_id) == ["审批表.docx", "1号梯报告.pdf"]
    assert staged(old, again) == [True, True]  # 没成功：什么都不删，但同样随案件到期
    assert os.path.getmtime(os.path.join(file_store.UPLOAD_DIR, again["file_id"])) < time.time() - 5 * 86400
    supplement(run_id)
    assert staged(old, again) == [True, False]


def test_without_a_stored_original_only_the_same_staged_file_is_the_same(world, monkeypatch):
    monkeypatch.setattr(config, "SNAPSHOT_ENABLED", False)
    run_id = analyze([approval()])["run_id"]
    added = [world.report(1), word("说明.docx")]
    fail(world, run_id, add=added)
    supplement(run_id, add=added)
    # Word 没有暂存文件，认不出是同一份，两份都留
    assert _names(run_id) == ["审批表.docx", "1号梯报告.pdf", "说明.docx", "说明(2).docx"]


def test_same_name_with_other_content_is_kept_and_numbered(world):
    run_id = analyze([approval(), _kept_original(word("说明.docx"), "旧")])["run_id"]
    same, other = _kept_original(word("说明.docx"), "旧"), _kept_original(word("说明.docx", text="新的一份"), "新")
    supplement(run_id, add=[same, other, _kept_original(word("另一份.docx"), "另")])
    assert _names(run_id) == ["审批表.docx", "说明.docx", "说明(2).docx", "另一份.docx"]
    assert [f["text"] for f in sc.graph_values(run_id)["files"]][2] == "新的一份"


def test_replacing_a_dropped_material_with_the_same_content_keeps_the_new_one(world):
    run_id = analyze([approval(), _kept_original(world.report(1))])["run_id"]
    new = _kept_original(world.report(1))
    supplement(run_id, drop={"1号梯报告.pdf"}, add=[{**new, "filename": "换上的.pdf"}])
    assert _names(run_id) == ["审批表.docx", "换上的.pdf"]
    assert staged(new) == [True]


def test_same_content_with_another_type_is_returned_to_the_lawyer(world):
    run_id = analyze([approval(), _kept_original(word("协议.docx", "合同"))])["run_id"]
    added = _kept_original(word("补充协议.docx", "补充协议"))
    refused = post(run_id, request(run_id, add=[added]))
    assert refused.status_code == 422
    detail = refused.json()["detail"]
    assert "《补充协议.docx》" in detail and "《协议.docx》" in detail and "请去掉其中一份" in detail
    assert opened(run_id)["supplement_failed"] is False
    # 照做走得通：去掉案件里的，或改成同一个类型（按这次提交的比，不按案件里原来的）
    supplement(run_id, add=[added], retype={"协议.docx": "补充协议"})
    assert _names(run_id) == ["审批表.docx", "协议.docx"]
    supplement(run_id, add=[{**added, "identified_type": "合同"}], drop={"协议.docx"})
    assert _names(run_id) == ["审批表.docx", "补充协议.docx"]


def test_same_content_kept_twice_with_different_types_can_be_resubmitted(world):
    run_id = analyze([approval()])["run_id"]
    two = [_kept_original(word("甲.docx", "合同")), _kept_original(word("乙.docx", "补充协议"))]
    fail(world, run_id, add=two)
    refused = post(run_id, request(run_id, add=[{**two[0], "identified_type": "验收报告"}]))
    assert refused.status_code == 422 and "《甲.docx》" in refused.json()["detail"]
    supplement(run_id, add=two)
    listed = materials(run_id)["materials"]
    assert [(m["filename"], m["identified_type"]) for m in listed[1:]] == [("甲.docx", "合同"), ("乙.docx", "补充协议")]


# ── 案件快照没更新 ───────────────────────────────────────────────────────────


@pytest.fixture
def full_disk(monkeypatch):
    """案件快照写不进去；返回的是恢复用的函数。"""

    def full(*_args):
        raise OSError("虚构的磁盘已满")

    def fill():
        patch.setattr(case_snapshot, "write_text", full)
        return patch.undo

    patch = pytest.MonkeyPatch()
    yield fill
    patch.undo()


def _two_versions(world: World, scanned: bool) -> tuple[dict, dict, dict]:
    """同名、内容不同的两份，和重新上传的第一份；扫描件的页数相同。"""

    def make(content: str) -> dict:
        if scanned:
            return _kept_original(world.scan("材料.pdf", "未知", {1: "内容", 2: "内容"}), content)
        return _kept_original(word("材料.docx", text=f"内容{content}"), content)

    return make("甲"), make("乙"), make("甲")


def _sources(run_id: str) -> list[str | None]:
    """图里记的各份材料的 source_id。"""
    values = sc.graph_values(run_id)
    assert len(values["source_ids"]) == len(values["files"])
    return values["source_ids"]


@pytest.mark.parametrize("scanned", [False, True])
@pytest.mark.parametrize("why", ["写不进去", "开关关过", "写不进去，下一次又没成功"])
def test_stale_snapshot_never_drops_a_material(world, monkeypatch, full_disk, why, scanned):
    old, new, old_again = _two_versions(world, scanned)
    run_id = analyze([approval(), old])["run_id"]
    if why == "开关关过":
        monkeypatch.setattr(config, "SNAPSHOT_ENABLED", False)
        supplement(run_id, drop={old["filename"]}, add=[new])
        monkeypatch.setattr(config, "SNAPSHOT_ENABLED", True)
    else:
        recover = full_disk()
        supplement(run_id, drop={old["filename"]}, add=[new])
        if why != "写不进去":
            fail(world, run_id)
            recover()
    assert case_snapshot.load(run_id)["files"][1]["source_id"] == old["source_id"]  # 还是换之前的
    supplement(run_id, add=[old_again])
    assert len(_names(run_id)) == 3
    assert _sources(run_id) == [None, new["source_id"], old["source_id"]]


def test_resubmitting_after_a_lost_answer_keeps_one_copy_without_the_snapshot(world, full_disk):
    run_id = analyze([approval()])["run_id"]
    added = [_kept_original(word("说明.docx"))]
    full_disk()
    supplement(run_id, add=added)
    assert [f["filename"] for f in case_snapshot.load(run_id)["files"]] == ["审批表.docx"]
    supplement(run_id, add=added)
    assert _names(run_id) == ["审批表.docx", "说明.docx"]


def test_originals_stay_with_their_files_through_failures_and_reanalysis(world, full_disk):
    a, b, c = (_kept_original(word(f"{n}.docx", text=n), n) for n in "甲乙丙")
    world.last_step = RuntimeError("虚构的模型故障")
    with pytest.raises(RuntimeError):
        asyncio.run(runner.run_analyze([approval(), a, b], True, "jia"))
    world.last_step = None
    [run_id] = [row["run_id"] for row in _client().get("/api/cases").json()]

    async def reanalyze():
        async with _async_client() as client:
            assert (await client.post(f"/api/case/{run_id}/reanalyze")).status_code == 204
            await sc.wait(client, run_id)

    play(reanalyze())
    assert _sources(run_id) == [None, a["source_id"], b["source_id"]]

    fail(world, run_id, drop={"甲.docx"}, add=[c])
    assert _sources(run_id) == [None, a["source_id"], b["source_id"]]  # 没成功：案件还是原来的
    recover = full_disk()
    supplement(run_id, retype={"乙.docx": "合同"})
    recover()
    assert _sources(run_id) == [None, b["source_id"], c["source_id"]]
    asyncio.run(runner.purge_expired_cases())  # 快照补写上
    written = [(f["filename"], f["source_id"]) for f in case_snapshot.load(run_id)["files"]]
    assert written == [("审批表.docx", None), ("乙.docx", b["source_id"]), ("丙.docx", c["source_id"])]


def _register_wrong_number(filename: str, source_id: str) -> None:
    """没成功的那次登记里，这一份配上了别的编号。"""
    asyncio.run(checkpoint.close())
    with sqlite3.connect(config.CHECKPOINT_DB_PATH) as con:
        [(files,)] = con.execute("SELECT files FROM supplements").fetchall()
        wrong = [{**f, "source_id": source_id} if f["filename"] == filename else f for f in json.loads(files)]
        con.execute("UPDATE supplements SET files = ?", (json.dumps(wrong),))


@pytest.fixture
def before_upgrade():
    """像升级前那样开始分析：状态里不记 source_id。返回的是升级。"""
    graph_input = runner.graph_input
    patch = pytest.MonkeyPatch()
    patch.setattr(runner, "graph_input", lambda *a: {k: v for k, v in graph_input(*a).items() if k != "source_ids"})
    yield patch.undo
    patch.undo()


def test_case_from_before_the_upgrade_still_recognizes_the_same_content(world, before_upgrade):
    a = _kept_original(word("说明.docx"))
    run_id = analyze([approval(), a])["run_id"]
    before_upgrade()
    supplement(run_id, add=[a])
    assert _names(run_id) == ["审批表.docx", "说明.docx"]
    assert _sources(run_id) == [None, a["source_id"]]


@pytest.mark.parametrize("unfinished", [False, True])
def test_supplemented_case_from_before_the_upgrade_drops_nothing(world, monkeypatch, before_upgrade, unfinished):
    old, new, old_again = _two_versions(world, scanned=False)
    run_id = analyze([approval(), old])["run_id"]
    monkeypatch.setattr(config, "SNAPSHOT_ENABLED", False)
    supplement(run_id, drop={old["filename"]}, add=[new])
    monkeypatch.setattr(config, "SNAPSHOT_ENABLED", True)
    if unfinished:  # 又补充过一次没成功，登记里按文件名配上了旧那份的
        fail(world, run_id)
        _register_wrong_number(new["filename"], old["source_id"])
    before_upgrade()
    supplement(run_id, add=[old_again])
    assert [f["text"] for f in sc.graph_values(run_id)["files"]][1:] == ["内容乙", "内容甲"]


@pytest.mark.parametrize("scanned", [False, True])
def test_number_in_the_failed_attempt_never_overrides_the_case(world, full_disk, scanned):
    """没成功的那次由旧版代码登记：快照没更新，换上的那份按文件名配上了旧那份的编号。"""
    old, new, old_again = _two_versions(world, scanned)
    run_id = analyze([approval(), old])["run_id"]
    recover = full_disk()
    supplement(run_id, drop={old["filename"]}, add=[new])
    third = _kept_original(word("丙.docx", text="丙"), "丙")
    fail(world, run_id, add=[third])
    recover()
    _register_wrong_number(new["filename"], old["source_id"])
    supplement(run_id, add=[old_again, third])
    assert len(_names(run_id)) == 4
    assert _sources(run_id) == [None, new["source_id"], third["source_id"], old["source_id"]]


# ── 新增的原件已经没有了 ─────────────────────────────────────────────────────


def _text_pdf(world: World, name: str = "1号梯报告.pdf") -> dict:
    """暂存了原件的文字版 PDF。"""
    return _kept_original({**world.report(1), "filename": name, "is_scanned": False, "text": "虚构的报告正文"}, "报告")


def _refused(run_id: str, body: dict, reason: str) -> None:
    before = opened(run_id)
    refused = post(run_id, body)
    assert (refused.status_code, refused.json()["detail"]) == (422, reason)
    assert opened(run_id) == before


@pytest.mark.parametrize("scanned", [False, True])
def test_swapping_in_a_copy_whose_original_is_gone_is_refused(world, scanned):
    old = {**_text_pdf(world), "is_scanned": scanned}
    again = {**_text_pdf(world, "又传一次.pdf"), "is_scanned": scanned}
    run_id = analyze([approval(), old])["run_id"]
    supplement(run_id, add=[again])  # 没收到答复，其实成功了：新传的那份没用上，已删掉
    assert staged(old, again) == [True, False]
    reason = "新增的《又传一次.pdf》已不在系统里，请移除后重新上传，再点「重新分析」"
    _refused(run_id, request(run_id, drop={"1号梯报告.pdf"}, add=[again]), reason)
    assert staged(old) == [True]
    # 照做走得通：移除后重新上传
    fresh = {**_text_pdf(world, "又传一次.pdf"), "is_scanned": scanned}
    supplement(run_id, drop={"1号梯报告.pdf"}, add=[fresh])
    assert _names(run_id) == ["审批表.docx", "又传一次.pdf"] and staged(fresh) == [True]


def test_split_part_that_was_dropped_elsewhere_is_refused(world):
    """拆分出来的不能单独移除，写明是哪个文件拆出来的。"""
    run_id = analyze([approval()])["run_id"]
    added = {**_text_pdf(world, "合并(原1页).pdf"), "origin": {"filename": "合并.pdf", "pages": [1]}}
    fail(world, run_id, add=[added])
    supplement(run_id, drop={"合并(原1页).pdf"})
    reason = "新增的《合并(原1页).pdf》已不在系统里，请移除整个文件《合并.pdf》，重新上传并拆分后，再点「重新分析」"
    _refused(run_id, request(run_id, add=[added]), reason)


# ── 律师没看到过的材料 ───────────────────────────────────────────────────────


def test_material_the_lawyer_has_not_seen_is_never_dropped(world):
    run_id = analyze([approval(), word("甲.docx")])["run_id"]
    body = request(run_id, add=[word("乙.docx")], drop={"甲.docx"})
    fail(world, run_id, add=[word("别处加的.docx")])
    refused = post(run_id, body)
    assert refused.status_code == 409 and refused.json()["case"]["version"] == body["version"]  # 版本没变
    assert _names(run_id) == ["审批表.docx", "甲.docx", "别处加的.docx"]
    # 看过之后去掉的，照常去掉
    supplement(run_id, add=[word("乙.docx")], drop={"甲.docx", "别处加的.docx"})
    assert _names(run_id) == ["审批表.docx", "乙.docx"]


def test_material_left_while_being_accepted_is_never_dropped(world, monkeypatch):
    """提交先到，核对的途中别处的补充才留下新材料：登记之后再看一次时拦住。"""
    run_id = analyze([approval()])["run_id"]
    body, elsewhere = request(run_id), request(run_id, add=[word("别处加的.docx")])
    load, left = checkpoint.load_supplement, []

    async def go():
        async with _async_client() as c:

            async def leave_meanwhile(i):
                if not left:
                    left.append(None)
                    world.last_step = RuntimeError("虚构的模型故障")
                    left[0] = await sc.post_and_wait(c, i, elsewhere)
                    world.last_step = None
                return await load(i)

            monkeypatch.setattr(checkpoint, "load_supplement", leave_meanwhile)
            return await c.post(f"/api/case/{run_id}/supplement", json=body)

    assert play(go()).status_code == 409
    assert left[0]["supplement_failed"] is True
    assert _names(run_id) == ["审批表.docx", "别处加的.docx"]


def test_page_opened_before_the_upgrade_can_still_submit(world):
    run_id = analyze([approval(), word("甲.docx")])["run_id"]
    body = request(run_id, drop={"甲.docx"})
    del body["seen"]

    async def go():
        async with _async_client() as c:
            return await sc.post_and_wait(c, run_id, body)

    assert play(go())["status"] == "review"
    assert _names(run_id) == ["审批表.docx"]
