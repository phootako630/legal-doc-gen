---
name: review-packet
description: 评审 PR 之前使用：一条命令取齐 PR 描述、关联 issue、前几轮评审、diff 和 CI 结果，主会话与两个评审子 agent 共用，不各自重复取。
---

# 评审取材

```bash
python .claude/skills/review-packet/scripts/review_packet.py <PR 编号> --out <scratchpad>/packet
```

它打印 HEAD、对比点、轮次、CI 结果和文件清单。PR 没写清关联 issue 时加 `--issue <编号>`。

用法：

- 给 Standards、Spec 子 agent 的提示词里写明 packet 目录：Standards 读 `code.diff`、`tests.diff`；Spec 再加 `spec.txt`。从第 2 轮起两边都读 `prior-reviews.txt`，先看 `since-last-review.diff`。告诉它们这些已经取好，不再跑 `git diff`、`gh api`；diff 外的代码照常到仓库里读。
- 主会话只读清单和 `spec.txt`，不通读 diff；子 agent 报告回来后，只看要核实的那几处。
- **CI 已通过的检查不重跑**：全量 pytest、ruff、eval、vitest、tsc、eslint。只跑为复现某条意见写的最小测试。CI 没跑完或失败的，在评论里写明，也不在本地补跑全量。
