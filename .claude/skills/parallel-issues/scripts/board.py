#!/usr/bin/env python3
"""并行看板：哪些 PR 等用户合并、哪些要 agent 处理、合并时谁和谁冲突、哪些 issue 现在能同时开工。

用法：python .claude/skills/parallel-issues/scripts/board.py [issue 编号 …] [--repo 所有者/仓库]

不写编号时，候选是带 ready-for-agent 标签的 issue；写了编号就只看这几个，不看标签。
对 GitHub 只读（gh api REST）；本地只抓 PR 的提交放进 refs/parallel/，不动工作区。
- 合并冲突：在本地按「先合 A、再合 B」真的合一遍（git merge-tree），不是按文件名猜。
- 能不能同时开工：按 issue 正文提到的代码文件，和进行中的 PR、同批的 issue 比有没有重合。这是预判。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor

LABEL = "ready-for-agent"
MAX_BATCH = 4
_BAD = {"failure", "timed_out", "cancelled", "action_required", "startup_failure", "stale"}
_TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
_FILE_RE = re.compile(r"[\w./-]+\.(?:py|tsx?|md|json|css|ya?ml)\b")
_CODE_DIRS = ("backend/app/", "backend/scripts/", "frontend/src/", "prompts/")
_ASK_RE = re.compile(r"^\W*需要维护者决定")
_DECIDED_RE = re.compile(r"维护者决定")


def gh(path: str) -> dict | list:
    p = subprocess.run(["gh", "api", path], capture_output=True, text=True, encoding="utf-8")
    if p.returncode:
        raise RuntimeError(f"gh api {path} 失败：{(p.stderr or p.stdout).strip()[:200]}")
    return json.loads(p.stdout)


def pages(path: str) -> list[dict]:
    out: list[dict] = []
    for n in range(1, 20):
        got = gh(f"{path}{'&' if '?' in path else '?'}per_page=100&page={n}")
        out += got
        if len(got) < 100:
            break
    return out


def git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8")


def must_git(*args: str) -> str:
    p = git(*args)
    if p.returncode:
        raise RuntimeError(f"git {args[0]} 失败：{p.stderr.strip()[:200]}")
    return p.stdout.strip()


# ---------- 判断 ----------

def is_code(path: str) -> bool:
    return path.startswith(_CODE_DIRS) and ".test." not in path


def mentioned_files(text: str, tracked: Iterable[str]) -> set[str]:
    """正文提到的代码文件。只写了文件名的按仓库里的路径补全；同名超过两个的认不准，不算。"""
    tracked = list(tracked)
    out: set[str] = set()
    for m in set(_FILE_RE.findall(text or "")):
        name = m.removeprefix("./")
        hits = [f for f in tracked if f == name or f.endswith("/" + name)]
        if len(hits) <= 2:
            out |= {f for f in hits if is_code(f)}
    return out


def linked(pr: dict) -> set[int]:
    """PR 做的是哪些 issue：标题末尾括号里的，和正文里 Closes / Fixes / Resolves 的。"""
    nums = re.findall(r"[（(][^（()）]*#(\d+)[^（()）]*[)）]\s*$", pr["title"])
    nums += re.findall(r"\b(?:clos\w+|fix\w*|resolv\w+)\s*:?\s*#(\d+)", pr["body"] or "", re.I)
    return {int(n) for n in nums} - {pr["number"]}


def ci_state(runs: list[dict]) -> str:
    """失败 / 在跑 / 通过；同名的只看最新一次。"""
    latest = {r["name"]: r for r in sorted(runs, key=lambda r: r.get("started_at") or "")}
    if any(r.get("conclusion") in _BAD for r in latest.values()):
        return "失败"
    if not latest or any(r["status"] != "completed" for r in latest.values()):
        return "在跑"
    return "通过"


def open_question(comments: list[dict]) -> str | None:
    """最后一条「需要维护者决定」之后还没有「维护者决定」时，返回那条评论的链接。只认维护者账号发的。"""
    url = None
    for c in comments:
        if c.get("author_association") not in _TRUSTED:
            continue
        if _ASK_RE.search(c["body"] or ""):
            url = c["html_url"]
        elif _DECIDED_RE.search(c["body"] or ""):
            url = None
    return url


def pick_batch(cands: list[tuple[int, set[str]]], busy: dict[str, str]) -> tuple[list[int], dict[int, str]]:
    """按顺序挑互不重合的一批；busy 是「文件 → 谁在改」。没写文件的由 agent 判断，不在这里挑。"""
    taken, batch, skipped = dict(busy), [], {}
    for num, files in cands:
        clash = sorted(files & taken.keys())
        if clash:
            skipped[num] = "、".join(f"{f.rsplit('/', 1)[-1]}（{taken[f]} 在改）" for f in clash)
        elif len(batch) >= MAX_BATCH:
            skipped[num] = f"这一批已满 {MAX_BATCH} 个"
        else:
            batch.append(num)
            taken |= {f: f"#{num}" for f in files}
    return batch, skipped


# ---------- 合并试算 ----------

def try_merge(base: str, head: str) -> tuple[str | None, list[str]]:
    """把 head 合进 base。成功返回合好的提交，冲突返回冲突文件。只写 git 对象，不动分支和工作区。"""
    p = git("merge-tree", "--write-tree", "--name-only", "--no-messages", base, head)
    if p.returncode not in (0, 1):
        raise RuntimeError(f"git merge-tree 失败：{p.stderr.strip()[:200]}")
    lines = p.stdout.strip().split("\n")
    if p.returncode == 1:
        return None, sorted(set(lines[1:]))
    return must_git("-c", "user.name=board", "-c", "user.email=board@localhost",
                    "commit-tree", lines[0], "-p", base, "-p", head, "-m", "board"), []


# ---------- 取数与输出 ----------

def load_pr(repo: str, pr: dict) -> dict:
    n, sha = pr["number"], pr["head"]["sha"]
    comments = pages(f"repos/{repo}/issues/{n}/comments")
    done = any(c["author_association"] in _TRUSTED and re.search(r"循环.{0,8}结束", c["body"] or "") for c in comments)
    return {"n": n, "title": pr["title"], "draft": pr["draft"], "sha": sha, "issues": linked(pr), "done": done,
            "ask": open_question(comments), "files": {f["filename"] for f in pages(f"repos/{repo}/pulls/{n}/files")},
            "ci": ci_state(gh(f"repos/{repo}/commits/{sha}/check-runs?per_page=100")["check_runs"])}


def names(files: Iterable[str]) -> str:
    return "、".join(sorted({f.rsplit("/", 1)[-1] for f in files}))


def section(title: str, lines: list[str]) -> None:
    if lines:
        print(f"\n## {title}")
        print("\n".join(f"- {x}" for x in lines))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("issues", nargs="*", type=int)
    ap.add_argument("--repo", default="phootako630/legal-doc-gen")
    a = ap.parse_args()

    with ThreadPoolExecutor(12) as ex:
        f_open = ex.submit(pages, f"repos/{a.repo}/pulls?state=open")
        f_closed = ex.submit(gh, f"repos/{a.repo}/pulls?state=closed&sort=updated&direction=desc&per_page=100")
        f_issues = ex.submit(pages, f"repos/{a.repo}/issues?state=open")
        opened = f_open.result()
        bots = [p for p in opened if p["user"]["type"] == "Bot"]
        # 原型 PR 长期开着、不合并，不算占着文件
        protos = [p for p in opened if p["title"].startswith("原型")]
        opened = [p for p in opened if p["user"]["type"] != "Bot" and p not in protos]
        merged = {n: p["number"] for p in f_closed.result() if p["merged_at"] for n in linked(p)}
        issues = {i["number"]: i for i in f_issues.result() if "pull_request" not in i}
        prs = sorted(ex.map(lambda p: load_pr(a.repo, p), opened), key=lambda p: p["n"])
        claimed = [i for i in issues.values() if i["assignees"]]
        asks = list(ex.map(lambda i: open_question(pages(f"repos/{a.repo}/issues/{i['number']}/comments")), claimed))

    must_git("fetch", "-q", "--no-tags", "origin", "+refs/heads/master:refs/parallel/master",
             *(f"+refs/pull/{p['n']}/head:refs/parallel/{p['n']}" for p in prs))
    for p in prs:
        p["merged"], p["conflict"] = try_merge("refs/parallel/master", f"refs/parallel/{p['n']}")
    clean = [p for p in prs if p["merged"]]
    pairs = []
    for i, x in enumerate(clean):
        for y in clean[i + 1:]:
            if x["files"] & y["files"]:
                _, files = try_merge(x["merged"], f"refs/parallel/{y['n']}")
                if files:
                    pairs.append(f"#{x['n']} 与 #{y['n']}：{names(files)}")

    def line(p: dict, note: str = "") -> str:
        return f"#{p['n']}{'（草稿）' if p['draft'] else ''} {p['title']}{'：' + note if note else ''}"

    section("等用户回答", [f"#{i['number']} {i['title']}：{u}" for i, u in zip(claimed, asks, strict=True) if u]
            + [line(p, p["ask"]) for p in prs if p["ask"]])
    todo, ready, doing = [], [], []
    for p in prs:
        if p["ask"]:
            continue
        if p["conflict"] or p["ci"] == "失败":
            why = ([f"和 master 冲突（{names(p['conflict'])}）"] if p["conflict"] else []) \
                + (["CI 失败"] if p["ci"] == "失败" else [])
            todo.append(line(p, "；".join(why)))
        elif p["ci"] == "通过" and (p["done"] or not p["draft"]):
            ready.append(line(p))
        else:
            doing.append(line(p, "CI 在跑" if p["ci"] == "在跑" else "没有评审收尾的记录"))
    section("等用户合并", ready)
    section("要 agent 处理", todo)
    section("进行中", doing)
    section("合并时互相冲突（先合一个，另一个要再合一次 master）", pairs)

    in_pr = {n: p["n"] for p in prs for n in p["issues"]}
    tracked = must_git("ls-tree", "-r", "--name-only", "refs/parallel/master").split("\n")
    cands, unknown, blocked = [], [], []
    for n in a.issues or sorted(k for k, i in issues.items() if LABEL in {x["name"] for x in i["labels"]}):
        i = issues.get(n)
        if not i:
            blocked.append(f"#{n}：不是开着的 issue")
            continue
        head = f"#{n} {i['title']}"
        dep = (i.get("issue_dependencies_summary") or {}).get("blocked_by", 0)
        if n in in_pr:
            blocked.append(f"{head}：#{in_pr[n]} 在做")
        elif n in merged:
            blocked.append(f"{head}：#{merged[n]} 已合并，看看能不能关掉")
        elif (i.get("sub_issues_summary") or {}).get("total"):
            blocked.append(f"{head}：是总规格，做它的子 issue")
        elif dep:
            blocked.append(f"{head}：还有 {dep} 个前置 issue 没关")
        elif i["assignees"]:
            blocked.append(f"{head}：已有人领")
        else:
            files = mentioned_files(i["body"], tracked)
            (cands if files else unknown).append((n, files))
    busy = {f: f"#{p['n']}" for p in prs for f in p["files"] if is_code(f)}
    batch, skipped = pick_batch(cands, busy)
    files_of = dict(cands)
    section("可以同时开工", [f"#{n} {issues[n]['title']}：{names(files_of[n])}" for n in batch])
    section("正文没写涉及的文件，先读代码判断", [f"#{n} {issues[n]['title']}" for n, _ in unknown])
    section("会和别人改到同一个文件，先等", [f"#{n} {issues[n]['title']}：{why}" for n, why in skipped.items()])
    section("现在不能开工", blocked)
    if bots or protos:
        print(f"\n没有列入：依赖升级 PR {len(bots)} 个；原型 PR {'、'.join('#' + str(p['number']) for p in protos) or '无'}。")


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as e:
        sys.exit(str(e))
