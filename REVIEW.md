# 评审说明

本文件给 Claude Code 自带的 `/code-review` 命令和托管的 Code Review 服务读，只管这两者报什么、定什么级别（Important / Nit）、跳过什么。它和项目自己的 `code-review` skill（`.claude/skills/code-review/`，按 Standards / Spec 两轴评审，不分级）不是一回事。

项目背景、编码规范和律师确认的填写规则不在这里重复，以原文为准：`AGENTS.md`、`CODING_STANDARDS.md`、`docs/agents/complaint-rules.md`。

评审意见用简体中文写；代码标识符、字段 key、文件路径保留原文。

## 这个项目里什么算 Important

### 静默错误

本系统最危险的错误是**静默错误**：审核页显示「正常」，但值是错的、本应标待核实，或回原文其实没有命中。律师看到「正常」就不再核对，这类错误会直接写进起诉状。可能造成下列情况的改动，一律报 Important：

- **来源锚定放宽**：回原文核对变松，使原本命中不了的值算作命中。例如按字面命中时不看数字边界（`2024-8-1` 命中了 `2024-8-15`），对地址、台数、日期套用金额等价比较，台数不要求挨着「台 / 部 / 数量」，被告住址只命中工商登记地址的前半截（后面还有幢、室号）却不标待核实，或命中的是别的主体的材料（如总包单位的工商信息）。现行口径见 `backend/app/services/anchoring.py` 文件头与 `backend/app/services/extraction.py` 里工商材料的判定；条款位置（`clause_no`）的首段最细条号按页核对，其余条号与说明文字按整份文件核对，是有意的设计（`anchoring.py` 里 `_match_clause_no`）；把首段条号也放宽到整份文件就属于锚定放宽。
- **违反宁缺勿造**：见 `AGENTS.md`「核心原则」的宁缺勿造一条与 `CODING_STANDARDS.md`「LLM、OCR 与解析出错」的成本上限一条。另有一处只写在代码里：律师在断点留空与请求里缺这个键要分开处理（`backend/app/agent/nodes.py` 里 `retention_node` 对 `payable_ratio` 的区分，#198），混为一谈会让派生规则替律师兜底填值。
- **扫描文字层当原文用**：扫描页上的扫描文字层被当作可信原文，没有按扫描页处理、没有标待核实（术语见 `GLOSSARY.md`）。

### 违反核心原则与红线

违反下列成文规则的改动报 Important，规则内容以原文为准：

- `AGENTS.md`「核心原则」：AI 不做最终判断（含该停下让律师确认的分歧被 agent 自行选定）、出处可追溯、宁缺勿造、校验用代码不用 LLM、可信度分层（让 confidence 决定字段状态也算静默错误）、模板渲染不自由生成。
- `AGENTS.md`「中文法律领域约定」：中文术语为准，证据原文保留，律师看到的界面、提示和文书用中文。
- `AGENTS.md`「安全红线」、`CODING_STANDARDS.md`「安全与保密」、`CODING_STANDARDS.md`「测试与验证」中测试数据须虚构的一条，以及按 `run_id` 读写案件、材料或快照时没有校验是本账号发起的案件（`AGENTS.md`「不在范围内」：各自只能访问自己发起的案件）。
- `CODING_STANDARDS.md`「agent 节点」「阻塞调用与线程池」「LLM、OCR 与解析出错」。

### eval 基线与缓存

CI 拦不住的两种情况报 Important：

- PR 改了 `backend/eval_fixtures/baseline.json`，使任一字段比原基线变差，且 PR 没有说明是落实律师答复或修正标准答案（`expected.json`）。
- PR 手改了录制缓存（`backend/eval_fixtures/*/cache/`），却没有像 README 里已有案件那样写明改了哪些值、为什么改。

## 最多算 Nit

- 命名、风格、重构建议、注释措辞，以及「原件 / 材料」一类用词（见 `GLOSSARY.md`）。
- 违反 `CODING_STANDARDS.md` 中 CI 不检查、也不改变行为的规则，例如导入顺序、对整个仓库跑了 `ruff format` 导致 diff 混入无关改动。
- 只改文档或 skill，且与代码一致的改动。

每次评审最多报 5 条 Nit。

## 不要报

- CI 已经检查的内容：见 `CODING_STANDARDS.md` 开头列出的检查，以及 `.github/workflows/ci.yml` 里的 eval 严格回放（缓存未命中、基线门槛）。
- 生成文件：`frontend/src/components/ui/`（shadcn 生成）、`frontend/pnpm-lock.yaml`、`backend/eval_fixtures/*/materials/` 下的 PDF、`backend/eval_fixtures/*/cache/` 里的录制返回内容（是否手改按上面「eval 基线与缓存」判断）。
- 法律结论本身是否正确：哪种请求权、管辖或计算规则适用由律师确认，记录在 `docs/agents/complaint-rules.md`。只有代码与该文件中注明确认单 / 补充答复 / 核对表题号的规则不一致时才报，并引用题号。这是 `AGENTS.md`「以代码为准」的一个窄例外：注明题号的条目记的是律师确认的领域事实，代码与它不一致说明代码没落实律师的答复。该文件其余部分（对代码的描述、标着「律师未明确」的开发口径）仍以代码为准，不据此报代码。不要用其他法域的诉讼流程或法律概念来质疑实现。

## 证据要求

- 关于行为的断言要引用源码的 `file:line`，不能只凭函数名或变量名推断。
- 报静默错误时，写出能触发它的具体输入，例如什么样的原文、什么样的抽取值，以及审核页会显示什么。
