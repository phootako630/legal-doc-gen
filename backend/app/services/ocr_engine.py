# OCR 引擎封装：对扫描件 PDF 的指定页做文字识别（按需逐页），返回该页文本
#
# 当前实现：Qwen-VL-OCR API（阿里云 DashScope，OpenAI 兼容接口）
#   - 无需本地模型，无安装依赖，识别质量高
#   - 需要在 .env 中配置 DASHSCOPE_API_KEY
#
# ── BENCHMARK 备用：RapidOCR（本地 ONNX）────────────────────────────────────
# 若需对比测试，注释掉下方"当前实现"区块的 _ocr_image_b64，取消注释文件末尾"RapidOCR 实现"区块
# 依赖：pip install rapidocr-onnxruntime onnxruntime
# ─────────────────────────────────────────────────────────────────────────────
from __future__ import annotations

import asyncio
import base64
import contextvars
import logging
import weakref
from concurrent.futures import ThreadPoolExecutor

from app.config import (
    DASHSCOPE_API_KEY,
    DASHSCOPE_API_KEY_BACKUP,
    DASHSCOPE_BASE_URL,
    OCR_GLOBAL_CONCURRENCY,
    OCR_PAGE_TIMEOUT,
    QWEN_OCR_ENABLE_THINKING,
    QWEN_OCR_MODEL,
)
from app.services import call_recorder, run_log

logger = logging.getLogger(__name__)

# ── 按需 OCR 的并发控制 ──────────────────────────────────────────────────────
# DashScope 请求是同步的（requests），一页 5–15 秒。若放在默认线程池里，几个律师同时分析就会
# 占满默认池（2 核服务器只有 6 个线程），登录校验（asyncio.to_thread）等所有请求跟着排队，
# 整个网站像卡死一样。故 OCR 用专用线程池，并用全局信号量限制同时识别的页数：超出的在
# 信号量上排队（单页超时从拿到名额后才开始算，排队不会被当成超时）。
# 名额要等线程里的请求真正结束才释放：超时 / 取消只是不再等它，requests 还在跑，此时就放出名额，
# 实际同时发往 DashScope 的请求会超过上限（#92 评审）。线程数与名额相同即可
_OCR_POOL = ThreadPoolExecutor(
    max_workers=OCR_GLOBAL_CONCURRENCY, thread_name_prefix="ocr"
)
# 渲染页面图片是本地 CPU 活，2 核服务器给 2 个线程
_RENDER_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ocr-render")
# 信号量绑定事件循环：服务里只有一个循环；测试里每次 asyncio.run 是新循环，各建一个
_slots: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    weakref.WeakKeyDictionary()
)


def _ocr_slot() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    sem = _slots.get(loop)
    if sem is None:
        sem = _slots[loop] = asyncio.Semaphore(OCR_GLOBAL_CONCURRENCY)
    return sem


# ── 当前实现：Qwen-VL-OCR ────────────────────────────────────────────────────


_MISSING_KEY = "未配置 DASHSCOPE_API_KEY，请在 backend/.env 中填入阿里云 DashScope API Key"
# 主 key（免费额度）被拒时改用付费备用 key：401 / 403（额度用完、无权限）才切换，429 限流不切换
_SWITCH_STATUSES = {401, 403}
_use_backup = False  # 切换后本次进程一直用备用 key，不再先撞一次主 key


def _keys() -> list[str]:
    """按尝试顺序返回可用 key（主 key 在前；已切换到备用 key 时只剩备用 key）。"""
    primary = (DASHSCOPE_API_KEY or "").strip()
    backup = (DASHSCOPE_API_KEY_BACKUP or "").strip()
    keys = [backup] if _use_backup else [primary, backup]
    return [k for k in keys if k]


def _post_with_fallback(payload: dict):
    """先用主 key 调用；被拒（401/403）且配了备用 key 时用备用 key 重试一次，并记住切换。"""
    import requests

    global _use_backup
    keys = _keys()
    if not keys:
        raise RuntimeError(_MISSING_KEY)
    for i, key in enumerate(keys):
        resp = requests.post(
            DASHSCOPE_BASE_URL,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json=payload,
            timeout=OCR_PAGE_TIMEOUT,
        )
        is_last = i == len(keys) - 1
        if resp.status_code in _SWITCH_STATUSES and not is_last:
            # 不打印 key，只记状态码，方便排查免费额度何时用完
            logger.warning("主 key 被拒（HTTP %s），改用付费备用 key", resp.status_code)
            # 从这里起开始产生费用：单独记一条事件（#75），汇总时一眼能看到
            run_log.log_event("dashscope_key_switch", reason=resp.status_code, path="ocr")
            _use_backup = True
            continue
        resp.raise_for_status()
        return resp
    raise RuntimeError("OCR 处理失败：没有可用的 DashScope key")  # 不会走到


_DEFAULT_PROMPT = "请识别图中所有文字内容，保持原有格式输出。"


def _ocr_image_b64(img_b64: str, prompt: str | None = None) -> str:
    """
    对单页 PNG（base64）调用 Qwen-VL-OCR，返回识别文本；返回结构异常抛 RuntimeError，按识别失败处理（#406）。
    prompt 为专用提示词（如签署栏识别）；None 时识别全部文字。
    """
    payload = {
        "model": QWEN_OCR_MODEL,
        "input": {
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"image": f"data:image/png;base64,{img_b64}"},
                        {"text": prompt or _DEFAULT_PROMPT},
                    ],
                }
            ]
        },
        "parameters": {
            "result_format": "message",
            "enable_thinking": QWEN_OCR_ENABLE_THINKING,
        },
    }

    resp = _post_with_fallback(payload)
    data = resp.json()

    # DashScope 原生 API 响应结构：output.choices[0].message.content[0].text
    try:
        text = data["output"]["choices"][0]["message"]["content"][0]["text"].strip()
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        # 只记结构，不记内容：返回里可能带识别出的案件原文
        keys = sorted(data) if isinstance(data, dict) else type(data).__name__
        logger.warning("OCR 返回结构异常，顶层字段：%s", keys)
        raise RuntimeError("OCR 处理失败：返回结构异常") from exc
    call_recorder.record_ocr(img_b64, text, prompt)  # 线上案件快照（#157），未开启时不录
    return text


def pdf_page_count(pdf_bytes: bytes) -> int:
    """PDF 总页数（打不开返回 0）。供按需 OCR 在调用方未带页数时兜底。"""
    import fitz  # PyMuPDF

    try:
        return fitz.open(stream=pdf_bytes, filetype="pdf").page_count
    except Exception:  # noqa: BLE001 打不开 / 解析异常都按 0 页兜底（供按需 OCR 没拿到页数时用）
        return 0


def _render_page_b64(pdf_bytes: bytes, page_num: int) -> str | None:
    """把 PDF 第 page_num 页（1 起）渲染为 PNG base64；页码越界返回 None。"""
    import fitz  # PyMuPDF

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    if page_num < 1 or page_num > doc.page_count:
        return None
    pix = doc[page_num - 1].get_pixmap(dpi=150)
    return base64.b64encode(pix.tobytes("png")).decode()


def _render_unless_blank(pdf_bytes: bytes, page_num: int) -> str | None:
    """送识别用的页面图片；空白页、页码越界返回 None。"""
    return None if _is_blank_page(pdf_bytes, page_num) else _render_page_b64(pdf_bytes, page_num)


# 一页认出的字数（不计空白）少于「字迹占比 × 每单位字数」就是没认全。真实扫描合同 149 页实测，字数 ÷ 占比：唯一没认全的
# 一页（报价表只认出印章上的字）是 21，其余最低 203（只有几行标签的附件页），正文页都在 235 以上
_MIN_CHARS_PER_INK = 150
# 字迹占比不到它（约三行正文）的页不判断：标题字号大的分隔页、只有页码的空白页占比都在它以下
_SPARSE_INK_SHARE = 0.045


# 看页面是不是空白时，与纸色差这么多灰度级就算字迹（#570）：比认全与否用的 60 级严，颜色很浅的字、图纸线条也算有内容
_BLANK_INK_DEPTH = 25
_INVERT = bytes(range(255, -1, -1))
# 有字迹的像素行不到页高的 1% 就是空白页。真实扫描页 217 页实测：空白页（含有透印的背面）最高 0.4%，有内容的页最低 7%；
# 合成页实测：印一整行 8 磅的小字就有 1.03%，只印「- 3 -」这样的页码不到 0.7%（按空白页算）
_BLANK_INK_SHARE = 0.01


def _page_rows(pdf_bytes: bytes, page_num: int) -> tuple[list[bytes], int] | None:
    """第 page_num 页的灰度像素行（四周各去掉 4%，免得扫描黑边算进来）与纸的底色；打不开、没有这一页返回 None。"""
    import fitz  # PyMuPDF

    try:
        pix = fitz.open(stream=pdf_bytes, filetype="pdf")[page_num - 1].get_pixmap(dpi=72, colorspace=fitz.csGRAY)
    except Exception as exc:  # noqa: BLE001 — 判断不了就不下「没认全」「空白页」的结论
        logger.warning("第 %s 页渲染失败，无法核对页面上的字迹：%s", page_num, type(exc).__name__)
        return None
    top, side = pix.height // 25, pix.width // 25
    data = pix.samples
    rows = [data[y * pix.stride + side : y * pix.stride + pix.width - side] for y in range(top, pix.height - top)]
    if not rows or not rows[0]:
        return None
    paper = sorted(b"".join(rows)[::97])  # 抽样取中位数当纸的底色
    return rows, paper[len(paper) // 2]


def _row_share(rows: list[bytes], limit: int) -> float:
    """比 limit 更深的像素超过 1% 的行，占全部行的比例。"""
    dark = bytes(1 if v < limit else 0 for v in range(256))
    return sum(row.translate(dark).count(1) > len(row) * 0.01 for row in rows) / len(rows)


def _ink_share(pdf_bytes: bytes, page_num: int) -> float:
    """第 page_num 页有字迹的像素行占页高的比例；判断不了返回 0。"""
    page = _page_rows(pdf_bytes, page_num)
    return _row_share(page[0], max(page[1] - 60, 0)) if page else 0.0


def _is_blank_page(pdf_bytes: bytes, page_num: int) -> bool:
    """
    这一页看不到字迹（全白，或只有很淡的透印）。字比底色深、比底色浅（彩色底上印白字）都看，有一种就不是空白页。
    渲染失败、底色偏深（黑页、深色封面）的判断不了，不算。
    """
    page = _page_rows(pdf_bytes, page_num)
    if page is None or page[1] < 128:
        return False
    rows, paper = page
    inverted = [row.translate(_INVERT) for row in rows]  # 灰度取反后，比底色浅的字就成了比底色深的
    darker = _row_share(rows, paper - _BLANK_INK_DEPTH)
    lighter = _row_share(inverted, 255 - paper - _BLANK_INK_DEPTH)
    return max(darker, lighter) < _BLANK_INK_SHARE


async def page_under_read(pdf_bytes: bytes, page_num: int, text: str) -> bool:
    """
    这一页没认全：页面上有字迹却一个字都没有，或认出的字与页面上的字迹明显对不上（只回来页码、页眉、残句）。
    分隔页、空白页本来就没几个字，不算（空白页 `ocr_page` 返回空串）；只有三行以内正文、又只认出页码的页分不出来，也不算。
    """
    chars = len("".join(text.split()))
    if chars >= _MIN_CHARS_PER_INK:  # 占比最大是 1，字数够了不用看页面
        return False
    loop = asyncio.get_running_loop()
    if not chars:
        return not await loop.run_in_executor(_RENDER_POOL, _is_blank_page, pdf_bytes, page_num)
    ink = await loop.run_in_executor(_RENDER_POOL, _ink_share, pdf_bytes, page_num)
    return ink > _SPARSE_INK_SHARE and chars < ink * _MIN_CHARS_PER_INK


async def ocr_page(pdf_bytes: bytes, page_num: int, prompt: str | None = None) -> str:
    """
    对扫描件 PDF 的**指定页**（1 起）做 OCR，返回该页文本（按需 OCR，非整份）。
    prompt 为专用提示词（如签署栏识别，见 ocr_signature_page）；None 时识别全部文字。
    页面上看不到字迹的空白页不送识别，返回空串：识别服务会给空白页编出整段合同（#570）。各处识别（按需读页、扫描件首页认类型、
    签署栏）都走这里；调用方用 `page_under_read` 区分空白页与没读到。

    Raises:
        RuntimeError: API Key 未配置，或 OCR 处理失败
        TimeoutError: 单页 OCR 超时
    """
    if not _keys():
        raise RuntimeError(_MISSING_KEY)

    loop = asyncio.get_running_loop()
    slot = _ocr_slot()
    await slot.acquire()
    # 当前在线程里跑的任务：等待时套 shield，超时 / 取消只放弃等待，任务本身要到线程结束才算完成
    running: asyncio.Future | None = None
    try:
        # 名额里渲染 + 识别：同时渲染出来、占着内存的页图也不超过名额数
        running = loop.run_in_executor(
            _RENDER_POOL, _render_unless_blank, pdf_bytes, page_num
        )
        img_b64 = await asyncio.shield(running)
        if img_b64 is None:
            return ""
        # 带上调用方的上下文（run_id / 节点名）：线程里切换 key 时记的事件才能归到本案件
        running = loop.run_in_executor(
            _OCR_POOL, contextvars.copy_context().run, _ocr_with_prompt, img_b64, prompt
        )
        return await asyncio.wait_for(asyncio.shield(running), timeout=OCR_PAGE_TIMEOUT)
    except TimeoutError as exc:
        raise TimeoutError(
            f"第 {page_num} 页 OCR 超时（超过 {OCR_PAGE_TIMEOUT} 秒）"
        ) from exc
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(f"第 {page_num} 页 OCR 处理失败：{exc}") from exc
    finally:
        if running is None or running.done():
            slot.release()
        else:
            # 线程还在跑（超时或请求被取消）：等它真正结束再放出名额
            running.add_done_callback(lambda f: _release_after(f, slot))


def _ocr_with_prompt(img_b64: str, prompt: str | None) -> str:
    """默认提示词时按原签名调用 _ocr_image_b64（eval 回放缓存包装的是它的单参数形式）。"""
    return _ocr_image_b64(img_b64) if prompt is None else _ocr_image_b64(img_b64, prompt)


async def ocr_signature_page(pdf_bytes: bytes, page_num: int) -> str:
    """合同签署页的签署栏专用识别（prompts/ocr-signature.md）：各方盖章处日期、被印章遮挡的情况，返回 JSON 文本。"""
    from app.services.prompt_loader import load_prompt

    return await ocr_page(pdf_bytes, page_num, load_prompt("ocr-signature.md"))


def _release_after(fut: asyncio.Future, slot: asyncio.Semaphore) -> None:
    """放弃等待的线程任务结束后放出名额；顺手取走它的异常，免得事件循环报「异常没人取」。"""
    if not fut.cancelled():
        fut.exception()
    slot.release()


# ── BENCHMARK 备用：RapidOCR 实现（本地 ONNX）────────────────────────────────
# 取消注释以下代码并注释上方"当前实现"区块的 _ocr_image_b64，即可切换回本地 OCR：只换单页识别这一步，
# ocr_page 的页面渲染、专用线程池、全局名额与单页超时照旧。另需去掉 ocr_page 开头的 DashScope key 检查
# （本地识别不用 key）。RapidOCR 不认提示词：签署栏专用识别（ocr_signature_page）在此实现下只识别全部文字。

# # RapidOCR 实例（懒加载，避免启动时初始化耗时）
# _ocr_instance = None
#
#
# def _get_ocr():
#     """懒加载 RapidOCR 单例，首次调用时才初始化模型。"""
#     global _ocr_instance
#     if _ocr_instance is None:
#         logger.info("初始化 RapidOCR ...")
#         from rapidocr_onnxruntime import RapidOCR  # type: ignore[import-untyped]
#         _ocr_instance = RapidOCR()
#         logger.info("RapidOCR 初始化完成")
#     return _ocr_instance
#
#
# def _ocr_image_b64(img_b64: str, prompt: str | None = None) -> str:
#     """对单页 PNG（base64）做本地识别，返回识别文本（行间用 \n 分隔）；prompt 在此实现下不生效。"""
#     import io
#
#     import numpy as np
#     from PIL import Image
#
#     img = Image.open(io.BytesIO(base64.b64decode(img_b64))).convert("RGB")
#     result, _ = _get_ocr()(np.array(img))
#
#     lines: list[str] = []
#     if result:
#         for item in result:
#             if len(item) >= 2:
#                 text_str = str(item[1]).strip()
#                 if text_str:
#                     lines.append(text_str)
#     return "\n".join(lines)
