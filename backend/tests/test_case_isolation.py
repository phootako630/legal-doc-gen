# 按账号隔离案件：只有发起分析的账号能取回、继续、接回、反馈、统计改动；别人的会话按「不存在」处理。
# LLM 一律打桩，账号与材料均为虚构。
import asyncio
import hashlib
import sqlite3
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app import config
from app.agent import checkpoint, runner
from app.agent import nodes as nodes_mod
from app.services import auth_store

_FILES = [{"filename": "审批表.pdf", "text": "虚构审批表"}]
# 金额不勾稽 → 校验断点，会话停在待律师决定处，可以测 resume
_FIELDS = {
    "total_amount": {"value": 900000, "src": "《审批表》"},
    "paid_amount": {"value": 638667.2, "src": "《审批表》"},
    "unpaid_amount": {"value": 256266.8, "src": "《审批表》"},
}


def _patch_chat(monkeypatch, runs: int = 1):
    monkeypatch.setattr(
        nodes_mod, "chat", AsyncMock(side_effect=[_FIELDS] * runs)
    )


def test_only_owner_can_read_resume_and_count_edits(monkeypatch):
    _patch_chat(monkeypatch)
    case = asyncio.run(runner.run_analyze(_FILES, True, owner="lawyer01"))
    assert case.pending is not None

    assert asyncio.run(runner.get_case(case.run_id, "lawyer02")) is None
    assert asyncio.run(runner.get_case(case.run_id, "lawyer01")).run_id == case.run_id
    assert (
        asyncio.run(runner.get_case(case.run_id, None)) is not None
    )  # 未开启登录不限制
    assert asyncio.run(runner.delivered_fields(case.run_id, "lawyer02")) is None
    with pytest.raises(KeyError):
        asyncio.run(
            runner.run_resume(case.run_id, {"total_amount": 894934}, "lawyer02")
        )


def test_legacy_run_without_owner_stays_accessible():
    # 升级前建的会话没有记录账号：不限制，随 7 天保留期自然消失
    asyncio.run(checkpoint.record_run("a" * 32))
    assert asyncio.run(checkpoint.can_access("a" * 32, "anyone"))


def test_result_by_key_only_for_owner(monkeypatch):
    _patch_chat(monkeypatch)
    first = asyncio.run(
        runner.run_analyze_once("key-owner-00001", _FILES, True, "lawyer01")
    )
    assert asyncio.run(runner.analyze_result("key-owner-00001", "lawyer02")) is None
    mine = asyncio.run(runner.analyze_result("key-owner-00001", "lawyer01"))
    assert mine.run_id == first.run_id
    # 别的账号拿同一编号再分析：按「编号对应别的请求」拒绝，接不上别人的结果
    with pytest.raises(runner.IdempotencyConflict):
        asyncio.run(
            runner.run_analyze_once("key-owner-00001", _FILES, True, "lawyer02")
        )


def test_result_of_running_analysis_only_for_owner(monkeypatch):
    gate = asyncio.Event()
    replies = iter([_FIELDS])

    async def slow_chat(*_a, **_k):
        await gate.wait()
        return next(replies)

    monkeypatch.setattr(nodes_mod, "chat", slow_chat)

    async def scenario():
        task = asyncio.create_task(
            runner.run_analyze_once("key-owner-00002", _FILES, True, "lawyer01")
        )
        for _ in range(500):
            if "key-owner-00002" in runner._inflight:
                break
            await asyncio.sleep(0.01)
        other = await runner.analyze_result(
            "key-owner-00002", "lawyer02"
        )  # 不等，直接 None
        gate.set()
        await task
        return other

    assert asyncio.run(scenario()) is None


def test_http_other_account_gets_404(monkeypatch):
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    auth_store.create_user("lawyer01", "虚构的足够长密码123")
    auth_store.create_user("lawyer02", "虚构的足够长密码456")
    owner_cookie = {"session": auth_store.create_session("lawyer01")}
    other_cookie = {"session": auth_store.create_session("lawyer02")}
    _patch_chat(monkeypatch)
    run_id = asyncio.run(runner.run_analyze(_FILES, True, owner="lawyer01")).run_id

    from app.main import app

    client = TestClient(app)
    client.cookies.update(other_cookie)
    assert client.get(f"/api/case/{run_id}").status_code == 404
    assert client.post("/api/resume", json={"run_id": run_id}).status_code == 404
    fb = {"run_id": run_id, "category": "other"}
    assert client.post("/api/feedback", json=fb).status_code == 404
    client.cookies.clear()
    client.cookies.update(owner_cookie)
    assert client.get(f"/api/case/{run_id}").status_code == 200
    assert client.post("/api/feedback", json=fb).status_code == 200


def test_admin_cannot_open_other_accounts_cases(monkeypatch):
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    for name in ("lawyer01", "boss"):
        auth_store.create_user(name, "虚构的足够长密码123")
    auth_store.set_role("boss", "admin")
    _patch_chat(monkeypatch)
    run_id = asyncio.run(runner.run_analyze(_FILES, True, owner="lawyer01")).run_id

    from app.main import app

    client = TestClient(app, cookies={"session": auth_store.create_session("boss")})
    assert client.get("/api/auth/accounts").status_code == 200  # 确实是管理员
    assert client.get(f"/api/case/{run_id}").status_code == 404
    assert client.post("/api/resume", json={"run_id": run_id}).status_code == 404


def test_old_account_opens_its_case_after_upgrade(tmp_path, monkeypatch):
    # 升级前的账号库（没有姓名、手机号、角色列）和升级前登录的会话：升级后原案件照常能打开，
    # 补了手机号、改用手机号登录后仍是同一个账号
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    path, password = tmp_path / "old-auth.sqlite", "虚构的足够长密码123"
    con = sqlite3.connect(path)
    con.executescript(
        "CREATE TABLE users (username TEXT PRIMARY KEY, password_hash TEXT NOT NULL, "
        "active INTEGER NOT NULL DEFAULT 1, created_at REAL NOT NULL, password_changed_at REAL NOT NULL);"
        "CREATE TABLE sessions (token_hash TEXT PRIMARY KEY, username TEXT NOT NULL, "
        "created_at REAL NOT NULL, expires_at REAL NOT NULL);"
    )
    con.execute(
        "INSERT INTO users VALUES ('lawyer01', ?, 1, 1.0, 1.0)", (auth_store.hash_password(password),)
    )
    digest = hashlib.sha256(b"old-session").hexdigest()
    con.execute("INSERT INTO sessions VALUES (?, 'lawyer01', 1.0, 1e12)", (digest,))
    con.commit()
    con.close()
    _patch_chat(monkeypatch)
    run_id = asyncio.run(runner.run_analyze(_FILES, True, owner="lawyer01")).run_id
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(path))

    from app.main import app

    client = TestClient(app, cookies={"session": "old-session"})
    assert client.get(f"/api/case/{run_id}").status_code == 200
    auth_store.set_profile("lawyer01", "虚构甲", "13800001234")
    fresh = TestClient(app)
    login = {"username": "138 0000 1234", "password": password}
    assert fresh.post("/api/auth/login", json=login).status_code == 200
    assert fresh.get(f"/api/case/{run_id}").status_code == 200


def test_old_database_gets_owner_column(tmp_path, monkeypatch):
    # 升级前的库没有 owner 列：启动时补上，旧会话照常可用
    path = tmp_path / "old.sqlite"
    con = sqlite3.connect(path)
    con.execute(
        "CREATE TABLE run_meta (thread_id TEXT PRIMARY KEY, created_at REAL NOT NULL)"
    )
    con.execute("INSERT INTO run_meta VALUES ('" + "b" * 32 + "', 1e12)")
    con.commit()
    con.close()
    monkeypatch.setattr(config, "CHECKPOINT_DB_PATH", str(path))

    async def scenario():
        await checkpoint.close()
        await checkpoint.get_saver()
        return await checkpoint.can_access("b" * 32, "lawyer01")

    assert asyncio.run(scenario())
    con = sqlite3.connect(path)
    assert "owner" in {row[1] for row in con.execute("PRAGMA table_info(run_meta)")}
    con.close()


def test_retry_with_key_saved_before_upgrade(monkeypatch):
    # 升级前落盘的请求编号（摘要不含账号）+ 旧会话（没记账号）：原律师用同一编号、同一材料重试，
    # 照常接回，不 409、不重跑（#93 评审）
    _patch_chat(monkeypatch)  # 只够一次分析：若重跑，mock 用尽会报错
    old = asyncio.run(runner.run_analyze(_FILES, True))  # 升级前：不记账号
    legacy_fp = runner._legacy_fingerprint(_FILES, True)
    asyncio.run(checkpoint.record_run(old.run_id, request=("key-legacy-0001", legacy_fp)))

    again = asyncio.run(
        runner.run_analyze_once("key-legacy-0001", _FILES, True, "lawyer01")
    )
    assert again.run_id == old.run_id
    # 材料不同仍然 409
    other_files = [{"filename": "审批表.pdf", "text": "另一份材料"}]
    with pytest.raises(runner.IdempotencyConflict):
        asyncio.run(
            runner.run_analyze_once("key-legacy-0001", other_files, True, "lawyer01")
        )


def test_new_key_of_other_owner_still_conflicts_even_if_legacy_shape(monkeypatch):
    # 新会话（记了账号）即使摘要按旧格式也对得上，别的账号仍然接不上
    _patch_chat(monkeypatch)
    mine = asyncio.run(runner.run_analyze(_FILES, True, owner="lawyer01"))
    legacy_fp = runner._legacy_fingerprint(_FILES, True)
    asyncio.run(checkpoint.record_run(mine.run_id, request=("key-legacy-0002", legacy_fp)))
    with pytest.raises(runner.IdempotencyConflict):
        asyncio.run(
            runner.run_analyze_once("key-legacy-0002", _FILES, True, "lawyer02")
        )
