# 律师在断点处的答案（#598）：补充材料、改选本案合同（#640）后从头重跑，问题与候选值都没变的断点沿用上次的答案，有变化的重新问，并给出律师之前定的值。
# 答案按先后存在会话登记里（checkpoint.run_meta.answers）：[{"pending": 当时的断点, "answers": {字段 key: 取值}}, …]。
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.services.contract_choice import PENDING_KIND, answer_text, contract_set

Answers = list[dict[str, Any]]


def _question(pending: Mapping[str, Any]) -> tuple:
    """
    断点问的是什么。候选只比值，来源文字、来源字段不算：同一个值换了出处，律师要定的事没变。
    问本案是哪份合同的（#635），只看是不是同样几份合同：认不准的原因变了（如换了审批表），要定的事没变。
    """
    if pending.get("kind") == PENDING_KIND:
        return PENDING_KIND, contract_set(pending["contracts"])
    options = pending.get("field_options") or {}
    return (
        pending.get("kind"),
        pending.get("question"),
        list(pending.get("options") or []),
        list(pending.get("field_keys") or []),
        {key: [c.get("value") for c in candidates] for key, candidates in options.items()},
    )


def kept_answer(pending: Mapping[str, Any], answers: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """上次对同一个断点的答案；没问过、有任何变化、或断点问的字段没有答全（with_answer 去掉了几栏）的为 None。"""
    asked = _question(pending)
    keys = set(pending.get("field_keys") or [])
    for entry in reversed(answers):
        if _question(entry["pending"]) == asked:
            return dict(entry["answers"]) if keys <= set(entry["answers"]) else None
    return None


def with_answer(
    answers: Sequence[Mapping[str, Any]], pending: Mapping[str, Any], given: Mapping[str, Any]
) -> Answers:
    """
    加上这一次的答案，去掉它取代的：同一类断点、问的字段有重叠。台数、质保金这类确认断点先问，冲突断点最后才问，可能问到同一栏：
    确认断点重新答过后，旧的冲突答案里那几栏不再算数，冲突断点要重新问，不能沿用旧答案盖住刚答的。反过来不去：冲突断点的答案本来就
    接在确认断点之后，确认断点的问题没变时照样沿用。
    """
    keys = set(pending.get("field_keys") or [])
    kept = []
    for e in answers:
        if keys & set(e["pending"].get("field_keys") or []):
            if e["pending"].get("kind") == pending.get("kind"):
                continue
            if e["pending"].get("kind") == "conflict":
                e = {**e, "answers": {k: v for k, v in e["answers"].items() if k not in keys}}
        kept.append(dict(e))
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
            value = answer_text(given[0]) if isinstance(given[0], dict) else given[0]
            found[key] = "" if value is None else str(value).strip()
    return found
