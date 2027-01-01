"""Public, bilingual descriptions. No strategy implementations or model inputs."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Listing:
    market: str
    name: str
    english: str
    summary: str
    translation: str
    category: str
    category_en: str
    signal_type: str

    @property
    def tags(self):
        return ["A股" if self.market == "AShare" else "ETF", self.category]

    def localized(self, name, summary):
        return {
            "name": self.english if name == self.name else name,
            "category": self.category_en,
            "summary": self.translation if summary == self.summary else summary,
            "tags": [
                "A-shares" if self.market == "AShare" else "ETF",
                self.category_en,
            ],
        }


# Index label, English label, investment universe and its most relevant risk.
STOCKS = {
    "chinext": (
        "创业板",
        "ChiNext",
        "创业板成长股",
        "ChiNext growth stocks",
        "成长股估值回落时可能跌得较快",
        "growth stocks can fall sharply as valuations contract",
    ),
    "csi1000": (
        "中证1000",
        "CSI 1000",
        "中证1000的小盘股",
        "small caps in the CSI 1000",
        "小盘股成交清淡时可能难以及时卖出",
        "small caps can be difficult to sell when trading slows",
    ),
    "csi300": (
        "沪深300",
        "CSI 300",
        "沪深300成分股",
        "CSI 300 constituents",
        "大盘股走弱时组合也可能明显回撤",
        "a downturn in large caps can pull the portfolio lower",
    ),
    "csi_ai": (
        "人工智能",
        "AI",
        "人工智能主题股票",
        "AI-related shares",
        "行业热度降温可能使多只持股同时下跌",
        "a shift in sentiment can hurt several holdings at once",
    ),
    "csi_cons": (
        "消费",
        "Consumer",
        "消费行业股票",
        "consumer stocks",
        "消费需求走弱可能拖累整个组合",
        "a drop in household spending can weigh on the whole portfolio",
    ),
    "csi_it": (
        "信息技术",
        "Information Technology",
        "信息技术行业股票",
        "information technology stocks",
        "技术更迭可能让原有优势很快消失",
        "rapid changes in technology can erode a company's advantage",
    ),
    "csi_med": (
        "医药",
        "Healthcare",
        "医药行业股票",
        "healthcare stocks",
        "政策调整或研发受挫可能引起较大波动",
        "policy changes and research setbacks can cause large swings",
    ),
    "csi_semi": (
        "半导体",
        "Semiconductors",
        "芯片产业链股票",
        "semiconductor companies",
        "芯片需求周期变化可能放大亏损",
        "a downturn in chip demand can amplify losses",
    ),
    "standard": (
        "全市场",
        "Broad Market",
        "符合交易条件的 A 股",
        "eligible A-shares across the market",
        "市场风格切换可能让选股信号失效",
        "a change in market leadership can weaken stock selection",
    ),
}


def listings():
    result = {}
    for key, (cn, en, pool, pool_en, risk, risk_en) in STOCKS.items():
        for period, suffix, suffix_en, cadence, cadence_en in (
            (
                "1d",
                "每日",
                "Daily",
                "每个交易日收盘后重新选股",
                "It reviews holdings after each trading day",
            ),
            (
                "5d",
                "5日",
                "5-day",
                "按五个交易日的周期分批调整，每天都可能有买卖",
                "It rotates holdings in stages over five trading days, so trades can occur daily",
            ),
        ):
            result[f"{key}_{period}"] = Listing(
                "AShare",
                f"{cn}多因子·{suffix}",
                f"{en} Multi-Factor · {suffix_en}",
                f"综合多项市场信号，在{pool}中挑选相对占优的股票。{cadence}，{risk}。",
                f"Combines market signals to select among {pool_en}. {cadence_en}, and {risk_en}.",
                "多因子选股",
                "Multi-factor stock selection",
                "cross_sectional",
            )
    for key, (signal, name, en, kind, kind_en, text, english) in FUNDS.items():
        result[key] = Listing(
            "AShareETF", name, en, text, english, kind, kind_en, signal
        )
    return result


FUNDS = {
    "allweather_permanent": (
        "cross_sectional",
        "永久组合",
        "Permanent Portfolio",
        "资产配置",
        "Asset allocation",
        "用不同资产的 ETF 分散风险，每月末将组合调回预定配置。多类资产同时下跌时，分散投资仍会亏损。",
        "Spreads exposure across asset classes through ETFs and restores the allocation at month-end. Several asset classes can fall together.",
    ),
    "contrarian_mr_alloc": (
        "cross_sectional",
        "逆向均值回归",
        "Contrarian Reversion",
        "资产配置",
        "Asset allocation",
        "每月末比较不同资产 ETF 的近期表现，寻找落后品种的修复机会。弱势延续时，过早买入可能扩大亏损。",
        "Reviews ETFs across asset classes at month-end for a potential recovery in laggards. Buying too early can deepen losses if weakness persists.",
    ),
    "core_satellite_vg": (
        "cross_sectional",
        "核心卫星",
        "Core and Satellite",
        "资产配置",
        "Asset allocation",
        "以核心 ETF 持仓为基础，每周末调整用于争取额外收益的搭配。市场风格反转时，搭配部分可能拖累表现。",
        "Pairs a core ETF allocation with smaller positions reviewed at the end of each trading week. A change in market leadership can hurt those positions.",
    ),
    "equity_alpha_bond_defense": (
        "cross_sectional",
        "股债攻守",
        "Equity and Bond Allocation",
        "资产配置",
        "Asset allocation",
        "在股票和债券 ETF 之间分配资金，按三个交易日的周期分批调整，兼顾增长与防守。股债同跌时，债券也难以抵消损失。",
        "Balances equity and bond ETFs in stages over three trading days. Bonds may offer little protection if both markets decline.",
    ),
    "global_dual_momentum": (
        "cross_sectional",
        "全球双动量",
        "Global Dual Momentum",
        "轮动",
        "Rotation",
        "每月末结合自身趋势和相对强弱，在跟踪不同市场的 ETF 中轮动。行情突然反转或汇率波动都可能带来损失。",
        "Reviews ETFs across markets at month-end using their own trends and relative strength. Sudden reversals or currency swings can hurt returns.",
    ),
    "global_slope_r2": (
        "cross_sectional",
        "全球趋势",
        "Global Trends",
        "轮动",
        "Rotation",
        "每周末比较不同市场 ETF 的上涨方向和稳定程度，倾向趋势较稳的品种。震荡行情下可能频繁追涨后回落。",
        "Compares the direction and consistency of ETF trends across markets at each week-end. Choppy conditions can lead to buying near short-lived peaks.",
    ),
    "min_variance_macro": (
        "cross_sectional",
        "宏观最小方差",
        "Macro Minimum Variance",
        "资产配置",
        "Asset allocation",
        "每月末根据不同资产 ETF 过去的波动和联动情况调整配置，力求减小整体起伏。市场关系突变时，历史估计可能失准。",
        "Uses past volatility and co-movement across ETFs to seek a smoother allocation at month-end. Historical relationships may change abruptly.",
    ),
    "risk_parity_allweather": (
        "cross_sectional",
        "风险平价全天候",
        "All-Weather Risk Parity",
        "资产配置",
        "Asset allocation",
        "每月末调整多类资产 ETF 的比例，尽量让风险由不同资产共同承担。多类资产一起剧烈波动时仍可能出现较大回撤。",
        "Adjusts a mix of ETFs at month-end to spread risk across asset classes. Simultaneous market shocks can still produce a large drawdown.",
    ),
    "sector_vol_managed": (
        "cross_sectional",
        "行业轮动控波动",
        "Volatility-Managed Sectors",
        "轮动",
        "Rotation",
        "分批调整行业 ETF，避开资金过度拥挤的行业，偏向回落时仍有资金承接的行业。波动加大时会减少行业持仓，余下资金放在国债 ETF，行情反转时可能错过反弹。",
        "Rotates gradually among sector ETFs, avoiding crowded sectors and favoring those where buyers step in on declines. It cuts sector exposure as volatility rises and puts the balance in a government bond ETF, so it may miss a rebound.",
    ),
    "single_broad_timing_510500": (
        "time_series",
        "中证500择时",
        "CSI 500 Timing",
        "择时",
        "Market timing",
        "每天看全市场股票 ETF 的资金流向和市场广度，判断有多少品种一起走强。市场有广泛支持时持有中证500 ETF，否则持有现金，可能错过快速反弹。",
        "Checks money flows across all equity ETFs each day and how broadly the market is strengthening. It holds the CSI 500 ETF when support is widespread and cash otherwise, which can mean missing a quick rebound.",
    ),
}

CATALOG = listings()

# Stable order in both languages. Cover all four styles without cadence twins.
FEATURED = (
    "csi300_1d",
    "allweather_permanent",
    "global_dual_momentum",
    "single_broad_timing_510500",
    "chinext_5d",
    "sector_vol_managed",
)
