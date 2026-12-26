# 案件到期后补传定稿（#453）：待补传列表列哪些、只显示哪几项、谁看得到、去掉以后不再出现、不延长保留期。
# 与 test_final_draft 同一接缝，经 HTTP 接口走真实流程；到期清除走每小时的那一套。全部虚构数据。
import asyncio
import json
import os
import sqlite3
import threading
import time
from pathlib import Path

import pytest

from app import config
from app.agent import runner
from app.services import case_snapshot, final_draft, register_store, run_log
from tests.test_final_draft import (  # noqa: F401 — accounts、online、drafts_on 是夹具
    CONTRACT_NO,
    DEFENDANT,
    _age_snapshots,
    _analyzed,
    _case,
    _client,
    _generate,
    _kept,
    _listed,
    _revised,
    _snapshot_files,
    _submit,
    _url,
    drafts_on,
    online,
)
from tests.test_my_cases import _age

PENDING = "/api/final-drafts/pending"

pytestmark = pytest.mark.usefixtures("accounts")


@pytest.fixture(autouse=True)
def launched(accounts):
    """起诉登记表早就上线了：之后开始的案件都抄进登记库。"""
    register_store.launched_at()
    _register_sql("UPDATE launched SET at = ?", time.time() - 300 * 86400)


def _register_sql(sql: str, *args) -> None:
    with sqlite3.connect(config.REGISTER_DB_PATH) as con:
        con.execute(sql, args)


def _expire(run_id: str) -> None:
    """满 7 天，由每小时一次的清理清除。"""
    _age(run_id, 8)
    asyncio.run(runner.purge_expired_cases())


def _read_pending(c) -> dict:
    res = c.get(PENDING)
    assert res.status_code == 200, res.text
    assert set(res.json()) == {"cases", "complete"}
    return res.json()


def _pending(c) -> list[dict]:
    """列全了的。"""
    body = _read_pending(c)
    assert body["complete"] is True
    return body["cases"]


def _pending_ids(c) -> list[str]:
    return [x["run_id"] for x in _pending(c)]


def _dismiss(c, run_id: str):
    return c.post(f"{_url(run_id)}/dismiss")


def _expired_case(c, **edits: str) -> tuple[str, bytes]:
    run_id, word = _case(c, **edits)
    _expire(run_id)
    return run_id, word


# ── 列出哪些、显示什么 ─────────────────────────────────────────────────────────


def test_expired_case_shows_only_what_identifies_it_and_cannot_be_opened():
    c = _client()
    before = time.time()
    run_id, _ = _case(c)
    after = time.time()
    assert _pending(c) == []  # 没到期的在「我的案件」里，不重复列
    _expire(run_id)

    [row] = _pending(c)
    assert before <= row.pop("generated_at") <= after
    assert row == {"run_id": run_id, "defendant": DEFENDANT, "project_site": ""}
    assert c.get("/api/cases").json() == []
    assert c.get(f"/api/case/{run_id}").status_code == 404


@pytest.mark.parametrize("opened_register", [False, True])
def test_case_that_has_just_expired_is_already_listed(opened_register):
    """到期与每小时一次的清理之间：「我的案件」已经不列，登记库里可能还没有它，或还是没生成时抄的。"""
    c = _client()
    case = _analyzed(c)
    if opened_register:
        assert _pending(c) == []  # 抄了一遍，那时还没生成
    _generate(c, case)
    _age(case["run_id"], 7.01)
    assert c.get("/api/cases").json() == []
    [row] = _pending(c)
    assert (row["run_id"], row["defendant"]) == (case["run_id"], DEFENDANT) and row["generated_at"]
    asyncio.run(runner.purge_expired_cases())
    assert _pending(c) == [row]


def test_lists_only_cases_that_can_still_be_handed_in():
    c = _client()
    never_generated = _analyzed(c)["run_id"]
    submitted, word = _case(c)
    _submit(c, submitted, _revised(word))
    unmodified, _ = _case(c)
    c.post(f"{_url(unmodified)}/unmodified")
    first, _ = _case(c)
    second, _ = _case(c)
    for run_id in (never_generated, submitted, unmodified, first, second):
        _expire(run_id)
    assert _pending_ids(c) == [second, first]  # 按第一次生成的时间，晚的在前


def test_generated_before_the_feature_was_switched_on(monkeypatch):
    monkeypatch.setattr(config, "FINAL_DRAFT_ENABLED", False)
    c = _client()
    uploaded, word = _expired_case(c)
    unmodified, _ = _expired_case(c)
    monkeypatch.setattr(config, "FINAL_DRAFT_ENABLED", True)
    assert _pending_ids(c) == [unmodified, uploaded]
    draft = _revised(word)
    assert _submit(c, uploaded, draft).json()["status"] == "uploaded" and _kept(draft)
    assert c.post(f"{_url(unmodified)}/unmodified").json()["status"] == "unmodified"
    assert _pending(c) == []


@pytest.mark.parametrize("off", ["FINAL_DRAFT_ENABLED", "SNAPSHOT_ENABLED"])
def test_switched_off(monkeypatch, off):
    c = _client()
    run_id, _ = _expired_case(c)
    monkeypatch.setattr(config, off, False)
    assert c.get(PENDING).status_code == 404 == _dismiss(c, run_id).status_code
    monkeypatch.setattr(config, off, True)
    assert _pending_ids(c) == [run_id]


# ── 案件信息抄不进登记库 ───────────────────────────────────────────────────────


def _register_full(patch) -> None:
    def full(_cases):
        raise sqlite3.OperationalError("database or disk is full")

    patch.setattr(register_store, "save_cases", full)


def test_says_so_when_own_case_could_not_be_copied(monkeypatch):
    """悄悄漏掉的话，律师会以为没有要补传的。只告诉有案件没列出来的那位，别人的列表是全的。"""
    c = _client()
    run_id, _ = _case(c)
    _age(run_id, 7.01)
    with monkeypatch.context() as patch:
        _register_full(patch)
        assert _read_pending(c) == {"cases": [], "complete": False}
        for user in ("yi", "boss"):
            assert _read_pending(_client(user)) == {"cases": [], "complete": True}
    assert _pending_ids(c) == [run_id]  # 恢复后自动补上


def test_one_unreadable_case_does_not_hide_the_others():
    c = _client()
    fine, _ = _case(c)
    broken, _ = _case(c)
    for run_id in (fine, broken):
        _age(run_id, 7.01)
    with sqlite3.connect(config.CHECKPOINT_DB_PATH) as con:
        con.execute("UPDATE checkpoints SET checkpoint = X'C1' WHERE thread_id = ?", (broken,))
    body = _read_pending(c)
    assert ([x["run_id"] for x in body["cases"]], body["complete"]) == ([fine], False)


def test_nothing_is_missing_when_only_the_update_failed(monkeypatch):
    """之前抄过、只是这次没更新成的照样列得出；没生成过、已经交了的本来就不该列，都不用提醒。"""
    c = _client()
    listed, _ = _case(c)
    _age(listed, 7.01)
    assert _pending_ids(c) == [listed]
    for run_id in (_analyzed(c)["run_id"], _case(c)[0]):
        _age(run_id, 7.01)
    c.post(f"{_url(run_id)}/unmodified")
    _register_full(monkeypatch)
    assert _pending_ids(c) == [listed]


# ── 快照读不出 ─────────────────────────────────────────────────────────────────


def _snapshot(run_id: str) -> Path:
    return Path(case_snapshot.case_dir(run_id)) / "case.json"


def _unreadable(run_id: str, how: str) -> None:
    """换成打不开的东西，原来的放在一边；root 也打不开，不能靠改权限。"""
    path = _snapshot(run_id)
    os.replace(path, path.with_name("aside"))
    if how == "打开失败":
        path.mkdir()
    else:
        path.symlink_to(path)  # 指向自己：连在不在都查不出，os.path.exists 说不在


def _readable_again(run_id: str) -> None:
    path = _snapshot(run_id)
    path.unlink() if path.is_symlink() else path.rmdir()
    os.replace(path.with_name("aside"), path)


@pytest.mark.parametrize("how", ["打开失败", "状态读不出"])
def test_says_so_when_a_snapshot_cannot_be_read_for_now(how, caplog):
    c = _client()
    fine, _ = _expired_case(c)
    broken, _ = _expired_case(c)
    _unreadable(broken, how)
    body = _read_pending(c)
    assert ([x["run_id"] for x in body["cases"]], body["complete"]) == ([fine], False)
    _dismiss(c, fine)
    assert _read_pending(c) == {"cases": [], "complete": False}
    assert _read_pending(_client("yi")) == {"cases": [], "complete": True}
    assert broken not in caplog.text and DEFENDANT not in caplog.text
    _readable_again(broken)
    assert _pending_ids(c) == [broken]


@pytest.mark.parametrize("left", [0, 200])
def test_damaged_snapshot_is_treated_as_gone(left):
    """刷新也好不了，本来就交不了：提示会一直留到快照清除，不如不提。"""
    c = _client()
    run_id, _ = _expired_case(c)
    path = _snapshot(run_id)
    path.write_bytes(path.read_bytes()[:left])
    assert _read_pending(c) == {"cases": [], "complete": True}


def test_unreadable_case_that_would_not_be_listed_anyway_is_not_mentioned():
    c = _client()
    never_generated = _analyzed(c)["run_id"]
    submitted, _ = _case(c)
    dismissed, _ = _case(c)
    c.post(f"{_url(submitted)}/unmodified")
    _dismiss(c, dismissed)
    for run_id in (never_generated, submitted, dismissed):
        _age(run_id, 7.01)
        assert _pending(c) == []  # 抄进登记库
        _unreadable(run_id, "打开失败")
    assert _read_pending(c) == {"cases": [], "complete": True}


def test_submitted_case_with_a_damaged_draft_record_is_not_listed_again():
    c = _client()
    run_id, word = _expired_case(c)
    _submit(c, run_id, _revised(word))
    (_snapshot(run_id).parent / "final_draft.json").write_text("{坏了", encoding="utf-8")
    assert _read_pending(c) == {"cases": [], "complete": True}


# ── 补传、去掉 ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("action", ["upload", "unmodified", "dismiss"])
def test_handled_case_leaves_the_list_for_good_and_the_register_stays_the_same(action):
    c, boss = _client(), _client("boss")
    entry = {"defendant": DEFENDANT, "contract_no": "XG-2099-0001", "received_on": "2020-01-01"}
    assert boss.post("/api/register/entries", json=entry).status_code == 204
    other, _ = _expired_case(c)
    run_id, word = _expired_case(c)
    register = boss.get("/api/register").json()
    assert [e["status"] for e in register["entries"]] == ["generated"]
    assert _pending_ids(c) == [run_id, other]

    if action == "upload":
        res = _submit(c, run_id, _revised(word))
    elif action == "unmodified":
        res = c.post(f"{_url(run_id)}/unmodified")
    else:
        res = _dismiss(c, run_id)
        assert _dismiss(c, run_id).status_code == 204  # 再点一次也不报错
    assert res.status_code in (200, 204), res.text

    assert _pending_ids(c) == [other]
    asyncio.run(runner.purge_expired_cases())
    assert _pending_ids(_client()) == [other]  # 重新登录、清理过也一样
    assert boss.get("/api/register").json() == register


def test_wrong_file_is_questioned_before_it_is_saved():
    """快照还在，到期后同样认得出是不是本案的。"""
    c = _client()
    run_id, word = _expired_case(c)
    _, other = _case(c, defendant_name="虚构庚辛置业有限公司", contract_no="XG-2099-0009")
    assert _submit(c, run_id, other).status_code == 409
    assert _pending_ids(c) == [run_id]
    assert _submit(c, run_id, word).status_code == 200


# ── 补传时已经交过了：另一个标签页交的，或上次其实存上了、只是没收到答复 ─────────────


def _hand_in(c, run_id: str, action: str, content: bytes, **form):
    if action == "upload":
        return _submit(c, run_id, content, **form)
    return c.post(f"{_url(run_id)}/unmodified", data=form)


@pytest.mark.parametrize("again", ["upload", "unmodified"])
@pytest.mark.parametrize("first", ["upload", "unmodified"])
def test_late_draft_never_replaces_one_already_handed_in(first, again):
    c = _client()
    run_id, word = _expired_case(c)
    assert _hand_in(c, run_id, first, _revised(word, "先交的"), late="true").status_code == 200
    before = _snapshot_files()
    res = _hand_in(c, run_id, again, _revised(word, "旧页面上再交的"), late="true")
    assert (res.status_code, res.json().get("reason")) == (409, "already_submitted")
    assert "已经交过定稿" in res.json()["detail"]
    assert _snapshot_files() == before


def test_late_draft_does_not_replace_one_whose_record_is_damaged():
    """记录读不出来也是交过。"""
    c = _client()
    run_id, word = _expired_case(c)
    _submit(c, run_id, _revised(word), late="true")
    (_snapshot(run_id).parent / "final_draft.json").write_text("{坏了", encoding="utf-8")
    before = _snapshot_files()
    for action in ("upload", "unmodified"):
        assert _hand_in(c, run_id, action, word, late="true").status_code == 409
    assert _snapshot_files() == before


def test_only_one_of_two_late_drafts_sent_together_is_kept(monkeypatch):
    """两份都检查完文件、都还没存时才放行：只在收到时看一眼交没交过的，两份都会存上。"""
    c = _client()
    run_id, word = _expired_case(c)
    drafts = [_revised(word, "第一份"), _revised(word, "第二份")]
    both_checked = threading.Barrier(len(drafts))
    read = final_draft.docx_text

    def read_then_wait(*args):
        text = read(*args)
        both_checked.wait(timeout=20)
        return text

    monkeypatch.setattr(final_draft, "docx_text", read_then_wait)
    results = {}
    threads = [
        threading.Thread(target=lambda d=d: results.update({d: _submit(_client(), run_id, d, late="true")}))
        for d in drafts
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(res.status_code for res in results.values()) == [200, 409]
    assert [_kept(d) for d in drafts] == [results[d].status_code == 200 for d in drafts]


def test_replacing_before_the_case_expires_is_unchanged():
    c = _client()
    run_id, word = _case(c)
    first, second = _revised(word, "第一稿"), _revised(word, "第二稿")
    assert _submit(c, run_id, first).status_code == 200
    assert _submit(c, run_id, second).json()["status"] == "uploaded"
    assert _kept(second) and not _kept(first)
    assert c.post(f"{_url(run_id)}/unmodified").json()["status"] == "unmodified"
    assert not _kept(second)


# ── 谁看得到、保留多久 ─────────────────────────────────────────────────────────


def test_others_neither_see_nor_dismiss_it():
    c = _client()
    run_id, _ = _expired_case(c)
    missing = _dismiss(c, "0" * 32)
    assert missing.status_code == 404
    for user in ("yi", "boss"):  # 管理员没有例外
        other = _client(user)
        assert _pending(other) == []
        res = _dismiss(other, run_id)
        assert (res.status_code, res.json()) == (404, missing.json())
    assert _pending_ids(c) == [run_id]


def test_owner_is_taken_from_the_snapshot():
    """登记库里记的是别人也不算数：到期前后都只看快照里的发起账号。"""
    c = _client()
    run_id, _ = _expired_case(c)
    _register_sql("UPDATE case_briefs SET owner = 'yi'")
    assert _pending(_client("yi")) == []
    assert _submit(_client("yi"), run_id, b"").status_code == 404


def test_nothing_is_kept_longer():
    c = _client()
    dismissed, _ = _expired_case(c)
    submitted, word = _expired_case(c)
    left, _ = _expired_case(c)
    _age_snapshots(179)
    _dismiss(c, dismissed)
    _submit(c, submitted, _revised(word))
    assert _pending_ids(c) == [left]
    case_snapshot.purge_old(retention_days=178)
    # 去掉的记号随快照一起删；登记库里还有这几件，但交不了了，不再列出
    ids = (dismissed, submitted, left)
    assert not [p for p in _snapshot_files() if "calls" not in p.parts and any(i in str(p) for i in ids)]
    assert _pending(c) == []
    assert _dismiss(c, left).status_code == 404

    # 登记信息照原来的天数清除，列出、补传、去掉都不影响
    now = time.time()
    keep = config.REGISTER_RETENTION_DAYS * 86400
    assert register_store.purge(now + keep - 3600) == (0, 0)
    assert register_store.purge(now + keep + 1) == (0, 3)


def test_marker_is_private_and_nothing_personal_is_logged(caplog):
    c = _client()
    with caplog.at_level("INFO"):
        run_id, _ = _expired_case(c)
        assert _pending_ids(c) == [run_id]
        _dismiss(c, run_id)
        _dismiss(_client("yi"), run_id)
    for path in [Path(config.SNAPSHOT_DIR), *Path(config.SNAPSHOT_DIR).rglob("*")]:
        assert path.stat().st_mode & 0o777 == (0o700 if path.is_dir() else 0o600), path
    raw = Path(run_log.RUN_LOG_PATH).read_text(encoding="utf-8")
    [event] = [e for e in map(json.loads, raw.splitlines()) if e["event"] == "final_draft"]
    assert (event["run_id"], event["action"], event["result"]) == (run_id, "dismiss", "ok")
    for secret in (DEFENDANT, CONTRACT_NO):
        assert secret not in raw and secret not in caplog.text
