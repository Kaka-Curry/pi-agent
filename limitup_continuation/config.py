"""
昨日涨停 → 次日延续：研究版配置。

研究口径（event day = L，特征用 L 收盘可知信息，标签用 L+1 起）：
- 涨停：Tushare limit_list_d limit='U'（含 10%/20% 板）
- 默认过滤：ST/*ST、北交所、上市不足 60 交易日的次新（有 list_date 时）
- 一字/T字/换手板：由 first_time / open_times / turnover 推断
- 买入假设：默认次日 open（无法买到涨停价）；可选 next_close
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

ROOT = Path(__file__).resolve().parents[1]  # adaptive_factor_search
PKG = Path(__file__).resolve().parent
DATA = ROOT / "data"
GUARD = ROOT / "output" / "guardian"
OUT = PKG / "output"
PLOTS = PKG / "plots"

EVENTS_CSV = GUARD / "limitup_t1_events.csv"
OHLCV_CSV = GUARD / "limitup_t1_ohlcv_cache.csv"
FACTORS_CSV = DATA / "input_data_with_factors.csv"
INDEX_CSI300_CSV = DATA / "index_000300_daily_full.csv"
TECH_WEIGHTS_JSON = OUT / "tech_weights.json"
MARKET_DAILY_CSV = OUT / "market_daily_cache.csv"
STOCK_BASIC_CSV = OUT / "stock_basic_cache.csv"
PRELIMIT_COVERAGE_JSON = OUT / "prelimit_coverage.json"
# Tushare daily.amount 单位=千元；5e4 千元 = 5000 万元
MARKET_MIN_AMOUNT_K = 5e4
MARKET_LOOKBACK_TDAYS = 70
MOCK_EVENTS = PKG / "mock" / "events.csv"
MOCK_OHLCV = PKG / "mock" / "ohlcv.csv"
MOCK_CSI300 = PKG / "mock" / "csi300.csv"

TECH_INDUSTRY_KEYS = (
    "半导体",
    "元件",
    "其他电子",
    "光学光电",
    "消费电子",
    "通信设备",
    "通信服务",
    "计算机设备",
    "软件开发",
    "IT服务",
    "自动化设备",
    "专用设备",
    "电网设备",
    "电池",
    "电机",
)

TECH_NAME_HINTS = (
    "芯片",
    "光",
    "通信",
    "半导体",
    "硅",
    "算力",
    "机器人",
    "存储",
    "覆铜",
    "光模块",
    "液冷",
)


@dataclass
class ResearchConfig:
    start: str = "2026-06-22"
    end: str = "2026-07-29"
    drop_st: bool = True
    drop_bj: bool = True
    min_list_days: int = 60
    min_amount: float = 5e7
    # 超额基准：csi300=沪深300收盘同比；equal_weight_sample=同日样本等权；zero=绝对收益
    excess_benchmark: Literal["csi300", "equal_weight_sample", "zero"] = "csi300"
    max_ret_horizon: int = 5
    max_ret_threshold: float = 0.05
    score_pass: float = 65.0
    hold_days: int = 3
    entry: Literal["next_open", "next_close"] = "next_open"
    stop_loss: float = -0.07
    take_profit: float = 0.12
    weight_mode: Literal["equal", "score"] = "equal"
    max_positions: int = 8
    tech_boost: float = 8.0
    tech_only: bool = False  # 回测/分析仅科技子集
    use_tech_weights: bool = False  # 使用科技子集重标定权重
    weight_overrides: dict | None = None  # {"trend":..,"volume":..}
    out_dir: Path = field(default_factory=lambda: OUT)
    plots_dir: Path = field(default_factory=lambda: PLOTS)


BASE_WEIGHTS = {
    "trend": 0.25,
    "volume": 0.20,
    "limit_quality": 0.25,
    "sentiment": 0.20,
    "risk_penalty": 0.10,
}

# 科技子集默认倾斜（校准前的先验；校准成功后写入 tech_weights.json）
TECH_PRIOR_WEIGHTS = {
    "trend": 0.22,
    "volume": 0.28,
    "limit_quality": 0.22,
    "sentiment": 0.18,
    "risk_penalty": 0.10,
}

REGIME_WEIGHT_TILTS = {
    "hot": {"trend": -0.05, "volume": 0.02, "limit_quality": 0.05, "sentiment": 0.05, "risk_penalty": 0.03},
    "cold": {"trend": 0.05, "volume": -0.02, "limit_quality": 0.02, "sentiment": -0.05, "risk_penalty": 0.05},
    "neutral": {},
}
