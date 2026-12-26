# 定稿的字段提示（#454）：哪些字段的取值「可能在 Word 里改过」，哪些【待补充】「可能已补填」。
# 代码按文字判断，只供人工核对，不改标准答案。判断不了的不提示，差异文件里照样看得到，例如：
#   - 几处写着同一个值、只改了其中一处，或原来的值在定稿别处还出现；
#   - 在原来的值后面加了字（「某某公司」→「某某公司南京分公司」）；
#   - 审核页不展示的中间字段（三个来源的台数等），律师没有确认过，不看。
from __future__ import annotations

import difflib
import re
import unicodedata
from decimal import Decimal
from typing import Any

from app.services.anchoring import _is_amount_value, anchor_value, field_value_kind
from app.services.complaint_renderer import placeholder_texts, render_complaint
from scripts.case_eval.complaint_diff import strip_marks
from scripts.case_eval.scoring import _TO_FILL, REVIEW_FIELD_KEYS, _blank

# 合同类型是系统归的类，文书里不写它；「安装合同」几个字只是碰巧出现在合同名称里
_KEYS = tuple(key for key in REVIEW_FIELD_KEYS if key != "contract_type")
_THOUSANDS_RE = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
_NUMBER_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(万)?")
_GAP = "\ue000"  # 对齐时把【待补充】当成一个字


def _plain(text: str) -> str:
    """全角转半角，去掉千分位：去掉后「300」不会在「1,300」里命中。"""
    return _THOUSANDS_RE.sub("", unicodedata.normalize("NFKC", text))


def _amounts(text: str) -> set[Decimal]:
    return {Decimal(number) * (10000 if wan else 1) for number, wan in _NUMBER_RE.findall(text)}


def _contains(text: str, key: str, value: Any) -> bool:
    """文字里有没有这个值。金额、日期、台数、条款号按等价写法比，与回原文核对用的是同一套（anchoring）。"""
    if anchor_value(value, text, field_value_kind(key)).hit:
        return True
    raw = str(value)
    return _is_amount_value(raw) and not _amounts(_plain(raw)).isdisjoint(_amounts(text))


def _values(node: Any) -> list[Any]:
    """字段里要逐个找的值：联系人是各人的姓名、电话，其余就是取值本身；空的不算。"""
    if isinstance(node, list):
        parts = [person.get(sub) for person in node if isinstance(person, dict) for sub in ("name", "phone")]
        return [value for part in parts for value in _values(part)]
    value = node.get("value") if isinstance(node, dict) else node
    return [] if _blank(value) else [value]


def maybe_edited(final: dict[str, Any], system_text: str, draft_text: str) -> list[str]:
    """
    「可能在 Word 里改过」的字段：律师最终确认的取值（final）写在系统全文里，定稿里却没有了。
    联系人有一项不见了就算。
    """
    system, draft = _plain(strip_marks(system_text)), _plain(draft_text)
    out = []
    for key in _KEYS:
        values = _values(final.get(key))
        if (
            values
            and all(_contains(system, key, value) for value in values)
            and not all(_contains(draft, key, value) for value in values)
        ):
            out.append(key)
    return out


def maybe_filled(final: dict[str, Any], system_text: str, draft_text: str) -> list[str]:
    """
    「可能已补填」的字段：系统全文里它的【待补充】在定稿里没有了（整句删掉的也算）；写了几处的，有一处没有了就算。
    是哪个字段要用 final 重推一遍才知道：调用时原告信息表与日期须是生成那天的。重推出来的那几行与全文不同
    （模板后来改过），认不出是哪个字段，不提示。
    """
    if _gap_lines(render_complaint(final, mark_fills=True)) != _gap_lines(system_text):
        return []
    keys = [key for key, text in placeholder_texts(final) for _ in range(text.count(_TO_FILL))]
    kept = _kept_gaps(strip_marks(system_text), draft_text)
    return list(dict.fromkeys(key for key, still in zip(keys, kept) if not still))


def _gap_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if _TO_FILL in line]


def _kept_gaps(system_text: str, draft_text: str) -> list[bool]:
    """系统全文里每一处【待补充】在定稿里还在不在：两份逐字对齐，看它有没有对上。"""
    system, draft = (re.sub(r"[ \t\u3000]+", "", t).replace(_TO_FILL, _GAP) for t in (system_text, draft_text))
    if _GAP not in draft:  # 一处都不剩；传成别的长文书的多半在这里就结束，不用逐字对齐
        return [False] * system.count(_GAP)
    kept: set[int] = set()
    for start, _, size in difflib.SequenceMatcher(a=system, b=draft, autojunk=False).get_matching_blocks():
        kept.update(range(start, start + size))
    return [i in kept for i, char in enumerate(system) if char == _GAP]
