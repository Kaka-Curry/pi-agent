# -*- coding: utf-8 -*-
"""
高分 vs 低分 表现对比（按日分组等权收益，统计 score_v2 排名有效性）。

数据来源（可改脚本顶部常量）：
  - 主：output/signal_demo_all.csv（横截面快照或多日面板）
  - 若主文件交易日过少，自动回退：data/input_data_with_factors.csv
    + 现有 scoring.score_panel_by_date（与回测引擎一致，不改 signal_demo.py）

运行：
  cd adaptive_factor_search
  python analyze_score_group_perf.py

输出：
  - output/score_group_perf_timeseries.csv
  - output/score_group_perf_report.md
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from scoring_config import PRIMARY_SCORE_COL
from universe import CANDIDATE_STOCKS, STOCK_NAME_MAP

ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / "output"

SIGNAL_CSV_PATH = OUTPUT_DIR / "signal_demo_all.csv"
PANEL_FALLBACK_PATH = ROOT / "data" / "input_data_with_factors.csv"
MIN_SIGNAL_DATES_USE_PRIMARY = 15

N_DAYS = 60
RECENT_WINDOW = 20
SCORE_COL = PRIMARY_SCORE_COL

RET_CANDIDATES = ("ret_1d", "daily_ret", "pct_change", "return_1d")

OUTPUT_TS = OUTPUT_DIR / "score_group_perf_timeseries.csv"
OUTPUT_MD = OUTPUT_DIR / "score_group_perf_report.md"

POOL_CODES = {c for c, _ in CANDIDATE_STOCKS}


def _parse_dates(series: pd.Series) -> pd.Series:
    s = series.astype(str).str.strip()
    if s.str.match(r"^\d{8}$").any():
        return pd.to_datetime(s, format="%Y%m%d", errors="coerce")
    return pd.to_datetime(s, errors="coerce")


def _pick_ret_column(df: pd.DataFrame) -> str | None:
    for c in RET_CANDIDATES:
        if c in df.columns and df[c].notna().any():
            return c
    return None


def _attach_ret_1d(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    ret_col = _pick_ret_column(out)
    if ret_col:
        out["ret_1d"] = pd.to_numeric(out[ret_col], errors="coerce")
        return out

    if "close" not in out.columns:
        raise ValueError("缺少日收益列且无 close，无法计算 ret_1d")

    out = out.sort_values(["ts_code", "trade_date"])
    out["ret_1d"] = out.groupby("ts_code")["close"].pct_change()
    return out


def _load_signal_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"未找到信号 CSV: {path}")
    df = pd.read_csv(path, encoding="utf-8-sig")
    df.columns = [c.lstrip("\ufeff") for c in df.columns]
    if "trade_date" not in df.columns or "ts_code" not in df.columns:
        raise ValueError(f"{path} 需含 trade_date、ts_code 列")
    df["trade_date"] = _parse_dates(df["trade_date"])
    df["ts_code"] = df["ts_code"].astype(str)
    if "name" not in df.columns:
        df["name"] = df["ts_code"].map(STOCK_NAME_MAP)
    if SCORE_COL not in df.columns:
        df[SCORE_COL] = np.nan
    df[SCORE_COL] = pd.to_numeric(df[SCORE_COL], errors="coerce")
    if "close" in df.columns:
        df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df = df[df["trade_date"].notna()].copy()
    return df


def _load_panel_fallback(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"回退面板不存在: {path}")
    df = pd.read_csv(path, encoding="utf-8-sig")
    df.columns = [c.lstrip("\ufeff") for c in df.columns]
    df["trade_date"] = _parse_dates(df["trade_date"])
    df["ts_code"] = df["ts_code"].astype(str)
    df = df[df["ts_code"].isin(POOL_CODES)].copy()
    df = df[df["trade_date"].notna()].copy()

    from backtest_engine import prepare_scored_panel

    scored = prepare_scored_panel(df)
    cols = ["trade_date", "ts_code", "close", "daily_ret", SCORE_COL]
    cols = [c for c in cols if c in scored.columns]
    out = scored[cols].copy()
    out["name"] = out["ts_code"].map(STOCK_NAME_MAP)
    out = out.rename(columns={"daily_ret": "ret_1d"})
    return out


def load_panel() -> tuple[pd.DataFrame, str]:
    primary_note = f"主文件 {SIGNAL_CSV_PATH.name}"
    try:
        sig = _load_signal_csv(SIGNAL_CSV_PATH)
    except FileNotFoundError:
        sig = pd.DataFrame()

    n_dates = sig["trade_date"].nunique() if not sig.empty else 0
    if n_dates >= MIN_SIGNAL_DATES_USE_PRIMARY:
        sig = sig[sig["ts_code"].isin(POOL_CODES)].copy()
        return _attach_ret_1d(sig), primary_note

    if PANEL_FALLBACK_PATH.exists():
        panel = _load_panel_fallback(PANEL_FALLBACK_PATH)
        note = (
            f"{primary_note} 仅 {n_dates} 个交易日，"
            f"已回退 {PANEL_FALLBACK_PATH.name} + score_panel_by_date"
        )
        return panel, note

    if sig.empty:
        raise FileNotFoundError(
            f"无可用数据：{SIGNAL_CSV_PATH} 缺失且未配置有效回退面板。"
        )
    return _attach_ret_1d(sig), f"{primary_note}（仅 {n_dates} 日，结果仅供参考）"


def _assign_group_labels(scores: pd.Series) -> pd.Series:
    valid = scores.dropna()
    n = len(valid)
    labels = pd.Series(index=scores.index, dtype=object)
    if n == 0:
        return labels

    order = valid.sort_values(ascending=False).index.tolist()
    if n < 9:
        high_set = set(order[: min(3, n)])
        low_set = set(order[max(0, n - 3) :])
    else:
        t = n // 3
        high_set = set(order[:t])
        low_set = set(order[-t:])

    for idx in order:
        if idx in high_set:
            labels.loc[idx] = "high"
        elif idx in low_set:
            labels.loc[idx] = "low"
        else:
            labels.loc[idx] = "mid"
    return labels


def build_daily_group_returns(df: pd.DataFrame, dates: list) -> pd.DataFrame:
    rows: list[dict] = []
    daily_counts: list[int] = []

    for dt in dates:
        day = df[df["trade_date"] == dt].copy()
        day = day.dropna(subset=[SCORE_COL])
        n = len(day)
        daily_counts.append(n)
        if n == 0:
            rows.append(
                {
                    "trade_date": dt,
                    "high_group_return": np.nan,
                    "mid_group_return": np.nan,
                    "low_group_return": np.nan,
                    "equal_weight_return": np.nan,
                    "n_stocks": 0,
                }
            )
            continue

        day["group"] = _assign_group_labels(day[SCORE_COL])
        rets = day.dropna(subset=["ret_1d"])

        def mean_ret(g: str) -> float:
            sub = rets[rets["group"] == g]["ret_1d"]
            return float(sub.mean()) if len(sub) else np.nan

        rows.append(
            {
                "trade_date": dt,
                "high_group_return": mean_ret("high"),
                "mid_group_return": mean_ret("mid"),
                "low_group_return": mean_ret("low"),
                "equal_weight_return": float(rets["ret_1d"].mean()) if len(rets) else np.nan,
                "n_stocks": n,
            }
        )

    ts = pd.DataFrame(rows)
    for col, nav in [
        ("high_group_return", "nav_high"),
        ("mid_group_return", "nav_mid"),
        ("low_group_return", "nav_low"),
        ("equal_weight_return", "nav_equal"),
    ]:
        r = ts[col].fillna(0.0)
        ts[nav] = (1.0 + r).cumprod()
    return ts


def _total_return(nav: pd.Series) -> float:
    if nav.empty:
        return float("nan")
    return float(nav.iloc[-1] - 1.0)


def _simple_annualized(total_ret: float, n_days: int) -> float:
    if n_days <= 0 or not np.isfinite(total_ret):
        return float("nan")
    return float((1.0 + total_ret) ** (252.0 / n_days) - 1.0)


def _max_drawdown(nav: pd.Series) -> float:
    if nav.empty:
        return float("nan")
    peak = nav.cummax()
    dd = nav / peak - 1.0
    return float(dd.min())


def _win_rate(returns: pd.Series) -> float:
    r = returns.dropna()
    if len(r) == 0:
        return float("nan")
    return float((r > 0).sum() / len(r))


def _fmt_pct(x: float) -> str:
    if not np.isfinite(x):
        return "N/A"
    return f"{x * 100:.2f}%"


def build_report(
    ts: pd.DataFrame,
    *,
    data_source: str,
    start: pd.Timestamp,
    end: pd.Timestamp,
    n_days: int,
    avg_n: float,
    recent_n: int,
) -> str:
    recent = ts.tail(recent_n)
    rh = recent["high_group_return"]
    rl = recent["low_group_return"]
    low_beats_high = int((rl > rh).sum())
    high_wr = _win_rate(rh)
    low_wr = _win_rate(rl)

    tr_h = _total_return(ts["nav_high"])
    tr_m = _total_return(ts["nav_mid"])
    tr_l = _total_return(ts["nav_low"])
    tr_e = _total_return(ts["nav_equal"])
    ann_h = _simple_annualized(tr_h, n_days)
    mdd_h = _max_drawdown(ts["nav_high"])

    beat_equal = tr_h > tr_e if np.isfinite(tr_h) and np.isfinite(tr_e) else False
    low_worse = tr_l < tr_h if np.isfinite(tr_l) and np.isfinite(tr_h) else False

    if beat_equal and low_worse:
        overview = "高分组总收益高于等权基准，且低分组明显弱于高分组，score_v2 分层在近期样本内仍有一定区分度。"
    elif beat_equal:
        overview = "高分组略优于等权，但低分组相对高分组差距不够稳定，需结合近端窗口观察。"
    elif low_beats_high >= recent_n // 2:
        overview = "近端多次出现低分组跑赢高分组，需警惕 score_v2 短期失效或风格切换。"
    else:
        overview = "高分组相对等权优势不明显，分层有效性偏弱，宜降低对排名的绝对信任。"

    if low_beats_high >= max(3, recent_n // 3):
        recent_style = (
            f"近 {recent_n} 日中有 {low_beats_high} 日低分组收益高于高分组，"
            "更像阶段性风格偏向低分/博弈，而非单日噪音。"
        )
    elif low_beats_high > 0:
        recent_style = (
            f"近 {recent_n} 日仅 {low_beats_high} 日低分>高分，"
            "多为个别情绪日，整体仍以高分组占优或胶着。"
        )
    else:
        recent_style = f"近 {recent_n} 日低分组未跑赢高分组，短期未出现明显「高分失效」。"

    c1 = (
        "高分选股逻辑整体仍有一定效：维持主系统，按象限与规则层配仓即可。"
        if beat_equal and tr_h - tr_l > 0.02
        else "高分逻辑区分度有限：主系统可继续用，但勿过度依赖 score_v2 绝对名次。"
    )
    c2 = (
        "可为「低分高弹」单独设极小试错仓，与主仓隔离。"
        if low_beats_high >= 3 and tr_l > tr_h * 0.5
        else "暂不必为低分短线单独开仓系统，除非连续多周低分>高分。"
    )
    c3 = (
        "近期不必改主系统打分，仅调整预期：高位票守纪律、低分票不追高。"
        if not (low_beats_high >= recent_n // 2)
        else "短期可不改公式，但应下调高分加仓力度，等分层恢复再恢复节奏。"
    )

    return f"""# 高分 vs 低分 表现对比报告

## 时间区间与样本
- 数据来源：{data_source}
- 回测区间：{start.strftime('%Y-%m-%d')} ~ {end.strftime('%Y-%m-%d')}
- 总交易日数：{n_days}
- 平均每日有 score 的样本数：{avg_n:.1f}
- 分组字段：{SCORE_COL}（每日横截面三分位；样本<9 只时改为前3/后3）

## 组合表现概览
- **高分组**：总收益 {_fmt_pct(tr_h)}，年化(简单) {_fmt_pct(ann_h)}，最大回撤 {_fmt_pct(mdd_h)}
- **中分组**：总收益 {_fmt_pct(tr_m)}
- **低分组**：总收益 {_fmt_pct(tr_l)}
- **等权基准**：总收益 {_fmt_pct(tr_e)}
- {overview}

## 最近一段时间的风格情况（近 {recent_n} 个交易日）
- 高分组日胜率：{_fmt_pct(high_wr)}（收益>0 的天数占比）
- 低分组日胜率：{_fmt_pct(low_wr)}
- 低分组单日收益 > 高分组的天数：**{low_beats_high}** / {len(recent)}
- {recent_style}

## 简短结论
1. {c1}
2. {c2}
3. {c3}

---
> 生成说明：纯统计脚本，未修改 signal_demo / 打分主流程。明细见 `score_group_perf_timeseries.csv`。
"""


def main() -> None:
    print("analyze_score_group_perf.py")
    print(f"  主 CSV: {SIGNAL_CSV_PATH}")
    print(f"  近 {N_DAYS} 交易日 | 近端窗口 {RECENT_WINDOW} 日")

    panel, data_source = load_panel()
    panel = panel.sort_values(["trade_date", "ts_code"]).reset_index(drop=True)

    all_dates = sorted(panel["trade_date"].dropna().unique())
    if not all_dates:
        raise SystemExit("无有效 trade_date")

    use_dates = all_dates[-N_DAYS:] if len(all_dates) > N_DAYS else all_dates
    sub = panel[panel["trade_date"].isin(use_dates)].copy()

    ts = build_daily_group_returns(sub, use_dates)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_cols = [
        "trade_date",
        "high_group_return",
        "mid_group_return",
        "low_group_return",
        "equal_weight_return",
        "nav_high",
        "nav_mid",
        "nav_low",
        "nav_equal",
    ]
    ts[out_cols].to_csv(OUTPUT_TS, index=False, encoding="utf-8-sig")

    avg_n = float(sub.groupby("trade_date")["ts_code"].count().mean())
    report = build_report(
        ts,
        data_source=data_source,
        start=pd.Timestamp(use_dates[0]),
        end=pd.Timestamp(use_dates[-1]),
        n_days=len(use_dates),
        avg_n=avg_n,
        recent_n=min(RECENT_WINDOW, len(ts)),
    )
    OUTPUT_MD.write_text(report, encoding="utf-8")

    print(f"\n数据来源: {data_source}")
    print(f"区间: {use_dates[0].strftime('%Y-%m-%d')} ~ {use_dates[-1].strftime('%Y-%m-%d')} ({len(use_dates)} 日)")
    print(
        f"总收益 高/等权/低: {_fmt_pct(_total_return(ts['nav_high']))} / "
        f"{_fmt_pct(_total_return(ts['nav_equal']))} / {_fmt_pct(_total_return(ts['nav_low']))}"
    )
    recent = ts.tail(min(RECENT_WINDOW, len(ts)))
    lbh = int((recent["low_group_return"] > recent["high_group_return"]).sum())
    print(f"近 {len(recent)} 日 低分>高分: {lbh} 天")
    print(f"已写入:\n  {OUTPUT_TS}\n  {OUTPUT_MD}")


if __name__ == "__main__":
    main()
