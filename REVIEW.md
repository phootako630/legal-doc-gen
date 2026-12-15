# 评审说明

本文件给 Claude Code 自带的 `/code-review` 命令和托管的 Code Review 服务读，只管这两者报什么、定什么级别（Important / Nit）、跳过什么。它和项目自己的 `code-review` skill（`.claude/skills/code-review/`，按 Standards / Spec 两轴评审，不分级）不是一回事。

项目背景、编码规范和律师确认的填写规则不在这里重复，以原文为准：`AGENTS.md`、`CODING_STANDARDS.md`、`docs/agents/complaint-rules.md`。

评审意见用简体中文写；代码标识符、字段 key、文件路径保留原文。

## 这个项目里什么算 Important

### 静默错误

本系统最危险的错误是**静默错误**：审核页显示「正常」，但值是错的、本应标待核实，或回原文其实没有命中。律师看到「正常」就不再核对，这类错误会直接写进起诉状。可能造成下列情况的改动，一律报 Important：

- **来源锚定放宽**：回原文核对变松，使原本命中不了的值算作命中。例如按字面命中时不看数字边界（`2024-8-1` 命中了 `2024-8-15`），对地址、台数、日期套用金额等价比较，台数不要求挨着「台 / 部 / 数量」，被告住址只命中工商登记地址的前半截（后面还有幢、室号）却不标待核实，或命中的是别的主体的材料（如总包单位的工商信息）。现行口径见 `backend/app/services/anchoring.py` 文件头与 `backend/app/services/extraction.py` 里工商材料的判定；条款位置（`clause_no`）按整份文件跨页核对是有意的设计。
- **核对失败没有提醒**：回原文比对失败的值没有标「待核实」，或「原文未找到」的提醒没有同时出现在审核页和起诉状里。
- **用兜底值代替缺失**：无法确定的字段不再是 `value=null` 或【待补充】，而被填成默认值、推测值或其他字段的值。律师在断点留空与请求里缺这个键要分开处理，不能混为一谈。
- **把没读到当成未约定**：因 OCR 页数预算（`OCR_BUDGET_HINT`）、附件未上传或识别失败而没读到的条款，被当作「合同未约定」处理。
- **扫描文字层当原文用**：扫描页上的扫描文字层被当作可信原文，没有按扫描件处理、没有标待核实（术语见 `GLOSSARY.md`）。

### 违反核心原则与红线

违反下列成文规则的改动报 Important，规则内容以原文为准：

- `AGENTS.md`「核心原则」：AI 不做最终判断（含该停下让律师确认的分歧被 agent 自行选定）、出处可追溯、宁缺勿造、校验用代码不用 LLM、模板渲染不自由生成。
- `AGENTS.md`「中文法律领域约定」：中文术语为准（不得把法定代表人与负责人、违约金与利息、检验合格日期与验收日期等概念当同义词），证据原文保留，律师看到的界面、提示和文书用中文。
- `AGENTS.md`「安全红线」与 `CODING_STANDARDS.md`「安全与保密」，以及按 `run_id` 读写案件、材料或快照时没有校验是本账号发起的案件。
- `CODING_STANDARDS.md`「agent 节点」「阻塞调用与线程池」「LLM、OCR 与解析出错」。

### eval 基线与缓存

CI 拦不住的两种情况报 Important：

- PR 改了 `backend/eval_fixtures/baseline.json`，使任一字段比原基线变差。`backend/eval_fixtures/README.md` 只允许在结论变好或新增案件时更新基线。
- PR 手改了录制缓存（`backend/eval_fixtures/*/cache/`），却没有像 README 里已有案件那样写明改了哪些值、为什么改。

## 最多算 Nit

- 命名、风格、重构建议、注释措辞，以及「原件 / 材料」一类用词（见 `GLOSSARY.md`）。
- 违反 `CODING_STANDARDS.md` 中 CI 不检查、也不改变行为的规则，例如导入顺序、对整个仓库跑了 `ruff format` 导致 diff 混入无关改动。
- 只改文档或 skill，且与代码一致的改动。

每次评审最多报 5 条 Nit。

## 不要报

- CI 已经检查的内容：见 `CODING_STANDARDS.md` 开头一段列出的检查，以及 `.github/workflows/ci.yml` 里的 eval 严格回放（缓存未命中、基线门槛）。
- 生成文件：`frontend/src/components/ui/`（shadcn 生成）、`frontend/pnpm-lock.yaml`、`backend/eval_fixtures/*/materials/` 下的 PDF、`backend/eval_fixtures/*/cache/` 里的录制返回内容（是否手改按上面「eval 基线与缓存」判断）。
- 法律结论本身是否正确：哪种请求权、管辖或计算规则适用由律师确认，记录在 `docs/agents/complaint-rules.md`。只有代码与该文件写明的规则不一致时才报，并引用题号或条目。`AGENTS.md` 说文档与代码不一致时以代码为准，这里是例外：`complaint-rules.md` 记的是律师确认的领域事实，不是对代码的描述，代码与它不一致说明代码没落实律师的答复。不要用其他法域的诉讼流程或法律概念来质疑实现。

## 证据要求

- 关于行为的断言要引用源码的 `file:line`，不能只凭函数名或变量名推断。
- 报静默错误时，写出能触发它的具体输入，例如什么样的原文、什么样的抽取值，以及审核页会显示什么。
