#!/usr/bin/env python3
"""把评审一个 PR 要用的材料一次取齐，写进一个目录，只打印目录清单。

用法：python .claude/skills/review-packet/scripts/review_packet.py 466 --out <目录> [--issue 453] [--no-comments]

在仓库里运行。只读 GitHub（gh api REST）；会 git fetch，不切换分支、不改工作区。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

# 生成文件与录制缓存：不逐行评审，只在清单里列出改了几个
_GENERATED = ("frontend/pnpm-lock.yaml", "backend/eval_fixtures/*/cache/**", "backend/eval_fixtures/*/materials/**")
_TESTS = ("backend/tests/**", "backend/eval_fixtures/**", "frontend/**/*.test.ts", "frontend/**/*.test.tsx")
# 公开仓库里谁都能评论：只收维护者和评审机器人写的
_TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
_REVIEW_BOTS = {"chatgpt-codex-connector[bot]"}
_ROUND_RE = re.compile(r"^\W*code-review 第\s*(\d+)\s*轮")
_SHA_RE = re.compile(r"\b[0-9a-f]{7,40}\b")


def run(*cmd: str) -> str:
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode:
        sys.exit(f"{' '.join(cmd)[:120]} 失败：{(p.stderr or p.stdout).strip()[:300]}")
    return p.stdout


def gh(path: str) -> dict | list:
    return json.loads(run("gh", "api", path))


def pages(path: str) -> list[dict]:
    """列表接口翻到底；一页最多 100 条。"""
    out: list[dict] = []
    while True:
        got = gh(f"{path}?per_page=100&page={len(out) // 100 + 1}")
        out += got
        if len(got) < 100:
            return out


def trusted(c: dict) -> bool:
    return c["author_association"] in _TRUSTED or c["user"]["login"] in _REVIEW_BOTS


def linked_issues(pr: dict) -> list[int]:
    """标题里的 #N，和正文里 Closes / Fixes / 修复 / 关闭 这类关键词后的 #N。"""
    nums = re.findall(r"#(\d+)", pr["title"])
    nums += re.findall(r"(?:clos\w+|fix\w*|resolv\w+|修复|关闭|实现|落实)\s*:?\s*#(\d+)", pr["body"] or "", re.I)
    return [n for n in dict.fromkeys(map(int, nums)) if n != pr["number"]]


def last_review(comments: list[dict]) -> tuple[int, str | None]:
    """已有几轮评审，最后一轮评审的是哪个提交（认不出返回 None）。"""
    rounds, sha = 0, None
    for c in comments:
        m = _ROUND_RE.match(c["body"] or "")
        if not m:
            continue
        rounds = max(rounds, int(m.group(1)))
        for cand in _SHA_RE.findall(c["body"]):
            if subprocess.run(["git", "cat-file", "-e", f"{cand}^{{commit}}"], capture_output=True).returncode == 0:
                sha = cand
                break
    return rounds, sha


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pr", type=int)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--issue", type=int, action="append", help="PR 没写清关联 issue 时指定，可多次")
    ap.add_argument("--repo", default="phootako630/legal-doc-gen")
    ap.add_argument("--no-comments", action="store_true", help="不取 PR 评论")
    ap.add_argument("--head", help="评审这个提交，不用 PR 最新的")
    a = ap.parse_args()
    out: Path = a.out
    out.mkdir(parents=True, exist_ok=True)

    pr = gh(f"repos/{a.repo}/pulls/{a.pr}")
    head = a.head or pr["head"]["sha"]
    base_ref = pr["base"]["ref"]
    if run("git", "rev-parse", "--is-shallow-repository").strip() == "true":
        run("git", "fetch", "-q", "--unshallow", "origin")
    run("git", "fetch", "-q", "origin", base_ref, f"pull/{a.pr}/head")
    base = run("git", "merge-base", f"origin/{base_ref}", head).strip()
    if base == run("git", "rev-parse", head).strip():  # 已合并：用合并前的共同祖先
        base = run("git", "merge-base", pr["base"]["sha"], head).strip()
    files: dict[str, str] = {}

    def write(name: str, text: str, note: str) -> None:
        if text.strip():
            (out / name).write_text(text, encoding="utf-8")
            files[name] = f"{len(text) // 1000 + 1}k 字符 · {note}"

    comments = [] if a.no_comments else pages(f"repos/{a.repo}/issues/{a.pr}/comments")
    known = [c for c in comments if trusted(c)]
    rounds, reviewed = last_review(known)

    spec = [f"# PR #{a.pr} {pr['title']}\n\n{pr['body'] or '（无描述）'}"]
    for n in a.issue or linked_issues(pr):
        issue = gh(f"repos/{a.repo}/issues/{n}")
        spec.append(f"\n\n# issue #{n} {issue['title']}\n\n{issue['body'] or ''}")
        for c in pages(f"repos/{a.repo}/issues/{n}/comments"):
            if trusted(c):
                spec.append(f"\n\n## issue #{n} 评论 · {c['user']['login']} · {c['created_at'][:10]}\n\n{c['body']}")
    write("spec.txt", "".join(spec), "PR 描述、关联 issue 与维护者评论")
    write("prior-reviews.txt", "\n\n---\n\n".join(f"[{c['user']['login']} {c['created_at'][:16]}]\n{c['body']}" for c in known),
          f"PR 上已有的 {rounds} 轮评审与处理结果")

    skip = [f":(exclude,glob){p}" for p in _GENERATED]
    tests = [f":(glob){p}" for p in _TESTS]
    diff = ["git", "diff", "-U12", f"{base}...{head}", "--"]
    write("code.diff", run(*diff, ".", *skip, *(f":(exclude,glob){p}" for p in _TESTS)), "应用代码与文档的改动")
    write("tests.diff", run(*diff, *tests, *skip), "测试与虚构案卷的改动")
    if reviewed and not run("git", "rev-parse", head).startswith(run("git", "rev-parse", reviewed).strip()):
        write("since-last-review.diff", run("git", "diff", "-U12", f"{reviewed}..{head}", "--", ".", *skip),
              f"上一轮评审（{reviewed[:7]}）之后的改动，含合并进来的 {base_ref}")

    checks = gh(f"repos/{a.repo}/commits/{head}/check-runs?per_page=100")["check_runs"]
    ci = "、".join(f"{c['name']} {c['conclusion'] or c['status']}" for c in checks) or "没有记录"
    generated = run("git", "diff", "--name-only", f"{base}...{head}", "--", *(f":(glob){p}" for p in _GENERATED)).split()

    print(f"PR #{a.pr} · HEAD {head[:7]} · 对比点 {base[:7]} · 这是第 {rounds + 1} 轮")
    print(f"CI：{ci}")
    print(f"目录 {out}：")
    for name, note in files.items():
        print(f"- {name}：{note}")
    if rounds and not reviewed:
        print("- 没认出上一轮评审的是哪个提交，没有生成 since-last-review.diff")
    if generated:
        print(f"没放进 diff 的生成文件：{len(generated)} 个")
    print(run("git", "diff", "--stat=110", f"{base}...{head}", "--", ".", *skip).rstrip())


if __name__ == "__main__":
    main()
