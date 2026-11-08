# -*- coding: utf-8 -*-
"""
Scoring columns: v4 main pipeline, v3 legacy compare, v2 legacy compare, v1 frozen baseline.

- Main pipeline uses PRIMARY_* (= score_v4 / rank_today_v4).
- V3_* is the v3.7 legacy score/rank, retained for comparison and rollback.
- LEGACY_V2_* for score_v2 对照与 compare_backtest_v2_v3.py。
- LEGACY_* for archive/v1 and compare_backtest_v1_v2.py.
"""

from __future__ import annotations

from copy import deepcopy

PRIMARY_SCORE_COL = "score_v4"
PRIMARY_RANK_COL = "rank_today_v4"
PRIMARY_ELIGIBLE_COL = "score_eligible_new"
PRIMARY_LEGACY_SCORE_COL = "score_v3"
PRIMARY_LEGACY_RANK_COL = "rank_today_v3"

LEGACY_V2_SCORE_COL = "score_v2"
LEGACY_V2_RANK_COL = "rank_today_v2"

LEGACY_SCORE_COL = "score_trend_vol_risk"
LEGACY_RANK_COL = "rank_today"
LEGACY_ELIGIBLE_COL = "score_eligible"

# ----- v3.7 legacy 分（保留对照/回滚；不再占用 PRIMARY_*）-----

V3_SCORE_COL = PRIMARY_LEGACY_SCORE_COL
V3_RANK_COL = PRIMARY_LEGACY_RANK_COL
V3_ELIGIBLE_COL = PRIMARY_ELIGIBLE_COL

# v3 主目标：T 日收盘排序 → paper 标签仍 1d/5d/10d（非纯次日）
V3_TARGET_HORIZON = "5-10d"
# 研究最优持有（SYSTEM_OPTIMIZATION 2026-09-05）。实盘仍走 EXECUTION_E 周一换（约 T+5），不静默改成 T+4。
V3_HOLD_HORIZON = "T+4"

# 生产 v3.7：再抬 launch/reversal（涨停前 + 洗盘）；factor 仍 0。
# v3.6 为 0.40/0.10/0.50/0。v3.2–v3.5 曾用 0.35/0/0.45/0.20。
#
# ⚠️ 这组不是 v4 外层权重。它们是 v3.7 组件内部权重：
#   - score_v3 仍以约 6.78% 进入 score_v4（见 v4_active_weights.json）；
#   - 回滚/闸门失败时，score_v4 会写成这组权重产出的 v3.7 legacy 值。
#   要删除这组权重，必须先决定是否移除 v4 的 score_v3 组件并重估 v4 权重。
V3_W_LAUNCH = 0.45
V3_W_REVERSAL = 0.15
V3_W_VOLUME_RHYTHM = 0.40
V3_W_FACTOR = 0.00

V3_1_W_LAUNCH = 0.30
V3_1_W_REVERSAL = 0.15
V3_1_W_VOLUME_RHYTHM = 0.40
V3_1_W_FACTOR = 0.15

# ----- 分板块权重实验（EXP-007；默认关闭，实验区验证）-----
# 假设：创业板/科创板 20% 涨跌停 → rhythm 信号噪声更大，应降权；
#       主板 10% 涨跌停 → rhythm 稳健，维持高权。
# 开启后，scoring.py 按 ts_code 前缀分流到不同权重表。
V3_BOARD_SPECIFIC_WEIGHTS_ENABLED = False  # 实验区验证后通过晋级闸门合入

V3_BOARD_WEIGHTS = {
    "main": {       # 主板（60xxxx.SH / 00xxxx.SZ）：跟随生产权重
        "launch": V3_W_LAUNCH,
        "reversal": V3_W_REVERSAL,
        "rhythm": V3_W_VOLUME_RHYTHM,
        "factor": V3_W_FACTOR,
    },
    "chinext": {    # 创业板（30xxxx.SZ）：节奏噪声大，降权 0.10 给 launch
        "launch": 0.40,         # +0.10（20%涨跌停→启动信号更强）
        "reversal": 0.15,      # 不变
        "rhythm": 0.30,        # -0.10（20%涨跌停→节奏噪声放大）
        "factor": 0.15,        # 不变
    },
    "star": {       # 科创板（68xxxx.SH）：同创业板逻辑
        "launch": 0.40,
        "reversal": 0.15,
        "rhythm": 0.30,
        "factor": 0.15,
    },
    "bj": {         # 北交所（8xxxxx.BJ）：流动性差，进一步降节奏
        "launch": 0.35,
        "reversal": 0.20,
        "rhythm": 0.30,
        "factor": 0.15,
    },
    "default": {    # 兜底：= 生产权重
        "launch": V3_W_LAUNCH,
        "reversal": V3_W_REVERSAL,
        "rhythm": V3_W_VOLUME_RHYTHM,
        "factor": V3_W_FACTOR,
    },
}


def get_board_type(ts_code: str) -> str:
    """根据 ts_code 前缀返回板块类型。"""
    code = str(ts_code).strip()
    if code.startswith("30") and code.endswith(".SZ"):
        return "chinext"
    if code.startswith("68") and code.endswith(".SH"):
        return "star"
    if code.startswith("8") and code.endswith(".BJ"):
        return "bj"
    if (code.startswith("60") and code.endswith(".SH")) or \
       (code.startswith("00") and code.endswith(".SZ")):
        return "main"
    return "default"


def get_board_weights(ts_code: str) -> dict[str, float]:
    """返回指定板块的 score_v3 权重组合。

    当 V3_BOARD_SPECIFIC_WEIGHTS_ENABLED=False 时，返回生产默认权重。
    """
    if not V3_BOARD_SPECIFIC_WEIGHTS_ENABLED:
        return V3_BOARD_WEIGHTS["default"]
    return V3_BOARD_WEIGHTS.get(get_board_type(ts_code), V3_BOARD_WEIGHTS["default"])

# 旧 v3 权重（paper AB experiment_v3_old_weights 对照；launch/reversal/rhythm/factor 旧配比）
V3_OLD_W_LAUNCH = 0.15
V3_OLD_W_REVERSAL = 0.40
V3_OLD_W_VOLUME_RHYTHM = 0.40
V3_OLD_W_FACTOR = 0.05

# 高位惯性衰减（ret60 高 + ret20 弱 → 扣分）
V3_INERTIA_DECAY = 0.10
V3_RET60_HIGH_Q = 0.80
V3_RET20_WEAK_Q = 0.50
V3_CRASH_RET1D_PENALTY = 0.05
V3_CRASH_RET1D_THRESHOLD = -0.05

V3_LOW60_RET20_BLEND = 0.0
V3_CTA_BLEND_ENABLED = False

# 旧多日动量权重（保留常量供对照脚本引用）
V3_W_RET10 = 0.0
V3_W_RET20 = 0.0

# ----- score_v3_1d：次日口径对照分（paper AB experiment_v3_1d）-----

V3_1D_W_FACTOR = 0.15
V3_1D_W_RET5 = 0.15
V3_1D_W_PULLBACK = 0.25
V3_1D_W_VOL_RATIO = 0.25
V3_1D_W_BIAS = 0.20
V3_1D_INERTIA_DECAY = 0.0
V3_1D_LOW60_RET20_BLEND = 0.0

# Legacy aliases（旧 stock_interpreter / 次日口径脚本）
V3_W_BIAS = V3_1D_W_BIAS
V3_W_PULLBACK = V3_1D_W_PULLBACK
V3_W_RET5 = V3_1D_W_RET5
V3_W_VOL_RATIO = V3_1D_W_VOL_RATIO


# ----- 生产管线版本 -----
# v3.3 = v3.2 + 板块动量 5% 截面秩（2026-08-22）。
# v3.4 = v3.3 数学不变 + 执行合同官方化（2026-09-06 kaka「升版本」）。
#   不改 launch/rhythm/CTA/193 池（晋升闸未过：paper 20d pick_5d≥8% 且 hit≥70%）。
#   持有研究最优 T+4；实盘仍 EXECUTION_E：周五收盘 → 下周一 14:30 逐票。
#   carry δ=0.03 已生产（成本优化）。LOW_ALPHA = 预期管理，不是跳过换仓。
#   买卖只认 output/monday_e_plan.json。
# v3.5 = 上涨前 +0.10 / 涨停次日 −0.10。
# v3.6 = 去掉外层 factor + reversal 0.10 + 上涨前 +0.16/形态席 2 + 洗盘加成（2026-09-06）。
# v3.7 = 0.45/0.15/0.40/0（2026-09-06）。外层权重不动，不升 v3.8。
# 2026-10-04：叠层只打标，不再改 PRIMARY、不再改发出序。
# 考核窗发出前 5 差于第 6–10，整榜跑不赢 195 只等权。
# PRIMARY 列名仍为 score_v3；最终 live 分同时写入 score_v3_1。
# 2026-11-01 Owner 书面「直接升级v4」：SCORE_PIPELINE_VERSION→v4.0。
# 2026-11-08 Owner 决定「全部统一到 score v4」：
#   PRIMARY_SCORE_COL = score_v4；PRIMARY_RANK_COL = rank_today_v4。
#   v3 管线继续产出 score_v3 / rank_today_v3，仅作 v3.7 legacy 对照。
#   回滚：POLARIS_PRIMARY_V4=0（或 v4 闸门失败）→ 主分列回退为 v3.7 legacy 值。
#   设计：control_plane/receipts/CTRL-SCORE-V4-CUTOVER-DESIGN-20261101.md
SCORE_PIPELINE_VERSION = "v4.0"
V3_EXECUTION_CONTRACT = "friday_close_to_monday_1430"
V3_MONDAY_PLAN = "output/monday_e_plan.json"
V3_OVERLAY_MUTATES_SCORE = False
V3_1_LIVE_OVERLAYS_ENABLED = True  # False 时 v3 legacy 停在数学分（仅调试）
V3_SECTOR_MOMENTUM_LIVE_ENABLED = True
V3_SECTOR_MOMENTUM_COL = "sector_ret_20d"
V3_SECTOR_MOMENTUM_W = 0.05

# ----- 缩量回踩 / 洗盘 / 涨停后（叠加层）。升势放量只打标，见 V3_ACCEL_* -----
V3_LEAD_OVERLAY_ENABLED = True
V3_LEAD_SETUP_BONUS = 0.16
V3_LEAD_WASHOUT_BONUS = 0.10
V3_LEAD_CHASE_PENALTY = 0.10
V3_LEAD_TODAY_LU_PENALTY = 0.12
V3_LEAD_QUOTA_ENABLED = True
V3_LEAD_QUOTA_N = 2
V3_WASHOUT_RET20_MAX = -0.15
V3_WASHOUT_RET5_MAX = -0.12
V3_WASHOUT_RET1_MIN = -0.12
V3_WASHOUT_REVERSAL_MIN = 0.50
V3_LEAD_DD_MIN = 0.04
V3_LEAD_DD_MAX = 0.18
V3_LEAD_BIAS_MIN = -0.02
V3_LEAD_BIAS_MAX = 0.08
V3_LEAD_RET20_MIN = 0.08
V3_LEAD_VOLR_MAX = 0.90
V3_LEAD_RET1_MAX = 0.005
V3_LEAD_RET1_MIN = -0.06
# 升势放量（audit-only 买单源，不写回 score_v3 / 不加 adj）
V3_ACCEL_RET20_MIN = 0.08
V3_ACCEL_VOLR_MIN = 1.20
V3_ACCEL_DD_MAX = 0.04
V3_ACCEL_RET1_MIN = 0.0
# 主升浪前（audit-only，不写回 score_v3 / 不加 adj）。必须尚未走主升。
V3_PREWAVE_RET20_MAX = 0.08
V3_PREWAVE_RET20_MIN = -0.08
V3_PREWAVE_DD60_MIN = 0.15
V3_PREWAVE_VOLR_MAX = 0.90
V3_PREWAVE_DD10_MIN = 0.02
V3_PREWAVE_DD10_MAX = 0.14
V3_PREWAVE_BIAS_MIN = -0.06
V3_PREWAVE_BIAS_MAX = 0.04
V3_PREWAVE_RET1_MIN = -0.03
V3_PREWAVE_RET1_MAX = 0.02
# v2 活旗：尚未主升 + 60日回撤 + 近3日大单净流入。v1 缩量安静已证伪，只留对照。
V3_PREWAVE_LG3_MIN = 0.0
# 第三门：v2 且大单连入天数。板块门熊年是负的，不用。
V3_PREWAVE_HARD_CONSEC = 3

# 阶段袖套：填坑中继（腾景型）进 Top，不靠再调 launch/reversal 权重
V3_STAGE_ENABLED = True
V3_STAGE_CONT_RET10 = 0.15
V3_STAGE_CONT_DD120 = -0.30
V3_STAGE_CONT_BONUS = 0.08
V3_STAGE_MA60_CROSS_BONUS = 0.05
V3_CONT_QUOTA_ENABLED = True
V3_CONT_QUOTA_N = 3
V3_TREND_QUOTA_N = 7

# 反弹加权：主升日关掉，避免用涨停反弹挤掉趋势中继
V3_REBOUND_SKIP_WHEN_BULL = True
V3_REBOUND_SKIP_RET5_MEDIAN = 0.05

# ----- soft risk-off（选股层；live ≡ paper；不改 PRIMARY 权重）-----
# DEFCON / 弱广度 / Junjun / 危机 hangover → 缩 TopN、拦高 ret_60 惯性；弱市改走 tech；DEFCON2+ 停新开。
SOFT_RISK_OFF_ENABLED = True
SOFT_RISK_OFF_TOP_N_SOFT = 7
SOFT_RISK_OFF_TOP_N_DEFCON3 = 7
# DEFCON2/1：硬停新开（top_n=0）；下列仅作文档/未来降级用，当前 evaluate 不读 DEFCON2 TopN
SOFT_RISK_OFF_TOP_N_DEFCON2 = 0
SOFT_RISK_OFF_FUND_BOTTOM_PCT_SOFT = 0.25  # 默认 fund 底滤 0.15 → 弱市抬到 0.25（若仍用 fund）
SOFT_RISK_OFF_BLOCK_HIGH_RET60 = True
SOFT_RISK_OFF_ALWAYS_BLOCK_INERTIA = True  # 常态也拦高 ret_60 惯性（W26 误选主因）
SOFT_RISK_OFF_RET60_QUANTILE = 0.75
# 弱市（soft/defcon3）改走纯技术 Top，避开 fund_v3 在弱 regime 的拖累
SOFT_RISK_OFF_PREFER_TECH_WHEN_SOFT = True
# 危机 hangover：近 N 日出现过危机 → 当日至少 soft
# DEFCON3 仅 1 日（避免误伤反弹周 W23）；DEFCON1/2 仍 3 日
SOFT_RISK_OFF_HANGOVER_DEFCON3_SESSIONS = 1
SOFT_RISK_OFF_HANGOVER_DEFCON12_SESSIONS = 3
# DEFCON3 hangover 仅在非强反弹日生效（上涨家数 < 阈值），避免砍掉危机次日暴力反抽
SOFT_RISK_OFF_HANGOVER_DEFCON3_UP_MAX = 0.80
# 非 DEFCON 的 soft：上涨家数 < 阈值 且 池均5日 < 0
SOFT_RISK_OFF_UP_RATIO_MAX = 0.25
SOFT_RISK_OFF_POOL_5D_MAX = 0.0
# Junjun macro_regime_flag == risk_off 也触发 soft（有列才用）
SOFT_RISK_OFF_USE_JUNJUN = True

# ----- TV MACD_Trend 生产接入（v3.1 叠加层）-----
V3_MACD_TREND_PRODUCTION_ENABLED = True
V3_TV_PRIMARY_INDICATOR = "MACD_Trend"
V3_TV_MACD_W_V3 = 0.75
V3_TV_MACD_W_MACD = 0.25

# ----- 反弹优先加权（大盘/科技反弹日涨停 = 资金第一时间偏好）-----
# 逻辑：近 lookback 个交易日内，科技池大涨日收盘涨停（或接近涨停）的票加分；
# 重复上榜 / 连续反弹日涨停 加权更高。加在 MACD 混合之后的生产 score_v3 上。
V3_REBOUND_PRIORITY_ENABLED = True
V3_REBOUND_LOOKBACK_SESSIONS = 15          # 约两周交易日
V3_REBOUND_DAY_MEAN_PCT = 0.025           # 科技池日均涨幅 ≥ 2.5% 视为反弹日
V3_REBOUND_BOOST_SINGLE = 0.05            # 反弹日涨停 1 次
V3_REBOUND_BOOST_REPEAT = 0.08            # 反弹日涨停 ≥2 次
V3_REBOUND_BOOST_STREAK = 0.10            # 连续 ≥2 个反弹日均涨停（如东山/博杰）
V3_REBOUND_BOOST_FIRST_WAVE = 0.03        # 未封板但反弹日大涨≥8%（第一波领涨）
V3_REBOUND_BOOST_CAP = 0.12               # 单票加分上限
V3_REBOUND_FIRST_WAVE_PCT = 0.08          # 第一波领涨阈值

# ----- v2 因子链参数（score_v2_factor / score_v2；v3 主分仍依赖此链）-----

V2_PULLBACK_HALF_WIDTH = 0.02
V2_VOL_PENALTY_QUANTILE_MID = 0.95
V2_VOL_PENALTY_QUANTILE_HI = 0.99

# pullback 打分模式：discrete=三档 0/0.6/1；continuous=分段线性连续分
# 切换前请跑 backtest_pullback_scoring_compare.py 对照回测
V2_PULLBACK_SCORING_MODE = "continuous"

# 连续回踩：锚点对齐原三档（|bias|≤h→1.0，outer→0.6，far→0）
V2_PULLBACK_CONTINUOUS_OUTER = 0.12
V2_PULLBACK_CONTINUOUS_FAR = 0.25
V2_PULLBACK_CONTINUOUS_MID = 0.6


def build_v2_pullback_bands(half_width: float) -> list:
    """对称回踩舒适区：中心 [-h, h] 满分 1.0，两侧递减 0.6，区间外由 scoring 置 0。"""
    h = half_width
    return [
        ((-h, h), 1.0),
        ((h, min(h + 0.10, 0.20)), 0.6),
        ((-min(h + 0.10, 0.20), -h), 0.6),
    ]


V2_DEFAULT_PULLBACK_BANDS = build_v2_pullback_bands(V2_PULLBACK_HALF_WIDTH)

# 定稿前主链路使用的分段回踩（仅作研究对照 / V2_ALT_PRODUCTION_LEGACY）
V2_LEGACY_PRODUCTION_PULLBACK_BANDS: list = [
    ((0.0, 0.08), 1.0),
    ((0.08, 0.15), 0.7),
    ((-0.05, 0.0), 0.5),
    ((0.15, 0.25), 0.3),
]

# ----- v2 研究备选（不接入主链路）-----

V2_ALT_VOLMID_090 = {
    "label": "[-0.02,0.02] | vol_mid=0.90",
    "pullback_half_width": 0.02,
    "pullback_bands": build_v2_pullback_bands(0.02),
    "vol_penalty_quantile_mid": 0.90,
    "vol_penalty_quantile_hi": 0.99,
}

V2_ALT_VOLMID_099 = {
    "label": "[-0.02,0.02] | vol_mid=0.99",
    "pullback_half_width": 0.02,
    "pullback_bands": build_v2_pullback_bands(0.02),
    "vol_penalty_quantile_mid": 0.99,
    "vol_penalty_quantile_hi": 0.999,
}

V2_ALT_PRODUCTION_LEGACY = {
    "label": "production_bands | vol_mid=0.95",
    "pullback_half_width": None,
    "pullback_bands": deepcopy(V2_LEGACY_PRODUCTION_PULLBACK_BANDS),
    "vol_penalty_quantile_mid": 0.95,
    "vol_penalty_quantile_hi": 0.99,
}

# scoring.py 主链路别名
V2_PULLBACK_BANDS = V2_DEFAULT_PULLBACK_BANDS

# score_v2 分项权重（reco_memory 可写入 output/score_v2_weights.json）
# 生产默认：回踩不进主得分，仅作附加分（见 V2_PULLBACK_IN_CORE）
# vol 权重从 0.10→0.30（vol_factor 5d IC 正相关，升级）
# trend 从 0.48→0.25（score_trend_60 = pct_rank(ret_60d) 预测力弱，降权）
# ram 从 0.12→0.25（量比节奏因子一直稳健）
V2_WEIGHT_DEFAULTS = {
    "trend": 0.25,
    "pullback": 0.10,
    "vol": 0.30,
    "ram": 0.35,
}

# 主得分 = trend + vol + ram（由原 0.25/0.30/0.35 归一化，不含回踩 0.10）
V2_CORE_WEIGHT_DEFAULTS = {
    "trend": 0.25 / 0.90,
    "vol": 0.30 / 0.90,
    "ram": 0.35 / 0.90,
}

# 回踩附加：score_v2 = clip(score_v2_core + bonus_weight * score_pullback_20, 0, 1)
V2_PULLBACK_IN_CORE = False
V2_PULLBACK_BONUS_WEIGHT = 0.12

# 实验：5日/20日量比子分（未接入生产，见 experiment_vol_boost_compare.py）
V2_VOL_BOOST_WEIGHT_RATIO = 0.12
V2_VOL_BOOST_WEIGHT_ACCEL = 0.12
V2_VOL_BOOST_WEIGHT_RATIO_TS = 0.12
# ratio_ts：个股 vol_ratio 在自身过去 N 日窗口内的分位（0~1）
V2_VOL_BOOST_TS_WINDOW = 60
V2_VOL_BOOST_TS_MIN_PERIODS = 20

# 实验 v1：全池 ret20 融合（signal_demo_experiment.py）
# score_v2 = (1-w)*因子分 + w*pct_rank(ret_20d)，CTA 前
V2_EXPERIMENTAL_RET20_BLEND_ENABLED = False
V2_EXPERIMENTAL_RET20_BLEND_WEIGHT = 0.30

# 实验 v2：条件 ret20 + ret60 惯性衰减（signal_demo_experiment_v2.py）
# 仅 ret_60d < 截面中位数时做 ret20 融合；ret_60 分位高且 ret_20 分位低则扣分
V2_EXPERIMENTAL_V2_COND_RET20_WEIGHT = 0.40
V2_EXPERIMENTAL_V2_RET60_HIGH_Q = 0.80
V2_EXPERIMENTAL_V2_RET20_WEAK_Q = 0.50
V2_EXPERIMENTAL_V2_INERTIA_DECAY = 0.08

# 实验 v3：启动分 + 加强惯性衰减（signal_demo_experiment_v3.py / experiment_v3）
V2_EXPERIMENTAL_V3_COND_RET20_WEIGHT = 0.40
V2_EXPERIMENTAL_V3_RET60_HIGH_Q = 0.80
V2_EXPERIMENTAL_V3_RET20_WEAK_Q = 0.50
V2_EXPERIMENTAL_V3_INERTIA_DECAY = 0.12
V2_EXPERIMENTAL_V3_LAUNCH_RET10_HIGH_Q = 0.70
V2_EXPERIMENTAL_V3_LAUNCH_WEIGHT = 0.10
V2_EXPERIMENTAL_V3_BREAKOUT_RET20_MAX = 0.0
V2_EXPERIMENTAL_V3_BREAKOUT_RET10_HIGH_Q = 0.60
V2_EXPERIMENTAL_V3_BREAKOUT_BONUS = 0.08
V2_EXPERIMENTAL_V3_LAUNCH_RET5_HIGH_Q = 0.75
V2_EXPERIMENTAL_V3_BREAKOUT_RET5_HIGH_Q = 0.65


# ----- CTA × v2 融合（主排序 score_v2 / Top10）-----
# 样本内 VeighNa 最优策略 Sharpe；见 output/cta_strategy_best.csv
CTA_BLEND_ENABLED = True
CTA_BLEND_WEIGHT = 0.25
CTA_SHARPE_MIN_FOR_RANK = 0.7
CTA_SHARPE_CLIP = (-0.5, 2.0)
CTA_MISSING_NORM = 0.40
CTA_REQUIRE_BACKTEST = False

# 准入闸门模式（2026-09-13 Kaka 拍板降级为 shadow）
#   "enforce"：现行 —— cta_sharpe < 阈值者不进选票排名（写 score_eligible_rank）
#   "shadow" ：算但不用于准入 —— score_eligible_rank 置全 False，
#              判定真值写入 cta_shadow_pass 供日报观察；
#              resolve_rank_eligible_col 回落 PRIMARY_ELIGIBLE_COL(score_eligible_new)
#   "off"    ：不计算 CTA 列（仅调试）
# 依据 `EVIDENCE_BASE.md` §3.12：去掉前视后闸门无可辨识的正向有效性
# （甄别力 −42.6~+16.9bp、唯一显著项在负侧、6/6 口径砍错票、削减 alpha 的 2/3）。
# 注意：CTA 影响主链的**唯一**通道就是这道闸门 —— CTA_BLEND_WEIGHT 的 25% 只进
# `score_v2`，而主链排序用 `rank_today_v3`（基于 `score_v2_factor`，不含 CTA）。
CTA_GATE_MODE = "shadow"

def _core_weights_from_legacy(legacy: dict[str, float]) -> dict[str, float]:
    """从含 pullback 的旧权重抽出 trend/vol/ram 并归一化。"""
    core = {
        "trend": float(legacy.get("trend", 0.4)),
        "vol": float(legacy.get("vol", 0.2)),
        "ram": float(legacy.get("ram", 0.1)),
    }
    s = sum(core.values())
    if s > 0:
        core = {k: v / s for k, v in core.items()}
    return core


V2_CORE_WEIGHT_BY_STANCE = {
    "defensive": _core_weights_from_legacy(
        {"trend": 0.30, "pullback": 0.10, "vol": 0.30, "ram": 0.30}
    ),
    "neutral": dict(V2_CORE_WEIGHT_DEFAULTS),
    "aggressive": _core_weights_from_legacy(
        {"trend": 0.20, "pullback": 0.15, "vol": 0.35, "ram": 0.30}
    ),
}

# reco_memory 仍按四分项写 JSON；pullback 键仅影响附加分权重提示，不进 core
V2_WEIGHT_BY_STANCE = {
    "defensive": {"trend": 0.30, "pullback": 0.10, "vol": 0.30, "ram": 0.30},
    "neutral": dict(V2_WEIGHT_DEFAULTS),
    "aggressive": {"trend": 0.20, "pullback": 0.15, "vol": 0.35, "ram": 0.30},
}

# CPO 产品轨（复盘主口径：全池 breakout 横截面 + 板块内核心10/观察5）
# 公式同 EXPERIMENT_MODE_BREAKOUT：0.55×factor + 0.30×ret10分位 + 0.15×vol_ratio_5_20
CPO_PRODUCT_EXPERIMENT_MODE = "cpo_product"
CPO_PRODUCT_CORE_N = 10
CPO_PRODUCT_WATCH_N = 5

# ----- fund_v3：短线过滤 + 中期核心仓（见 fund_v3_daily.py）-----
# 短线执行 Top：2026-07 证据窗 fund 拖累全窗 5d → 关闭过滤，改 tech+soft risk-off。
# fund_v3 仍附着到 signal_demo_all / 仓位审计列，不参与短线选股。
FUND_V3_SHORT_FILTER_ENABLED = False
FUND_V3_PREPOOL_N = 50
FUND_V3_FILTER_BOTTOM_PCT = 0.15
FUND_V3_SHORT_TOP_N = 10
FUND_V3_TIE_SCORE_EPS = 0.005
FUND_V3_SOFT_TIEBREAK = True
FUND_V3_LOW_PCTILE_FOR_HALF = 0.20
FUND_V3_HALF_WEIGHT = 0.5

FUND_V3_MID_TOP_PCT = 0.20
FUND_V3_MID_MIN_NAMES = 8
FUND_V3_MID_MAX_NAMES = 100

# 短线可交易性：剔除上一交易日跌停 / 一字涨停
SHORT_TRADE_FILTER_ENABLED = True
LIMIT_DOWN_THRESHOLD_MAIN = -0.095
LIMIT_UP_THRESHOLD_MAIN = 0.095
LIMIT_DOWN_THRESHOLD_GROWTH = -0.195
LIMIT_UP_THRESHOLD_GROWTH = 0.195
SHORT_BLOCK_ONE_WORD_LIMIT_UP = True

# ----- 中期 fund_v3：公告风控 / 风险事件因子 -----

RISK_EVENT_ENABLED = True
RISK_EVENT_LOOKBACK_DAYS = 60
RISK_EVENT_RECENT_DAYS = 30
# risk_event_score 0–100，越高越危险（保守口径：少剔除、多观察）
RISK_EVENT_EXCLUDE_THRESHOLD = 75
RISK_EVENT_WATCH_THRESHOLD = 40
RISK_EVENT_WATCH_WEIGHT = 0.5
RISK_EVENT_CACHE = "output/risk_events_panel.csv"
RISK_EVENT_SCORES_CACHE = "output/risk_event_scores_latest.csv"
RISK_EVENT_API_SLEEP_SEC = 0.35

# ----- v3 结构层（factor 过滤 / reversal regime / 风控后处理）-----

V3_SCORE_RAW_COL = "score_v3_raw"
V3_USE_RISK_CONTROLS = True
# 启用 v3_risk_controls 时关闭 blend 内线性惯性/暴跌扣分（避免双重惩罚）
V3_LINEAR_PENALTIES_ENABLED = False

# factor：弱参与 + 强过滤（低于分位则 cap 总分）
V3_FACTOR_FILTER_ENABLED = True
V3_FACTOR_MIN_QUANTILE = 0.30
V3_FACTOR_FILTER_SCORE_CAP = 0.60
V3_FACTOR_CORE_POOL_MIN_QUANTILE = 0.35

# factor_slow：慢变量左尾过滤（audit / paper 对比；生产仍用 score_v2_factor）
V3_FACTOR_SLOW_ENABLED = True
V3_FACTOR_SLOW_COL = "factor_slow"
V3_FACTOR_SLOW_MIN_COMPONENTS = 3
V3_FACTOR_SLOW_RAW_OLD_COL = "score_v3_raw_old_filter"
V3_FACTOR_SLOW_RAW_SLOW_COL = "score_v3_raw_slow_filter"
V3_FACTOR_SLOW_FILTER_PRODUCTION = True   # Enabled — bottom 30% cap at 0.50 已验证

# paper 候选：bottom 30% + cap 0.50（audit / experiment_v3_slow_filter_proposed）
V3_FACTOR_SLOW_PROPOSED_MIN_QUANTILE = 0.30
V3_FACTOR_SLOW_PROPOSED_SCORE_CAP = 0.50
V3_FACTOR_SLOW_RAW_PROPOSED_COL = "score_v3_raw_slow_filter_proposed"
V3_FACTOR_SLOW_PROPOSED_SCORE_COL = "score_v3_slow_proposed"

# factor_slow_v2：在 v1 基础上加估值维度（并行 audit 列，不影响生产）
V3_FACTOR_SLOW_V2_COL = "factor_slow_v2"

# Serenity 结构层（audit-only；不影响 score_v3 生产入口）
SERENITY_LAYER_ENABLED = True
SERENITY_CORE_SCORE_THRESHOLD = 70.0
SERENITY_SATELLITE_SCORE_THRESHOLD = 50.0
SERENITY_WATCH_SCORE_THRESHOLD = 35.0

# 福总 attention/crowding 层（audit-only；不参与 score_v3 生产）
FUZONG_ATTENTION_LAYER_ENABLED = True
FUZONG_CROWDING_THRESHOLD = 0.80
FUZONG_ROTATION_THRESHOLD = 0.65
FUZONG_USE_INSTITUTION_FLOW_PROXY = True

# Junjun 宏观 regime 层（audit-first overlay；不改变 score_v3 权重结构）
JUNJUN_MACRO_REGIME_ENABLED = True
USE_JUNJUN_MACRO_FOR_REVERSAL = True
USE_JUNJUN_MACRO_PORTFOLIO_CAP = True
JUNJUN_RISK_ON_CAP = 0.90
JUNJUN_NEUTRAL_CAP = 0.70
JUNJUN_RISK_OFF_CAP = 0.50

# crowding cap 预留（默认关闭，不影响生产 score_v3）
V3_USE_CROWDING_CAP = False
V3_CROWDING_SCORE_THRESHOLD = 0.80
V3_CROWDING_CAP_VALUE = 0.75
V3_CROWDING_REQUIRE_HIGH_POSITION = True

# reversal：regime 内才满权重，趋势市接近 0
V3_REVERSAL_REGIME_ENABLED = True
V3_REVERSAL_REGIME_FULL = 1.0
V3_REVERSAL_REGIME_PARTIAL = 0.5

# paper AB：price_action 实验权重（不上生产）
V3_PA_W_PRICE_ACTION = 0.45
V3_PA_W_RHYTHM = 0.35
V3_PA_W_FACTOR = 0.15
V3_PA_SCORE_COL = "score_v3_price_action"

# v3_action_guide：低位安全标的动作分支（不改 score_v3 计算）
LOW_POSITION_THRESHOLD = 0.30
FACTOR_SLOW_MIN = 0.40
DEFENSIVE_MAX_REDUCTION_RATIO = 0.30
TREND_WEAK_ACTION_THRESHOLD = 0.45

# 反转候选 / 高位派发标签（audit-only，不改 score_v3）
ENABLE_REV_AND_DIST_TAGS = True
PRICE_POS_LOW = 0.20
PRICE_POS_HIGH = 0.60
TREND_60_MID = 0.60
REV_FLAG_THRESHOLD = 0.70
HIGH_POSITION_THRESHOLD = 0.70
VOL_RATIO_DIST_THRESHOLD = 1.20
DIST_FLAG_THRESHOLD = 0.70

# ----- 美股事件叠加层 (event_overlay; audit-first → paper AB → 融合) -----
# 从 data/event_mapping.json 读取事件映射，按 intensity × decay_factor 计算。
# α 融合公式：final_score = α × score_v3 + γ × model_score + β × event_score
# SHAP 验证：event_score 排第10/34（3.9%贡献），有增量信息。
EVENT_OVERLAY_ENABLED = True
EVENT_OVERLAY_ALPHA = 0.70        # score_v3 权重
EVENT_OVERLAY_GAMMA = 0.15        # model_score 权重
EVENT_OVERLAY_BETA = 0.15         # event_score 权重
EVENT_OVERLAY_CLIP_MAX = 6.0      # 原始分截断（±6 → 归一化到 ±1）
EVENT_OVERLAY_MAPPING_PATH = "data/event_mapping.json"
EVENT_OVERLAY_OUTPUT_PATH = "output/event_overlay_scores.csv"
# 生产融合开关（True 时在 signal_demo 末端附着 event_score 并计算 final_score）
EVENT_OVERLAY_PRODUCTION_FUSION = False  # Paper AB v1/v2: event_score单独融合 FAIL（100%重叠）

# ----- ML模型增强层 (LightGBM; paper AB v2 PASS) -----
# 全量ML模型（39特征含MACD_Trend/AO/Aroon/event_score）vs score_v3：
#   A1 (ML) avg_5d=-2.18% vs B (v3) avg_5d=-3.98% → +1.80%/day超额
#   12/21天获胜(57.1%)，与score_v3仅0.6/10重叠
#   残差单调验证：大幅低估+0.99% → 大幅高估-8.42%
# SHAP Top5: sector_ret_20d(13.9%), sector_ret_5d(6.5%), vol_60d(5.5%), macd_trend(4.9%), ret_60d(4.8%)
ML_MODEL_FUSION_ENABLED = True
ML_MODEL_ALPHA = 0.65              # score_v3 权重
ML_MODEL_GAMMA = 0.35              # ML model_score 权重
ML_MODEL_ENRICHED_CSV = "data/input_data_enriched.csv"
ML_MODEL_PATH = "output/models/shap_lgbm_model_v2.joblib"

# 技术指标配置（MACD_Trend / AO / Aroon_Osc）
TECH_INDICATORS_ENABLED = True
TECH_INDICATOR_COLS = ["macd_trend", "ao", "aroon_osc"]
TECH_INDICATOR_ENRICHED_CSV = "data/input_data_enriched.csv"

# ----- 短期超涨过滤（防追涨机制）-----
# 用户操作习惯：2:30后看盘、一周调仓1-2次、不追涨
# 当候选标的5日涨幅超过阈值时，在报告中标记"超涨风险"
OVERBOUGHT_FILTER_ENABLED = True
OVERBOUGHT_5D_DANGER_THRESHOLD = 0.30       # 5日涨幅>30% → 严重追涨区，标记红色
OVERBOUGHT_5D_WARNING_THRESHOLD = 0.15      # 5日涨幅15-30% → 警戒区，标记黄色
OVERBOUGHT_5D_SAFE_THRESHOLD = 0.15         # 5日涨幅<15% → 安全区，可操作
OVERBOUGHT_10D_DANGER_THRESHOLD = 0.40      # 10日涨幅>40% → 额外标记
# 超涨过滤策略：mark=仅标记不剔除；filter=从推荐中剔除
OVERBOUGHT_FILTER_MODE = "mark"             # 默认仅标记，不自动剔除（用户2:30后自行判断）
# 建议操作频率
REBALANCE_FREQ_MAX_WEEKLY = 2               # 一周最多调仓2次
REBALANCE_TIMING_NOTE = "2:30后根据量能和趋势决定，避免开盘跳空风险"

# ----- L1 大盘择时层 (Market Timing Layer) -----
# 三层架构最上层：在个股打分(L3)之前，先判断大盘状态，输出仓位建议。
# 5个指标合成0-100连续评分 → BULL/NEUTRAL/BEAR/CRASH四档
# 详见 l1_market_timing.py
L1_MARKET_TIMING_ENABLED = True
L1_POSITION_FACTOR_BULL = 1.0       # BULL: 满仓
L1_POSITION_FACTOR_NEUTRAL = 0.7   # NEUTRAL: 七仓
L1_POSITION_FACTOR_BEAR = 0.5      # BEAR: 半仓
L1_POSITION_FACTOR_CRASH = 0.3     # CRASH: 三仓
# DEFCON覆盖：危机级别强制调低仓位
L1_DEFCON_OVERRIDE_ENABLED = True
# L1输出会乘到L3的final_score上：adjusted_score = final_score × position_factor
# 在报告中显示L1状态和仓位建议，不自动减仓（用户2:30后自行判断）

# ----- L2 板块轮动配置 -----
# 详见 l2_sector_rotation.py
L2_SECTOR_ROTATION_ENABLED = True
L2_FACTOR_HOT = 1.15       # HOT板块：加分15%
L2_FACTOR_WARM = 1.00      # WARM板块：不变
L2_FACTOR_COOL = 0.85      # COOL板块：减分15%
L2_FACTOR_COLD = 0.70      # COLD板块：减分30%
# L1×L2调制L3融合公式：
# adjusted_score = L1_position_factor × L2_sector_factor × (α × score_v3_rank + γ × ml_rank)
# adjusted_rank = adjusted_score 的横截面排名

# ----- A股交易规则约束（调仓建议引擎强制检查）-----
# 科创板(688): 买入最低200股，超过部分以1股递增；卖出余额不足200股须一次性申报
# 创业板(300)/主板(600,002): 买入最低100股，超过部分以100股递增
# 北交所(8开头): 买入最低100股
# 核心约束：科创板持仓200股时不可"减半"，只能全清或不动
TRADING_RULES_CHECK_ENABLED = True
STAR_MIN_BUY = 200            # 科创板最低买入单位
MAIN_MIN_BUY = 100            # 主板/创业板最低买入单位
STAR_SELL_REMAINDER_RULE = True  # 科创板卖出余额<200股须一次性卖出

def check_sell_feasibility(ts_code: str, current_shares: int, sell_shares: int) -> dict:
    """检查卖出操作是否合规。

    返回 dict: {feasible: bool, reason: str, valid_options: list}
    """
    if not TRADING_RULES_CHECK_ENABLED:
        return {"feasible": True, "reason": "规则检查已关闭", "valid_options": []}

    code = str(ts_code).strip()
    is_star = code.startswith("68") and code.endswith(".SH")

    min_unit = STAR_MIN_BUY if is_star else MAIN_MIN_BUY
    remainder = current_shares - sell_shares

    if remainder < 0:
        return {"feasible": False, "reason": f"卖出{sell_shares}股超过持仓{current_shares}股",
                "valid_options": ["全部清仓"]}

    if remainder == 0:
        return {"feasible": True, "reason": "全部清仓，合规",
                "valid_options": [f"清仓{current_shares}股"]}

    if is_star and remainder < STAR_MIN_BUY:
        return {"feasible": False,
                "reason": f"科创板卖出后余额{remainder}股 < 最低{STAR_MIN_BUY}股，须一次性全部卖出",
                "valid_options": [f"全部清仓{current_shares}股", "不卖（继续持有）"]}

    if not is_star and remainder % MAIN_MIN_BUY != 0:
        return {"feasible": False,
                "reason": f"卖出后余额{remainder}股不是{MAIN_MIN_BUY}的整数倍",
                "valid_options": [f"卖出{sell_shares - (remainder % MAIN_MIN_BUY)}股",
                                  f"清仓{current_shares}股"]}

    return {"feasible": True, "reason": f"卖出{sell_shares}股后剩余{remainder}股，合规",
            "valid_options": []}

# 持仓信息：**唯一权威源 = data/dual_account_holdings.json**（换仓后由
# wb_holdings_update_<日期>.py 重写；人读镜像 = /Users/kaka/stock 0518/PORTFOLIO.md）。
# ⚠️ 此处**不再维护快照名单** —— 原先那份「进取 8 只(2026-08-28) / 稳健 3 只(8/27)」
#    已于 2026-09-15 复核删除：它描述的票（中微/新易盛/炬光/鹏鼎/亨通/亚翔/仕佳/生益/
#    江丰/迈瑞）与当前 14 只持仓**零重叠**，留着只会误导后来人。
# 关键约束（不变）：科创板(688)持仓最小单位 200 股，**不可减半**，只能全清或不动。

