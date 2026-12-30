# 律师在断点处的答案（#598）：补充材料后从头重跑，问题与候选值都没变的断点沿用上次的答案，有变化的重新问，并给出律师之前定的值。
# 答案按先后存在会话登记里（checkpoint.run_meta.answers）：[{"pending": 当时的断点, "answers": {字段 key: 取值}}, …]。
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

Answers = list[dict[str, Any]]


def _question(pending: Mapping[str, Any]) -> tuple:
    """断点问的是什么。候选只比值，来源文字、来源字段不算：同一个值换了出处，律师要定的事没变。"""
    options = pending.get("field_options") or {}
    return (
        pending.get("kind"),
        pending.get("question"),
        list(pending.get("options") or []),
        list(pending.get("field_keys") or []),
        {key: [c.get("value") for c in candidates] for key, candidates in options.items()},
    )


def kept_answer(pending: Mapping[str, Any], answers: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """上次对同一个断点的答案；没问过、或有任何变化的为 None。"""
    asked = _question(pending)
    for entry in reversed(answers):
        if _question(entry["pending"]) == asked:
            return dict(entry["answers"])
    return None


def with_answer(
    answers: Sequence[Mapping[str, Any]], pending: Mapping[str, Any], given: Mapping[str, Any]
) -> Answers:
    """加上这一次的答案，去掉它取代的：同一类断点、问的字段有重叠。"""
    keys = set(pending.get("field_keys") or [])
    kept = [
        dict(e)
        for e in answers
        if e["pending"].get("kind") != pending.get("kind") or not keys & set(e["pending"].get("field_keys") or [])
    ]
    return [*kept, {"pending": dict(pending), "answers": dict(given)}]


def previous_values(
    field_keys: Sequence[str], edits: Mapping[str, str], answers: Sequence[Mapping[str, Any]]
) -> dict[str, str]:
    """
    律师之前给这几栏定的值，以最后一次为准：审核页的修改（答过断点就会删掉，还在的都晚于答案），没有再看最近一次断点答案。
    没定过的不在里面，当时留空的为空串。
    """
    found: dict[str, str] = {}
    for key in field_keys:
        given = [edits[key]] if key in edits else [e["answers"][key] for e in reversed(answers) if key in e["answers"]]
        if given:
            found[key] = "" if given[0] is None else str(given[0]).strip()
    return found
