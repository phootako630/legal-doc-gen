# 「重新分析后有变化」（#598）：补充材料、改选本案合同（#640）前后系统给出的字段值比一遍，列出变了的，律师改过的排最前。只比系统的值，不含文案；
# 字段的中文名由前端对照表给。
#
# 怎样算没变（宁可多列，不能把真的变化当成写法不同）：
# - 金额、日期、台数按数值比；合同编号、信用代码、电话逐位都有意义，只统一全角半角、空格和横线写法；
# - 其余文字去掉空格和标点再比，但数字里、数字之间的符号有意义：1.5% 与 15%、第12.1条与第121条、-5 与 5、
#   「1、2 栋」与「12 栋」都不同。
from __future__ import annotations

import re
import unicodedata
from collections.abc import Container, Mapping
from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from app.services.anchoring import (
    _is_amount_value,
    _is_date_value,
    _qty_of,
    _to_number,
    field_value_kind,
)
from app.services.lawyer_source import is_lawyer_confirmed
from app.services.validators import DATE_PATTERN, date_from_match, parse_date

_DASHES_RE = re.compile(r"[‐‑‒–—―−]")
_DATE_RE = re.compile(DATE_PATTERN)
_THOUSANDS_RE = re.compile(r"(?<![\d.])\d{1,3}(?:,\d{3})+(?![\d,])")
# 后面带单位的小数按数值写：「5.0%」与「5%」相同；没带单位的可能是条款号，「4.10」与「4.1」不同，照原样
_MEASURE_RE = re.compile(r"(?<![\d.])(\d+\.\d+)(?=%|‰|元|万|台|部)")
_KEPT_MARKS = "%‰"
_KEPT_BETWEEN_DIGITS = "./-"

# 暂计日就是当天（derived_fields.penalty_until_date_field），隔天重跑必然不同，与材料无关
_UNTIL = "penalty_until_date"
# 按日违约金的暂计金额 = 每日金额 × 到暂计日的天数：下面两项没变时，金额不同只是因为日子往后走了
_DAILY_AMOUNT = "penalty_amount"
_DAILY_TERMS = ("penalty_daily_text", "penalty_start_date")


class SupplementChange(BaseModel):
    """重新分析后系统值变了的一栏。old、new 为空是没有值。"""

    key: str
    old: str | None
    new: str | None
    lawyer_value: str | None = None  # 律师在审核页改过这一栏：当时改成的值（清空的为空串）；没改过为 None


def _contacts(people: list) -> str | None:
    """联系人的写法同审核页（frontend/src/lib/contacts.ts contactsText）。"""
    parts = []
    for person in people:
        person = person if isinstance(person, dict) else {}
        name, phone = ((person.get(k) or {}).get("value") for k in ("name", "phone"))
        if name is not None or phone is not None:
            parts.append(f"{'？' if name is None else name}（{'？' if phone is None else phone}）")
    return "；".join(parts) or None


def _shown(value: object) -> str:
    """单个值的写法同审核页的字段表（JS 的 String）：100000.0 写「100000」，小数原样、不用科学计数法。"""
    if not isinstance(value, float):
        return str(value)
    return str(int(value)) if value.is_integer() else f"{Decimal(str(value)):f}"


def system_values(fields: Mapping[str, Any]) -> dict[str, str | None]:
    """抽取字段 → 审核页显示的文字。不是给律师看的数据（如付款节点列表）不要。"""
    values: dict[str, str | None] = {}
    for key, node in fields.items():
        if key == "contacts" and isinstance(node, list):
            values[key] = _contacts(node)
        elif isinstance(node, dict) and "value" in node and not isinstance(node["value"], (list, dict)):
            values[key] = None if node["value"] is None else _shown(node["value"])
    return values


def filled_later(fields: Mapping[str, Any]) -> set[str]:
    """停在断点时空着、多半只是还没轮到的字段：派生字段那时没算，断点问的那时没答。只用来判断旧值为空的。"""
    return {k for k, node in fields.items() if isinstance(node, dict) and (node.get("derived") or is_lawyer_confirmed(node))}


def _date_text(m: re.Match[str]) -> str:
    found = date_from_match(m)
    return f"⟨{found[0]}年{found[1]}月{found[2]}日⟩" if found else m[0]


def _bare_text(text: str) -> str:
    """去掉空格和标点后的文字，有意义的符号留下；两个数字之间去掉的标点换成分隔符，免得连成一个数。"""
    text = _DATE_RE.sub(_date_text, text)
    text = re.sub(r"\s+", "", text)
    text = _THOUSANDS_RE.sub(lambda m: m[0].replace(",", ""), text)
    text = _MEASURE_RE.sub(lambda m: f"{Decimal(m[1]).normalize():f}", text)
    out: list[str] = []
    for i, ch in enumerate(text):
        if not unicodedata.category(ch).startswith("P") or ch in _KEPT_MARKS:
            out.append(ch)
            continue
        after = text[i + 1 : i + 2].isdigit()
        between = after and i > 0 and text[i - 1].isdigit()
        if (between and ch in _KEPT_BETWEEN_DIGITS) or (after and ch == "-"):
            out.append(ch)
        elif re.search(r"\d$", out[-1] if out else "") and re.match(r"[^\w]*\d", text[i:]):
            out.append("|")
    return "".join(out)


def _comparable(key: str, value: str | None) -> object:
    """两个值这样换算后相等就算没变；空白算没有值。"""
    text = _DASHES_RE.sub("-", unicodedata.normalize("NFKC", value or "")).strip()
    if not text:
        return None
    kind = field_value_kind(key)
    if kind == "code":
        return re.sub(r"\s+", "", text)
    if kind == "qty" and (qty := _qty_of(text)) is not None:
        return qty
    if _is_date_value(text) and (day := parse_date(text)):
        return day
    if _is_amount_value(text) and (amount := _to_number(text)) is not None:
        return amount * 10000 if "万" in text else amount
    return _bare_text(text)


def _same(key: str, a: str | None, b: str | None) -> bool:
    return _comparable(key, a) == _comparable(key, b)


def supplement_changes(
    old: Mapping[str, str | None],
    new: Mapping[str, str | None],
    edits: Mapping[str, str],
    later: Container[str] | None = None,
) -> list[SupplementChange]:
    """
    old、new 是重新分析前后的 system_values，edits 是替换那一刻律师在审核页的修改。律师改过的，新的系统值与旧的、与律师的都不同才列。

    重新分析前已经跑完的（later 为 None），没有的 key 就是当时没有值，现在有了要列。重新分析前停在断点的，字段还没算全，现在才有不等于
    变了：没有的 key 不列；有 key 但空着的，在 later（filled_later）里的也不列。
    """
    # 前后都是按日违约金、条件也没变；一次性违约金改成按日的没有旧的暂计日，不算
    daily_only = bool(old.get(_UNTIL) and new.get(_UNTIL)) and all(
        _same(k, old.get(k), new.get(k)) for k in _DAILY_TERMS
    )
    if later is None:
        keys = list(dict.fromkeys([*old, *new]))
    else:
        keys = [key for key, before in old.items() if (before or "").strip() or key not in later]
    changes = []
    for key in keys:
        before, after = old.get(key), new.get(key)
        if key == _UNTIL or (key == _DAILY_AMOUNT and daily_only) or _same(key, before, after):
            continue
        edited = edits.get(key)
        if edited is not None and _same(key, edited, after):
            continue
        changes.append(
            SupplementChange(key=key, old=before or None, new=after or None, lawyer_value=edited)
        )
    return sorted(changes, key=lambda c: c.lawyer_value is None)
