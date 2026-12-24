# eval 的录制 / 回放缓存：按请求内容哈希保存 LLM 与 OCR 的返回，改规则后可零费用重跑。
#
# 拦截两处（都是 agent 实际调用外部服务的唯一入口；另把只供展示的校验说明生成换成空实现）：
#   - app.agent.nodes.chat：DeepSeek 调用，键 = 模型 + 消息 + json_mode；
#   - app.services.ocr_engine._ocr_image_b64：单页 OCR，键 = OCR 模型 + 页面图片。
# 另外 eval 自己的 LLM 裁判（judge.py，#90）也经这里录制 / 回放（wrap_judge），键 = 裁判模型 + 消息。
# 开了 --langfuse 时，三处每次调用（含命中缓存的回放）各记一条 Langfuse 记录（tracing.py）。
# 每次 LLM 调用（含命中缓存的回放）另记一条输入长度（calls，context_length.py）：只有长度与计数，不含原文。
# 页面图片由 PyMuPDF 确定性渲染，同一份 PDF 同一页每次哈希相同。
# 缓存里是真实案卷的识别结果，只放在服务器的案卷目录下，不进仓库。
from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, field
from typing import Any, Callable

from app import config
from app.agent import nodes
from app.services import llm_client, ocr_engine, run_log
# 请求哈希键与线上调用录制共用（#157）：线上录下的返回可直接当这里的回放缓存
from app.services.call_keys import digest, llm_key, ocr_key  # noqa: F401 — llm_key / ocr_key 供外部沿用
from scripts.case_eval.context_length import measure_call
from scripts.case_eval.tracing import NoopTracer, image_digest

MODES = ("replay", "live")


class CacheMiss(RuntimeError):
    """严格回放时缓存未命中：说明这次运行要读新的页或发新的提示词。"""


@dataclass
class CacheStats:
    """单个案件的调用统计，写进报告（看 OCR 页数、是否触网）。"""

    llm_hits: int = 0
    llm_calls: int = 0  # 真实调用（未命中或 live 模式）
    ocr_hits: int = 0
    ocr_calls: int = 0
    llm_fallback: int = 0  # DeepSeek 不可用、由备用模型回答的次数（这些结果不录进缓存）
    judge_hits: int = 0  # LLM 裁判（#90）
    judge_calls: int = 0
    misses: list[str] = field(default_factory=list)  # 严格回放时未命中的请求类型

    def as_dict(self) -> dict[str, Any]:
        return {
            "llm_hits": self.llm_hits,
            "llm_calls": self.llm_calls,
            "ocr_hits": self.ocr_hits,
            "ocr_calls": self.ocr_calls,
            "llm_fallback": self.llm_fallback,
            "judge_hits": self.judge_hits,
            "judge_calls": self.judge_calls,
            "misses": list(self.misses),
        }


def judge_key(model: str, messages: list[dict]) -> str:
    return digest({"model": model, "messages": messages})


class ReplayCache:
    """
    一个案件一份缓存目录（<案件>/cache/llm/*.json、cache/ocr/*.txt）。

    mode="replay"：先查缓存；未命中时 strict=True 抛 CacheMiss，否则真实调用并录下。
    mode="live"：一律真实调用并覆盖缓存（换模型、改提示词后重建基线用）。
    某页有 cache/ocr/<键>.failed 时回放成识别失败（抛 RuntimeError）：手工放的，用来测识别失败（#406）；live 不看它。
    """

    def __init__(self, root: str, mode: str = "replay", strict: bool = False) -> None:
        if mode not in MODES:
            raise ValueError(f"未知模式：{mode}（可选 {'/'.join(MODES)}）")
        self.root = root
        self.mode = mode
        self.strict = strict
        self.stats = CacheStats()
        self._lock = threading.Lock()  # OCR 在线程池里并发调用
        self.ocr_available = True  # 是否配置了 DashScope key（patched 进入时设置）
        self.tracer: Any = NoopTracer()  # Langfuse 追踪（eval_cases.py --langfuse 时换成 CaseTracer）
        # 每次 LLM 调用的输入长度（节点、提示词模板、字符数、估算 token、文件数 / 页数），按调用顺序
        self.calls: list[dict[str, Any]] = []

    def _path(self, kind: str, key: str, ext: str) -> str:
        return os.path.join(self.root, kind, f"{key}.{ext}")

    def _read(self, path: str) -> str | None:
        if self.mode == "live" or not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def _write(self, path: str, text: str) -> None:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        tmp = f"{path}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)

    def _miss(self, kind: str) -> None:
        with self._lock:
            self.stats.misses.append(kind)
        if self.strict:
            raise CacheMiss(f"{kind} 缓存未命中（严格回放不调用外部服务）")

    def wrap_chat(self, real: Callable[..., Any]) -> Callable[..., Any]:
        async def chat(messages: list[dict], json_mode: bool = False) -> Any:
            # 节点名与提示词模板取自运行日志的上下文（traced_node / load_prompt 设置），与线上 llm_call 同口径
            self.calls.append(measure_call(messages, run_log.current_node(), run_log.current_prompt(), json_mode))
            with self.tracer.observe("LLM", "generation", model=config.DEEPSEEK_MODEL, input=messages) as obs:
                path = self._path("llm", llm_key(messages, json_mode), "json")
                cached = self._read(path)
                if cached is not None:
                    self.stats.llm_hits += 1
                    result = json.loads(cached)["result"]
                    obs.update(output=result, metadata={"cached": True, "json": json_mode})
                    return result
                if self.mode == "replay":
                    self._miss("LLM")
                result = await real(messages, json_mode=json_mode)
                self.stats.llm_calls += 1
                served = llm_client.last_served_model()
                obs.update(output=result, model=served or config.DEEPSEEK_MODEL,
                           metadata={"cached": False, "json": json_mode})
                if served and served != config.DEEPSEEK_MODEL:
                    # 备用模型的结果不能当成 DeepSeek 的录下来，否则之后的回放会混入另一个模型的输出
                    self.stats.llm_fallback += 1
                    return result
                self._write(path, json.dumps({"result": result}, ensure_ascii=False))
                return result

        return chat

    def wrap_ocr(self, real: Callable[..., str]) -> Callable[..., str]:
        def ocr(img_b64: str, prompt: str | None = None) -> str:
            # 只记页面图片的哈希，不上传图片；专用提示词（签署栏识别）与同一页的普通识别分开记
            page = {"page_image_sha256": image_digest(img_b64)}
            with self.tracer.observe("OCR", "generation", model=config.QWEN_OCR_MODEL, input=page) as obs:
                path = self._path("ocr", ocr_key(img_b64, prompt), "txt")
                cached = self._read(path)
                if cached is not None:
                    with self._lock:
                        self.stats.ocr_hits += 1
                    obs.update(output=cached, metadata={"cached": True})
                    return cached
                if self._read(self._path("ocr", ocr_key(img_b64, prompt), "failed")) is not None:
                    raise RuntimeError("OCR 处理失败（回放）")
                if self.mode == "replay":
                    self._miss("OCR")
                if not self.ocr_available:
                    raise RuntimeError("OCR 缓存里没有这一页，且未配置 DASHSCOPE_API_KEY")
                text = real(img_b64) if prompt is None else real(img_b64, prompt)
                with self._lock:
                    self.stats.ocr_calls += 1
                obs.update(output=text, metadata={"cached": False})
                # 空串多半是识别失败（空白页会返回「图中没有任何文字内容」这类说明），不录，下次重试
                if text:
                    self._write(path, text)
                return text

        return ocr

    def wrap_judge(self, real: Callable[[list[dict]], Any], model: str) -> Callable[[list[dict]], Any]:
        """LLM 裁判的录制 / 回放；严格回放未命中抛 CacheMiss（judge.py 记为「未裁判」，不让案件出错）。"""

        async def judge(messages: list[dict]) -> Any:
            with self.tracer.observe("LLM 裁判", "evaluator", model=model, input=messages) as obs:
                path = self._path("judge", judge_key(model, messages), "json")
                cached = self._read(path)
                if cached is not None:
                    self.stats.judge_hits += 1
                    result = json.loads(cached)["result"]
                    obs.update(output=result, metadata={"cached": True})
                    return result
                if self.mode == "replay":
                    self._miss("裁判")
                result = await real(messages)
                self.stats.judge_calls += 1
                obs.update(output=result, metadata={"cached": False})
                if result:
                    self._write(path, json.dumps({"result": result}, ensure_ascii=False))
                return result

        return judge


async def _skip_validate_prose(fields: dict, checks: list) -> tuple[str, str]:
    return "（eval 不生成校验说明）", ""


class patched:
    """在 with 块内把 agent 的 LLM / OCR 入口换成带缓存的版本，退出时还原。"""

    def __init__(self, cache: ReplayCache) -> None:
        self.cache = cache
        self._saved: list[tuple[Any, str, Any]] = []

    def _set(self, obj: Any, name: str, value: Any) -> None:
        self._saved.append((obj, name, getattr(obj, name)))
        setattr(obj, name, value)

    def __enter__(self) -> ReplayCache:
        # 校验说明文本（prompt-a-validate）只给律师看、不打分，提示词里却带着全部字段：
        # 规则一改字段就变，严格回放必然未命中。eval 里不生成它，省一次调用，回放也稳定
        self._set(nodes, "_validate_prose", _skip_validate_prose)
        self._set(nodes, "chat", self.cache.wrap_chat(nodes.chat))
        self._set(ocr_engine, "_ocr_image_b64", self.cache.wrap_ocr(ocr_engine._ocr_image_b64))
        # ocr_page 一开始就检查 DashScope key；纯回放不需要 key，给一个占位让它走到缓存
        self.cache.ocr_available = bool(ocr_engine._keys())
        if self.cache.mode == "replay" and not self.cache.ocr_available:
            self._set(ocr_engine, "_keys", lambda: ["(replay)"])
        return self.cache

    def __exit__(self, *exc: object) -> None:
        for obj, name, value in reversed(self._saved):
            setattr(obj, name, value)
        self._saved.clear()
