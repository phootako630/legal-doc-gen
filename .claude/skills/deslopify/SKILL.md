---
name: deslopify
description: 只读排查一块代码里补丁叠补丁、可以精简的地方；或实现用户从上一轮排查里选中的几条。
argument-hint: "可选：要排查的模块或主题（如 验收台数和出处提醒）；要实现时写「实现 622」"
disable-model-invocation: true
---

# 精简排查

精简是指**行为不变**，代码更好懂。行为指律师看得到的一切：字段取值、字段状态、出处文字、起诉状全文、页面。

不带「实现」就做排查，做完停下等用户选；用户选中了条目才做实现。

## 排查

只读：工作区保持原样，结果只发在对话里。

1. **定范围。** `git fetch --depth=1000 origin master`（云端克隆是浅的，不补历史查不到来历），记下 `origin/master` 的短 SHA，读这个提交的代码。一轮只看一块：一个主题连同它的调用方、测试和虚构案卷。用户没指定时，从近期改得最多、同类 issue 反复出现的地方选一块。
2. **查重。** 读相关的开放 issue、进行中的 PR、近期合并的 PR，以及用户做过的决定。已有 issue 的只引用编号；正在讨论整块替换的代码不提精简。几个 issue 出自同一个根源的，这本身就是一条发现。
3. **整体读。** 先读 `CODING_STANDARDS.md`、`GLOSSARY.md` 和相关 ADR，再把这一块当作今天第一次写来看：哪些状态、分支、函数只是一次次改动留下的。每条候选都追到真实调用方和测试。
4. **查来历。** 本项目很多看着多余的判断是**保护性判断**：律师答复、真实案卷或评审发现的误判逼出来的。要删或合并的每个分支、正则、提醒，用 `git log -S`、注释里的 issue 号、确认单题号（`docs/agents/complaint-rules.md`）和虚构案卷的 `NOTES.md` 查出它在防什么、由哪条测试守着。查不到的标「来历不明」，交用户判断。

重点看（不限于这些）：

- **拿文字当状态**：规则在出处文字里找字样来判断，或从拼好的句子里往回删字。考虑改成字段上的标记，或先收集原因、最后拼一次。已存的案件和快照里没有新标记，写明怎么兼容。
- **例外套例外**：同一族正则或条件不断加反例。找有没有一个说得清的概念能替掉这一族。
- **同一条规则写了几份**：前后端之间、`agent/` 与 `services/` 之间。只合并出自同一条律师规则或同一个领域概念的；只是长得像的（如「检验合格日期」与「验收日期」）各留各的。
- **没人用的**：函数、参数、接口、给旧数据留的分支。接口要查前端和线上访问日志，旧数据分支要对照 `backend/app/config.py` 里的保留天数。
- **测试**：几条测试守同一件事，或照抄实现、断言内部细节。断言律师看到的文字的测试守的是行为，保留。

### 报告

开头写短 SHA 和范围，然后按价值排序，分三组：

- **可以直接改**：行为不变，来历已查清。
- **要先定做法**：涉及数据结构、接口、模块边界，或来历不明。
- **疑似 bug**：单独列，写明触发条件，以及复现过没有。

每条写：位置（`file:line`）和调用方；现在为什么难懂；怎么改；它在防什么、依据在哪；怎么证明行为没变；会和哪个进行中的 PR 改到同一个文件。

只列改完确实更好懂的；命名、格式、单纯搬动位置不算。没有值得改的就直说，这是正常结果。最后问用户选哪几条，到此结束。

### 用户选完之后

写回 tracker（做法见 `docs/agents/issue-tracker.md`），别的会话才接得上：选中的开 issue，已有 issue 的写成评论；用户说不做的，连同理由写在同一处，下一轮查重时看得到。疑似 bug 各开一个 issue，标签 `bug`、`needs-triage`；要问律师的加进确认单台账 #32 的候选题。

## 实现选中的条目

1. **看冲突。** `python .claude/skills/parallel-issues/scripts/board.py <issue 编号>`。列在「会和别人改到同一个文件，先等」里的，告诉用户在等哪个 PR，先不动手。
2. **改。** 一条一个 commit，默认放在同一个 PR，只改选中的条目。途中发现的 bug 另开 issue。`prompts/`、`backend/eval_fixtures/` 里已有的案卷和基线、`docs/agents/complaint-rules.md` 保持原样：提示词改一个字，eval 的录制缓存就对不上。
3. **证明行为没变。** 要改的分支没有测试或虚构案卷走到时，先补一条在改动前就通过的测试，再动手。改完做下面几项：
   - **逐字对比**：CI 的 eval 门槛只比对错、来源和页码，起诉状里少一处「待核实」也会通过。所以改动前后各跑一遍，比较每个案件的字段和起诉状全文，diff 必须为空。两遍要在同一天跑，在仓库根目录执行（`OUT` 换成 scratchpad 里的新目录）：

     ```bash
     OUT=<scratchpad>/deslopify && mkdir -p "$OUT" && export LC_ALL=C.UTF-8
     export DEEPSEEK_API_KEY=sk-dummy DASHSCOPE_API_KEY=sk-dummy
     git worktree add --detach "$OUT/base" "$(git merge-base origin/master HEAD)"
     run() { (cd "$1/backend" && python scripts/eval_cases.py eval_fixtures --strict --baseline eval_fixtures/baseline.json --out "$2" > "$2.log" 2>&1) || echo "eval 没通过，看 $2.log"; }
     run "$OUT/base" "$OUT/before" & run "$PWD" "$OUT/after" & wait
     diff -r -x report.md -x results.json "$OUT"/before/*/ "$OUT"/after/*/ && echo "逐字相同"
     git worktree remove "$OUT/base"
     ```

   - **后端测试**：在 `backend/` 下跑 `python -m pytest -q` 和 `python -m ruff check .`。已有断言不改，只允许改 import 路径；选中的条目就是整理测试时，逐条写明删掉的断言由哪条测试接着守。
   - **改了前端**：在 `frontend/` 下跑 `npx tsc -b && npx eslint . && npx vitest run`。

   diff 不为空说明行为变了：改到相同为止，或者把差异拿给用户，由用户决定这一条还做不做。
4. **开 PR。** 描述按 `pr` skill 写，「Evidence」写逐字对比和测试的结果，每条注明对应的 commit。没跑的检查写明原因。评审由用户决定要不要跑 `pr-review-loop`。
