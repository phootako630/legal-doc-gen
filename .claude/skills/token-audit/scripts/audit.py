#!/usr/bin/env python3
"""从本机 transcript 里解析已取到的会话、事件和定时任务，做 token 归因。用法见同目录上一级的 SKILL.md。

数据来源：Claude Code 把每次工具调用和结果写进 ~/.claude/projects/**/*.jsonl，过大的结果另存文件并在
transcript 里留下路径。这里只读这些文件，不联网。
"""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path.home() / ".claude" / "projects"
_SAVED_RE = re.compile(r"saved to:? (/\S+?\.txt)")
_REVIEW_RE = re.compile(r"评审|复核|review|\bCR\b", re.I)
_NO_CHANGE_RE = re.compile(r"没有变化|无变化|没有新情况|no change", re.I)
COLD_GAP_MIN = 58  # 缓存 1 小时过期
COLD_WRITE = 80_000


def tool_results() -> Iterator[tuple[str, str, dict, dict]]:
    """逐个给出（时间，工具名，调用参数，解析后的结果）；文件遍历没有固定顺序，要按时间用的自己排。"""
    for path in ROOT.glob("**/*.jsonl"):
        calls: dict[str, dict] = {}
        for raw in path.open(encoding="utf-8", errors="replace"):
            try:
                rec = json.loads(raw)
                content = (rec.get("message") or {}).get("content")
            except (ValueError, AttributeError):
                continue
            for b in content if isinstance(content, list) else []:
                if b.get("type") == "tool_use":
                    calls[b["id"]] = b
                elif b.get("type") == "tool_result" and b.get("tool_use_id") in calls:
                    call = calls[b["tool_use_id"]]
                    if "claude-code-remote" not in call["name"]:
                        continue
                    c = b.get("content")
                    text = c if isinstance(c, str) else "".join(x.get("text", "") for x in c or [] if isinstance(x, dict))
                    saved = _SAVED_RE.search(text)
                    if saved and Path(saved.group(1)).exists():
                        text = Path(saved.group(1)).read_text(encoding="utf-8", errors="replace")
                    start = min((i for i in (text.find('{"ccr"'), text.find('{"data"')) if i >= 0), default=-1)
                    if start < 0:
                        continue
                    try:
                        data = json.JSONDecoder().raw_decode(text[start:])[0]
                    except ValueError:
                        continue
                    yield rec.get("timestamp") or "", call["name"].rsplit("__", 1)[-1], call["input"], data.get("ccr", data)


def ts(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


class Data:
    def __init__(self) -> None:
        self.sessions: dict[str, dict] = {}
        self.usage: dict[str, dict] = {}
        self.triggers: dict[str, dict] = {}
        turns: dict[str, dict] = {}
        # 同一会话会被查多次，累计用量以最新一次为准
        for _, tool, args, d in sorted(tool_results(), key=lambda r: r[0]):
            if tool == "list_sessions":
                self.sessions |= {x["id"]: x for x in d.get("data") or []}
            elif tool == "list_triggers":
                self.triggers |= {x["id"]: x for x in d.get("data") or []}
            elif tool == "get_session" and d.get("id"):
                self.usage[d["id"]] = (d.get("external_metadata") or {}).get("usage") or {}
                self.sessions.setdefault(d["id"], d)
            elif tool == "list_events":
                for e in d.get("data") or []:
                    if "result" in e:
                        turns[e["result"]["uuid"]] = self._turn(args["session_id"], e)
        self.turns = sorted(turns.values(), key=lambda t: (t["sid"], t["end"]))
        prev: dict[str, float] = {}
        for t in self.turns:
            t["gap"] = (t["start"] - prev[t["sid"]]) / 60 if t["sid"] in prev else None
            prev[t["sid"]] = t["end"]

    @staticmethod
    def _turn(sid: str, e: dict) -> dict:
        r = e["result"]["internal_anthropic_catchall"]
        models = (r.get("model_usage_since_last_result") or {}).values()  # 含子 agent
        own = r.get("usage") or {}  # 只含主会话自己
        end = ts(e["created_at"])
        return {
            "sid": sid, "end": end, "start": end - r.get("duration_ms", 0) / 1000,
            "cost": sum(m["costUSD"] for m in models), "calls": r.get("num_turns") or 0,
            "all_out": sum(m["outputTokens"] for m in models),
            "write": own.get("cache_creation_input_tokens", 0), "out": own.get("output_tokens", 0),
            "origin": (r.get("origin") or {}).get("kind") or "human", "text": r.get("result") or "",
        }

    def cost(self, sid: str) -> float:
        return self.usage.get(sid, {}).get("cost_usd") or 0.0

    def window(self, days: int) -> list[dict]:
        since = datetime.now(timezone.utc) - timedelta(days=days)
        return [s for s in self.sessions.values() if ts(s["created_at"]) >= since.timestamp()]


def kind(s: dict) -> str:
    if not s.get("parent_session_id"):
        return "主会话"
    return "评审会话" if _REVIEW_RE.search(s.get("title", "")) else "其他派出的会话"


def is_cold(t: dict) -> bool:
    return t["gap"] is not None and t["gap"] > COLD_GAP_MIN and t["write"] > COLD_WRITE


def is_idle(t: dict) -> bool:
    small = t["out"] < 1500 and t["all_out"] < 3000 and t["calls"] <= 5
    return t["origin"] not in ("human", "peer") and small


def turn_kind(t: dict) -> str:
    if t["origin"] == "human":
        return "用户消息"
    if t["origin"] == "peer":
        return "子 agent 回报"
    return "自动叫醒 · 空转" if is_idle(t) else "自动叫醒 · 有活"


def cmd_ids(d: Data, a: argparse.Namespace) -> None:
    ids = sorted(s["id"] for s in d.window(a.days))
    a.out.mkdir(parents=True, exist_ok=True)
    for i in range(a.parts):
        path = a.out / f"ids{i}.txt"
        path.write_text("\n".join(ids[i :: a.parts]), encoding="utf-8")
        print(path, len(ids[i :: a.parts]))


def cmd_sessions(d: Data, a: argparse.Namespace) -> None:
    rows = d.window(a.days)
    total = sum(d.cost(s["id"]) for s in rows)
    missing = sum(not d.usage.get(s["id"]) for s in rows)
    print(f"最近 {a.days} 天：{len(rows)} 个会话，${total:.0f}（{missing} 个没有用量数据）")
    groups: dict[str, list[float]] = defaultdict(list)
    for s in rows:
        groups[kind(s)].append(d.cost(s["id"]))
    for k, v in sorted(groups.items(), key=lambda kv: -sum(kv[1])):
        print(f"- {k}：{len(v)} 个，${sum(v):.0f}，平均 ${sum(v) / len(v):.2f}")
    print("最贵的会话：")
    for s in sorted(rows, key=lambda s: -d.cost(s["id"]))[: a.top]:
        print(f"  ${d.cost(s['id']):7.1f}  {s['created_at'][:10]}  {kind(s)}  {s['id']}  {s.get('title', '')[:40]}")


def cmd_turns(d: Data, a: argparse.Namespace) -> None:
    turns = [t for t in d.turns if kind(d.sessions.get(t["sid"], {})) == "主会话"]
    total = sum(t["cost"] for t in turns)
    if not turns:
        return print("还没有逐轮数据，先做第 4 步")
    for sid in dict.fromkeys(t["sid"] for t in turns):
        got = sum(t["cost"] for t in turns if t["sid"] == sid)
        print(f"覆盖 ${got:.0f} / ${d.cost(sid):.0f}  {d.sessions.get(sid, {}).get('title', sid)[:40]}")
    print(f"合计 {len(turns)} 轮，${total:.0f}")
    groups: dict[str, list[dict]] = defaultdict(list)
    for t in turns:
        groups[turn_kind(t)].append(t)
    for k, v in sorted(groups.items(), key=lambda kv: -sum(t["cost"] for t in kv[1])):
        c, cold = sum(t["cost"] for t in v), [t for t in v if is_cold(t)]
        print(f"- {k}：{len(v)} 轮，${c:.0f}（{100 * c / total:.0f}%）；其中冷启动 {len(cold)} 轮，"
              f"${sum(t['cost'] for t in cold):.0f}")


def cmd_checks(d: Data, a: argparse.Namespace) -> None:
    hits = []
    for g in d.triggers.values():
        if not g.get("last_fired_at"):
            continue
        fired = ts(g["last_fired_at"])
        hits += [t for t in d.turns if t["sid"] == g.get("persistent_session_id")
                 and t["start"] - 15 <= fired <= t["end"] + 1][:1]
    idle = [t for t in hits if is_idle(t) or _NO_CHANGE_RE.search(t["text"][:200])]
    cold = [t for t in idle if is_cold(t)]

    def total(v: list[dict]) -> str:
        c = sum(t["cost"] for t in v)
        return f"{len(v)} 次，${c:.1f}" + (f"，平均 ${c / len(v):.2f}" if v else "")

    print(f"对得上成本的定时检查：{total(hits)}")
    print(f"- 没有变化：{total(idle)}")
    print(f"  - 其中冷启动：{total(cold)}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("ids", cmd_ids), ("sessions", cmd_sessions), ("turns", cmd_turns), ("checks", cmd_checks)):
        p = sub.add_parser(name)
        p.set_defaults(fn=fn)
        if name in ("ids", "sessions"):
            p.add_argument("--days", type=int, default=30)
        if name == "ids":
            p.add_argument("--parts", type=int, default=3)
            p.add_argument("--out", type=Path, required=True)
        if name == "sessions":
            p.add_argument("--top", type=int, default=15)
    a = ap.parse_args()
    a.fn(Data(), a)


if __name__ == "__main__":
    main()
