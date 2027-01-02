# 日常运维与恢复

以下命令沿用[部署指南](deploy.md)的 dc 函数和目录。每次操作先确认项目名、数据卷和目标库。外部策略、日志、备份和验证报告仅保存在授权环境。下文 Bash 函数、Linux 路径、证书与密钥轮换、计划回放是服务器示例，未在目标主机执行。当前版本未执行容器部署或恢复演练。

## 主机运维命令

在服务器登录用户的终端使用下列命令。按需单独执行，避免在行情采集时段更新、重启或备份。

| 命令 | 用途 |
| --- | --- |
| `/pan1/web/site.sh status` | 当前提交、服务状态、健康状态和未完成升级提示 |
| `/pan1/web/site.sh logs` | 各服务最近 150 行内的错误和警告计数，以及末尾事件的时间、级别或 HTTP 状态。隐藏请求内容、账号、路径和凭据 |
| `/pan1/web/site.sh backup` | 复用在线一致性快照及 age 加密，在 `stacks/oip/backups/manual` 生成独立归档，不占用每日归档名 |
| `/pan1/web/site.sh stop` | 保留卷和容器，停止正式进程 |
| `/pan1/web/site.sh start` | 检查配置、镜像及数据库兼容性，先后台后网页 |
| `/pan1/web/site.sh restart` | 检查后停启全站，会短暂中断服务 |
| `/pan1/web/site.sh update <提交号>` | 仅使用已在本机核准的 Git 提交。不会拉取、推送或合并 |

手动归档与自动备份分开保留，定期核算空间并复制到站外。恢复时用匹配版本、无外连的独立环境、独立数据库凭据和只读备份密钥，先建空表，禁止登记策略后再导入。恢复工具核对表、文件及引用后，另核对发布日和公开结果。密钥和配置备份单独保管。

更新先检查当前服务并备份，再准备目标发行包和镜像。脚本在 `backups/updates` 保留权限为 600 的旧配置。停服后运行目标迁移并核对版本、表结构和健康状态，通过才原子替换配置中的提交号和镜像标识。普通启停和自动更新均不执行目录重登记，涉及新目录、数据回填或引擎变更的发行版须另按其发布说明处理。

如果升级失败，脚本先停新服务。旧镜像、迁移版本、表和列以及 Alembic 检查都通过后才尝试恢复旧版。数据库已变更或无法确认兼容时保持停机，保留 `runtime/ops-oip/update.pending`。此时不要删除标记或手动启动旧镜像。先保全现场，在隔离库验证备份恢复和差异，再决定向前修复或经授权恢复数据。没有自动降级或清库操作。启动时 8790 预览应已停止。

## 盘后、健康与日志

- 检查 `dc ps -a`、/api/health 与 /api/daily。health 的 503 表示数据库或行情就绪条件不满足。asof 是最后有效日，pending 为首个待补日，空库首次盘后前可为空。服务健康不保证日期已推进。
- 交易日上海时间 19:30 后先核对两个市场的清单日期、日历和交付状态。晚到的数据由 watch 自动按序补发，跨午夜或遇上休市日仍会轮询。只有确认最近可用交易日已过发布时间后，才可手动执行 `dc exec -T daily python -m oip.daily run`。指定日期用 `--date YYYY-MM-DD`。历史回放用 `python -m oip.daily replay --from YYYY-MM-DD --to YYYY-MM-DD`，在新的独立环境启动，不回拨已发布的有效日。重复运行同一天不重复入账。
- `dc logs --tail 100 api daily evolve queue worker mail` 查看近期事件。应用日志按时间、级别、模块、任务编号输出，目录 OIP_LOG_DIR，默认每文件 10 MiB，保留五份轮转。可用 `dc exec -T worker tail -n 80 /logs/worker.log` 查询计算错误。原始异常可能含敏感内容，只给授权维护人员查看。数据库 daily_logs 按日记录步骤、耗时和失败状态。
- queue 停止时等待任务保留。重启后运行中任务超过截止时间会失败，可重新提交。evolve 单独维护 120 秒租约，崩溃后等待租约到期并从已保存的轮次继续。若任务堆积，查看 worker 心跳、卷权限、磁盘和超时。单槽交接期间不要手工删除锁或请求文件。MySQL 断开后先检查数据库健康，恢复后用一次测试回测验证。nginx 502 时检查 API 健康，重新创建 API 后重启 nginx 刷新内部地址。
- 官方目录由一次性 migrate 服务从两份只读 library 登记。输入变化产生新版本，模拟账户继续绑定原版本。管理员从工作室进入官方详情，修改资料、隐藏标志、样本外起点和标准区间，无法公开锁定源码，随后重算盘后结果。核准前样本外起点保持空白。

## 迁移到空 MySQL

1. 停止写入，等运行中的任务结束，备份后再开始。检查源库与所用发布版的 Alembic head 是否一致。SQLite 用在线备份接口取得一致副本，不能单独复制活动数据库主文件。把副本 `app.db` 和同一时点的**完整** `strategies` 目录放在受限的 `/pan1/web/import` 下。在线复制期间若文件仍有变化，应重新成对复制。
2. 为目标使用新项目、新数据库和空策略卷。使用[部署指南](deploy.md)中的对应 Compose 组合。外部库先由 DBA 建好专用空库和账号，跳过启动 mysql 的命令。升级到 head 后禁止提前运行 seed 或整套服务。
3. 使用应用账号导入和核对。数据库地址由受限配置注入，不在命令中写密码。

```bash
dc up -d --wait mysql
dc run --rm --no-deps -T migrate python -m alembic -c backend/alembic.ini upgrade head
dc run --rm --no-deps -T migrate python -m alembic -c backend/alembic.ini check
transfer() { dc run --rm --no-deps -T -v /pan1/web/import:/source:ro -e OIP_SOURCE_URL=sqlite+aiosqlite:////source/app.db -e OIP_SOURCE_STRATEGY_DIR=/source/strategies api python "scripts/$1.py"; }
transfer migrate_sqlite_to_mysql
transfer verify_migration
```

脚本从 Alembic 获取当前版本，检查两边的版本、表和字段。按外键顺序插入，自引用二次回填。对所有业务表逐行计算按主键排序的 SHA-256 和行数，覆盖已验证邮箱、验证码摘要、限额、已用人机令牌摘要、换仓邮件队列、会话、版本、`comments` 历史数据、回收站、论坛、附件元数据、钱包、卖出凭证、待清理记录和通知。另查源码指纹、自进化成功轮次的程序、结果文件、附件大小和目录摘要。逐笔核对回测末点、独立指标文件与数据库净值，并检查每条盘后结算记录的当日净值。已清除的策略不依赖原文件恢复卖出凭证。校验失败时按相对路径或记录编号定位，结果文件无法解析或缺字段时也会列出相对路径。每次最多列出 10 项，其余只显示数量。彻底删除策略时，关联的历史记录也会从 `comments` 表清除。确认 pending_removals 中的清理任务符合预期。

失败就保持停写和原入口。先查版本、缺失文件和空间。文件系统与数据库不能跨卷原子提交，复制或磁盘故障后可能留下部分文件，改用新的空卷重试。通过后再启动全部服务。

## 用户回测队列

`OIP_BACKTEST_ACTIVE` 默认 3，限制每个账号排队和运行中的回测总数。`OIP_BACKTEST_DAILY` 默认 50，按过去 24 小时滚动计算。两项都接受正整数，调整时同步更新 API、队列和进化进程。超限请求返回 HTTP 429，正文含中英文原因和实际限额。

直接回测、对比、策略生成和进化共用限额。生成请求与生成后的自动回测合计一次。进化提交时预留第一次评估，后续每次训练、修复重测和检验各计一次，达到上限后保留已完成轮次。取消、失败或删除策略都不会恢复当日次数。单独的 `backtest_uses` 表只保存计数所需的编号、时间和预留状态，每次提交清理该账号已过期记录。

每条队列按用户轮流领取，同一用户内部按提交顺序执行。普通队列和进化队列各自执行，每个用户在每条队列只能占用一个执行位。盘后统一发布使用独立流程，不占用这些额度。

## 论坛附件

论坛帖子和回复只能附图片，每条最多 4 张。`/api/media` 接受 JPEG、PNG、WebP 和 GIF，单张上限 5 MiB。HTTP 和 HTTPS 的 nginx 配置均允许 6 MiB 请求体，超过 5 MiB 且不超过 6 MiB 时由 API 返回 413，更大请求由 nginx 返回 413。音视频上传返回 415，未发布的音视频附到帖子或回复时返回 400。

图片和已发布的音视频文件保存在策略目录的 `media` 子目录，随目录迁移备份。历史音视频支持分段读取和删除。总限额 `OIP_MEDIA_TOTAL_MB` 默认 5120 MiB，每用户滚动 24 小时 100 MiB。达到上限后已有附件仍可查看。上传满 24 小时仍未发帖的附件在后续上传时回收。每个连接下载首个 MiB 后，nginx 将下载速度限制为每秒 1 MiB。

## 代理和 API 重建

两个 Nginx 配置都在页面、API、重定向和错误响应上拒绝被嵌入其他页面。CSP 只增加 `frame-ancestors 'none'`，不限制网页内部加载 Turnstile 或跳转到授权方。API 响应采用 `no-referrer`，普通页面用 `strict-origin-when-cross-origin`。保留退订页本身的脚本、表单和样式限制。Nginx 不发送版本号，访问日志不包含查询参数。

重建 API 后，Nginx 使用 Docker 内置 DNS 重新解析服务名 `api`，成功解析缓存 5 秒，单次查询超时 2 秒。容器离线和 DNS 切换期间可能短暂返回 502。待 `api` 健康后访问 `/api/health` 确认恢复，无需重启代理。仅修改 Nginx 配置本身时才需要验证配置并重新加载。

在已准备依赖和引擎的 Linux CPython 3.13 虚拟环境中执行 `python scripts/check_proxy_recreation.py`，需要 Docker 权限及本地缓存的 `python:3.13-slim-trixie` 和 `nginx:alpine`。该检查在内部网络用临时自签证书和合成 SQLite 启动 API，更换容器 IP，核对版本、健康、授权回调及退订响应，不发布宿主机端口。

## 管理员权限

在受控终端按已验证邮箱授权或撤权。请使用可信终端输入，避免将实际地址写入命令历史，运行时本机进程参数仍可能被有权限的用户看到。正式环境在 API 容器内使用同一命令。

```bash
python -m oip.admin --email "$OIP_TARGET_EMAIL"
python -m oip.admin --email "$OIP_TARGET_EMAIL" --revoke
```

找不到已验证的账号时命令失败，不创建账号。原有用户名参数继续可用。只有新建管理员时才能配合用户名使用 `--create`，在终端按提示输入密码。权限发生变化时该用户需要在所有设备上重新登录。

## 邮件与账号

- `mail` 定期清理过期记录。验证码 10 分钟失效，发码记录保留至一小时限额窗口结束后清理。所有发码请求统一占用每日额度，包括不投递的找回请求，防止从限额判断邮箱是否注册。安全提醒、试发和换仓邮件共用额度，按 UTC 日重置。换仓邮件（含重试）最多使用总额度的 70%，向下取整。默认 400 封中最多 280 封用于换仓，其余留给账号邮件。验证码和安全通知也能使用尚未消耗的换仓份额。达到任一上限后，换仓邮件推迟到次日，不增加尝试次数。升级当天无法还原历史发信分类，已有用量保守计入换仓计数，下一次重置后正常分类。改密码、更换或移除邮箱仍可完成，当次安全提醒会跳过并记录警告。
- 换仓邮件在结算事务中写入 `rebalance_mail`。检查 `status`、`attempts` 和 `due`。待发、待重试、已送交 SMTP、跳过和失败分别为 `pending`、`retry`、`sent`、`skipped`、`failed`。临时错误依次等待 1、5、30、120 分钟，总共最多尝试 5 次。永久失败不重试。中断后等待 3 分钟租约过期，重发沿用原 Message-ID。SMTP 已接收而进程尚未写回时，收件端可能看到重复投递。
- 收不到邮件时检查服务健康、配置、日限额、发信服务商退信记录和垃圾邮件。用[试发命令](deploy.md)检查收件。人机验证服务不可用时见[临时关闭方法](sign-in.md)。日志中不要记录密码、验证码、完整退订链接或密钥。

## 平台模型预留额度的回收

API 和进化服务各自在启动时检查一次，此后每 60 秒检查一次，不依赖新请求。只处理超过时限仍为 `running` 的 `ai_platform_uses` 记录。聊天与自动修正的时限为 600 秒，进化每次调用为 1,200 秒。两者再留 120 秒余量。重启不会立即回收仍在有效期内的请求。

- 超过 12 分钟的聊天或修正、超过 22 分钟的进化调用，会在下一轮检查时记为 `interrupted_timeout`，实际扣费为零。有预留的调用按原 token 数全额退回，`ai_credit_entries` 流水为 `timeout_refund`（超时退回），可按 `use_id` 对照。期间调整换算比例或关闭额度也不影响退款。未预留的调用不产生退款流水。全站每日调用次数不回退。
- 多个进程可同时运行。回收和结算都先锁定同一账户，再核对该笔调用。每笔只处理一次，迟到结算不再扣款。正常收到部分内容后中断的调用仍按用量结算。
- 如超出上述时限和一个检查周期仍未退回，检查 API 与进化服务心跳、服务器时钟和数据库连接。日志只记录处理数量或重试提示。数据库恢复后会自动重试，不要手工再加一次余额。

## 备份与恢复

**密钥和备份分开保存，保留独立的受控密钥副本。丢失密钥无法恢复。** 只恢复可信来源的备份。备份包含敏感账号数据、策略、论坛和运行结果，不包含行情、主密钥、明文服务凭据、缓存和运行锁。备份前确认无人把额外凭据放进策略目录。

个人模型连接的数据库记录含认证加密后的密文和密钥末四位。每个环境分别将 `OIP_AI_VAULT_KEY` 放入受控密钥库，与数据库、备份包和备份加密密钥分开保管。恢复到原环境时，先核对是否具备原主密钥。丢失后现有个人连接无法解密，用户需要重新填写密钥或重新授权。不要把正式主密钥带到预览或测试环境。数据库备份不含磁盘上的策略和上传文件，仍需按下述流程一起备份。

默认用 [pyrage](https://github.com/woodruffw/pyrage) 实现的[标准 age 格式](https://age-encryption.org/v1)封装 ZIP64。它支持逐块认证与流式读写，无需自定义加密格式。清单记录版本、UTC、文件摘要和各业务表摘要。加密输出目录只有密文，完成时从 .partial 重命名为 .zip.age。密钥须用独立、只读的 X25519 身份文件。文件路径可以指定，密钥内容不能写进环境、命令参数、日志或备份目录。

**提前核算磁盘空间。** Compose 通过 `OIP_TRANSFER_DIR=/logs` 使用磁盘卷上的临时文件，绕开内存盘 `/tmp`。备份和解密各需要一份未加密 ZIP 的临时磁盘空间，备份目录另留密文空间，恢复目标另留完整数据库与解压后策略目录。迁移还需要为 JSONL 留出空间。压缩率按最坏情况接近原大小估算，并限制临时卷访问权限。不要把临时目录放进策略目录或备份目录。按保留周期另计历史副本，停写前确认空间。

首次生成身份文件只做一次。在安装项目依赖的受控环境中运行，妥善设置所有者和权限，让容器 UID 10001 可读。生成器使用独占创建，禁止覆盖旧密钥。以下生产路径及权限须在服务器另验。

```bash
python scripts/backup_key.py /pan1/web/keys/backup.key
```

### 每日自动备份

生产 Compose 的 `backup` 服务按上海时间每天 03:00 运行，不改主机 crontab，也不停止站点。启动前先准备上述密钥和只允许备份进程访问的备份目录，密钥文件须允许容器 UID 10001 读取且不可写。目录在 `/pan1/web/stacks/oip/backups/automatic/`，每天一个 `oip-auto-YYYY-MM-DD.zip.age`。当天 03:00 后重启会补做当天缺少的备份。避开 18:20 至 19:25 的行情任务。开发环境按需使用 Compose 的 `backup` profile，预览默认不运行。

- MySQL 使用 InnoDB 和 [REPEATABLE READ 一致性快照](https://dev.mysql.com/doc/refman/8.0/en/commit.html)，SQLite 用[在线备份接口](https://sqlite.org/backup.html)制作临时副本。快照前后核对文件标识和修改时间，按库内引用选出已保存版本、成交与持仓、进化轮次和上传文件，跳过写入中的文件。校验策略指纹、文件引用和净值，流式复制每个文件时复核是否变化。发现冲突时放弃未完成文件，重新取快照。
- 估算数据库导出和文件体积，临时盘与目标盘分别预留 512 MiB，位于同一磁盘时合并计算。加密落盘并原子改名后才清理旧包。保留最近 7 个成功的每日备份和过去 4 个有备份的完整自然周各一份，优先选择周一，同一天只存一份。手动备份不参与轮转。
- `dc logs --tail 50 backup` 可查看成功或错误类别。容器健康检查会报告失败，`/api/health` 中 `backup.status` 包括 `waiting`、`running`、`ready`、`overdue`、`failed`、`stale`、`unavailable`，`last` 表示最近成功的上海日期。故障不阻断网站访问。进程每分钟检查，失败后约两分钟再试。检查密钥权限、磁盘、数据库和正在变化的策略文件。恢复使用同版本空库和下方 `scripts/restore.py`，参数改为 `/backup/automatic/oip-auto-YYYY-MM-DD.zip.age`。
- RDS 自带备份无法恢复策略和上传。另准备有版本保留的异地目录，用受限 SSH 身份传输已完成的密文。先通过独立渠道核实对端主机指纹，配置 `OIP_OFFSITE` 为该目录的 SSH 目标（主机和绝对路径），手动或由异地系统拉取。示例命令不会同步身份文件和未完成包，也不删除异地副本。

```bash
rsync -a --checksum -e 'ssh -o StrictHostKeyChecking=yes' \
  --include='oip-auto-????-??-??.zip.age' --exclude='*' \
  /pan1/web/stacks/oip/backups/automatic/ "${OIP_OFFSITE:?}"
```

定期在隔离环境从异地副本恢复并核对清单。备份密钥和模型主密钥另外保管，均不要复制到备份目标。

### 手动离线备份与恢复

先安排维护窗口并停写，保留数据库服务。以下备份命令未挂密钥或文件可写时会失败。`--no-encrypt` 是明确选择明文 ZIP 的例外，仅限隔离测试。生产不得使用。

```bash
dc stop nginx api daily evolve queue worker mail backup
dc run --rm --no-deps -T -v /pan1/web/keys/backup.key:/run/secrets/oip-backup.key:ro -v /pan1/web/stacks/oip/backups:/backup api python scripts/backup.py /backup
dc up -d --wait
```

恢复演练隔离 SMTP，避免向原用户投递。恢复前用相同版本的代码与新项目。新卷必须先建表但不能 seed。下面以自带库为例，将文件名改为实际输出。外部库要同时改用另一个空库及受限配置，禁止沿用原业务库地址。恢复程序先完整验证密文、目录和归档摘要，再写目标并复核。错误密钥、截断或篡改均不能进入写入阶段。旧的可信明文 ZIP 须显式加 `--allow-plaintext`。跨版本时先在原版本的隔离环境恢复，再按升级流程迁移。

```bash
fresh() { docker compose -p oip-restore --env-file /pan1/web/service.env -f deploy/docker-compose.yml -f deploy/production.yml "$@"; }
fresh up -d --wait mysql
fresh run --rm --no-deps -T migrate python -m alembic -c backend/alembic.ini upgrade head
fresh run --rm --no-deps -T -v /pan1/web/keys/backup.key:/run/secrets/oip-backup.key:ro -v /pan1/web/stacks/oip/backups:/backup:ro api python scripts/restore.py /backup/oip-UTC.zip.age
fresh run --rm --no-deps -T -v /pan1/web/import:/source:ro -e OIP_SOURCE_URL=sqlite+aiosqlite:////source/app.db -e OIP_SOURCE_STRATEGY_DIR=/source/strategies api python scripts/verify_migration.py
```

最后一条命令只用于同一时点的独立 SQLite 副本。若核对源是外部 MySQL，单独注入只读 `OIP_SOURCE_URL`、`OIP_SOURCE_DB_TLS=verify_identity` 及所需的容器内 `OIP_SOURCE_DB_CA`，不要借用目标库密钥。SQLite 本机切换 `DATABASE_URL`、`OIP_STRATEGY_DIR` 与密钥路径也可备份恢复。核对通过后先在隔离端口验证站点，再切入口并保留原卷。

## 密钥轮换

通知用户重新登录，停止 API 和 mail，使用密码管理器或 openssl rand -hex 32 生成新 OIP_SECRET_KEY，原子替换受限 env 文件并重新创建所有 API 和 mail 实例，Nginx 将自动重新解析 API 地址。验证旧 Cookie 返回 401，新登录可用。旧验证码及退订链接也会失效，不要回滚到旧密钥。单独轮换数据库密码必须先在 MySQL 内更新对应账号，不能只改 env。证书轮换后检查 nginx 配置并重新加载。

## 同日行情修正与停服

`daily watch` 在正常补发、失败重试和模拟投资初始化之外，检查已发布日的双市场清单。两市数据日都等于已发布日、周线末日一致、同日更新且两侧版本均变化后，至少再观察 180 秒。变动会重新计时。18:20 至 19:25 期间不启动修正。已有日线发布记录使用旧版摘要时，以当日快照和两市构建日期为依据进行首次核对。

周线补齐时，检查官方、社区和未冻结模拟持仓依赖的版本。只修正依赖周线的结果。没有跟投的私有副本和历史回测保持原样。模拟账户按原有起始日、策略版本和资金口径重算，不重开账户。只要任何一条失败或写入前行情再次变化，就不切换任何指针。成功时同一事务写入 `daily_logs` 的 `feed:` 版本标记。服务重启后无需手动回放交易日。修正不重发通知、邮件或结算积分。

服务收到 SIGTERM 后停止取新任务。离线计算保留待处理请求，队列使用原任务及原配额记录重新排队，进化服务按租约恢复已存轮次和已获准的评估，邮件按原租约重试，备份只在完整加密后发布。停服应按正常命令等待服务退出，不主动执行强制终止。恢复后检查六个进程心跳、最近一次发布日和备份状态。

## 服务器端公用管理员

以下命令仅在具有管理员工具的服务容器内交互执行。输入已有管理员的八位 UID。命令会替换该管理员的原邮箱，不向模拟域名发邮件。密码仅在交互提示中输入，不要放入参数、脚本或日志。

```bash
read -r -p '管理员 UID ' target_uid
python -m oip.admin --uid "$target_uid" --set-email admin@oip.test --reset-password
```

可以分别使用 `--set-email` 和 `--reset-password`。重设密码或设置别名都会撤销该账号的全部会话。仅支持管理员使用 `oip.test` 别名，别名不能收验证码，遗忘密码须通过服务器重设。撤权会移除模拟别名。授权和撤权仍分别使用 `--uid` 或 `--email` 定位已有账号，不影响其他管理员。普通账号不能通过注册、绑定或 Google 声明写入 `oip.test` 和 `openinvestpilot.ai` 邮箱。用户名登录保留。
