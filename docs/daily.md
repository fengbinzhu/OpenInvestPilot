# 盘后回放、共享回测与模拟账户

按 [Windows 开发指南](dev-setup.md) 创建虚拟环境和本地配置。升级时先暂停 API、worker 和 watch，备份数据库与运行目录，重新安装依赖并迁移。盘后服务与 API 使用同一数据库、策略目录和配置。真实数据与内部资料只在受控环境中使用，登记为官方策略后访客就能看到名称、说明、结果和信号。

## 启动

以下 PowerShell 命令在仓库根目录运行。首次体验可使用独立的合成数据目录与空库，执行官方示例 seed。已有外部环境请跳过生成样例的两行。

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -e "./backend[test]"
& $python -m alembic -c backend/alembic.ini upgrade head
# 仅限独立的 synthetic 环境
& $python -m oip.data.synthetic
& $python scripts/seed_official.py
& $python -m oip.daily replay --from 2025-03-03 --to 2025-03-07
& $python -m oip.daily run --date 2025-03-07
& $python -m uvicorn oip.app:app --host 127.0.0.1 --port 8000
```

另开终端执行 `.\.venv\Scripts\python.exe -m oip.worker`。访问 [Explore](http://127.0.0.1:8000/#Explore)。访客查看官方共享历史，Studio 保留个人回测。内置示例默认隐藏。管理员可从工作室打开并取消隐藏。注册后可关注，或从美元模拟账户投入指定金额开始模拟投资。正式账户自数据截至日的下一交易日开始。尚无下一交易日时先等待行情。仅开启 OIP_REPLAY=1 的管理员可指定历史日期并创建回放账户，在 My Pilot 查看。账户固定使用所选版本的默认参数，后续版本更替不影响已绑定的账户。初次结算由 worker 在有有效交易日后领取。需要更早的回放起点时请使用独立数据库，不会把已发布的日期向后回拨。

## 外部环境与运维

| 变量 | 作用 |
| --- | --- |
| OIP_ASOF | 选填，限制可处理的日期上限，默认取基准文件最后一个交易日 |
| OIP_STANDARD_START | 官方及社区标准起点，默认 2020-01-01。管理员可在官方资料里用 standard_start 和 standard_end 单独覆盖，结束日不晚于有效交易日。变更区间后需重新执行 daily run |
| OIP_TIME_START | 可选的择时起点，空值沿用标准起点 |
| OIP_USD_CNY | 新建模拟账户使用的美元兑人民币固定汇率，默认 7，不影响已建立的账户 |
| OIP_DAILY_WORKERS | 同时计算的不同输入组合数，默认 2 |
| OIP_TIMEOUT | 单个引擎子进程的超时秒数，默认 900 |
| OIP_WATCH_SECONDS | watch 轮询间隔秒数，默认 60 |
| OIP_PROFILE_DIR | 仓库外受信资料目录，以单文件策略同名的 JSON 文件导入 |

外部环境按开发指南配置输入目录，并使用仓库外的数据库、策略根目录和缓存。资料文件允许字段为 `name`、`tags`、`summary`、`how_it_works`、`highlights`、`rebalance_frequency`、`rebalance_threshold`、`oos_start` 和 `profile_draft`。草稿使用 `profile_draft=true` 与 `oos_start=null`。管理员通过详情页编辑现有资料，运行 seed 不会重置已改名并录入说明的版本。

```powershell
$python = ".\.venv\Scripts\python.exe"
$env:OIP_OFFICIAL_DIR = & $python -c "import os, oip.config; print(os.environ['OIP_OFFICIAL_DIR'])"
& $python scripts/seed_official.py --source $env:OIP_OFFICIAL_DIR
& $python -m oip.daily replay --from 2025-07-01 --to 2025-12-31
& $python -m oip.daily run --date 2025-12-31
& $python -m oip.daily watch
```

watch 为前台进程，可单独开终端。Compose 用 daily 服务提供相同入口。首次启动 watch 时从最新可用日开始，已有进度时从上次有效日的下一交易日开始。回填历史应先用 replay。数据源建议整批原子发布，行情正在写入时不要同时运行手工回放。

给已注册的本地账号授予或撤销管理员角色，替换下方用户名。

```powershell
.\.venv\Scripts\python.exe -m oip.admin local_operator
.\.venv\Scripts\python.exe -m oip.admin local_operator --revoke
```

## 核对与恢复

- 每天检查基准与当天股票池日线，停牌保留零成交量。日期以基准为准，可利用成分股记录发现指数缺行。缺少当天全部行情且没有可比文件时，无法仅靠目录判断是否休市，应由上游提供交易日历或显式指定日期。缺行时 API 返回待更新日，已发布结果保留。补齐后重新执行原命令。重放测试只在临时合成副本中移除行。
- `daily_logs` 按日记录 check、official、accounts、signals、publish 的状态、耗时和错误。回放批量检查行情，检查耗时按日期均摊。输入相同的版本、资金和起始日共享一次运算。缓存基于版本、区间、费用及源文件身份，策略目录锁串行化发布。每天在独立事务内更新结果指针及有效日期，重复执行保留审计记录，成交与现金不累加。
- 单个策略计算失败不影响当日发布。它的共享结果和模拟账户停在上一次，账户会标出提示，`daily_logs` 写入一条 failed，注明版本、起始日和原因。下一交易日更新时自动重算到最新日，也可以手动对当天再执行一次 `run`。当日所有策略都失败时视为服务故障，不发布，等待重试。
- 回放可以一次运行到连续有效区间的末日。只发布截至各日的曲线、当日可见的持仓、订单与成交。信号取 AKQuant 0.4.31 的 orders_df，按创建时间和当日状态判断待成交量，后续更新不计作当日成交。目标权重按当日收盘后复权价估算，未发生交易的持仓标为持有。停牌、拒单、价格跳变等都可能使后续成交不同。仅供参考，不构成投资建议，平台不执行实盘交易。
- 多标的日内相同时间戳的引擎资金采样可能早于当日最后一笔成交。盘后结果以初始现金加减全部实际成交金额和费用，再加按收盘价计算的期末持仓市值来计算权益。滑点已经包含在成交价里。所有新回测采用相同的[结算方法](accounting.md)。保留原始引擎指标表和旧版个人回测，旧结果建议重跑。
- `GET /api/daily` 返回发布时间和待更新状态，`GET /api/strategies/{id}/shared` 用于官方与社区共享结果，`GET /api/papers/{id}` 仅服务账户持有人。结果接口可加 `?day=YYYY-MM-DD`。个人任务仍需按所有权访问。详情见 [OpenAPI](../backend/oip/api/openapi.yaml)。
- 运行 `python -m pytest backend/tests -q`。默认使用临时 SQLite，MySQL 使用专用空测试库。显式导出 OIP_DATA_DIR 和 OIP_OFFICIAL_DIR 后启用外部核对，参考表可通过 OIP_REFERENCE_DIR 指定。只比较本机数据，避免将失败日志或真实结果上传到 CI。
