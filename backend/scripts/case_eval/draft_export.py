# 导出 eval 案卷时带上的定稿部分（#454）。读定稿见 app/services/final_draft.py，写进案件目录见 snapshot_export.py。
#
# 案件目录里多出的文件（含当事人信息，文件名统一以 final_draft 开头，.gitignore 里挡着）：
#   final_draft.docx        定稿原文件
#   final_draft.txt         定稿的文字：按接受全部修订算，不含批注
#   final_draft_system.txt  定稿所对应的那一次生成的系统全文，带 ⟦⟧、待核实等标注
#   final_draft_diff.md     字段提示与逐句差异
# 标记「未修改」的只有系统全文；没交过的一个都没有。
# snapshot.json 的 final_draft 一项记核对状态、交上的时间和提示了哪些字段。
from __future__ import annotations

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest import mock

from app import config
from app.services import branch_registry, derived_fields, final_draft
from app.services.complaint_renderer import render_complaint
from app.services.docx_check import docx_text
from scripts.case_eval.complaint_diff import render
from scripts.case_eval.draft_hints import maybe_edited, maybe_filled
from scripts.case_eval.scoring import _actual, _blank

DOCX, TEXT, SYSTEM, DIFF = "final_draft.docx", "final_draft.txt", "final_draft_system.txt", "final_draft_diff.md"
FILES = (DOCX, TEXT, SYSTEM, DIFF)

# 核对状态：标准答案有多可靠
NONE = "没有定稿"
UNMODIFIED = "未修改"
TO_REVIEW = "待核对"
REVIEWED = "已核对"  # 只由维护者改完标准答案后手工标

_CST = timezone(timedelta(hours=8))


class SkipCase(ValueError):
    """这个案件不导出。说明会原样打印，只写案件编号、目录和怎么办，不带材料文件名和取值。"""


def review_status(case_dir: str) -> str | None:
    """
    案卷的核对状态；不是线上导出的、或导出时还没有这一项的为 None。这一项由人手工改：认不出的写法、
    改坏了的文件都当「待核对」，在报告里列出来，不让案件跑不了。
    """
    try:
        with open(os.path.join(case_dir, "snapshot.json"), encoding="utf-8") as fh:
            meta = json.load(fh)
        if "final_draft" not in meta:
            return None
        status = meta["final_draft"]["status"]
    except FileNotFoundError:
        return None
    except (ValueError, KeyError, TypeError):
        return TO_REVIEW
    return status if status in (NONE, UNMODIFIED, REVIEWED) else TO_REVIEW


def _same_answers(fields: dict[str, Any], final: dict[str, Any]) -> bool:
    """案卷的标准答案（expected.json 的 fields）是不是交上定稿时律师确认的那些取值；两边都空的不比。"""
    answers = {key: spec.get("value") if isinstance(spec, dict) else spec for key, spec in fields.items()}
    confirmed = {key: _actual(key, node)[0] for key, node in final.items()}
    return {k: v for k, v in answers.items() if not _blank(v)} == {k: v for k, v in confirmed.items() if not _blank(v)}


def collect(case: dict[str, Any], run_id: str, fields: dict[str, Any]) -> tuple[dict[str, bytes], dict[str, Any]]:
    """
    一个案件要写的定稿文件（文件名 → 内容），和 snapshot.json 的 final_draft 一项。fields 是案卷 expected.json 的标准答案。
    定稿、系统全文与最终字段都用交上时记下的那一份：之后重新生成过，case.json 里的已经不是它所对应的了。
    """
    try:
        draft = final_draft.load_draft(run_id)
    except FileNotFoundError:  # 读到记录之后、读文件之前，律师重新交了或撤回了
        raise SkipCase(f"{run_id}：律师正在重新提交或撤回定稿，请稍后再导出") from None
    if draft is None:
        return {}, {"status": NONE}
    record, content = draft
    final, warnings = record["final"], []
    # 标记「未修改」说的是当时那一份：标准答案与那一份不同的，仍要核对
    same = _same_answers(fields, final)
    if not same:
        warnings.append("标准答案与交上定稿时的字段不同：律师之后又改过字段、重新生成过，或标准答案已人工改过")
    info: dict[str, Any] = {
        "status": UNMODIFIED if content is None and same else TO_REVIEW,
        "submitted_at": datetime.fromtimestamp(record["at"], _CST).isoformat(),
        "maybe_edited": [],
        "maybe_filled": [],
        "warnings": warnings,
    }
    with _as_generated(case, record) as own_table:
        system_text = _system_text(record)
        if record.get("system_text") is None:
            warnings.append(
                "没有系统当时的全文（定稿功能打开之前生成的），已按现在的模板重新生成：差异里可能混有模板后来的改动"
            )
            if not own_table:
                warnings.append("当时的原告信息表已不在，重新生成时用的是现在那份：差异里可能混有原告信息表后来的改动")
        files = {SYSTEM: system_text.encode("utf-8")}
        if content is None:
            return files, info
        text = docx_text(DOCX, content)
        info["maybe_edited"] = maybe_edited(final, system_text, text)
        info["maybe_filled"] = maybe_filled(final, system_text, text)
    diff = _hints(info, final) + render(text, system_text)
    return files | {DOCX: content, TEXT: text.encode("utf-8"), DIFF: diff.encode("utf-8")}, info


def edited_in_word(case: dict[str, Any], record: dict[str, Any], content: bytes) -> list[str]:
    """
    只要「可能在 Word 里改过」的字段（抽取质量报告用，#455），与 collect() 的是同一个判断。
    不算逐句差异：句子很多的文件要算很久，统计用不到。
    """
    with _as_generated(case, record):
        return maybe_edited(record["final"], _system_text(record), docx_text(DOCX, content))


def _system_text(record: dict[str, Any]) -> str:
    """定稿所对应的那一次生成的系统全文；没存的按现在的模板重新生成，要在 _as_generated 里调用。"""
    text = record.get("system_text")
    return render_complaint(record["final"], mark_fills=True) if text is None else text


@contextmanager
def _as_generated(case: dict[str, Any], record: dict[str, Any]) -> Iterator[bool]:
    """
    重推派生字段时，日期按定稿所对应的那次生成；原告信息表按这个案件最近一次生成的（快照只记这一份，
    交定稿之后又生成过的，可能不是当时那份）。表没存下、或已过保留期的，用现在那份，返回 False。
    """
    day = datetime.fromtimestamp(record["generated_at"], _CST).date()
    table = os.path.join(config.SNAPSHOT_DIR, "branch", f"{case.get('branch_table')}.json")
    stored = os.path.exists(table)
    if not stored:
        table = branch_registry.BRANCH_INFO_PATH
    with (
        mock.patch.object(derived_fields, "_today", lambda: day),
        mock.patch.object(branch_registry, "BRANCH_INFO_PATH", table),
    ):
        yield stored


def _hints(info: dict[str, Any], final: dict[str, Any]) -> str:
    """差异文件开头的字段提示；取值是交上定稿时的，之后重新生成过的与标准答案可能不同。"""

    def cell(key: str) -> str:
        value, _ = _actual(key, final.get(key))
        return "（空）" if value is None else " ".join(str(value).split()).replace("|", "｜")

    rows = [
        f"| `{key}` | {label} | {cell(key)} |"
        for label, keys in (("可能在 Word 里改过", info["maybe_edited"]), ("可能已补填", info["maybe_filled"]))
        for key in keys
    ]
    lines = [
        "# 字段提示",
        "",
        "由代码按文字比对得出，只供核对标准答案时参考；没有提示的不等于没改，以下面的逐句差异为准。",
        "",
        *[f"> ⚠️ {w}\n" for w in info["warnings"]],
        *(["| 字段 | 提示 | 系统稿里的取值 |", "|---|---|---|", *rows] if rows else ["没有要提示的字段。"]),
        "",
        "",
    ]
    return "\n".join(lines)
