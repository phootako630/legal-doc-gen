#!/usr/bin/env python3
"""一次查清若干 PR 的状态，并和上次查的结果比较：第一行就是「无变化」或「有变化」。

用法：python .claude/skills/pr-watch/scripts/pr_status.py 466 467 [--repo 所有者/仓库] [--state 状态文件]

只读，经 gh api（REST）。查：开 / 合并 / 关闭、草稿、冲突、CI、未解决的讨论、上次之后的新评论；
已合并的再查含它的提交有没有部署成功。评论谁都能写，所以只打印作者和链接，不打印正文。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

DEFAULT_STATE = os.path.join(tempfile.gettempdir(), "pr-watch-state.json")
_BAD = {"failure", "timed_out", "cancelled", "action_required", "startup_failure", "stale"}


def gh(path: str) -> dict | list:
    p = subprocess.run(["gh", "api", path], capture_output=True, text=True, encoding="utf-8")
    if p.returncode:
        raise RuntimeError(f"gh api {path} 失败：{(p.stderr or p.stdout).strip()[:200]}")
    return json.loads(p.stdout)


def pages(path: str) -> list[dict]:
    """列表接口翻到底；一页最多 100 条。"""
    out: list[dict] = []
    while True:
        got = gh(f"{path}?per_page=100&page={len(out) // 100 + 1}")
        out += got
        if len(got) < 100:
            return out


def repo_from_git() -> str:
    url = subprocess.run(["git", "config", "--get", "remote.origin.url"], capture_output=True, text=True).stdout
    m = re.search(r"([\w.-]+/[\w.-]+?)(?:\.git)?/?\s*$", url)
    if not m:
        sys.exit("认不出仓库，请加 --repo 所有者/仓库")
    return m.group(1)


def ci_summary(runs: list[dict]) -> str:
    """把 check runs 压成一句；同名的只看最新一次（重跑过的）。"""
    latest: dict[str, dict] = {}
    for r in sorted(runs, key=lambda r: r.get("started_at") or ""):
        latest[r["name"]] = r
    if not latest:
        return "CI 还没有记录"
    bad = sorted(n for n, r in latest.items() if r.get("conclusion") in _BAD)
    if bad:
        return "CI 失败：" + "、".join(bad)
    waiting = sorted(n for n, r in latest.items() if r["status"] != "completed")
    if waiting:
        return "CI 在跑：" + "、".join(waiting)
    return f"CI {len(latest)}/{len(latest)} 通过"


def deploy_summary(repo: str, merge_sha: str) -> str:
    """合并提交有没有上线：自己那次部署被后来的提交取代时，看含它的那次。"""
    runs = gh(f"repos/{repo}/actions/runs?per_page=40&event=workflow_run")["workflow_runs"]
    deploys = [r for r in runs if r["name"].lower().startswith("deploy")]
    for r in deploys:  # 新的在前
        if r["head_sha"] != merge_sha:
            rel = gh(f"repos/{repo}/compare/{merge_sha}...{r['head_sha']}")["status"]
            if rel not in ("ahead", "identical"):
                continue
        state = r["conclusion"] if r["status"] == "completed" else r["status"]
        text = {"success": "部署成功", "waiting": "部署在等审批", "failure": "部署失败"}.get(state, f"部署 {state}")
        if state == "cancelled":
            continue
        return f"{text}（{r['head_sha'][:7]}）"
    return "没查到含它的部署"


def snapshot(repo: str, number: int) -> dict:
    pr = gh(f"repos/{repo}/pulls/{number}")
    if pr["state"] == "open" and pr.get("mergeable_state") == "unknown":  # GitHub 还在算，等一下再问
        time.sleep(4)
        pr = gh(f"repos/{repo}/pulls/{number}")
    snap = {"title": pr["title"], "head": pr["head"]["sha"][:7]}
    if pr["merged"]:
        snap["status"] = "已合并"
        snap["deploy"] = deploy_summary(repo, pr["merge_commit_sha"])
        return snap
    if pr["state"] != "open":
        snap["status"] = "已关闭（没合并）"
        return snap
    snap["status"] = "草稿" if pr["draft"] else "待合并"
    merge = pr.get("mergeable_state")
    snap["conflict"] = {"dirty": "有冲突", "unknown": "冲突情况未知"}.get(merge, "无冲突")
    snap["ci"] = ci_summary(gh(f"repos/{repo}/commits/{pr['head']['sha']}/check-runs?per_page=100")["check_runs"])
    try:  # 只有云端会话有这个接口
        threads = gh(f"repos/{repo}/pulls/{number}/ccr/review_threads")
        snap["threads"] = sum(not t["resolved"] for t in threads)
    except RuntimeError:
        snap["threads"] = None
    comments = pages(f"repos/{repo}/issues/{number}/comments")
    comments += pages(f"repos/{repo}/pulls/{number}/comments")
    snap["comments"] = {str(c["id"]): [c["user"]["login"], c["html_url"]] for c in comments}
    return snap


def describe(number: int, snap: dict, old: dict | None) -> tuple[bool, str]:
    """一个 PR 一行；返回（和上次比有没有变化，文字）。第一次查算有变化。"""
    new = [v for k, v in snap.get("comments", {}).items() if old and k not in old.get("comments", {})]
    parts = [f"#{number}", snap["status"], snap["head"]]
    parts += [snap[k] for k in ("conflict", "ci", "deploy") if snap.get(k)]
    if snap.get("threads"):
        parts.append(f"未解决的讨论 {snap['threads']}")
    line = " · ".join(parts)
    for who, url in new:
        line += f"\n  新评论：{who} {url}"
    if old is None:
        return True, line
    keys = ("status", "head", "conflict", "ci", "threads", "deploy")
    changed = [k for k in keys if snap.get(k) != old.get(k)]
    if changed:
        line += "\n  上次：" + " · ".join(str(old.get(k)) for k in changed)
    return bool(changed or new), line


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("prs", nargs="+", type=lambda s: int(s.lstrip("#")))
    ap.add_argument("--repo")
    ap.add_argument("--state", default=DEFAULT_STATE)
    a = ap.parse_args()
    repo = a.repo or repo_from_git()
    try:
        with open(a.state, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    def look(n: int) -> dict | RuntimeError:
        try:
            return snapshot(repo, n)
        except RuntimeError as e:
            return e

    with ThreadPoolExecutor(4) as pool:
        snaps = list(pool.map(look, a.prs))
    changed, lines = False, []
    for n, snap in zip(a.prs, snaps):
        key = f"{repo}#{n}"
        if isinstance(snap, RuntimeError):  # 查不到不当成「无变化」，也不覆盖上次的记录
            changed = True
            lines.append(f"#{n} 没查到：{snap}")
            continue
        diff, line = describe(n, snap, state.get(key))
        changed |= diff
        lines.append(line)
        state[key] = snap
    with open(a.state, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False)
    print("有变化" if changed else "无变化")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
