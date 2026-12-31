# aqtrader 策略接口

[开发指南](dev-setup.md) · [每日结算](daily.md) · [记账与价格](accounting.md)

## 文件和版本

以 [单标的趋势](../backend/examples/trend/strategy.py) 和 [轮动](../backend/examples/rotation/strategy.py) 为起点。二者为公开教学模板，使用独立逻辑，正式目录不登记它们。保存时生成不可变的策略版本。平台支持固定标的列表和随交易日变化的市场股票池。

| 内容 | 规则 |
| --- | --- |
| `strategy.py` | 一个文件恰好一个继承 `aqtrader.Strategy` 的类。类名可自定，使用 UTF-8 |
| `version.json` | 名称、`market`、固定标的 `pool` 或动态池 `universe`、参数和整数范围。标的代码按交易所前缀和六位数字校验 |
| `params.json` | 可选的已声明参数默认值。提交参数的键必须与范围一一对应 |
| `profile.json` | 可选的展示资料、标签、标准区间、样本外起点和草稿状态。没有样本外起点时保持空值 |
| 数据库版本 | `engine`、`market`、`pool`、`universe`、`rebalance_frequency`、`benchmark`、摘要和权限。市场只有 `AShare` 和 `AShareETF` |

固定池优先。使用动态池时按市场配置检查池名。版本创建时通过引擎解析基准，计算完成再核对实际基准。比较不同策略时，对齐共同交易日，并保留各自的基准曲线和指标。没有全站统一基准开关。

## 日线回调

至少实现下列一种签名。策略只应使用回调当时可见的历史。配置回看长度时，类字段 `history_depth` 应覆盖实际需求。

| 方法 | 用途 |
| --- | --- |
| `on_bar(self, bar)` | 单标的逐条行情 |
| `on_bars(self, bars, dt, timestamp)` | 同一交易时点的多标的行情 |
| `on_cross_section(self, dt, timestamp)` | 每日截面 |
| `on_rebalance(self, dt)` | 根据类上声明的 `rebalance` 调度 |

交易日由各市场从小到大排序。运行时给调度器补充截止日的下一交易日，仅用于判断周、月、季末。历史数据和当日收盘后的待成交订单都截到截止日。费用、滑点和成交方式由市场配置确定。真实行情不接受手动滑点覆盖。

## Studio 的编辑边界

- 解析整份文件，限制导入模块、类体、方法、可调用成员、反射、私有属性和数值库调用。不得访问文件、系统命令、网络、动态执行器或引擎内部对象。语法错误定位到原文件行号。
- `factors`、`required_fields` 只能直接在类体里用字面量元组声明。`FactorSpec` 只支持直接写在元组中的关键字形式，`expr` 必须是单个字符串字面量。禁止文件路径、拼接构造、转发或替换声明。名称和数值配置另行校验。
- 先独立解析表达式的 AST，仅允许登记的字段、白名单函数、有限数字、比较和算术。禁止属性、下标、匿名函数、推导式、字符串常量和未知名称。字段读取也必须是当前市场中登记的静态字面量。具体规则见 [expressions.py](../backend/oip/expressions.py)。
- 支持公开的 `combine_rank`、`combine_zscore` 和 `combine_weighted` 等组合方法。引擎加载后再次检查声明。API 校验期间不导入用户策略。
- 禁止访问运行帧、代码对象和回溯，禁止 DataFrame.query 和间接调用受限方法。
- 计算子进程先限制文件访问，加载可信引擎后、导入策略前启用全线程 seccomp 系统调用白名单。禁止创建或连接套接字、发送进程信号、跟踪进程、创建新进程或执行新程序。隔离安装失败时拒绝执行。静态检查、子进程、超时、内存上限、seccomp 和 Linux Landlock 都有边界。正式开放前还须在禁网容器中隔离每次计算，验证同机不同用户间的读写限制。

## 行情与别名

`OIP_DATA_DIR` 指向两个市场的父目录。计算使用各市场的 `data/cache` 及 `data/raw/trade_calendar.csv`。展示名称只读取 `AShare/data/raw/stock_basic.csv` 和 `AShareETF/data/raw/etf_basic.csv` 的 `symbol`、`name` 两列。名称变化不触发重算，旧结果也能补齐名称。从清单的字段分组确定默认别名。周线字段加 `wk_`，集合中有歧义的裸名不按遍历先后选择。

| 别名 | 解析规则 |
| --- | --- |
| `auction_open_amount` | `dailyK_adjusted/auction/open_amount` |
| `auction_close_amount` | `dailyK_adjusted/auction/close_amount` |
| `net_inflow_amount` | A 股采用 `dailyK_adjusted/moneyflow/net_inflow_amount`，ETF 采用 `dailyK_adjusted/fund/net_inflow_amount` |

A 股原始别名模块恢复后，仅在组装时指定可信文件 `OIP_FIELD_ALIASES` 或 `--aliases`，重新生成并核对引擎。运行服务无需接触原始配置代码。

## 输出与保密

每次通过 `aqtrader.backtest()` 产生 `metrics`、`curve`、`trades`、`positions` 和 `snapshot`。每日任务另有 `ledger`，含现金及 `signal`。快照记录引擎哈希、策略文件哈希、版本摘要、双市场数据日期和数据标识。行情变化时重试。打印和下载基于授权结果。锁定策略不返回代码、参数、版本备注或可还原源码的差异给未授权访问者，禁止用于 AI 对话和自我进化。管理员只能在工作台查看原件，编辑需建立同样锁定的副本。

`scripts/verify_library.py --standard` 用受控服务器上的参考文件核对最终权益、单位净值和基准。省略选项会增加逐日截断复核。只输出检查结论、耗时和资源统计。请把报告留在仓库外。

遇到证券列表更新时，可按[开发环境说明](dev-setup.md)额外执行 `--reference-symbols` 对照。标准和截断回测使用同一份证券列表，不能用单次对照掩盖完整行情下的差异。

## 入门模板

单标的趋势模板在信号成立时以约 95% 仓位持有，信号关闭时持有现金。轮动模板把约 95% 的资金平分给入选标的，未选中时保留现金。AI 最小示例也按权重下单。实际仓位会受整手取整、成交价与交易费用影响。
