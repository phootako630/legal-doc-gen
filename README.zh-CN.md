# 安装合同纠纷起诉状生成系统（v2）

[English](./README.md) | **中文**

面向律师团队的 Web 应用：律师上传案件材料（审批表、安装 / 买卖合同、电梯监督检验报告等），agent 自动完成材料清点、字段抽取、交叉校验，并按律师确认过的填写规则推出原告、台数、违约金、管辖法院等内容；律师审核确认后，一键生成带黄色复核高亮的民事起诉状（约定仲裁时为仲裁申请书）Word 文档。

> **v1 → v2**：v1 是固定流水线（`upload → 清点 → 抽取 → 校验 → 生成`，控制流写死）。v2 将核心处理改为 **agentic**：由带工具的 LangGraph agent 驱动控制流，按需 OCR 扫描页，用确定性代码自校验，在关键分歧点暂停问律师（human-in-the-loop）。
>
> **当前状态**：已部署上线供律师试用（UAT），用于验证 AI 抽取准确率和律师使用体验。站点有中文登录页，账号凭管理员的邀请链接开通，走 HTTPS。案件状态存在本机 SQLite 里，服务重启后可以接着审核，超过 7 天自动清除。另有**线上案件快照**（原件、模型调用返回、律师最终确认的字段）保留 180 天（律所合伙人与负责人同意），只用于导出成 eval 案卷、统计抽取质量；另可存系统生成的全文和律师自愿交回的定稿，默认关闭。
>
> **新近上线**：
> - **我的案件与后台分析**（[#359](https://github.com/phootako630/legal-doc-gen/issues/359)、[#373](https://github.com/phootako630/legal-doc-gen/issues/373)）：7 天内随时回来接着做，离开页面分析照常进行。
> - **原生 Word 导出**（[#381](https://github.com/phootako630/legal-doc-gen/issues/381)）：下载的是真正的 `.docx`，版式按律师自己写的诉状排。
> - **起诉登记表**（[#392](https://github.com/phootako630/legal-doc-gen/issues/392)）：管理员看得到收到的起诉要求做没做，并可指派律师。
> - **拆分合并的 PDF**：整案材料合成一份 PDF 的，在上传页拆开。
> - **使用说明**：放在系统里，管理员另有一个标签。

## 使用演示

以下全部是虚构数据（`backend/eval_fixtures/虚构安装案A`：审批表、扫描版安装合同、三份监督检验报告）。

**1. 上传、确认材料类型、读取材料、断点问律师**：合同约定了质保金，agent 暂停，问律师本次起诉的欠款包不包含质保金。

![上传与处理](docs/media/demo-upload.gif)

**2. 审核工作区**：点字段，右侧材料面板跳到出处页，文字页上框出命中位置；↑ / ↓ 切换字段。

![审核工作区](docs/media/demo-review.gif)

**3. 预览与导出 Word**：系统填入的内容黄色高亮，方便最后复核。

![预览与导出](docs/media/demo-preview.gif)

## 一览

### 架构

- **三层**：React 单页应用（上传 → 处理 → 审核 → 预览）调用 FastAPI 后端；后端运行 LangGraph agent，agent 调用 `backend/app/services/` 里与框架无关的工具。
- **agent 图**：一个案件依次经过固定节点：
  1. `approval_ocr`：扫描审批表 OCR。
  2. `intake`：清点上传了哪些材料，纯代码。
  3. `case_contract`：有几份合同、其中有扫描件时，识别各份扫描合同开头几页，按合同编号对照审批表认本案合同，之后各步只看它。
  4. `contract_choice`、`orders`：认不准时停下来问律师，只诉其中一份、一份主合同加几张订单、合并起诉（还不支持）或不确定；指定了订单的，读出订单的台数、金额，与审批表比对提醒。选后两种的不取扫描合同的内容，留空请律师核对。
  5. `extract`：LLM 结构化抽取字段。
  6. `ocr_augment`、`report_ocr`、`signature_ocr`、`contract_scan`：扫描合同与报告逐页 OCR，找到所需条款即停；签约日期被印章遮挡时对签署栏专门再识别一次；读设备清单。
  7. `qty_check`、`retention`、`validate`：问律师的断点。

  每个断点都是 LangGraph 的 `interrupt`，案件状态 checkpoint 到 SQLite，律师作答、刷新或稍后回来，agent 都从原处继续。
- **分工**：LLM 只把值和条款原文从材料里读出来，其余全部由确定性 Python 代码完成：
  - 把每个值放回原文找到出处页；
  - 金额与台数勾稽；
  - 执行律师确认的填写规则；
  - 起诉状模板填槽。

  填好的起诉状由后端排成 Word 文件，和网页预览的内容一起返回。律师在审核页每改一处，同一套校验立即重算（`POST /api/validate`，不调模型）。
- **外部服务**：LLM 用 DeepSeek，备用 Qwen；OCR 用 DashScope 的 Qwen 多模态。API Key 只放服务器。

详见 [系统架构](#系统架构) 与 [数据流](#数据流agent-会话--human-in-the-loop)。

### 效果评估

- **真实案卷**：`backend/scripts/eval_cases.py` 不经浏览器，在律师已写好诉状的真实案件上跑完整流程，逐字段打分。最近一次 14 个真实案件、312 个计分字段对了 311 个（超过 99%），没有静默错误。真实案卷只放服务器，不进仓库。
- **虚构案卷进 CI**：每个 PR 用录制好的 OCR 与 LLM 返回严格回放 [`backend/eval_fixtures/`](./backend/eval_fixtures/README.md) 里 74 个完全虚构的案件，不联网、不花钱。任一字段比提交的基线变差、本应显示「正常」的字段多了提醒、核对过的页码由对变错，或者改动发出了没录过的请求，CI 即失败。
- **不只看准确率**：报告还统计：
  - 来源文件取错的字段；
  - **静默错误**：值是错的，审核页却显示正常。

  每个错误或缺失的字段还只凭录制的 OCR 文字归因：抽取错误、疑似 OCR 识别错、该页没 OCR、值不是来自 OCR、规则拼接措辞。据此判断下一步该改 OCR 还是抽取。
- **从线上回到 eval**：线上每个案件留 180 天快照。律师导出过的案件可转成 eval 案卷零费用回放，律师最终字段就是标准答案；快照还用于抽取质量报告（律师改了哪些字段、静默错误）。
- **裁判与追踪**：规则拼接的整句可交给白名单内的 LLM 裁判打分（CI 里只提示，正在校准）；`--langfuse` 把每个案件的调用发到自托管 Langfuse 查看。

详见 [效果评估](#效果评估eval)。

---

## 核心原则

- **AI 不做最终判断**：agent 只抽取、校验、提议，由律师确认和修改。字段冲突、台数对不上或没有验收报告印证、质保金比例等关键分歧点，agent 暂停问律师；材料缺失在上传页提示，律师可补传或选择按现有材料继续。
- **校验用代码，不用 LLM**：金额勾稽、台数三源比对、格式校验，以及律师规则里的推算（违约金金额、起算日、法院名称等），一律由确定性 Python 代码完成。LLM 只负责把数字和条款原文抽出来。
- **出处可追溯**：每个字段值都标注来源文件，以及逐页锚定得出的**已验证真实页码**，不用 LLM 自己报的页码。
- **宁缺勿造**：无法确定的字段标为缺失，绝不编造。回原文比对没命中的值标「待核实」，审核页和起诉状里都会提醒律师。
- **模板渲染，不自由生成**：起诉状由结构化字段加律师模板确定性填槽，LLM 不写全文。

---

## 主要功能

| 功能 | 说明 |
|---|---|
| 材料解析 | 可解析 PDF、Word、扫描件 PDF（一次合计 ≤ 200 MB）。客户把整案材料合成一份 PDF 传来时，律师在材料确认页看缩略图拆分，错放的页可归回所属材料；漏传的材料可补传，已上传的不用重传。带扫描仪隐形文字层的扫描件按扫描件重新识别。扫描件不整份 OCR，agent 只读需要的页（付款 / 违约 / 争议条款、签章页、设备清单、验收报告），找到即停，单案扫描合同最多 80 页；扫描验收报告每份的首页都读，首页以外最多 30 页，数出的台数少于合同台数时再接着往后读；合计最多 200 页；识别失败或没认全的页自动重试一次，条款可能在仍没读到的页上时，字段留空并写明是第几页，不当作「合同未约定」；要看标题才能认出类型的（如文件名只有编号的扫描件），上传时只识别首页 |
| 材料确认 | 上传后逐份显示系统识别的类型：审批表 / 合同 / 补充协议 / 验收报告 / 战略或框架合同 / 签证、报价、结算资料（不读取，金额由律师自行核对）；认错可下拉改，按改后的类型重算缺哪些材料 |
| 字段抽取与锚定 | 审批表结构字段直取，合同条款原文保留。抽取值回原文逐页命中，没命中的标待核实。按值的种类比对：金额、日期还认等价写法（`90,000.00` ↔ `90000`），地址、台数里的数字不按金额等价算；按字面命中时守数字边界（含小数部分），`90000` 不会命中 `90000.50` 或账号里的一段。被告住址、法定代表人只取工商登记材料 |
| 交叉校验 | 金额勾稽（总额 = 已付 + 未付）、签约 / 合同 / 验收三源台数、信用代码校验位、日期 |
| 律师填写规则 | 多轮《起诉状规则确认单》落成代码（`services/derived_fields.py`、`services/payment_nodes.py`），覆盖以下内容：<br>• 原告拼接（总公司 + 分公司 / 独立公司）<br>• 买卖 / 安装措辞<br>• 台数口径（含 VGE 家用电梯）<br>• 付款节点引用（按「已付 + 欠款」的累计比例找欠款对应的条款项）<br>• 补充协议、战略 / 框架合同（只取其中的条款）<br>• 违约金与逾期利息（按费率、一次性金额、按日固定金额、上限）<br>• 质保金未到期（只诉已到期部分）<br>• 已付 / 欠款比例<br>• 管辖法院与管辖句（争议条款只写按别的合同处理、而那份合同没读到的，留给律师）<br>• 仲裁申请书切换 |
| 断点问律师 | 字段冲突、合同与验收报告台数不一致（或没有验收台数可印证）、合同有质保金（选本次起诉含不含质保金）时暂停，律师选定后继续；暂不确定的可以留空 |
| 审核页 | 中文字段表，显示状态、来源、页码，按当事人 / 合同与金额 / 付款与违约条款 / 管辖与文书分组，可勾选「只看需处理的」；所有字段可编辑，可对单个字段提交问题反馈。每改一处，「需处理」清单、冲突标记和就绪度由代码即时重算，与起诉状一致。扫描件和文字版 PDF 可在审核工作区查看（文字版 PDF 与扫描件一样暂存 7 天）。修改自动保存在服务器，刷新页面直接回到案件；同一案件在两处打开时，旧页面不会覆盖新内容 |
| 我的案件 | 列出本人发起、还没清除的案件：被告、项目、发起时间、状态（分析中 / 等您选择 / 待审核 / 已生成起诉状 / 分析失败）和几天后清除。换电脑、关掉浏览器后重新登录，点开就能接着做。分析在后台进行，不用等在进度页：可以离开去上传、审核别的案件，每个账号最多同时分析 2 个，结束时右下角提醒；分析失败的可以「重新分析」，从中断处接着跑，不用重新上传。案件只有发起的账号能看到，7 天后到期，不能再打开（线上案件快照另行保留 180 天，见下） |
| 审核工作区 | 左边字段表，右边上传材料，点字段跳到出处页。PDF 在浏览器里用 PDF.js 渲染（分段请求、字体自托管）；文字页由后端按锚定命中算出框的位置、前端只画框，扫描页只跳页，Word 显示解析文本并高亮命中片段。面板另说明：<br>• 缺失字段：列出已读取 / 未读取的材料页<br>• 「原文未找到」的字段<br>• 冲突字段：按来源分标签（断点选择时同样可用）<br>• 律师改过的字段、按规则推出的字段、多处命中的值<br>按网页宽度分三档布局（并排、并排且左侧导航收起、抽屉），分隔条可拖动并记住宽度；↑ / ↓ 切换字段、回车编辑。这是唯一的审核界面，没有开关可退回旧页面 |
| 起诉状导出 | 预览页标出还有几处【待补充】，并逐条列出是哪一栏、为什么留空。下载的是原生 Word 文件（`.docx`），版式按律师自己写的诉状排，保留黄色高亮，方便最后复核。预览的字体、缩进、空行和落款位置与它基本一致。文件随预览一起返回，断网时也能下载；登录过期后可能要先重新登录，之后直接下载，不用重新生成 |
| 原告信息表 | 全所共用的原告信用代码 / 负责人 / 住址底表。所有人可查看、下载 Excel；管理员可上传新版或回退历史版本 |
| 登录与账号 | 管理员在「账号管理」页生成邀请链接，律师点开后自己设密码，之后用手机号登录（不开放注册，不发短信）；忘记密码由管理员发重设链接。7 天免登录，律师可自行改密码，连续输错密码会锁定。只有「律师」「管理员」两种角色：管理员可邀请、停用账号，更新原告信息表和维护起诉登记表，打不开其他律师的案件 |
| 起诉登记表 | 管理员登记律所收到的起诉要求（可粘贴附件文件名，可导入 / 导出 Excel），系统按合同编号标出谁在做、什么时候生成了起诉状，收到超过 3 天没开始的标红。只显示合同编号、被告、项目、经办律师和时间，不显示案件内容。可指派律师，该律师只能看这条登记，看不到备注和实际由谁办理；律师点「已收到」后，管理员能看到谁还没确认，另可查看指派记录。同一被告有几条没完成的登记时会提示，方便律师决定是否合并起诉 |
| 使用说明 | 左侧导航最后一项。律师看到做一个案件的步骤、四种状态怎么处理、下载前后要注意什么；管理员另有账号管理、原告信息表、起诉登记表的说明。文中引用的按钮名称和期限由前端测试与界面、后端配置比对，改了没同步会报错 |
| 运维 | 运行日志只记字段名、耗时、token 和账号名，不记案件内容。在此基础上：<br>• 按账号统计使用量，查看律师反馈（审核页的字段反馈，以及任何一步都能点页头「意见反馈」提交的意见反馈）<br>• 按配置的单价统计每案 / 每节点 / 每模型的成本，错误按固定类别统计，律师在断点停留时长与放弃率<br>• 每天在服务器上写运行小结，超过阈值的项单列「需要关注」（分析中断、OCR 失败率、改用备用模型、启用付费 key、Key 连通性）；配了发信邮箱时另发一封每日反馈汇总邮件给维护者（小结 + 前一天的意见反馈 + 字段反馈与近 7 天统计，字段反馈不带说明原文）<br>• 前端上报浏览器报错与接口 5xx（只报错误类型和所在步骤，不报错误原文）<br>GitHub Actions 审批后自动部署。健康检查分存活（`/healthz`）和就绪（`/readyz`：数据库读写、磁盘余量、Key 已配置）两层，新版本不就绪自动回滚。CI 另检查前后端依赖有没有已知漏洞，Dependabot 每周提依赖更新 |
| 线上案件快照 | 每个案件留一份快照：上传的原件、LLM / OCR 调用的返回、断点处的问题与律师回答、交给律师的字段与校验结论、律师最终确认的字段。保留 180 天，目录 0700、文件 0600，写快照失败不影响律师的流程。打开 `FINAL_DRAFT_ENABLED` 后，每次生成都把系统全文存进快照；律师可在预览页或「我的案件」自愿交回定稿（实际使用的 Word），或标记「未修改，直接使用」，同样存进快照、一起到期删除；案件到期后，还没交的仍可在「我的案件」页补传（见 [ADR 0003](docs/adr/0003-keep-final-drafts.md)）。用途：<br>• 导出成 eval 案卷，在开发者电脑上零费用严格回放，律师的最终版本就是标准答案<br>• 直接统计抽取质量：哪些字段律师最常改、静默错误、confidence 与改动率是否对得上、断点是否总选同一个候选 |

---

## 技术栈

| | |
|---|---|
| 前端 | React 19 + Vite + TypeScript（strict）+ Tailwind CSS + shadcn/ui + TanStack Table；审核工作区用 PDF.js（`pdfjs-dist`），登录页画面用 Three.js |
| 后端 | FastAPI（CI 与 Docker 用 Python 3.11）+ PyMuPDF（PDF）+ python-docx（读 Word 材料、生成起诉状 `.docx`） |
| Agent 编排 | LangGraph（状态图 + `interrupt` 断点 + SQLite checkpoint；只用图和检查点，不引入 LangChain 本体） |
| OCR | Qwen 多模态（阿里云 DashScope 国际站，默认 `qwen3.8-flash`；可配付费备用 key；改 `DASHSCOPE_HOST` 可换成国内站，key 也要一起换） |
| LLM | DeepSeek API（`deepseek-flash`，2026-10-17 起官方指向 V4.1-Flash-1017；通过 OpenAI SDK 调用，启用结构化输出） |
| eval 链路追踪 | 自托管 Langfuse（装在开发者电脑上，只用于开发与 eval；线上系统不接） |
| 部署 | Docker Compose（backend + nginx）、Let's Encrypt HTTPS、GitHub Actions 审批后自动部署 |

---

## 材料形态与来源可靠性分级

一个典型案件通常含三类材料，形态和可靠性差异很大，agent 区别对待：

| 材料 | 形态 | 可靠性 | agent 策略 |
|---|---|---|---|
| **审批表** | 可解析文本、键值表单 | ⭐⭐⭐ 最高 | **主数据源**：合同类型、合同分公司、被告名称、合同号、台数、金额、联系人等直接取。被告住址和法定代表人不取审批表，改用工商登记信息 |
| **验收 / 监检报告** | 可解析文本 + 盖章图；也常是手机拍照的扫描件 | ⭐⭐ 中高 | **交叉校验源**：信用代码、安装地点、批准日期（取最晚一批）、台数（按报告首页计数）。扫描报告按需 OCR |
| **安装 / 买卖合同** | 常为纯扫描件（需 OCR） | ⭐ 有噪声 | **条款文本源**：付款、违约、质保金、争议解决条款，以及签章页、设备清单。只读相关页，找到即停 |

---

## 系统架构

```mermaid
flowchart TB
    subgraph Browser["浏览器 · React SPA（登录页 + 单页 Stepper）"]
        LG["登录 / 改密码 / 开通账号"]
        S1["Step 1 上传"] --> S2["Step 2 读取材料"] --> S3["Step 3 核对信息"] --> S4["Step 4 预览下载"]
        S4 --> DOCX["下载 Word<br/>保存 /api/generate 已返回的 .docx，不再发请求"]
        S3 --> MP["审核工作区材料面板（PDF.js）"]
        BR["我的案件 · 原告信息表 · 起诉登记表<br/>账号管理 · 使用说明"]
    end

    subgraph Server["服务器（Docker Compose）"]
        NG["nginx：静态页 + HTTPS + /api 反代"]

        subgraph Backend["FastAPI 后端（不对外，登录校验中间件）"]
            RAU["/api/auth/*"]
            RU["POST /api/upload<br/>POST /api/upload/split（拆分合并的 PDF）"]
            RA["POST /api/analyze/start（幂等，受理即返回，可带断点）"]
            RR["POST /api/resume（断点恢复）<br/>GET /api/cases · GET /api/case/{run_id}（我的案件）<br/>POST /api/case/{run_id}/reanalyze（重新分析）<br/>PUT /api/case/{run_id}/edits（自动保存）"]
            RG["POST /api/generate（模板渲染 + .docx）"]
            RB["/api/branches/*（原告信息表）"]
            RREG["/api/register/*（起诉登记表，限管理员）<br/>/api/my-entries（分给我的登记）"]
            RFD["/api/case/{run_id}/final-draft · /api/final-drafts/pending<br/>（定稿，默认关闭）"]
            RF["POST /api/feedback（字段反馈）<br/>POST /api/general-feedback（意见反馈）"]
            RV["POST /api/validate（改字段后重算校验）"]
            RM["GET /api/case/{run_id}/material/*（审核工作区）<br/>POST /api/case/{run_id}/material-view · POST /api/client-error"]

            subgraph Agent["LangGraph 状态图"]
                N0["approval_ocr 扫描审批表 OCR"] --> N1["intake 清点"] --> N1b["case_contract 按编号认本案合同"] --> N1c["contract_choice 本案合同断点<br/>orders 订单合计"] --> N2["extract 抽取"] --> N3["ocr_augment 扫描合同按需 OCR"]
                N3 --> N4["report_ocr 扫描报告 OCR"] --> N4b["signature_ocr 签署栏识别"] --> N5["contract_scan 设备清单 / VGE"]
                N5 --> N6["qty_check 台数断点"] --> N7["retention 质保金断点"] --> N8["validate 校验（冲突断点）"]
            end

            subgraph Tools["services/ 纯函数工具（框架无关）"]
                FP["file_parser / file_store"]
                OCR["ocr_engine"]
                ANC["anchoring / provenance / doc_search"]
                VAL["validators / confidence"]
                DER["derived_fields 律师规则"]
                REND["complaint_renderer 模板填槽<br/>complaint_layout / complaint_docx 分段、排成 Word"]
                RC["review_checks 改字段后重算"]
                MH["material_highlight / word_material 命中位置"]
                BT["branch_table / branch_registry"]
                REG["register_store / register_match / register_excel"]
            end

            DB[("data/ 卷：checkpoints.sqlite · uploads/（扫描件 + 文字版 PDF，7 天）· snapshots/（180 天）<br/>auth.sqlite · register.sqlite · branch_info.json · run_log.jsonl")]
        end
    end

    subgraph External["外部服务"]
        DS["DeepSeek API"]
        QW["阿里云 DashScope · Qwen OCR"]
    end

    Browser -->|HTTPS| NG --> Backend
    RA & RR --> Agent
    RU --> FP
    RG --> REND
    RB --> BT
    RREG --> REG
    RV --> RC --> VAL
    MP --> RM --> MH
    N2 & N8 --> ANC & VAL & DER
    N0 & N1b & N3 & N4 & N4b & N5 --> OCR
    Agent -.checkpoint.-> DB
    N2 & N3 & N8 -.-> DS
    OCR -.-> QW
```

---

## 数据流（agent 会话 + human-in-the-loop）

```mermaid
sequenceDiagram
    actor 律师
    participant FE as 前端 SPA
    participant BE as FastAPI + LangGraph
    participant CODE as 确定性代码（校验 / 律师规则）
    participant LLM as DeepSeek / Qwen OCR

    律师->>FE: 登录，拖拽上传 PDF / Word
    FE->>BE: POST /api/upload
    Note over BE: PyMuPDF / python-docx 逐页提取；<br/>扫描件只标记 is_scanned，原始文件落盘备 OCR
    BE-->>FE: files[]（text / pages / 类型 / 是否扫描件）

    律师->>FE: 确认材料类型，拆分合并的 PDF
    Note over FE: 缺材料在这里提示，<br/>律师可补传，也可按现有材料继续

    FE->>BE: POST /api/analyze/start（Idempotency-Key）
    BE-->>FE: 案件编号（受理即返回，分析在后台跑，前端轮询进度）
    BE->>CODE: intake 清点（有哪些材料）
    BE->>LLM: extract 抽取（结构化 JSON）
    BE->>LLM: 缺条款 / 签章页 / 报告 → 只 OCR 需要的页
    BE->>CODE: 逐页锚定 → 真实页码；律师规则推导派生字段
    opt 台数不一致 / 合同有质保金 / 字段冲突
        BE-->>FE: pending = confirm / conflict（interrupt 暂停）
        律师->>FE: 选定台数 / 支付比例 / 取值
        FE->>BE: POST /api/resume（decisions，可多轮）
    end
    BE->>CODE: validate 金额勾稽 / 台数三源 / 信用代码 / 日期
    BE-->>FE: CaseState（字段 + 校验 + 就绪度，pending=null）

    律师->>FE: 审核、编辑、提交反馈
    FE->>BE: POST /api/validate（每改一处）
    BE->>CODE: 重算校验（非 LLM）
    BE-->>FE: validations（面板与冲突标记和起诉状一致）
    律师->>FE: 点击生成
    FE->>BE: POST /api/generate（最终字段）
    BE->>CODE: complaint_renderer 模板填槽（非 LLM），complaint_docx 排成 .docx
    BE-->>FE: complaint_text（填空处带高亮标记）+ 分段 + .docx
    FE-->>律师: 预览 + 下载 Word
```

---

## 确定性校验与可信度分层

- **校验（代码，非 LLM）**：`validators.py` 做以下检查，其结论是审核页「冲突」态的唯一权威来源。
  - 金额勾稽（按分容差）
  - 台数三源一致：合同与验收报告不一致时暂停，由律师选定；差额正好是合同里的 VGE 家用电梯（无需验收报告）时不暂停。只有审批表不同时以验收报告为准，只提醒不暂停
  - 信用代码 18 位校验位
  - 日期合法性
- **可信度分层**：
  - 硬信号定状态（正常 / 缺失 / 冲突 / 待核实）。
  - 软信号给 `confidence`（0–100），只用于审核页排序和默认展开，计算方式为 `来源通道×40 + 锚定质量×30 + 自一致×20 + 模型自评×10`。
- **起诉状就绪度**：按模板实际填空统计「有值且不冲突」的占比，与预览页的【待补充】处数口径一致。不在页面上显示，用于 eval 与快照统计。

---

## 项目结构

```
legal-doc-gen/
├── AGENTS.md                        # AI 编码助手项目指令（总纲与索引）
├── CLAUDE.md                        # 供 Claude Code 导入 AGENTS.md
├── CODING_STANDARDS.md              # 编码规范（写、改或评审代码前读）
├── REVIEW.md                        # /code-review 的定级、跳过与证据要求
├── GLOSSARY.md                      # 领域词汇表（中文法律术语）
├── docs/agents/                     # 律师确认的起诉状规则，以及 issue tracker、triage 与领域文档说明
├── docs/adr/                        # 架构决策记录（中文）
├── docs/media/                      # README 演示 GIF（虚构数据）
├── .claude/skills/                  # 项目 skill（run-app、case-review、lawyer-questionnaire 等）
├── README.md / README.zh-CN.md      # 本文件（英 / 中）
├── prompts/                         # LLM Prompt 与起诉状模板
│   ├── prompt-a-extract.md          # 字段抽取（结构化）
│   ├── prompt-a-clauses.md          # 扫描合同条款抽取
│   ├── prompt-a-order.md            # 订单的台数、金额
│   ├── ocr-signature.md             # 签署栏识别（各方名称、签署日期）
│   └── complaint-template.md        # 起诉状模板（占位符）
│
├── frontend/                        # React 前端
│   ├── scripts/                     # pnpm icons：由 src/lib/scales-glyph.ts（天平标志唯一来源）重新生成
│   │                                # favicon.svg / .ico / apple-touch-icon.png，及产物一致性测试
│   └── src/
│       ├── components/{auth,accounts,cases,upload,processing,review,preview,branches,register,guide,layout,ui}/
│       │                            # review/：字段表、断点、审核工作区材料面板（MaterialPanel、WordText 等）
│       ├── hooks/                   # useComplaintFlow、useLiveValidations、useFieldKeyboard、useReviewLayout 等
│       └── lib/                     # 接口调用、审核字段与分组、审核工作区、PDF / Word 材料、
│                                    # 即时校验、错误上报、complaint-docx（Word 下载）
│
├── backend/                         # Python FastAPI 后端
│   ├── app/
│   │   ├── main.py  config.py
│   │   ├── routers/{auth,accounts,files,analyze,resume,cases,final_draft,validate,generate,branches,register,my_entries,
│   │   │            feedback,general_feedback,material,client_errors,extract}.py
│   │   ├── agent/{graph,state,nodes,runner,cases,checkpoint,register_sync}.py  # LangGraph 状态图 + SQLite checkpoint
│   │   └── services/                                         # 框架无关纯函数工具
│   │       ├── file_parser  material_type  file_store  file_names  doc_types  pdf_segments  pdf_split  ocr_engine  llm_client  prompt_loader
│   │       ├── extraction  anchoring  provenance  doc_search  validators  confidence
│   │       ├── text_layer  page_reads  contract_toc  case_contract  contract_choice  order_totals  clause_no  clause_location  clause_source  clause_absence  cn_numerals
│   │       ├── ocr_source  lawyer_source（按来源文字判断：是不是 OCR 来的、律师确认过没有）
│   │       ├── derived_fields  payment_nodes  dispute_choice  acceptance_report  equipment_list
│   │       ├── complaint_renderer  complaint_layout  complaint_docx（全文 → 分段 → .docx）
│   │       ├── review_checks  conflict_options  materials  material_location  material_highlight  word_material
│   │       ├── branch_table  branch_registry  excel_rows  company_lookup（预留）
│   │       ├── register_store  register_match  register_people  register_excel  # 起诉登记表
│   │       ├── auth_store  account_links  phone_number  login_guard  rate_limit  run_log  progress_table  llm_progress  upload_progress
│   │       ├── daily_summary  cost_summary  error_category  feedback_records  feedback_digest  mailer
│   │       ├── complaint_readiness（就绪度与冲突字段，agent / eval / 快照统计共用）  readiness（/readyz）
│   │       └── case_snapshot  final_draft  docx_check  case_mention  call_recorder  call_keys  snapshot_store  # 线上案件快照、定稿与调用录制
│   ├── scripts/{manage_users,list_feedback,usage_report,cost_report,daily_summary}.py  # 账号 / 反馈 / 使用统计 / 成本与错误 / 每日小结
│   ├── scripts/eval_cases.py + case_eval/                    # 案件 eval：真实案卷逐字段打分（案卷不进仓库）
│   ├── scripts/judge_calibrate.py                            # LLM 裁判校准（与人工判断对照）
│   ├── scripts/{prompt_length_report,payment_phrasing_stats,text_layer_diagnose}.py  # 诊断脚本
│   ├── scripts/{export_snapshots,snapshot_quality}.py        # 线上快照 → eval 案卷 / 抽取质量信号
│   ├── eval_fixtures/                                        # 74 个虚构案件 + 录制返回 + 基线（CI 用）
│   └── tests/                                                # pytest（虚构数据）
│
├── deploy/                          # nginx 配置、cert.sh、deploy.sh、backup.sh、中文部署指南
│   └── langfuse/                    # 自托管 Langfuse（开发者电脑，eval 专用）
├── docker-compose.yml
└── .github/                         # workflows/{ci,deploy}.yml、dependabot.yml、pip-audit-ignore.txt
```

`routers/extract.py` 中的 `POST /api/extract` 与 `GET /api/extract/progress` 是 v1 遗留接口，前端已不再调用；分析进度走 `GET /api/case/{run_id}/progress`。`POST /api/analyze`、`GET /api/analyze/progress` 与 `GET /api/analyze/result` 留给升级前打开的页面。

---

## 本地开发

需要 Python 3.11+、Node.js 22.12+ 和 pnpm。

```bash
# 1. 启动后端
cd backend
pip install -r requirements.txt
cp .env.example .env       # 填入 DEEPSEEK_API_KEY 和 DASHSCOPE_API_KEY
uvicorn app.main:app --reload --port 8000

# 2. 启动前端
cd frontend
pnpm install
pnpm dev                   # http://localhost:5173，/api/* 代理转发到 :8000
```

本地开发默认不开登录（`AUTH_ENABLED=0`，按管理员处理），案件数据存在 `backend/data/`。想在本地的审核工作区查看文字版 PDF，在 `backend/.env` 里设 `TEXT_PDF_STAGING_ENABLED=1`（不用 Docker 时默认关闭）。不设时审核工作区仍可查看扫描件和 Word 材料，Word 不受该开关影响。

检查与测试：

```bash
cd backend && python -m ruff check . && python -m pytest
cd frontend && pnpm lint && pnpm test && pnpm build
```

## 效果评估（eval）

单元测试只能逐条检查规则。整个系统在真实案件上的效果，用 `backend/scripts/eval_cases.py` 评估：拿律师已写好诉状的案件，从上传材料一路跑到生成起诉状，再和律师的诉状逐字段对比打分。

- **怎么打分**：每个字段判为正确、错误、缺失（起诉状里会显示【待补充】）或待定（规则还在等律师确认，列出但不计分）。按字段比，不逐句比，因为律师本身的措辞也不统一。
- **来源与静默错误**：标准答案可以写明某个字段应当来自哪份材料。评分时用和系统相同的逻辑把值放回原文查找，按实际找到的文件判断来源对不对，不看模型自己说来自哪里。审核页显示「正常」、但值是错的、本应标待核实或者原文里根本找不到的，记为**静默错误**。这类错误律师最难发现，所以单独计数。
- **重跑不花钱**：每个案件的 OCR 和 LLM 返回都按请求内容录制下来。改了规则用 `--strict` 回放，不联网、不花钱；换了模型或改了提示词用 `--mode live` 重新录制。每次运行都会和上一次逐字段对比。
- **案卷放在哪**：真实案卷含客户信息，只放服务器 `/srv/eval-cases`，不进仓库（见 [deploy/README.md](./deploy/README.md)）。
- **最近一次结果**（真实案卷集，2026 年 10 月）：14 个案件（安装、买卖和一件设备 + 安装一体化合同，诉讼与仲裁都有），312 个计分字段中正确 311 个，超过 99%，没有静默错误；另有 24 个字段在等律师确认规则，不计分。
  - 10 月初是 293 个、3 处静默错误。之后修好了：合同编号多带项目名（[#125](https://github.com/phootako630/legal-doc-gen/issues/125)）、同一条里乙方延迟交货违约金让逾期付款利息被认成违约金（[#124](https://github.com/phootako630/legal-doc-gen/issues/124)）、付款节点只引用到「条」（[#127](https://github.com/phootako630/legal-doc-gen/issues/127)）、争议条款只写「按战略合同执行」而战略合同未上传（[#126](https://github.com/phootako630/legal-doc-gen/issues/126)）。
  - 确认单（六）的律师答复已落实：质保期未届满只诉已到期部分（[#138](https://github.com/phootako630/legal-doc-gen/issues/138)）、合同甲方是项目部时起诉所属公司（[#139](https://github.com/phootako630/legal-doc-gen/issues/139)）、一体化合同写全部总价并括注设备款 + 安装款（[#140](https://github.com/phootako630/legal-doc-gen/issues/140)）、战略合作合同原文优先于补充协议（[#141](https://github.com/phootako630/legal-doc-gen/issues/141)）、条款号由代码对照原文兜底，不再随模型写法变化（[#142](https://github.com/phootako630/legal-doc-gen/issues/142)）。
  - 剩下没对上的 1 处是 OCR 把条款号识别错了。系统按设计不擅自纠正 OCR 文字，扫描件来源的值都会标待核实交律师确认。
- **案件怎么识别**：案件目录按「合同号_合同类型」命名（如 `AH1234567_安装`），不用「安装案1」这类序号。曾有本地副本在序号目录下把一个案件的标准答案和另一个案件的材料放在了一起。
- **虚构案卷集进 CI**：[`backend/eval_fixtures/`](./backend/eval_fixtures/README.md) 里有 74 个完全虚构的案件，连同录制好的返回一起提交。每个案件固定一条业务路径或一个修过的 bug，例如：
  - 按需 OCR：按目录读页、首批即停、扫描仪文字层认错、签约日期被印章遮挡；
  - 质保金断点、质保金未到期（含质保期写成几年几个月、断行）、律师确认台数；
  - 战略 / 框架合同（有无原文）、争议条款列出诉讼与仲裁时的打勾、留空或列表后选定；
  - 一案上传几份合同时按编号认本案合同、合同有一页识别失败或没认全；
  - 违约金与逾期利息：一次性金额、按周 / 每两周计、上限、模型漏抽费率；
  - 回原文核对：数字边界、小数、账号、门牌号、被告工商材料；
  - 故意带错、固定错误归因的案件。

  有些案件的录制返回是人为改过的，模拟模型抽错，以证明系统会标出来、而不是显示正常。每个 PR 都在 CI 里严格回放，逐字段与提交的基线比较：任一字段变差、本应显示「正常」的字段多了提醒、应有的提醒没出现、核对过的页码由对变错，或者改动让系统发出了没录过的请求（比如改了提示词），CI 就失败并指出是哪个案件的哪个字段，同时给出重录命令。不需要 API Key。
- **LLM 裁判**（[#90](https://github.com/phootako630/legal-doc-gen/issues/90)）：规则拼接的整句（管辖句、违约条款引用句等）律师写法不一，逐字比对会误判。这类字段可交给裁判模型判断「与律师写法法律意义上是否一致」，只给「一致 / 不一致 / 无法判断」+ 理由。只有白名单字段能交给裁判，主体、金额、日期、条款原文等一律逐字比对。裁判用国内模型（DashScope 通义千问），与抽取模型不同，调用同样录制回放；CI 里裁判结论变化只提示、不让 CI 失败。正在与律师的人工判断做校准，校准前不计入准确率。
- **链路追踪**：`--langfuse` 把每个案件记成一条 trace，逐次看 LLM / OCR / 裁判调用的提示词和返回，逐字段结论写成 score，便于追查一个错误是 OCR 读错、模型抽错还是规则问题。trace 含案卷内容，只许发到自托管实例（发往 Langfuse Cloud 默认拒绝），部署见 [deploy/langfuse/README.md](./deploy/langfuse/README.md)。
- **线上案件 → eval**（[#157](https://github.com/phootako630/legal-doc-gen/issues/157)）：律师导出过起诉状的线上案件，用 `scripts/export_snapshots.py` 导出成与真实案卷集同样的目录（原件、这个案件自己的调用返回、律师最终字段作标准答案），严格回放即可零费用复现律师当时看到的结果；律师改过的字段判「错误」，就是系统出错的地方。律师交过定稿的，导出时一并带上定稿、系统全文、逐句差异和「可能在 Word 里改过」的字段提示；标准答案只由人工核对后改，已导出的案卷用 `--drafts-only` 只补定稿。
- **抽取质量信号**（[#74](https://github.com/phootako630/legal-doc-gen/issues/74)）：`scripts/snapshot_quality.py` 不用导出，直接从快照统计各字段的补填 / 清空 / 修改次数、静默错误（审核页标「正常」、律师却改了）、审核页状态 / 来源通道 / confidence 分段与改动率的对照、断点处律师选了第几个候选，以及交付时与导出时的就绪度；另按 run_id 读运行日志（[#244](https://github.com/phootako630/legal-doc-gen/issues/244)），统计审核时长（中位数、P90，从第一次交到审核页到第一次生成起诉状）和各字段点开材料后是否修改（审核工作区里选中字段算点开；工作区上线前的旧日志按旧「材料第 N 页」弹窗算）。还列出系统和律师都没填上的字段（空着，或还带着【待补充】），以及定稿的情况：已生成、已交、标记「未修改」各多少件，上传的定稿里哪些字段可能在 Word 里改过。报告只有字段名和计数，不含取值；某一件损坏、读不出的跳过并计数，不影响其余。

## 部署（UAT / 生产）

- 部署方式：`docker compose up -d --build` 一键启动 nginx、HTTPS、登录和案件数据卷。
- 自动部署：合入 master 且 CI 通过后，由管理员在 GitHub 上批准，再自动部署到服务器，失败自动回滚。
- 功能开关：文字版 PDF 暂存（`TEXT_PDF_STAGING_ENABLED`）经律所确认，在 `docker-compose.yml` 里默认打开，出问题在根目录 `.env` 设 0 回退；收集定稿（`FINAL_DRAFT_ENABLED`）默认关闭，在同一处设 1 打开；审核工作区已上线，没有开关；旧服务器 `backend/.env` 里残留的 `REVIEW_WORKSPACE_ENABLED` 一行已不起作用，可删除。
- 每日反馈汇总邮件：在 `backend/.env` 配好 `SMTP_*` 与 `FEEDBACK_MAIL_TO`，每天把运行小结与律师反馈发给维护者；不配只写小结文件。
- 完整步骤：账号管理、证书、备份、查看反馈与使用统计，见 [deploy/README.md](./deploy/README.md)。

> 安全约定：API Key 只放服务器的 `backend/.env`，不进 git。真实案卷不提交到仓库，测试一律用虚构数据。

---

## 迁移进度（v1 流水线 → v2 agentic）

| 步骤 | 内容 | 状态 |
|---|---|---|
| 1–2 | 工具层（validators / confidence / anchoring）+ 单测 | ✅ |
| 3 | 交叉校验移出 LLM，改确定性代码 | ✅ |
| 4 | 起诉状改模板填槽渲染（去掉 LLM 自由生成） | ✅ |
| 5 | agent 编排（LangGraph + interrupt，前后端） | ✅ |
| 6a | 字段出处可追溯（逐页锚定得真实页码） | ✅ |
| 6b | 按需 OCR（扫描合同 / 扫描验收报告逐页读，命中即停） | ✅ |
| 7 | 企业信息联网查询：接口已预留，查询 API 尚未接入，目前由律师在审核页补录工商信息 | 🚧 |
| — | 上线：登录、SQLite 持久化与过期清除、Docker + HTTPS、自动部署 | ✅ |
| 8 | 审核工作区：字段与上传材料并排核对（[#243](https://github.com/phootako630/legal-doc-gen/issues/243)）。已通过生产验收上线（[#259](https://github.com/phootako630/legal-doc-gen/issues/259)），开关与旧弹窗已删除（[#260](https://github.com/phootako630/legal-doc-gen/issues/260)） | ✅ |

---

## 不包含（后续迭代预留）

比「律师 / 管理员」更细的账号权限分级、批量案件处理、向量检索、LangChain 本体等，详见 [AGENTS.md](./AGENTS.md)。
