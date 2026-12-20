# Windows 本地启动

用 64 位 Python 3.11+，本次验证为 3.12。以下 PowerShell 命令均从仓库根目录执行。无需激活虚拟环境。先确认没有指向现有数据库和行情目录的同名系统环境变量，环境变量优先于根目录 .env。请用空目录生成样例。

## 安装、建库和初始化

```powershell
py -3.12 -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -e "./backend[test]"
if (!(Test-Path .env)) {
  $key = & $python -c "import secrets; print(secrets.token_hex(32))"
  (Get-Content .env.example).Replace('OIP_SECRET_KEY=', "OIP_SECRET_KEY=$key") | Set-Content .env -Encoding ascii
}
& $python -m oip.data.synthetic
& $python -m alembic -c backend/alembic.ini upgrade head
& $python scripts/seed_official.py
& $python -m uvicorn oip.app:app --host 127.0.0.1 --port 8000
```

在另一个根目录终端启动计算进程。

```powershell
.\.venv\Scripts\python.exe -m oip.worker
```

访问 [本地策略广场](http://127.0.0.1:8000/#Explore)。注册一个用户名（2 至 32 个英文字母、数字或下划线）和至少 8 位的密码。每个账号只保留最近一次登录的会话，24 小时失效。Alex 只用于本机原型演示。正式账号通过同源 Cookie 登录，写请求还需 X-OIP 头，不要开启跨域通配访问。

打开 Momentum rotation → 复制为私有策略 → 运行回测。保留默认日期和 count=1，点选 2025-03-13 查看持仓、卖出和买入。再将 count 改为 2 并运行，刷新页面检查新结果。可先只开 API，提交后关闭页面，再开 worker，回到 My Pilot 查结果。停掉 worker 不影响排队，运行中被中断的任务会在截止时间加 10 秒后由下一次轮询标记失败。每位用户最多一个任务运行，每个 worker 同时计算一个任务，超时秒数由 OIP_TIMEOUT 控制。

## 复核和测试

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python -m oip.cli backtest --strategy ./runtime/rotation --start 2025-03-03 --end 2025-03-28
& $python -m pytest backend/tests -q
```

CLI 的最后一行是 JSON，包含产物目录、数据来源、逐日净值、指标和成交。可用 `--params` 传入 JSON 对象覆盖默认参数。前端展示当前用户在该版本的最近一次运行，服务端可凭任务 ID 查询旧结果。合成脚本只写入独立样例目录。接入真实数据时单独修改 OIP_DATA_DIR、OIP_COLUMNS 和 OIP_BENCHMARK，详见[策略接口](strategy-interface.md)。

## MySQL 与容器

本地切库只需将 DATABASE_URL 改为 `mysql+asyncmy://用户:经编码的密码@主机:3306/库名`，再执行相同迁移和 seed。测试默认使用独立临时 SQLite。MySQL 需要专用空测试库，设置 OIP_TEST_DATABASE_URL 后执行同一条 pytest 命令。测试会创建表、账号并领取排队任务，切勿指向业务库。

下面可在 Docker Desktop 用一次性本地 MySQL 验证。使用 socket 执行就绪检查，让 MySQL 在首次 TCP 连接前缓存 caching_sha2_password 认证。服务端请使用受信 TLS。

```powershell
$env:MYSQL_ROOT_PASSWORD = [guid]::NewGuid().ToString("N")
$env:MYSQL_PASSWORD = [guid]::NewGuid().ToString("N")
docker run --rm -d --name oip-test -e MYSQL_ROOT_PASSWORD -e MYSQL_PASSWORD -e MYSQL_USER=oip -e MYSQL_DATABASE=oip_test -p 127.0.0.1:33461:3306 mysql:8.4
# 等待 MySQL 完成初始化，下面的查询成功后再继续
docker exec oip-test sh -c 'MYSQL_PWD=$MYSQL_PASSWORD mysql -u oip -e "SELECT 1"'
$env:OIP_TEST_DATABASE_URL = "mysql+asyncmy://oip:$($env:MYSQL_PASSWORD)@127.0.0.1:33461/oip_test"
.\.venv\Scripts\python.exe -m pytest backend/tests -q
Remove-Item Env:OIP_TEST_DATABASE_URL
docker stop oip-test
```

Compose 使用容器内的 MySQL、独立持久卷和只读行情挂载。先完成根目录 .env 与合成数据初始化，在 .env 中另外保存独立生成的 MYSQL_ROOT_PASSWORD 和 MYSQL_PASSWORD（建议随机十六进制，首次初始化后保持一致）。根目录运行下列命令。

```powershell
$env:OIP_DATA_DIR = (Resolve-Path ./data/synthetic).Path
docker compose --env-file .env -f deploy/docker-compose.yml config -q
docker compose --env-file .env -f deploy/docker-compose.yml up --build
```

打开 [nginx 入口](http://127.0.0.1:8080/)。API 与 worker 等待迁移和 seed 成功后启动。容器内固定挂载 /market 和 /strategies，外部路径由环境指定。正式开放前需配置 HTTPS、OIP_COOKIE_SECURE=1、数据库 TLS、限流与备份，并隔离策略执行环境。当前只加载管理员审核的策略。不要把 .env、数据库、运行目录或组内文件纳入 Git。

## 升级与样本外验收

已有第一批数据库时先停止 API 和 worker，备份数据库和运行目录，执行下列命令后按上文重启。新迁移只追加列并为已知官方版本和副本补齐元数据。旧结果不会改写，请重新提交以计算新增指标。

```powershell
.\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini upgrade head
.\.venv\Scripts\python.exe scripts/seed_official.py
```

仅在 OIP_DATA_DIR 指向独立合成样例目录时，用以下命令扩展合成日历。日期延伸到 2027 年用于测试，不代表真实市场或未来表现。

```powershell
.\.venv\Scripts\python.exe -m oip.data.synthetic --extended
.\.venv\Scripts\python.exe -m oip.cli backtest --strategy ./runtime/rotation --start 2026-09-01 --end 2027-03-31
```

在 Studio 将两条示例的日期均设为 2026-09-01 至 2027-03-31，保留默认参数并运行。在详情页切换 1M、3M、6M、YTD、1Y、3Y 和全部，查看 2026-12-20 分界及两组指标。回到 Explore 点击夏普列切换排序。将私有副本结束日设为 2026-12-31，验证短样本单列。原 2025 年 3 月短样例全部早于定稿日，样本外显示为空是预期行为。
