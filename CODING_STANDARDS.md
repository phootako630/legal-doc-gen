# 编码规范

写、改或评审代码时读本文件。这里只列测试和 lint 查不出、要靠人判断的规则，一条一个判断；律师确认的填写规则等领域事实不在这里，见 [AGENTS.md](AGENTS.md)「按需阅读」与 [docs/agents/complaint-rules.md](docs/agents/complaint-rules.md)。

能机器检查的规范已由这些检查守住（CI 见 `.github/workflows/ci.yml`），评审不再对照：`backend/ruff.toml`、`backend/tests/test_repo_rules.py`、`frontend/eslint.config.js`（组件行数按不计空行与注释算）、`frontend/src/repo-conventions.test.ts`（彩色左边条除外，见「界面与文案」）、`frontend/tsconfig.json`，以及守住既有行为的 `backend/tests/` 下 `test_llm_client.py`、`test_ocr_concurrency.py`、`test_ocr_budget.py`、`test_contract_toc.py`、`test_file_parser.py`、`test_file_store.py`、`test_log_secrecy.py`。

## 分层与文件

- 业务逻辑放 `frontend/src/lib/` 与 `backend/app/services/`；组件只管展示与交互，路由只管收发请求。
- 解析、OCR、校验、查询、渲染等工具逻辑写成 `services/` 里可单独单测的函数；`agent/` 节点只做编排，不内联工具逻辑。
- 一个文件一个职责；文件头注释写清该文件管什么。
- 复杂业务逻辑用注释写意图（为什么这样做），不复述代码。
- `frontend/src/components/ui/` 是 shadcn/ui 生成代码：只用 shadcn CLI 增改，不手改。

## 类型与格式

- 前端类型写具体，不用宽泛类型糊过去。
- 前端风格照现有代码：单引号、分号、行宽 100；导入顺序为 标准库 → 第三方 → 项目内。
- 后端按 Python 3.10+ 写，函数带 type hints；请求 / 响应与 CaseState 用 Pydantic 模型。
- 不对整个仓库跑 `ruff format`：只格式化自己新写的代码，diff 只含真实改动。

## 界面与文案

约束新写和改到的界面；没改到的旧界面不为此单独返工。

- **强调不用彩色左边条**：卡片、列表项靠留白、字重和底色区分主次，除非有强业务理由。目前只有一处例外：审核页选中的字段，字段表的行（`FieldRow.tsx`）和材料面板标题条（`FieldHeading.tsx`）用同款竖条，因为行底色已用来表示字段状态，竖条让两边对得上。测试只拦常见写法，评审仍要对照；新增例外先在这里写明理由，再加进测试的例外名单。
- **说明文字默认不写**：表单字段、按钮下面只留律师做这一步必须知道的。来源、缺失 / 待核实 / 冲突提醒、出错原因、操作的后果（不能撤销、会丢内容、到期清除）属于必须知道的，不能为了简洁删掉。同一件事一页只写一次；上面这些必须知道的，在律师要用到的地方可以重复。
- **文案朴实**：标题、按钮、标签用完整、直接的日常说法，按钮写清动作（「重新生成」）；不写口号，不把句子压成短语堆叠。
- **一个概念一种叫法**：同一个东西在各个页面、提示和弹窗里用同一个词，以 [GLOSSARY.md](GLOSSARY.md) 为准；没收录的沿用界面上已有的叫法，不另起新词。不写律师看不懂的实现用语（如「模型标注」「字段抽取」），改说律师看到的结果。材料原文和法律术语保留原始称谓，不为统一叫法改动。
- **弹窗只有一层**：弹窗里还要确认或填写时，在同一个弹窗内换内容，或改成页面内流程；`window.confirm` 也算一层，日期选择、下拉菜单这类浮层不算。
- **颜色只表示状态**：主次先靠字号、字重和留白，红、黄、绿等颜色只用来表示状态或提醒。用 `frontend/src/index.css` 里现成的状态色（`status-missing`、`status-conflict`、`status-review`、`status-ok`），不直接写 `amber-50` 这类色号；不受此限的有：主按钮、选中项等用的主色（`primary`），以及要区分多种含义的原文高亮和起诉状预览标记。
- **徽章只给例外**：`Badge` 用于需要留意或处理的状态；正常状态、角色、页码等用普通文字。审核页的字段状态每一行都要写出来，「正常」也写，只是不用徽章。
- **整行可点**：行对应的内容能打开查看时（如「我的案件」里的案件），点整行就打开，主按钮是「重新分析」、「打开」收在「⋯」里的行也一样；行内按钮和菜单保留给键盘和读屏，点它们不再触发整行。编辑、重新分析、作废、删除等其他操作只放按钮；没有内容可打开的行（如起诉登记表）不绑。
- **加载不抖动**：异步内容出现前先占好最终尺寸的位置，加载完、出错时周围内容不移位。
- **骨架屏只有一种**：内容区加载统一用 shadcn 的 `Skeleton`（`components/ui/` 里没有就用 shadcn CLI 添加，不手写），形状照最终内容；按钮和进度提示里的「正在处理」用 `Loader2` 转圈。
- **参考真实产品**：新页面或大改版定布局和流程前，先看 Stripe、Linear、Notion 同类界面怎么做，不拿 AI 生成的示例当参考；组件沿用本项目已有的（`DataTable`、`RowActions`、`Notice`）。
- **改一处，查同类**：改了某种写法或交互，搜一遍同样的写法，兄弟页面一起改；只改这一种写法，不顺带翻修整页，这次不改的在 PR 里列出。删掉界面元素时，只为它服务的状态、接口调用和样式一并删掉。
- **做完先挑错，再删一轮**：交付前先对照本节逐条检查本次改动，有问题就改；再逐个看新增的文字和元素，去掉后律师照样能看懂、能操作的就删掉。

## 依赖与框架

- 新的必需依赖写进 `backend/requirements.txt` / `frontend/package.json`。
- 依赖缺失或版本不兼容时修依赖配置，不在代码里轮流尝试替代库或静默跳过功能；按文件格式选不同解析库不算降级。
- 结构化输出、重试等零件自行实现或用轻量库，不引入重型 agent 框架。
- checkpoint 的 saver 只在 `agent/checkpoint.py` 创建，别处经它取用。

## agent 节点

- 含 `interrupt()` 的断点节点里，interrupt 之前不放同步的贵活或副作用（OCR、LLM、写盘、计数）：resume 会从头重跑该节点，这类活放断点前的独立节点。

## 阻塞调用与线程池

- async 代码里不直接调用同步阻塞的活（同步 HTTP、PDF 解析 / 渲染），放所在模块自己的专用 `ThreadPoolExecutor`（参照 `ocr_engine._OCR_POOL`）。
- 默认线程池（`asyncio.to_thread`）只给登录校验这类短请求；路由与 agent 里的长活同样放专用线程池。

## LLM、OCR 与解析出错

- 要 JSON 结果的 LLM 调用传 `json_mode=True`，由 `llm_client.chat` 解析，调用方不自己剥代码块或外壳。
- 报错信息用中文并写明具体原因（如「第 N 页 OCR 超时」「OCR 处理失败：……」）。
- OCR / LLM 失败不吞掉：调用方把原因写进相关字段出处，提醒律师查看原件。
- 文件本身的问题（格式不支持、旧版 .doc、损坏）抛 `UnsupportedFileError` 并附中文说明；服务器故障（磁盘满、内存不足等）照常抛出，不说成文件有问题。
- 成本上限（OCR 页数预算等）触发时，在相关字段出处与起诉状里注明（`derived_fields.OCR_BUDGET_HINT`），不静默降级；因上限没读到的条款不按「合同未约定」处理。

## 安全与保密

- 日志只记字段 key、数量、页码、耗时、token；不写字段取值、文件名（常含当事人名称）、OCR 原文或可能含案件内容的异常原文。
- 新增落盘到 `backend/data/` 的文件仅属主可读写：目录 0700、文件 0600（参照 `services/file_store.py`）。

## 测试与验证

- 文档、skill 与本地脚本里的后端命令写 `python -m pip` / `python -m ruff` / `python -m pytest`，不写裸命令。
- 测试数据用虚构、合成或脱敏的，不从真实案卷抄主体名称、编号或条款原文。
- 改解析、OCR、抽取、来源锚定、金额日期处理或文书渲染时，用与改动相关的中文样例测，覆盖中文标点、全角字符、换行、扫描识别错误及金额单位。
- **界面改动附前后截图**：PR 改了页面上看得到的东西（布局、样式、文案、增删元素、交互状态）时，PR 描述的「Evidence」里直接贴出改动前和改动后的截图，每处变化一组，两张用同一页面、同一份虚构数据、同一窗口尺寸。全新页面没有「前」，注明「新页面」后只贴改动后。文字描述或只发在会话里的截图不能代替；实在截不了的，写明原因。截图和贴图的做法见 `run-app` skill「给 PR 贴前后截图」。
- 新规则或改抽取：补单测（如 `backend/tests/test_derived_fields.py`），并往 `backend/eval_fixtures/` 补一个体现该规则的虚构案卷，跑虚构案卷集 eval 回归（与 CI 同：在 `backend/` 下 `python scripts/eval_cases.py eval_fixtures --strict --baseline eval_fixtures/baseline.json`）。
