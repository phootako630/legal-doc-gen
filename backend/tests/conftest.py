# 测试隔离：checkpoint 库、上传目录与运行日志指向临时目录，并在每个测试后重置图缓存，
# 避免测试写进真实的 backend/data，也避免测试间串状态。
import asyncio
from unittest.mock import AsyncMock

import pytest

from app import config
from app.agent import checkpoint, nodes, runner
from app.agent.graph import reset_graph
from app.services import file_store, run_log
from app.routers import auth, client_errors, general_feedback
from app.services.login_guard import guard


@pytest.fixture(autouse=True)
def isolated_case_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CHECKPOINT_DB_PATH", str(tmp_path / "ckpt.sqlite"))
    monkeypatch.setattr(file_store, "UPLOAD_DIR", str(tmp_path / "uploads"))
    # 运行日志也写临时目录，不往真实 backend/data 里追加（也不触发按天切分）
    monkeypatch.setattr(run_log, "RUN_LOG_PATH", str(tmp_path / "run_log.jsonl"))
    # 账号库同样隔离；登录默认关闭（与本地开发一致），登录相关测试自行开启
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "auth.sqlite"))
    monkeypatch.setattr(config, "AUTH_ENABLED", False)
    # 每日小结：写临时目录，且不随 TestClient 的 lifespan 自动运行（会发 Key 检查的外部请求）
    monkeypatch.setattr(config, "DAILY_SUMMARY_DIR", str(tmp_path / "daily_summary"))
    monkeypatch.setattr(config, "DAILY_SUMMARY_ENABLED", False)
    # 每日反馈汇总邮件：本机 .env 配了 SMTP 也不发真实邮件；测发信的用例注入假发信器
    monkeypatch.setattr(config, "SMTP_HOST", None)
    monkeypatch.setattr(config, "FEEDBACK_MAIL_TO", [])
    # 违约金计付方式专用识别（#334 原型）：本机 .env 打开了也按默认关跑，测这个功能的用例自行打开
    monkeypatch.setattr(config, "PENALTY_MODE_LLM", False)
    guard.reset()
    auth.link_limiter.reset()
    client_errors.limiter.reset()
    general_feedback.limiter.reset()
    # 签署栏专用识别（签约日期被印章遮挡时用）默认不识别：不发外部请求，签约日期保持原值；
    # 测这个功能的用例自行打桩（#171 之后，确认单（七）第 7 题）
    monkeypatch.setattr(nodes, "ocr_signature_page", AsyncMock(return_value=""))
    yield
    # 进行中的分析任务属于测试自己的事件循环，跨测试复用会出错，清空
    runner._inflight.clear()
    runner._running.clear()
    # 每个测试可能用过不同的事件循环；关闭连接放到新循环里做
    asyncio.run(reset_graph())
    assert checkpoint._saver is None
