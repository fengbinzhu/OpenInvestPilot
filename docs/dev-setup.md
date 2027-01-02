# Linux 开发环境

## 前提

- 使用 Linux x86_64、CPython 3.13、glibc 2.34 或更高版本，libseccomp.so.2，以及支持 Landlock 和 seccomp 线程同步的内核。现有原生扩展对应 CPython 3.13。Windows 本机无法直接执行回测，可用 SSH 连接服务器，再用本机浏览器访问转发端口。
- 两个市场的缓存、日历和证券名称表，原始引擎、配置与官方库来自受控目录。不要把它们复制进公开仓库。不要修改共享 Python 环境。以下目录示例沿用服务器上的 `/pan1/web`。
- 预计使用 NumPy 2.5.5 和 pandas 3.1.2，另需 Plotly。依赖由 [pyproject.toml](../backend/pyproject.toml) 管理。无需在共享环境安装 aqfactor 或重新编译 Rust。

## 独立环境

以下为首次准备命令。已有对应虚拟环境时直接激活。将非敏感路径设置保存到仓库外，在各服务终端使用相同值。密钥由进程启动环境单独注入，不写入仓库。

```bash
umask 077
export W=/pan1/web
export TMPDIR="$W/tmp" PIP_CACHE_DIR="$W/cache/pip"
export XDG_CACHE_HOME="$W/cache" PLAYWRIGHT_BROWSERS_PATH="$W/cache/playwright"
export PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=0
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 RAYON_NUM_THREADS=2
mkdir -p "$TMPDIR" "$PIP_CACHE_DIR" "$PLAYWRIGHT_BROWSERS_PATH" "$W/runtime" "$W/logs" "$W/backups"
cd "$W/OpenInvestPilot"
/pan1/miniconda3/envs/AQ/bin/python -m venv "$W/venv"
source "$W/venv/bin/activate"
python -m pip install -e './backend[test,ui]'
python -m pip check
python -m playwright install chromium
```

## 组装和登记

```bash
export OIP_DATA_DIR=/pan1 OIP_LIBRARY_ROOT=/pan1
export OIP_STRATEGY_DIR="$W/runtime/projects" OIP_CACHE_DIR="$W/cache/oip" OIP_LOG_DIR="$W/logs"
export DATABASE_URL="sqlite+aiosqlite:///$W/runtime/development.db"
export OIP_ENV=development OIP_COOKIE_SECURE=0 OIP_PUBLISH_TIME=19:30
OIP_ENGINE_DIR=$(python scripts/assemble_engine.py --source /pan1 --dest "$W/engine")
export OIP_ENGINE_DIR
export OIP_ENGINE_HASH="${OIP_ENGINE_DIR##*/}"
python scripts/seed_official.py --check
python -m alembic -c backend/alembic.ini upgrade head
python scripts/seed_official.py
python -m oip.daily run
```

组装仅复制所需的 Python 包和两个共享库，并从可信配置提取执行规则。内容清单记录输入和输出的 SHA256。相同输入复用同一目录，变更后保留旧目录。切换引擎前暂停任务并核对全部策略，所有进程重启后再接收请求。`OIP_FIELD_ALIASES` 可在组装时指定补齐的 A 股别名模块。未配置或损坏的引擎会导致明确错误。

登记程序检查两个 `strategy/library` 目录。完整的 18 条 A 股和 10 条 ETF 是一次登记的前提。相同内容不新增版本，源码变更生成新版本，旧项目撤下但历史仍存。正式目录不得用合成示例代替。

## 启动与停止

API 启动器需要独立的 `OIP_SECRET_KEY`，长度至少 32 个字符，禁止打印。只用于本机调试时可在启动进程内部用安全随机数生成，进程重启后旧会话失效。生产凭据和密钥管理见[部署说明](deploy.md)。没有模型服务时将三个 AI 配置全部留空。各服务使用独立终端，按 Ctrl+C 停止。

```bash
python -m uvicorn oip.app:app --host 127.0.0.1 --port 8000 --no-access-log
python -m oip.worker
python -m oip.daily watch
```

浏览器打开 [Explore](http://127.0.0.1:8000/#Explore)。邮箱与第三方登录按[登录说明](sign-in.md)单独配置。需要投递邮件时再启动 `python -m oip.mail`。

## 检查

```bash
python -m pytest backend/tests -q
ruff check backend scripts ui_tests
ruff format --check backend scripts ui_tests
python -m pytest ui_tests -q
python scripts/accounting_synthetic.py
python scripts/e2e.py --sqlite "$W/runtime/isolated-e2e"
python scripts/e2e.py --sqlite "$W/runtime/mock-e2e" --mock-ai
python scripts/verify_library.py --standard
python scripts/verify_library.py
# 参考文件早于新证券上市时，再运行同一套对照，另存两份检查结果
python scripts/verify_library.py --standard --reference-symbols
python scripts/verify_library.py --reference-symbols
```

默认审计使用当前证券列表。若行情库在参考期后追加证券，即使新列在历史期内全为空，截面排序也可能变化。`--reference-symbols` 仅对审计生效。它在工作区临时目录生成两份元数据文件，把参考日后才首次出现有效收盘价的连续尾列从证券列表中排除。全部截止日共用这一列表，保留原顺序。报价、交易日历和证券名称仍从原文件只读获取。结束时报告两市各自排除的列数，并清理临时目录。

这项对照不能还原被修订的历史报价，也不能代替原始行情快照。两次都保留原有误差标准，任一项不一致均返回非零状态。若两次结论不同，分别报告，并核对参考文件生成时的行情版本。网站回测、当日发布和模拟账户始终使用所配置的完整行情。

端到端目录每次选一个不存在的路径。`--mock-ai` 在回环地址启动临时流式模拟服务，用公开示例验证对话、全部进化轮次和通知。它只适用于合成 SQLite 验收，不读取外部模型凭据。后端和浏览器测试默认创建一次性数据库与合成行情。`OIP_TEST_DATABASE_URL` 只能指向专用、可清空的测试库，禁止用于业务库。真实行情测试须同时提供 `OIP_ENGINE_DIR`、`OIP_DATA_DIR`、`OIP_LIBRARY_ROOT`。其余计算测试也要使用组装好的原生引擎。没有行情时，只有显式生成并带 `SYNTHETIC` 标志的开发目录才使用合成数据。生产模式拒绝此入口。

测试工具可独立执行 `python -m oip.data.synthetic`、`python scripts/seed_official.py --fixtures`，但必须先把 `OIP_DATA_DIR` 切换到工作区下全新的合成专用目录，并切换数据库与策略目录。不要将生成器指向真实行情根目录。字体更新按[字体构建说明](../web/fonts/README.md)校验来源包。

在 14 GiB、无交换空间的服务器上，计算最多同时两项。交易日上海时间 18:20 至 19:25 给行情更新留出资源，暂停全量回测和全量回归。
