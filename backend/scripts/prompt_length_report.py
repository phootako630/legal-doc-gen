"""各节点 / 提示词的 LLM 输入长度分布（读运行日志的 llm_call，不含任何案件内容）。

用法（在 backend/ 目录下）：
    python scripts/prompt_length_report.py [运行日志路径] [--days 30]
日志路径默认取环境变量 RUN_LOG_PATH，未设置时为 data/run_log.jsonl；按天切分出的旧日志一并读取。
Docker 部署时：docker compose exec backend python scripts/prompt_length_report.py --days 30

统计口径：每条 llm_call（每次实际请求，含重试与备用模型）的 prompt_tokens（接口返回的真实输入 token），
按「节点 / 提示词模板」分组，列条数、P50、P90、最大值（最近秩法，取实际出现过的值）。
模板按文件名归并：同一模板改过几版（文件名后的哈希不同）合在一起，另列版本数。
没有 prompt_tokens 的记录（接口没返回用量）不计入分布，单列条数。

第二张表校准字符数与 token：llm_call 另记了本次请求的字符数（prompt_chars，含 JSON 模式补的系统指令）
与其中的中文字符数（prompt_cjk_chars），按「节点 / 提示词 / 模型」分组（DeepSeek 与备用模型分词不同，分开算），
列字符数分布、真实 token ÷ 字符数、真实 token ÷ eval 估算 token（中文 × 0.6 + 其他 × 0.3）的 P50 / 最小 / 最大，
另按模型汇总一行。真实 ÷ 估算 > 1 说明估算偏低、< 1 说明偏高。重试的请求输入相同，各算一条。
加字段之前的旧记录没有字符数，单列条数、不参与比值。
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
from typing import Any, Iterator, Sequence, TypeVar

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.usage_report import log_files  # noqa: E402

_NO_NODE = "（节点外）"  # 不在图节点里的调用（如旧版 /api/extract 路由）
_NO_PROMPT = "（未知）"
_NO_MODEL = "（未知）"
_ALL = "（全部）"
_Num = TypeVar("_Num", int, float)

# eval 估算 token 的系数（DeepSeek 文档的粗略换算）：中文字符 × 0.6 + 其他字符 × 0.3。
# case_eval/context_length.py 的估算引用这里，线上日志据此对照真实 token
EST_CJK_WEIGHT = 0.6
EST_OTHER_WEIGHT = 0.3
# 真实 ÷ 估算的 P50 落在 1 ± 这个比例内算「接近」
_CLOSE_BAND = 0.1


def estimate_from_counts(chars: int, cjk_chars: int) -> int:
    """按 eval 口径估算 token：中文字符 × 0.6 + 其他字符 × 0.3。"""
    return round(cjk_chars * EST_CJK_WEIGHT + (chars - cjk_chars) * EST_OTHER_WEIGHT)


def percentile(values: Sequence[_Num], q: float) -> _Num:
    """最近秩法分位数（q 取 0–100）：返回实际出现过的值，样本少时也不插值出不存在的长度。"""
    if not values:
        raise ValueError("没有数据")
    ordered = sorted(values)
    rank = max(1, math.ceil(q / 100 * len(ordered)))
    return ordered[rank - 1]


def _llm_calls(lines: list[str], since: datetime | None) -> Iterator[tuple[dict[str, Any], str, str, str]]:
    """逐条给出 (记录, 节点, 提示词模板, 模板版本)；只取时间范围内的 llm_call，坏行跳过。"""
    for line in lines:
        try:
            rec = json.loads(line)
            ts = datetime.fromisoformat(rec["ts"])
        except (ValueError, KeyError, TypeError):
            continue
        if rec.get("event") != "llm_call" or (since is not None and ts < since):
            continue
        template, _, version = str(rec.get("prompt") or "").partition("@")
        yield rec, rec.get("node") or _NO_NODE, template or _NO_PROMPT, version


def _count(value: Any) -> int | None:
    """日志里的计数字段：非负整数才算（bool 是 int 的子类，排除）。"""
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def summarize(lines: list[str], since: datetime | None) -> dict[tuple[str, str], dict[str, Any]]:
    """把日志行汇总为 {(节点, 提示词模板): {tokens: [...], versions: {...}, no_usage: n}}；坏行跳过。"""
    groups: dict[tuple[str, str], dict[str, Any]] = defaultdict(
        lambda: {"tokens": [], "versions": set(), "no_usage": 0}
    )
    for rec, node, template, version in _llm_calls(lines, since):
        g = groups[(node, template)]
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


def _new_calibration() -> dict[str, Any]:
    return {"chars": [], "ratios": [], "est_ratios": [], "cjk_shares": [], "no_chars": 0}


def summarize_calibration(lines: list[str], since: datetime | None) -> dict[tuple[str, str, str], dict[str, Any]]:
    """
    token ÷ 字符数的校准数据：{(节点, 提示词模板, 模型): {chars, ratios, est_ratios, cjk_shares, no_chars}}，
    另有 (（全部）, （全部）, 模型) 的按模型汇总。只统计有 prompt_tokens 的调用：
    有字符数的进比值（ratios = 真实 token ÷ 字符数，est_ratios = 真实 token ÷ 估算 token），没有的计 no_chars。
    """
    groups: dict[tuple[str, str, str], dict[str, Any]] = defaultdict(_new_calibration)
    for rec, node, template, _ in _llm_calls(lines, since):
        tokens = _count(rec.get("prompt_tokens"))
        if tokens is None:
            continue  # 没有用量：第一张表已单列
        model = str(rec.get("model") or _NO_MODEL)
        targets = (groups[(node, template, model)], groups[(_ALL, _ALL, model)])
        chars, cjk = _count(rec.get("prompt_chars")), _count(rec.get("prompt_cjk_chars"))
        if not chars:
            for g in targets:
                g["no_chars"] += 1
            continue
        for g in targets:
            g["chars"].append(chars)
            g["ratios"].append(tokens / chars)
            if cjk is not None and cjk <= chars:
                g["cjk_shares"].append(cjk / chars)
                est = estimate_from_counts(chars, cjk)
                if est > 0:
                    g["est_ratios"].append(tokens / est)
    return dict(groups)


def _spread(values: list[float], digits: int) -> list[str]:
    """P50 / 最小 / 最大，按位数格式化；没有数据时为三个「—」。"""
    if not values:
        return ["—"] * 3
    return [f"{v:.{digits}f}" for v in (percentile(values, 50), min(values), max(values))]


def estimate_verdict(est_ratios: list[float]) -> str:
    """按真实 ÷ 估算的 P50 判断 eval 估算偏高还是偏低。"""
    if not est_ratios:
        return "—"
    mid = percentile(est_ratios, 50)
    if mid > 1 + _CLOSE_BAND:
        return "估算偏低"
    if mid < 1 - _CLOSE_BAND:
        return "估算偏高"
    return "接近"


def render_calibration(groups: dict[tuple[str, str, str], dict[str, Any]]) -> str:
    """制表符分隔：按模型排，每个模型先列汇总行，再按条数从多到少列各节点 / 提示词。"""
    header = (
        "节点\t提示词\t模型\t有字符数条数\t字符P50\t字符P90\t字符最大\t中文占比P50"
        "\ttoken/字符P50\ttoken/字符最小\ttoken/字符最大"
        "\t真实/估算P50\t真实/估算最小\t真实/估算最大\t估算对照\t无字符数记录"
    )

    def order(item: tuple[tuple[str, str, str], dict[str, Any]]) -> tuple[str, int, int]:
        (node, _, model), g = item
        return model, 0 if node == _ALL else 1, -(len(g["chars"]) + g["no_chars"])

    rows = [header]
    for (node, template, model), g in sorted(groups.items(), key=order):
        chars = g["chars"]
        char_stats = [str(percentile(chars, 50)), str(percentile(chars, 90)), str(max(chars))] if chars else ["—"] * 3
        share = f"{percentile(g['cjk_shares'], 50) * 100:.0f}%" if g["cjk_shares"] else "—"
        cells = [node, template, model, str(len(chars)), *char_stats, share,
                 *_spread(g["ratios"], 3), *_spread(g["est_ratios"], 2),
                 estimate_verdict(g["est_ratios"]), str(g["no_chars"])]
        rows.append("\t".join(cells))
    return "\n".join(rows)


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
    print()
    print("token ÷ 字符数校准（字符数含系统指令；DeepSeek 与备用模型分词不同，按模型分开）")
    print(f"估算口径（与 eval 相同）：中文字符 × {EST_CJK_WEIGHT} + 其他字符 × {EST_OTHER_WEIGHT}；"
          f"真实/估算 > 1 即估算偏低，< 1 即偏高（P50 在 1 ± {_CLOSE_BAND} 内记「接近」）；"
          "token/字符 ≤ 1 时「1 字符 = 1 token」是保守上界")
    print(render_calibration(summarize_calibration(lines, since)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
