# 补充材料（#598）：新增的和案件里保留的内容完全相同时只留一份；提交时案件里有律师没看到过的材料，不受理。
# 经 HTTP 接口测，见 supplement_case.py。材料、名称均为虚构。
import hashlib
import json
import os
import time

import pytest

from app import config
from app.agent import checkpoint
from app.services import file_store, run_log
from tests import supplement_case as sc
from tests.supplement_case import (
    World,
    analyze,
    approval,
    materials,
    opened,
    play,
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


def _fail(world: World, run_id: str, **change) -> None:
    """补充一次，最后一步出错。"""
    world.last_step = RuntimeError("虚构的模型故障")
    assert supplement(run_id, **change)["supplement_failed"] is True
    world.last_step = None


def _names(run_id: str) -> list[str]:
    return [m["filename"] for m in materials(run_id)["materials"]]


def _post(run_id: str, body: dict):
    return _client().post(f"/api/case/{run_id}/supplement", json=body)


def _counts() -> list[list[int]]:
    with open(run_log.RUN_LOG_PATH, encoding="utf-8") as f:
        events = [json.loads(line) for line in f]
    return [[e[k] for k in ("kept", "added", "removed", "files")] for e in events if e["event"] == "supplement"]


# ── 内容相同只留一份 ─────────────────────────────────────────────────────────


def test_resubmitting_the_same_files_after_a_lost_answer_keeps_one_copy(world, monkeypatch):
    monkeypatch.setattr(run_log, "RUN_LOG_ENABLED", True)
    run_id = analyze([approval()])["run_id"]
    added = [_kept_original(world.report(1), "报告"), _kept_original(word("说明.docx"), "说明")]
    _fail(world, run_id, add=added)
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
    _fail(world, run_id, add=[again])
    assert _names(run_id) == ["审批表.docx", "1号梯报告.pdf"]
    assert staged(old, again) == [True, True]  # 没成功：什么都不删，但同样随案件到期
    assert os.path.getmtime(os.path.join(file_store.UPLOAD_DIR, again["file_id"])) < time.time() - 5 * 86400
    supplement(run_id)
    assert staged(old, again) == [True, False]


def test_without_a_stored_original_only_the_same_staged_file_is_the_same(world, monkeypatch):
    monkeypatch.setattr(config, "SNAPSHOT_ENABLED", False)
    run_id = analyze([approval()])["run_id"]
    added = [world.report(1), word("说明.docx")]
    _fail(world, run_id, add=added)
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
    refused = _post(run_id, request(run_id, add=[added]))
    assert refused.status_code == 422
    detail = refused.json()["detail"]
    assert "《补充协议.docx》" in detail and "《协议.docx》" in detail and "请去掉其中一份" in detail
    assert opened(run_id)["supplement_failed"] is False
    # 照做走得通：去掉案件里的，或改成同一个类型（按这次提交的比，不按案件里原来的）
    supplement(run_id, add=[added], retype={"协议.docx": "补充协议"})
    assert _names(run_id) == ["审批表.docx", "协议.docx"]
    supplement(run_id, add=[{**added, "identified_type": "合同"}], drop={"协议.docx"})
    assert _names(run_id) == ["审批表.docx", "补充协议.docx"]


# ── 律师没看到过的材料 ───────────────────────────────────────────────────────


def test_material_the_lawyer_has_not_seen_is_never_dropped(world):
    run_id = analyze([approval(), word("甲.docx")])["run_id"]
    body = request(run_id, add=[word("乙.docx")], drop={"甲.docx"})
    _fail(world, run_id, add=[word("别处加的.docx")])
    refused = _post(run_id, body)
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
