# eval 的 LLM 输入长度统计：回放时记下每次调用送进去的上下文有多长，与逐字段打分关联，
# 看抽取准确率是否随输入长度下降（为「条款抽取只送条款所在页 / 按材料拆分抽取」提供依据）。
#
# 保密：只记节点名、提示词模板名、字符数、估算 token、拼进去的文件数 / 页数、字段 key 与打分，
# 不记提示词原文、文件名或字段取值（与运行日志同一约束）。
#
# 归因是近似的：条款类字段（nodes._ALL_CLAUSE_KEYS）对应条款抽取调用（本案没有条款抽取时对应字段抽取），
# 字段抽取提示词要求输出的其余字段对应字段抽取调用；字段之后可能被规则、工商信息、律师决定或条款抽取覆盖，
# 这里不区分。一组对应多次调用时取最长的那次。规则推导字段（不在抽取提示词的输出里）不计入。
from __future__ import annotations

import functools
import re
from typing import Any

from app.agent.nodes import _ALL_CLAUSE_KEYS
from app.services.llm_client import CJK_CHARS
from app.services.prompt_loader import read_template
from scripts.case_eval.scoring import CORRECT, MISSING, WRONG
from scripts.prompt_length_report import EST_CJK_WEIGHT, EST_OTHER_WEIGHT, estimate_from_counts, percentile

EXTRACT_PROMPT = "prompt-a-extract.md"
CLAUSES_PROMPT = "prompt-a-clauses.md"
CLAUSE_KEYS = frozenset(_ALL_CLAUSE_KEYS)

# 字段组 key → 报告里的说明
GROUP_EXTRACT = "extract"
GROUP_CLAUSES = "clauses"
GROUP_CLAUSES_VIA_EXTRACT = "clauses_via_extract"
GROUP_LABELS = {
    GROUP_EXTRACT: "其余抽取字段 ↔ 字段抽取",
    GROUP_CLAUSES: "条款字段 ↔ 条款抽取",
    GROUP_CLAUSES_VIA_EXTRACT: "条款字段 ↔ 字段抽取（本案无条款抽取）",
}

# 估算 token 的口径：DeepSeek 文档的换算，中文字符 ≈ 0.6 token，其他字符（英文、数字、符号、空白）≈ 0.3 token；
# 系数在 prompt_length_report（线上日志据此对照真实 token 校准），中文字符正则与线上 llm_call 共用
TOKEN_RULE = (
    f"估算 token = 中文字符 × {EST_CJK_WEIGHT} + 其他字符 × {EST_OTHER_WEIGHT}（DeepSeek 文档的粗略换算，不是真实分词）"
)
_FILE_MARK = re.compile(r"【文件：")  # build_combined_text 给每份材料加的标记
_PAGE_MARK = re.compile(r"【第\d+页】")  # 条款抽取给每页 OCR 文字加的标记
_OUTPUT_KEY = re.compile(r'^\s*"([a-z_]+)"\s*:\s*[\[{]', re.M)

# 分档（估算 token 的上界，不含）：最后一档为 ≥ 最后一个上界
BUCKETS = (4000, 8000, 16000, 32000, 64000)


def estimate_tokens(text: str) -> int:
    return estimate_from_counts(len(text), len(CJK_CHARS.findall(text)))


@functools.lru_cache(maxsize=None)
def _template_marks(template: str) -> tuple[int, int]:
    """模板原文里自带的标记数（如抽取提示词说明里写着「【文件：...】」），数标记时要扣掉。"""
    try:
        text = read_template(template)
    except FileNotFoundError:
        return 0, 0
    return len(_FILE_MARK.findall(text)), len(_PAGE_MARK.findall(text))


@functools.lru_cache(maxsize=None)
def extract_output_keys() -> frozenset[str]:
    """字段抽取提示词要求输出的顶层字段 key（按模板里的输出 JSON 读，提示词改了自动跟上）。"""
    return frozenset(_OUTPUT_KEY.findall(read_template(EXTRACT_PROMPT)))


def measure_call(messages: list[dict], node: str | None, prompt_tag: str | None, json_mode: bool) -> dict[str, Any]:
    """一次 LLM 调用的长度记录：只有长度与计数，不含原文。prompt_tag 为运行日志的「文件名@哈希」。"""
    text = "".join(str(m.get("content") or "") for m in messages)
    template = (prompt_tag or "").partition("@")[0]
    tpl_files, tpl_pages = _template_marks(template) if template else (0, 0)
    return {
        "node": node or "",
        "prompt": template,
        "chars": len(text),
        "est_tokens": estimate_tokens(text),
        "files": max(0, len(_FILE_MARK.findall(text)) - tpl_files),
        "pages": max(0, len(_PAGE_MARK.findall(text)) - tpl_pages),
        "json_mode": json_mode,
    }


def _accuracy(c: int, w: int, m: int) -> float | None:
    return c / (c + w + m) if c + w + m else None


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:.0f}%"


def case_groups(calls: list[dict[str, Any]], results: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """
    一个案件的字段组与输入长度：{组: {calls, chars, est_tokens, files, pages, 正确, 错误, 缺失,
    wrong_keys, missing_keys}}。待定字段不计；没有对应调用或没有计分字段的组不出现。
    """
    extract_calls = [c for c in calls if c.get("prompt") == EXTRACT_PROMPT]
    clause_calls = [c for c in calls if c.get("prompt") == CLAUSES_PROMPT]
    other_keys = extract_output_keys() - CLAUSE_KEYS
    plan = [(GROUP_EXTRACT, other_keys, extract_calls)]
    if clause_calls:
        plan.append((GROUP_CLAUSES, CLAUSE_KEYS, clause_calls))
    else:
        plan.append((GROUP_CLAUSES_VIA_EXTRACT, CLAUSE_KEYS, extract_calls))
    out: dict[str, dict[str, Any]] = {}
    for group, keys, used in plan:
        scored = [r for r in results if r.get("key") in keys and r.get("verdict") in (CORRECT, WRONG, MISSING)]
        if not used or not scored:
            continue
        longest = max(used, key=lambda c: c["est_tokens"])
        out[group] = {
            "calls": len(used),
            "chars": longest["chars"],
            "est_tokens": longest["est_tokens"],
            "files": longest["files"],
            "pages": longest["pages"],
            CORRECT: sum(1 for r in scored if r["verdict"] == CORRECT),
            WRONG: sum(1 for r in scored if r["verdict"] == WRONG),
            MISSING: sum(1 for r in scored if r["verdict"] == MISSING),
            "wrong_keys": sorted(r["key"] for r in scored if r["verdict"] == WRONG),
            "missing_keys": sorted(r["key"] for r in scored if r["verdict"] == MISSING),
        }
    return out


def bucket_label(tokens: int) -> str:
    low = 0
    for high in BUCKETS:
        if tokens < high:
            return f"{low // 1000}k–{high // 1000}k" if low else f"<{high // 1000}k"
        low = high
    return f"≥{low // 1000}k"


def _bucket_order(label: str) -> int:
    labels = [bucket_label(0)] + [bucket_label(b) for b in BUCKETS]
    return labels.index(label)


def by_length(cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """跨案件按字段组 × 输入长度分档汇总：[{group, bucket, cases, 正确, 错误, 缺失, accuracy}]。"""
    agg: dict[tuple[str, str], dict[str, Any]] = {}
    for c in cases:
        for group, g in (c.get("context_length") or {}).items():
            row = agg.setdefault((group, bucket_label(g["est_tokens"])), {"cases": 0, CORRECT: 0, WRONG: 0, MISSING: 0})
            row["cases"] += 1
            for k in (CORRECT, WRONG, MISSING):
                row[k] += g[k]
    order = list(GROUP_LABELS)
    rows = [
        {"group": group, "bucket": bucket, **row, "accuracy": _accuracy(row[CORRECT], row[WRONG], row[MISSING])}
        for (group, bucket), row in agg.items()
    ]
    rows.sort(key=lambda r: (order.index(r["group"]) if r["group"] in order else len(order),
                             _bucket_order(r["bucket"])))
    return rows


def by_prompt(cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """跨案件按节点 / 提示词汇总调用长度分布：条数、估算 token 的 P50 / P90 / 最大，字符、文件、页的最大值。"""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for c in cases:
        for call in c.get("llm_inputs") or []:
            groups.setdefault((call["node"], call["prompt"]), []).append(call)
    rows = []
    for (node, prompt), calls in groups.items():
        tokens = [x["est_tokens"] for x in calls]
        rows.append({
            "node": node, "prompt": prompt, "count": len(calls),
            "p50": percentile(tokens, 50), "p90": percentile(tokens, 90), "max": max(tokens),
            "max_chars": max(x["chars"] for x in calls),
            "max_files": max(x["files"] for x in calls), "max_pages": max(x["pages"] for x in calls),
        })
    rows.sort(key=lambda r: r["p90"], reverse=True)
    return rows


def summary(cases: list[dict[str, Any]]) -> dict[str, Any]:
    """写进 results.json 的跨案件汇总（每案明细在各案件的 llm_inputs / context_length 里）。"""
    return {"token_rule": TOKEN_RULE, "by_prompt": by_prompt(cases), "by_length": by_length(cases)}


def render_section(cases: list[dict[str, Any]]) -> list[str]:
    """report.md 的「LLM 输入长度与准确率」一节：只有长度、计数、字段 key 与打分。"""
    lines = ["## LLM 输入长度与准确率", ""]
    lines += [
        f"口径：输入长度为每次调用的提示词全文（模板 + 拼入的材料）字符数；{TOKEN_RULE}。"
        "文件数 / 页数数的是拼进去的「【文件：」「【第N页】」标记（已扣掉模板自带的）。"
        "严格回放只覆盖 agent 实际发出的调用（eval 不生成校验说明，prompt-a-validate 不在其中）。",
        "",
        "### 各提示词的输入长度",
        "",
        "| 节点 | 提示词 | 调用次数 | 估算 token P50 | P90 | 最大 | 字符最大 | 文件最多 | 页最多 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    prompts = by_prompt(cases)
    lines += [
        f"| {r['node'] or '—'} | {r['prompt'] or '（未知）'} | {r['count']} | {r['p50']} | {r['p90']} | "
        f"{r['max']} | {r['max_chars']} | {r['max_files']} | {r['max_pages']} |"
        for r in prompts
    ] or ["| 无调用记录 | | | | | | | | |"]
    lines += [
        "",
        "### 按输入长度分档的准确率",
        "",
        "| 字段组 | 输入长度（估算 token） | 案件数 | 正确 | 错误 | 缺失 | 准确率 |",
        "|---|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {GROUP_LABELS.get(r['group'], r['group'])} | {r['bucket']} | {r['cases']} | {r[CORRECT]} | "
        f"{r[WRONG]} | {r[MISSING]} | {_pct(r['accuracy'])} |"
        for r in by_length(cases)
    ] or ["| 无 | | | | | | |"]
    lines += [
        "",
        "### 每案明细",
        "",
        "| 案件 | 字段组 | 调用次数 | 字符 | 估算 token | 文件 | 页 | 正确 | 错误 | 缺失 | 准确率 | 错误 / 缺失字段 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for c in cases:
        for group, g in (c.get("context_length") or {}).items():
            bad = [f"`{k}`（错）" for k in g["wrong_keys"]] + [f"`{k}`（缺）" for k in g["missing_keys"]]
            lines.append(
                f"| {c['case']} | {GROUP_LABELS.get(group, group)} | {g['calls']} | {g['chars']} | "
                f"{g['est_tokens']} | {g['files']} | {g['pages']} | {g[CORRECT]} | {g[WRONG]} | {g[MISSING]} | "
                f"{_pct(_accuracy(g[CORRECT], g[WRONG], g[MISSING]))} | {'、'.join(bad) or '—'} |"
            )
    lines += [
        "",
        "局限：字段与调用的对应是近似的——条款字段在有条款抽取的案件里也可能来自字段抽取（条款抽取只补缺），"
        "合同为准的字段（签约日期、合同名称、甲乙方等）可能被条款抽取覆盖却仍算在字段抽取组，"
        "主体信息还可能被原告信息表 / 工商信息改写；一组对应多次调用时取最长的那次；"
        "规则推导的字段（不在字段抽取提示词的输出里）不计入。估算 token 只用于分档比较，真实 token 看线上运行日志"
        "（scripts/prompt_length_report.py）。案件少、长度集中时分档结论没有统计意义。",
        "",
    ]
    return lines
