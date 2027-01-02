# 【原型，用完即弃】在真实案卷集上对比付款节点：现有正则 vs「LLM 给结构 + 代码核不变量」。
#
# 回答三个问题：① 真实 OCR 文本上，换成 LLM 有没有让哪个字段变差；② 正则认不出的条款 LLM 能多认出多少、
# 起诉状因此好了多少；③ LLM 放弃时卡在哪条不变量上。
#
# 做法：每个案件把完整流程（与 eval_cases.py 同一个 run_case）跑两遍，第二遍把流程里所有拆付款节点的地方换成
# LLM 的结果，再与 expected.json 逐项比。只在最后重算派生字段不够：节点认得出就不问律师质保金，断点、提醒、
# 诉请金额都会跟着变，律师在断点答过的值还会盖住差异。
#
# 用法（backend/ 目录下；服务器上的命令见 RESULTS.md「在真实案卷上跑」）：
#   python scripts/proto_payment_nodes_llm/real_cases.py <案卷根目录> --offline   # 零费用：看哪些案件能回放
#   python scripts/proto_payment_nodes_llm/real_cases.py <案卷根目录>             # 每条付款条款调用 DeepSeek 1 次
# 流程本身严格回放，不调用 OCR / 抽取；缓存对不上的案件跳过，加 --allow-live 才补调用（会产生费用，并写进案件的 cache/）。
# LLM 的返回存在 --cache，重跑不再收费；想看结论稳不稳，换一个 --cache 目录再跑一遍。
#
# 保密：<报告>.md 只有匿名编号（案件01…）、字段 key、结论与计数，不含条款原文、取值、文件名或当事人，可以贴回对话。
# <报告>.private.md 有案件目录名、条款原文和取值，供人工判断两种拆法谁对，只留在服务器上，不要外传。
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

os.environ["LLM_FALLBACK_MODEL"] = ""  # 只比 DeepSeek：失败就记没拿到返回，不换成备用模型

# 先导入 eval_cases：它在导入 app 之前把会话库、上传目录指到临时目录，关掉运行日志和案件快照
from scripts.eval_cases import _case_dirs  # noqa: I001

from app import config
from app.agent.graph import reset_graph
from app.services import branch_registry, derived_fields, validators
from app.services.payment_nodes import PaymentStage, parse_payment_stages
from scripts.case_eval import runner
from scripts.case_eval.baseline import JUDGE_MISS
from scripts.proto_payment_nodes_llm.llm_parse import Result, parse_with_llm, write_private

_MAX_ROUNDS = 3  # 换了拆法后流程可能拿新的条款文字来拆，补问后重跑；超过这个轮数说明没稳定下来
NOT_ASKED = "流程能回放，还没问过模型"  # --offline 且没有缓存
# 以下两项与基线门槛（case_eval/baseline.py）同一口径
_RANK = {"错误": 0, "缺失": 1, "正确": 2}  # 缺失比写错好
_CHECKS = (("source_ok", "来源"), ("page_ok", "页码"), ("review_ok", "审核页状态"))  # True 对 / False 错 / None 没检查


@dataclass
class StageParser:
    """流程里 parse_payment_stages 的替身：记下拆过哪些条款文字；给了 LLM 结果的按它拆，没给的照旧用正则。"""

    llm: dict[str, Result] = field(default_factory=dict)
    seen: list[str] = field(default_factory=list)

    def __call__(self, text: str | None) -> list[PaymentStage]:
        if not text or not text.strip():
            return []
        if text not in self.seen:
            self.seen.append(text)
        return list(self.llm[text].stages) if text in self.llm else parse_payment_stages(text)


def _answers_by_key():
    """
    线上导出的案件按「第几次断点」存律师的回答（decision_rounds）。换了拆法后可能少一次断点，
    按次数取会张冠李戴，所以取还没用过、问的是同一批字段的那一轮；没有就停在断点（报告里列为「多出断点」）。
    """
    original, used = runner._answers, set()

    def answers(pending, expected, decisions, index):
        rounds = expected.get("decision_rounds")
        if rounds is None:
            return original(pending, expected, decisions, index)
        for i, given in enumerate(rounds):
            if i not in used and set(given) & set(pending.field_keys):
                used.add(i)
                return dict(given)
        return {}

    return answers


async def _run(case_dir: str, parser: StageParser, strict: bool, match_answers: bool = False) -> dict:
    answers = _answers_by_key() if match_answers else runner._answers
    with (
        mock.patch.object(derived_fields, "parse_payment_stages", parser),
        mock.patch.object(validators, "parse_payment_stages", parser),
        mock.patch.object(runner, "_answers", answers),
    ):
        return await runner.run_case(case_dir, mode="replay", strict=strict)


def _failure(result: dict, strict: bool) -> str:
    """
    这一遍为什么不能拿来比，能比返回空。只留异常类型，消息可能含案卷内容。
    OCR 缓存未命中发生在线程里、被当成单页识别失败，案件不出错，要看调用统计（同基线门槛）；裁判未命中不影响打分。
    """
    stats = result["stats"]
    missed = Counter(m for m in stats["misses"] if m != JUDGE_MISS)
    if strict and missed:  # 分清是哪一种对不上：OCR 按页收费，补录比模型调用贵得多
        return (
            f"缓存未命中（{'、'.join(f'{k} {n} 次' for k, n in missed.items())}；"
            f"命中 OCR {stats['ocr_hits']} 次、LLM {stats['llm_hits']} 次）"
        )
    return result["error"].split(":")[0] if result.get("error") else ""


def _reason_kind(reason: str) -> str:
    """放弃原因去掉具体内容，只留类别（「第2个节点比例「三成」解析不出」→「节点比例「…」解析不出」）。"""
    s = re.sub(r"「.*」", "「…」", reason, flags=re.DOTALL)  # 取最外层：引号里是模型照抄的原文，可能自带引号
    s = re.sub(r"第\d+个", "", s)
    return re.sub(r"\d+(?:\.\d+)?%?", "N", s)


def _value(node: object) -> object:
    return node.get("value") if isinstance(node, dict) else node


def _ends(stages: list[PaymentStage]) -> list[float]:
    return [round(s.end, 2) for s in stages]


def _compare(rx: dict, llm: dict) -> dict:
    """同一案件两次结果的差别：有标准答案的字段看结论，没有的只列出值变了的字段。"""
    a, b = ({r["key"]: r for r in side["results"]} for side in (rx, llm))
    out: dict = {"better": [], "worse": [], "other": [], "silent": []}
    for key in a:
        old, new = a[key], b[key]
        better, worse = [], []
        before, after = old["verdict"], new["verdict"]
        if before in _RANK and after in _RANK and before != after:
            (better if _RANK[after] > _RANK[before] else worse).append(f"{before}→{after}")
        for check, label in _CHECKS:
            if old[check] is False and new[check]:
                better.append(f"{label}由错变对")
            elif old[check] and new[check] is False:
                worse.append(f"{label}由对变错")
        if better:
            out["better"].append((key, "，".join(better)))
        if worse:
            out["worse"].append((key, "，".join(worse)))
        if not better and not worse and (before, old["shown"]) != (after, new["shown"]):
            out["other"].append((key, f"{before}/{old['shown']}→{after}/{new['shown']}"))
        if new["silent"] and not old["silent"]:
            out["silent"].append(key)
    out["reminders_missing"] = sorted(set(llm["missing_reminders"]) - set(rx["missing_reminders"]))
    keys = sorted(rx["fields"].keys() | llm["fields"].keys())
    changed = [k for k in keys if _value(rx["fields"].get(k)) != _value(llm["fields"].get(k))]
    scored = {k for kind in ("better", "worse", "other") for k, _ in out[kind]}
    out["changed"] = changed
    out["unscored"] = [k for k in changed if k not in scored]
    out["pauses"] = tuple(len(side["pauses"]) for side in (rx, llm))
    out["stuck"] = tuple(bool(side["stuck"]) for side in (rx, llm))
    out["reminders_gone"] = sorted(set(rx["reminders"]) - set(llm["reminders"]))
    out["reminders_new"] = sorted(set(llm["reminders"]) - set(rx["reminders"]))
    out["complaint_same"] = rx["complaint"] == llm["complaint"]
    return out


async def one_case(case_dir: str, cache: Path, strict: bool, offline: bool) -> dict:
    """跑一个案件，返回报告用的一行；skip 有值表示没法比。以下划线开头的键只进私有对照表。"""
    first = StageParser()
    rx = await _run(case_dir, first, strict)
    if why := _failure(rx, strict):
        return {"skip": f"流程回放失败：{why}"}
    text = derived_fields._case_payment(rx["fields"])[0]
    if not text or not text.strip():
        return {"skip": "没有付款条款"}

    llm: dict[str, Result] = {}
    todo = list(dict.fromkeys([text, *first.seen]))
    for _ in range(_MAX_ROUNDS):
        for t in todo:
            try:
                llm[t] = await parse_with_llm(t, cache, offline=offline)
            except LookupError:
                return {"skip": NOT_ASKED, "clauses": len(todo)}
            except Exception as exc:  # noqa: BLE001 — 一个案件调用失败不影响其他案件
                return {"skip": f"没拿到模型返回：{type(exc).__name__}"}
        second = StageParser(llm)
        new = await _run(case_dir, second, strict, match_answers=True)
        if why := _failure(new, strict):
            return {"skip": f"换成 LLM 后流程回放失败：{why}"}
        todo = [t for t in second.seen if t not in llm]
        if not todo:
            break
    else:
        return {"skip": "换成 LLM 后条款文字一直在变"}

    rx_stages, answer = parse_payment_stages(text), llm[text]
    return {
        "regex": bool(rx_stages),
        "llm": bool(answer.stages),
        "same": _ends(rx_stages) == _ends(answer.stages) if rx_stages and answer.stages else None,
        "reason": "" if answer.stages else _reason_kind(answer.reason),
        "diff": _compare(rx, new),
        "clauses": len(llm),
        "_text": text,
        "_stages": (rx_stages, answer),
        "_fields": (rx["fields"], new["fields"]),
    }


def _names(items: list) -> str:
    return "、".join(f"{k}（{v}）" if v else k for k, v in ((i if isinstance(i, tuple) else (i, "")) for i in items)) or "—"


def _split(row: dict) -> str:
    if row["regex"] and row["llm"]:
        return "都认出，比例一致" if row["same"] else "都认出，比例不同"
    if row["llm"]:
        return "只有 LLM 认出"
    return "只有正则认出" if row["regex"] else "都没认出"


def _setup(root: str) -> list[str]:
    """当前用的模型与上次 eval 用的模型：缓存键含模型名，两边不同时整批案件都会未命中。只有模型名、模式和计数。"""
    lines = [f"- 当前：LLM {config.DEEPSEEK_MODEL}，OCR {config.QWEN_OCR_MODEL}"]
    for path in sorted(Path(root).glob("_runs/*/results.json"))[-3:]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            meta, cases = data["meta"], data["cases"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        failed = sum(bool(c.get("error")) for c in cases)
        lines.append(
            f"- eval {meta.get('run')}（{meta.get('mode')}{'，严格' if meta.get('strict') else ''}）："
            f"LLM {meta.get('llm_model')}，OCR {meta.get('ocr_model')}，{len(cases)} 个案件、{failed} 个出错"
        )
    return lines


def render(rows: list[dict], setup: list[str]) -> str:
    done = [r for r in rows if "skip" not in r]
    skipped = Counter(r["skip"] for r in rows if "skip" in r)
    pending = sum(r["clauses"] for r in rows if r.get("skip") == NOT_ASKED)
    total = {k: sum(len(r["diff"][k]) for r in done) for k in ("better", "worse", "other", "silent", "reminders_missing")}
    fewer = sum(r["diff"]["pauses"][1] < r["diff"]["pauses"][0] for r in done)
    more = sum(r["diff"]["pauses"][1] > r["diff"]["pauses"][0] for r in done)
    stuck = sum(r["diff"]["stuck"][1] and not r["diff"]["stuck"][0] for r in done)
    lines = [
        f"# 付款节点：正则 vs LLM + 不变量（{datetime.now():%Y-%m-%d %H:%M}）", "",
        f"案件 {len(rows)} 个，可比 {len(done)} 个。跳过：" + ("；".join(f"{k} × {v}" for k, v in skipped.items()) or "无"),
        *([f"去掉 --offline 再跑，这些案件约需调用模型 {pending} 次。"] if pending else []), "",
        *setup, "",
        "## 换成 LLM 后（与律师的标准答案比）", "",
        "| 项目 | 数量 |", "|---|---|",
        f"| 字段变好（取值、来源、页码、审核提醒） | {total['better']} |",
        f"| **字段变差（同上）** | **{total['worse']}** |",
        f"| 只有审核页状态变了，或标准答案待定 | {total['other']} |",
        f"| 新出现静默错误 | {total['silent']} |",
        f"| 标准答案要求、换后没出现的提醒 | {total['reminders_missing']} |",
        f"| 起诉状有变化的案件 | {sum(not r['diff']['complaint_same'] for r in done)} |",
        f"| 断点变少 / 变多的案件 | {fewer} / {more} |",
        f"| 多出断点、没有现成回答而停住的案件 | {stuck} |",
        "", "## 拆节点", "", "| 情况 | 案件数 |", "|---|---|",
        *(f"| {k} | {v} |" for k, v in Counter(_split(r) for r in done).most_common()),
        "", "「比例不同」和「只有一边认出」的，要对着私有对照表里的条款原文人工判断谁对。",
        "", "## LLM 放弃原因", "", "| 原因类别 | 次数 |", "|---|---|",
        *([f"| {k} | {v} |" for k, v in Counter(r["reason"] for r in done if r["reason"]).most_common()] or ["| （无） | 0 |"]),
        "", "## 逐案", "",
        "| 案件 | 拆节点 | 变好 | 变差 | 只有状态变了或待定 | 只有取值变了 | 断点（正则→LLM） | 提醒消失 / 新增 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        if "skip" in r:
            lines.append(f"| {r['id']} | 跳过：{r['skip']} |  |  |  |  |  |  |")
            continue
        d = r["diff"]
        lines.append(
            f"| {r['id']} | {_split(r)} | {_names(d['better'])} | {_names(d['worse'])} | {_names(d['other'])} | {_names(d['unscored'])} "
            f"| {d['pauses'][0]}→{d['pauses'][1]}{'（停住）' if d['stuck'][1] else ''} "
            f"| {_names(d['reminders_gone'])} / {_names(d['reminders_new'])} |"
        )
    return "\n".join(lines) + "\n"


def render_private(rows: list[dict]) -> str:
    """人工核对用：编号对应哪个案件；两种拆法不同、或有字段变化的，列出条款原文、节点和前后取值。"""
    lines = ["# 私有对照表：含案卷内容，只留在服务器上，不要外传", "", "| 编号 | 案件目录 |", "|---|---|"]
    lines += [f"| {r['id']} | {r['name']} |" for r in rows]
    for r in rows:
        if "skip" in r or not (_split(r) != "都认出，比例一致" or r["diff"]["changed"]):
            continue
        rx_stages, answer = r["_stages"]
        before, after = r["_fields"]
        lines += ["", f"## {r['id']} {r['name']}：{_split(r)}", "", "付款条款：", "", *(f"> {ln}" for ln in r["_text"].splitlines())]
        for label, stages in (("正则", rx_stages), ("LLM", answer.stages)):
            lines += ["", f"{label}：" + ("" if stages else f"没认出{'（' + answer.reason + '）' if label == 'LLM' else ''}")]
            lines += [f"- {s.no or '无编号'}：{s.start:g}% → {s.end:g}%　{' '.join(s.text.split())}" for s in stages]
        if r["diff"]["changed"]:
            lines += ["", "字段变化（正则 → LLM）："]
            lines += [f"- {k}：{_value(before.get(k))!r} → {_value(after.get(k))!r}" for k in r["diff"]["changed"]]
    return "\n".join(lines) + "\n"


async def main() -> None:
    ap = argparse.ArgumentParser(description="付款节点：正则 vs LLM + 不变量，完整流程各跑一遍（原型）")
    ap.add_argument("root", help="案卷根目录，如 /srv/eval-cases")
    ap.add_argument("--case", action="append", default=[], help="只跑这个案件（目录名，可重复）；编号不变")
    ap.add_argument("--cache", type=Path, help="LLM 返回存放目录（默认 <root>/_runs/proto-payment-cache）")
    ap.add_argument("--out", type=Path, help="报告路径（默认 <root>/_runs/proto-payment-<时间>.md）")
    ap.add_argument("--offline", action="store_true", help="不调用模型：没有缓存的条款记为没拿到模型返回")
    ap.add_argument("--allow-live", action="store_true", help="流程缓存未命中时允许调用 OCR / 抽取模型（会产生费用）")
    args = ap.parse_args()
    if args.offline and args.allow_live:
        raise SystemExit("--offline 与 --allow-live 不能同时用")

    ids = {d: f"案件{i:02d}" for i, d in enumerate(_case_dirs(args.root, []), 1)}
    dirs = _case_dirs(args.root, args.case)
    table = os.path.join(args.root, "branch_info.json")  # 与 eval_cases.py 相同：案卷集自带原告信息表时用它
    if os.path.isfile(table):
        branch_registry.BRANCH_INFO_PATH = table
    runs = Path(args.root) / "_runs"
    cache = args.cache or runs / "proto-payment-cache"
    out = args.out or runs / f"proto-payment-{datetime.now():%Y%m%d-%H%M%S}.md"

    rows = []
    try:
        for d in dirs:
            row = await one_case(d, cache, strict=not args.allow_live, offline=args.offline)
            rows.append({**row, "id": ids[d], "name": os.path.basename(d)})
            print(f"[{ids[d]}] {row.get('skip') or _split(row)}", flush=True)
    finally:
        await reset_graph()  # 关掉 checkpoint 的 SQLite 连接线程，否则进程结束不了

    report = render(rows, _setup(args.root))
    out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    private = out.with_name(out.stem + ".private.md")
    write_private(out, report)
    write_private(private, render_private(rows))
    print(f"\n{report}\n报告（可以贴回对话）：{out}\n私有对照表（含案卷内容，不要外传）：{private}")


if __name__ == "__main__":
    asyncio.run(main())
