# Issue tracker：GitHub

本项目的需求规格与任务记录在 `phootako630/legal-doc-gen` 的 GitHub Issues，使用 `gh` CLI。标题、正文和讨论默认简体中文；技术标识保留原文。公开内容使用合成或脱敏信息，真实案件材料保留在本地。

## 进度写回

会话之间不共享对话：只留在会话里的进度，别的会话看不到。下面的事发生时**当场写回，再继续或结束**：

| 发生了什么 | 写到哪里 |
|---|---|
| 确认单定稿、发出、收到回复、落实，或新增候选题 | [#32 律师确认单台账](https://github.com/phootako630/legal-doc-gen/issues/32) 正文：改顶部状态表和对应题目 |
| 用户做了决定（做 / 不做、先按哪种做法、放一放） | 对应 issue 的评论，写明日期和「维护者决定」 |
| issue 没做完就要停 | 对应 issue 的评论：做到哪、卡在哪、下一步 |
| 律师答复落成规则 | `docs/agents/complaint-rules.md`，并更新 #32 |

- **#32 正文是确认单状态的唯一来源**。顶部两行 `状态:始` / `状态:终` 注释之间的内容由 `.claude/hooks/project-status.sh` 打印给每个新会话，改的时候保留这两行；其他 issue、PR 里写的「未发出」「待回复」可能已过时。
- 用户说的进展（「发过了」「律师回了」）和台账不一致时，以用户说的为准，并当场改台账。
- 改正文前重新读一次最新正文，只改自己那几行，避免盖掉别的会话刚写的内容。

## 常用操作

一律用 `gh api`（REST）：云端会话里 `gh issue`、`gh pr` 走 GraphQL，会返回 403；`gh api` 在本地和云端都能用。下面 `$R` 指 `repos/phootako630/legal-doc-gen`。

- 创建：`gh api $R/issues -f title="标题" -F body=@<正文文件> -f 'labels[]=<标签>'`。多行正文写入 UTF-8 文件，再用 `@` 传入。
- 读取：`gh api $R/issues/<编号>`，评论在 `gh api "$R/issues/<编号>/comments?per_page=100"`。
- 列表：`gh api "$R/issues?state=open&per_page=100&page=1" --jq '.[] | select(.pull_request | not) | "\(.number) \(.title)"'`；返回里混有 PR，要滤掉；满 100 条时翻下一页，按需加 `&labels=<标签>`。
- 评论：`gh api $R/issues/<编号>/comments -F body=@<正文文件>`。
- 改正文：`gh api -X PATCH $R/issues/<编号> -F body=@<正文文件>`。
- 标签：加 `gh api $R/issues/<编号>/labels -f 'labels[]=<标签>'`，去 `gh api -X DELETE $R/issues/<编号>/labels/<标签>`；角色映射见 `docs/agents/triage-labels.md`。
- 关闭：`gh api -X PATCH $R/issues/<编号> -f state=closed`；需要解释时先添加评论。
- 子任务：先取子 issue 的数据库 id（`gh api $R/issues/<子编号> --jq .id`），再 `gh api $R/issues/<父编号>/sub_issues -F sub_issue_id=<id>`。不可用时在子任务正文顶部写 `Part of #<父编号>`，父任务用任务列表关联。

## Skill 中的 tracker 操作

- “发布到 issue tracker”：创建 GitHub issue。
- “读取相关 ticket”：按编号读取 GitHub issue。
- 关闭工作：采用项目对应的 issue / PR 工作流；创建 PR 时将其附到当前 Codex chat。

## Pull requests as a triage surface

**PRs as a request surface: no.** `/triage` 默认处理 issues。后续需要把外部 PR 纳入请求队列时，可将此值改为 `yes`，并使用 `gh api $R/pulls/<编号>` 等对应接口。

GitHub issues 与 PR 共用编号空间；引用编号有歧义时看 `gh api $R/issues/<编号>` 返回里有没有 `pull_request`。

## Wayfinding operations

- Map：单个 issue，标签 `wayfinder:map`，正文记录 Notes / Decisions-so-far / Fog。
- Child ticket：map 的子 issue，标签 `wayfinder:<type>`，type 为 `research` / `prototype` / `grilling` / `task`。执行 wayfinder 前检查并创建缺失的 wayfinder 标签。
- Blocking：优先使用 GitHub 原生 issue dependencies。读取 blocker 的数据库 id：`gh api repos/phootako630/legal-doc-gen/issues/<编号> --jq .id`；创建依赖：`gh api --method POST repos/phootako630/legal-doc-gen/issues/<child>/dependencies/blocked_by -F issue_id=<blocker数据库id>`。此 id 是数据库 id，不是 issue 编号或 node_id。不可用时在正文顶部写 `Blocked by: #<编号>, #<编号>`。
- Frontier：按 map 顺序检查开放子任务，排除仍有开放 blocker 或已有 assignee 的任务；原生依赖的开放 blocker 数见 `issue_dependencies_summary.blocked_by`，备用正文引用则逐项检查。
- Claim：`gh api $R/issues/<编号>/assignees -f 'assignees[]=phootako630'`。
- Resolve：评论记录结论后关闭 ticket，再把结论摘要和链接追加到 map 的 Decisions-so-far。
