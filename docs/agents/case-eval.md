# 案件 eval

跑或改案件 eval（`backend/scripts/eval_cases.py`、`case_eval/`）、补虚构案卷、更新 baseline，或落实律师答复 / 改抽取规则后回归时读本文件。

## 打分与回放

- 用律师已写好诉状的真实案卷跑系统（与网页同一条链路，不经浏览器），按 `expected.json` 的标准字段逐项打分：正确 / 错误 / 缺失 / 待定（待律师确认，不计分）；按字段比，不逐句比诉状（律师措辞本就不统一）
- 标准字段可选填 `source`（预期来源文件）与 `review: "待核实"`：来源按值回原文重新锚定后实际命中的文件判断（不信模型自述）；审核页显示「正常」却值错 / 应标待核实 / 回原文未命中的记为静默错误。两项单独计数、不影响准确率，前后两次运行对比也列出（`case_eval/scoring.py`）
- `match: "contains"` 的字段默认把含【待补充】的系统值算缺失；只断言关键句、句子别处允许留【待补充】的（如管辖句里法院待律师填写），在该字段写 `allow_placeholder: true`（只用于 contains，`case_eval/scoring.py`；虚构未约定管辖案R，#183）
- LLM 裁判（#90，分步接入中）：规则拼接的整句（管辖句、违约条款引用句、付款节点引用、移交句、利率基准等）可写 `"match": "judge"`，由裁判判断与律师写法是否法律意义上一致；只有白名单字段（`case_eval/judge_rubrics.py` 的 `JUDGE_CRITERIA`，每个都有默认判断标准，可用 `criteria` 覆盖）能交给裁判；其余字段（主体、编号、金额、比例、台数、日期、电话、条款原文与位置、地址等）配成 judge 也退回逐字比对，报告「配置警告」一节单列。裁判（`case_eval/judge.py`）与抽取用不同模型（默认 DashScope `qwen3.8-max`：律师校准时 flash 放过过实质差异；`EVAL_JUDGE_MODEL` 覆盖，只用国内服务），只输出「一致 / 不一致 / 无法判断」+ 理由；管辖句、付款引用句按起诉状里的整段比（`JUDGE_PARAGRAPH_KEYS`、`complaint_renderer.rendered_paragraph`：模板在字段前写了「依据案涉合同第 X 条约定」，律师原句也连着条款引用写）；逐字相同、一边没有这句由代码直接判，不问模型；调用录在案件的 `cache/judge/`，严格回放未命中或调用出错记「未裁判」，不影响其他字段。结论在报告「LLM 裁判」一节单列，校准前（第 3 步）不计入准确率
- 线上案件导出（#157，`scripts/export_snapshots.py` + `case_eval/snapshot_export.py`）：律师导出过起诉状的线上案件，从快照库（`SNAPSHOT_DIR`，见 api.md「线上案件快照」）导出成与真实案卷集同样的目录：原件、这个案件自己的调用返回（按运行清单；上传时首页 OCR 按时间推断）、当时的原告信息表（案件目录的 `branch_info.json`）、`expected.json`（标准答案 = 律师最终字段，律师改过的写 note；`decision_rounds`（每轮断点的原样回答，按顺序回放）、`material_types`、`material_order`、`internet_allowed`、`as_of` 让回放按律师当时的条件跑——顺序、类型、联网开关都会写进提示词，不一致就缓存未命中）、`snapshot.json`（run_id、代码版本、提示词哈希、警告）。目录名只有日期与 run_id 前 8 位，整棵目录 0700 / 0600。导出后严格回放即零费用复现律师当时看到的结果；律师改过的字段判「错误」，就是系统出错的地方
- 抽取质量信号（#74，`scripts/snapshot_quality.py` + `case_eval/snapshot_quality.py`）：不用导出、不用回放，直接从快照库统计律师导出过起诉状的案件——各字段的补填 / 清空 / 修改次数，静默错误（审核页标「正常」、律师却改了），审核页状态 / 来源通道 / confidence 分段与改动率的对照，断点处律师选了第几个候选还是自填（几乎总选同一个的提示改成规则），交付时与导出时的就绪度。只统计审核页展示的字段（`REVIEW_FIELD_KEYS`），字段状态按审核页口径还原（`buildReviewFields`：出处文字 + 快照 `delivered_review` 里的校验冲突）；导出时的就绪度对律师导出的字段重新校验，没解决的冲突不算就绪；#162 之前的旧快照没有校验结论与断点候选项，不计入那两节、单独计数。报告只有字段 key 与计数，不含取值，`--since` 限定日期
- 链路追踪（Langfuse，自托管，`--langfuse`，`case_eval/tracing.py`）：每个案件一条 trace，每次 LLM / OCR / 裁判调用（含命中缓存的回放，`metadata.cached`）各一条记录，逐字段结论与准确率写成 score。挂在 `ReplayCache` 的三个包装上，不开 `--langfuse` 时是空实现、不连网；线上系统不导入。trace 含案卷内容：只许发自托管实例，发往 Langfuse Cloud 默认拒绝（`--langfuse-allow-cloud` 只放行仓库里的 `eval_fixtures/`，按真实路径核对，其他目录加了也拒绝）；OCR 只记页面图片哈希。部署见 `deploy/langfuse/README.md`
- 裁判校准（#90 第 3 步，`scripts/judge_calibrate.py` + `case_eval/calibration.py`）：一组「律师句 / 系统句」配对（真实配对 + 在真实句子上改一处造的反例 / 换说法的正例），真实配对可用 `export` 从 eval 的 `results.json` 导出（取交给裁判的字段，律师句 = 标准值、系统句 = 裁判实际比的内容，一边为空或含【待补充】的不要；同一（案件, 字段, 律师句, 系统句）只要一对；判断标准只在 expected.json 覆盖了默认标准时写进配对并随之固定，用默认标准的随代码变化；`--base` 校验后并入已有配对、内容与编号都不重复，多次导出用它串起来），先 `sheet` 生成标注表（第一栏只显示打乱后的题号，内部编号存在隐藏页，读回时还原；输出先写同目录 0600 临时文件再替换，写失败不动原文件）（打乱顺序、不含裁判结论，免得先入为主）由人填一致 / 不一致 / 无法判断，再 `run` 跑裁判（录制在 `--cache`）并对照人工结论出报告：一致率、Cohen's kappa（扣掉碰巧对上的部分）、混淆矩阵，重点看「人工不一致、裁判一致」（放过实质差异）。代码直接判的配对单独统计，不算模型水平。真实配对、标注表和报告只放服务器 / 会话临时目录
- OCR / LLM 返回按请求内容哈希录制到案件的 `cache/`：改规则后 `--strict` 只回放、零费用；换模型或改提示词后 `--mode live` 重建
- 每次运行写 `_runs/<时间>/report.md`，并与上次逐字段对比；落实律师答复、改抽取规则后跑一遍，看有没有改坏别的案件
- 真实案卷与标准字段放服务器 `/srv/eval-cases`（见 `deploy/README.md`「案件 eval」），不进仓库；新案卷核对完（`case-review`）就补一份 `expected.json` 加进去
- LLM 输入长度（`case_eval/context_length.py`）：每次 eval 自动记下每次 LLM 调用送进去多长（字符数、估算 token、拼入的文件 / 页数），按「条款字段 ↔ 条款抽取」「其余抽取字段 ↔ 字段抽取」与逐字段打分关联，报告「LLM 输入长度与准确率」一节按长度分档列准确率（近似归因，局限写在报告里）；线上真实输入 token 的分布用 `python scripts/prompt_length_report.py --days 30`（读运行日志，按节点 / 提示词列 P50 / P90 / 最大）
- 错误 / 缺失的字段另做归因（#108，`case_eval/attribution.py`）：在扫描件 OCR 文本里找标准值，分抽取错误 / 其他页有标准值 / 疑似 OCR 错误 / 可能未读到 / 非 OCR 字段 / 规则推导，报告分类计数，用来判断该投入改 OCR 还是改抽取
- 两套案卷各有用途：**虚构案卷集** `backend/eval_fixtures/`（进仓库、当事人金额地址全虚构，缓存已录制）在 CI 的 eval job 里严格回放，与 `baseline.json` 比较，任一字段变差（正确 → 错误 / 缺失、缺失 → 错误、来源变错、新静默错误）或缓存未命中即失败（`case_eval/baseline.py`，`--baseline` / `--update-baseline`）；LLM 裁判结论也存进基线，变化与裁判缓存未命中只提示（报告「LLM 裁判提示」，CI 里是黄色 warning），不算失败；**真实案卷集**放服务器、手动跑，看真实材料上的准确率。报告单列「错误字段」（看起来正常的错值，比缺失危险）
- 提醒类校验（`needs_review`，不改字段值）字段打分看不到：在 `expected.json` 用 `reminders` 列出应出现的提醒 key，没出现时基线门槛失败（#171）
- 新规则落地时，先往虚构案卷集补一个能体现该规则的案件（`eval_fixtures/_build/build_fixtures.py` 生成材料、写 `expected.json`、`--mode live` 录缓存、确认后 `--update-baseline`），见 `backend/eval_fixtures/README.md`
