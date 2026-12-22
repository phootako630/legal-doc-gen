# /api/branches：查看不限，上传 / 保存 / 回退须管理员角色；未开启登录时按管理员处理（数据均为虚构）
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app import config
from app.main import app
from app.services import auth_store

GOOD = "91440000MA00000015"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "BRANCH_INFO_PATH", str(tmp_path / "t.json"))
    monkeypatch.setattr(config, "BRANCH_HISTORY_DIR", str(tmp_path / "hist"))
    return TestClient(app)


def _xlsx(rep: str) -> bytes:
    book = Workbook()
    book.active.append(["原告名称", "统一社会信用代码", "住所地", "负责人"])
    book.active.append(["甲公司", GOOD, "某地址", rep])
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue()


def test_view_is_open_and_empty_table_is_stale(client):
    body = client.get("/api/branches").json()
    assert body["entries"] == [] and body["stale"] is True
    assert client.get("/api/branches/export").status_code == 404


def test_update_requires_admin(client, monkeypatch):
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    lawyer = _login("lawyer-a")
    calls = [
        ("/api/branches/preview", {"files": {"file": ("t.xlsx", _xlsx("张"))}}),
        ("/api/branches", {"json": {"entries": [{"name": "甲公司"}]}}),
        ("/api/branches/restore", {"json": {"version_id": "1"}}),
    ]
    for url, kwargs in calls:
        assert lawyer.post(url, **kwargs).status_code == 403
        # 旧的口令请求头不再起作用
        old = lawyer.post(url, headers={"X-Admin-Token": "test-admin"}, **kwargs)
        assert old.status_code == 403
        assert client.post(url, **kwargs).status_code == 401  # 未登录
    # 查看、下载仍对所有登录账号开放
    assert lawyer.get("/api/branches").json()["entries"] == []
    assert lawyer.get("/api/branches/history").status_code == 200

    # 角色即时生效：指定后能更新，取消后同一个登录立刻不能
    auth_store.create_user("boss", "password-12345")
    auth_store.set_role("boss", "admin")
    auth_store.set_role("lawyer-a", "admin")
    assert lawyer.post(calls[1][0], **calls[1][1]).status_code == 200
    auth_store.set_role("lawyer-a", "lawyer")
    assert lawyer.post(calls[1][0], **calls[1][1]).status_code == 403


def test_preview_then_save_then_restore(client):
    prev = client.post(
        "/api/branches/preview",
        files={"file": ("v1.xlsx", _xlsx("张"))},
    ).json()
    assert prev["errors"] == [] and prev["diff"][0]["kind"] == "added"
    assert client.get("/api/branches").json()["entries"] == []  # 预览不保存

    saved = client.post(
        "/api/branches",
        json={"entries": prev["entries"], "source_file": "v1.xlsx"},
    ).json()
    assert saved["entries"][0]["representative"] == "张" and saved["stale"] is False

    prev2 = client.post(
        "/api/branches/preview",
        files={"file": ("v2.xlsx", _xlsx("王"))},
    ).json()
    assert prev2["diff"][0]["changes"][0]["new"] == "王"
    client.post("/api/branches", json={"entries": prev2["entries"]})

    history = client.get("/api/branches/history").json()
    assert len(history) == 1
    restored = client.post(
        "/api/branches/restore", json={"version_id": history[0]["id"]}
    ).json()
    assert restored["entries"][0]["representative"] == "张"

    export = client.get("/api/branches/export")
    assert export.status_code == 200 and export.content[:2] == b"PK"


def test_save_rejects_duplicates(client):
    # 同名但内容不同：不知道该留哪一行，拒绝保存
    dup = [{"name": "甲公司", "address": "甲地"}, {"name": "甲公司", "address": "乙地"}]
    res = client.post("/api/branches", json={"entries": dup})
    assert res.status_code == 400 and "重复" in res.json()["detail"]


def test_save_merges_identical_duplicates(client):
    # 同一行抄了两遍（律师表里南通分公司出现两次）：自动合并，不阻止保存
    row = {"name": "甲公司", "address": "甲地"}
    res = client.post("/api/branches", json={"entries": [row, row]})
    assert res.status_code == 200
    assert [e["name"] for e in res.json()["entries"]] == ["甲公司"]


def _login(username: str, role: str = "lawyer") -> TestClient:
    # 每个账号一个独立的客户端（各自的会话 Cookie）
    auth_store.create_user(username, "password-12345")
    auth_store.set_role(username, role)
    c = TestClient(app)
    assert c.post(
        "/api/auth/login", json={"username": username, "password": "password-12345"}
    ).status_code == 200
    return c


def test_save_and_restore_record_uploader(client, monkeypatch):
    # 上传人取登录账号；保存与恢复都记入该版本
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    a, b = _login("lawyer-a", "admin"), _login("lawyer-b", "admin")
    files = {"file": ("t.xlsx", _xlsx("张"))}
    entries = a.post(
        "/api/branches/preview", files=files
    ).json()["entries"]
    saved = a.post(
        "/api/branches",
        json={"entries": entries, "source_file": "t.xlsx"},
    ).json()
    assert saved["uploaded_by"] == "lawyer-a"
    assert a.get("/api/branches").json()["uploaded_by"] == "lawyer-a"

    entries2 = b.post(
        "/api/branches/preview",
        files={"file": ("t2.xlsx", _xlsx("李"))},
    ).json()["entries"]
    b.post(
        "/api/branches",
        json={"entries": entries2, "source_file": "t2.xlsx"},
    )
    history = b.get("/api/branches/history").json()
    assert history[0]["uploaded_by"] == "lawyer-a"  # 被替换下来的旧版本保留原上传人

    restored = b.post(
        "/api/branches/restore",
        json={"version_id": history[0]["id"]},
    ).json()
    assert restored["uploaded_by"] == "lawyer-b"  # 恢复操作记执行人

    # 补了姓名就显示姓名；存档里记的始终是内部账号名
    auth_store.set_profile("lawyer-a", "虚构甲", "")
    auth_store.set_profile("lawyer-b", "虚构乙", "")
    assert b.get("/api/branches").json()["uploaded_by"] == "虚构乙"
    names = {h["uploaded_by"] for h in b.get("/api/branches/history").json()}
    assert names and names <= {"虚构甲", "虚构乙"}
    assert "虚构乙" not in Path(config.BRANCH_INFO_PATH).read_text(encoding="utf-8")


def test_uploader_header_is_ignored(client):
    # 未开启登录（本地开发）不记上传人；伪造旧的 X-Remote-User 请求头也不会被采信
    res = client.post(
        "/api/branches",
        json={"entries": [{"name": "甲公司", "credit_code": GOOD}]},
        headers={"X-Remote-User": "someone"},
    )
    assert res.status_code == 200 and res.json()["uploaded_by"] is None
