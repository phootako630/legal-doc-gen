---
name: run-app
description: 启动起诉状系统（FastAPI 后端 + Vite 前端），用 Playwright 走完 上传 → 读取材料 → 核对 → 预览 四步并截图，保存分析结果与生成的诉状文本。用于给用户看 UI、给改了界面的 PR 截前后对比图、验证改动在真实页面上的效果、用真实案卷做端到端测试。
---

# 启动并实测系统

本 skill 把「启动 → 上传材料 → 等分析 → 审核页 → 预览」固定成两条命令，并记录了在云端容器里踩过的坑。

## 前置条件

- 依赖：云端会话由 `.claude/hooks/session-start.sh` 自动安装（后端 requirements、前端 pnpm）。本地运行需自行安装。
- API 密钥：`DEEPSEEK_API_KEY`、`DASHSCOPE_API_KEY` 需在环境变量或 `backend/.env` 中。缺了也能启动和看页面，但「开始分析」会失败。检查时只看是否设置，**不要打印取值**：
  ```bash
  for k in DEEPSEEK_API_KEY DASHSCOPE_API_KEY DASHSCOPE_API_KEY_BACKUP; do [ -n "${!k:-}" ] && echo "$k 已设置" || echo "$k 未设置"; done
  ```
- 注意 `config.py` 用 `load_dotenv(override=True)`：`backend/.env` 里的同名变量会覆盖命令行传入的环境变量。

## 步骤

以下 `$SKILL` 指本目录 `.claude/skills/run-app`，`$SCRATCH` 指会话的 scratchpad 目录。

1. **启动**（数据全部隔离到临时目录，不写 `backend/data/`）：
   ```bash
   $SKILL/scripts/start.sh "$SCRATCH/app-data"
   ```
   默认不开登录，按管理员处理，可直接测「原告信息表」更新和「账号管理」页。要测登录、邀请链接或律师角色，开启登录启动，再建账号并指定管理员：
   ```bash
   AUTH_ENABLED=1 $SKILL/scripts/start.sh "$SCRATCH/app-data"
   cd backend && export AUTH_DB_PATH="$SCRATCH/app-data/auth.sqlite"
   printf 'test-password-1\ntest-password-1\n' | python scripts/manage_users.py add boss
   python scripts/manage_users.py admin boss
   ```

2. **驱动页面**。分析一次约 2–3 分钟，Bash 工具单次上限 10 分钟，务必 `run_in_background: true`，完成后会收到通知：
   ```bash
   export LC_ALL=C.UTF-8
   node $SKILL/scripts/drive.cjs "$SCRATCH/run-1" "$SCRATCH/case/诉讼审批表.pdf" "$SCRATCH/case/电梯安装合同.pdf" "$SCRATCH/case/电梯监督检验报告.pdf"
   ```
   - 遇到断点（律师确认弹窗）默认截图后停止；加 `--resume` 则按页面默认值提交并继续；台数断点的输入框默认是空的，会按留空提交，起诉状台数写【待补充】，不是没识别出来；问本案是哪份合同的选「不确定」，要试别的选法在页面上点。
   - 上传后先停在「材料确认」（`02b-materials.png`，看每份文件识别成了什么类型），脚本按识别结果直接确认开始分析。
   - 输出：`01-upload.png` … `06-preview-full.png`、`04-pending-N.png`、`analyze.json`（字段与校验结果）、`complaint.txt`（生成的诉状全文，已去掉填空标记）。

3. **看截图**：用 Read 打开 png 逐张检查。空白页 = 没启动成功。把需要给用户看的截图用 SendUserFile 发出。

4. **停止**：
   ```bash
   $SKILL/scripts/stop.sh
   ```

## 给 PR 贴前后截图

何时必须贴、贴什么，见 `CODING_STANDARDS.md`「测试与验证」。

1. **截图**：先提交改动，再在两个版本上各截一次。换版本后重跑 `start.sh`，两次用同一个数据目录：案件只分析一次，第二次从「我的案件」打开同一个案件，免得模型两次抽取不同，混进与改动无关的差别。
   ```bash
   git switch --detach "$(git merge-base origin/master HEAD)"   # 改动前；截完用 git switch - 回到分支
   ```
   `drive.cjs` 截的是固定几页；改动在别处时（弹窗、悬停、窄屏），另写一小段 Playwright 只截那一处。用 Read 逐张看过，确认变化看得清、内容全是虚构的。

2. **贴图**：GitHub 的 REST 接口不能上传图片，改为借 PR 分支存图。提交一次图片，下一个 commit 删掉，两个 commit 一起推送；链接固定到存图的那个 commit，删掉后照样能显示，合并后 master 上也不留文件。
   ```bash
   mkdir -p docs/pr-media && cp "$SCRATCH"/pr-shots/*.png docs/pr-media/
   git add docs/pr-media && git commit -m "PR 截图（下一个 commit 删除）" && SHOT=$(git rev-parse HEAD)
   git rm -rq docs/pr-media && git commit -m "删除 PR 截图"
   echo "https://raw.githubusercontent.com/phootako630/legal-doc-gen/$SHOT/docs/pr-media/<文件名>.png"
   ```
   PR 描述里写成 `![改动前：审核页](https://raw…)`、`![改动后：审核页](https://raw…)`。推送后用 `curl -sI` 确认每个链接返回 200。

图片会永久留在公开仓库的历史里：只截虚构案卷，只截有变化的区域，单张尽量不超过 300 KB。

## 踩过的坑

- **上传必须带 MIME 类型**：Playwright 只给文件路径时，中文文件名的 `File.type` 可能为空，前端会以「格式不支持」拒收，文件列表不出现。`drive.cjs` 已用 buffer + 显式 `mimeType` 处理。
- **文件名影响类型识别**：上传前把文件复制成含「审批表」「合同」「检验报告」字样的名字，材料清点更稳。
- **中文路径要 UTF-8**：shell 默认 locale 下中文文件名会变成 `????`。命令前加 `export LC_ALL=C.UTF-8`。
- **停服务按端口杀**：`pkill -f drive.cjs` 这类写法会匹配到发起命令的 shell 本身，把当前命令一起杀掉（exit 144）。用 `stop.sh`。
- **改了后端代码要重启**：`start.sh` 不带 `--reload`，会先停旧进程再启动。
- **分析失败**：分析在后台跑，失败后页面显示「这个案件没有分析完」和原因，后端日志里没有 traceback。`analyze.json` 的 `failure` 只有给律师看的固定中文（说不清的为空），具体是哪种错看运行日志（`backend/data/run_log.jsonl`）里 `outcome` 为 `error` 的节点记录：`error` 是类型，`cause` 是成因的类型；不在节点里的失败（如写进度库出错）没有节点记录，看 `analyze_failed` 那条，字段相同；修好后在页面点「重新分析」从中断处接着跑，重启过后端也可以。
- **整页截图中间有一条页头**：页头是 sticky，`fullPage` 截图拼接时会出现在中间，属截图产物，不是页面问题。
- **截图目录别传错**：`drive.cjs` 第一个参数就是输出目录，传成 scratchpad 根目录会把截图散落在根目录下。

## 隐私

真实案卷含个人和企业信息：只放 scratchpad，绝不提交到仓库。截图、`analyze.json`、`complaint.txt` 同样只留在 scratchpad；只有虚构案卷的截图可以按「给 PR 贴前后截图」贴到 PR。
