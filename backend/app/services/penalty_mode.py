# 违约金计付方式专用识别（#334 原型，开关 config.PENALTY_MODE_LLM，默认关）：拼专用提示词、把模型返回存成内部字段
# `penalty_mode`，派生规则用之前按违约条款原文核对。这里不调模型：调用在 agent 节点（nodes.penalty_mode_node），
# eval 回放缓存与线上调用录制都经那里拦截。核对后的结论怎么与现有正则组合见 derived_fields._period_verdict。
#
# 内部字段不进审核页（前端只列 reviewFieldKeys），也不进起诉状模板；律师改了违约条款原文时，原文核对自然对不上、
# 按「看不出」处理，不沿用旧结论。
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal, get_args

from app import config
from app.services.cn_numerals import cn_int
from app.services.prompt_loader import load_prompt

PENALTY_MODE_KEY = "penalty_mode"
Mode = Literal["按期", "一次性", "看不出"]
_UNITS = ("日", "工作日", "周", "旬", "月", "季度", "年")
_SRC = "系统按条款含义识别的违约金计付方式（内部使用，审核页不显示）"
_UNSURE_NOTE = "系统按条款含义判断不了违约金是按期累计还是一次性支付"
_UNVERIFIED_NOTE = "系统识别的计算方式在条款原文中核对不上"


def enabled() -> bool:
    """开关 PENALTY_MODE_LLM（默认关）。节点与派生规则都经这里读，测试改 config 一处即可。"""
    return config.PENALTY_MODE_LLM


def messages(clause: str) -> list[dict]:
    """专用识别的请求消息：只给这一段违约条款原文（与试验时同一写法，提示词见 prompts/prompt-penalty-mode.md）。"""
    return [{"role": "user", "content": load_prompt("prompt-penalty-mode.md", {"breach_clause_text": clause})}]


def result_field(raw: Any) -> dict:
    """模型返回原样存进内部字段，不在这里核对：律师之后可能改条款原文，核对放到派生规则用的时候（checked_mode）。"""
    data = raw if isinstance(raw, dict) else {}
    node = {"value": data.get("mode"), "src": _SRC}
    for key in ("period", "standard_text", "evidence", "reason"):
        node[key] = data.get(key)
    return node


def failed_field(reason: str) -> dict:
    """调用失败（DeepSeek 与备用模型都不可用等）：记下中文原因，派生规则按「看不出」处理、原因写进出处。"""
    return {"value": None, "src": f"系统识别违约金计算方式时出错（{reason}）", "failed": True}


@dataclass(frozen=True)
class PenaltyMode:
    """核对后的识别结论。核对不过、调用失败一律是「看不出」，note 写原因（律师看得懂的中文，进出处）。"""

    mode: Mode
    qty: float | None = None
    unit: str | None = None
    period_text: str | None = None
    standard_text: str | None = None
    evidence: str | None = None
    note: str | None = None


def _compact(text: Any) -> str:
    return re.sub(r"\s+", "", text) if isinstance(text, str) else ""


def _qty(raw: Any) -> float | None:
    if isinstance(raw, bool):
        return None
    try:
        qty = float(raw)
    except (TypeError, ValueError):
        return None
    return qty if qty > 0 else None


def _inside(part: Any, whole: str) -> bool:
    """part 去空白后非空、且落在 whole（已去空白）里。"""
    text = _compact(part)
    return bool(text) and text in whole


# 周期原文里的单位字样 → 单位（与 _UNITS 同一套）。「日期」「日历」「月度 / 月份」「年度」「周期 / 周末 / 周转」「季节」
# 不是计算单位；「工作日」「自然日」「日历日」的前缀由 _QTY_BEFORE_UNIT_RE 吃掉，单位看前缀定；「/d」是按日（#319）
_UNIT_WORD_RE = re.compile(r"日(?![期历])|天|周(?![期末转年])|星期|礼拜|旬|季(?!节)度?|月(?![度份])|年(?!度)|(?<=[/／])[dD]")
_UNIT_OF_WORD = {"天": "日", "d": "日", "D": "日", "星期": "周", "礼拜": "周", "季": "季度"}
_QTY = r"\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千万壹贰叁肆伍陆柒捌玖拾佰仟半]+"
# 紧挨在单位字样前的数量：「十五（15）个工作日」「半个月」「两周」；没写数量（「每日」「按日」「逐月」「每个月」）也能匹配
_QTY_BEFORE_UNIT_RE = re.compile(rf"(?:({_QTY})(?:[（(【\[]({_QTY})[)）】\]])?)?个?(自然|日历|工作)?$")
_NUMERAL_CHARS = "零〇一二两三四五六七八九十百千万壹贰叁肆伍陆柒捌玖拾佰仟半个."


def _qty_value(text: str) -> float | None:
    if text == "半":
        return 0.5
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    number = cn_int(text)
    return float(number) if number is not None else None


def period_quantity(text: Any) -> tuple[float, str] | None:
    """
    代码从周期原文读出数量与单位，口径与 period_label 一致：没写数字的（「每日」「每天」「按日」「逐月」「每个月」
    「/日」「按逾期天数」）记 1，「半个月」记 0.5，「一个季度」「每季」记 1 个季度，「十五（15）日」括注须与数量相同。
    一段原文里出现几处单位时须读出同一个结果（「一月一计」「每逾期一日按日」）。读不出（「一个半月」「一百日」
    这类本模块不换算的写法、括注与数量不同、没有单位字样、几处结果不同）返回 None，由调用方按核对不上处理。
    """
    compact = _compact(text)
    found: set[tuple[float, str]] = set()
    for unit_match in _UNIT_WORD_RE.finditer(compact):
        before = compact[: unit_match.start()]
        m = _QTY_BEFORE_UNIT_RE.search(before)
        raw_qty, note, prefix = m.group(1), m.group(2), m.group(3)
        # 数量之前紧挨着的还是数字 / 「个」（「一个半月」只认到「半」）：读不全，不猜
        ahead = before[: m.start()][-1:]
        if ahead and (ahead in _NUMERAL_CHARS or ahead.isdigit()):
            return None
        qty = _qty_value(raw_qty) if raw_qty else 1.0
        if qty is None or qty <= 0 or (note is not None and _qty_value(note) != qty):
            return None
        word = unit_match.group(0)
        unit = "工作日" if prefix == "工作" and word in ("日", "天") else _UNIT_OF_WORD.get(word, word)
        found.add((qty, unit))
    return found.pop() if len(found) == 1 else None


def _verified(node: dict, clause: str) -> PenaltyMode:
    """
    代码核对（AGENTS.md 原则①②：模型只抽，比对由代码做）：依据片段去空白后须是条款原文的子串；按期时周期原文、
    标准原文须落在依据片段里，单位须是 日 / 工作日 / 周 / 旬 / 月 / 季度 / 年 之一、数量为正数，而且代码从周期原文
    读出的数量与单位（period_quantity）须与模型给的一致：模型把「每十日」读成每 1 日会把频率放大十倍，读不出也不收；
    一次性写了标准原文的，标准原文也须落在片段里。核对不过按「看不出」。核对只防编造、改写原文与读错周期原文，
    防不了「片段是原文、读法错了」（拿了不管违约金的周期），那一侧靠 derived_fields._period_verdict 的正则否决。
    """
    mode = node.get("value")
    if mode == "看不出":
        return PenaltyMode("看不出", note=_UNSURE_NOTE)
    if mode not in get_args(Mode):
        return PenaltyMode("看不出", note=_UNVERIFIED_NOTE)
    evidence = _compact(node.get("evidence"))
    if not evidence or evidence not in _compact(clause):
        return PenaltyMode("看不出", note=_UNVERIFIED_NOTE)
    standard = node.get("standard_text")
    if mode == "一次性":
        if standard is not None and not _inside(standard, evidence):
            return PenaltyMode("看不出", note=_UNVERIFIED_NOTE)
        return PenaltyMode("一次性", standard_text=_compact(standard) or None, evidence=evidence)
    period = node.get("period") if isinstance(node.get("period"), dict) else {}
    qty, unit, period_text = _qty(period.get("qty")), period.get("unit"), period.get("text")
    if qty is None or unit not in _UNITS or not _inside(period_text, evidence) or not _inside(standard, evidence):
        return PenaltyMode("看不出", note=_UNVERIFIED_NOTE)
    if period_quantity(period_text) != (qty, unit):
        return PenaltyMode("看不出", note=_UNVERIFIED_NOTE)
    return PenaltyMode(
        "按期",
        qty=qty,
        unit=unit,
        period_text=_compact(period_text),
        standard_text=_compact(standard),
        evidence=evidence,
    )


def checked_mode(fields: dict) -> PenaltyMode | None:
    """
    派生规则用的识别结论：开关关、或没有这个内部字段（开关打开前分析的老案件、违约条款没抽到）时为 None，
    派生规则完全走现有正则；调用失败与核对不过为「看不出」。
    """
    if not enabled():
        return None
    node = fields.get(PENALTY_MODE_KEY)
    if not isinstance(node, dict):
        return None
    if node.get("failed"):
        return PenaltyMode("看不出", note=str(node.get("src") or "系统识别违约金计算方式时出错"))
    clause = fields.get("breach_clause_text")
    clause_text = clause.get("value") if isinstance(clause, dict) else None
    if not isinstance(clause_text, str) or not clause_text.strip():
        return PenaltyMode("看不出", note=_UNVERIFIED_NOTE)
    return _verified(node, clause_text)


def period_label(mode: PenaltyMode) -> str:
    """周期的中文写法：「每日」「每个工作日」「每2周」「每半个月」「每3个月」。"""
    qty, unit = mode.qty or 1, mode.unit or ""
    if qty == 1:
        return "每个工作日" if unit == "工作日" else f"每{unit}"
    if qty == 0.5 and unit == "月":
        return "每半个月"
    number = str(int(qty)) if float(qty).is_integer() else f"{qty:g}"
    return f"每{number}{'个' if unit in ('月', '工作日', '季度') else ''}{unit}"


def rate_text(mode: PenaltyMode) -> str:
    """
    按期费率写进「按照____计至实际付清之日止」的短语：标准原文自带周期（「日万分之五」「万分之五/日」）的照抄，
    否则在前面补上周期（「每日」+「欠款的1%」）。标准原文开头的「按 / 按照」去掉，免得与模板的「按照」重复。
    """
    standard = re.sub(r"^(?:按照|按)", "", mode.standard_text or "")
    if mode.period_text and mode.period_text in standard:
        return standard
    return f"{period_label(mode)}{standard}"
