# V1 验收与复测

> 历史资料。旧引擎、Windows 回测、原官方目录、统一基准、旧资金和样本外日期等约定均已失效。当前行为以[设计决定](decisions.md)和[开发指南](dev-setup.md)为准。下文的旧版演练不代表 aqtrader 版本已部署。

## 当前版本的验证入口

在[开发指南](dev-setup.md#检查)指定的环境运行双库、原生引擎和浏览器检查。参考权益对比应先核对初始资金，若口径不同，分别记录标准资金下的单位净值和按参考资金复算的绝对权益。对每条策略同时检查基准、至少六个截止日的权益与收盘待成交订单。详见[服务器检查表](server-checklist.md)。下文 PowerShell 步骤仅供查阅，不能用于当前回测。

## 可复用记录模板

复制此节填写。证据只记录状态、数量和受控日志索引，不贴业务数据、策略、说明、净值或凭据。

| 项目 | 记录 |
| --- | --- |
| 版本、构建 SHA、日期与验收人 | 待填 |
| 主机、引擎、数据库、Compose、数据类型 | 待填 |
| 静态校验、权限与错误脱敏 | 结果和证据 |
| 空库启动、运行用户、挂载、健康和 TLS | 结果和证据 |
| SQLite / MySQL 测试、端到端、迁移 | 各自结果及跳过原因 |
| 备份恢复与错误恢复 | 步骤、判据、结果 |
| 数据保密检查、未决事项、是否放行 | 结论、负责人和复查时间 |

## 本地记录 · 2026-12-21

候选版本 1.0.0-rc1，应用构建 61c5f98。Windows、Python 3.12、AKQuant 0.4.31、SQLite、Docker Desktop Linux Engine 28.3.3、Compose 2.39.2、MySQL 8.4。执行方式为本地自动化，组内最终签收待办。

| 验收点 | 实测结果 |
| --- | --- |
| EDIT 和脱敏 | 四类模块访问均拒绝。12 份外部模板静态通过。合成异常内容不出现在数据库公开错误字段与接口 |
| 空库与隔离 | 构建、配置、首次迁移和 seed 完成。API、queue、worker、daily、MySQL、nginx 全部 healthy。worker 实测为 UID 10001、无网络、只读根文件系统、2 核与 4 GiB 限额 |
| 数据迁移 | 合成 SQLite 导入空 MySQL，13 张业务表行数和校验和、95 个策略及结果文件一致。4 个回测与 1 个账户精确核对通过 |
| 备份恢复 | MySQL 归档恢复到另一项目的新数据库卷和策略卷，重新对照原始 SQLite 全通过。SQLite 归档也恢复到新库和新目录并通过 |
| 日常流程 | SQLite 和 nginx → Compose MySQL 的 e2e 均通过。覆盖双用户、非法输入、并发回测、生成和社区生命周期 |
| 中断恢复 | 强杀计算 worker 后任务可恢复。强杀 queue 后超期任务转失败。强杀盘后进程后原有效日仍在，重跑与一次性回测曲线一致。MySQL 断开时健康检查 503，重启后自动恢复并完成新回测 |
| 服务与检查 | 临时证书测试 HTTP 308、HTTPS 首页及两个系统接口 200。登录注册限速、配置拒绝、ruff、双库 Alembic check 均通过 |
| pytest | SQLite 与 Compose MySQL 各 80 项通过，无跳过，包含外部模板和行情集成。各有一条依赖弃用提示 |
| 交付边界 | 数据与密钥留在仓库外。此记录证明本地候选版本的演练结果，不代表正式服务器验收。限制见[已知问题](known-issues.md) |

## 接入服务器前的本地演练 · 2026-12-29

基线 `40f8f5b`。本地分阶段构建，最终应用代码 `1241151`。Windows、Python 3.12.10、AKQuant 0.4.31、Docker Desktop Linux Engine 28.3.3、Compose 2.39.2、MySQL 8.4.13。使用随机测试密钥、只读行情、只读策略源、SQLite 在线副本和隔离项目。组内验收与真实服务器联调尚未进行。

| 验收点 | 结果 |
| --- | --- |
| 静态和结构 | Ruff 检查与格式校验通过，20 个 JS 通过语法检查。自带、外部及各自叠加生产配置均通过 Compose 校验。两种数据库升级到 `e71c3b5269af`，Alembic check 均无差异 |
| 自动化 | SQLite 176 项、MySQL 8.4 176 项通过，无跳过。各有一条 Starlette 依赖弃用提示。Playwright 使用 Chrome，3 项通过。外部策略只读检查 12 个有效，0 跳过，0 失败。异构清单、重复导入、多个错误和越界链接均验证 |
| A 空库 | 首次发现 MySQL 8.4 新账号认证需要安全连接，改为只挂载本卷的 CA 后重新用全新卷首启。30.12 秒到健康，迁移退出 0。升级账号建表和改表成功，应用账号建表、删表均被拒绝。禁网 worker 仅有回环网卡。端到端 58.50 秒，覆盖注册登录、编辑、并发回测、对比、模拟投资、盘后、发布撤回、发帖及图片、通知、回收和赎回。本地假接口完成对话及 10 轮自进化 |
| B 故障 | 最终复测 264.78 秒。计算重启后恢复，队列超时任务失败，进化租约到期后续跑且已存轮次一致，盘后重跑和一次性回测曲线一致。断库时健康检查 503，重连后新回测成功。另将演练后的 MySQL 加密备份恢复至 SQLite，含卖出凭证、附件和自进化程序，149 个文件核对通过 |
| C 生产覆盖 | 临时证书和回环高位端口。308 保留路径和查询串，HTTPS、HSTS、Secure、HttpOnly 和 SameSite=Strict 通过。应用和 nginx 均返回过 429。图片 5 MiB 接受，多 1 字节被 API 拒绝，超过 20 MiB 被 nginx 拒绝。API 和 MySQL 无宿主端口 |
| D 迁移与恢复 | 在线复制后迁移 67.47 秒，独立核对 46.69 秒。25 张业务表行数和 SHA-256、1,139 个文件及 20 份回测、1,796 条盘后记录的净值一致。加密备份 10.03 秒、67,075,163 字节，错误密钥和篡改均失败，目标表及策略卷保持空。异卷恢复 9.73 秒，再次核对 41.61 秒。应用读取 20 份历史回测及末日明细。Chrome 打开首页、列表、详情曲线和论坛，新账号完成 126 个交易日的真实策略回测 |
| E 外部库 | 独立数据库容器、自签 CA、强制加密和带特殊字符的密码。证书与主机名一致时通过，错误 CA、错误主机名及关闭 TLS 均被拒绝。完整启动 20.23 秒，无自带 mysql，应用 DDL 被拒绝，HTTPS 注册、登录和 202 个交易日回测成功 |
| 容量 | 两组 5 GiB 合成附件，内存上限 384 MiB，/tmp 仅 8 MiB。可压缩样本的加密归档为 72,398,384 字节，容器峰值约 90.74 MiB。随机样本归档为 5,371,720,400 字节，容器峰值约 90.60 MiB。均恢复并逐文件核对通过 |
| 边界 | 验证了模拟投资赎回、删除策略后保留卖出凭证、登录账号删除申请及退出失效。产品没有自助销毁登录账号的接口。未调用真实 AI、第三方登录或邮件。正式域名、证书、运维权限与服务器容量仍须另验，见[服务器清单](server-checklist.md) |

耗时为本机单次命令的实际时间，包含容器启动开销。各项采用首次完整演练或修复后的空卷复测值。容量测试读取容器 cgroup 峰值。验收材料仅在仓库外保留，禁止上传用户数据、策略、原始日志和密钥。

## 本次 PowerShell 复测命令

下面是实测命令，项目名、解释器和受限目录用变量代替。`$py` 指向装有项目依赖的 Python 3.12，`$r` 是仓库外的新目录，`$market`、`$official` 只指向获准只读的行情及模板。使用 PowerShell 7，在当前检出根目录的干净终端执行。启动前检查 8784、8785、33484 空闲，不与其他项目共用。停在第一个意外失败处检查日志。

### 静态、双库和浏览器

```powershell
$env:COMPOSE_DISABLE_ENV_FILE = '1'
$env:PYTHON_DOTENV_DISABLED = '1'
$env:PYTHONPATH = "$PWD\backend"
& $py -c "import oip; print(oip.__file__)"
& $py -m ruff check backend scripts ui_tests
& $py -m ruff format --check backend scripts ui_tests
Get-ChildItem web -Recurse -File -Filter '*.js' | ForEach-Object { node --check $_.FullName; if ($LASTEXITCODE) { throw $_.Name } }
$env:OIP_DATA_DIR = $market
$env:OIP_OFFICIAL_DIR = $official
$env:OIP_REFERENCE_DIR = $null
& $py scripts/seed_official.py --source $official --check
$env:OIP_TEST_DATABASE_URL = $null
$env:DATABASE_URL = "sqlite+aiosqlite:///" + $r.Replace('\','/') + "/schema-validation.db"
& $py -m alembic -c backend/alembic.ini upgrade head
& $py -m alembic -c backend/alembic.ini check
& $py -m pytest backend/tests -q -ra --tb=short
$env:OIP_UI_BROWSER = 'chrome'
& $py -m pytest ui_tests -q -ra --tb=short
& $py scripts/e2e.py --sqlite "$r\sqlite-guard"
```

MySQL 验收在合成项目的 MySQL 8.4 上另建一次性空库和独立测试账号，仅授予该测试库的升级及读写权限。通过支持 TLS 的客户端完成首次认证，在受控进程内构造 `OIP_TEST_DATABASE_URL` 和同值 `DATABASE_URL`，随后重复以上 upgrade、check 和 backend/tests 命令。**测试会清空表。严禁使用业务库、搬迁库、恢复库或线上账号。** 本次提供了真实行情和模板，未提供额外参考指标目录。若两者未配置，记录集成用例的跳过原因。

### A、B 合成环境

仓库外准备一次性的 `synthetic-final.env`。项目名为全新 `oiprc-` 加随机串，设置 `OIP_TEST_PROJECT`、`OIP_PORT=8784`、`OIP_TEST_PORT=33484`、三个数据库密码、会话密钥、验收镜像、数据路径和 SHA。两个回测起点均为 2025-03-03，`OIP_ASOF=2025-12-09`、`OIP_WATCH_SECONDS=3`、`OIP_TIMEOUT=45`，两个 API 进程，认证上限 60。本轮 AI 使用独立的测试覆盖文件和本地假接口，`OIP_TEST_AI=1`、`OIP_TEST_OVERRIDE` 指向该文件，模型凭据随机生成。覆盖文件及假接口留在受限验收目录。没有假接口时清空所有 AI 配置，移除命令中的 fake.yml 覆盖，不能把该次结果算作 AI 验收。

```powershell
$env:OIP_DATA_DIR = "$r\synthetic"
& $py -m oip.data.synthetic --extended
$env:OIP_DATA_DIR = $null
$env:OIP_OFFICIAL_DIR = $null
$env:DATABASE_URL = $null
$env:OIP_ASOF = $null
$fcd = @('compose','-p',$fin,'--env-file',"$r\synthetic-final.env",'-f','deploy/docker-compose.yml','-f','deploy/acceptance.yml','-f',"$r\fake.yml")
docker @fcd config -q
docker @fcd build api
docker @fcd up -d --wait --wait-timeout 210
& $py scripts/e2e.py --compose-env "$r\synthetic-final.env"
& $py scripts/resilience.py --compose-env "$r\synthetic-final.env"
docker @fcd stop
```

`$fin` 与配置文件的项目名必须一致。e2e 推进到 12-10，resilience 强杀该项目的 worker、queue、evolve、daily，并短暂停止 MySQL，结束日期为 12-11。只在一次性合成环境运行。若重启已完成的项目，进程变量 `OIP_ASOF` 设为 2025-12-11，勿在原卷重跑空库测试。

### C 生产覆盖

本地测试把 nginx 的 80、443 改为回环地址的 8784、8785，颁发临时证书。`ports.yml`、`external-test.yml`、测试 CA 和测试账号均在仓库外。`$proj` 和 `$extp` 为各自的验收项目。两套服务分时运行。临时外部库与业务服务分开启动，禁止将测试覆盖用于正式连接。

```powershell
$prod = @('compose','-p',$proj,'--env-file',"$r\tls.env",'-f','deploy/docker-compose.yml','-f','deploy/production.yml','-f',"$r\ports.yml")
docker @prod up -d --wait --wait-timeout 180
docker @prod stop
```

### D 同一份只读快照与异卷恢复

先按[运维手册](operations.md)准备 `source/app.db`、`source/strategies` 和独立只读身份文件。新建密钥使用 `& $py scripts/backup_key.py "$r\keys\backup.key"`，预先准备好独立目录，保管人须另存一份密钥。`real.env` 使用单独的随机密码和只读行情目录。下列库、卷和备份目录均需全新。先升级，不能提前 seed。实际演练在恢复前另测错误密钥和篡改文件，失败后逐表和逐目录确认目标仍为空。

```powershell
$mig = @('compose','-p',"$proj-mig",'--env-file',"$r\real.env",'-f','deploy/docker-compose.yml')
$fresh = @('compose','-p',"$proj-restore",'--env-file',"$r\real.env",'-f','deploy/docker-compose.yml')
$sourceJob = @('run','--rm','--no-deps','-T','-v',"$($r)/source:/source:ro",'-e','OIP_SOURCE_URL=sqlite+aiosqlite:////source/app.db','-e','OIP_SOURCE_STRATEGY_DIR=/source/strategies','api','python')
docker @mig up -d --wait --wait-timeout 180 mysql
docker @mig run --rm --no-deps -T migrate python -m alembic -c backend/alembic.ini upgrade head
docker @mig run --rm --no-deps -T migrate python -m alembic -c backend/alembic.ini check
docker @mig @sourceJob scripts/migrate_sqlite_to_mysql.py
docker @mig @sourceJob scripts/verify_migration.py
docker @mig run --rm --no-deps -T -v "$($r)/keys/backup.key:/run/secrets/oip-backup.key:ro" -v "$($r)/backup:/backup" api python scripts/backup.py /backup
docker @mig stop mysql
docker @fresh up -d --wait --wait-timeout 180 mysql
docker @fresh run --rm --no-deps -T migrate python -m alembic -c backend/alembic.ini upgrade head
docker @fresh run --rm --no-deps -T migrate python -m alembic -c backend/alembic.ini check
$list = @(Get-ChildItem -LiteralPath "$r\backup" -File -Filter '*.zip.age')
if ($list.Length -ne 1) { throw 'Expected one encrypted backup' }
$archive = $list[0].Name
docker @fresh run --rm --no-deps -T -v "$($r)/keys/backup.key:/run/secrets/oip-backup.key:ro" -v "$($r)/backup:/backup:ro" api python scripts/restore.py "/backup/$archive"
docker @fresh @sourceJob scripts/verify_migration.py
docker @fresh up -d --wait --wait-timeout 240
docker @fresh stop
```

恢复核对先于网站试用。新用户注册、回测、服务更新会写入恢复库，试用后的库不再是原始快照。保留原卷和受控日志供复核。

### E 外部数据库

在临时独立实例上再验证同一配置凭据、错误证书及未加密拒绝。实际服务器使用[部署指南](deploy.md)中的外部数据库组合，不能启动此模拟实例。

```powershell
$ext = @('compose','-p',$extp,'--env-file',"$r\external-db.env",'-f','deploy/docker-compose.yml','-f','deploy/external-mysql.yml','-f',"$r\external-test.yml",'-f','deploy/production.yml','-f',"$r\ports.yml")
docker @ext up -d --wait --wait-timeout 180 external-db
docker @ext run --rm --no-deps -T migrate python -m alembic -c backend/alembic.ini current
docker @ext up -d --wait --wait-timeout 200
docker @ext stop
```
