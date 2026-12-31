# 测试隔离：checkpoint 库、上传目录、案件快照与运行日志指向临时目录，并在每个测试后重置图缓存，
# 避免测试写进真实的 backend/data，也避免测试间串状态。
# 另有经 HTTP 测案件的几个文件共用的夹具：model（可控制放行的假模型）、accounts（登录账号）。
import asyncio
from unittest.mock import AsyncMock

import pytest
from fastapi.routing import APIRoute

from app import config
from app.agent import checkpoint, graph, nodes, runner
from app.agent.graph import reset_graph
from app.routers import auth, client_errors, general_feedback
from app.services import auth_store, file_store, report_reads, run_log
from app.services.login_guard import guard


def _flatten_api_routes(router, prefix: str = "") -> list[tuple[APIRoute, str]]:
    """把 app 的路由摊平成 (APIRoute, 对外完整路径) 列表。
    FastAPI 把 include_router 进来的子路由包成 _IncludedRouter（不再直接摊进 app.routes），
    这里按 include 时的前缀递归取回每个 APIRoute 及其完整路径，供按路由做访问控制断言的用例用。"""
    routes: list[tuple[APIRoute, str]] = []
    for route in getattr(router, "routes", []):
        if isinstance(route, APIRoute):
            routes.append((route, prefix + route.path))
        elif type(route).__name__ == "_IncludedRouter":
            routes += _flatten_api_routes(route.original_router, prefix + route.include_context.prefix)
    return routes


@pytest.fixture
def api_routes() -> list[tuple[APIRoute, str]]:
    from app.main import app

    return _flatten_api_routes(app)


@pytest.fixture(autouse=True)
def isolated_case_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CHECKPOINT_DB_PATH", str(tmp_path / "ckpt.sqlite"))
    monkeypatch.setattr(file_store, "UPLOAD_DIR", str(tmp_path / "uploads"))
    # 运行日志也写临时目录，不往真实 backend/data 里追加（也不触发按天切分）
    monkeypatch.setattr(run_log, "RUN_LOG_PATH", str(tmp_path / "run_log.jsonl"))
    monkeypatch.setattr(config, "REGISTER_DB_PATH", str(tmp_path / "register.sqlite"))
    # 案件快照默认关；有的用例打开它，清理时还会删没人引用的原件，不能碰真实目录
    monkeypatch.setattr(config, "SNAPSHOT_DIR", str(tmp_path / "snapshots"))
    # 账号库同样隔离；登录默认关闭（与本地开发一致），登录相关测试自行开启
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "auth.sqlite"))
    monkeypatch.setattr(config, "AUTH_ENABLED", False)
    # 每日小结：写临时目录，且不随 TestClient 的 lifespan 自动运行（会发 Key 检查的外部请求）
    monkeypatch.setattr(config, "DAILY_SUMMARY_DIR", str(tmp_path / "daily_summary"))
    monkeypatch.setattr(config, "DAILY_SUMMARY_ENABLED", False)
    # 每日反馈汇总邮件：本机 .env 配了 SMTP 也不发真实邮件；测发信的用例注入假发信器
    monkeypatch.setattr(config, "SMTP_HOST", None)
    monkeypatch.setattr(config, "FEEDBACK_MAIL_TO", [])
    guard.reset()
    auth.link_limiter.reset()
    client_errors.limiter.reset()
    general_feedback.limiter.reset()
    # 签署栏专用识别（签约日期被印章遮挡时用）默认不识别：不发外部请求，签约日期保持原值；
    # 测这个功能的用例自行打桩（#171 之后，确认单（七）第 7 题）
    monkeypatch.setattr(nodes, "ocr_signature_page", AsyncMock(return_value=""))
    # 扫描验收报告、上传时的扫描件首页整批识别失败后隔几秒重读：测试里不真等
    monkeypatch.setattr(report_reads, "RETRY_WAIT_S", 0)
    yield
    # 进行中的分析任务属于测试自己的事件循环，跨测试复用会出错，清空
    runner._inflight.clear()
    runner._running.clear()
    runner._failures.clear()
    runner.supplement_failures.clear()
    runner._supplementing.clear()
    # 每个测试可能用过不同的事件循环；关闭连接放到新循环里做
    asyncio.run(reset_graph())
    assert checkpoint._saver is None


class Model:
    """假模型：按顺序给出回复，回复是异常就抛出；hold() 之后的调用停住，直到 release()。"""

    def __init__(self):
        self.replies: list = []
        self.reply = None  # 几个分析同时跑、先后不定时，改用它按请求给回复
        self._gate: asyncio.Event | None = None
        self.waiting = 0

    def hold(self):
        self._gate = asyncio.Event()

    def release(self):
        self._gate.set()

    async def __call__(self, *args, **kwargs):
        if self._gate is not None:
            self.waiting += 1
            await self._gate.wait()
            self.waiting -= 1
        reply = self.reply(*args, **kwargs) if self.reply else self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


CHECKED = "核对完"  # 最后的校验这一步照常走完


@pytest.fixture
def model(monkeypatch) -> Model:
    """
    换掉模型。最后的校验不调模型（#586），这里也让它取一个回复：测试据此让分析停在、错在最后一步。
    停在断点时还没走完，不取。
    """
    fake = Model()
    monkeypatch.setattr(nodes, "chat", fake)
    validate = graph.validate_node

    async def last_step(state):
        result = await validate(state)
        await nodes.chat([{"role": "user", "content": "核对"}])
        return result

    monkeypatch.setattr(graph, "validate_node", last_step)
    return fake


@pytest.fixture
def accounts(monkeypatch):
    """两位律师和一位管理员，开启登录。"""
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    for name in ("jia", "yi", "boss"):
        auth_store.create_user(name, "虚构的足够长密码123")
    auth_store.set_role("boss", "admin")
