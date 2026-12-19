# 起诉状助手 · 安装合同纠纷起诉状自动化系统（v2）

[English](./README.md) | **中文**

面向律师团队的 Web 应用：律师上传案件材料（审批表、安装 / 买卖合同、电梯监督检验报告等），agent 自动完成材料清点、字段抽取、交叉校验，并按律师确认过的填写规则推出原告、台数、违约金、管辖法院等内容；律师审核确认后，一键生成带黄色复核高亮的民事起诉状（约定仲裁时为仲裁申请书）Word 文档。

> **v1 → v2**：v1 是固定流水线（`upload → 清点 → 抽取 → 校验 → 生成`，控制流写死）。v2 将核心处理改为 **agentic**：由带工具的 LangGraph agent 驱动控制流，按需 OCR 扫描页，用确定性代码自校验，在关键分歧点暂停问律师（human-in-the-loop）。
>
> **当前状态**：已部署上线供律师试用（UAT），用于验证 AI 抽取准确率和律师使用体验。站点有中文登录页，账号由管理员创建，走 HTTPS。案件状态存在本机 SQLite 里，服务重启后可以接着审核，超过 7 天自动清除。另有**线上案件快照**（原件、模型调用返回、律师最终确认的字段）保留 180 天（律所合伙人与负责人同意），只用于导出成 eval 案卷、统计抽取质量。

---

## 核心原则

- **AI 不做最终判断**：agent 只抽取、校验、提议，由律师确认和修改。字段冲突、台数对不上、质保金比例等关键分歧点，agent 暂停问律师；材料缺失在上传页提示，律师可补传或选择按现有材料继续。
- **校验用代码，不用 LLM**：金额勾稽、台数三源比对、格式校验，以及律师规则里的推算（违约金金额、起算日、法院名称等），一律由确定性 Python 代码完成。LLM 只负责把数字和条款原文抽出来。
- **出处可追溯**：每个字段值都标注来源文件，以及逐页锚定得出的**已验证真实页码**，不用 LLM 自己报的页码。
- **宁缺勿造**：无法确定的字段标为缺失，绝不编造。回原文比对没命中的值标「待核实」，审核页和起诉状里都会提醒律师。
- **模板渲染，不自由生成**：起诉状由结构化字段加律师模板确定性填槽，LLM 不写全文。

---

## 主要功能

| 功能 | 说明 |
|---|---|
| 材料解析 | 可解析 PDF、Word、扫描件 PDF（单个 ≤ 20 MB，一次合计 ≤ 95 MB）。扫描件不整份 OCR，agent 只读需要的页（付款 / 违约 / 争议条款、签章页、设备清单、验收报告），找到即停，单案扫描合同最多 80 页、扫描验收报告最多 30 页；文件名认不出类型的扫描件只识别第 1 页标题 |
| 材料确认 | 上传后逐份显示系统识别的类型（审批表 / 合同 / 补充协议 / 验收报告 / 战略或框架合同），认错可下拉改，按改后的类型重算缺哪些材料 |
| 字段抽取与锚定 | 审批表结构字段直取，合同条款原文保留。抽取值回原文逐页命中，没命中的标待核实 |
| 交叉校验 | 金额勾稽（总额 = 已付 + 未付）、签约 / 合同 / 验收三源台数、信用代码校验位、日期 |
| 律师填写规则 | 多轮《起诉状规则确认单》落成代码（`services/derived_fields.py`、`services/payment_nodes.py`），覆盖以下内容：<br>• 原告拼接（总公司 + 分公司 / 独立公司）<br>• 买卖 / 安装措辞<br>• 台数口径（含 VGE 家用电梯）<br>• 付款节点引用（按「已付 + 欠款」的累计比例找欠款对应的条款项）<br>• 补充协议、战略 / 框架合同（只取其中的条款）<br>• 违约金与逾期利息（按费率、一次性金额、按日固定金额、上限）<br>• 已付 / 欠款比例<br>• 管辖法院与管辖句<br>• 仲裁申请书切换 |
| 断点问律师 | 字段冲突、台数不一致、合同有质保金（选「支付至 X% 合同款」）时暂停，律师选定后继续 |
| 审核页 | 中文字段表，显示状态、来源、页码，按当事人 / 合同与金额 / 付款与违约条款 / 管辖与文书分组，可勾选「只看需处理的」；所有字段可编辑，可对单个字段提交问题反馈。从预览页返回修改不丢改动；刷新页面前浏览器先确认，刷新后可「继续上次的案件」 |
| 起诉状导出 | 预览页标出「N 处待补充」。Word 导出保留黄色高亮，方便律师最后复核 |
| 原告信息表 | 全所共用的原告信用代码 / 负责人 / 住址底表。所有人可查看、下载 Excel；凭管理员口令上传新版或回退历史版本 |
| 登录 | 管理员在服务器上建账号（无注册入口），7 天免登录，律师可自行改密码，连续输错密码会锁定 |
| 运维 | 运行日志只记字段名、耗时、token 和账号名，不记案件内容。在此基础上：<br>• 按账号统计使用量，查看律师反馈（审核页的字段反馈，以及任何一步都能点页头「意见反馈」提交的意见反馈）<br>• 按配置的单价统计每案 / 每节点 / 每模型的成本，错误按固定类别统计，律师在断点停留时长与放弃率<br>• 每天在服务器上写运行小结，超过阈值的项单列「需要关注」（分析中断、OCR 失败率、改用备用模型、启用付费 key、Key 连通性）；配了发信邮箱时另发一封每日反馈汇总邮件给维护者（小结 + 前一天的意见反馈 + 字段反馈与近 7 天统计，字段反馈不带说明原文）<br>• 前端上报浏览器报错与接口 5xx（只报错误类型和所在步骤，不报错误原文）<br>GitHub Actions 审批后自动部署。健康检查分存活（`/healthz`）和就绪（`/readyz`：数据库读写、磁盘余量、Key 已配置）两层，新版本不就绪自动回滚 |
| 线上案件快照 | 每个案件留一份快照：上传的原件、LLM / OCR 调用的返回、断点处的问题与律师回答、交给律师的字段与校验结论、律师最终确认的字段。保留 180 天，目录 0700、文件 0600，写快照失败不影响律师的流程。用途：<br>• 导出成 eval 案卷，在开发者电脑上零费用严格回放，律师的最终版本就是标准答案<br>• 直接统计抽取质量：哪些字段律师最常改、静默错误、confidence 与改动率是否对得上、断点是否总选同一个候选 |

---

## 技术栈

| | |
|---|---|
| 前端 | React 19 + Vite + TypeScript（strict）+ Tailwind CSS + shadcn/ui + react-hook-form/zod + docx-js |
| 后端 | FastAPI（Python 3.10+）+ PyMuPDF（PDF）+ python-docx（Word） |
| Agent 编排 | LangGraph（状态图 + `interrupt` 断点 + SQLite checkpoint；只用图和检查点，不引入 LangChain 本体） |
| OCR | Qwen 多模态（阿里云 DashScope 国际站，默认 `qwen3.8-flash`；可配付费备用 key） |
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
        LG["登录 / 改密码"]
        S1["Step 1 上传"] --> S2["Step 2 AI 处理中"] --> S3["Step 3 审核确认"] --> S4["Step 4 预览下载"]
        S4 --> DOCX["html-doc-generator（docx-js）<br/>浏览器端生成 Word，保留黄色高亮"]
        BR["原告信息表页面"]
    end

    subgraph Server["服务器（Docker Compose）"]
        NG["nginx：静态页 + HTTPS + /api 反代"]

        subgraph Backend["FastAPI 后端（不对外，登录校验中间件）"]
            RAU["/api/auth/*"]
            RU["POST /api/upload"]
            RA["POST /api/analyze（幂等，可带断点）"]
            RR["POST /api/resume（断点恢复）<br/>GET /api/case/{run_id}（刷新后继续）"]
            RG["POST /api/generate（模板渲染）"]
            RB["/api/branches/*（原告信息表）"]
            RF["POST /api/feedback（字段反馈）<br/>POST /api/general-feedback（意见反馈）"]

            subgraph Agent["LangGraph 状态图"]
                N0["approval_ocr 扫描审批表 OCR"] --> N1["intake 清点"] --> N2["extract 抽取"] --> N3["ocr_augment 扫描合同按需 OCR"]
                N3 --> N4["report_ocr 扫描报告 OCR"] --> N5["contract_scan 设备清单 / VGE"]
                N5 --> N6["qty_check 台数断点"] --> N7["retention 质保金断点"] --> N8["validate 校验（冲突断点）"]
            end

            subgraph Tools["services/ 纯函数工具（框架无关）"]
                FP["file_parser / file_store"]
                OCR["ocr_engine"]
                ANC["anchoring / provenance / doc_search"]
                VAL["validators / confidence"]
                DER["derived_fields 律师规则"]
                REND["complaint_renderer 模板填槽"]
                BT["branch_table / branch_registry"]
            end

            DB[("data/ 卷：checkpoints.sqlite · uploads/ · snapshots/<br/>auth.sqlite · branch_info.json · run_log.jsonl")]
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
    N2 & N8 --> ANC & VAL & DER
    N3 & N4 --> OCR
    Agent -.checkpoint.-> DB
    N1 & N2 -.-> DS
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

    FE->>BE: POST /api/analyze（Idempotency-Key）
    BE->>LLM: intake 清点（材料齐全？）
    alt 材料不足
        BE-->>FE: pending = missing（提示补料）
    else 材料齐全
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
    end

    律师->>FE: 审核、编辑、提交反馈，点击生成
    FE->>BE: POST /api/generate（最终字段）
    BE->>CODE: complaint_renderer 模板填槽（非 LLM）
    BE-->>FE: complaint_text（填空处带高亮标记）
    FE-->>律师: 预览 + 下载 Word
```

---

## 确定性校验与可信度分层

- **校验（代码，非 LLM）**：`validators.py` 做以下检查，其结论是审核页「冲突」态的唯一权威来源。
  - 金额勾稽（按分容差）
  - 台数三源一致：有验收报告台数时以报告为准，只提醒不暂停
  - 信用代码 18 位校验位
  - 日期合法性
- **可信度分层**：
  - 硬信号定状态（正常 / 缺失 / 冲突 / 待核实）。
  - 软信号给 `confidence`（0–100），只用于审核页排序和默认展开，计算方式为 `来源通道×40 + 锚定质量×30 + 自一致×20 + 模型自评×10`。
- **起诉状就绪度**：按模板实际填空统计「有值且不冲突」的占比，与预览页「N 处待补充」口径一致。只有达到 100% 才显示绿色。

---

## 项目结构

```
legal-doc-gen/
├── AGENTS.md                        # AI 编码助手项目指令（总纲与索引）
├── CLAUDE.md                        # 供 Claude Code 导入 AGENTS.md
├── CODING_STANDARDS.md              # 编码规范（写、改或评审代码前读）
├── docs/agents/                     # 律师确认的起诉状规则，以及 issue tracker、triage 与领域文档说明
├── README.md / README.zh-CN.md      # 本文件（英 / 中）
├── prompts/                         # LLM Prompt 与起诉状模板
│   ├── prompt-a-extract.md          # 字段抽取（结构化）
│   ├── prompt-a-clauses.md          # 扫描合同条款抽取
│   ├── prompt-a-validate.md         # 仅生成高亮说明文本（不做一致性判断）
│   └── complaint-template.md        # 起诉状模板（占位符）
│
├── frontend/                        # React 前端
│   └── src/
│       ├── components/{auth,upload,processing,review,preview,branches,layout,ui}/
│       ├── hooks/{useAuth,useComplaintFlow,useAdminToken,useLeaveWarning}.ts
│       └── lib/{api,auth-api,branch-api,build-review-fields,case-session,field-groups,field-map,
│               html-doc-generator,materials,request-key,types,upload-limits}.ts
│
├── backend/                         # Python FastAPI 后端
│   ├── app/
│   │   ├── main.py  config.py
│   │   ├── routers/{auth,files,analyze,resume,generate,branches,feedback,general_feedback,extract}.py
│   │   ├── agent/{graph,state,nodes,runner,checkpoint}.py    # LangGraph 状态图 + SQLite checkpoint
│   │   └── services/                                         # 框架无关纯函数工具
│   │       ├── file_parser  file_store  ocr_engine  llm_client  prompt_loader
│   │       ├── extraction  anchoring  provenance  doc_search  validators  confidence
│   │       ├── derived_fields  payment_nodes  acceptance_report  equipment_list  complaint_renderer
│   │       ├── branch_table  branch_registry  company_lookup（预留）
│   │       ├── auth_store  login_guard  run_log  progress_table  llm_progress  upload_progress
│   │       ├── complaint_readiness（就绪度与冲突字段，agent / eval / 快照统计共用）  readiness（/readyz）
│   │       └── case_snapshot  call_recorder  call_keys  snapshot_store              # 线上案件快照与调用录制
│   ├── scripts/{manage_users,list_feedback,usage_report,cost_report,daily_summary}.py  # 账号 / 反馈 / 使用统计 / 成本与错误 / 每日小结
│   ├── scripts/eval_cases.py + case_eval/                    # 案件 eval：真实案卷逐字段打分（案卷不进仓库）
│   ├── scripts/judge_calibrate.py                            # LLM 裁判校准（与人工判断对照）
│   ├── scripts/{export_snapshots,snapshot_quality}.py        # 线上快照 → eval 案卷 / 抽取质量信号
│   └── tests/                                                # pytest（虚构数据）
│
├── deploy/                          # nginx 配置、cert.sh、deploy.sh、backup.sh、中文部署指南
│   └── langfuse/                    # 自托管 Langfuse（开发者电脑，eval 专用）
├── docker-compose.yml
└── .github/workflows/{ci,deploy}.yml
```

`routers/extract.py` 中的 `POST /api/extract` 与 `GET /api/extract/progress` 是 v1 遗留接口，前端已不再调用；分析进度走 `GET /api/analyze/progress`。

---

## 本地开发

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

本地开发默认不开登录（`AUTH_ENABLED=0`），案件数据存在 `backend/data/`。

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
- **虚构案卷集进 CI**：[`backend/eval_fixtures/`](./backend/eval_fixtures/README.md) 里有 12 个完全虚构的案件（扫描合同按需 OCR、质保金断点、战略合作协议约定仲裁、战略合同未上传、VGE 家用电梯、一次性违约金、违约条款混写乙方违约金与甲方逾期利息、「第一期 / 第二期」分期付款、质保金未到期、一体化合同、按需 OCR 首批即停、几种管辖规则，另有两个故意带错的案件固定错误归因），连同录制好的返回一起提交。每个 PR 都在 CI 里严格回放，逐字段与提交的基线比较：任一字段变差，或者改动让系统发出了没录过的请求（比如改了提示词），CI 就失败并指出是哪个案件的哪个字段，同时给出重录命令。不需要 API Key，几秒钟跑完。
- **LLM 裁判**（[#90](https://github.com/phootako630/legal-doc-gen/issues/90)）：规则拼接的整句（管辖句、违约条款引用句等）律师写法不一，逐字比对会误判。这类字段可交给裁判模型判断「与律师写法法律意义上是否一致」，只给「一致 / 不一致 / 无法判断」+ 理由。只有白名单字段能交给裁判，主体、金额、日期、条款原文等一律逐字比对。裁判用国内模型（DashScope 通义千问），与抽取模型不同，调用同样录制回放；CI 里裁判结论变化只提示、不让 CI 失败。正在与律师的人工判断做校准，校准前不计入准确率。
- **链路追踪**：`--langfuse` 把每个案件记成一条 trace，逐次看 LLM / OCR / 裁判调用的提示词和返回，逐字段结论写成 score，便于追查一个错误是 OCR 读错、模型抽错还是规则问题。trace 含案卷内容，只许发到自托管实例（发往 Langfuse Cloud 默认拒绝），部署见 [deploy/langfuse/README.md](./deploy/langfuse/README.md)。
- **线上案件 → eval**（[#157](https://github.com/phootako630/legal-doc-gen/issues/157)）：律师导出过起诉状的线上案件，用 `scripts/export_snapshots.py` 导出成与真实案卷集同样的目录（原件、这个案件自己的调用返回、律师最终字段作标准答案），严格回放即可零费用复现律师当时看到的结果；律师改过的字段判「错误」，就是系统出错的地方。
- **抽取质量信号**（[#74](https://github.com/phootako630/legal-doc-gen/issues/74)）：`scripts/snapshot_quality.py` 不用导出，直接从快照统计各字段的补填 / 清空 / 修改次数、静默错误（审核页标「正常」、律师却改了）、审核页状态 / 来源通道 / confidence 分段与改动率的对照、断点处律师选了第几个候选，以及交付时与导出时的就绪度；另按 run_id 读运行日志（[#244](https://github.com/phootako630/legal-doc-gen/issues/244)），统计审核时长（中位数、P90，从第一次交到审核页到第一次生成起诉状）和各字段点开材料后是否修改（审核工作区里选中字段算点开；工作区上线前的旧日志按旧「材料第 N 页」弹窗算）。报告只有字段名和计数，不含取值。

## 部署（UAT / 生产）

- 部署方式：`docker compose up -d --build` 一键启动 nginx、HTTPS、登录和案件数据卷。
- 自动部署：合入 master 且 CI 通过后，由管理员在 GitHub 上批准，再自动部署到服务器，失败自动回滚。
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

---

## 不包含（后续迭代预留）

账号权限分级（目前所有账号权限相同，原告信息表更新另凭管理员口令）、批量案件处理、向量检索、LangChain 本体等，详见 [AGENTS.md](./AGENTS.md)。
