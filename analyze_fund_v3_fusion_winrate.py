# -*- coding: utf-8 -*-
"""
融合得分排名胜率快测（正式改动前验证）。

对比：
  - score_v2（技术基线）
  - fundamental_score（现行财务）
  - fundamental_score_v3（提案财务 v3）
  - 融合分（技术 + 财务 v3 [+ 瓶颈加分]）
  - 风险标签过滤版（1年涨幅 → 等回调降权）

依赖：
  - data/input_data_with_factors.csv
  - Tushare token（拉取/刷新 output/fundamental_history_panel.csv）

运行：
  cd adaptive_factor_search
  python analyze_fund_v3_fusion_winrate.py

输出：
  - output/fund_v3_fusion_winrate_report.md
  - output/fundamental_history_panel.csv（缓存）
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import numpy as np
import pandas as pd
import tushare as ts

from backtest_engine import prepare_scored_panel
from fetch_pool_fundamentals import calc_fundamental_score
from fundamental_scoring_v3 import (
    FUND_V3_BOTTLENECK_MAX,
    FUND_V3_TOTAL_MAX,
    calc_fundamental_score_v3,
    calc_fundamental_score_v3_base,
    risk_entry_tag,
)
from scoring_config import PRIMARY_ELIGIBLE_COL, PRIMARY_SCORE_COL
from storage_watchlist import LONG_HOLD_META
from universe import CANDIDATE_STOCKS

ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / "output"
PRICES_PATH = ROOT / "data" / "input_data_with_factors.csv"
FUND_CACHE = OUTPUT_DIR / "fundamental_history_panel.csv"
OUT_MD = OUTPUT_DIR / "fund_v3_fusion_winrate_report.md"

API_SLEEP_SEC = 0.35
# A 股约 252 个交易日 ≈ 一年；评估截止日为「最新交易日 - max(FWD_DAYS)」（保留前瞻收益）
EVAL_DAYS = 252
TOP_N = 10
FWD_DAYS = (3, 5, 10)
MIN_POOL = 15

FINA_FIELDS = (
    "ts_code,end_date,ann_date,roe,grossprofit_margin,netprofit_margin,debt_to_assets,"
    "tr_yoy,or_yoy,netprofit_yoy,ocf_to_profit,rd_exp,fcff"
)


def init_pro():
    token = os.environ.get("TUSHARE_TOKEN")
    token_path = ROOT / "tushare_token.txt"
    if not token and token_path.exists():
        token = token_path.read_text(encoding="utf-8").strip()
    if not token:
        raise RuntimeError("需要 TUSHARE_TOKEN 或 tushare_token.txt")
    return ts.pro_api(token)


def _parse_date(s) -> pd.Timestamp:
    if pd.isna(s):
        return pd.NaT
    txt = str(s).split(".")[0]
    if len(txt) == 8 and txt.isdigit():
        return pd.to_datetime(txt, format="%Y%m%d", errors="coerce")
    return pd.to_datetime(txt, errors="coerce")


def bottleneck_bonus_map() -> dict[str, float]:
    out: dict[str, float] = {}
    for code, meta in LONG_HOLD_META.items():
        layer = str(meta.get("layer", "")).upper()
        if layer.startswith("L1") or layer.startswith("L2") or layer.startswith("L3"):
            out[code] = FUND_V3_BOTTLENECK_MAX
        elif layer.startswith("L5") or layer.startswith("L6"):
            out[code] = 12.0
        elif "设备" in layer:
            out[code] = 8.0
    return out


def _normalize_fund_history(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out.columns = [c.lstrip("\ufeff") for c in out.columns]
    out["ann_date"] = out["ann_date"].map(_parse_date)
    out["end_date"] = out["end_date"].map(_parse_date)
    if "revenue_yoy" not in out.columns:
        out["revenue_yoy"] = pd.to_numeric(out.get("tr_yoy", out.get("or_yoy")), errors="coerce")
    for col in (
        "roe",
        "grossprofit_margin",
        "netprofit_margin",
        "debt_to_assets",
        "revenue_yoy",
        "netprofit_yoy",
        "ocf_to_profit",
        "rd_exp",
        "fcff",
    ):
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce")
    return out


def fetch_fundamental_history(force: bool = False) -> pd.DataFrame:
    if FUND_CACHE.exists() and not force:
        return _normalize_fund_history(pd.read_csv(FUND_CACHE, encoding="utf-8-sig"))

    pro = init_pro()
    rows: list[pd.DataFrame] = []
    codes = [c for c, _ in CANDIDATE_STOCKS]
    print(f"拉取 fina_indicator 历史：{len(codes)} 只 …")
    for i, code in enumerate(codes, 1):
        try:
            raw = pro.fina_indicator(ts_code=code, start_date="20190101", fields=FINA_FIELDS)
        except Exception as exc:
            print(f"  warning {code}: {exc}")
            raw = pd.DataFrame()
        time.sleep(API_SLEEP_SEC)
        if raw is None or raw.empty:
            continue
        raw = raw.copy()
        raw["ann_date"] = raw["ann_date"].map(_parse_date)
        raw["end_date"] = raw["end_date"].map(_parse_date)
        raw["revenue_yoy"] = pd.to_numeric(raw.get("tr_yoy", raw.get("or_yoy")), errors="coerce")
        for col in (
            "roe",
            "grossprofit_margin",
            "netprofit_margin",
            "debt_to_assets",
            "netprofit_yoy",
            "ocf_to_profit",
            "rd_exp",
            "fcff",
        ):
            if col in raw.columns:
                raw[col] = pd.to_numeric(raw[col], errors="coerce")
        rows.append(raw)
        if i % 20 == 0:
            print(f"  … {i}/{len(codes)}")

    if not rows:
        raise RuntimeError("未拉到任何财务历史，请检查 Tushare token / 积分")

    df = _normalize_fund_history(pd.concat(rows, ignore_index=True))
    df = df.dropna(subset=["ts_code", "end_date"])
    df = df.sort_values(["ts_code", "end_date", "ann_date"])
    df = df.drop_duplicates(["ts_code", "end_date"], keep="last")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(FUND_CACHE, index=False, encoding="utf-8-sig")
    print(f"已缓存 {FUND_CACHE} ({len(df)} 行)")
    return df


def enrich_fundamental_features(hist: pd.DataFrame) -> pd.DataFrame:
    parts = []
    for _, g in hist.groupby("ts_code"):
        g = g.sort_values("end_date").copy()
        g["revenue_yoy_accel"] = g["revenue_yoy"].diff()
        g["grossprofit_margin_delta"] = g["grossprofit_margin"].diff()
        g["roe_delta"] = g["roe"].diff()
        g["debt_to_assets_delta"] = g["debt_to_assets"].diff()
        # fina_indicator 无 revenue 字段时用 rd_exp 绝对值作研发代理（横截面再分位）
        rd = pd.to_numeric(g["rd_exp"], errors="coerce")
        g["rd_intensity"] = rd.clip(lower=0)
        # fill_method=None：缺季保持 NA，不要 pad 成 0% 同比（pandas 3 默认 pad 已弃用）
        g["rd_exp_yoy"] = rd.pct_change(fill_method=None) * 100.0
        ocf_ok = (g["ocf_to_profit"] >= 0.8).astype(float)
        g["ocf_match_ratio_3y"] = ocf_ok.rolling(12, min_periods=4).mean()
        rd_i = g["rd_intensity"]
        g["rd_intensity_persist"] = (rd_i >= rd_i.shift(1)).rolling(4, min_periods=2).mean()
        parts.append(g)
    return pd.concat(parts, ignore_index=True)


def build_pit_fundamental_panel(hist: pd.DataFrame, trade_dates: list[pd.Timestamp]) -> pd.DataFrame:
    h = hist.dropna(subset=["ann_date"]).copy()
    h = h.sort_values(["ts_code", "ann_date", "end_date"])
    rows = []
    for dt in trade_dates:
        snap = h[h["ann_date"] <= dt]
        if snap.empty:
            continue
        latest = snap.sort_values(["ts_code", "ann_date", "end_date"]).groupby("ts_code").tail(1)
        rows.append(latest.assign(trade_date=dt))
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


def score_fundamentals_cross_section(pit: pd.DataFrame, bn_map: dict[str, float]) -> pd.DataFrame:
    out = pit.copy()
    out["roe_pct"] = out.groupby("trade_date")["roe"].rank(pct=True, method="average")
    out["rd_intensity_pct"] = out.groupby("trade_date")["rd_intensity"].rank(pct=True, method="average")
    rows = []
    for _, r in out.iterrows():
        row = r.to_dict()
        row.update(calc_fundamental_score_v3_base(row))
        bonus = bn_map.get(str(r["ts_code"]), 0.0)
        row["bottleneck_bonus"] = bonus
        row["fundamental_score_v3"] = calc_fundamental_score_v3(row, bottleneck_bonus=bonus)
        row["fundamental_score_legacy"] = calc_fundamental_score(row)
        rows.append(row)
    return pd.DataFrame(rows)


def load_price_panel() -> pd.DataFrame:
    df = pd.read_csv(PRICES_PATH, encoding="utf-8-sig")
    df.columns = [c.lstrip("\ufeff") for c in df.columns]
    df["trade_date"] = pd.to_datetime(df["trade_date"].astype(str), errors="coerce")
    df["ts_code"] = df["ts_code"].astype(str)
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    pool = {c for c, _ in CANDIDATE_STOCKS}
    df = df[df["ts_code"].isin(pool)].copy()
    df = df.sort_values(["ts_code", "trade_date"])
    df["ret_250d"] = df.groupby("ts_code")["close"].pct_change(250)
    return df


def attach_forward_returns(
    panel: pd.DataFrame,
    prices: pd.DataFrame,
    fwd_days: tuple[int, ...] | None = None,
) -> pd.DataFrame:
    px = prices[["trade_date", "ts_code", "close"]].copy()
    out = panel.copy()
    horizons = FWD_DAYS if fwd_days is None else fwd_days
    for n in horizons:
        col = f"fwd_ret_{n}d"
        px[f"close_fwd_{n}"] = px.groupby("ts_code")["close"].shift(-n)
        px[col] = px[f"close_fwd_{n}"] / px["close"] - 1.0
        out = out.merge(px[["trade_date", "ts_code", col]], on=["trade_date", "ts_code"], how="left")
    return out


def build_fusion_scores(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    v2 = pd.to_numeric(out[PRIMARY_SCORE_COL], errors="coerce")
    fund_legacy = pd.to_numeric(out["fundamental_score_legacy"], errors="coerce") / 100.0
    fund_v3 = pd.to_numeric(out["fundamental_score_v3"], errors="coerce") / FUND_V3_TOTAL_MAX

    out["score_fund_legacy_norm"] = fund_legacy
    out["score_fund_v3_norm"] = fund_v3
    out["score_fusion_40_60"] = 0.4 * v2 + 0.6 * fund_v3
    out["score_fusion_30_70"] = 0.3 * v2 + 0.7 * fund_v3
    out["score_fusion_fund_primary"] = 0.25 * v2 + 0.75 * fund_v3
    out["score_fusion_with_bn"] = 0.35 * v2 + 0.65 * fund_v3

    if "ret_250d" in out.columns and out["ret_250d"].notna().any():
        hot_thr = out.groupby("trade_date")["ret_250d"].transform(lambda s: s.quantile(0.80))
        out["risk_tag"] = [
            risk_entry_tag(r, hot_q=hq) if pd.notna(r) and pd.notna(hq) else "unknown"
            for r, hq in zip(out["ret_250d"], hot_thr)
        ]
        penalty = np.where(out["risk_tag"] == "wait_pullback", -0.08, 0.0)
        out["score_fusion_risk_adj"] = out["score_fusion_40_60"] + penalty
    else:
        out["risk_tag"] = "unknown"
        out["score_fusion_risk_adj"] = out["score_fusion_40_60"]
    return out


VARIANTS = [
    ("score_v2 技术基线", PRIMARY_SCORE_COL),
    ("fund_legacy 现行财务", "score_fund_legacy_norm"),
    ("fund_v3 提案财务", "score_fund_v3_norm"),
    ("融合 40/60 (v2+v3)", "score_fusion_40_60"),
    ("融合 30/70 (v2+v3)", "score_fusion_30_70"),
    ("融合 25/75 财务为主", "score_fusion_fund_primary"),
    ("融合 35/65 +瓶颈", "score_fusion_with_bn"),
    ("融合 40/60 风险降权", "score_fusion_risk_adj"),
]


def evaluate_topn(day: pd.DataFrame, score_col: str, fwd_cols: list[str]) -> dict | None:
    elig = day[day[PRIMARY_ELIGIBLE_COL].astype(bool)].dropna(subset=[score_col])
    if len(elig) < MIN_POOL:
        return None
    top = elig.nlargest(TOP_N, score_col)
    row = {"n_pool": len(elig)}
    for col in fwd_cols:
        rets = top[col].dropna()
        if len(rets) == 0:
            row[f"avg_{col}"] = np.nan
            row[f"win_{col}"] = np.nan
            row[f"overlap_{col}"] = np.nan
        else:
            row[f"avg_{col}"] = float(rets.mean())
            row[f"win_{col}"] = float((rets > 0).mean())
            pool = elig[col].dropna()
            if len(pool) >= TOP_N:
                oracle = set(pool.nlargest(TOP_N).index)
                row[f"overlap_{col}"] = len(set(top.index) & oracle) / TOP_N
            else:
                row[f"overlap_{col}"] = np.nan
    return row


def summarize(ev: pd.DataFrame) -> pd.DataFrame:
    agg = {"days": ("trade_date", "count"), "n_pool": ("n_pool", "mean")}
    for n in FWD_DAYS:
        col = f"fwd_ret_{n}d"
        agg[f"win_{n}d"] = (f"win_{col}", "mean")
        agg[f"avg_{n}d"] = (f"avg_{col}", "mean")
        agg[f"overlap_{n}d"] = (f"overlap_{col}", "mean")
    return ev.groupby("variant").agg(**agg).reset_index()


def fmt_pct(x: float) -> str:
    return "N/A" if not np.isfinite(x) else f"{x * 100:.2f}%"


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    prices = load_price_panel()
    scored = prepare_scored_panel(prices)
    all_dates = sorted(scored["trade_date"].dropna().unique())
    eval_dates = all_dates[-EVAL_DAYS - max(FWD_DAYS) : -max(FWD_DAYS)]
    if len(eval_dates) < 20:
        raise RuntimeError("评估交易日不足，请检查行情面板")

    hist = enrich_fundamental_features(fetch_fundamental_history())
    pit = build_pit_fundamental_panel(hist, list(eval_dates))
    if pit.empty:
        raise RuntimeError("时点财务面板为空")

    fund_scored = score_fundamentals_cross_section(pit, bottleneck_bonus_map())
    merge_cols = [
        "trade_date",
        "ts_code",
        "fundamental_score_legacy",
        "fundamental_score_v3",
        "fundamental_score_v3_base",
        "bottleneck_bonus",
    ]
    panel = scored.merge(fund_scored[merge_cols], on=["trade_date", "ts_code"], how="left")
    if "ret_250d" not in panel.columns:
        panel = panel.merge(
            prices[["trade_date", "ts_code", "ret_250d"]],
            on=["trade_date", "ts_code"],
            how="left",
        )
    panel = attach_forward_returns(panel, prices)
    panel = build_fusion_scores(panel)

    fwd_cols = [f"fwd_ret_{n}d" for n in FWD_DAYS]
    rows = []
    for dt in eval_dates:
        day = panel[panel["trade_date"] == dt].copy()
        for label, col in VARIANTS:
            ev = evaluate_topn(day, col, fwd_cols)
            if ev is None:
                continue
            rows.append({"trade_date": dt, "variant": label, **ev})

    evdf = pd.DataFrame(rows)
    if evdf.empty:
        OUT_MD.write_text("无有效评估结果\n", encoding="utf-8")
        print("no evaluation rows")
        return

    summary = summarize(evdf)
    base = summary[summary["variant"] == "score_v2 技术基线"].iloc[0]
    legacy_row = summary[summary["variant"] == "fund_legacy 现行财务"].iloc[0]
    v3_row = summary[summary["variant"] == "fund_v3 提案财务"].iloc[0]
    best_win3 = summary.sort_values("win_3d", ascending=False).iloc[0]
    best_avg3 = summary.sort_values("avg_3d", ascending=False).iloc[0]

    lines = [
        "# 融合得分排名 — 胜率快测（改动前验证）",
        "",
        f"- **评估窗口**：过去一年约 {EVAL_DAYS} 个交易日，实际 {len(eval_dates)} 日（{eval_dates[0].date()} → {eval_dates[-1].date()}）",
        f"- **行情最新交易日**：{all_dates[-1].date()}（评估截止日预留 {max(FWD_DAYS)} 日前瞻收益）",
        f"- **Top{TOP_N}** 等权，池子 ≥{MIN_POOL} 只可评分标的",
        f"- **财务**：Tushare `fina_indicator`，`ann_date ≤ trade_date` 时点",
        "",
        "## Top10 前瞻表现",
        "",
        "| 方案 | 评估日 | 3日胜率 | 5日胜率 | 10日胜率 | Top10均3日 | Top10均5日 | 3日重合Oracle |",
        "|------|--------|---------|---------|----------|------------|------------|---------------|",
    ]
    for _, r in summary.sort_values("win_3d", ascending=False).iterrows():
        lift3 = r["avg_3d"] - base["avg_3d"] if np.isfinite(r["avg_3d"]) else np.nan
        lines.append(
            f"| {r['variant']} | {int(r['days'])} | {fmt_pct(r['win_3d'])} | {fmt_pct(r['win_5d'])} | "
            f"{fmt_pct(r['win_10d'])} | {fmt_pct(r['avg_3d'])} ({fmt_pct(lift3)}) | "
            f"{fmt_pct(r['avg_5d'])} | {r['overlap_3d']:.2f}/10 |"
        )

    lines.extend(
        [
            "",
            "## 结论",
            "",
            f"- 3日胜率最高：**{best_win3['variant']}** {fmt_pct(best_win3['win_3d'])}（基线 {fmt_pct(base['win_3d'])}）",
            f"- Top10均3日最高：**{best_avg3['variant']}** {fmt_pct(best_avg3['avg_3d'])}（基线 {fmt_pct(base['avg_3d'])}）",
            f"- 现行财务 legacy：胜率 {fmt_pct(legacy_row['win_3d'])}，均3日 {fmt_pct(legacy_row['avg_3d'])}",
            f"- 提案财务 v3：胜率 {fmt_pct(v3_row['win_3d'])}，均3日 {fmt_pct(v3_row['avg_3d'])}",
            "",
        ]
    )
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print(f"报告: {OUT_MD}")
    print(summary[["variant", "win_3d", "win_5d", "avg_3d", "overlap_3d"]].to_string(index=False))


if __name__ == "__main__":
    main()
