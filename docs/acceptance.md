# V1 验收与复测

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

## PowerShell 复测

在仓库根目录开启干净的 PowerShell 7，会创建独立测试卷和临时目录。安装 Python 3.12 和 Docker Desktop 并启动 Linux 容器。首次运行先执行 `py -3.12 -m venv .venv`。确保 8784、8785、33484 可用。仅在一次性合成项目运行 resilience，脚本会强杀该项目的 worker、queue 和 daily 并暂停 MySQL。默认测试跳过外部模板与行情。若需外部测试，另在受控环境将 OIP_DATA_DIR、OIP_OFFICIAL_DIR 导出到进程环境并使用全新测试库。

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -e "./backend[test]"
$env:OIP_DATA_DIR = $null
$env:OIP_TEST_DATABASE_URL = $null
$env:OIP_REFERENCE_DIR = $null
$env:OIP_OFFICIAL_DIR = $null
$env:OIP_ASOF = $null
& $py -m ruff check backend scripts
& $py -m pytest backend/tests -q
$dir = Join-Path $env:TEMP ("oip-synthetic-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $dir | Out-Null
& $py scripts/e2e.py --sqlite "$dir/sqlite"
$env:DATABASE_URL = "sqlite+aiosqlite:///" + $dir.Replace('\','/') + "/sqlite/app.db"
& $py -m alembic -c backend/alembic.ini check
$env:OIP_DATA_DIR = "$dir/synthetic"
& $py -m oip.data.synthetic
$project = "oiprc-" + [guid]::NewGuid().ToString("N").Substring(0,8)
$pw = [guid]::NewGuid().ToString("N")
$file = "$dir/compose.env"
@(
  "MYSQL_PASSWORD=$pw"
  "MYSQL_ROOT_PASSWORD=$([guid]::NewGuid().ToString('N'))"
  "OIP_SECRET_KEY=$([guid]::NewGuid().ToString('N'))"
  "OIP_DATA_DIR=$($env:OIP_DATA_DIR.Replace('\','/'))"
  "OIP_SHA=$(git -c safe.directory=* rev-parse HEAD)"
  "OIP_TIME_START=2025-03-03"
  "OIP_STANDARD_START=2025-03-03"
  "OIP_ASOF=2025-03-11"
  "OIP_WATCH_SECONDS=3"
  "OIP_TIMEOUT=30"
  "OIP_PORT=8784"
  "OIP_TEST_PORT=33484"
  "OIP_TEST_PROJECT=$project"
) | Set-Content $file -Encoding ascii
$dc = @("compose","-p",$project,"--env-file",$file,"-f","deploy/docker-compose.yml","-f","deploy/acceptance.yml")
$env:BUILDX_GIT_INFO="false"
docker @dc config -q
docker @dc build api
docker @dc up -d --wait
docker @dc ps -a
& $py scripts/e2e.py --compose-env $file
& $py scripts/resilience.py --compose-env $file
docker @dc exec -T mysql sh -c 'MYSQL_PWD=$MYSQL_ROOT_PASSWORD mysql -uroot -e "CREATE DATABASE pytest_rc; GRANT ALL ON pytest_rc.* TO oip;"'
$env:OIP_TEST_DATABASE_URL = "mysql+asyncmy://oip:" + $pw + "@127.0.0.1:33484/pytest_rc"
$env:DATABASE_URL = $env:OIP_TEST_DATABASE_URL
& $py -m alembic -c backend/alembic.ini upgrade head
& $py -m alembic -c backend/alembic.ini check
& $py -m pytest backend/tests -q
docker @dc ps -a
```

端到端测试从 2025-03-11 开始，下一交易日为 03-12，故障演练推进到 03-13。脚本通过子进程变量推进日期，长期复用环境时需将测试 env 的 OIP_ASOF 同步到最后一天。测试过程中请勿修改配置或在默认业务项目运行。若任一命令失败请先停下核查，禁止对已有目标库重试写入。

## 同一终端演练迁移及异卷恢复

```powershell
$mig = @("compose","-p","$project-mig","--env-file",$file,"-f","deploy/docker-compose.yml")
$fresh = @("compose","-p","$project-restore","--env-file",$file,"-f","deploy/docker-compose.yml")
$job = @("run","--rm","--no-deps","-T","-v","${dir}/sqlite:/source:ro","-e","OIP_SOURCE_URL=sqlite+aiosqlite:////source/app.db","-e","OIP_SOURCE_STRATEGY_DIR=/source/strategies","api","python")
New-Item -ItemType Directory "$dir/backup" | Out-Null
docker @mig up -d --wait mysql
docker @fresh up -d --wait mysql
docker @mig @job -m alembic -c backend/alembic.ini upgrade head
docker @fresh @job -m alembic -c backend/alembic.ini upgrade head
docker @mig @job scripts/migrate_sqlite_to_mysql.py
docker @mig @job scripts/verify_migration.py
docker @mig run --rm --no-deps -T -v "${dir}/backup:/backup" api python scripts/backup.py /backup
$zip = (Get-ChildItem "$dir/backup" -Filter "*.zip" | Select-Object -First 1).Name
docker @fresh run --rm --no-deps -T -v "${dir}/backup:/backup:ro" api python scripts/restore.py "/backup/$zip"
docker @fresh @job scripts/verify_migration.py
docker @mig down
docker @fresh down
docker @dc down
```

down 保留命名卷。记录项目名和临时目录，确认无需取证后再由维护者清理相应测试资源。
