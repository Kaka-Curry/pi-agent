# -*- coding: utf-8 -*-
"""
趋势 + 财务交叉视图：合并主分信号与财务体检，按象限打标签。

趋势轴 = scoring_config.PRIMARY_SCORE_COL（生产主分，现为 score_v3）；整列缺失时
回退 score_v2。两条口径各有一套阈值，见 TREND_THRESHOLDS。

依赖输入（需先跑 signal_demo / daily_recap 与 fetch_pool_fundamentals）：
  - output/signal_demo_all.csv
  - output/pool_fundamentals_latest.csv

运行：
  cd adaptive_factor_search
  python build_trend_fundamental_matrix.py

输出：
  - output/trend_fund_matrix.csv
  - output/trend_fund_matrix_report.md
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from scoring_config import PRIMARY_SCORE_COL

ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / "output"
SIGNAL_CSV = OUTPUT_DIR / "signal_demo_all.csv"
FUND_CSV = OUTPUT_DIR / "pool_fundamentals_latest.csv"
OUT_CSV = OUTPUT_DIR / "trend_fund_matrix.csv"
OUT_MD = OUTPUT_DIR / "trend_fund_matrix_report.md"
THR_JSON = OUTPUT_DIR / "quadrant_thresholds.json"
THR_HISTORY = OUTPUT_DIR / "quadrant_thresholds_history.csv"

# 切点相对**上期**变动超过该幅度即告警（趋势轴绝对分 / 业绩轴绝对分）。
# 池内分位口径下「命中率」恒为名义值、无漂移可查；真正会漂的是**切点本身**
# （池的分数分布变了）—— 故告警对象是切点之差，不是命中率。
THR_DRIFT_WARN_TREND = 0.05
THR_DRIFT_WARN_FUND = 10.0

# --- 趋势强度阈值：**回退常量**（2026-09-15 09:20 起不再是生产主口径）---
# 沿革：原 0.70 / 0.50 是 score_v2 早期分布的经验线；主分换 score_v4 后沿用它作回退线，
# 生产口径仍是池内 p80/p40 现算；v4 专用阈值需另行标定。
# 原 score_v3 历史：
#   （193 只池里 high_trend 只剩 2 只、A/C 象限结构性为空）—— 刻度没跟着主分换。
# 09-15 06:53 按主分**长样本**分位重标为 0.48 / 0.37
#   （v3_component_analysis + signal_demo_all，合并 n=15,361 → p80=0.475 / p40=0.370）。
# 09-15 09:20 复核：长样本阈值作用在当日精选池上，标称「上 20%」实际切 **34.7%**；
#   而业绩轴（绝对分 80/50）实际只切 **19.7%** ⇒ **两轴不对称，A 象限格子系统性偏大 1.7 倍**。
# ⇒ 生产改为**当日池内 p80/p40 现算**（见 QuadrantThresholds / compute_pool_thresholds）；
#   本常量降级为**池样本不足时的回退**（`source="constant_fallback"`）。
TREND_THRESHOLDS: dict[str, tuple[float, float]] = {
    PRIMARY_SCORE_COL: (0.48, 0.37),
    "score_v3": (0.48, 0.37),
    "score_v2": (0.58, 0.41),
}
DEFAULT_TREND_SCALE = PRIMARY_SCORE_COL

# --- 阈值标定记录（**仅展示 / 审计**，不参与任何判定逻辑，2026-09-15 新增）---
# ⚠️ 这里记的是「**标称分位**」——在**标定样本**上取到的分位点；它**不等于**该阈值在
# 当日精选池上的「**实际命中率**」。两群分布不同（精选池整体偏高），同一个数字切出的
# 比例会更大。两者在 trend_fund_matrix_report.md 的「分档实际命中率」一节**同时打印**，
# 目的是让「换了主分没换尺」这类刻度漂移从**看不见**变成**一眼可见**。
TREND_CALIBRATION: dict[str, dict] = {
    PRIMARY_SCORE_COL: {
        "nominal": (0.80, 0.40),          # 名义分位：high = p80(top 20%)，mid = p40
        "percentiles": (0.475, 0.370),    # 标定样本上算出的原始分位点（阈值即其取整）
        "n": 15361,
        "window": "2025-12-11 ~ 2026-06-12",
        "window_end": "2026-06-12",
        "source": "output/v3_component_analysis.csv + output/signal_demo_all.csv",
        "calibrated_on": "2026-09-15",
    },
    "score_v2": {
        "nominal": (0.80, 0.40),
        "percentiles": (0.578, 0.414),
        "n": 193,
        "window": "2026-09-15（当日全池）",
        "window_end": None,
        "source": "output/signal_demo_all.csv",
        "calibrated_on": "2026-09-15",
    },
}
# 业绩轴：绝对分 0~100，**未做分位标定**（无样本记录）——报告里如实标注，不假装有依据。
FUND_CALIB_NOTE = "绝对分 0–100，未做分位标定（无样本记录）"

# 实际命中率偏离名义分位超过该值（百分点）时，在报告里标 ⚠️。
DRIFT_WARN_PP = 10.0


def trend_thresholds(scale: str | None = None) -> tuple[float, float]:
    """返回**回退常量**的 (high, mid) 阈值；未知口径回退主分口径。

    ⚠️ 生产口径已改为池内分位（compute_pool_thresholds）；本函数只在池样本不足、
    或调用方未传 QuadrantThresholds 时生效。
    """
    key = str(scale or DEFAULT_TREND_SCALE)
    return TREND_THRESHOLDS.get(key, TREND_THRESHOLDS[DEFAULT_TREND_SCALE])

# --- 业绩支撑（fundamental_score，0~100）：回退常量 ---
FUND_STRONG = 80
FUND_MID = 50

# --- 池内分位定标（2026-09-15 09:20 起的生产口径）---
# 池太小则分位不稳 ⇒ 回退常量。
MIN_POOL_N_FOR_QUANTILE = 30

# L 标记「强业绩·趋势转机」：趋势百分位下限（池内 %）。
# 取中位（p50）这个**自然分位点**，不引入需要另外标定的新阈值。
TURNAROUND_TREND_PCT_MIN = 50.0
TURNAROUND_DESC = "强业绩 + 趋势中上（池内趋势 ≥ 中位、尚未达 high）→ 趋势转机候选"


@dataclass(frozen=True)
class QuadrantThresholds:
    """象限两轴切点。**唯一权威来源**：可传递、可落盘、可被验收方复用。

    为什么要有这个对象（而不是继续用模块常量）：
      阈值原先散在 TREND_THRESHOLDS / FUND_STRONG 里，于是「打分的地方」与
      「验收的地方」各持一份副本 —— 口径一旦要改，两处必然漂移。
      `trend_fund_pipeline.validate_matrix_df()` 就是**逐票重算再比对**的，
      切点不显式传递 ⇒ 它必然全线报「不一致」（2026-09-15 改造时实测到的结构性障碍）。
    """

    trend_high: float
    trend_mid: float
    fund_strong: float
    fund_mid: float
    scale: str = DEFAULT_TREND_SCALE
    source: str = "constant_fallback"  # "pool_quantile" | "constant_fallback"
    n_pool: int = 0
    as_of: str = ""
    trend_quantiles: tuple[float, float] | None = None
    fund_quantiles: tuple[float, float] | None = None

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "scale": self.scale,
            "as_of": self.as_of,
            "n_pool": self.n_pool,
            "trend_high": round(float(self.trend_high), 6),
            "trend_mid": round(float(self.trend_mid), 6),
            "fund_strong": round(float(self.fund_strong), 6),
            "fund_mid": round(float(self.fund_mid), 6),
            "trend_quantiles": list(self.trend_quantiles) if self.trend_quantiles else None,
            "fund_quantiles": list(self.fund_quantiles) if self.fund_quantiles else None,
            "nominal": {"trend_high_pct": 20.0, "fund_strong_pct": 20.0},
        }

    def to_columns(self) -> dict:
        """写进矩阵 CSV 的阈值列 —— 让任何读矩阵的一方（含验收器）拿到**同一把尺**。

        ⚠️ `n_pool` / `as_of` 也要落列：否则下游 `from_row()` 还原出的切点会丢失
        「取自从哪一池、哪一天」，报告会显示 `n=0 数据日 —`（看起来像池是空的）。
        """
        return {
            "thr_source": self.source,
            "thr_trend_high": float(self.trend_high),
            "thr_trend_mid": float(self.trend_mid),
            "thr_fund_strong": float(self.fund_strong),
            "thr_fund_mid": float(self.fund_mid),
            "thr_n_pool": int(self.n_pool),
            "thr_as_of": self.as_of,
        }

    @classmethod
    def from_row(cls, row) -> "QuadrantThresholds | None":
        """从矩阵行还原切点；缺列/缺值返回 None（调用方应回退常量并出声）。"""
        try:
            src = str(row.get("thr_source") or "").strip()
            if not src:
                return None
            vals = [
                row.get("thr_trend_high"),
                row.get("thr_trend_mid"),
                row.get("thr_fund_strong"),
                row.get("thr_fund_mid"),
            ]
            if any(v is None or pd.isna(v) for v in vals):
                return None
            n_pool_raw = row.get("thr_n_pool")
            n_pool = 0
            if n_pool_raw is not None and not pd.isna(n_pool_raw):
                try:
                    n_pool = int(float(n_pool_raw))
                except (TypeError, ValueError):
                    n_pool = 0
            as_of_raw = row.get("thr_as_of")
            as_of = "" if as_of_raw is None or pd.isna(as_of_raw) else str(as_of_raw)
            return cls(
                trend_high=float(vals[0]),
                trend_mid=float(vals[1]),
                fund_strong=float(vals[2]),
                fund_mid=float(vals[3]),
                scale=str(row.get("trend_scale") or DEFAULT_TREND_SCALE),
                source=src,
                n_pool=n_pool,
                as_of=as_of,
            )
        except (TypeError, ValueError):  # AUDIT-OK: 反序列化助手 —— 非法行返回 None，唯一调用方 thresholds_from_frame 显式判空并打印 [SILENT-FAIL]，不是伪装成正常切点
            return None


def constant_thresholds(scale: str | None = None) -> QuadrantThresholds:
    """回退：用硬编码常量构造切点（池样本不足 / 调用方未传阈值时）。"""
    high, mid = trend_thresholds(scale)
    return QuadrantThresholds(
        trend_high=high,
        trend_mid=mid,
        fund_strong=float(FUND_STRONG),
        fund_mid=float(FUND_MID),
        scale=str(scale or DEFAULT_TREND_SCALE),
        source="constant_fallback",
    )


def compute_pool_thresholds(
    trend_scores,
    fund_scores,
    scale: str | None = None,
    as_of: str = "",
) -> QuadrantThresholds:
    """**生产口径**：两轴切点都取自当日池的 p80 / p40。

    理由（2026-09-15 定案）：
      ① 两轴**同源同比例** ⇒ 2×2 表的格子大小天然一致，消灭「同一个『高』不是一回事」；
      ② 不自带过期样本（原长样本窗口收在 2026-06-12，距今 94 天）；
      ③ 象限是**当日快照展示**，不进 score_v3、不进选股排序 ⇒ 阈值随池浮动无副作用。

    ⚠️ 分母是**传进来的这一池**（生产为 signal × 财务 inner join 后的全池），
      调用方不得传裁剪过的子集，否则切点会被子集重新定义。
    ⚠️ 业绩分是整数、并列值多 ⇒ `>=p80` 会连带切进同分票（实测切出 ~26% 而非 20%）。
      这是**如实反映「这个分位点上确实有这么多只票」**，不做机械拆分（那会引入伪区分），
      报告里如实打印实际切出比例。
    """
    t = pd.to_numeric(pd.Series(trend_scores), errors="coerce").dropna()
    f = pd.to_numeric(pd.Series(fund_scores), errors="coerce").dropna()
    if len(t) < MIN_POOL_N_FOR_QUANTILE or len(f) < MIN_POOL_N_FOR_QUANTILE:
        thr = constant_thresholds(scale)
        print(
            f"[象限阈值] ⚠️ 池样本不足（趋势 {len(t)} / 业绩 {len(f)} < "
            f"{MIN_POOL_N_FOR_QUANTILE}）→ 回退常量切点 "
            f"{thr.trend_mid:.2f}/{thr.trend_high:.2f}"
        )
        return thr
    tq = (float(t.quantile(0.40)), float(t.quantile(0.80)))
    fq = (float(f.quantile(0.40)), float(f.quantile(0.80)))
    return QuadrantThresholds(
        trend_high=tq[1],
        trend_mid=tq[0],
        fund_strong=fq[1],
        fund_mid=fq[0],
        scale=str(scale or DEFAULT_TREND_SCALE),
        source="pool_quantile",
        n_pool=int(len(t)),
        as_of=str(as_of or ""),
        trend_quantiles=tq,
        fund_quantiles=fq,
    )

QUADRANT_LABELS = {
    "A_core_trend_fund": "高趋势 + 高业绩 → 核心/主仓候选",
    "B_trend_strong_fund_mid": "高趋势 + 中等业绩 → 主仓/交易仓中间区",
    "C_trend_strong_fund_weak": "高趋势 + 弱业绩 → 警戒，宜短线/卫星仓",
    "D_trend_mid_fund_strong": "中趋势 + 高业绩 → 长线观察，等趋势",
    "E_trend_low_fund_strong": "低趋势 + 高业绩 → 长线雷达，不急于出手",
    "F_trend_low_fund_weak": "低趋势 + 弱业绩 → 当前周期基本不碰",
    "G_other": "其他组合（中趋势×中等/弱业绩、低趋势×中等业绩）",
}

# ---- G_other 细分（2026-09-15）------------------------------------------
# 3×3 = 9 格里 6 格已命名（A~F），剩 3 格全落 `G_other`。实测 2026-09-15：
#   G_other = 87 只 = **45% of 193**，构成 = 中×中 36 / 中×弱 27 / 低×中 24，
# 而三者的投资含义完全不同（待定区 / 风险区 / 潜伏区）⇒
# 混成一个标签 = 把半个池子的区分力丢掉，且读者无从分辨。
#
# ⚠️ 做法约束：**只新增 `quadrant_sub` 列，绝不动 `quadrant_label`**。
#   理由：`quadrant_label` 被 3 处映射表按**字面量**取（
#   `generate_position_action_plan.py:107` / `ollama_position_briefing.py:53` /
#   `ollama_chain_reviewer.py:63` 的 `{"G_other": "G"}`），
#   把 `G_other` 改名 ⇒ 三处 `.map()/.get()` 全部 miss ⇒ 静默降级为默认值
#   （不报错、显示变差）—— 这正是铁律「兜底值看起来正常」的教科书场景。
#   同比参照：`rank_today_v3` 同名不同义也是靠**新增** `rank_pool_v3` 解决的。
QUADRANT_SUB_DESC = {
    "G1_trend_mid_fund_mid": "中趋势 + 中等业绩 → 不上不下，待定区（最该盯）",
    "G2_trend_mid_fund_weak": "中趋势 + 弱业绩 → 趋势有了、业绩没跟上（风险区）",
    "G3_trend_low_fund_mid": "低趋势 + 中等业绩 → 业绩尚可、趋势未起（潜伏区）",
}

# (trend_side, fund_side) → 细分标签；只列 G_other 的三格。
_G_SUB = {
    ("mid_trend", "mid_fund"): "G1_trend_mid_fund_mid",
    ("mid_trend", "weak_fund"): "G2_trend_mid_fund_weak",
    ("low_trend", "mid_fund"): "G3_trend_low_fund_mid",
}


def assign_quadrant_sub(trend_side_value: str, fund_side_value: str) -> str:
    """`G_other` 的三格细分；其余象限返回 ""（它们已有精确 label，不重复占地）。

    与 `assign_quadrant` / `is_turnaround` 同为**唯一实现**，下游不得手写。
    """
    return _G_SUB.get((trend_side_value, fund_side_value), "")


def trend_side(
    trend_score: float,
    scale: str | None = None,
    thr: "QuadrantThresholds | None" = None,
) -> str:
    """趋势分 → high/mid/low。

    `thr` 优先（生产口径：池内分位切点）；未传时退回 `scale` 对应的**常量**。
    """
    if trend_score is None or pd.isna(trend_score):
        return "unknown"
    if thr is not None:
        high, mid = float(thr.trend_high), float(thr.trend_mid)
    else:
        high, mid = trend_thresholds(scale)
    if trend_score >= high:
        return "high_trend"
    if trend_score >= mid:
        return "mid_trend"
    return "low_trend"


def fund_side(
    fundamental_score: float, thr: "QuadrantThresholds | None" = None
) -> str:
    """财务分 → strong/mid/weak；`thr` 优先，未传时退回常量 FUND_STRONG / FUND_MID。"""
    if pd.isna(fundamental_score):
        return "unknown"
    strong = float(thr.fund_strong) if thr is not None else FUND_STRONG
    mid_v = float(thr.fund_mid) if thr is not None else FUND_MID
    if fundamental_score >= strong:
        return "strong_fund"
    if fundamental_score >= mid_v:
        return "mid_fund"
    return "weak_fund"


def assign_quadrant(
    trend_score: float,
    fundamental_score: float,
    scale: str | None = None,
    thr: "QuadrantThresholds | None" = None,
) -> str:
    """根据趋势分（口径 scale/切点 thr）与 fundamental_score 返回象限标签 A~F（未覆盖组合为 G_other）。"""
    t = trend_side(trend_score, scale, thr)
    f = fund_side(fundamental_score, thr)
    if t == "high_trend" and f == "strong_fund":
        return "A_core_trend_fund"
    if t == "high_trend" and f == "mid_fund":
        return "B_trend_strong_fund_mid"
    if t == "high_trend" and f == "weak_fund":
        return "C_trend_strong_fund_weak"
    if t == "mid_trend" and f == "strong_fund":
        return "D_trend_mid_fund_strong"
    if t == "low_trend" and f == "strong_fund":
        return "E_trend_low_fund_strong"
    if t == "low_trend" and f == "weak_fund":
        return "F_trend_low_fund_weak"
    return "G_other"


def is_turnaround(
    trend_side_value: str, fund_side_value: str, trend_pct: float | None
) -> bool:
    """L 标记「强业绩·趋势转机」：强业绩 + 趋势中上（池内趋势百分位 ≥ 中位）。

    ★ 设计意图（2026-09-15 Kaka 拍板）：把「业绩极强、趋势刚爬上来」的左侧标的
      **显式拣出来**，而**不是**把 A 象限的「高趋势」门槛从 20% 放宽到 34.7%。
      前者是信息增量，后者是标签贬值 —— 用放宽门槛来容纳它们，会让
      「A = 核心候选」这个标签对所有人失效。
    """
    if trend_side_value != "mid_trend" or fund_side_value != "strong_fund":
        return False
    if trend_pct is None or pd.isna(trend_pct):
        return False
    return float(trend_pct) >= TURNAROUND_TREND_PCT_MIN


def load_inputs():
    if not SIGNAL_CSV.exists():
        raise FileNotFoundError(f"缺少 {SIGNAL_CSV}，请先运行 signal_demo / daily_recap")
    if not FUND_CSV.exists():
        raise FileNotFoundError(f"缺少 {FUND_CSV}，请先运行 fetch_pool_fundamentals.py")

    sig = pd.read_csv(SIGNAL_CSV)
    fund = pd.read_csv(FUND_CSV, encoding="utf-8-sig")
    fund.columns = [c.lstrip("\ufeff") for c in fund.columns]

    sig_codes = set(sig["ts_code"].astype(str))
    fund_codes = set(fund["ts_code"].astype(str))
    only_sig = sig_codes - fund_codes
    only_fund = fund_codes - sig_codes
    if only_sig:
        print(f"warning: 仅在 signal 中、财务缺失（合并忽略）: {sorted(only_sig)}")
    if only_fund:
        print(f"warning: 仅在财务中、signal 缺失（合并忽略）: {sorted(only_fund)}")

    return sig, fund


def primary_trend_score(row) -> tuple[float | None, str]:
    """单行取趋势分：主分优先，缺失才回退 score_v2；返回 (分数, 口径名)。

    单票消费者（持仓计划等）用它与矩阵共用同一套阈值。
    0.0 是合法分数，不当缺失处理（原实现对 0 会误回退到 v2）。
    """
    def _num(v):
        if v is None or v == "":
            return None
        try:
            f = float(v)
        except (TypeError, ValueError):  # AUDIT-OK: _num 数值解析助手 —— 返回 None，调用方逐级判空并回退到下一评分列，最终返回口径名（scale）而非静默换尺
            return None
        return None if pd.isna(f) else f

    v3 = _num(row.get(PRIMARY_SCORE_COL))
    if v3 is not None:
        return v3, PRIMARY_SCORE_COL
    v2 = _num(row.get("score_v2"))
    if v2 is not None:
        return v2, "score_v2"
    return None, DEFAULT_TREND_SCALE


def _trend_score_series(sig: pd.DataFrame) -> tuple[pd.Series, str]:
    """趋势轴：优先主分 score_v4，整列缺失时回退 score_v2；返回 (分数列, 口径名)。"""
    if PRIMARY_SCORE_COL in sig.columns:
        v3 = pd.to_numeric(sig[PRIMARY_SCORE_COL], errors="coerce")
        if not v3.isna().all():
            if "score_v2" in sig.columns:
                v3 = v3.fillna(pd.to_numeric(sig["score_v2"], errors="coerce"))
            return v3, PRIMARY_SCORE_COL
    if "score_v2" not in sig.columns:
        raise KeyError("signal 既无主分列也无 score_v2，无法确定趋势轴")
    return pd.to_numeric(sig["score_v2"], errors="coerce"), "score_v2"


def build_matrix(
    sig: pd.DataFrame,
    fund: pd.DataFrame,
    *,
    thresholds: QuadrantThresholds | None = None,
) -> pd.DataFrame:
    """构建趋势×财务矩阵。

    `thresholds=None` 时**按当日池现算**（生产口径，2026-09-15 09:20 起：两轴都用池内
    p80/p40）。切点同时写进 CSV 的 `thr_*` 列 ⇒ 任何读矩阵的一方（含逐票验收器）
    拿到的是**同一把尺**，不会各持一份副本。
    """
    sig = sig.copy()
    trend, scale = _trend_score_series(sig)
    sig["_trend_score"] = trend
    sig["_trend_scale"] = scale
    sig_cols = [
        "ts_code",
        "name",
        "_trend_score",
        "_trend_scale",
        "score_v2",
        "score_trend_60",
        "score_pullback_20",
        "vol_factor",
        "elastic_score",
        "ret_60d",
        "rank_today_v2",
        "trade_date",
    ]
    sig_cols = [c for c in sig_cols if c in sig.columns]
    fund_cols = [
        "ts_code",
        "fundamental_score",
        "revenue_yoy",
        "netprofit_yoy",
        "roe",
        "grossprofit_margin",
        "ocf_to_profit",
        "debt_to_assets",
        "latest_report_period",
    ]
    fund_cols = [c for c in fund_cols if c in fund.columns]

    merged = sig[sig_cols].merge(fund[fund_cols], on="ts_code", how="inner")
    merged = merged.rename(columns={"_trend_score": "trend_score", "_trend_scale": "trend_scale"})

    as_of = ""
    if "trade_date" in merged.columns and len(merged):
        try:
            ts = pd.to_datetime(merged["trade_date"], errors="coerce").max()
            as_of = "" if pd.isna(ts) else ts.strftime("%Y-%m-%d")
        except (TypeError, ValueError):
            as_of = ""
    if not as_of:
        as_of = pd.Timestamp.now().strftime("%Y-%m-%d")

    if thresholds is None:
        thresholds = compute_pool_thresholds(
            merged["trend_score"], merged["fundamental_score"], scale, as_of=as_of
        )

    merged["trend_side"] = merged["trend_score"].map(
        lambda v: trend_side(v, scale, thresholds)
    )
    merged["fund_side"] = merged["fundamental_score"].map(
        lambda v: fund_side(v, thresholds)
    )
    merged["quadrant_label"] = merged.apply(
        lambda r: assign_quadrant(
            r["trend_score"], r["fundamental_score"], scale, thresholds
        ),
        axis=1,
    )
    # G_other 的细分（新列，不改上面那列）。必须**全部** G_other 行都拿到标签，
    # 否则该票细分是空串 —— 空串在报告里长得像「正常但没细说」，属兜底值看起来正常。
    merged["quadrant_sub"] = [
        assign_quadrant_sub(t, f)
        for t, f in zip(merged["trend_side"], merged["fund_side"])
    ]
    _g_only = merged[merged["quadrant_label"] == "G_other"]
    _no_sub = _g_only[_g_only["quadrant_sub"] == ""]
    if len(_no_sub):
        print(
            f"⚠️ [SILENT-FAIL] {len(_no_sub)} 只落 G_other 却无细分标签，"
            f"出现的格 = {sorted(set(zip(_no_sub['trend_side'], _no_sub['fund_side'])))} "
            f"⇒ 3×3 网格出现了已命名 6 格 + 已列 3 格之外的组合，"
            f"请补 `_G_SUB` 映射（否则这些票的 quadrant_sub 是空串，读起来像正常值）"
        )
    # 两轴池内百分位（供 L 标记与报告判读；与切点同源，不另设阈值）
    merged["trend_pct"] = merged["trend_score"].rank(pct=True) * 100.0
    merged["fund_pct"] = merged["fundamental_score"].rank(pct=True) * 100.0
    merged["turnaround_flag"] = [
        is_turnaround(t, f, p)
        for t, f, p in zip(merged["trend_side"], merged["fund_side"], merged["trend_pct"])
    ]
    for col, val in thresholds.to_columns().items():
        merged[col] = val

    merged = merged.sort_values(["quadrant_label", "trend_score"], ascending=[True, False])
    # 把完整切点对象挂到 attrs ⇒ 下游（报告 / 落盘）不必从列还原，分位点等元数据不丢。
    # ⚠️ attrs **不随 to_csv / read_csv 传递**，故 thr_* 列仍是跨进程的唯一凭据。
    merged.attrs["quadrant_thresholds"] = thresholds
    return merged


def _fmt_num(v, digits: int = 3) -> str:
    return "—" if v is None or pd.isna(v) else f"{float(v):.{digits}f}"


def _fmt_row(r) -> str:
    name = r.get("name", "")
    scale = r.get("trend_scale") or DEFAULT_TREND_SCALE
    return (
        f"- **{r['ts_code']} {name}** | {scale} **{_fmt_num(r.get('trend_score'))}** "
        f"| fundamental **{_fmt_num(r.get('fundamental_score'), 1)}**"
    )


def band_rates(df: pd.DataFrame) -> dict:
    """统计两轴各档在**当前池**内的实际命中率（%）。

    直接消费矩阵里已算好的 trend_side / fund_side 标签列 —— 不重算阈值，
    避免「报告里的命中率」与「实际打标签用的阈值」两处口径漂移。
    """
    n = len(df)
    if not n:
        return {"n": 0}
    ts = df["trend_side"].value_counts()
    fs = df["fund_side"].value_counts()

    def pct(key: str, src) -> float:
        return 100.0 * int(src.get(key, 0)) / n

    return {
        "n": n,
        "trend_high": pct("high_trend", ts),
        "trend_mid": pct("mid_trend", ts),
        "trend_low": pct("low_trend", ts),
        "trend_unknown": pct("unknown", ts),
        "fund_strong": pct("strong_fund", fs),
        "fund_mid": pct("mid_fund", fs),
        "fund_weak": pct("weak_fund", fs),
        "fund_unknown": pct("unknown", fs),
    }


def _drift_cell(actual: float, nominal: float | None) -> str:
    """名义 vs 实际：返回「偏离」单元格。名义不可比时显式写「—（无可比名义值）」。"""
    if nominal is None:
        return "—（无可比名义值）"
    d = actual - nominal
    mark = "⚠️ " if abs(d) > DRIFT_WARN_PP else ""
    return f"{mark}{d:+.1f}pp"


def _nominal_pct(pair: tuple) -> tuple[float | None, float | None]:
    """名义分位 (p80, p40) → (high 占比 %, mid 占比 %)；无记录返回 (None, None)。"""
    if not pair:
        return None, None
    hi_q, mid_q = pair
    return 100.0 * (1.0 - hi_q), 100.0 * (hi_q - mid_q)


def _thr_from_df(df: pd.DataFrame) -> QuadrantThresholds:
    """取矩阵切点（唯一权威来源）；缺列时回退常量**并出声**。

    优先读 `df.attrs` 里现算的完整对象（含分位点等元数据）—— `build_matrix` 会挂上它。
    仅当没有（如 CSV 回读）才从 `thr_*` 列还原，此时分位点等展示字段会缺失。
    ⚠️ 静默回退会让「报告口径」与「矩阵标签」不一致 —— 报告说 xxx%、矩阵却按别的尺
      打标，读的人无从察觉。故失败必须打印 `[SILENT-FAIL]`。
    """
    cached = getattr(df, "attrs", {}).get("quadrant_thresholds") if df is not None else None
    if isinstance(cached, QuadrantThresholds):
        return cached
    if df is not None and len(df) and "thr_source" in df.columns:
        thr = QuadrantThresholds.from_row(df.iloc[0])
        if thr is not None:
            return thr
        print(
            "[象限] ⚠️ [SILENT-FAIL] 矩阵阈值列存在但值非法 → 回退常量切点，"
            "报告口径可能与矩阵标签不一致"
        )
    else:
        print(
            "[象限] ⚠️ [SILENT-FAIL] 矩阵无 thr_source 列（旧格式？）→ 回退常量切点，"
            "报告口径可能与矩阵标签不一致"
        )
    return constant_thresholds()


# 公开别名：消费方（trend_fund_pipeline / generate_position_action_plan）复用它取**同一把尺**。
thresholds_from_frame = _thr_from_df


def hit_rate_summary(df: pd.DataFrame) -> str:
    """一行「阈值 + 实际切出」摘要，供主链 stdout / 自动化日志消费（纯展示）。"""
    rates = band_rates(df)
    if not rates.get("n"):
        return ""
    thr = _thr_from_df(df)
    bands = (
        f"趋势 high {rates['trend_high']:.1f}% / mid {rates['trend_mid']:.1f}% / "
        f"low {rates['trend_low']:.1f}% · 业绩 strong {rates['fund_strong']:.1f}% / "
        f"mid {rates['fund_mid']:.1f}% / weak {rates['fund_weak']:.1f}%"
    )
    if thr.source == "pool_quantile":
        tie = ""
        if abs(rates["fund_strong"] - 20.0) > 3.0:
            tie = "（业绩并列值多，≥p80 连带同分票）"
        return (
            f"[象限阈值] 池内分位 n={thr.n_pool} 数据日 {thr.as_of or '—'} | "
            f"趋势 {thr.trend_mid:.4f}/{thr.trend_high:.4f} · "
            f"业绩 {thr.fund_mid:.0f}/{thr.fund_strong:.0f} | 实际切出 {bands}{tie}"
        )
    scale = str(df["trend_scale"].iloc[0]) if "trend_scale" in df.columns else DEFAULT_TREND_SCALE
    nom_hi, _ = _nominal_pct(TREND_CALIBRATION.get(scale, {}).get("nominal", ()))
    flag = ""
    if nom_hi is not None and abs(rates["trend_high"] - nom_hi) > DRIFT_WARN_PP:
        flag = f" ⚠️ 偏离>{DRIFT_WARN_PP:.0f}pp，该重标刻度"
    return f"[象限阈值] ⚠️ 常量回退（池样本不足）| 实际切出 {bands}{flag}"


def build_markdown(df: pd.DataFrame) -> str:
    n = len(df)
    trade_date = df["trade_date"].iloc[0] if "trade_date" in df.columns and n else ""
    if trade_date and str(trade_date) != "nan":
        date_str = str(trade_date)[:10]
    else:
        date_str = pd.Timestamp.now().strftime("%Y-%m-%d")

    counts = df["quadrant_label"].value_counts()
    n_a = int(counts.get("A_core_trend_fund", 0))
    n_c = int(counts.get("C_trend_strong_fund_weak", 0))
    pct_a = 100.0 * n_a / n if n else 0
    pct_c = 100.0 * n_c / n if n else 0

    scale = str(df["trend_scale"].iloc[0]) if "trend_scale" in df.columns and n else DEFAULT_TREND_SCALE
    thr = _thr_from_df(df)
    high, mid = float(thr.trend_high), float(thr.trend_mid)

    lines = [
        f"# 趋势 + 财务 象限视图（{date_str}）",
        "",
        f"> 趋势轴：{scale}（high≥{high:.4f} / mid≥{mid:.4f}）"
        f" | 业绩轴：fundamental_score 0–100（strong≥{thr.fund_strong:.0f} / mid≥{thr.fund_mid:.0f}）",
        "",
        f"> **切点口径：`{thr.source}`** —— "
        + (
            f"当日池 n={thr.n_pool} 的 p80 / p40 **现算**（数据日 {thr.as_of or '—'}）；"
            "池变则切点变，两轴同源同比例。"
            if thr.source == "pool_quantile"
            else "⚠️ **池样本不足，已回退硬编码常量** —— 两轴可能不对称，见下节。"
        ),
        "",
        "> ⚠️ 阈值不是固定分数，而是本池分位点；因业绩分**并列值多**，`≥p80` 会连带同分票，"
        "实际切出比例可能略高于名义 20% —— 见下方「阈值口径与实际切出」。",
        "",
        "## 总览",
        "",
        f"- 合并后共 **{n}** 只股票（inner join）。",
        f"- **A_core_trend_fund**（高趋势+高业绩）：**{n_a}** 只（{pct_a:.1f}%）→ 真龙/核心候选。",
        f"- **C_trend_strong_fund_weak**（高趋势+弱业绩）：**{n_c}** 只（{pct_c:.1f}%）→ 概念强于业绩的警戒区。",
        "",
        "### 各象限数量",
        "",
        "| 象限 | 数量 | 说明 |",
        "| --- | ---: | --- |",
    ]
    for key, desc in QUADRANT_LABELS.items():
        cnt = int(counts.get(key, 0))
        lines.append(f"| {key} | {cnt} | {desc} |")

    # --- 阈值口径与实际切出（2026-09-15 改造：长样本/绝对分 → 两轴池内分位）---
    rates = band_rates(df)
    cal = TREND_CALIBRATION.get(scale, {})
    age_txt = "—"
    if cal.get("window_end"):
        try:
            age_txt = f"{(pd.Timestamp(date_str) - pd.Timestamp(cal['window_end'])).days} 天"
        except Exception:
            age_txt = "—（窗口结束日无法解析，请检查 TREND_CALIBRATION）"

    if rates.get("n"):
        lines.extend([
            "",
            "### 阈值口径与实际切出",
            "",
            "> 名义占比 = 设计意图（2 : 4 : 4）；本池实际 = 这把尺**实际切出了什么**。",
            f"> 偏离超过 {DRIFT_WARN_PP:.0f}pp 标 ⚠️（**只标记，不改任何判定**）。",
            "> 池内分位口径下偏离主要来自**并列值**（业绩分是整数，`≥p80` 会连带同分票）。",
            "",
            "| 轴 | 档 | 切点 | 名义占比 | 本池实际 | 偏离 |",
            "| --- | --- | ---: | ---: | ---: | ---: |",
        ])
        rows = [
            ("趋势", "high_trend", f"≥{high:.4f}", 20.0, rates["trend_high"]),
            ("趋势", "mid_trend", f"≥{mid:.4f}", 40.0, rates["trend_mid"]),
            ("趋势", "low_trend", f"<{mid:.4f}", 40.0, rates["trend_low"]),
            ("业绩", "strong_fund", f"≥{thr.fund_strong:.0f}", 20.0, rates["fund_strong"]),
            ("业绩", "mid_fund", f"≥{thr.fund_mid:.0f}", 40.0, rates["fund_mid"]),
            ("业绩", "weak_fund", f"<{thr.fund_mid:.0f}", 40.0, rates["fund_weak"]),
        ]
        for axis, band, thr_txt, nom, act in rows:
            lines.append(
                f"| {axis} | {band} | {thr_txt} | {nom:.0f}% | {act:.1f}% | "
                f"{_drift_cell(act, nom)} |"
            )

        if rates["trend_unknown"] or rates["fund_unknown"]:
            lines.append(
                f"\n> ℹ️ 未定档：趋势 {rates['trend_unknown']:.1f}%、业绩 "
                f"{rates['fund_unknown']:.1f}%（缺失值，不计入上表分母之外的档位）。"
            )

        if thr.source == "pool_quantile" and thr.trend_quantiles and thr.fund_quantiles:
            src_txt = (
                f"- **切点来源**：`pool_quantile` · 池 n={thr.n_pool} · "
                f"数据日 {thr.as_of or '—'}\n"
                f"  - 趋势 p40={thr.trend_quantiles[0]:.4f} / p80={thr.trend_quantiles[1]:.4f}\n"
                f"  - 业绩 p40={thr.fund_quantiles[0]:.0f} / p80={thr.fund_quantiles[1]:.0f}"
            )
        else:
            src_txt = (
                f"- ⚠️ **切点来源**：`constant_fallback`（池样本不足）· "
                f"趋势 {thr.trend_mid:.2f}/{thr.trend_high:.2f} · "
                f"业绩 {thr.fund_mid:.0f}/{thr.fund_strong:.0f}"
            )

        lines.extend([
            "",
            src_txt,
            f"- 历史常量口径（**已降级为回退**）：{cal.get('source', '—')} · "
            f"窗口 {cal.get('window', '—')} · n={cal.get('n', '—')} · "
            f"距本次数据日 {age_txt}",
            "",
            "> 判读：**两轴同源（都取本池 p80/p40）是这张表可读的前提**。"
            "此前趋势轴取长样本分位（实际切 34.7%）、业绩轴取绝对分 80/50（实际切 19.7%），"
            "同一个 2×2 表里的两个「高」不是一回事 —— A 象限格子被系统性放大 **1.7 倍**，"
            "15 只「核心候选」里 8 只是破格进来的。",
        ])

    # --- L 标记：强业绩 · 趋势转机（2026-09-15 Kaka 拍板新增；独立标记，不动 A~G 门槛）---
    if "turnaround_flag" in df.columns:
        l_df = df[df["turnaround_flag"].astype(bool)].sort_values(
            "trend_pct", ascending=False
        )
        lines.extend([
            "",
            "## L 标记：强业绩 · 趋势转机（独立标记，**不是**象限）",
            "",
            f"> {TURNAROUND_DESC}",
            ">",
            f"> 门槛：`fund_side=strong_fund` ∧ `trend_side=mid_trend` ∧ 池内趋势百分位 ≥ "
            f"{TURNAROUND_TREND_PCT_MIN:.0f}%。共 **{len(l_df)}** 只。",
            ">",
            "> ★ 为什么单列而不并入 A：这批票（财务极强、趋势刚爬起来）确有左侧价值，",
            "> 但把它们塞进 A 需要把「高趋势」的线从池内 20% 放宽到 34.7% —— 那是"
            "**标签贬值**，",
            "> 会让「A = 核心候选」对所有人失效。**独立标记是信息增量，放宽门槛不是。**",
            "",
        ])
        if l_df.empty:
            lines.append("- （暂无）")
        else:
            for _, r in l_df.head(20).iterrows():
                lines.append(
                    _fmt_row(r)
                    + f" | 池内趋势 {r['trend_pct']:.1f}% | `{r['quadrant_label']}`"
                )

    lines.extend(["", "## A 象限：高趋势 + 高业绩（核心候选）", ""])
    a_df = df[df["quadrant_label"] == "A_core_trend_fund"].head(15)
    if a_df.empty:
        lines.append("- （暂无）")
    else:
        for _, r in a_df.iterrows():
            lines.append(_fmt_row(r))

    lines.extend(["", "## C 象限：高趋势 + 低业绩（警戒仓）", ""])
    c_df = df[df["quadrant_label"] == "C_trend_strong_fund_weak"]
    if c_df.empty:
        lines.append("- （暂无）")
    else:
        for _, r in c_df.iterrows():
            lines.append(_fmt_row(r))

    lines.extend(["", "## D/E 象限：中/低趋势 + 高业绩（长线观察）", ""])
    de_df = df[df["quadrant_label"].isin(["D_trend_mid_fund_strong", "E_trend_low_fund_strong"])]
    de_df = de_df.sort_values("fundamental_score", ascending=False).head(10)
    if de_df.empty:
        lines.append("- （暂无）")
    else:
        for _, r in de_df.iterrows():
            lines.append(_fmt_row(r) + f" | `{r['quadrant_label']}`")

    lines.extend(["", "## B 象限：高趋势 + 中等业绩（中间区）", ""])
    b_df = df[df["quadrant_label"] == "B_trend_strong_fund_mid"].head(10)
    if b_df.empty:
        lines.append("- （暂无）")
    else:
        for _, r in b_df.iterrows():
            lines.append(_fmt_row(r))

    return "\n".join(lines) + "\n"


def write_thresholds(
    df: pd.DataFrame, thr: QuadrantThresholds | None = None
) -> QuadrantThresholds:
    """落盘当日切点（JSON 快照 + 历史 CSV 累积）并对**切点漂移**告警。

    为什么要有落盘凭据（2026-09-15）：阈值此前是硬编码常量 + 注释里的一行自述，
    没有数据日戳、没有漂移守卫 ⇒ 主分换代后旧线打不到、A 象限结构性归零都**没人发现**，
    直到「看起来像市场没有核心票」引人起疑。落盘 + 告警把这类失效从「靠人偶然注意」
    变成「机器发现」。同日同源重复调用只保留一条（幂等）。
    """
    if thr is None:
        thr = _thr_from_df(df)
    payload = thr.to_dict()
    payload["rows"] = int(len(df))
    try:
        THR_JSON.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError as exc:
        print(
            f"[象限阈值] ⚠️ [SILENT-FAIL] 切点落盘失败（{exc}）"
            f"→ 明日无从对照漂移，请检查 output 目录可写性"
        )

    row = dict(payload)
    row.pop("nominal", None)  # dict 在 CSV 里会被写成字符串，审计读起来反而碍事
    row["trend_quantiles"] = (
        f"{thr.trend_quantiles[0]:.4f}/{thr.trend_quantiles[1]:.4f}"
        if thr.trend_quantiles
        else ""
    )
    row["fund_quantiles"] = (
        f"{thr.fund_quantiles[0]:.0f}/{thr.fund_quantiles[1]:.0f}"
        if thr.fund_quantiles
        else ""
    )

    prev = None
    try:
        if THR_HISTORY.exists():
            hist = pd.read_csv(THR_HISTORY, encoding="utf-8-sig")
            if len(hist):
                prev = hist.iloc[-1]
                same = (
                    str(thr.as_of or "")
                    and str(hist.iloc[-1].get("as_of") or "") == str(thr.as_of or "")
                    and str(hist.iloc[-1].get("source") or "") == thr.source
                )
                if same:  # 同日同源 → 覆盖，不重复累积
                    hist = hist.iloc[:-1]
            hist = pd.concat([hist, pd.DataFrame([row])], ignore_index=True)
        else:
            hist = pd.DataFrame([row])
        hist.to_csv(THR_HISTORY, index=False, encoding="utf-8-sig")
    except (OSError, ValueError) as exc:
        print(
            f"[象限阈值] ⚠️ 历史切点写入失败（{exc}）"
            f"→ 次日无法对照漂移（本次切点已落 JSON，判定不受影响）"
        )

    if prev is not None:
        try:
            d_t = abs(float(thr.trend_high) - float(prev["trend_high"]))
            d_f = abs(float(thr.fund_strong) - float(prev["fund_strong"]))
            if d_t > THR_DRIFT_WARN_TREND or d_f > THR_DRIFT_WARN_FUND:
                print(
                    f"[象限阈值] ⚠️ 切点较上期（{prev.get('as_of', '—')}）显著变动："
                    f"趋势 high Δ={d_t:+.4f}（告警阈 {THR_DRIFT_WARN_TREND}）、"
                    f"业绩 strong Δ={d_f:+.1f}（告警阈 {THR_DRIFT_WARN_FUND}）"
                    f" → 象限归属可能整体位移，请核对池构成是否变化"
                )
        except (KeyError, TypeError, ValueError) as exc:
            # 2026-09-15：原为静默 pass —— 守卫「切点漂移」的哨兵自己失效却无声，
            # 属于最典型的元级静默失效（兜底值不能「看起来正常」）。改为出声。
            print(
                f"[SILENT-FAIL] 切点漂移检测未执行（{type(exc).__name__}: {exc}）"
                f" → 本次**未做**跨期漂移校验，不能据此认为切点稳定；"
                f"若历史文件列结构有变，请核对 {THR_HISTORY.name}"
            )

    return thr


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    sig, fund = load_inputs()
    df = build_matrix(sig, fund)
    df.to_csv(OUT_CSV, index=False, encoding="utf-8-sig")
    OUT_MD.write_text(build_markdown(df), encoding="utf-8")
    thr = write_thresholds(df)

    print(f"CSV: {OUT_CSV}")
    print(f"Markdown: {OUT_MD}")
    print(f"合并 {len(df)} 行")
    for label in QUADRANT_LABELS:
        cnt = int((df["quadrant_label"] == label).sum())
        if cnt:
            print(f"  {label}: {cnt}")
    if "turnaround_flag" in df.columns:
        print(f"  L 强业绩·趋势转机: {int(df['turnaround_flag'].astype(bool).sum())}")

    summary = hit_rate_summary(df)
    if summary:
        print(f"  {summary}")
    print(f"  [象限阈值] 切点已落盘 {THR_JSON.name}（source={thr.source}）")


if __name__ == "__main__":
    main()
