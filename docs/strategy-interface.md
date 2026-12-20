# 原生策略和数据接口

## 原生策略

平台固定使用 AKQuant 0.4.31。可直接参考公开的[择时](../backend/examples/trend/strategy.py)和[截面](../backend/examples/rotation/strategy.py)示例。

- 策略文件直接继承 `akquant.Strategy`，在 `on_start` 中订阅。择时实现 `on_bar(self, bar)`，截面实现 `on_cross_section(self, trading_date, timestamp)`。通过 AKQuant 的历史行情和下单方法操作，平台不接收目标手数字典。
- `validate_strategy(path)` 静态检查继承、回调签名、股票池、参数和成对的独立注释行 `### EDIT START` 与 `### EDIT END`。每段记录起止行号，从 1 开始，含正文两端，不含标记。校验不执行代码。本批不开放代码编辑。仅加载管理员审查过的本地文件，子进程超时不能隔离恶意 Python。
- 适配层传给 `aq.run_backtest` 的是按标的组织的 DataFrame、原始策略文件路径 `strategy_source` 和 `context`。择时单标的在引擎中订阅 `target_symbol`，输出统一还原市场代码。空池择时使用基准。截面在每个交易日运行，`all_symbols` 为可订阅标的，`date2symbols[trading_date]` 只返回当日或此前最近的有效名单，首次名单前为空。股票池变更日即生效。
- 目录中的 `version.json` 声明名称、类型、股票池、默认参数和整数闭区间。参数放入 `context["params"]`，原生策略从 `self.params` 读取。原始单文件没有参数声明时参数固定为空对象，可按日期回测。可选的 `params.json` 用于兼容已有版本。示例格式如下。

```json
{"name":"Moving average","kind":"time","pool":["sz.000001"],"params":{"window":4},"limits":{"window":[2,15]}}
```

登记和复制仅安装策略输入、描述和来源，不复制运行结果。新安装路径为 `OIP_STRATEGY_DIR/<strategy_id>/v<revision>/`，输入变动后重新登记生成新版本。列表和详情返回当前版本，旧任务保留原版本引用。请勿直接编辑已安装的文件。

## 只读数据目录

以下路径相对 `OIP_DATA_DIR`。使用按交易日升序的 UTF-8 CSV，日期格式为 YYYY-MM-DD，股票代码包含交易所前缀。合成目录有 SYNTHETIC 标记，文件后缀统一为 `.synthetic.csv`。外部数据缺失不会切换到合成样例。

| 文件 | 内容 |
| --- | --- |
| `CN/sh.600000.csv` 或 `CN/sz.000001.csv` | date,open,high,low,close,volume,amount,turn |
| `CN_index/sh.000300.csv` | 同类日线，默认基准与交易日历，由 OIP_BENCHMARK 选择 |
| `index_rebalance_dates/CSI300/YYYY-MM-DD.csv` | updateDate,code,code_name |

固定池仅打开所列股票文件。空池截面按所有名单并集准备订阅，不遍历 CN 目录，选股按当日名单。无文件代码从池中过滤，写入 snapshot.missing_symbols。窗口内无数据的代码单独记为 empty_symbols。上市前和退市后不补行情。停牌时保留价格历史，成交量为空、为零或换手率为空的个股可成交量置零。amount 可以为空。OHLC 无效时返回文件名和行号。可用 `OIP_COLUMNS` 指定列名映射，例如 `{"date":"交易日","close":"收盘"}`。

仅解析请求区间和引擎所需的最多 252 条前置历史，预热数据不进入区间收益。Feather 缓存位于仓库和行情目录之外，路径、修改时间、文件大小、日期窗口、预热长度或字段映射变化后重建。快照摘要基于文件身份和名单，不是数据备份。复核请保留同一输入，使用相同 Python、依赖版本和 `PYTHONHASHSEED=0`。CLI 和 worker 子进程已固定哈希种子，避免并列排序受集合遍历顺序影响。

## 运行和输出

初始资金 1,000,000，佣金率 0.0005，印花税率 0.001，百分比滑点 0.0005，每手 100 股，T+1，history_depth 为 252。撮合沿用引擎默认行为。配置见 `oip.config.defaults`，参数保存在任务快照中。

每次运行在 `runs/<job_id>/` 保存完整 `metrics_df.csv` 和 inputs、snapshot、metrics、curve、positions、trades JSON。CLI 独立写入策略根目录的 cli 子目录。曲线来自 equity_curve，净值为权益除以起始资金，基准按首日收盘归一。持仓来自 positions_df，成交来自 executions_df，按日期、代码列出数量、手数、成交价格、费用和滑点。超额为策略和基准累计收益之差，回撤按历史峰值计算。夏普为日收益均值除以样本标准差再乘 √252。

## 样本外与风险指标

版本的 `profile.json` 提供初始说明、标签、调仓设置和定稿日期。seed 登记入库，API 通过 `PATCH /api/strategies/{id}` 允许作者修改私有策略的 summary、how_it_works 和 highlights，修改以数据库为准，不会改动策略代码或定稿日。两个公开例子定稿于 2026-12-20。原样复制沿用该日期，改参数只产生一次试验，不创建新的独立定稿版本。反复选择参数后观察的样本外结果不等同于独立验证。

- `metrics.full` 使用所有相邻交易日收益，`metrics.oos` 只使用收益结束日严格晚于定稿日的观测值。以定稿日或此前最近的收盘净值为基点，若全区间都晚于定稿日则用区间首日。各组按自身基点归一并重新计算峰值。没有可用日收益时样本外为 null。曲线快捷区间只调整可见日期，指标表始终保留全区间与样本外两组。
- 年化收益按净值比的 252/n 次方减一计算，n 是日收益个数。年化波动率为日收益样本标准差乘 √252。Calmar 为年化收益除以最大回撤绝对值。近期收益从 1、3、12 个自然月前当天或此前最近交易日收盘算起，月末按目标月天数截断。各组不借用基点之前的历史。
- 使用同日策略和基准简单收益做带截距的一元回归。Beta 是斜率，Alpha 为日截距乘 252，R² 为相关系数平方。无风险利率为零。分母为零或数据不足时返回 null，前端显示短横线。
- 默认按样本外夏普降序。同组需要基准文件身份、区间、样本外分界、资金和费用口径一致。少于 60 个样本外日收益、缺少所选指标或未重跑的旧结果不参与数值排名。合成数据单独标记。
- `OIP_SLIPPAGE_BPS` 默认 5 个基点（单边 0.05%），提交时记录，CLI 可用 `--slippage-bps 0` 复核旧版。AKQuant 按百分比调整撮合价，委托实际成交可能受行情限制。单笔滑点成本为实际价格与 raw_price 的不利价差乘成交股数，买卖方向相反。费用另取引擎 commission。两者已反映在净值中，汇总展示时不重复扣款。
