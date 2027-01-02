# Linux 部署准备

本次仅维护文件，未在服务器启动 Docker 或正式部署。先完成[服务器检查表](server-checklist.md)。Windows 可作为浏览器客户端，不能直接运行当前的 Linux 原生回测。旧引擎的部署配置不再适用。

## 平台、文件和挂载

计算镜像包含 libseccomp2，宿主内核须支持 Landlock 和 seccomp 线程同步。若系统调用隔离失败，计算任务会终止。镜像基于 `python:3.13-slim-trixie`，目标 `linux/amd64`。两份原生库的 ELF 版本依赖上限分别为 GLIBC 2.30 和 2.34，镜像显式安装 `libgcc-s1` 与时区数据。必须在目标主机验证原生导入、文件权限和 Landlock。不要把引擎、行情或策略私有材料放入镜像构建上下文。

| 路径 | 用途 |
| --- | --- |
| `/pan1/web/OpenInvestPilot` | 公开仓库，构建上下文由白名单限制 |
| `/pan1/web/service.env` | 受限服务配置，权限 600，不写入版本库 |
| `/pan1/web/engine/<内容哈希>` | 挂载选定版本到同名哈希目录。只读，缺少或损坏时拒绝启动 |
| `/pan1/{AShare,AShareETF}/data/cache`、两份 `data/raw/trade_calendar.csv`、`AShare/data/raw/stock_basic.csv` 和 `AShareETF/data/raw/etf_basic.csv` | 六个独立的只读挂载。缺少名称文件时，可在 `/pan1/web` 内准备只有 `symbol,name` 表头的 CSV，按需用 `OIP_STOCK_BASIC_CSV` 或 `OIP_ETF_BASIC_CSV` 指定主机路径。不要在行情目录创建文件。禁止把整个数据根或采集代码交给计算进程 |
| `/pan1/{AShare,AShareETF}/strategy/library` | 只有一次性 `migrate` 服务以只读方式取得。其他服务没有原始库挂载 |
| `/pan1/web/stacks/<项目名>/database` | 自带 MySQL 的专用数据目录 |
| 同项目下 `strategies` | 版本文件、各版本 `runs` 结果、`media` 上传和自我进化中间文件，须与数据库一起备份 |
| 同项目下 `backups` | 定时备份进程写入 `automatic/`，恢复时按需只读挂载，密钥分开保存 |
| 同项目下 `logs`、`workerlogs`、`cache`、`charts` | 服务日志、计算日志和可再生的缓存。临时目录为各服务私有内存盘 |
| 同项目下 `inbox`、`outbox` | 独占交接槽，调度端只写入本次版本，交回结果或取消时清除输入，下次计算前清除上一份输出 |

先在主机上准备上述空目录并分配最小权限。应用使用 UID/GID 10001，数据库目录由镜像的 mysql 用户独占。静态文件须对 nginx 用户可读，行情、预组装引擎和相应日历对计算服务只读。不要递归改变原始目录的权限。计算服务无网、无数据库凭据、无完整策略卷。管理 API 与调度进程为受信组件，不在这些进程运行用户策略。

`/pan1/web` 应在数据盘上。若将来使用 Docker，还应提前确认 Docker 的镜像、构建缓存和容器日志存储位置，避免系统盘写满。不要在行情更新时间段启动全量计算。

## 两种数据库方式

**默认自带 MySQL 8.4**。只有新数据卷初始化时才执行 `deploy/init-mysql.sh`。服务用不同密码登录，计算 worker 不持有数据库凭据。

| 使用者 | 默认账号 | 专用库权限 |
| --- | --- | --- |
| migrate（Alembic 升级、官方目录登记） | oip_migrate | SELECT、INSERT、UPDATE、DELETE、CREATE、ALTER、DROP、INDEX、REFERENCES |
| API、queue、daily、evolve、mail 及逻辑导入导出 | oip | SELECT、INSERT、UPDATE、DELETE |

自带服务只挂在 internal 网络。七个客户端只读挂载数据库卷的 `ca.pem` 单个文件，TLS 仅信任本卷生成的 CA。[MySQL 自动证书](https://dev.mysql.com/doc/refman/8.4/en/creating-ssl-rsa-files-using-mysql.html)默认不带服务名。自带实例在新卷初始化及旧卷启动前通过 `deploy/mysql-identity.sh` 检查服务端证书，必要时用本卷 CA 和已有服务端密钥签发含 DNS:mysql 的叶证书。客户端同时验证主机名和 CA，仅在数据库专用上下文关闭严格扩展检查。旧卷缺少 CA、签名密钥或服务端密钥时应先由 DBA 修复。外部实例不会运行此脚本。不要向应用挂载整个数据库卷。

**独立 MySQL**。叠加 `deploy/external-mysql.yml`，自带 mysql 服务及其启动依赖被移除，七个数据库客户端接入 db_out 网络，worker 保持 `network_mode: none`。由 DBA 准备专用库、账号和可验证的服务端证书，启动前等数据库就绪。填写 `OIP_DB_HOST`、端口、库名、两个用户名和对应的 `MYSQL_PASSWORD`、`MYSQL_MIGRATE_PASSWORD`。外部模式不需要 root 密码。密码原样放入 Compose 环境文件，含 `$`、`#` 或空格时使用单引号，按 Compose 语法转义其中的单引号。连接由 SQLAlchemy 分字段构造，无需 URL 编码。

生产叠加文件默认启动 `backup`，使用应用库权限和独立的单连接池。常驻客户端上限为 API 两进程、queue、daily、evolve 和 mail 六个常规池各 15，加备份 1，共 91。与迁移进程重叠时上限 106，未计其他业务与人工工具。首次启动前按[备份与恢复](operations.md#备份与恢复)准备只读密钥 `/pan1/web/keys/backup.key` 和可写备份目录。策略卷只读挂载，密钥只挂给备份进程。开发和隔离验收默认不启动该进程。

默认 `OIP_DB_TLS=verify_identity`，同时验证证书链与主机名。系统信任的证书可留空 `OIP_DB_CA_FILE`，私有 CA 填主机上可读的 PEM 文件绝对路径，容器内只读。生产模式拒绝未验证的外部连接，包括 migrate。仅在隔离开发环境可显式设为 `disabled`。外部 MySQL 也应强制加密并限制客户端来源。

### 已有卷和外部库授权

先停写并备份，核实用户、已有角色和其他消费者。以下 **DBA 手工 SQL 模板** 未在目标服务器执行。只对平台独占的账号执行，替换库名、来源范围和密码占位符，避免把密码留在命令行、终端历史或日志。示例假定旧卷已有 `oip` 且密码沿用。全新外部库先创建两个用户。若升级账号已存在，保留其密码并清除不需要的旧授权。检查角色、代理和全局权限，禁止与其他业务共用。

```sql
-- 仅在 DBA 尚未创建专用库时执行。
CREATE DATABASE oip CHARACTER SET utf8mb4;
-- 仅在应用账号尚不存在时执行。
CREATE USER 'oip'@'%' IDENTIFIED BY '<应用密码>';
-- 仅在升级账号尚不存在时执行。
CREATE USER 'oip_migrate'@'%' IDENTIFIED BY '<升级密码>';
-- 旧版官方镜像曾授予应用账号全部库权限。
REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'oip'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON oip.* TO 'oip'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP, INDEX, REFERENCES
  ON oip.* TO 'oip_migrate'@'%';
-- 外部库另执行以下两行。
ALTER USER 'oip'@'%' REQUIRE SSL;
ALTER USER 'oip_migrate'@'%' REQUIRE SSL;
SHOW GRANTS FOR 'oip'@'%';
SHOW GRANTS FOR 'oip_migrate'@'%';
```

## 已上线的外部 MySQL 站点

已建库的生产站用主机上的 `/pan1/web/site.sh` 管理。下文自带数据库的首启示例只适用于新建的独立环境。生产项目为 `oip`，按顺序使用基础配置、`deploy/external-mysql.yml` 和 `deploy/production.yml`。迁移任务单独运行，普通启停不会启动内置数据库、重跑迁移或重新登记策略。

- 保持 `OIP_DB_TLS=verify_identity`，分别用业务和迁移客户端核对内网、证书链、主机名、目标库及授权。新空库建表前确认默认字符集和排序规则为 `utf8mb4` 与 `utf8mb4_0900_ai_ci`。迁移后检查表和所有有字符集的列。已有数据的库不要照搬空库操作。
- 发行包从本地 Git 提交导出，镜像标记为 `oip-release:<完整提交号>`。主机工具依赖 `tools/site_ops.py`、`tools/check-env.py`、`tools/prepare-release.py`、受控的 Python 环境和 Docker 组权限。服务配置文件仅属主可读写。除脚本按版本切换两行外，运维期间避免并发编辑。
- 首发先停预览，再启动后台。验收时固定交易日和行情版本，逐条核对净值、持仓、成交及指标。周线晚到时同一交易日可能对应不同的输入，保留原结果并在断网环境重算核实。确认图表就绪、真实加密备份及隔离恢复成功后再开放入口。
- 生产 Nginx 只发布 80 和 443。用公有证书核验源站域名，以正常系统信任链另查公网域名。替换源站证书使用主机 `tools/install-cert.sh`，不要把证书私钥纳入仓库、镜像、日志或工单。

后续更新和失败处理见[主机运维命令](operations.md#主机运维命令)。

## 构建和首启

先在受控环境执行[组装与核验](dev-setup.md)。在独立配置中设置 `OIP_ENGINE_HASH` 为引擎路径最后的 64 位目录名。不要把 `OIP_ENGINE_DIR` 当作主机整棵引擎仓库来挂载。迁移程序会完成 Alembic 升级和官方库的幂等登记。升级已有项目务必先停写、备份、核实权限及迁移版本。

在服务配置中单独注入业务、迁移、数据库初始化和会话所需的不同凭据。启用 HTTPS 时设置 `OIP_COOKIE_SECURE=1` 与 `OIP_CERT_DIR`。AI、邮箱、验证及登录服务可保持关闭。禁止把带有实际值的 Compose 渲染结果保存或贴到工单。

访客免注册体验由 API 环境变量 `OIP_GUEST_ENABLED` 控制。默认为 `0`，仅专用预览环境设为 `1`。变更后重启 API，检查 `GET /api/daily` 的 `guest_enabled`。关闭时 `POST /api/auth/guest` 返回 404，已有访客身份也不能用于受限操作。浏览公开策略不需要登录，模拟投资和运行回测先弹出登录框。开启后可在当前浏览器体验 30 天。

以下是以后经批准部署时使用的命令示例。自带库需支持卷内单文件 subpath。外部库在基础配置之后叠加 `-f deploy/external-mysql.yml`。生产覆盖文件的主机端口也仅绑定到回环地址。

```bash
cd /pan1/web/OpenInvestPilot
dc() { docker compose -p oip --env-file /pan1/web/service.env -f deploy/docker-compose.yml -f deploy/production.yml "$@"; }
dc config --quiet
dc build api
dc up -d --wait mysql
dc run --rm --no-deps -T migrate python scripts/seed_official.py --check
dc up -d --wait
dc exec -T daily python -m oip.daily run
dc ps -a
```

自带 MySQL 的 CA 由数据库首次启动生成，首次使用前须执行 `dc up -d --wait mysql`，再启动依赖它的检查或迁移。若要导入旧库，按[运维手册](operations.md)单独建表并导入，完成核对前不能 seed。验收覆盖文件 `deploy/acceptance.yml` 仅用于独立测试项目，替换全部真实市场与原始库挂载，使用显式的合成样例登记。

### 邮件和人机验证

所有环境未配置邮件时均显示“注册暂未开放”，已有用户仍能登录。生产环境不得开启 `OIP_TEST_USERNAME_REGISTRATION`，否则服务拒绝启动。该开关只供隔离的合成测试建号。开通前在发信服务商验证发件域名，按服务商提供的记录配置 SPF、DKIM 和 DMARC，检查发件域对齐。先用受控邮箱验证收件、垃圾邮件分类和邮件原文中的认证结果，确认服务商会给[一键退订的两个邮件头](https://www.rfc-editor.org/rfc/rfc8058.html)签 DKIM。参考[邮件发件人指南](https://support.google.com/a/answer/81126?hl=zh-Hans)。

#### Gmail 发信

- **Google Workspace**　使用组织域下已开通 Gmail 的完整发件地址。先确认管理员允许两步验证和应用专用密码。域名的邮件记录不能替代账号授权。请管理员核对自有域的 SPF、DKIM 和 DMARC，发信后检查邮件原文的认证结果。
- **个人 Gmail**　使用实际的个人 Gmail 完整地址。请在该账号启用两步验证并创建应用专用密码。个人 Gmail 不需要配置网站域名的邮件记录。

两种方式使用相同的 [Gmail SMTP 服务器](https://support.google.com/a/answer/176600?hl=en) 和 [应用专用密码](https://support.google.com/accounts/answer/185833?hl=zh-Hans)。在 `/pan1/web/service.env` 填写下列七项，`OIP_MAIL_FROM` 和 `OIP_MAIL_USER` 必须为同一个完整地址。应用内每日限额先用 400，提供商还可能另设额度。

```dotenv
OIP_MAIL_HOST=smtp.gmail.com
OIP_MAIL_PORT=587
OIP_MAIL_SECURITY=starttls
OIP_MAIL_USER=
OIP_MAIL_FROM=
OIP_MAIL_PASSWORD=
OIP_MAIL_DAILY=400
```

换仓邮件包含重试，每日最多使用 `OIP_MAIL_DAILY` 的 70%，例如总额 400 时上限为 280。达到上限自动顺延，验证码和安全邮件仍按总剩余额度发送。

两个配置文件应为文件所有者私有的普通文件，权限 `600`。含空格、`$`、`#` 等字符的值使用单引号包围，值内的单引号写成 `\'`。不要用 shell 加载配置。工具使用 `check-env.py` 的解析器，只选取需要的字段。试发脚本通过终端隐藏输入收件人，凭据和收件人不会出现在命令行中，不访问数据库，也不消耗应用内配额。

```bash
cd /pan1/web
tools/test-mail.sh
# 确认收信后，由配置文件所有者执行
tools/sync-preview-mail.sh
tools/test-mail.sh preview-mail.env
./preview-stop.sh
./preview-start.sh
```

预览 API 启动时，`ai_tools.py preview-api` 先加载预览模型配置，再调用 `/pan1/web/venv/bin/python -IB /pan1/web/tools/mail_tools.py preview-api`。邮件工具只读取可选的 `/pan1/web/preview-mail.env` 中的 `OIP_MAIL_*` 与 `OIP_TURNSTILE_*`。文件缺失或模板为空时不启用邮件。主机工具由仓库 `deploy/host/` 安装到 `/pan1/web/tools/`，空模板为 `/pan1/web/preview-mail.env.example`。同步只覆盖七个邮件项，保留预览专用的 Turnstile 配置。没有从正式配置复制数据库、会话、Turnstile 或其他字段。任一邮件项缺失时原预览文件保持不变。重启后在预览登录框中点“注册”，收取验证码，设置密码和可选昵称，再用邮箱登录。

试发命令只确认 SMTP 接收，还需检查实际送达。收件服务商的一键退订要能访问公开 HTTPS 的 `/api/mail/unsubscribe`。仅此 POST 可省略 `X-OIP`。人机验证另在 Cloudflare 登记站点主机名，按[登录设置](sign-in.md)同时填写两项密钥，允许 API 和浏览器出站访问 HTTPS 443。

### 网页静态资源

`index.html` 和 `web/` 随同一版本发布。保留 `web/fonts/` 的目录结构、文件名和许可文件，部署时无需下载或编译字体。仅预加载 Geist，字体不可用时浏览器使用系统后备字体。

本地服务和两份 nginx 配置均以 `font/woff2` 提供字体。带内容哈希的 WOFF2 使用 `Cache-Control: public, max-age=31536000, immutable`。`fonts.css`、其他网页文件和首页使用 `no-cache`，每次访问都要校验。检查 HTTP 或 HTTPS 响应时确认 `X-Content-Type-Options: nosniff` 仍在。

## 资源和隔离

实测全市场单个计算进程的 RSS 约 3.6 GiB，双任务合计峰值约 6.9 GiB。旧的 4 GiB 服务上限只为解释器、文件映射、输出和监控留下很少余量。Linux 子进程默认 RSS 4,608 MiB，另设 6,912 MiB 虚拟地址空间上限。服务设置按 14 GiB 无交换空间的主机估算，实际容器仍需压测。

| 服务 | 内存上限 MiB |
| --- | ---: |
| 单槽禁网 worker | 5,632 |
| API，默认两个进程 | 1,792 |
| daily | 1,536 |
| MySQL | 1,408 |
| queue | 768 |
| evolve | 640 |
| mail | 256 |
| backup | 512 |
| nginx | 192 |
| 一次性 migrate | 896 |

生产常驻合计 12,736 MiB（含自带数据库）。不要水平扩容同一个交接槽。daily 持续轮询双市场清单，每个交易日上海时间 19:30 起允许发布当天结果，跨午夜、休市日继续补齐漏日，详见[盘后更新](daily.md)。首次初始化手动发布最新可用日。队列、每日发布和进化都经 `OIP_DISPATCH=offline` 交给同一个受限计算服务。

交接期间调度端持有文件锁。超时或取消时移除请求文件，计算服务检查到请求消失就终止子进程。上一进程退出前不可复用输入目录。锁定策略的结果文件不记录参数值。

验收只在一次性环境进行。正式开放前应在目标容器和内核上完成隔离测试，包括只读挂载、禁止访问相邻版本、清除遗留输入、拒绝联网、超时、取消与资源限制。Landlock 缺失时应拒绝计算，不能通过移除限制来绕过。仍须评审容器边界、系统调用限制、备份恢复与对外访问政策。


### 官方策略目录

迁移容器按宿主机原路径只读挂载两份策略库。初始化与
`python scripts/seed_official.py --refresh-oos` 通过校验后的真实目录自动记录官方版本的来源文件夹。
更新已有部署时先执行数据库迁移，再在迁移容器中执行该命令，刷新目录、默认说明及样本外指标。
管理员可在详情页查看目录。普通用户、访客和未登录请求均不返回该字段。私有副本不继承目录。


### 行情图表

- 仅 `daily` 读取 A 股与 A股ETF 的 `raw/adjust_factor`，只读挂载。缓存、交易日历和证券名称表仍为只读。为每个项目准备 `/pan1/web/stacks/<项目名>/charts`，目录归容器 UID/GID 10001 所有，权限 700。新建环境的主机准备脚本会创建该目录。已有环境在升级前补齐。
- `OIP_CHART_DIR=/charts` 是独立的可再生目录，`daily` 可写，`api` 只读。计算工作进程和备份不挂载。不要将该目录加入数据库、策略或上传内容的备份。合成验收环境关闭真实行情目录。
- 先完成当日策略发布，按数据库已发布日期建图表。自动构建会避开北京时间 18:20–19:25，在下次轮询时补齐。手动构建也请避开该时段。使用当前环境的 Compose 命令前缀 `dc`，在正常发布后可运行 `dc run --rm --no-deps daily python -m oip.charts.build`。后续由 19:30 的发布流程在策略事务完成并释放锁后增量追加。失败保持旧版，下一轮 watch 重试。
- 首次构建和增量文件按标的索引。新文件逐块做 SHA-256 校验，旧文件的文件号或时间戳有变化时重新核对摘要。双市场全部写完并校验后原子切换 `CURRENT`，前一版本保留。`dc run --rm --no-deps daily python -m oip.charts.build --verify` 核对全部文件摘要。修复上游历史、变更列顺序或恢复数据库后，可用 `--rebuild` 重建。预留空间同时容纳新旧数据。
- `GET /api/health` 中 `charts.status` 为 `ready`、`behind` 或 `unavailable`，`charts.asof` 是可读快照日期。图表单独降级，基础站点与策略仍可用。未完成发布的日期不会返回。网络接入仅有本站的 `/api/markets` 与 `/api/markets/{symbol}/bars`。页面按需加载本地 Lightweight Charts 5.4.0，许可与校验值位于 `web/vendor/lightweight-charts-5.4.0/`。


#### 行情概览和相关策略

- 两份 `data/cache` 只读挂载已包含日线估值、股本、基金、量比、分钟成交额和申万行业。跟踪指数取自原有只读 `etf_basic.csv`。无需添加数据卷。`daily` 在行情卷的 `overview/` 与 `related/` 内写入校验过的快照，`api` 仍然只读。两处都能重建，无需备份。
- 已有图表的环境在首次更新后运行下列命令。使用和本站相同的 `daily` 环境，避开北京时间 18:20–19:25。默认只为数据库已发布的交易日补齐缺少的文件。相同交易日不会重新生成已有 K 线。例行更新由 `daily watch` 在策略发布并释放任务锁后执行。数据源在同一天更正估值或行业时，可给第一条命令加 `--refresh-overview`。

```sh
python -m oip.charts.build
python -m oip.charts.build --verify
```

- `overview/` 以交易日和行情版本为准。分钟成交额保留最近五个交易日，并为上一版保留回退数据。价格、成交量与成交额的口径不同，均价在各交易日独立累计，再按当日与已发布日的复权因子换算。停牌时概览保留最近一次成交日的数据。
- `related/` 按公开结果版本建立证券索引，只保留仓位、成交日期和方向。新增社区发布由守护进程在下一轮检查补齐，日内已有结果无需重新读成交文件。撤回、删除和隐藏立即通过数据库权限检查生效，命中缓存同样检查。相关策略加载失败时 K 线仍可用。下一次检查会重试失败的生成步骤。

### 公开审核页面

首页 `/` 的用途和隐私链接、隐私说明 `/privacy` 及使用条款 `/terms` 无需登录，关闭脚本也能阅读。两份正文维护在 `web/privacy.html` 和 `web/terms.html`，每份都有中英文。站内旧链接 `/#Privacy` 与 `/#Terms` 读取同一份 HTML。修改正文后请按 `web/fonts/README.md` 更新中文字体。

正式站启用后，可在 Google 登录审核中分别填写 `https://openinvestpilot.ai/`、`https://openinvestpilot.ai/privacy` 和 `https://openinvestpilot.ai/terms`。请用未登录浏览器关闭 JavaScript 检查页面，并核对反向代理返回 HTML 正文和 HTTP 200。Google 登录请求 `openid email`，不申请 `profile` 或 Gmail 邮件访问权限。配置审核时核对[邮箱关联规则](sign-in.md#google-邮箱与已有账号)。


## 模型服务与预览

平台服务使用 `OIP_AI_URL`、`OIP_AI_KEY` 和 `OIP_AI_MODEL`。三项一起留空可关闭平台服务。生产配置只接受 HTTPS。默认模型需在可选列表中，旧配置不加 `OIP_AI_MODELS` 仍只提供原默认模型。配置两个平台模型时，保留已有平台地址和密钥，在受限配置中设置以下非敏感字段。

```dotenv
OIP_AI_MODEL=glm-5.3-flash
OIP_AI_MODELS=glm-5.3-flash,qwen4:35b
OIP_AI_CREDITS_ENABLED=0
OIP_AI_INITIAL_CREDITS=2000
OIP_AI_TOKENS_PER_CREDIT=10
OIP_AI_SITE_DAILY=0
```

额度保持关闭，待数值确认后再启用。关闭时 `OIP_AI_DAILY` 和 `OIP_EVOLVE_DAILY` 分别控制每人 24 小时消息和进化次数。全站每日上限与额度开关相互独立，`0` 表示不限。API 和进化服务需使用相同的模型配置。Compose 只向这两项服务提供模型凭据。策略计算进程不接收这些变量。服务切换前在备份副本检查迁移，详见[备份与恢复](operations.md#备份与恢复)。

个人模型需要独立的 `OIP_AI_VAULT_KEY`，使用随机生成的 32 字节主密钥，按 Base64URL 或 64 位十六进制编码保存。此项留空时仅关闭个人连接。不可复用会话或平台密钥。主密钥与数据库、备份包分开托管，丢失后用户必须重新填写个人密钥或重新授权。不要把配置文件加入策略备份，不要打印 Compose 的完整解析结果。

开放个人连接需允许 API 和进化服务出站 HTTPS 443。固定服务商包括 OpenAI、OpenRouter、Anthropic 和 Kimi 的两个独立站点。自定义接口只允许已验证的公网 HTTPS 地址。应在出站防火墙继续禁止访问本机、内网和云元数据服务。OpenRouter 授权使用 `OIP_PUBLIC_URL` 拼接 `/api/ai/openrouter/callback`，入口域名必须与外部访问域名一致。回调只处理模型授权，不能登录网站。保持访问日志只记录路径，不记录查询串、请求体或授权头。

### 主机工具

从审查过的版本安装 `deploy/host/check-env.py`、`deploy/host/ai_tools.py`、`deploy/host/generate-ai-vault.sh`、`deploy/host/sync-preview-ai.sh` 和 `deploy/host/preview-service.sh` 到 `/pan1/web/tools/`。同时将 `backend/oip/ai/settings.py` 复制为 `/pan1/web/tools/ai_settings.py`，使主机检查器与运行时使用同一套规则。现有的邮件工具仍需保留。

以下命令由配置持有人在停止编辑正式配置后按需执行。两份配置文件必须归当前用户所有且权限为 `600`。检查器和工具不执行配置文本，含 `$`、`#` 或单引号的值按邮件配置章节所述规则引用。生成工具只补空缺的主密钥，已有非空值绝不覆盖。同步工具只读取允许的模型项，首次生成预览专用的独立主密钥，后续保留。平台三项不完整、已有文件权限错误或主密钥相同时停止同步。

```sh
cd /pan1/web
./tools/generate-ai-vault.sh
./tools/check-env.py
./tools/sync-preview-ai.sh
./preview-stop.sh
./preview-start.sh
```

预览 API 和本地进化工作进程分别运行 `ai_tools.py preview-api` 与 `ai_tools.py preview-worker`。两者只读取 `/pan1/web/preview-ai.env`，文件不存在时清空继承的模型变量，正常启动并关闭 AI。同步后，平台调用会使用同一上游服务的配额，预览的数据库计数独立。重启后使用注册账号在账户的“模型”页确认选择，参见[模型配置与计费](ai-chat.md#配置)。

### 行情总览升级

仅 daily 增加 A 股 `data/raw/index` 的只读目录挂载。检查该目录、两市缓存及已发布日期，确认 daily 具备图表目录写权限。首次升级在行情采集时间以外，从本次发布目录执行以下命令。命令使用当前数据库已发布日，沿用既有 K 线块。

```bash
docker compose -p oip --env-file /pan1/web/service.env -f deploy/docker-compose.yml -f deploy/external-mysql.yml -f deploy/production.yml exec -T daily python -m oip.charts.build --refresh-overview
```

检查 `/api/health` 中的图表日期和 `/api/markets/overview?market=AShare`、`market=AShareETF`。指数文件按日期升序读取，缺少或未到发布日时不展示。补录指数后可重复以上命令。每日由 daily 在策略发布后更新，失败保留上一版。公开持仓统计每次响应均重新按公开权限筛选。总览属于可再生投影，无需新备份或表迁移。只有网页服务的预览环境需手动刷新投影。

核验时在 daily 容器中运行以下只读命令，将日期替换为当前已发布交易日。工具检查指数挂载，按原始数据独立核对指数、分布、成交额、行业和各榜单。日期后可以再传入早于发布日的交易日逐日核对。缺少个别指数文件不会阻塞核验。

```bash
docker compose -p oip --env-file /pan1/web/service.env -f deploy/docker-compose.yml -f deploy/external-mysql.yml -f deploy/production.yml exec -T daily python scripts/verify_market_overview.py /charts 2026-12-31
```

### 日、周、月 K 历史升级

日线从 2016-01-04 或实际上市交易日起展示。周线、月线按交易日期合成，以期间最后一根实际交易日为标签。分时、五日和分钟线仍从 2026-01-01 起提供。2026 年前已经退市的证券保持隐藏。早期样本不满均线窗口时不输出数值。历史 ETF 有少数源记录的开盘价超出当日高低区间，归档保留原始四价，构建统计中的 `historical_open_outside` 记录数量。原有近期行情的校验保持不变。

1. 沿用现有行情挂载和数据库，不需要迁移表。预留至少约 1.1 GiB 的额外净空间及临时文件余量，检查图表目录可写。记录当前已发布日，备份现有 `/charts/CURRENT`、`overview/CURRENT`、`related/CURRENT` 指针，保留关联的不可变文件。避开北京时间 18:20 至 19:25。
2. 按正常流程升级获准版本。新版 API 可读格式 1 和 2。由 daily 的自动轮询或以下命令完成升级。若构建锁正在使用，等正在运行的构建完成再验证。已有图表无需 `--rebuild`。

```bash
dc=(docker compose -p oip --env-file /pan1/web/service.env -f deploy/docker-compose.yml -f deploy/external-mysql.yml -f deploy/production.yml)
"${dc[@]}" exec -T daily python -m oip.charts.build
"${dc[@]}" exec -T daily python -m oip.charts.build --verify
```

3. 新增的历史日线按每块最多 64 个交易日落盘，原有近期日线、分钟线和预热状态继续复用。两个市场通过校验后切换价格目录指针。之后每日仅追加新交易日。检查健康接口与已发布日期相同，再用 `SH.600036` 的日 K 接口跟随 `before` 一直请求到 2016-01-04，确认周 K 和月 K 可继续翻页，分钟线仍无 2026 年前的数据。
4. 如果升级失败，先核实旧指针仍可读，排查磁盘空间、输入数据及文件完整性。保留旧文件，修正原因后重复默认命令。如果已切换到格式 2 且需要回滚旧代码，先暂停写入，在维护窗口恢复同一快照的配套投影指针和价格指针并核对日期，确保旧版可读取格式 1，不能让旧写入器继续更新格式 2。

可选的独立核验在挂载了原始 CSV 的隔离工作树运行。将 `--charts` 和 `--previous` 指向待验及旧版副本，指定共同的已发布日期。脚本只读，不需要为线上容器增加挂载。

```bash
PYTHONPATH=backend OIP_DATA_DIR=/pan1 python scripts/verify_chart_history.py \
  --raw-root /pan1 --charts "$charts" --previous "$previous" --asof "$asof"
```
