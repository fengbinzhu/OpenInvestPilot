# 日线策略接口

**必需方法待按超群提供的样例最终确认**。仓库仅提供两条自写示例，见 [时序](../backend/examples/trend/strategy.py) 和 [截面](../backend/examples/rotation/strategy.py)。

每个项目目录包含 `strategy.py`、`params.json`（默认整数参数）与 `version.json`（名称、版本、kind、股票池 pool、闭区间 limits）。seed 和复制只安装这三个输入文件，在 `OIP_STRATEGY_DIR/<strategy_id>/` 写入 origin.json。数据库保存版本 ID、来源版本和三份输入的摘要。请保持已登记的输入只读。参数试验只写入任务，不会覆盖原策略。

```python
from oip.strategy import Strategy

class Pilot(Strategy):
    def on_bar(self, day, closes):
        code, prices = next(iter(closes.items()))
        if len(prices) >= self.params["window"]:
            return {code: int(prices[-1] > prices[-2])}
```

- `validate_strategy(path)` 加载本地受信 Python，检查继承、签名、池和参数，返回类、元数据和默认参数。失败抛出带原因的 ValueError。不可对访客上传内容调用它。子进程负责超时隔离，不能防御恶意 Python。
- 适配器在同一天全部标的到齐后传入日期字符串和按股票代码分组的收盘价历史（含当日，只读使用）。`time` 仅一个标的，每交易日调用。`cross` 至少两个标的，只在 hs300 文件列出的日期调用，历史仍按日累积。区间前无预热。
- 返回各股票目标手数（非负整数，未列出视为清仓），返回 None 保持原仓位。每手 100 股，起始现金 100000，T+1，收盘产生信号，交由 AKQuant NextOpen 撮合。示例佣金率 0.0003，最低 5，过户费率 0.00001，印花税率 0.0005。输入价格直接使用，不做额外复权。费用和复权口径待组内确认。
- `runs/<job_id>/` 中的 inputs、snapshot、metrics、curve、positions、trades 均为 JSON。快照记录读取时的文件内容摘要、有效区间、基准和合成标识，复跑时需保留相同原始文件。成交包含日期、代码、方向、股数、手数、价格和费用。
- 策略净值为引擎权益除以初始资金。基准以区间首个收盘值归一，超额为两者之差。回撤取相对历史峰值的负值，最大回撤取最小值。夏普用相邻交易日净值收益的均值除以样本标准差，再乘 √252，无风险利率按零计算。样本不足或波动为零时返回 null。

## 数据约定

`OIP_DATA_DIR` 下按日期放 UTF-8 CSV。合成目录有 SYNTHETIC 标记，以下文件后缀统一改成 `.synthetic.csv`。正式数据单独使用无标记的目录，不会自动切换到样例。

| 文件 | 列 | 校验 |
| --- | --- | --- |
| YYYY-MM-DD.csv | date,symbol,open,high,low,close,volume | 6 位沪深股票代码，价格为正，成交量非负，同日每只股票唯一 |
| 000852.csv | date,close | 默认中证 1000，文件名由 OIP_BENCHMARK 控制，日期唯一 |
| hs300.csv | date | 沪深 300 调仓日，不含重复项，日期须出现在基准日历 |

日期用 YYYY-MM-DD。基准文件定义交易日历，拒绝周末，按请求区间内的有效日期运行，要求至少两个交易日。节假日依赖基准日历正确。池内缺失行情直接失败，停牌处理待确认。可设置 `OIP_COLUMNS='{"date":"交易日","symbol":"代码","close":"收盘"}'`，未指定的列沿用默认名。这些是接入约定，尚未核对组内 CSV。
