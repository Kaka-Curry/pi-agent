# -*- coding: utf-8 -*-
"""
价格位置分层 + 主线检查 + 结构通过（selection-engine v1.3 · 流水线②→②.5→④结构）

为全池每只股票计算：
  - rng120 + bias_ma20 → 位置分层（低/中/高）
  - §2.5 主线检查（行业Top5 / 概念涨停Top10）
  - §2 结构通过（MA5>MA10 + 量比 + 资金流入天数）

依赖:
  - data/input_data_with_factors.csv（日线+因子）
  - output/recap/scores_all_{date}.csv（theme_tags等）
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
FACTORS_PATH = ROOT / "data" / "input_data_with_factors.csv"
SCORES_DIR = ROOT / "output" / "recap"
OUTPUT_JSON = ROOT / "output" / "position_layer.json"

# ── 阈值 ──────────────────────────────────────────────────────
RNG_LOW = 0.35
BIAS_LOW = -0.12
RNG_HIGH = 0.70
BIAS_HIGH = 0.12

STRUCT_VOL_RATIO = 0.90      # vol_ratio_5_20 >= 0.9 （熊市放宽）
STRUCT_MF_DAYS = 3           # 近5日主力净流入天数≥3
STRUCT_MF_MIN = 0            # 净流入>0视为流入日

MAINLINE_TOP_N_INDUSTRY = 5   # 行业涨幅Top5
MAINLINE_TOP_N_CONCEPT = 10   # 概念涨停Top10


# ── 数据加载 ──────────────────────────────────────────────────

def _load_factors_all() -> pd.DataFrame:
    """加载含因子的日线数据（全量）。"""
    df = pd.read_csv(FACTORS_PATH, parse_dates=["trade_date"], dtype={"ts_code": str})
    return df


def _load_scores_latest(as_of: str | None = None) -> pd.DataFrame:
    """加载最新 scores_all。"""
    if as_of:
        date_str = as_of.replace("-", "")
    else:
        files = sorted(SCORES_DIR.glob("scores_all_*.csv"))
        if not files:
            return pd.DataFrame()
        # 从最新文件提取日期
        fname = files[-1].stem
        date_str = fname.replace("scores_all_", "")[:8]

    path = SCORES_DIR / f"scores_all_{date_str}.csv"
    if path.exists():
        return pd.read_csv(path, dtype={"ts_code": str})
    # 尝试带时间戳的
    for p in sorted(SCORES_DIR.glob(f"scores_all_{date_str}_*.csv")):
        return pd.read_csv(str(p), dtype={"ts_code": str})
    # 回退：最新 scores_all（文件名日期可能是生成日而非行情日）
    files = sorted(SCORES_DIR.glob("scores_all_*.csv"))
    if files:
        return pd.read_csv(str(files[-1]), dtype={"ts_code": str})
    return pd.DataFrame()


# ── 位置分层 ──────────────────────────────────────────────────

def _compute_rng120(
    factors_df: pd.DataFrame, as_of: pd.Timestamp, codes: list[str],
) -> dict[str, float]:
    """
    对每只股票计算 rng120（120日区间位置）。
    rng120 = (close - low_120) / (high_120 - low_120)
    """
    cutoff = as_of - pd.Timedelta(days=200)  # 取约200日确保有120交易日
    hist = factors_df[
        (factors_df["trade_date"] <= as_of)
        & (factors_df["trade_date"] >= cutoff)
    ].copy()

    result: dict[str, float] = {}
    for code in codes:
        sub = hist[hist["ts_code"] == code].sort_values("trade_date").tail(130)
        if len(sub) < 60:  # 不足60日不计算
            result[code] = np.nan
            continue
        # 取120个交易日窗口
        sub = sub.tail(120)
        h120 = sub["high"].max()
        l120 = sub["low"].min()
        price = sub["close"].iloc[-1]
        rng = (price - l120) / (h120 - l120) if (h120 - l120) > 1e-8 else 0.5
        result[code] = round(float(rng), 4)
    return result


def classify_position(rng120: float, bias_ma20: float | None) -> str:
    """低 / 中 / 高。文档 §2"""
    if pd.isna(rng120) and bias_ma20 is None:
        return "中"
    if pd.notna(rng120) and rng120 <= RNG_LOW:
        return "低"
    if bias_ma20 is not None and bias_ma20 <= BIAS_LOW:
        return "低"
    if pd.notna(rng120) and rng120 >= RNG_HIGH:
        return "高"
    if bias_ma20 is not None and bias_ma20 >= BIAS_HIGH:
        return "高"
    return "中"


# ── 主线检查 §2.5 ────────────────────────────────────────────

def _compute_mainline(
    scores_df: pd.DataFrame,
) -> tuple[set[str], set[str]]:
    """
    从 scores_all 的 theme_tags + ret_10d 推断：
      - 行业Top5（按近10日池均涨幅排名）
      - 概念涨停Top10（按近N日涨停次数排名）
    返回 (top_industries, top_concepts) 主题标签集合。
    """
    df = scores_df.copy()
    df["theme_tags"] = df.get("theme_tags", "").fillna("").astype(str)
    df["ret_10d"] = pd.to_numeric(df.get("ret_10d", df.get("ret_5d", 0)), errors="coerce")

    # 按主题标签聚合计算涨幅
    theme_returns: dict[str, list[float]] = {}
    theme_limitups: dict[str, int] = {}
    ret_1d = pd.to_numeric(df.get("ret_1d", 0), errors="coerce")

    for _, row in df.iterrows():
        tags = str(row["theme_tags"])
        if not tags or tags == "nan":
            continue
        for t in tags.split("、"):
            t = t.strip()
            if not t:
                continue
            # 涨幅
            r10 = row.get("ret_10d")
            if pd.notna(r10):
                theme_returns.setdefault(t, []).append(float(r10))
            # 涨停计数（近1日涨停即算一次——简化，实际需要逐日）
            r1 = row.get("ret_1d")
            if pd.notna(r1) and float(r1) >= 0.095:
                theme_limitups[t] = theme_limitups.get(t, 0) + 1

    # 行业Top5（按池均涨幅）
    avg_returns = {
        t: np.mean(v) for t, v in theme_returns.items() if len(v) >= 2
    }
    top_industries = set(
        sorted(avg_returns, key=avg_returns.get, reverse=True)[:MAINLINE_TOP_N_INDUSTRY]
    )

    # 概念涨停Top10
    top_concepts = set(
        sorted(theme_limitups, key=theme_limitups.get, reverse=True)[:MAINLINE_TOP_N_CONCEPT]
    )

    if not top_industries and not top_concepts:
        # fallback: 按theme频率前10
        freq = df["theme_tags"].str.split("、", expand=True).stack().value_counts()
        top_industries = set(freq.head(10).index.tolist())

    return top_industries, top_concepts


def check_mainline(
    theme_tags: str, top_industries: set[str], top_concepts: set[str],
) -> tuple[bool, str]:
    """
    检查单只股票是否通过主线检查。
    返回 (is_pass, reason)
    """
    tags = set(t.strip() for t in str(theme_tags).split("、") if t.strip() and t.strip() != "nan")
    if not tags:
        return False, "无theme_tags"
    in_industry = bool(tags & top_industries)
    in_concept = bool(tags & top_concepts)
    if in_industry:
        return True, f"行业Top5({'/'.join(tags & top_industries)})"
    if in_concept:
        return True, f"概念涨停Top10({'/'.join(tags & top_concepts)})"
    return False, f"均不在主线（行业Top5/概念涨停Top10）"


# ── 结构通过 §2 ──────────────────────────────────────────────

def _compute_structure(
    factors_df: pd.DataFrame,
    as_of: pd.Timestamp,
    code: str,
) -> dict[str, Any]:
    """
    检查股票的结构通过（3选2）：
      1. 收盘>MA20 且 MA5>MA10
      2. 量比 vol_ratio_5_20 >= 0.9（熊市放宽）
      3. 近5日主力净流入天数≥3
    返回 {pass_count, conditions, structure_pass}
    """
    sub = factors_df[
        (factors_df["ts_code"] == code)
        & (factors_df["trade_date"] <= as_of)
    ].sort_values("trade_date").tail(10)

    if len(sub) < 2:
        return {"pass_count": 0, "conditions": [], "structure_pass": False}

    row = sub.iloc[-1]
    passed: list[str] = []

    # 1. 均线：收盘>MA20 且 MA5>MA10
    # 需要MA10——没有的话从close计算
    ma10 = sub["close"].rolling(10).mean().iloc[-1] if len(sub) >= 10 else None
    ma20 = row.get("ma20")
    ma5 = row.get("ma5")
    close = row.get("close")

    cond1 = (
        pd.notna(close) and pd.notna(ma20) and pd.notna(ma5)
        and pd.notna(ma10) and close > ma20 and ma5 > ma10
    )
    if cond1:
        passed.append("均线:MA5>MA10且>MA20")

    # 2. 量比：vol_ratio_5_20 >= 0.9（熊市放宽）
    vr = row.get("vol_ratio_5_20")
    cond2 = pd.notna(vr) and float(vr) >= STRUCT_VOL_RATIO
    if cond2:
        passed.append(f"量比:{float(vr):.2f}>={STRUCT_VOL_RATIO}")

    # 3. 主力净流入天数≥3（近5日）
    mf_vals = pd.to_numeric(sub.tail(5).get("net_mf_amount", pd.Series([0]*5)), errors="coerce")
    mf_positive_days = int((mf_vals.fillna(0) > 0).sum())
    cond3 = mf_positive_days >= STRUCT_MF_DAYS
    if cond3:
        passed.append(f"主力净流入{mf_positive_days}天>={STRUCT_MF_DAYS}")
    elif mf_vals.isna().all():
        # 无数据则标证据不足，不计为通过
        pass

    return {
        "pass_count": len(passed),
        "conditions": passed,
        "structure_pass": len(passed) >= 2,
    }


# ── 主函数 ────────────────────────────────────────────────────

def compute_position_layer(
    as_of: str | None = None,
) -> dict[str, Any]:
    """
    执行流水线②→②.5→④结构，为全池每只股票计算位置+主线+结构。
    返回可供 pipeline 直接使用的字典。
    """
    factors_df = _load_factors_all()
    scores_df = _load_scores_latest(as_of)

    if scores_df.empty:
        return {"error": "无 scores_all 数据", "stocks": []}

    if as_of is None:
        as_of_dt = factors_df["trade_date"].max()
    else:
        as_of_dt = pd.to_datetime(as_of)

    codes = scores_df["ts_code"].tolist()

    # ── 计算 rng120 ──
    rng_map = _compute_rng120(factors_df, as_of_dt, codes)

    # ── 计算主线 ──
    top_industries, top_concepts = _compute_mainline(scores_df)

    # ── 逐票处理 ──
    stock_results = []
    for _, row in scores_df.iterrows():
        code = row["ts_code"]
        name = row.get("name", "")
        rng = rng_map.get(code, np.nan)
        bias = row.get("bias_ma20")
        if pd.notna(bias):
            bias = float(bias)

        # 位置
        tier = classify_position(rng, bias)

        # 主线
        theme = str(row.get("theme_tags", ""))
        ml_pass, ml_reason = check_mainline(theme, top_industries, top_concepts)

        # 结构通过
        struct = _compute_structure(factors_df, as_of_dt, code)

        stock_results.append({
            "code": code,
            "name": name,
            "rng120": rng if pd.notna(rng) else None,
            "bias_ma20": bias,
            "position_tier": tier,
            "mainline_pass": ml_pass,
            "mainline_reason": ml_reason,
            "structure_pass": struct["structure_pass"],
            "structure_passed": struct["conditions"],
            "structure_count": struct["pass_count"],
        })

    return {
        "as_of": as_of_dt.strftime("%Y-%m-%d"),
        "n_stocks": len(stock_results),
        "top_industries": list(top_industries),
        "top_concepts": list(top_concepts),
        "stocks": stock_results,
    }


def save_position_layer(data: dict[str, Any]) -> Path:
    """保存到 JSON。"""
    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_JSON.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return OUTPUT_JSON


def format_position_summary(data: dict[str, Any]) -> str:
    """格式化摘要。"""
    stocks = data.get("stocks", [])
    counts: dict[str, int] = {"低": 0, "中": 0, "高": 0}
    for s in stocks:
        counts[s["position_tier"]] = counts.get(s["position_tier"], 0) + 1

    ml_pass = sum(1 for s in stocks if s["mainline_pass"])
    sp_pass = sum(1 for s in stocks if s["structure_pass"])

    lines = [
        f"### 📐 位置分层 · {data['as_of']}",
        "",
        f"**全池 {data['n_stocks']} 只** ｜ 低 {counts['低']} / 中 {counts['中']} / 高 {counts['高']}",
        f"**主线通过** {ml_pass} 只 ｜ **结构通过** {sp_pass} 只",
        "",
    ]

    # 按角色分布
    lines.append("**位置分布明细（仅主线通过个股）**")
    lines.append("")
    lines.append("| 代码 | 名称 | 位置 | rng120 | bias_ma20 | 主线 | 结构 |")
    lines.append("|------|------|------|--------|-----------|------|------|")
    for s in stocks:
        if s["mainline_pass"]:
            rng_s = f"{s['rng120']:.1%}" if s["rng120"] is not None else "—"
            bias_s = f"{s['bias_ma20']:.2%}" if s["bias_ma20"] is not None else "—"
            ml_emoji = "✅" if s["mainline_pass"] else "❌"
            sp_emoji = "✅" if s["structure_pass"] else "❌"
            lines.append(
                f"| {s['code']} | {s['name']} | {s['position_tier']} | "
                f"{rng_s} | {bias_s} | {ml_emoji} | {sp_emoji} |"
            )

    return "\n".join(lines)


if __name__ == "__main__":
    data = compute_position_layer()
    print(format_position_summary(data))
    save_position_layer(data)
