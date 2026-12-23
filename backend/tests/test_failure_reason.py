# 分析出错时律师看到的原因（#373 评审）：只有固定中文，异常原文（英文、JSON、模型返回片段、配置文件名）不上页面也不进日志。
# 经 HTTP 接口测，走真实的 llm_client，只把模型客户端换成会出错的。材料、名称均为虚构。
import json
from unittest.mock import AsyncMock

import httpx
import openai
import pytest
from langgraph.errors import GraphRecursionError

from app.agent import nodes
from app.services import llm_client, run_log
from tests.conftest import Model
from tests.test_llm_client import _patch_client, _resp
from tests.test_my_cases import _BODY, _analyze, _answer, _client, _conflict, _listed

pytestmark = pytest.mark.usefixtures("accounts")

_REQ = httpx.Request("POST", "https://example.invalid/v1")
_LEAK = "虚构泄漏片段"


def _status_error(cls, code: int):
    body = {"error": {"message": f"Content Exists Risk {_LEAK}"}}
    response = httpx.Response(code, request=_REQ, json=body)
    return cls(f"Error code: {code} - {body}", response=response, body=body)


# 模型客户端的表现 → 律师看到的原因、日志里的成因类型
_LLM = {
    "400": (_status_error(openai.BadRequestError, 400), None, "BadRequestError"),
    "401": (_status_error(openai.AuthenticationError, 401), None, "AuthenticationError"),
    "限流": (_status_error(openai.RateLimitError, 429), "模型服务繁忙", "RateLimitError"),
    "5xx": (
        _status_error(openai.InternalServerError, 503),
        "模型服务暂时不可用",
        "InternalServerError",
    ),
    "坏 JSON": (
        _resp(f'{{"defendant_name": "{_LEAK}'),
        "模型没有返回可用的内容",
        "JSONDecodeError",
    ),
    "空返回": (_resp("", "length"), "模型没有返回可用的内容", None),
    "超时": (openai.APITimeoutError(_REQ), "模型响应超时", "APITimeoutError"),
    "连不上": (
        openai.APIConnectionError(request=_REQ),
        "模型服务暂时不可用",
        "APIConnectionError",
    ),
}
# 不是模型出的错，但同属 RuntimeError
_OTHER = {
    "步数超限": GraphRecursionError(f"Recursion limit of 25 reached {_LEAK}"),
    "未配置 key": RuntimeError(f"未配置 API Key，请在 backend/.env 中填入 {_LEAK}"),
}


def _break(monkeypatch, name: str) -> tuple[str | None, str | None]:
    """之后的模型调用都这样出错；返回该给律师看的原因、日志里该有的成因。"""
    if name in _OTHER:
        monkeypatch.setattr(nodes, "chat", AsyncMock(side_effect=_OTHER[name]))
        return None, None
    outcome, reason, cause = _LLM[name]
    how = {"side_effect": outcome} if isinstance(outcome, Exception) else {"return_value": outcome}
    _patch_client(monkeypatch, AsyncMock(**how))
    monkeypatch.setattr(llm_client, "_fallback_ready", lambda: False)
    monkeypatch.setattr(nodes, "chat", llm_client.chat)
    return reason, cause


def _assert_clean(text: str) -> None:
    leaked = (_LEAK, "Error code", "Content Exists Risk", "Recursion limit", ".env", "API Key", "{")
    assert not [s for s in leaked if s in text]


def _node_errors() -> list[dict]:
    with open(run_log.RUN_LOG_PATH, encoding="utf-8") as f:
        events = [json.loads(line) for line in f]
    return [e for e in events if e["event"] == "node" and e["outcome"] == "error"]


@pytest.mark.parametrize("name", [*_LLM, *_OTHER])
def test_analysis_failure_shows_only_fixed_chinese(monkeypatch, caplog, name):
    reason, cause = _break(monkeypatch, name)
    c = _client()
    res = c.post("/api/analyze", json=_BODY)
    assert res.status_code == 500
    assert res.json()["detail"] == f"分析失败：{reason or '处理途中出错'}，请稍后重试"
    [row] = _listed(c)
    case = c.get(f"/api/case/{row['run_id']}").json()
    assert (case["status"], case["failure"]) == ("failed", reason)
    # 页面上没有原文了，日志要分得清是哪种错；但同样不能有原文
    [error] = _node_errors()
    assert error["cause"] == cause
    with open(run_log.RUN_LOG_PATH, encoding="utf-8") as f:
        _assert_clean("".join(f).replace("{", "") + caplog.text.replace("{", ""))


@pytest.mark.parametrize("name", ["400", "空返回", "超时", "步数超限"])
def test_answer_failure_shows_only_fixed_chinese(model: Model, monkeypatch, name):
    c = _client()
    case = _analyze(c, model, _conflict())
    reason, _ = _break(monkeypatch, name)
    res = _answer(c, case["run_id"], version=case["version"])
    assert res.status_code == 500
    assert res.json()["detail"] == f"恢复失败：{reason or '处理途中出错'}，请稍后重试"


def _sdk(outcome) -> openai.AsyncOpenAI:
    """真实的模型 SDK，只把网络换掉：异常链与线上一致（如 SDK 用 raise … from None 抛 4xx）。"""

    def answer(request: httpx.Request) -> httpx.Response:
        if isinstance(outcome, int):
            return httpx.Response(outcome, json={"error": {"message": _LEAK}})
        if isinstance(outcome, dict):
            return httpx.Response(200, json=outcome)
        raise outcome(_LEAK, request=request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    return openai.AsyncOpenAI(
        api_key="k", base_url="https://example.invalid/v1", max_retries=0, http_client=http
    )


_NO_CHOICES = {"id": "x", "object": "chat.completion", "created": 0, "model": "m", "choices": []}


@pytest.mark.parametrize(
    "primary, fallback, reason, category, cause",
    [
        (httpx.ReadTimeout, 401, None, "internal", "AuthenticationError"),
        (httpx.ReadTimeout, 400, None, "internal", "BadRequestError"),
        (429, 401, None, "internal", "AuthenticationError"),
        (429, 400, None, "internal", "BadRequestError"),
        (httpx.ReadTimeout, _NO_CHOICES, None, "internal", "IndexError"),
        (429, httpx.ReadTimeout, "模型响应超时", "llm_timeout", "APITimeoutError"),
        (httpx.ReadTimeout, 429, "模型服务繁忙", "llm_rate_limit", "RateLimitError"),
        (httpx.ReadTimeout, 503, "模型服务暂时不可用", "internal", "InternalServerError"),
        (
            httpx.ReadTimeout,
            httpx.ReadTimeout,
            "模型响应超时",
            "llm_timeout",
            "APITimeoutError",
        ),
    ],
)
def test_reason_is_the_failure_that_stopped_the_analysis(
    monkeypatch, primary, fallback, reason, category, cause
):
    """主模型不可用、转到备用模型也失败：原因和日志类别说的是备用那次，不是主模型那次。"""
    monkeypatch.setattr(llm_client, "_get_client", lambda: _sdk(primary))
    monkeypatch.setattr(llm_client, "_get_fallback_client", lambda _key: _sdk(fallback))
    monkeypatch.setattr(llm_client, "_fallback_keys", lambda: ["k"])
    monkeypatch.setattr(llm_client, "LLM_FALLBACK_MODEL", "fallback")
    monkeypatch.setattr(llm_client, "_primary_down_until", 0.0)
    monkeypatch.setattr(nodes, "chat", llm_client.chat)
    c = _client()
    assert c.post("/api/analyze", json=_BODY).status_code == 500
    assert c.get(f"/api/case/{_listed(c)[0]['run_id']}").json()["failure"] == reason
    [error] = _node_errors()
    assert (error["error_category"], error["cause"]) == (category, cause)


def test_joined_old_page_gets_no_raw_reason(monkeypatch):
    """旧页面凭请求编号取结果，走到 500 时同样没有原文。"""
    from app.routers import analyze

    monkeypatch.setattr(
        analyze, "analyze_result", AsyncMock(side_effect=_OTHER["步数超限"])
    )
    res = _client().get("/api/analyze/result", params={"key": "key-failure-reason-1"})
    assert res.status_code == 500
    _assert_clean(res.json()["detail"])
