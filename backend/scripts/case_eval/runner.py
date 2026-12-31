# eval 跑单个案件：与网页同一条链路（parse_file → run_analyze → 断点 run_resume → 渲染起诉状），
# 只是不经过浏览器；断点按 expected.json 的 decisions 作答，再与标准字段逐项比对。
from __future__ import annotations

import io
import json
import os
import time
from contextlib import nullcontext
from datetime import date
from typing import Any
from unittest import mock

from starlette.datastructures import UploadFile

from app.agent.graph import get_graph
from app.agent.runner import run_analyze, run_resume
from app.services import branch_registry, derived_fields
from app.services.complaint_readiness import conflict_keys
from app.services.complaint_renderer import render_complaint, rendered_paragraph
from app.services.contract_choice import CONTRACT_CHOICE_KEY, PENDING_KIND, UNSURE
from app.services.file_parser import parse_file, parse_pdf_piece
from scripts.case_eval.cache import ReplayCache, patched
from scripts.case_eval.context_length import case_groups
from scripts.case_eval.draft_export import review_status
from scripts.case_eval.judge import JUDGE_MODEL, call_judge, judge_results
from scripts.case_eval.judge_rubrics import JUDGE_PARAGRAPH_KEYS
from scripts.case_eval.scoring import (
    score_case,
    summarize,
    summarize_causes,
    summarize_quality,
)
from scripts.case_eval.tracing import NoopTracer, Tracing

MATERIAL_EXTS = (".pdf", ".docx", ".doc")
MAX_RESUMES = 6  # 断点轮数上限：正常案件 0–2 次，超过说明在原地打转


def load_expected(case_dir: str) -> dict[str, Any]:
    with open(os.path.join(case_dir, "expected.json"), encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data.get("fields"), dict) or not data["fields"]:
        raise ValueError("expected.json 缺少 fields")
    return data


def list_materials(case_dir: str, order: list[str] | None = None) -> list[str]:
    """
    材料按文件名排序；expected.json 给了 material_order（线上案件快照导出：律师上传的顺序）时按它排。
    材料在提示词里按这个顺序排列，顺序不同录下的调用就对不上。
    """
    folder = os.path.join(case_dir, "materials")
    names = sorted(n for n in os.listdir(folder) if n.lower().endswith(MATERIAL_EXTS))
    if not names:
        raise ValueError("materials/ 下没有 PDF / Word 文件")
    if order:
        rank = {n: i for i, n in enumerate(order)}
        names.sort(key=lambda n: (rank.get(n, len(rank)), n))
    return [os.path.join(folder, n) for n in names]


async def _parse(path: str, material_types: dict[str, Any]) -> dict[str, Any]:
    """律师定了类型的 PDF（material_types）不再认类型：拆出的扫描件线上没有识别过首页，认类型要 OCR 就会缓存未命中。"""
    with open(path, "rb") as fh:  # noqa: ASYNC230 离线 eval 脚本顺序处理各案件，读取本地案卷文件的阻塞可接受
        data = fh.read()
    name = os.path.basename(path)
    if name in material_types and name.lower().endswith(".pdf"):
        return await parse_pdf_piece(name, data, material_types[name])
    return await parse_file(UploadFile(file=io.BytesIO(data), filename=name))


def _pause_record(pending: Any, answered: dict[str, Any]) -> dict[str, Any]:
    question = (pending.question or "").strip()
    return {
        "kind": pending.kind,
        "field_keys": list(pending.field_keys),
        "question": question.splitlines()[0][:120] if question else "",
        "answered": answered,
        "unanswered": [k for k in pending.field_keys if k not in answered],
    }


async def _final_files(run_id: str) -> list[dict[str, Any]]:
    """分析结束时图状态里的材料：含 OCR 补读出的逐页文字，核对来源要在这里面回原文找。"""
    graph = await get_graph()
    snapshot = await graph.aget_state({"configurable": {"thread_id": run_id}})
    return list((snapshot.values or {}).get("files") or [])


def _answers(pending: Any, expected: dict[str, Any], decisions: dict[str, Any], index: int) -> dict[str, Any]:
    """
    断点处的回答。expected.json 有 decision_rounds（线上案件快照导出：律师每一轮的原样回答）时，
    第 index 次断点用第 index 轮、原样提交（同一字段多轮回答不同也能按当时回放，#160 评审）；
    否则按 decisions（{字段: 取值}）取这个断点问到的字段。没有答案返回空。

    「本案是哪份合同」断点（#635）单独取，不算在 index 里：两处都没写的按「不确定」答，结果与没有这个断点时一样，
    升级前导出的案卷里也没有这一轮。
    """
    rounds = expected.get("decision_rounds")
    if CONTRACT_CHOICE_KEY in pending.field_keys:
        written = [decisions, *(rounds or [])]
        answer = next((r[CONTRACT_CHOICE_KEY] for r in written if CONTRACT_CHOICE_KEY in r), {"choice": UNSURE})
        return {CONTRACT_CHOICE_KEY: answer}
    if rounds is not None:
        rounds = [r for r in rounds if CONTRACT_CHOICE_KEY not in r]
        return dict(rounds[index]) if index < len(rounds) else {}
    return {k: decisions[k] for k in pending.field_keys if k in decisions}


def _apply_material_overrides(files: list[dict[str, Any]], expected: dict[str, Any]) -> list[dict[str, Any]]:
    """
    expected.json 里线上案件快照导出的材料信息：material_types（{文件名: 类型}）是律师在上传页改过、或拆分时定的类型，
    按律师的来；material_origins（{文件名: 合并文件名与页码}）是拆出的材料，同线上一样带 origin。
    """
    types = expected.get("material_types") or {}
    origins = expected.get("material_origins") or {}
    return [
        {
            **f,
            "identified_type": types.get(f["filename"], f["identified_type"]),
            **({"origin": origins[f["filename"]]} if f["filename"] in origins else {}),
        }
        for f in files
    ]


def _branch_table(case_dir: str):
    """案件目录自带 branch_info.json（线上案件快照导出的当时那份原告信息表）时用它，否则用全局那份。"""
    path = os.path.join(case_dir, "branch_info.json")
    if not os.path.isfile(path):
        return nullcontext()
    return mock.patch.object(branch_registry, "BRANCH_INFO_PATH", path)


def _as_of(expected: dict[str, Any]):
    """expected.json 的 as_of（「2025-03-01」）：按这一天当作生成日（质保期是否届满、暂计日等），
    让真实案卷按律师起诉当时判分、虚构案卷不随日子过去而变；没写就是今天。"""
    raw = expected.get("as_of")
    if not raw:
        return nullcontext()
    day = date.fromisoformat(raw)
    return mock.patch.object(derived_fields, "_today", lambda: day)


async def run_case(case_dir: str, mode: str = "replay", strict: bool = False,
                   tracing: Tracing | None = None) -> dict[str, Any]:
    """跑一个案件，返回结果（含逐字段结论、断点、调用统计、生成的起诉状）。出错不抛，记在 error。
    tracing：开了 --langfuse 时，这个案件记成一条 Langfuse trace（tracing.py）。"""
    name = os.path.basename(os.path.normpath(case_dir))
    result: dict[str, Any] = {"case": name, "error": None}
    started = time.monotonic()
    cache = ReplayCache(os.path.join(case_dir, "cache"), mode=mode, strict=strict)
    with tracing.case(name, {"mode": mode, "strict": strict}) if tracing else nullcontext(NoopTracer()) as tracer:
        cache.tracer = tracer
        await _run(case_dir, cache, result)
        tracer.finish(result)
    result["stats"] = cache.stats.as_dict()
    # LLM 输入长度与逐字段打分的对照（context_length.py）：只有长度、计数与字段 key，不影响打分与基线
    result["llm_inputs"] = list(cache.calls)
    result["context_length"] = case_groups(cache.calls, result.get("results") or []) if not result["error"] else {}
    if status := review_status(case_dir):  # 只有线上导出的案卷才有；只在报告里列出，不影响打分
        result["final_draft"] = status
    result["duration_s"] = round(time.monotonic() - started, 1)
    return result


async def _run(case_dir: str, cache: ReplayCache, result: dict[str, Any]) -> None:
    name = result["case"]
    try:
        expected = load_expected(case_dir)
        result["title"] = expected.get("title") or name
        decisions: dict[str, Any] = expected.get("decisions") or {}
        with patched(cache), _as_of(expected), _branch_table(case_dir):
            paths = list_materials(case_dir, expected.get("material_order"))
            types = expected.get("material_types") or {}
            files = _apply_material_overrides([await _parse(p, types) for p in paths], expected)
            result["materials"] = [
                {"filename": f["filename"], "type": f["identified_type"], "scanned": f["is_scanned"]}
                for f in files
            ]
            # 联网查询目前是占位实现；默认关掉，免得将来接入后结果随查询时间变化。线上案件快照导出的案卷
            # 按律师当时的选择（expected.json 的 internet_allowed）：它会写进提示词，不一致录下的调用就对不上
            case = await run_analyze(files, internet_allowed=bool(expected.get("internet_allowed", False)))
            pauses: list[dict[str, Any]] = []
            while case.pending and len(pauses) < MAX_RESUMES:
                index = sum(p["kind"] != PENDING_KIND for p in pauses)
                answered = _answers(case.pending, expected, decisions, index)
                pauses.append(_pause_record(case.pending, answered))
                if not answered:
                    break  # expected.json 没给这个断点的答案：停在断点（记为 stuck），不提交空决定
                case = await run_resume(case.run_id, answered)
        result["pauses"] = pauses
        result["stuck"] = case.pending is not None  # 轮数用完仍在断点
        fields = case.extracted_fields
        result["readiness"] = case.readiness
        # 提醒类校验（needs_review：橙色提醒、不算冲突）：expected.json 的 reminders 列出应出现的，
        # 缺了基线门槛就失败（字段打分看不到提醒，#171 评审）
        result["reminders"] = sorted(
            {v.get("key") for v in case.validations or [] if isinstance(v, dict) and v.get("needs_review")}
        )
        result["missing_reminders"] = [k for k in expected.get("reminders") or [] if k not in result["reminders"]]
        result["fields"] = fields
        with _as_of(expected), _branch_table(case_dir):
            result["complaint"] = render_complaint(fields)
            paragraphs = {k: rendered_paragraph(fields, k) for k in JUDGE_PARAGRAPH_KEYS}
        scored = score_case(
            expected["fields"], fields, await _final_files(case.run_id), conflict_keys(case.validations)
        )
        # 规则拼接的句子交给 LLM 裁判（#90）：结论单独列出，不改变上面的打分
        await judge_results(scored, cache.wrap_judge(call_judge, JUDGE_MODEL), paragraphs=paragraphs)
        result["results"] = [r.as_dict() for r in scored]
        result["summary"] = summarize(scored)
        result["quality"] = summarize_quality(scored)
        result["causes"] = summarize_causes(scored)
    except Exception as exc:  # noqa: BLE001 — 一个案件出错不影响其他案件
        result["error"] = f"{type(exc).__name__}: {exc}"
