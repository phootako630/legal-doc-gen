"""各节点 / 提示词的 LLM 输入长度分布（读运行日志的 llm_call，不含任何案件内容）。

用法（在 backend/ 目录下）：
    python scripts/prompt_length_report.py [运行日志路径] [--days 30]
日志路径默认取环境变量 RUN_LOG_PATH，未设置时为 data/run_log.jsonl；按天切分出的旧日志一并读取。
Docker 部署时：docker compose exec backend python scripts/prompt_length_report.py --days 30

统计口径：每条 llm_call（每次实际请求，含重试与备用模型）的 prompt_tokens（接口返回的真实输入 token），
按「节点 / 提示词模板」分组，列条数、P50、P90、最大值（最近秩法，取实际出现过的值）。
模板按文件名归并：同一模板改过几版（文件名后的哈希不同）合在一起，另列版本数。
没有 prompt_tokens 的记录（接口没返回用量）不计入分布，单列条数。
eval 回放时的估算长度与准确率对照见 scripts/case_eval/context_length.py。
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.usage_report import log_files  # noqa: E402

_NO_NODE = "（节点外）"  # 不在图节点里的调用（如旧版 /api/extract 路由）
_NO_PROMPT = "（未知）"


def percentile(values: list[int], q: float) -> int:
    """最近秩法分位数（q 取 0–100）：返回实际出现过的值，样本少时也不插值出不存在的长度。"""
    if not values:
        raise ValueError("没有数据")
    ordered = sorted(values)
    rank = max(1, math.ceil(q / 100 * len(ordered)))
    return ordered[rank - 1]


def summarize(lines: list[str], since: datetime | None) -> dict[tuple[str, str], dict[str, Any]]:
    """把日志行汇总为 {(节点, 提示词模板): {tokens: [...], versions: {...}, no_usage: n}}；坏行跳过。"""
    groups: dict[tuple[str, str], dict[str, Any]] = defaultdict(
        lambda: {"tokens": [], "versions": set(), "no_usage": 0}
    )
    for line in lines:
        try:
            rec = json.loads(line)
            ts = datetime.fromisoformat(rec["ts"])
        except (ValueError, KeyError, TypeError):
            continue
        if rec.get("event") != "llm_call" or (since is not None and ts < since):
            continue
        tag = str(rec.get("prompt") or "")
        template, _, version = tag.partition("@")
        g = groups[(rec.get("node") or _NO_NODE, template or _NO_PROMPT)]
        if version:
            g["versions"].add(version)
        tokens = rec.get("prompt_tokens")
        if isinstance(tokens, int):
            g["tokens"].append(tokens)
        else:
            g["no_usage"] += 1
    return dict(groups)


def render(groups: dict[tuple[str, str], dict[str, Any]]) -> str:
    """制表符分隔的表格，按 P90 从大到小排（最长的上下文排在最前）。"""
    header = "节点\t提示词\t条数\tP50\tP90\t最大\t版本数\t无用量记录"
    rows = []
    for (node, template), g in groups.items():
        t = g["tokens"]
        stats = (percentile(t, 50), percentile(t, 90), max(t)) if t else ("—", "—", "—")
        rows.append((stats[1] if t else -1, f"{node}\t{template}\t{len(t)}\t" + "\t".join(map(str, stats))
                     + f"\t{len(g['versions'])}\t{g['no_usage']}"))
    rows.sort(key=lambda r: r[0], reverse=True)
    return "\n".join([header] + [r[1] for r in rows])


def main() -> int:
    parser = argparse.ArgumentParser(description="各节点 / 提示词的 LLM 输入 token 分布")
    parser.add_argument("log", nargs="?", default=os.getenv("RUN_LOG_PATH") or "data/run_log.jsonl")
    parser.add_argument("--days", type=int, default=30, help="只看最近 N 天（默认 30；0 = 全部）")
    args = parser.parse_args()

    files = log_files(args.log)
    if not files:
        print(f"找不到运行日志：{args.log}")
        return 1
    since = datetime.now(timezone.utc) - timedelta(days=args.days) if args.days > 0 else None
    lines: list[str] = []
    for path in files:
        with open(path, encoding="utf-8") as f:
            lines.extend(f.read().splitlines())
    groups = summarize(lines, since)
    if not groups:
        print("这段时间没有 LLM 调用记录")
        return 0
    print("输入 token（prompt_tokens，接口返回的真实值）")
    print(render(groups))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
