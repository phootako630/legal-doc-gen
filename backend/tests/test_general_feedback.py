# 意见反馈（#324）：页头「意见反馈」按钮提交的分类 + 说明。打真实路由：需登录、字段固定、
# 账号取自登录会话、会话号不可访问时不记、按账号限流、运行日志不含说明原文、随保留期与会话清除。账号与说明均为虚构
import asyncio
import json
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import config
from app.agent import checkpoint
from app.main import app
from app.services import auth_store, run_log

PW = "correct-horse-1"
RUN = "a" * 32
# 有特征、日志里不可能巧合出现的说明原文
COMMENT = "上传页一直转圈，虚构置业有限公司那件传不上去，金额柒拾玖万"


@pytest.fixture
def lawyer(monkeypatch):
    """开启登录，建两个虚构账号，返回已登录 lawyer01 的客户端。"""
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    auth_store.create_user("lawyer01", PW)
    auth_store.create_user("lawyer02", PW)
    return _client("lawyer01")


def _client(username: str) -> TestClient:
    c = TestClient(app)
    res = c.post("/api/auth/login", json={"username": username, "password": PW},
                 headers={"X-Real-IP": "1.2.3.4"})
    assert res.status_code == 200
    return c


def _body(**kw):
    return {"category": "bug", "step": "upload", "comment": COMMENT, **kw}


def _saved():
    return asyncio.run(checkpoint.list_general_feedback())


def _log_text() -> str:
    try:
        with open(run_log.RUN_LOG_PATH, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return ""


def test_requires_login(monkeypatch):
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    res = TestClient(app).post("/api/general-feedback", json=_body())
    assert res.status_code == 401
    assert _saved() == []


def test_saved_with_account_from_login_session(lawyer):
    # 请求体里塞账号名会被拒（字段固定）；账号只取登录会话
    assert lawyer.post("/api/general-feedback", json=_body(username="冒名")).status_code == 422
    res = lawyer.post("/api/general-feedback", json=_body(category="hard_to_use", step="review",
                                                          comment=f"  {COMMENT}\n"))
    assert res.status_code == 200 and res.json() == {"ok": True}
    (row,) = _saved()
    assert (row["category"], row["step"], row["username"], row["run_id"]) == (
        "hard_to_use", "review", "lawyer01", None)
    assert row["comment"] == COMMENT  # 去掉首尾空白


@pytest.mark.parametrize("bad", [
    {"category": "wrong_value"},           # 字段反馈的分类不算
    {"category": "功能异常"},  # 中文显示文字不是合法分类值
    {"step": "settings"},
    {"run_id": "A" * 32},
    {"run_id": "a" * 31},
    {"run_id": "defendant-name_XG-0815"},
    {"comment": ""},
    {"comment": " \n\t "},
    {"comment": "长" * 1001},
    {"extra": "虚构置业有限公司"},          # 多余字段
])
def test_invalid_requests_rejected(lawyer, bad):
    assert lawyer.post("/api/general-feedback", json=_body(**bad)).status_code == 422
    assert _saved() == []


def test_comment_at_limit_accepted(lawyer):
    assert lawyer.post("/api/general-feedback", json=_body(comment="长" * 1000)).status_code == 200


def test_comment_is_required(lawyer):
    body = _body()
    del body["comment"]
    assert lawyer.post("/api/general-feedback", json=body).status_code == 422


def test_run_id_kept_only_for_own_unexpired_run(lawyer, monkeypatch):
    asyncio.run(checkpoint.record_run(RUN, owner="lawyer01"))
    asyncio.run(checkpoint.record_run("b" * 32, owner="lawyer02"))
    for run_id in (RUN, "b" * 32, "c" * 32):  # 自己的、别人的、不存在的
        assert lawyer.post("/api/general-feedback", json=_body(run_id=run_id)).status_code == 200
    monkeypatch.setattr(config, "CASE_RETENTION_DAYS", -1)  # 自己的会话也过期了
    assert lawyer.post("/api/general-feedback", json=_body(run_id=RUN)).status_code == 200
    assert [r["run_id"] for r in _saved()] == [RUN, None, None, None]


def test_rate_limited_per_account(lawyer, monkeypatch):
    limit = config.GENERAL_FEEDBACK_RATE_PER_HOUR
    codes = [lawyer.post("/api/general-feedback", json=_body()).status_code for _ in range(limit + 2)]
    assert codes[:limit] == [200] * limit and codes[limit:] == [429, 429]
    res = lawyer.post("/api/general-feedback", json=_body())
    assert "频繁" in res.json()["detail"]
    assert len(_saved()) == limit
    # 另一个账号不受影响
    assert _client("lawyer02").post("/api/general-feedback", json=_body()).status_code == 200


def test_run_log_has_no_comment_text(lawyer, monkeypatch):
    monkeypatch.setattr(run_log, "RUN_LOG_ENABLED", True)
    asyncio.run(checkpoint.record_run(RUN, owner="lawyer01"))
    lawyer.post("/api/general-feedback", json=_body(category="suggestion", step="preview", run_id=RUN))
    text = _log_text()
    (ev,) = [e for e in map(json.loads, text.splitlines()) if e["event"] == "general_feedback"]
    assert (ev["category"], ev["step"], ev["has_run"], ev["comment_length"]) == (
        "suggestion", "preview", True, len(COMMENT))
    assert COMMENT not in text and "虚构置业" not in text and "柒拾玖万" not in text


def test_purged_with_retention_and_with_its_run(lawyer, monkeypatch):
    # 会话 8 天前建（已超 7 天保留期）；反馈刚提交。带该会话号的随会话删除，不带会话号的留到自己过期
    with monkeypatch.context() as m:
        m.setattr(checkpoint, "time", SimpleNamespace(time=lambda: time.time() - 8 * 86400))
        asyncio.run(checkpoint.record_run(RUN, owner="lawyer01"))
    # 会话已过期，接口不记会话号；直接写库模拟「提交时会话还在」
    asyncio.run(checkpoint.save_general_feedback("bug", "review", "lawyer01", RUN, COMMENT))
    lawyer.post("/api/general-feedback", json=_body())
    asyncio.run(checkpoint.save_feedback(RUN, "defendant_name", "wrong_value", "x"))
    assert len(_saved()) == 2

    asyncio.run(checkpoint.purge_expired())
    assert [r["run_id"] for r in _saved()] == [None]
    # 到保留期后，和字段反馈一起被清除
    asyncio.run(checkpoint.purge_expired(retention_days=-1))
    assert _saved() == []
    assert asyncio.run(checkpoint.list_feedback()) == []


def test_enum_values_all_have_chinese_labels():
    # 后端的分类 / 步骤枚举与每日反馈汇总、list_feedback.py 用的中文标签一一对应，新增枚举值不会漏标签
    from typing import get_args

    from app.routers.client_errors import ClientStep
    from app.routers.feedback import FeedbackCategory
    from app.routers.general_feedback import GeneralFeedbackCategory
    from app.services import feedback_records as fr

    assert set(get_args(ClientStep)) == set(fr.STEP_LABELS)
    assert set(get_args(GeneralFeedbackCategory)) == set(fr.GENERAL_CATEGORY_LABELS)
    assert set(get_args(FeedbackCategory)) == set(fr.FIELD_CATEGORY_LABELS)
