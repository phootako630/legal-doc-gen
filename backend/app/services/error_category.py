# 错误分类：把节点、OCR 里抛出的异常归到固定类别，运行日志按类别统计「错在哪一层」（#75）
#
# 只看异常类型和异常链（__cause__ / __context__），类别是固定的几个英文标识，不记异常原文
# （原文可能夹带案件内容）。确定性校验「不通过」是业务结论，不是错误，不走这里。
#
# 律师看到的失败原因也从类别来（lawyer_reason）：固定中文，认不出的不说，异常原文一律不上页面。
from __future__ import annotations

import json

import openai
import requests

OCR_TIMEOUT = "ocr_timeout"
OCR_RATE_LIMIT = "ocr_rate_limit"
OCR_FAILED = "ocr_failed"
LLM_TIMEOUT = "llm_timeout"
LLM_RATE_LIMIT = "llm_rate_limit"
LLM_EMPTY = "llm_empty"  # finish_reason=length 等原因正文为空，重试仍空
LLM_BAD_JSON = "llm_bad_json"
PARSE_UNSUPPORTED = "parse_unsupported"
INTERNAL = "internal"

CATEGORIES = (
    OCR_TIMEOUT, OCR_RATE_LIMIT, OCR_FAILED, LLM_TIMEOUT, LLM_RATE_LIMIT,
    LLM_EMPTY, LLM_BAD_JSON, PARSE_UNSUPPORTED, INTERNAL,
)


class LLMEmptyResponse(RuntimeError):
    """LLM 返回正文为空（重试后仍空）。单独成类，便于归类，不靠匹配中文提示。"""


class UnsupportedFileError(ValueError):
    """上传的文件格式不支持（含旧版 .doc），文件损坏 / 读不了（截断、扩展名与内容不符），或内容为空、提取不出文本。"""


def _chain(exc: BaseException) -> list[BaseException]:
    """
    异常本身及其成因链（含 llm_client._Unavailable 包着的 .exc），防环。写明了成因（raise … from …，含 from None）
    就不看 __context__：那只是当时正在处理的另一个异常，如已经转到备用模型时主模型的那次超时。
    """
    seen: list[BaseException] = []
    todo: list[BaseException | None] = [exc]
    while todo:
        cur = todo.pop(0)
        if cur is None or any(cur is s for s in seen):
            continue
        seen.append(cur)
        context = None if cur.__suppress_context__ else cur.__context__
        todo += [cur.__cause__ or context, getattr(cur, "exc", None)]
    return seen


def _status(exc: BaseException) -> int | None:
    resp = getattr(exc, "response", None)
    code = getattr(resp, "status_code", None)
    return code if isinstance(code, int) else None


def categorize(exc: BaseException) -> str:
    """异常 → 固定类别。先认最具体的成因（限流 / 超时 / 空返回 / 坏 JSON），认不出归 internal。"""
    chain = _chain(exc)
    is_ocr = any(isinstance(e, requests.RequestException) for e in chain) or any(
        isinstance(e, (TimeoutError, RuntimeError)) and "OCR" in str(e) for e in chain
    )
    for e in chain:
        if isinstance(e, LLMEmptyResponse):
            return LLM_EMPTY
        if isinstance(e, json.JSONDecodeError):
            return LLM_BAD_JSON
        if isinstance(e, UnsupportedFileError):
            return PARSE_UNSUPPORTED
        if isinstance(e, openai.RateLimitError):
            return LLM_RATE_LIMIT
        if isinstance(e, openai.APITimeoutError):
            return LLM_TIMEOUT
        if isinstance(e, requests.HTTPError) and _status(e) == 429:
            return OCR_RATE_LIMIT
        if isinstance(e, requests.Timeout):
            return OCR_TIMEOUT
    if any(isinstance(e, TimeoutError) for e in chain):
        return OCR_TIMEOUT if is_ocr else LLM_TIMEOUT
    if is_ocr:
        return OCR_FAILED
    return INTERNAL


def error_types(exc: BaseException) -> dict[str, str | None]:
    """记进运行日志的错误说明：只有类型名和类别，异常原文里可能有案件内容。"""
    return {
        "error": type(exc).__name__,
        "error_category": categorize(exc),
        # 模型出错都转成了 RuntimeError，看成因才分得清是参数错、key 无效还是连不上
        "cause": type(exc.__cause__).__name__ if exc.__cause__ else None,
    }


# 能告诉律师的原因，列在这里的才说：异常原文可能是英文、JSON、模型返回的片段或配置文件名
_LAWYER_REASON = {
    LLM_TIMEOUT: "模型响应超时",
    LLM_RATE_LIMIT: "模型服务繁忙",
    LLM_EMPTY: "模型没有返回可用的内容",
    LLM_BAD_JSON: "模型没有返回可用的内容",
}


def lawyer_reason(exc: BaseException) -> str | None:
    """分析出错的原因，给律师看；认不出的为 None，由显示的地方写通用说明。具体类型看运行日志。"""
    if reason := _LAWYER_REASON.get(categorize(exc)):
        return reason
    down = (openai.APIConnectionError, openai.InternalServerError)
    return "模型服务暂时不可用" if any(isinstance(e, down) for e in _chain(exc)) else None
