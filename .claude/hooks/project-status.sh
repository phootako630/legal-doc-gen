#!/bin/bash
# 会话启动时把共享进度打印进上下文：律师确认单状态（issue #32 正文的状态表）与进行中的 PR。
# 会话之间不共享对话，只写在会话里的进度别的会话看不到（确认单（十一）发出后没有记录，后来的会话又来问要不要发）。
#
# 只读维护者能改的内容：issue 正文、本仓库分支开的 PR 的标题。评论与 fork PR 谁都能写，不放进上下文。
# 读不到时打印提示、照常退出 0，不挡会话启动。
set -uo pipefail

REPO="phootako630/legal-doc-gen"
LEDGER=32

# 在限定时间内跑命令；macOS 默认没有 timeout，直接跑
bounded() {
  if command -v timeout >/dev/null; then timeout 10 "$@"; else "$@"; fi
}

echo "# 项目共享进度（启动时读取；何时更新见 docs/agents/issue-tracker.md「进度写回」）"
echo
echo "## 律师确认单（台账：https://github.com/$REPO/issues/$LEDGER）"
if status="$(bounded gh api "repos/$REPO/issues/$LEDGER" --jq \
    '.body | split("<!-- 状态:始")[1] | split("-->")[1:] | join("-->") | split("<!-- 状态:终")[0] | .[0:4000]' \
    2>/dev/null)" && [ -n "${status//[[:space:]]/}" ]; then
  echo "$status"
else
  echo "没有读到状态表。涉及律师确认单时，先运行 gh api repos/$REPO/issues/$LEDGER --jq .body；仍读不到就告诉用户，不要凭其他 issue 或文档里的旧状态判断。"
fi

echo
echo "## 进行中的 PR（动手前先看有没有会话已在做）"
if prs="$(bounded gh api "repos/$REPO/pulls?state=open&sort=updated&direction=desc&per_page=50" --jq \
    "[.[] | select(.head.repo.full_name == \"$REPO\")][0:15][]
     | \"- #\(.number)\(if .draft then \"（草稿）\" else \"\" end) \(.title[0:120])（分支 \(.head.ref)，更新于 \(.updated_at[0:10])）\"" \
    2>/dev/null)"; then
  echo "${prs:-无}"
else
  echo "没有读到 PR 列表。"
fi
exit 0
