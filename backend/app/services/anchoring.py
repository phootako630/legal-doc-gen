# 值回原文命中/定位：把抽取值拿回来源文本里精确比对，反幻觉的硬信号来源
#
# 设计意图（对应 AGENTS.md「出处可追溯 / 宁缺勿造」）：
#   LLM 抽出的每个 value 必须能在原文里命中，否则一律判为幻觉并置空。
#   这里只做确定性的字符串定位，不调用任何 LLM。匹配分三档：
#     exact —— 归一化后原文包含该值，或按金额 / 日期等价形式命中（可直接高亮跳转）
#     fuzzy —— 去掉空白后才命中（需降权，可能有噪声）
#     none  —— 完全找不到（→ 反幻觉置空）
#   金额 / 日期等价只给整段值本身是金额、日期的值用：地址里的门牌号不当金额（#231）。
#   台数是小整数，到处都有同一个数字（日期、条款号），只认前后带「台 / 部 / 数量」的（ValueKind "qty"）。
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

AnchorQuality = Literal["exact", "fuzzy", "none"]
# 值的种类：qty 是台数（字段 key 以 elevator_qty 开头），其余都按 text 看，金额 / 日期看值本身的写法
ValueKind = Literal["text", "qty"]


def field_value_kind(key: str | None) -> ValueKind:
    """按字段 key 定值的种类：台数字段（elevator_qty、elevator_qty_by_approval 等）为 qty，其余为 text。"""
    return "qty" if key and key.startswith("elevator_qty") else "text"


@dataclass(frozen=True)
class AnchorResult:
    """单次锚定结果。position 为归一化文本中的字符下标，仅用于粗定位。"""

    hit: bool
    quality: AnchorQuality
    matched_text: str | None = None
    position: int | None = None


# ── 文本归一化 ────────────────────────────────────────────────────────────────
# 统一全角/半角、大小写、连续空白，降低"看起来一样但字节不同"导致的漏配。
_WS_RE = re.compile(r"\s+")


def _normalize(text: str) -> str:
    """NFKC 归一（全角→半角等）+ 折叠连续空白，不改变可见字符序。"""
    norm = unicodedata.normalize("NFKC", text)
    return _WS_RE.sub(" ", norm).strip()


def _strip_all_ws(text: str) -> str:
    """去掉所有空白字符，用于 fuzzy 阶段的宽松包含判断。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


# ── 金额等价匹配 ──────────────────────────────────────────────────────────────
# 抽取值可能是 894934，而原文写作 "894,934.00 元" / "￥894934"，需数值等价而非字面。
_AMOUNT_TOKEN_RE = re.compile(r"\d[\d,\s]*(?:\.\d+)?")


def _to_number(raw: str) -> float | None:
    """把带千分位/货币符号/单位的字符串转成数值，失败返回 None。"""
    cleaned = re.sub(r"[，,\s]", "", unicodedata.normalize("NFKC", str(raw)))
    cleaned = re.sub(r"[^\d.\-]", "", cleaned)
    if cleaned in ("", "-", ".", "-."):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


# 整段值本身是金额：数字（可带千分位、小数），前后只许货币符号 / 「人民币」与「元 / 万元」之类单位。
# 「某某大道39号」「第4.3条」「5%」都不是：它们只按字面核对
_AMOUNT_VALUE_RE = re.compile(
    r"(?:人民币|RMB|CNY)?[:：]?[¥$]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:元整?|万元|万)?", re.IGNORECASE
)


def _is_amount_value(raw: str) -> bool:
    """值整段是金额（见 `_AMOUNT_VALUE_RE`），才做金额数值等价比对。"""
    return bool(_AMOUNT_VALUE_RE.fullmatch(_strip_all_ws(raw)))


def _numbers_equal(a: float, b: float) -> bool:
    """金额按分（0.01）容差比较，规避浮点误差。"""
    return abs(a - b) <= 0.01


def _match_amount(value_num: float, source: str) -> int | None:
    """在原文里扫描所有数字 token，命中数值相等者返回其位置。"""
    for m in _AMOUNT_TOKEN_RE.finditer(source):
        token_num = _to_number(m.group())
        if token_num is not None and _numbers_equal(token_num, value_num):
            return m.start()
    return None


# ── 日期等价匹配 ──────────────────────────────────────────────────────────────
# "2023年5月1日" 与 "2023-05-01" / "2023/5/1" 等价，抽取值与原文写法常不一致。
_DATE_RE = re.compile(
    r"(\d{4})\s*[年\-/.]\s*(\d{1,2})\s*[月\-/.]\s*(\d{1,2})\s*[日号]?"
)


def _date_key(raw: str) -> tuple[int, int, int] | None:
    """把任意常见写法的日期归一成 (年, 月, 日)，失败返回 None。"""
    m = _DATE_RE.search(unicodedata.normalize("NFKC", str(raw)))
    if not m:
        return None
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    return (year, month, day)


def _is_date_value(raw: str) -> bool:
    """值整段是一个日期（「2023年5月1日」「2023-05-01」），才做日期等价比对。"""
    return bool(_DATE_RE.fullmatch(_strip_all_ws(raw)))


def _match_date(value_key: tuple[int, int, int], source: str) -> int | None:
    """在原文里扫描所有日期，命中同一 (年,月,日) 者返回其位置。"""
    norm = unicodedata.normalize("NFKC", source)
    for m in _DATE_RE.finditer(norm):
        key = (int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if key == value_key:
            return m.start()
    return None


# ── 台数匹配 ──────────────────────────────────────────────────────────────────
# 台数是小整数：日期「2024年3月7日」、条款号、金额里到处有同一个数字。只认整数（前后不连着别的数字或小数），
# 且去空白后前后 `_QTY_CONTEXT_WINDOW` 个字内有「台 / 部 / 数量」的（「3台」「数量：3」「签约台数 6」）
_QTY_TOKEN_RE = re.compile(r"(?<!\d)(?<!\d\.)\d+(?!\d)(?!\.\d)")
_QTY_CONTEXT_RE = re.compile(r"台|部|数量")
_QTY_CONTEXT_WINDOW = 4


def _match_qty(qty: int, stripped_source: str) -> int | None:
    """在去空白的原文里找等于 qty、且前后挨着台数字样的整数，返回其位置；没有返回 None。"""
    for m in _QTY_TOKEN_RE.finditer(stripped_source):
        if int(m.group()) != qty:
            continue
        before = stripped_source[max(0, m.start() - _QTY_CONTEXT_WINDOW) : m.start()]
        after = stripped_source[m.end() : m.end() + _QTY_CONTEXT_WINDOW]
        if _QTY_CONTEXT_RE.search(before) or _QTY_CONTEXT_RE.search(after):
            return m.start()
    return None


def _qty_of(raw: str) -> int | None:
    """台数值里的整数：「3」「3台」「3 部」→ 3；不是这种写法（如「两台」）返回 None，按普通文本核对。"""
    m = re.fullmatch(r"(\d+)(?:\.0+)?(?:台|部)?", _strip_all_ws(raw))
    return int(m.group(1)) if m else None


# ── 主入口 ────────────────────────────────────────────────────────────────────
def literal_hits(value: str, source_text: str) -> tuple[str, list[int]]:
    """
    值按字面在原文里出现的各处位置：原文与值都做 NFKC 归一、去掉全部空白后比，返回（处理后的原文，各处命中的
    起始下标）。不做金额 / 日期等价，也不做 fuzzy 以外的放宽：按来源判断时要的是值本身在哪儿出现，
    调用方可按命中位置看前后文（如是不是变更记录里的旧值、后面还有没有幢室号）。值为空时没有命中。
    """
    stripped_value = _strip_all_ws(str(value or "").strip())
    stripped_source = _strip_all_ws(source_text or "")
    if not stripped_value:
        return stripped_source, []
    hits: list[int] = []
    pos = stripped_source.find(stripped_value)
    while pos != -1:
        hits.append(pos)
        pos = stripped_source.find(stripped_value, pos + 1)
    return stripped_source, hits


def anchor_value(
    value: str | int | float | None, source_text: str, kind: ValueKind = "text"
) -> AnchorResult:
    """
    判断抽取值 value 是否能在 source_text 里命中，并给出命中质量。

    命中顺序（先严后宽，取第一个成功者）：
      1. 归一化后精确子串包含        → exact
      2. 金额数值等价 / 日期等价      → exact（语义等价视为精确命中）；只在整段值本身是金额 / 日期时做，
         「某某大道39号」不因原文有「39」就命中
      3. 去空白后包含                → fuzzy
    全部失败 → none（调用方据此反幻觉置空）。
    kind="qty"（台数）且值是「3」「3台」这类整数时不走上面三步，只认前后有「台 / 部 / 数量」的同一整数
    （`_match_qty`）→ exact；日期「2024年3月7日」里的 3 不算命中台数 3。
    空值 / 空文本一律 none。
    """
    if value is None or source_text is None:
        return AnchorResult(hit=False, quality="none")

    raw_value = str(value).strip()
    if raw_value == "" or source_text.strip() == "":
        return AnchorResult(hit=False, quality="none")

    qty = _qty_of(raw_value) if kind == "qty" else None
    if qty is not None:
        pos = _match_qty(qty, _strip_all_ws(source_text))
        if pos is None:
            return AnchorResult(hit=False, quality="none")
        return AnchorResult(True, "exact", raw_value, pos)

    norm_source = _normalize(source_text)
    norm_value = _normalize(raw_value)

    # 1) 精确子串
    pos = norm_source.find(norm_value)
    if pos != -1:
        return AnchorResult(True, "exact", norm_value, pos)

    # 2) 金额数值等价（整段值是金额才做）
    value_num = _to_number(raw_value) if _is_amount_value(raw_value) else None
    if value_num is not None:
        pos = _match_amount(value_num, norm_source)
        if pos is not None:
            return AnchorResult(True, "exact", raw_value, pos)

    # 3) 日期等价（整段值是日期才做）
    date_key = _date_key(raw_value) if _is_date_value(raw_value) else None
    if date_key is not None:
        pos = _match_date(date_key, norm_source)
        if pos is not None:
            return AnchorResult(True, "exact", raw_value, pos)

    # 4) 去空白宽松包含
    stripped_source = _strip_all_ws(source_text)
    stripped_value = _strip_all_ws(raw_value)
    if stripped_value and stripped_value in stripped_source:
        return AnchorResult(True, "fuzzy", raw_value, stripped_source.find(stripped_value))

    return AnchorResult(hit=False, quality="none")
