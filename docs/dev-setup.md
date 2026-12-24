# Windows 本地启动

标准回测、盘后回放、管理员设置和模拟账户见[盘后流程](daily.md)。首次 seed 后先完成一次盘后更新，访客才能看到共享结果。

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
& $python -m oip.daily run
& $python -m uvicorn oip.app:app --host 127.0.0.1 --port 8000
```

在另一个根目录终端启动计算进程。

```powershell
.\.venv\Scripts\python.exe -m oip.worker
```

访问 [本地策略广场](http://127.0.0.1:8000/#Explore)。注册一个用户名（2 至 32 个英文字母、数字或下划线）和至少 8 位的密码。同一账号可以在多台设备上同时登录。每次登录创建独立会话，24 小时失效，退出仅注销当前会话。账号通过同源 Cookie 登录，写请求还需 X-OIP 头，不要开启跨域通配访问。

内置示例默认隐藏，空库的 Explore 初始没有公开条目。可在工作室直接生成占位策略。若要用公开样例验证编辑与排名，先在独立合成库注册 local_operator，执行 `.\.venv\Scripts\python.exe -m oip.admin local_operator`，刷新工作室，打开内置示例的官方资料，取消隐藏并勾选公开代码。返回 Explore。请只对仓库自带的示例做此操作。

打开 Momentum rotation → 复制为私有策略 → 运行回测。保留默认日期和 count=1，点选 2025-03-04 查看持仓和成交。再将 count 改为 2 并运行，刷新页面检查新结果。可先只开 API，提交后关闭页面，再开 worker，回到 My Pilot 查结果。停掉 worker 不影响排队，运行中被中断的任务会在截止时间加 10 秒后由下一次轮询标记失败。每位用户最多一个任务运行，每个 worker 同时计算一个任务，超时秒数由 OIP_TIMEOUT 控制，默认 900 秒。

## 第三批升级与隔离

升级已有库时，暂停 API、worker 和 daily，备份数据库与运行目录，再执行上文的迁移、seed 和盘后更新。请保留自带模板，外部策略使用单独的 seed 命令。迁移会将既有模拟账户标记为回放账户，既有私有副本默认不披露源码。正式账户等待下一交易日，回放开关和模拟规则见[盘后流程](daily.md)。验收生成和社区时在 Studio 选择模板、填写约束或编辑自己的代码，保存后对比来源，预览并发布指定版本。执行 daily run 后再看共享结果。生成器参数和代码规则见[策略接口](strategy-interface.md)。

API 只做静态检查。个人任务、CLI 与盘后计算都由 worker 子进程执行回测，使用超时、固定哈希种子和筛选过的环境变量。Windows 使用 Job Object，限制单个进程与提交内存，OIP_CHILD_MEMORY_MB 默认 4096。外部生成器属于管理员配置的可信命令，单独超时。子进程仍能访问本机网络和当前系统用户有权限访问的文件。不要让不可信用户接触本机环境。

Compose 默认启用禁网计算容器。数据库队列和盘后服务通过单任务交接卷提交回测。运行和验收命令见[部署指南](deploy.md)和[验收记录](acceptance.md)。不要向计算容器暴露 Docker 套接字、数据库连接、其他策略目录或会话密钥。

## 复核和测试

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python -m oip.cli backtest --strategy ./backend/examples/rotation --start 2025-03-03 --end 2025-03-28
& $python -m pytest backend/tests -q
```

CLI 的最后一行是 JSON，包含产物目录、数据来源、逐日净值、指标和成交。可用 `--params` 传入 JSON 对象覆盖默认参数。前端展示当前用户在该版本的最近一次运行，服务端可凭任务 ID 查询旧结果。合成脚本只写入独立样例目录。接入外部数据时按下文分别配置输入和输出目录，详见[策略接口](strategy-interface.md)。

## 外部策略与行情

先停掉使用旧配置的 API 和 worker。外部输入保持只读，另选仓库外的可写目录保存数据库、缓存、策略副本和运行结果。将下列示例路径替换为实际路径，写入本地 .env 或设置到所有进程环境。不要对外部行情目录执行合成脚本。

```dotenv
DATABASE_URL=sqlite+aiosqlite:///D:/oip-local/app.db
OIP_DATA_DIR=D:/market-input/data
OIP_OFFICIAL_DIR=D:/market-input/src/strategy
OIP_STRATEGY_DIR=D:/oip-local/strategies
OIP_CACHE_DIR=D:/oip-local/cache
OIP_BENCHMARK=sh.000300
OIP_TIMEOUT=900
```

保持随机 OIP_SECRET_KEY。安装器只接受 OIP_OFFICIAL_DIR 指定的受信目录。支持 time、cross 子目录中的单文件、根目录的单文件或分目录的 strategy.py，默认策略从上一级的 strategy_*.py 登记。先审查目录中的代码。可用下列命令读取 .env 中的路径并安装。

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python -m alembic -c backend/alembic.ini upgrade head
$env:OIP_OFFICIAL_DIR = & $python -c "import oip.config, os; print(os.environ['OIP_OFFICIAL_DIR'])"
& $python scripts/seed_official.py --source $env:OIP_OFFICIAL_DIR
```

按上文启动两个进程。未声明参数的策略在 Studio 只能改日期。页面展示六位代码及名单提供的名称。外部策略一旦登记为官方策略，同一服务的访客即可看到名称和说明，只应在本地或受控环境中登记。不要上传内部文件、日志或结果。

### 可选复现测试

pytest 使用进程环境显式选择外部输入，未设置时只运行合成测试。将 OIP_DATA_DIR、OIP_OFFICIAL_DIR 导出到当前 PowerShell，准备两类默认策略各一份。按数据提供方说明在仓库外的临时脚本副本上运行，使用相同的日期、缺失行情过滤、哈希种子和引擎配置，将两份原始 metrics_df 含索引导出到外部参考目录。

```powershell
$env:PYTHONHASHSEED = '0'
$env:OIP_DATA_DIR = 'D:/market-input/data'
$env:OIP_OFFICIAL_DIR = 'D:/market-input/src/strategy'
$env:OIP_REFERENCE_DIR = 'D:/oip-local/reference'
.\.venv\Scripts\python.exe -m pytest backend/tests -q
.\.venv\Scripts\ruff.exe check backend scripts
```

参考文件名为 time.csv 和 cross.csv。择时从 2024-01-01 起，截面从 2020-01-01 起，均至 2025-12-31。未设置 OIP_REFERENCE_DIR 时只验证运行和导出。设置后按完整表核对，数值绝对、相对容差均为 1e-10。冷启动请指定新的空缓存目录，热启动使用同一目录重复运行，其余参数保持一致。

## MySQL 与容器

本地切库只需将 DATABASE_URL 改为 `mysql+asyncmy://用户:经编码的密码@主机:3306/库名`，再执行相同迁移和 seed。测试默认使用独立临时 SQLite，每个测试文件开始前恢复到初始数据，文件的执行顺序不影响结果。MySQL 需要专用空测试库，设置 OIP_TEST_DATABASE_URL 后执行同一条 pytest 命令。测试会创建表、账号并领取排队任务，切勿指向业务库。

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

Compose 使用容器内的 MySQL、独立持久卷和只读行情挂载。先完成根目录 .env 与合成数据初始化，将 OIP_DATA_DIR 设为合成目录的绝对路径，在 .env 中另外保存独立生成的 MYSQL_ROOT_PASSWORD 和 MYSQL_PASSWORD（建议随机十六进制，首次初始化后保持一致）。根目录运行下列命令。

```powershell
$env:OIP_DATA_DIR = (Resolve-Path ./data/synthetic).Path
docker compose --env-file .env -f deploy/docker-compose.yml config -q
$env:OIP_SHA = git -c safe.directory=* rev-parse HEAD
docker compose --env-file .env -f deploy/docker-compose.yml build api
docker compose --env-file .env -f deploy/docker-compose.yml up -d --wait
```

打开 [nginx 入口](http://127.0.0.1:8080/)。API、queue 和 daily 等待迁移和 seed 完成，worker 独立启动。容器内挂载只读 /market、策略卷 /strategies 和 worker 缓存卷 /cache，外部路径由环境指定。正式开放前需配置 HTTPS、OIP_COOKIE_SECURE=1、数据库 TLS、限流与备份，并隔离策略执行环境。本地版本允许提交 Python 编辑，禁止直接对公网开放。不要把 .env、数据库、运行目录或组内文件纳入 Git。

## 升级与样本外验收

已有第一批数据库时先停止 API 和 worker，备份数据库和运行目录，执行下列命令后按上文重启。迁移将原会话转入 sessions，补充版本号和编辑区间字段。重新 seed 为官方示例安装原生新版本，旧结果保留。旧接口私有副本不自动转换，请从原生版本重新复制后运行。

```powershell
.\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini upgrade head
.\.venv\Scripts\python.exe scripts/seed_official.py
```

仅在 OIP_DATA_DIR 指向独立合成样例目录时，用以下命令扩展合成日历。日期延伸到 2027 年用于测试，不代表真实市场或未来表现。

```powershell
.\.venv\Scripts\python.exe -m oip.data.synthetic --extended
.\.venv\Scripts\python.exe -m oip.cli backtest --strategy ./backend/examples/rotation --start 2026-09-01 --end 2027-03-31
```

先在管理员资料中取消示例隐藏，将两条示例的标准区间均设为 2026-09-01 至 2027-03-31，运行 `python -m oip.daily run`。在详情页切换 1M、3M、6M、YTD、1Y、3Y 和全部，查看 2026-12-20 分界及两组指标。回到 Explore 点击夏普列切换排序。在工作室将私有副本结束日设为 2026-12-31，验证短样本单列。原 2025 年 3 月短样例全部早于定稿日，样本外显示为空是预期行为。

## 可选的前端回归测试

在仓库根目录用独立环境安装 Playwright。只运行后端测试时仍用 `python -m pytest backend/tests -q`，无需安装浏览器依赖。

```powershell
py -3.12 -m venv .venv-ui
$python = ".\.venv-ui\Scripts\python.exe"
$env:PYTHONPATH = (Resolve-Path .\backend).Path
& $python -m pip install -e "./backend[ui]"
& $python -m playwright install chromium
& $python -m pytest ui_tests -q
```

Windows 已安装 Edge 时，可跳过安装 Chromium，在同一窗口先执行 `$env:OIP_UI_BROWSER = 'msedge'`。连续验证三次可执行

```powershell
1..3 | ForEach-Object {
  & $python -m pytest ui_tests -q
  if ($LASTEXITCODE) { throw "第 $_ 次浏览器回归失败" }
}
```

每次运行在 pytest 临时目录内生成合成行情，迁移空 SQLite 库，导入两条示例并开放其源码。测试使用随机回环端口，自行启停 API、worker 和无头浏览器。跳过项目 .env，阻止非本机页面请求，不调用外部模型或第三方登录。页面未捕获的 JavaScript 异常会令测试失败。
