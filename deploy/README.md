# 部署指南（UAT / 生产）

一台 Linux 云服务器 + Docker 即可跑起整套系统：

```
浏览器 ──HTTPS──▶ web（nginx：页面 + /api 反代）──▶ backend（FastAPI：登录校验 + 业务，不对外）
                                                                          └─ 命名卷 case-data（案件数据）
```

> **部署地点与合规**：当前部署在**中国香港**服务器（免 ICP 备案），律所已书面确认接受案卷存放在香港、扫描件经阿里云国际站（新加坡）做 OCR。
> 案卷含一般个人信息（联系人、法定代表人姓名等），不上传身份证、银行流水等敏感个人信息；公网访问必须走 HTTPS。
> **线上案件快照**（#157，律所合伙人与负责人同意）：每个案件的原件、模型调用返回与律师最终确认的字段在数据卷 `snapshots/` 下留存 **180 天**（案件数据本身仍是 7 天），用于导出成 eval 案卷分析；超期自动清除。按每月 15–20 个案件估算约占 2–3 GB（扫描件合并文件一份可达 150 MB，这类案件多时会明显超出；合并文件拆开后，它本身和重新拆分换下的旧各份没有案件引用，满 1 天由每小时一次的清理删除，只长期保留案件用到的各份），查看占用：`docker compose exec backend du -sh /srv/backend/data/snapshots`。
> **定稿**（#452，默认关闭）：打开后，律师可以自愿交回自己最终使用的 Word 文件，或标记「未修改」；定稿存进该案件的快照目录；系统全文则是每次生成起诉状时都存，不交定稿也存。两样都随快照一起到期删除，交定稿不延长保留期。案件到期后，还没交的，律师仍可在「我的案件」页的「待补传定稿」里补传，打开开关之前生成的案件只要快照还在也列出（起诉登记表上线前开始的除外，登记库里没有它们的信息）。留存范围与律所同意的情况见 [ADR 0003](../docs/adr/0003-keep-final-drafts.md)。打开：在根目录 `.env` 加一行 `FINAL_DRAFT_ENABLED=1`，再执行 `docker compose up -d`；去掉这一行（或设 0）再执行一次即关闭，关闭后不再收新的，已有的照常到期删除。打开时把开通页的数据存放说明（`frontend/src/lib/data-notice.ts`）一并补上定稿和系统全文，并写明案件到期后仍向律师本人显示被告、项目和生成时间，用来补传。律师只能在案件到期前从页面上撤回；到期后要提前删除，由维护者进数据卷，删掉 `snapshots/cases/<案件编号>/` 里 `final_draft` 开头的文件，不动 `case.json`（改了它会重新计算保留期；系统全文也在里面，仍留到到期）；删完后这个案件会重新出现在律师的「待补传定稿」里。运行日志里只有 `final_draft` 事件的案件编号、操作、文件大小和结果。
> 若日后委托方或律所要求数据留在大陆：换大陆服务器并完成 **ICP 备案**（备案前不要上传真实案卷），同时把 OCR 和备用模型换成阿里云国内站：在 `backend/.env` 里设 `DASHSCOPE_HOST=dashscope.aliyuncs.com`，并换上国内站的 API Key（需国内站账号，两站的 Key 不通用）。开通页的数据存放说明（`frontend/src/lib/data-notice.ts`）也要一起改。准备清单见 [#417](https://github.com/phootako630/legal-doc-gen/issues/417)。

---

## 1. 服务器准备

- 规格：2 核 4G 起步（OCR 与 LLM 都走云端 API，本机不吃算力），系统盘 40G。
- 安全组只放行 **80 / 443**（以及你自己的 SSH 端口）；后端 8000 端口不对外。
- 安装 Docker（含 compose 插件）。阿里云 / 腾讯云镜像市场的 Docker 镜像，或：

```bash
curl -fsSL https://mirrors.aliyun.com/docker-ce/linux/ubuntu/gpg | sudo gpg --dearmor -o /usr/share/keyrings/docker.gpg
# 再按 https://developer.aliyun.com/mirror/docker-ce 的说明添加源并 apt install docker-ce docker-compose-plugin
```

### 国内拉镜像 / 依赖慢

Docker Hub、PyPI、npm 在大陆经常超时，二选一：

1. 在 `/etc/docker/daemon.json` 配置 `registry-mirrors`（阿里云「容器镜像服务 ACR → 镜像加速器」页面给出的专属地址），然后 `sudo systemctl restart docker`；
2. 或在根目录 `.env` 里把 `PYTHON_IMAGE` / `NODE_IMAGE` / `NGINX_IMAGE` 改成你在 ACR 同步好的镜像地址。

pip 与 npm 源在 `.env` 里打开 `PIP_INDEX_URL` / `NPM_REGISTRY` 两行即可（见第 3 步）。

---

## 2. 拉代码

```bash
git clone https://github.com/phootako630/legal-doc-gen.git
cd legal-doc-gen
```

---

## 3. 配置（三个文件，都不进仓库）

### 3.1 API 密钥：`backend/.env`

```bash
cp backend/.env.example backend/.env
chmod 600 backend/.env
vi backend/.env
```

必填 `DEEPSEEK_API_KEY`、`DASHSCOPE_API_KEY`；可选 `DASHSCOPE_API_KEY_BACKUP`（付费备用 key：主 key 免费额度用完、被拒 401 / 403 时自动改用，日志会打印「主 key 被拒，改用付费备用 key」）。

密钥只写在服务器这个文件里，不要发在聊天、邮件或提交到 Git。

### 3.2 部署参数：根目录 `.env`

```bash
cp deploy/compose.env.example .env
```

- `NGINX_MODE`：`http`（内网/验证）或 `https`（公网，必须）
- 国内服务器把 `PIP_INDEX_URL`、`NPM_REGISTRY` 两行取消注释
- `TEXT_PDF_STAGING_ENABLED`：文字版 PDF 暂存（#245），默认打开；出问题要回退时设为 `0`，再 `docker compose up -d` 重建 backend 容器

第一位管理员在系统启动后指定，见 5.1。

---

## 4. HTTPS 证书（`NGINX_MODE=https` 时）

域名解析到服务器后（大陆服务器还须先完成备案），用 `deploy/cert.sh` 申请 **Let's Encrypt 免费证书**（90 天有效，自动续期）。
证书申请要在系统**已经以 http 模式跑起来之后**做（验证文件经 80 端口提供），所以首次上线的顺序是：

```bash
# ① 先按第 5 步以 NGINX_MODE=http 启动，确认 http://域名 能打开
# ② 申请证书（域名换成你的；带 www 的也一起写上，前提是 www 也解析到了本服务器）
deploy/cert.sh issue example.com www.example.com
# ③ 切到 https 模式并重建 web 容器
sed -i 's/^NGINX_MODE=.*/NGINX_MODE=https/' .env
docker compose up -d
# ④ 每周一凌晨自动检查续期（离到期不足 30 天才真正续，续完自动让 nginx 重新加载）
(crontab -l 2>/dev/null; echo "17 3 * * 1 cd $PWD && deploy/cert.sh renew >> $HOME/cert-renew.log 2>&1") | crontab -
```

- 证书在 `deploy/certs/`（私钥 600），Let's Encrypt 账号与原始证书在 `deploy/letsencrypt/`，都不进 git；**换服务器时把这两个目录一起拷走**，或在新服务器重新 `issue`。
- 申请失败最常见的原因：域名还没解析到本机（`ping 域名` 看 IP）、防火墙没放行 80 端口。
- 想先演练不占正式额度：命令前加 `CERTBOT_STAGING=1`（测试证书浏览器不信任，演练完去掉再正式申请一次）。
- 也可以改用云厂商（阿里云 / 腾讯云）免费证书：下载 **Nginx** 格式，把证书和私钥分别放成 `deploy/certs/fullchain.pem`、`deploy/certs/privkey.pem`（私钥 `chmod 600`），然后 `docker compose restart web`；这类证书要自己记得到期前更换。

---

## 5. 启动 / 更新 / 停止

```bash
docker compose up -d --build        # 首次启动（构建约几分钟）
docker compose ps                   # backend 显示 healthy 即正常
docker compose logs -f backend      # 看后端日志
```

后端有两个检查接口，都只在容器内部访问得到（nginx 不转发）：

| 接口 | 查什么 | 谁在用 |
|---|---|---|
| `/healthz` | 进程活着 | docker 健康检查：连续失败就重启容器（`docker compose ps` 的 healthy 就是它） |
| `/readyz` | checkpoint 库能读写、数据目录磁盘剩余 ≥ `READY_MIN_FREE_MB`（默认 1000MB）、DeepSeek / DashScope Key 已配置 | 部署脚本：新版本不就绪就回滚，并打印哪一项没过 |

磁盘写满、Key 没配，重启容器也修不好，所以 docker 只看 `/healthz`；`/readyz` 不调外部接口，Key 是否真能用不在这里查。手动查看：

```bash
docker compose exec backend python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/readyz').read().decode())"
```
（未就绪时返回 503，命令会报 HTTPError；看 `docker compose logs backend` 或部署脚本打印的结果）

更新到最新代码：

```bash
git pull
docker compose up -d --build
```

停止：`docker compose down`（**不要加 `-v`**，否则会删除案件数据卷）。

### 5.1 账号与管理员

打开网站先显示中文登录页；登录后 7 天内免登录，左侧导航底部有「修改密码」和「退出登录」。
不开放注册：管理员在网页「账号管理」里生成邀请链接，用微信发给律师，律师点开后自己设密码，之后用手机号登录（为什么见 [ADR 0001](../docs/adr/0001-invite-only-accounts.md)）。日常邀请、重设密码、停用都不用登录服务器。

**第一位管理员在服务器上指定**。没有管理员时，没人能邀请律师，也没人能更新原告信息表（后端启动日志会提醒）：

```bash
docker compose exec backend python scripts/manage_users.py add dev01     # 还没有账号时先建一个，交互输入密码（≥10 位，不回显）
docker compose exec backend python scripts/manage_users.py admin dev01   # 设为管理员；刷新网页后左侧出现「账号管理」
```

**从没有角色的旧版升级时，按这个顺序**：

1. 部署新版本后，**马上**用上面的 `admin` 命令把维护者的账号设为第一位管理员。账号库自动补列，老账号的账号名、密码、登录状态和案件都不变，默认是律师。
2. 维护者在「账号管理」页把律师代表设为管理员。
3. 给老账号补姓名、手机号（可选；补了以后原账号名和手机号都能登录），再邀请新律师。已有老账号的律师只补手机号，不要再发邀请。
4. 确认原告信息表能凭管理员角色更新后，从 `backend/.env` 删掉 `ADMIN_TOKEN` 一行（新版本已不读它）。

律师的姓名和手机号只在网页里填，不要写进 issue 或仓库。开通页的数据存放说明在 `frontend/src/lib/data-notice.ts`，邀请第一批律师前由律师代表确认措辞。

**日常操作**（都在「账号管理」页）：

| 要做的事 | 怎么做 |
|---|---|
| 新律师开通 | 填姓名和手机号生成邀请链接（可一次粘贴多人），复制后发给本人。7 天有效，设好密码才算用掉；没用掉的可以作废或重新生成 |
| 律师忘记密码 | 点「⋯」里的「重设密码」，生成链接发给本人，24 小时有效，只能用一次；用后该账号其他登录全部失效 |
| 律师离职 | 点「⋯」里的「停用账号」，立即退出所有登录，没用过的重设链接作废；可以重新启用。停用的是管理员时，其发出的重设链接也作废，其发出的邀请变成已过期、仍在「待开通的邀请」里，由其他管理员点「重新生成」接手。只取消管理员的，重设链接作废，邀请照常可用 |
| 换手机号 | 点「改资料」改成新号码，密码和案件不变 |

- 链接只在生成时显示一次，库里只存摘要，找不到了就重新生成。
- 系统至少保留一位启用中的管理员：最后一位不能停用，也不能取消管理员（命令行同样）。
- 同一 IP 对同一账号连续输错 5 次（或同一 IP 累计输错 20 次）锁定 15 分钟，用账号名还是手机号登录都算同一个账号；后端重启后计数清零。
- 账号库在数据卷里（`auth.sqlite`），密码只存加盐哈希，链接与会话只存令牌摘要；不随案件过期清除。手机号只存在这个库里，运行日志、案件快照、反馈和每日反馈汇总里只有内部账号名。
- 内部账号名对应哪位律师，用下面的 `list` 查；邀请开通的账号名是自动生成的 `user-` 加 8 位字符。

**应急**：管理员都登录不了网页时，在服务器上用命令处理：

```bash
docker compose exec backend python scripts/manage_users.py list              # 列出账号名、姓名、角色、状态（不显示手机号）
docker compose exec backend python scripts/manage_users.py admin lawyer01    # 另外指定一位管理员
docker compose exec backend python scripts/manage_users.py passwd lawyer01   # 重设密码（交互输入）
docker compose exec backend python scripts/manage_users.py disable lawyer01  # 停用；enable 重新启用
```

> **从旧版（nginx 弹窗账号）升级**：`git pull && docker compose up -d --build` 后旧的 `deploy/htpasswd` 不再使用，
> 用上面的命令建好第一位管理员，再在网页里邀请其他人即可；`deploy/htpasswd` 文件可删除。

> 后端必须单进程（Dockerfile 里 `--workers 1`）：上传/分析进度和进行中的分析任务在进程内存里。
> 更新重启时正在跑的分析会中断，案件显示「分析失败」，律师在「我的案件」里点「重新分析」从中断处接着跑；
> 正在处理律师回答的，案件回到「等您选择」，要重新回答；已完成的会话保存在数据卷里不受影响。

---

## 6. 数据与运维

案件数据都在命名卷 `case-data`（容器内 `/srv/backend/data`，目录 0700、文件 0600，属主为非 root 的 app 用户）：

| 内容 | 说明 |
|---|---|
| `checkpoints.sqlite` | 案件：agent 会话（字段、律师在断点处的决定）、律师在审核页的修改（自动保存）；以及律师反馈（字段反馈、意见反馈） |
| `uploads/` | 上传的扫描件（按需 OCR、审核时查看）与暂存的文字版 PDF（审核时查看） |
| `branch_info.json`、`branch_history/` | 原告信息表（管理员维护，**需要备份**） |
| `run_log.jsonl`、`run_log-YYYY-MM-DD.jsonl` | 运行日志：只记字段名、耗时、token 数、登录账号名，不含案件内容；按天切分 |
| `auth.sqlite` | 登录账号（姓名、手机号、角色，密码只存哈希）、邀请 / 重设链接与会话（只存摘要），不随案件过期清除，**需要备份** |
| `register.sqlite` | 起诉登记表：管理员登记的起诉要求、指派律师的账号、律师确认收到的时间与指派记录（手工录入，**需要备份**），以及每个案件的合同编号、被告、项目、经办账号、开始与生成时间。不含金额、材料和起诉状内容 |

- 案件会话与暂存的材料（扫描件、文字版 PDF）超过 `CASE_RETENTION_DAYS`（默认 7 天）自动清除，律师的修改和反馈随会话一并清除（开启案件快照时，快照里的材料与最终字段另按 180 天清除，见文首「线上案件快照」）；从发起分析算起，之后的修改不延长。律师在「我的案件」里能看到每个案件几天后清除；没有会话号的意见反馈提交满 `CASE_RETENTION_DAYS` 天清除。
- 起诉登记表：已生成起诉状、标为「未用系统，已完成」或不用处理的登记，完成满 `REGISTER_RETENTION_DAYS`（默认 180 天，律所同意的期限，见 [ADR 0002](../docs/adr/0002-admins-see-progress-not-cases.md)）后连同案件的上述几项自动清除（因这条登记而没自动对上的案件也一起清除；其中有还没到期的，等到期再一起清，最多晚 `CASE_RETENTION_DAYS` 天），没完成的一直留着；其余没对上登记的案件，生成过起诉状的从生成算起同样天数，没生成的随案件清除。只记本功能上线后开始的案件。
- 运行日志按天切分（UTC 日期），切分出的旧日志保留 `RUN_LOG_RETENTION_DAYS`（默认 90 天）后自动删除。它不含案件内容，用于统计使用量与律师改动率，所以比案件数据保留得久；案件清除后日志里的会话 ID 就对不上任何案件。
- 容器自身的 stdout 日志（`docker compose logs`）每个服务最多保留 5 个 10MB 文件。
- 备份与恢复：见下方「6.2 备份与恢复」。

- 查看律师提交的反馈（只读）：审核页的字段反馈，和页头「意见反馈」按钮提交的意见反馈（分类、步骤、账号、会话号、说明原文）：

```bash
docker compose exec backend python scripts/list_feedback.py            # 全部
docker compose exec backend python scripts/list_feedback.py --run <会话ID>
```

  意见反馈同一账号每小时最多提交 `GENERAL_FEEDBACK_RATE_PER_HOUR`（默认 20）条；运行日志里只有 `general_feedback` 事件的分类、步骤、有无会话和说明字数，不含说明原文。

- 查看今天的运行日志：`docker compose exec backend tail -n 50 data/run_log.jsonl`（之前的在 `data/run_log-日期.jsonl`）
- 按账号统计使用情况（哪位律师哪天分析了几个案件、生成几份文书、用了多少 token / OCR 页；不含案件内容）：

```bash
docker compose exec backend python scripts/usage_report.py            # 最近 30 天
docker compose exec backend python scripts/usage_report.py --days 7   # 最近 7 天；--days 0 看全部
```

  本功能上线前的旧记录没有账号名，归在「（未登录 / 旧记录）」下。统计脚本会读当前日志和全部切分文件。
- 成本、耗时与错误汇总（每案成本、成本最高的节点、各模型用量与金额、错误类别次数、律师在断点停留时长中位数与放弃率、付费备用 key 切换次数；不含案件内容）：

```bash
docker compose exec backend python scripts/cost_report.py --days 7
```

  金额按 `backend/.env` 的 `COST_PRICES` 换算（格式见 `.env.example`），单价以 DeepSeek / 阿里云百炼控制台价格页为准，并把取值日期写进 `COST_PRICES_DATE`；没配单价时只列 token 与页数，金额显示「未配置单价」。
- 前端报错：生产环境里浏览器的未捕获异常、接口 5xx 会上报到运行日志（`client_error` 事件，只有错误类型、所在步骤、接口名、状态码和 run_id，不含报错原文），每日小结里有次数；同一账号每分钟最多记 `CLIENT_ERROR_RATE_PER_MIN`（默认 20）条。
- 每日运行小结：后端每天 8 点（北京时间，`DAILY_SUMMARY_HOUR`）后自动汇总前一天，写到数据卷里的 `daily_summary/YYYY-MM-DD.md`（服务停了几天也会从最近一份逐日补写，读日志或写文件失败则下一小时重试；与运行日志同一保留期）。内容只有次数、比例、金额和 Key 检查结果，不含案件内容：分析次数、分析中断次数与错误类别、OCR 失败率、改用备用模型次数、改用付费 key 次数、成本，以及用各 Key 请求一次模型列表（不计费）的连通性。超过阈值的项列在文件开头「需要关注」，并在 `docker compose logs backend` 里记一条警告。阈值都在 `backend/.env` 里调（变量与默认值见 `backend/app/config.py`「每日运行小结」）：

| 变量 | 默认 | 含义 |
|---|---|---|
| `ALERT_MAX_NODE_ERRORS` | 3 | 一天内分析中断超过此次数 |
| `ALERT_MAX_OCR_FAIL_RATE` / `ALERT_MIN_OCR_PAGES` | 0.1 / 20 | OCR 失败页占比超过 10%（当天不足 20 页不判） |
| `ALERT_MAX_LLM_FALLBACKS` | 3 | DeepSeek 不可用、改用备用模型超过此次数 |
| `ALERT_MAX_DAILY_COST` | 0（不判） | 当天成本（元）超过此值 |
| — | — | 改用付费备用 key、Key 被拒或连不上：出现即列入 |

```bash
docker compose exec backend sh -c 'ls data/daily_summary; cat data/daily_summary/$(date -d yesterday +%F).md'
docker compose exec backend python scripts/daily_summary.py --date 2026-10-24   # 手动重新生成某天
docker compose exec backend python scripts/daily_summary.py --date 2026-10-24 --send-mail   # 同时发这天的每日反馈汇总（已发过的不重发）
```

  `DAILY_SUMMARY_ENABLED=0` 关闭。
- 每日反馈汇总邮件：配好发信邮箱后，每天小结写好即发一封纯文本邮件给维护者，标题 `[起诉状系统反馈] 每日反馈汇总 YYYY-MM-DD`（日期是小结那天），没有反馈的日子也照发。正文依次是：「需要关注」（小结的告警，加上还没发出的日期）、小结全文、当天的意见反馈（含律师原文）、当天的字段反馈（只有字段名、分类和会话号前 8 位，**不含说明原文**；要看说明上服务器用 `list_feedback.py`）、近 7 天字段反馈统计（每个字段被几个不同会话标了什么分类）。磁盘上的小结文件内容不变，不含任何反馈。
  - 在 `backend/.env` 里配置（示例见 `.env.example`），改完 `docker compose up -d backend` 生效：

| 变量 | 默认 | 含义 |
|---|---|---|
| `SMTP_HOST` | 空（不发信） | 发信服务器 |
| `SMTP_PORT` | 465 | 465 用 SSL 直连；其他端口（如 587）用 STARTTLS 升级加密；不支持不加密发信 |
| `SMTP_USERNAME` / `SMTP_PASSWORD` | 空 | 发信账号与密码（多数邮箱要用「授权码」，不是登录密码） |
| `SMTP_FROM` | 同 `SMTP_USERNAME` | 发件人地址（两个都不填时没有发件人，多数邮件服务器会拒收） |
| `FEEDBACK_MAIL_TO` | 空（不发信） | 收件人，多个用英文逗号分隔 |
| `FEEDBACK_MAIL_ENABLED` | 1 | 设 0 关闭发信（小结照写） |

  - 没配 `SMTP_HOST` 或 `FEEDBACK_MAIL_TO` 时只写小结文件、不报错。
  - 发不出时每小时重试，从首次尝试发送起满 24 小时放弃，并在下一封邮件的「需要关注」里写明哪天没发出；服务停了几天、恢复后补写的小结各补发一封。发信途中服务被重启（如部署正好碰上），重启后的下一轮也会补发。每次失败在 `docker compose logs backend` 里记一条警告，只有日期、次数和异常类型，不含邮件内容和密码。
  - 保证「至少发一次」：服务恰在邮件服务器收下邮件后、记下「已发送」前被重启，这一天可能收到两封。
  - 例外：发信失败、发送状态又写不进去（状态目录权限出错或被删）时，这一天不会重试，也不会在下一封邮件里提醒，只在 `docker compose logs backend` 里留一条 ERROR「没发出，且记不下发送状态」。
  - 发送状态记在数据卷 `daily_summary_mail/YYYY-MM-DD.json`（只有首次尝试时间、发送时间、失败次数、首次失败时间），与小结同一保留期。发信前先记一条「待发」，没有发送记录的日期不会补发：配邮箱之前写的旧小结、从备份恢复的小结都不会发出去。
  - 手动跑 `scripts/daily_summary.py`：重新生成已有的小结（或服务早已不补的旧日期）默认不发邮件，加 `--send-mail` 才发；替服务写出它还没写的那一天（如 8 点前手动跑昨天）时，配了邮箱就照常发，否则服务看到文件已在、这一天就永远不发了。脚本与服务恰好同时写这一天时可能多发一封。今天及以后的日期脚本不生成。
  - 邮件只发给维护者本人：意见反馈原文可能被律师写进案件信息，不要转发或贴到 GitHub。

### 6.1 案件 eval（开发用）

用律师已写好诉状的真实案卷跑系统，按标准字段逐项打分，看改规则 / 换模型后哪些案件变好、哪些变坏。真实案卷含当事人信息，**只放服务器私有目录，不进仓库**；从线上案件导出的案卷也可以放维护者电脑（[ADR 0003](../docs/adr/0003-keep-final-drafts.md)）。脚本与 `expected.json` 写法见 `backend/scripts/eval_cases.py` 文件头。

一次性准备（容器里的 app 用户 uid 为 10001，目录须归它所有）：

```bash
sudo mkdir -p /srv/eval-cases
sudo chown 10001:10001 /srv/eval-cases && sudo chmod 700 /srv/eval-cases
```

放入案件（每个案件一个目录：`materials/` 放上传材料，`expected.json` 写标准字段，`cache/` 是录制的 OCR / LLM 结果，可一并带上）：

```bash
# 本机：scp eval-cases.tar.gz <用户>@<服务器>:/tmp/
sudo tar -xzf /tmp/eval-cases.tar.gz -C /srv/eval-cases
sudo chown -R 10001:10001 /srv/eval-cases && rm /tmp/eval-cases.tar.gz
```

案卷里有从线上案件导出的，律师后来交了定稿时只补定稿（不改 `expected.json`，可以反复跑；核对状态的含义见 `backend/scripts/export_snapshots.py` 文件头）。律师撤回定稿后，已导出的那一份也靠这条命令删掉：

```bash
docker compose run --rm -v /srv/eval-cases:/srv/eval-cases backend python scripts/export_snapshots.py /srv/backend/data/snapshots /srv/eval-cases --drafts-only
```

案卷在维护者电脑上的，从服务器取回要补的案件的快照记录，在本机补：`expected.json` 不离开本机，也不会被覆盖。只取要补的案件，不要整个 `cases/` 都取：里面还有没交定稿的案件，放到个人电脑上超出律所同意的范围（[ADR 0003](../docs/adr/0003-keep-final-drafts.md)）。没取的案件，本机案卷不会动。

先看要取哪几个（本机案卷以 `~/eval-cases` 为例）：

```bash
# 服务器（在仓库目录）：交过定稿的案件，只列 run_id（一个都没有时报 No such file）
docker compose exec -T backend sh -c 'cd /srv/backend/data/snapshots/cases && ls -d */final_draft.json' | cut -d/ -f1
# 本机：各案卷的 run_id；带 submitted_at 的已有定稿
grep -HE '"(run_id|submitted_at)"' ~/eval-cases/*/snapshot.json
```

两边都有的要取；本机已有定稿、服务器没列出的也要取：案件还在的，是律师撤回了，要删掉本机那份。

再取回、补定稿：

```bash
# ① 服务器（在仓库目录）：打包原告信息表和要补的案件，几个案件就写几个 cases/<run_id>；有一样取不到就不留压缩包
(umask 077; docker compose exec -T backend tar -czf - -C /srv/backend/data/snapshots branch cases/<run_id> cases/<run_id> > ~/drafts-snap.tar.gz) || rm -f ~/drafts-snap.tar.gz
# ② 本机（在仓库的 backend 目录）：先删掉上次的，再取回、解开、补定稿；中间有一步失败，后面的都不执行
rm -rf ~/drafts-snap ~/drafts-snap.tar.gz && mkdir -m 700 ~/drafts-snap \
  && scp <用户>@<服务器>:drafts-snap.tar.gz ~/ \
  && tar -xzf ~/drafts-snap.tar.gz -C ~/drafts-snap \
  && python scripts/export_snapshots.py ~/drafts-snap ~/eval-cases --drafts-only
# ③ 取回的记录和压缩包含当事人信息，用完两边都删
rm -rf ~/drafts-snap ~/drafts-snap.tar.gz    # 本机
rm -f ~/drafts-snap.tar.gz                   # 服务器
```

- ① 报 `cases/<run_id>` 不存在的，是快照已到期清除（或 run_id 写错了）：去掉它再打包，本机那份案卷不动。
- 本机代码要与服务器同一版本（系统全文和提示按代码里的模板推算），并装好 `backend/requirements.txt`。Windows 上用 Git Bash 或 WSL。
- 取回之后的步骤用两个本地目录走过，**docker 命令没有在真实服务器上试过**。

运行（在仓库目录；用当前部署的代码，`--rm` 跑完即删临时容器）：

```bash
EVAL="docker compose run --rm -v /srv/eval-cases:/srv/eval-cases backend python scripts/eval_cases.py /srv/eval-cases"
$EVAL --strict          # 改规则后：只用缓存，不调用 OCR / LLM，几秒出结果、零费用
$EVAL                   # 缓存没有的才调用接口（新加案件时）
$EVAL --mode live       # 换模型、改提示词后：全部重新调用，重建缓存（每案约 3–4 分钟）
$EVAL --case 安装案2     # 只跑一个案件
sudo sh -c 'cat "$(ls -d /srv/eval-cases/_runs/*/ | tail -1)report.md"'   # 看最新报告
```

- 报告里有真实案件的取值，文件 0600；发给开发时只在私聊里发，不贴到 GitHub。
- 想在网页上逐案翻看每次调用的提示词与返回：加 `--langfuse` 记到自托管 Langfuse。Langfuse 不要装在这台服务器上（内存不够），部署与用法见 [langfuse/README.md](langfuse/README.md)。
- eval 用临时目录存会话与扫描件，不写线上 `data/`，也不记运行日志；原告信息表读线上那份。

统计付款条款写法（#116，只读已录制的 OCR 缓存，不调接口；只输出计数，不带原文和案件名，可以贴到 GitHub）：

```bash
docker compose run --rm -v /srv/eval-cases:/srv/eval-cases backend python scripts/payment_phrasing_stats.py /srv/eval-cases
```

扫描文字层诊断（#202，只读 PDF，不调接口）：列出现行判成文字版、其实带扫描文字层或乱码文字层的材料。输出含真实文件名，发给开发时只在私聊里发，不贴到 GitHub：

```bash
docker compose run --rm -v /srv/eval-cases:/srv/eval-cases backend python scripts/text_layer_diagnose.py /srv/eval-cases
```

---

### 6.2 备份与恢复

**备份什么**：`deploy/backup.sh` 备份原告信息表（当前版 + 全部历史版本）和账号库（账号的姓名、手机号、角色、密码哈希，以及还没使用的邀请；不带登录会话和重设链接，恢复后要重新登录），以及起诉登记库。备份里有律师的姓名和手机号、案件的被告名称和合同编号，拷到别处时同样要限制访问。

**不备份什么**：
- 案件会话和暂存的上传材料（扫描件、文字版 PDF；`checkpoints.sqlite`、`uploads/`）。按约定 7 天后清除，备份会让它们留得更久，所以不备份。代价是数据卷一旦损坏，还没清除的案件连同律师在审核页的修改都找不回来，要重新上传、重新修改；已下载的起诉状不受影响。
- 运行日志。不含案件内容，丢了不影响使用。

**每天自动备份**（在服务器上执行一次 `crontab -e`，加一行；路径按实际仓库位置改）：

```cron
17 3 * * * cd $HOME/legal-doc-gen && deploy/backup.sh >> $HOME/legal-doc-backup.log 2>&1
```

- 备份存到 `/srv/legal-doc-backups`（`BACKUP_DIR` 可改）：目录 0700、文件 0600，只有执行备份的用户能读；第一次需要 `sudo mkdir -p /srv/legal-doc-backups && sudo chown $USER /srv/legal-doc-backups`。
- 默认保留 30 天（`BACKUP_RETENTION_DAYS`），每次备份时自动删除更早的。登记表上已删除或到期清除的登记，最多还在备份里留这么久。
- 每份备份写完先自动做一遍恢复检查，通过了才保存；失败时脚本报错退出，不留半截文件，日志里能看到。
- 备份在同一台服务器上，服务器整个坏了就一起没了。建议另外开云盘快照（见下），或定期把最新一份拷到别处（拷贝的位置同样要限制访问）。

**恢复演练**（不碰线上数据，随时可以做）：

```bash
deploy/backup.sh verify /srv/legal-doc-backups/legal-doc-<日期>.tar.gz
```

解压到临时目录逐项检查后删除，只打印数量，例如「原告信息表：可读，N 行」「历史版本：N 份」「账号库：完整性 ok，N 个账号」「有姓名 N 个，有手机号 N 个，启用中的管理员 N 位，未使用的邀请 N 条」「起诉登记库：完整性 ok，N 条登记」「恢复演练通过」。

**真的需要恢复时**（会覆盖线上的原告信息表 / 账号 / 起诉登记表，先确认要恢复哪一份）：

```bash
mkdir -m 700 /tmp/restore && tar -xzf /srv/legal-doc-backups/legal-doc-<日期>.tar.gz -C /tmp/restore
docker compose cp /tmp/restore/branch_info.json backend:/srv/backend/data/branch_info.json
docker compose cp /tmp/restore/branch_history backend:/srv/backend/data/       # 需要历史版本时
docker compose stop backend                                                     # 换账号库、登记库前先停后端
docker compose cp /tmp/restore/auth.sqlite backend:/srv/backend/data/auth.sqlite
docker compose cp /tmp/restore/register.sqlite backend:/srv/backend/data/register.sqlite   # 起诉登记表上线前的旧备份没有这个文件，跳过
docker compose start backend
docker compose exec -u root backend chown -R app:app /srv/backend/data         # cp 进去的文件属主改回 app
rm -rf /tmp/restore
```

原告信息表也可以不动服务器：管理员在「原告信息表」页面「恢复此版本」，或者上传 Excel。

**云盘快照（需要在云控制台核对）**：
- 服务器的云盘快照会连案件数据一起拍下。如果开了快照，保留期请设成不超过 7 天，和案件保留期一致；否则快照里的案件会留得比承诺的久。
- 核对结果和演练记录写在下面，只写非敏感信息，不写密码、下载链接、案件内容。

| 项目 | 结果 |
|---|---|
| 云盘快照是否开启 / 频率 / 保留期 | （待核对） |
| `deploy/backup.sh` 定时任务是否已加 | （待核对） |
| 最近一次恢复演练：日期 / 结果 | （待填写） |

## 7. 上线前自检

```bash
curl -s -o /dev/null -w "%{http_code}\n" https://<域名>/api/branches  # 未登录 → 401
curl -s https://<域名>/api/auth/me     # {"auth_enabled":true,...} 即已开启登录
```

浏览器打开站点 → 登录页输入账号密码 → 管理员在「账号管理」页给自己的手机发一条邀请链接试开通（试完停用，并在「改资料」里清空手机号，免得占着号码） → 上传一套**脱敏或自造**的测试材料走通全流程，确认无误再交给律师使用真实案卷。

---

## 8. 自动部署（GitHub Actions + 审批）

合并 PR 到 `master` 且 CI 通过后，GitHub 先等你**批准**，批准后才登录服务器执行 `deploy/deploy.sh`：
拉取该提交 → 重新构建启动 → 检查服务 → **失败自动回滚到上一个版本**。部署记录和日志在仓库 Actions 页面的「Deploy」里。

- 只部署 `master` 上的提交；服务器上有人手改过受版本控制的文件时拒绝部署（不覆盖手工修改）。
- 部署先构建新版本（期间服务照常可用），再暂停接收新的分析（这时点「开始分析」「重新分析」会提示「系统正在更新，请一两分钟后再试」，上传好的材料留在页面上）、等进行中的分析结束（最多 10 分钟，`DEPLOY_DRAIN_TIMEOUT` 秒可调）才重启后端，律师只会碰到重启那几秒不可用。等满仍没结束的分析会中断（律师在「我的案件」里点「重新分析」即可；正在处理律师回答的，案件回到「等您选择」，要重新回答），所以仍建议挑律师不用的时间批准。
- API 密钥只在服务器的 `backend/.env`，不进 GitHub；部署流程也不读它。
- 也可以在服务器上手动部署：`deploy/deploy.sh`（部署 origin/master 最新版），效果一样。

### 一次性配置

**① 在服务器上生成专用部署密钥**，并限定它只能运行部署脚本（拿不到 shell）：

```bash
ssh-keygen -t ed25519 -N "" -C github-deploy -f ~/.ssh/github_deploy
echo "command=\"$HOME/legal-doc-gen/deploy/deploy.sh\",no-port-forwarding,no-X11-forwarding,no-agent-forwarding,no-pty $(cat ~/.ssh/github_deploy.pub)" >> ~/.ssh/authorized_keys
base64 -w0 ~/.ssh/github_deploy; echo       # 私钥（base64 单行，网页终端里复制不易出错）：下一步粘贴到 GitHub，之后删掉
echo "$(curl -s ifconfig.me) $(cut -d' ' -f1,2 /etc/ssh/ssh_host_ed25519_key.pub)"   # 服务器指纹
```

**② 在 GitHub 仓库 → Settings → Secrets and variables → Actions → New repository secret** 添加 4 项：

| 名称 | 值 |
|---|---|
| `DEPLOY_HOST` | 服务器公网 IP |
| `DEPLOY_USER` | `ubuntu` |
| `DEPLOY_SSH_KEY` | ① 中 `base64 -w0` 输出的那一整行（也接受原样多行私钥，含首尾 `-----BEGIN/END …-----` 行） |
| `DEPLOY_KNOWN_HOSTS` | ① 最后一行输出（`IP ssh-ed25519 AAAA…`） |

粘贴完回服务器删除私钥文件：`rm ~/.ssh/github_deploy`（公钥已写进 authorized_keys，不受影响）。

**③ 在 GitHub 仓库 → Settings → Environments → New environment**，名称填 `production`：
勾选 **Required reviewers** 并添加自己；**Deployment branches** 选 `Selected branches` 只允许 `master`。

**④ 验证**：仓库 Actions → Deploy → Run workflow，批准后应看到「部署成功」。

> 部署日志出现 `Load key … error in libcrypto` 或「DEPLOY_SSH_KEY 无法识别为私钥」：私钥粘贴不完整。
> 私钥文件已删的话，先删掉旧授权 `sed -i '/github-deploy/d' ~/.ssh/authorized_keys`，再从 ① 重新生成一遍，
> 把新的 base64 单行更新到 `DEPLOY_SSH_KEY`，然后在 Actions 里重新运行 Deploy。
>
> 停用自动部署：删掉服务器 `~/.ssh/authorized_keys` 里 `github-deploy` 那一行即可（GitHub 再也登录不上）。
