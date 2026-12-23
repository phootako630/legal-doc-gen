# 账号管理：邀请 / 重设链接的签发与使用、管理员角色、手机号登录、旧库就地升级（人名、手机号均为虚构）
import asyncio
import json
import os
import sqlite3
import threading
import time
from unittest.mock import AsyncMock

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app import config
from app.agent import runner
from app.main import app
from app.routers import auth as auth_router
from app.services import account_links, auth_store, file_store, run_log
from app.services.auth_store import AuthError
from app.services.login_guard import guard
from app.services.phone_number import normalize_phone
from scripts import manage_users

PW = "correct-horse-1"
NEW_PW = "brand-new-pass-2"
PHONE = "13800001234"
PHONE2 = "13800005678"
BASE = "/api/auth/accounts"


@pytest.fixture(autouse=True)
def auth_on(monkeypatch):
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    auth_store.create_user("boss", PW)
    auth_store.set_role("boss", "admin")
    auth_store.create_user("lawyer01", PW)


def _client(username: str | None = None) -> TestClient:
    c = TestClient(app)
    if username:
        c.cookies.update({"session": auth_store.create_session(username)})
    return c


def _invite(name: str = "虚构甲", phone: str = PHONE) -> str:
    res = _client("boss").post(
        f"{BASE}/invites", json={"people": [{"display_name": name, "phone": phone}]}
    )
    assert res.status_code == 200, res.text
    return res.json()[0]["token"]


def _reset(username: str = "lawyer01") -> str:
    res = _client("boss").post(f"{BASE}/reset-link", json={"username": username})
    assert res.status_code == 200, res.text
    return res.json()["token"]


def _open(token: str):
    return _client().post("/api/auth/link", json={"token": token})


def _redeem(token: str, password: str = NEW_PW, client: TestClient | None = None, accept=True):
    return (client or _client()).post(
        "/api/auth/link/redeem",
        json={"token": token, "password": password, "notice_accepted": accept},
    )


def _use(token: str, password: str = NEW_PW) -> str:
    """不经接口直接用掉链接，返回内部账号名。"""
    return account_links.redeem(token, password, notice_accepted=True).username


def _login(name: str, password: str = PW, ip: str = "1.2.3.4"):
    return _client().post(
        "/api/auth/login",
        json={"username": name, "password": password},
        headers={"X-Real-IP": ip},
    )


def _accounts() -> dict:
    return _client("boss").get(BASE).json()


def _account(username: str) -> auth_store.UserInfo:
    user = auth_store.get_user(username)
    assert user is not None
    return user


# ── 手机号归一化 ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "raw",
    [
        "13800001234", " 138 0000 1234 ", "138-0000-1234", "+86 138 0000 1234", "+8613800001234",
        "8613800001234", "0086-138-0000-1234", "１３８００００１２３４", "\u202d138 0000 1234\u202c",
        "138—0000—1234",
    ],
)
def test_phone_variants_become_one_number(raw):
    assert normalize_phone(raw) == PHONE


@pytest.mark.parametrize(
    "raw", ["", "1380000123", "138000012345", "12800001234", "lawyer01", "138x00001234", "86138"]
)
def test_not_a_phone(raw):
    assert normalize_phone(raw) is None


# ── 邀请与开通 ─────────────────────────────────────────────────────────────────


def test_invite_open_activate_then_login_by_phone():
    token = _invite(phone="+86 138-0000-1234")
    assert _open(token).json() == {
        "kind": "invite", "display_name": "虚构甲", "login_name": PHONE,
    }
    c = _client()
    res = _redeem(token, client=c)
    assert res.status_code == 200
    me = c.get("/api/auth/me").json()  # 开通后直接进入系统
    assert me["display_name"] == "虚构甲" and me["role"] == "lawyer"
    assert PHONE not in me["username"]
    assert c.get("/api/branches").status_code == 200
    for name in (PHONE, "138 0000 1234", "+86138-0000-1234"):
        assert _login(name, NEW_PW).json()["username"] == me["username"]
    item = next(a for a in _accounts()["accounts"] if a["username"] == me["username"])
    assert item["phone"] == PHONE and item["last_login_at"] == pytest.approx(time.time(), abs=60)
    assert _accounts()["invites"] == []


def test_opening_does_not_consume_the_link():
    # 微信会预览链接：打开多少次都不算用掉
    token = _invite()
    for _ in range(5):
        assert _open(token).status_code == 200
    # 密码太短、没勾选「已知晓」：改好后还能用同一个链接
    assert "至少 10 位" in _redeem(token, "short").json()["detail"]
    refused = _redeem(token, accept=False)
    assert refused.status_code == 400 and "已知晓" in refused.json()["detail"]
    assert _redeem(token).status_code == 200


def test_used_link_cannot_be_used_again():
    token = _invite()
    assert _redeem(token).status_code == 200
    for res in (_open(token), _redeem(token, "another-pass-3")):
        assert res.status_code == 410
        assert "已经用过" in res.json()["detail"] and "联系管理员" in res.json()["detail"]
    assert _login(PHONE, NEW_PW).status_code == 200


def test_expired_link(monkeypatch):
    token, reset = _invite(), _reset()
    later = time.time() + config.RESET_LINK_HOURS * 3600 + 1
    monkeypatch.setattr(time, "time", lambda: later)
    assert _open(token).status_code == 200  # 邀请链接 7 天有效
    assert "已过期" in _open(reset).json()["detail"]
    later += config.INVITE_LINK_DAYS * 86400
    for res in (_open(token), _redeem(token), _redeem(reset)):
        assert res.status_code == 410 and "已过期" in res.json()["detail"]
    # 过期的邀请仍列出，可以重新生成
    (row,) = _accounts()["invites"]
    assert row["expired"] is True
    new = _client("boss").post(f"{BASE}/invites/renew", json={"id": row["id"]}).json()
    assert _open(new["token"]).json()["login_name"] == PHONE


def test_expired_invite_is_replaced_by_a_new_one(monkeypatch):
    old = _invite()
    later = time.time() + config.INVITE_LINK_DAYS * 86400 + 1
    monkeypatch.setattr(time, "time", lambda: later)
    new = _invite()
    assert len(_accounts()["invites"]) == 1
    assert _open(old).status_code == 410 and _open(new).status_code == 200


def test_long_expired_invites_are_deleted(monkeypatch):
    _invite()
    later = time.time() + (config.INVITE_LINK_DAYS + config.ACCOUNT_LINK_KEEP_DAYS) * 86400 + 1
    monkeypatch.setattr(time, "time", lambda: later)
    _invite("虚构乙", PHONE2)
    with sqlite3.connect(config.AUTH_DB_PATH) as conn:
        phones = [r[0] for r in conn.execute("SELECT phone FROM account_links")]
    assert phones == [PHONE2]


class _OneRound(Exception):
    """定时清理跑完一轮、开始等下一轮时抛出，结束循环。"""


def _purge_events() -> list[dict]:
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(asyncio, "sleep", AsyncMock(side_effect=_OneRound))
        with pytest.raises(_OneRound):
            asyncio.run(runner.retention_loop())
    with open(run_log.RUN_LOG_PATH, encoding="utf-8") as f:
        return [e for e in map(json.loads, f) if e["event"].startswith("purge")]


def test_hourly_purge_deletes_long_expired_links():
    # 不必等到有人再生成链接：手机号不会一直留在库里
    for days, phone in ((29, PHONE2), (31, PHONE)):
        token = _invite(phone=phone)
        with sqlite3.connect(config.AUTH_DB_PATH) as conn:
            conn.execute(
                "UPDATE account_links SET expires_at = ? WHERE token_hash = ?",
                (time.time() - days * 86400, auth_store.token_hash(token)),
            )
    (links,) = [e for e in _purge_events() if e["event"] == "purge_links"]
    assert links["links"] == 1 and PHONE not in str(links)
    assert [i.phone for i in account_links.open_invites()] == [PHONE2]


@pytest.mark.parametrize("broken", ["链接", "案件"])
def test_link_purge_and_case_purge_do_not_block_each_other(broken, monkeypatch):
    def fail():
        raise sqlite3.OperationalError(PHONE)

    module, name = (account_links, "purge_old") if broken == "链接" else (file_store, "purge_expired")
    monkeypatch.setattr(module, name, fail)
    events = {e["event"]: e for e in _purge_events()}
    expected = {"purge", "purge_links_error"} if broken == "链接" else {"purge_error", "purge_links"}
    assert set(events) == expected | {"purge_register"} and PHONE not in str(events)


def test_purging_cases_alone_leaves_links_to_the_loop():
    # 恢复会话遇到过期时只清案件，不碰账号库
    _invite()
    asyncio.run(runner.purge_expired_cases())
    with open(run_log.RUN_LOG_PATH, encoding="utf-8") as f:
        assert "purge_links" not in f.read()


def test_purge_does_not_create_account_db_when_login_is_off(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "AUTH_ENABLED", False)
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "none" / "auth.sqlite"))
    assert [e["event"] for e in _purge_events()] == ["purge", "purge_register"]
    assert not os.path.exists(tmp_path / "none")


def test_revoke_and_renew():
    first = _invite()
    boss = _client("boss")
    (row,) = _accounts()["invites"]
    renewed = boss.post(f"{BASE}/invites/renew", json={"id": row["id"]}).json()
    assert "已作废" in _open(first).json()["detail"]  # 重新生成后旧链接失效
    assert _open(renewed["token"]).status_code == 200
    assert boss.post(f"{BASE}/invites/revoke", json={"id": renewed["id"]}).status_code == 204
    for res in (_open(renewed["token"]), _redeem(renewed["token"])):
        assert res.status_code == 410 and "已作废" in res.json()["detail"]
    assert _accounts()["invites"] == []
    # 已作废的不能再作废或重新生成
    for action in ("renew", "revoke"):
        assert boss.post(f"{BASE}/invites/{action}", json={"id": renewed["id"]}).status_code == 400


def test_unknown_token():
    res = _open("x" * 43)
    assert res.status_code == 410 and "联系管理员" in res.json()["detail"]


def test_batch_invite_is_all_or_nothing():
    auth_store.set_profile("lawyer01", "虚构丙", PHONE2)
    people = [
        ("虚构甲", PHONE), ("虚构乙", "123"), ("", "13800001111"), ("虚构丁", "138 0000 1234"),
        ("虚构丙", PHONE2),
    ]
    res = _client("boss").post(
        f"{BASE}/invites", json={"people": [{"display_name": n, "phone": p} for n, p in people]}
    )
    assert res.status_code == 400
    lines = res.json()["detail"].split("\n")
    assert [line[:3] for line in lines] == ["第 2", "第 3", "第 4", "第 5"]
    assert "格式不正确" in lines[0] and "姓名" in lines[1]
    assert "重复" in lines[2] and "已经有账号（虚构丙）" in lines[3]
    assert _accounts()["invites"] == []

    ok = _client("boss").post(
        f"{BASE}/invites",
        json={"people": [{"display_name": n, "phone": p} for n, p in [people[0], ("虚构乙", "13800001111")]]},
    ).json()
    assert [x["display_name"] for x in ok] == ["虚构甲", "虚构乙"]
    assert len({x["token"] for x in ok}) == 2
    again = _client("boss").post(
        f"{BASE}/invites", json={"people": [{"display_name": "虚构甲", "phone": PHONE}]}
    )
    assert again.status_code == 400 and "重新生成" in again.json()["detail"]


def test_link_table_keeps_only_digests_and_drops_personal_data_after_use():
    token = _invite()
    with sqlite3.connect(config.AUTH_DB_PATH) as conn:
        assert token not in str(conn.execute("SELECT * FROM account_links").fetchall())
    _redeem(token)
    with sqlite3.connect(config.AUTH_DB_PATH) as conn:
        row = conn.execute("SELECT display_name, phone, used_at FROM account_links").fetchone()
    assert row[:2] == (None, None) and row[2] is not None


def _race(actions) -> list:
    """所有动作同时起跑，返回各自的结果或抛出的 AuthError。"""
    barrier = threading.Barrier(len(actions))
    results: list = [None] * len(actions)

    def run(i, action):
        barrier.wait()
        try:
            results[i] = action()
        except AuthError as exc:
            results[i] = exc

    threads = [threading.Thread(target=run, args=(i, a)) for i, a in enumerate(actions)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


@pytest.mark.parametrize("kind", ["invite", "reset"])
def test_concurrent_submits_only_one_wins(kind, monkeypatch):
    # 去掉密码哈希的耗时差异，让所有线程挤在事务上
    token = _invite() if kind == "invite" else _reset()
    gate = threading.Barrier(8)
    real_hash = auth_store.hash_password

    def hash_then_wait(password):
        digest = real_hash(password)
        gate.wait()  # 8 个提交都通过了事前查询，才一起进事务
        return digest

    monkeypatch.setattr(auth_store, "hash_password", hash_then_wait)
    results = _race(
        [lambda i=i: _use(token, f"password-no-{i:04d}") for i in range(8)]
    )
    winners = [i for i, r in enumerate(results) if isinstance(r, str)]
    assert len(winners) == 1
    assert all("已经用过" in str(r) for i, r in enumerate(results) if i != winners[0])
    # 生效的是赢的那次提交的密码
    username = results[winners[0]]
    assert auth_store.check_password(username, f"password-no-{winners[0]:04d}")
    assert len(auth_store.list_users()) == (3 if kind == "invite" else 2)


def test_link_endpoints_are_rate_limited(monkeypatch):
    monkeypatch.setattr(auth_router.link_limiter, "limit", 3)
    c = _client()

    def hit(path, ip):
        body = {"token": "x" * 43, "password": NEW_PW, "notice_accepted": True}
        return c.post(path, json=body, headers={"X-Real-IP": ip}).status_code

    assert [hit("/api/auth/link", "9.9.9.9") for _ in range(2)] == [410, 410]
    assert hit("/api/auth/link/redeem", "9.9.9.9") == 410
    assert hit("/api/auth/link/redeem", "9.9.9.9") == 429
    assert hit("/api/auth/link", "9.9.9.9") == 429
    assert hit("/api/auth/link", "8.8.8.8") == 410  # 只限来源 IP


def test_notice_must_be_accepted_to_open_an_account():
    # 规则在服务层：不经接口直接调用也绕不过，且链接不算用掉
    token = _invite()
    with pytest.raises(AuthError, match="已知晓"):
        account_links.redeem(token, NEW_PW, notice_accepted=False)
    assert len(auth_store.list_users()) == 2
    assert _use(token)


# ── 重设密码 ───────────────────────────────────────────────────────────────────


def test_reset_link_logs_out_everywhere_else():
    old = _client("lawyer01")
    token = _reset()
    assert _open(token).json() == {
        "kind": "reset", "display_name": "lawyer01", "login_name": "lawyer01",
    }
    assert old.get("/api/branches").status_code == 200  # 只打开链接不影响原来的登录
    here = _client()
    assert _redeem(token, client=here, accept=False).status_code == 200
    assert here.get("/api/branches").status_code == 200
    assert old.get("/api/branches").status_code == 401
    assert _login("lawyer01", PW).status_code == 401
    assert _login("lawyer01", NEW_PW).status_code == 200
    assert _redeem(token).status_code == 410


def test_new_reset_link_replaces_the_old_one():
    first, second = _reset(), _reset()
    assert _open(first).status_code == 410 and _open(second).status_code == 200


def test_changing_password_or_disabling_revokes_pending_reset_link():
    token = _reset()
    auth_store.set_password("lawyer01", NEW_PW)
    assert "已作废" in _redeem(token).json()["detail"]

    token = _reset()
    auth_store.set_active("lawyer01", False)
    assert _redeem(token).status_code == 410
    refused = _client("boss").post(f"{BASE}/reset-link", json={"username": "lawyer01"})
    assert refused.status_code == 400 and "已停用" in refused.json()["detail"]
    auth_store.set_active("lawyer01", True)
    assert _open(token).status_code == 410  # 重新启用后旧链接也不复活


def test_reset_link_survives_phone_change():
    # 重设链接认账号，不认手机号；打开时显示的是现在的登录名
    token = _reset()
    auth_store.set_profile("lawyer01", "虚构丙", PHONE2)
    assert _open(token).json()["login_name"] == PHONE2
    assert _redeem(token).status_code == 200


def test_reset_clears_login_lock():
    for _ in range(config.LOGIN_MAX_FAILURES):
        _login("lawyer01", "nope-nope-1", ip="testclient")
    assert _login("lawyer01", ip="testclient").status_code == 429
    assert _redeem(_reset()).status_code == 200
    assert _login("lawyer01", NEW_PW, ip="testclient").status_code == 200


def test_reset_on_the_phone_unlocks_the_office_computer():
    office, phone = "1.1.1.1", "9.9.9.9"
    for _ in range(config.LOGIN_MAX_FAILURES):
        _login("lawyer01", "nope-nope-1", ip=office)
        _login("boss", "nope-nope-1", ip=office)
    res = _client().post(
        "/api/auth/link/redeem",
        json={"token": _reset(), "password": NEW_PW},
        headers={"X-Real-IP": phone},
    )
    assert res.status_code == 200
    assert _login("lawyer01", NEW_PW, ip=office).status_code == 200
    assert _login("boss", ip=office).status_code == 429  # 别的账号照旧锁着
    # 这个 IP 的累计次数没有清零：再错够次数，整个 IP 锁定
    left = config.LOGIN_MAX_FAILURES_PER_IP - 2 * config.LOGIN_MAX_FAILURES
    for i in range(left):
        assert _login(f"nobody{i}", "nope-nope-1", ip=office).status_code == 401
    assert _login("lawyer01", NEW_PW, ip=office).status_code == 429


# ── 校验密码与写入之间被别人抢先（重设、停用）──────────────────────────────────


def _just_before(monkeypatch, name: str, action) -> None:
    """auth_store.<name> 第一次被调用时，先做完 action 再执行。"""
    real = getattr(auth_store, name)

    def late(*args, **kwargs):
        monkeypatch.setattr(auth_store, name, real)
        action()
        return real(*args, **kwargs)

    monkeypatch.setattr(auth_store, name, late)


def _sessions(username: str) -> int:
    with sqlite3.connect(config.AUTH_DB_PATH) as conn:
        sql = "SELECT COUNT(*) FROM sessions WHERE username = ?"
        return conn.execute(sql, (username,)).fetchone()[0]


@pytest.mark.parametrize("action", ["reset", "disable"])
def test_login_loses_to_a_reset_or_disable_in_between(action, monkeypatch):
    token = _reset()
    _just_before(
        monkeypatch,
        "create_session",
        lambda: _use(token) if action == "reset" else auth_store.set_active("lawyer01", False),
    )
    res = _login("lawyer01")
    assert res.status_code == 401 and res.json()["detail"] == "账号或密码不正确"
    assert _sessions("lawyer01") == 0  # 重新启用后也没有会话可复活


def test_changing_password_with_the_old_one_loses_to_a_reset(monkeypatch):
    holder, token = _client("lawyer01"), _reset()
    _just_before(monkeypatch, "set_password", lambda: _use(token))
    res = holder.post(
        "/api/auth/change-password",
        json={"old_password": PW, "new_password": "someone-else-3"},
    )
    assert res.status_code == 400 and res.json()["detail"] == "当前密码不正确"
    assert _login("lawyer01", NEW_PW).status_code == 200  # 本人刚设的密码没被盖掉
    assert holder.get("/api/branches").status_code == 401


@pytest.mark.parametrize("kind", ["invite", "reset"])
def test_link_leaves_no_session_when_account_is_disabled_in_between(kind, monkeypatch):
    token = _invite() if kind == "invite" else _reset()

    def disable_the_user():
        (username,) = {u.username for u in auth_store.list_users()} - (
            {"boss", "lawyer01"} if kind == "invite" else {"boss"}
        )
        disabled.append(username)
        auth_store.set_active(username, False)

    disabled: list[str] = []
    _just_before(monkeypatch, "create_session", disable_the_user)
    res = _redeem(token)
    assert res.status_code == 410 and "已停用" in res.json()["detail"]
    assert "session" not in res.cookies and _sessions(disabled[0]) == 0


@pytest.mark.parametrize("kind", ["invite", "reset"])
def test_link_leaves_no_session_when_password_is_reset_again_in_between(kind, monkeypatch):
    # 第一条链接设好密码、还没建会话时，第二条重设链接又换了密码并清掉所有登录：第一次的登录不能再冒出来
    first = _invite() if kind == "invite" else _reset()
    username = "lawyer01"

    def reset_again():
        nonlocal username
        if kind == "invite":
            (username,) = {u.username for u in auth_store.list_users()} - {"boss", "lawyer01"}
        _use(_reset(username), "latest-pass-3")

    # 第二次重设里 _client("boss") 也会建会话，不受影响：_just_before 只拦第一次
    _just_before(monkeypatch, "create_session", reset_again)
    res = _redeem(first)
    assert res.status_code == 410
    assert res.json()["detail"] == "密码刚刚又被重设，请用最新的密码登录"
    assert "session" not in res.cookies and _sessions(username) == 0
    assert _login(username, NEW_PW).status_code == 401
    assert _login(username, "latest-pass-3").status_code == 200


# ── 登录名与失败计数 ───────────────────────────────────────────────────────────


def test_old_account_logs_in_with_both_names_after_adding_phone():
    boss = _client("boss")
    res = boss.post(
        f"{BASE}/profile",
        json={"username": "lawyer01", "display_name": " 虚构丙 ", "phone": "138 0000 5678"},
    )
    assert res.status_code == 204
    for name in ("lawyer01", PHONE2):
        assert _login(name).json() == {
            "auth_enabled": True, "username": "lawyer01", "display_name": "虚构丙", "role": "lawyer",
        }


def test_failures_count_per_account_not_per_login_name():
    auth_store.set_profile("lawyer01", "虚构丙", PHONE2)
    names = ["lawyer01", PHONE2, "138 0000 5678", "+8613800005678", "lawyer01"]
    assert len(names) == config.LOGIN_MAX_FAILURES
    for name in names:
        assert _login(name, "nope-nope-1").status_code == 401
    assert _login("lawyer01").status_code == 429
    assert _login(PHONE2).status_code == 429


def test_unknown_account_looks_the_same_and_is_counted():
    known, unknown = _login("lawyer01", "nope-nope-1"), _login(PHONE, "nope-nope-1", ip="5.5.5.5")
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    for name in ("138 0000 1234", "+8613800001234", "138-0000-1234", PHONE):
        assert _login(name, "nope-nope-1", ip="5.5.5.5").status_code == 401
    assert _login(PHONE, "nope-nope-1", ip="5.5.5.5").status_code == 429


def test_password_is_verified_even_without_account(monkeypatch):
    # 不比较真实耗时（会抖动）：账号存在、停用、不存在时都恰好做一次密码校验
    calls = []
    real = auth_store.verify_password
    monkeypatch.setattr(auth_store, "verify_password", lambda p, h: calls.append(h) or real(p, h))
    auth_store.create_user("gone", PW)
    auth_store.set_active("gone", False)
    for name in ("lawyer01", "nobody", PHONE, "gone"):
        calls.clear()
        assert _login(name, "nope-nope-1").json()["detail"] == "账号或密码不正确"
        assert len(calls) == 1


# ── 姓名与手机号 ───────────────────────────────────────────────────────────────


def test_phone_is_unique():
    auth_store.set_profile("lawyer01", "虚构丙", PHONE2)
    with pytest.raises(AuthError, match="虚构丙"):
        auth_store.set_profile("boss", "虚构丁", "138-0000-5678")
    # 绕过应用代码直接写库也写不进重复的
    with sqlite3.connect(config.AUTH_DB_PATH) as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE users SET phone = ? WHERE username = 'boss'", (PHONE2,))


def test_phone_must_not_equal_another_accounts_old_name():
    # 升级前建的账号名可能恰好是手机号（现在已不许新建）：先按账号名登录会对上另一个人
    with sqlite3.connect(config.AUTH_DB_PATH) as conn:
        conn.execute("UPDATE users SET username = ? WHERE username = 'lawyer01'", (PHONE,))
    with pytest.raises(AuthError, match="已经用在"):
        auth_store.set_profile("boss", "虚构丁", PHONE)
    with pytest.raises(AuthError, match="已经有账号"):
        account_links.issue_invites([("虚构甲", PHONE)], None)
    auth_store.set_profile(PHONE, "虚构丙", PHONE)  # 本人补登同一个号码可以


def test_adding_phone_to_old_account_revokes_its_pending_invite():
    # 先误发了邀请、再给老账号补手机号：旧邀请作废，不会开出第二个账号
    token = _invite(phone=PHONE)
    auth_store.set_profile("lawyer01", "虚构甲", PHONE)
    assert _redeem(token).status_code == 410
    assert _accounts()["invites"] == [] and len(auth_store.list_users()) == 2


def test_phone_change_moves_login_name_and_frees_old_number():
    username = _use(_invite())
    auth_store.set_profile(username, "虚构甲", PHONE2)
    assert _login(PHONE, NEW_PW).status_code == 401
    assert _login(PHONE2, NEW_PW).json()["username"] == username  # 内部账号名不变
    _invite("虚构乙", PHONE)  # 空出来的号码可以再邀请别人


def test_phone_cannot_be_cleared_while_active():
    username = _use(_invite())
    with pytest.raises(AuthError, match="不能清空"):
        auth_store.set_profile(username, "虚构甲", " ")
    auth_store.set_active(username, False)
    auth_store.set_profile(username, "虚构甲", "")  # 停用后可以清空，把号码让给老账号
    auth_store.set_profile("lawyer01", "虚构甲", PHONE)


@pytest.mark.parametrize(
    ("name", "phone", "detail"),
    [("", PHONE, "姓名"), ("甲" * 31, PHONE, "30"), ("虚构甲", "12345", "格式不正确")],
)
def test_profile_rejections(name, phone, detail):
    res = _client("boss").post(
        f"{BASE}/profile", json={"username": "lawyer01", "display_name": name, "phone": phone}
    )
    assert res.status_code == 400 and detail in res.json()["detail"]


# ── 角色 ───────────────────────────────────────────────────────────────────────


def _admin_routes() -> list[tuple[str, str]]:
    def needs_admin(dependant) -> bool:
        return any(
            d.call is auth_router.require_admin or needs_admin(d) for d in dependant.dependencies
        )

    return [
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute) and needs_admin(route.dependant)
        for method in route.methods
    ]


def test_every_admin_route_rejects_lawyers_and_strangers():
    routes = _admin_routes()
    # 起诉登记表的接口逐个列在 test_register.py 里检查
    routes = [(m, p) for m, p in routes if not p.startswith("/api/register")]
    assert {path for _, path in routes} == {
        BASE, f"{BASE}/invites", f"{BASE}/invites/renew", f"{BASE}/invites/revoke",
        f"{BASE}/reset-link", f"{BASE}/profile", f"{BASE}/active", f"{BASE}/role",
        "/api/branches", "/api/branches/preview", "/api/branches/restore",
    }
    lawyer, stranger = _client("lawyer01"), _client()
    for method, path in routes:
        res = lawyer.request(method, path, json={})
        assert res.status_code == 403, (method, path)
        assert "管理员" in res.json()["detail"]
        assert stranger.request(method, path, json={}).status_code == 401, (method, path)


def test_lawyer_cannot_promote_themselves():
    res = _client("lawyer01").post(f"{BASE}/role", json={"username": "lawyer01", "role": "admin"})
    assert res.status_code == 403 and not _account("lawyer01").is_admin


def test_accounts_response_has_no_more_than_needed():
    assert set(_accounts()["accounts"][0]) == {
        "username", "display_name", "phone", "role", "active", "last_login_at",
    }


def test_last_admin_cannot_be_disabled_or_demoted():
    boss = _client("boss")
    for path, body in (("active", {"active": False}), ("role", {"role": "lawyer"})):
        res = boss.post(f"{BASE}/{path}", json={"username": "boss", **body})
        assert res.status_code == 400 and "最后一位" in res.json()["detail"]
    assert _account("boss").is_admin and _account("boss").active
    assert boss.get("/api/branches").status_code == 200  # 被拒绝的停用没有踢掉会话

    boss.post(f"{BASE}/role", json={"username": "lawyer01", "role": "admin"})
    # 停用的管理员不算数
    auth_store.set_active("lawyer01", False)
    with pytest.raises(AuthError, match="最后一位"):
        auth_store.set_role("boss", "lawyer")
    auth_store.set_active("lawyer01", True)
    assert boss.post(f"{BASE}/role", json={"username": "boss", "role": "lawyer"}).status_code == 204
    assert boss.get(BASE).status_code == 403  # 取消后立即失去权限


def _links_from_second_admin() -> tuple[str, str]:
    """第二位管理员 leaver 给 boss 发的重设链接、给虚构甲发的邀请。"""
    auth_store.create_user("leaver", PW)
    auth_store.set_role("leaver", "admin")
    reset = account_links.issue_reset("boss", "leaver").token
    return reset, account_links.issue_invites([("虚构甲", PHONE)], "leaver")[0].token


@pytest.mark.parametrize("by", ["web", "cli"])
def test_disabling_an_admin_kills_the_links_they_issued(by, monkeypatch):
    reset, invite = _links_from_second_admin()
    others = [_reset(), _invite("虚构乙", PHONE2)]
    if by == "web":
        body = {"username": "leaver", "active": False}
        assert _client("boss").post(f"{BASE}/active", json=body).status_code == 204
    else:
        monkeypatch.setattr("sys.argv", ["manage_users.py", "disable", "leaver"])
        assert manage_users.main() == 0
    for token in (reset, invite):
        assert _open(token).status_code == 410 and _redeem(token).status_code == 410
    assert [_open(t).status_code for t in others] == [200, 200]  # 别的管理员发的不受影响
    # 名单还在：其他管理员重新生成即可，不必再问一遍姓名和手机号
    rows = {i["phone"]: i for i in _accounts()["invites"]}
    assert rows[PHONE]["expired"] and not rows[PHONE2]["expired"]
    res = _client("boss").post(f"{BASE}/invites/renew", json={"id": rows[PHONE]["id"]})
    assert _redeem(res.json()["token"]).json()["display_name"] == "虚构甲"


def test_demoting_an_admin_revokes_only_their_reset_links():
    reset, invite = _links_from_second_admin()
    other = _reset()
    auth_store.set_role("leaver", "lawyer")
    assert _redeem(reset).status_code == 410
    assert _open(other).status_code == 200
    assert _redeem(invite).status_code == 200


def test_refused_change_of_last_admin_keeps_their_links():
    reset, invite = _reset(), _invite()
    for change in (
        lambda: auth_store.set_active("boss", False),
        lambda: auth_store.set_role("boss", "lawyer"),
    ):
        with pytest.raises(AuthError, match="最后一位"):
            change()
    assert [_open(t).status_code for t in (reset, invite)] == [200, 200]


def _dump() -> list:
    """账号库里除会话和登录时间以外的全部内容。"""
    with sqlite3.connect(config.AUTH_DB_PATH) as conn:
        return [
            conn.execute("SELECT * FROM account_links ORDER BY id").fetchall(),
            conn.execute(
                "SELECT username, active, role, display_name, phone FROM users ORDER BY username"
            ).fetchall(),
        ]


@pytest.mark.parametrize("how", ["disable", "demote"])
@pytest.mark.parametrize(
    "path, body",
    [
        ("/invites", {"people": [{"display_name": "虚构乙", "phone": PHONE2}]}),
        ("/invites/renew", {"id": "INVITE"}),
        ("/invites/revoke", {"id": "INVITE"}),
        ("/reset-link", {"username": "boss"}),
        ("/profile", {"username": "lawyer01", "display_name": "虚构乙", "phone": PHONE2}),
        ("/active", {"username": "boss", "active": False}),
        ("/role", {"username": "lawyer01", "role": "admin"}),
    ],
)
def test_admin_removed_in_between_can_no_longer_write(path, body, how, monkeypatch):
    # 请求已通过角色校验、还没写入时操作人被停用或取消：与不是管理员一样拒绝，什么都没写进去
    auth_store.create_user("leaver", PW)
    auth_store.set_role("leaver", "admin")
    invite = account_links.issue_invites([("虚构甲", PHONE)], "boss")[0].id
    body = {k: invite if v == "INVITE" else v for k, v in body.items()}
    leaver, after = _client("leaver"), []

    def remove():
        if how == "disable":
            auth_store.set_active("leaver", False)
        else:
            auth_store.set_role("leaver", "lawyer")
        after.extend(_dump())

    _just_before(monkeypatch, "write_transaction", remove)
    res = leaver.post(f"{BASE}{path}", json=body)
    assert res.status_code == 403 and res.json()["detail"] == "只有管理员可以进行此操作"
    assert after and _dump() == after


def test_invite_expired_while_waiting_for_the_lock_cannot_be_used(monkeypatch):
    _, invite = _links_from_second_admin()
    _just_before(monkeypatch, "write_transaction", lambda: auth_store.set_active("leaver", False))
    res = _redeem(invite)
    assert res.status_code == 410 and "已过期" in res.json()["detail"]
    assert {u.username for u in auth_store.list_users()} == {"boss", "lawyer01", "leaver"}


def test_disabled_account_cannot_become_admin():
    auth_store.set_active("lawyer01", False)
    with pytest.raises(AuthError, match="先启用"):
        auth_store.set_role("lawyer01", "admin")


@pytest.mark.parametrize("action", ["demote", "disable"])
def test_two_admins_removing_each_other_leave_one(action):
    for _ in range(10):
        auth_store.set_active("lawyer01", True)
        auth_store.set_active("boss", True)
        auth_store.set_role("lawyer01", "admin")
        auth_store.set_role("boss", "admin")

        def remove(name):
            if action == "demote":
                auth_store.set_role(name, "lawyer")
            else:
                auth_store.set_active(name, False)

        results = _race([lambda n=n: remove(n) for n in ("boss", "lawyer01")])
        assert sum(isinstance(r, AuthError) for r in results) == 1
        assert sum(u.active and u.is_admin for u in auth_store.list_users()) == 1


def test_disable_kicks_out_and_can_be_enabled_again():
    boss, lawyer = _client("boss"), _client("lawyer01")
    body = {"username": "lawyer01", "active": False}
    assert boss.post(f"{BASE}/active", json=body).status_code == 204
    assert lawyer.get("/api/branches").status_code == 401
    assert _login("lawyer01").status_code == 401
    boss.post(f"{BASE}/active", json={**body, "active": True})
    guard.reset()
    assert _login("lawyer01").status_code == 200


def test_auth_disabled_counts_as_admin(monkeypatch):
    monkeypatch.setattr(config, "AUTH_ENABLED", False)
    assert _client().get(BASE).status_code == 200


# ── 旧库就地升级 ───────────────────────────────────────────────────────────────

_OLD_SCHEMA = """
CREATE TABLE users (
    username TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL,
    password_changed_at REAL NOT NULL
);
CREATE TABLE sessions (
    token_hash TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX sessions_user ON sessions(username);
"""


@pytest.fixture
def old_db(tmp_path, monkeypatch):
    path = tmp_path / "old-auth.sqlite"
    with sqlite3.connect(path) as conn:
        conn.executescript(_OLD_SCHEMA)
        for name in ("lawyer01", "lawyer02"):
            conn.execute(
                "INSERT INTO users VALUES (?, ?, 1, 1.0, 1.0)", (name, auth_store.hash_password(PW))
            )
        conn.execute(
            "INSERT INTO sessions VALUES (?, 'lawyer01', 1.0, ?)",
            (auth_store.token_hash("old-session-token"), time.time() + 3600),
        )
    conn.close()
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(path))
    return path


def test_old_database_is_upgraded_in_place(old_db):
    c = TestClient(app, cookies={"session": "old-session-token"})
    # 升级前的登录继续有效，默认是律师
    assert c.get("/api/auth/me").json() == {
        "auth_enabled": True, "username": "lawyer01", "display_name": "lawyer01", "role": "lawyer",
    }
    assert c.get(BASE).status_code == 403
    assert _login("lawyer01").status_code == 200  # 原账号名、原密码
    user = _account("lawyer02")
    assert (user.display_name, user.phone, user.last_login_at) == (None, None, None)
    auth_store.set_role("lawyer02", "admin")
    assert _client("lawyer02").get(BASE).status_code == 200


def test_concurrent_first_open_of_old_database(old_db):
    results = _race([auth_store.list_users for _ in range(8)])
    assert all(len(r) == 2 for r in results)
