# -*- coding: utf-8 -*-
"""
Paper AB v2: ML模型预测 vs score_v3 + event_score高β变体。

v1失败原因：event_score权重太低(β=0.15)，100%重叠。
v2改进：
  A1: ML模型 Top10（含MACD/AO/Aroon/event_score全部39特征）
  A2: 高β event融合 Top10（β=0.30, 减小v3权重）
  B:  纯 score_v3 Top10

比较三组的5日收益。
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ENRICHED_CSV = ROOT / "data" / "input_data_enriched.csv"
EVENT_OVERLAY_CSV = ROOT / "output" / "event_overlay_scores.csv"
ARCHIVE_DIR = ROOT / "output" / "_archive" / "recap"
OUTPUT_DIR = ROOT / "output"

LABEL_HORIZON = 5

BASE_FEATURES = [
    "ret_1d", "ret_5d", "ret_10d", "ret_20d", "ret_60d",
    "bias_ma5", "bias_ma20", "bias_ma60",
    "vol_20d", "vol_60d", "vol_ratio_5_20", "vol_day_ratio", "volume_rhythm_score",
    "obv_slope_5d", "close_loc", "upper_shadow_ratio",
    "net_mf_amount", "buy_lg_amount", "sell_lg_amount",
    "rzye", "rzmre", "hk_ratio", "hk_ratio_chg",
    "sector_ret_5d", "sector_ret_20d",
    "minute_am_ret", "minute_pm_ret", "minute_pm_vs_am", "minute_mom_open30",
]
TECH_INDICATORS = ["macd_trend", "ao", "aroon_osc"]
EVENT_FEATURES = ["event_score", "event_score_norm", "event_count"]
INTERACTION_FEATURES = [
    "ret_5d_x_vol_ratio", "bias_ma20_x_close_loc",
    "macd_trend_x_aroon", "ao_x_vol_60d",
]

LGBM_PARAMS = {
    "n_estimators": 400, "learning_rate": 0.03, "num_leaves": 31,
    "min_child_samples": 50, "subsample": 0.80, "colsample_bytree": 0.80,
    "reg_lambda": 2.0, "reg_alpha": 0.5, "random_state": 42, "n_jobs": -1, "verbosity": -1,
}


def _cs_rank(s):
    return s.rank(method="average", pct=True)


def load_enriched():
    df = pd.read_csv(ENRICHED_CSV)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df["ts_code"] = df["ts_code"].astype(str)
    # 2026-09-03：原 `except Exception: pass` 会让过滤静默不生效 → 在全市场跑 Paper AB。
    # 而 ML vs score_v3 的 +1.80%/day、57.1% 胜率结论全部基于 H5 池，
    # 换宇宙跑出来的 AB 结果是**无效证据**却看不出异常。改用唯一实现（失败即报错）。
    from universe import filter_candidate_pool

    df = filter_candidate_pool(df)
    df = df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)
    # event overlay
    evt = pd.read_csv(EVENT_OVERLAY_CSV)
    evt["trade_date_str"] = evt["trade_date"].astype(str)
    df["trade_date_str"] = df["trade_date"].dt.strftime("%Y-%m-%d")
    df = df.merge(
        evt[["trade_date_str", "ts_code", "event_score", "event_score_norm", "event_count"]],
        on=["trade_date_str", "ts_code"], how="left"
    )
    df.drop(columns=["trade_date_str"], inplace=True)
    for c in ["event_score", "event_score_norm", "event_count"]:
        df[c] = df[c].fillna(0)
    df["event_count"] = df["event_count"].astype(int)
    # interactions
    df["ret_5d_x_vol_ratio"] = pd.to_numeric(df["ret_5d"], errors="coerce") * pd.to_numeric(df["vol_ratio_5_20"], errors="coerce")
    df["bias_ma20_x_close_loc"] = pd.to_numeric(df["bias_ma20"], errors="coerce") * pd.to_numeric(df["close_loc"], errors="coerce")
    df["macd_trend_x_aroon"] = pd.to_numeric(df["macd_trend"], errors="coerce") * pd.to_numeric(df["aroon_osc"], errors="coerce") / 100.0
    df["ao_x_vol_60d"] = pd.to_numeric(df["ao"], errors="coerce") * pd.to_numeric(df["vol_60d"], errors="coerce")
    # cs rank normalize
    all_feats = BASE_FEATURES + TECH_INDICATORS + EVENT_FEATURES + INTERACTION_FEATURES
    all_feats = [f for f in all_feats if f in df.columns]
    for c in all_feats:
        df[c] = pd.to_numeric(df[c], errors="coerce")
        df[c] = df.groupby("trade_date")[c].transform(_cs_rank).fillna(0.5)
    # forward label
    df = df.sort_values(["ts_code", "trade_date"])
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df[f"fwd_{LABEL_HORIZON}d"] = df.groupby("ts_code")["close"].shift(-LABEL_HORIZON) / df["close"] - 1.0
    df["y_rank"] = df.groupby("trade_date")[f"fwd_{LABEL_HORIZON}d"].transform(_cs_rank)
    return df.dropna(subset=["y_rank"]).reset_index(drop=True), all_feats


def load_score_v3():
    parts = []
    for f in sorted(ARCHIVE_DIR.glob("*/scores_all_*.csv")):
        try:
            day_df = pd.read_csv(f, encoding="utf-8-sig")
            if "score_v3" not in day_df.columns:
                continue
            day_df = day_df[["ts_code", "score_v3"]].copy()
            day_df["ts_code"] = day_df["ts_code"].astype(str)
            date_str = f.stem.replace("scores_all_", "")[:10]
            day_df["trade_date"] = pd.to_datetime(date_str)
            parts.append(day_df)
        except Exception:
            continue
    if not parts:
        return pd.DataFrame()
    panel = pd.concat(parts, ignore_index=True).drop_duplicates(["trade_date", "ts_code"], keep="last")
    panel["score_v3"] = pd.to_numeric(panel["score_v3"], errors="coerce")
    return panel.dropna(subset=["score_v3"])


def main():
    import lightgbm as lgb

    print("=" * 60)
    print("Paper AB v2: ML Model vs score_v3")
    print("=" * 60)

    panel, features = load_enriched()
    score_v3 = load_score_v3()
    print(f"Panel: {len(panel)} rows, {panel['trade_date'].nunique()} days")
    print(f"Score_v3: {len(score_v3)} rows, {score_v3['trade_date'].nunique()} days")

    # 合并
    merged = panel.merge(score_v3, on=["trade_date", "ts_code"], how="inner")
    merged = merged.dropna(subset=["score_v3", f"fwd_{LABEL_HORIZON}d"])
    print(f"Merged: {len(merged)} rows, {merged['trade_date'].nunique()} days")

    if merged.empty:
        print("No overlapping data!")
        return 1

    dates = sorted(merged["trade_date"].unique())
    embargo = LABEL_HORIZON + 2

    # Walk-forward: 在每个有score_v3的日期，用之前的数据训练ML模型
    results = []
    for test_date in dates:
        # 训练集：在test_date之前，embargo天之前的数据
        train_cutoff = test_date - pd.Timedelta(days=embargo)
        train = panel[panel["trade_date"] < train_cutoff]
        if len(train) < 5000:
            continue
        test = merged[merged["trade_date"] == test_date].copy()
        if len(test) < 10:
            continue

        # 训练 ML 模型
        model = lgb.LGBMRegressor(**LGBM_PARAMS)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.fit(train[features].to_numpy(dtype=float), train["y_rank"].to_numpy(dtype=float))

        # 预测
        test["ml_pred"] = model.predict(test[features].to_numpy(dtype=float))
        test["ml_rank"] = test["ml_pred"].rank(pct=True)
        test["v3_rank"] = test["score_v3"].rank(pct=True)

        # event_score 高权重
        event_pos = (test["event_score"].fillna(0) / 6.0 + 1) / 2  # [0,1]
        # A1: ML model
        # A2: 0.60*v3 + 0.40*event
        test["final_A1"] = test["ml_rank"]
        test["final_A2"] = 0.60 * test["v3_rank"] + 0.40 * event_pos
        # B: pure v3
        test["final_B"] = test["v3_rank"]

        n = min(10, len(test))
        top_a1 = test.nlargest(n, "final_A1")
        top_a2 = test.nlargest(n, "final_A2")
        top_b = test.nlargest(n, "final_B")

        ret_col = f"fwd_{LABEL_HORIZON}d"
        baseline = test[ret_col].astype(float).mean()

        results.append({
            "trade_date": test_date,
            "n_stocks": len(test),
            "A1_ml_5d": float(top_a1[ret_col].astype(float).mean()),
            "A1_ml_hit": float((top_a1[ret_col].astype(float) > 0).mean()),
            "A2_evt_5d": float(top_a2[ret_col].astype(float).mean()),
            "A2_evt_hit": float((top_a2[ret_col].astype(float) > 0).mean()),
            "B_v3_5d": float(top_b[ret_col].astype(float).mean()),
            "B_v3_hit": float((top_b[ret_col].astype(float) > 0).mean()),
            "baseline_5d": float(baseline),
            "A1_excess": float(top_a1[ret_col].astype(float).mean() - baseline),
            "A2_excess": float(top_a2[ret_col].astype(float).mean() - baseline),
            "B_excess": float(top_b[ret_col].astype(float).mean() - baseline),
            "A1_vs_B": float(top_a1[ret_col].astype(float).mean() - top_b[ret_col].astype(float).mean()),
            "A2_vs_B": float(top_a2[ret_col].astype(float).mean() - top_b[ret_col].astype(float).mean()),
            "overlap_A1_B": len(set(top_a1["ts_code"]) & set(top_b["ts_code"])),
            "overlap_A2_B": len(set(top_a2["ts_code"]) & set(top_b["ts_code"])),
        })

    ab2 = pd.DataFrame(results)
    if ab2.empty:
        print("No valid results!")
        return 1

    # 统计
    n = len(ab2)
    print(f"\nResults: {n} days")
    print(f"\n  A1 (ML model):     avg_5d={ab2['A1_ml_5d'].mean():+.2%}  hit={ab2['A1_ml_hit'].mean():.1%}  excess={ab2['A1_excess'].mean():+.2%}")
    print(f"  A2 (60%v3+40%evt): avg_5d={ab2['A2_evt_5d'].mean():+.2%}  hit={ab2['A2_evt_hit'].mean():.1%}  excess={ab2['A2_excess'].mean():+.2%}")
    print(f"  B  (pure score_v3): avg_5d={ab2['B_v3_5d'].mean():+.2%}  hit={ab2['B_v3_hit'].mean():.1%}  excess={ab2['B_excess'].mean():+.2%}")
    print(f"\n  A1-B diff: {ab2['A1_vs_B'].mean():+.2%}/day  A1 win: {(ab2['A1_vs_B']>0).sum()}/{n}")
    print(f"  A2-B diff: {ab2['A2_vs_B'].mean():+.2%}/day  A2 win: {(ab2['A2_vs_B']>0).sum()}/{n}")
    print(f"  A1 overlap with B: {ab2['overlap_A1_B'].mean():.1f}/10")
    print(f"  A2 overlap with B: {ab2['overlap_A2_B'].mean():.1f}/10")

    # Verdict
    a1_pass = ab2['A1_vs_B'].mean() > 0 and (ab2['A1_vs_B'] > 0).sum() / n >= 0.55
    a2_pass = ab2['A2_vs_B'].mean() > 0 and (ab2['A2_vs_B'] > 0).sum() / n >= 0.55

    print(f"\n  A1 (ML model) verdict: {'PASS' if a1_pass else 'FAIL'}")
    print(f"  A2 (event high-beta) verdict: {'PASS' if a2_pass else 'FAIL'}")

    # Save
    ab2.to_csv(OUTPUT_DIR / "paper_ab_v2_validation.csv", index=False, encoding="utf-8-sig")
    print(f"\n  CSV: {OUTPUT_DIR / 'paper_ab_v2_validation.csv'}")

    # HTML
    _generate_html(ab2, a1_pass, a2_pass, n)
    return 0


def _generate_html(ab2, a1_pass, a2_pass, n):
    a1_avg = ab2["A1_ml_5d"].mean()
    a2_avg = ab2["A2_evt_5d"].mean()
    b_avg = ab2["B_v3_5d"].mean()
    a1_excess = ab2["A1_excess"].mean()
    a2_excess = ab2["A2_excess"].mean()
    b_excess = ab2["B_excess"].mean()
    a1_diff = ab2["A1_vs_B"].mean()
    a2_diff = ab2["A2_vs_B"].mean()
    a1_wins = (ab2["A1_vs_B"] > 0).sum()
    a2_wins = (ab2["A2_vs_B"] > 0).sum()
    a1_ov = ab2["overlap_A1_B"].mean()
    a2_ov = ab2["overlap_A2_B"].mean()

    day_rows = ""
    for _, r in ab2.iterrows():
        a1_d = r["A1_vs_B"]
        a2_d = r["A2_vs_B"]
        day_rows += f"""<tr><td>{pd.Timestamp(r['trade_date']).date()}</td><td>{r['n_stocks']}</td>
        <td style="color:{'#FF4444' if r['A1_ml_5d']>0 else '#00AA00'}">{r['A1_ml_5d']:+.2%}</td>
        <td style="color:{'#FF4444' if r['A2_evt_5d']>0 else '#00AA00'}">{r['A2_evt_5d']:+.2%}</td>
        <td style="color:{'#FF4444' if r['B_v3_5d']>0 else '#00AA00'}">{r['B_v3_5d']:+.2%}</td>
        <td style="color:{'#FF4444' if a1_d>0 else '#00AA00'};font-weight:600">{a1_d:+.2%}</td>
        <td style="color:{'#FF4444' if a2_d>0 else '#00AA00'};font-weight:600">{a2_d:+.2%}</td>
        <td>{r['overlap_A1_B']:.0f}/10</td><td>{r['overlap_A2_B']:.0f}/10</td></tr>"""

    v1_color = "#FF4444" if a1_pass else "#00AA00"
    v2_color = "#FF4444" if a2_pass else "#00AA00"

    html = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Paper AB v2 验证</title>
<style>
body {{ font-family:-apple-system,"PingFang SC",sans-serif; background:#f5f5f5; margin:0; padding:20px; color:#333; }}
.container {{ max-width:1100px; margin:0 auto; }}
h1 {{ font-size:24px; margin-bottom:5px; }}
h2 {{ font-size:18px; margin-top:30px; border-bottom:2px solid #FF4444; padding-bottom:5px; }}
.summary {{ display:grid; grid-template-columns:1fr 1fr 1fr; gap:15px; margin:15px 0; }}
.card {{ background:white; padding:15px 20px; border-radius:8px; box-shadow:0 1px 3px rgba(0,0,0,0.1); text-align:center; }}
.card .value {{ font-size:24px; font-weight:700; }}
.card .label {{ font-size:11px; color:#888; margin-top:4px; }}
.verdict {{ background:{v1_color if a1_pass else v2_color}; color:white; padding:12px; border-radius:8px; text-align:center; font-size:18px; font-weight:700; margin:10px 0; }}
table {{ width:100%; border-collapse:collapse; background:white; border-radius:8px; overflow:hidden; box-shadow:0 1px 3px rgba(0,0,0,0.1); }}
th {{ background:#333; color:white; padding:8px; text-align:left; font-size:11px; }}
td {{ padding:6px 8px; border-bottom:1px solid #eee; font-size:11px; }}
tr:hover {{ background:#fff5f5; }}
.note {{ font-size:12px; color:#999; margin-top:20px; }}
.formula {{ background:#f0f0f0; padding:8px 12px; border-radius:5px; font-family:monospace; margin:8px 0; font-size:12px; }}
</style></head><body><div class="container">
<h1>Paper AB v2: ML Model vs score_v3</h1>
<div class="formula">A1: ML模型 Top10 (39特征含MACD/AO/Aroon/event_score) | A2: 0.60×v3+0.40×event | B: 纯score_v3</div>
<div class="summary">
<div class="card"><div class="value" style="color:#FF4444">{a1_avg:+.2%}</div><div class="label">A1 ML Top10 5d</div></div>
<div class="card"><div class="value" style="color:#AA44AA">{a2_avg:+.2%}</div><div class="label">A2 Event Top10 5d</div></div>
<div class="card"><div class="value" style="color:#00AA00">{b_avg:+.2%}</div><div class="label">B score_v3 Top10 5d</div></div>
<div class="card"><div class="value" style="color:{'#FF4444' if a1_diff>0 else '#00AA00'}">{a1_diff:+.2%}</div><div class="label">A1-B 差异/天</div></div>
<div class="card"><div class="value" style="color:{'#FF4444' if a2_diff>0 else '#00AA00'}">{a2_diff:+.2%}</div><div class="label">A2-B 差异/天</div></div>
<div class="card"><div class="value">{a1_wins}/{n}</div><div class="label">A1胜天数</div></div>
<div class="card"><div class="value">{a1_excess:+.2%}</div><div class="label">A1超额(vs市场)</div></div>
<div class="card"><div class="value">{a2_excess:+.2%}</div><div class="label">A2超额(vs市场)</div></div>
<div class="card"><div class="value">{b_excess:+.2%}</div><div class="label">B超额(vs市场)</div></div>
<div class="card"><div class="value">{a1_ov:.1f}/10</div><div class="label">A1与B重叠</div></div>
<div class="card"><div class="value">{a2_ov:.1f}/10</div><div class="label">A2与B重叠</div></div>
</div>
<div class="verdict" style="background:{v1_color}">A1 (ML Model): {'PASS' if a1_pass else 'FAIL'}</div>
<div class="verdict" style="background:{v2_color}">A2 (Event High-Beta): {'PASS' if a2_pass else 'FAIL'}</div>
<h2>日级明细</h2>
<table><thead><tr><th>日期</th><th>N</th><th>A1 ML</th><th>A2 Event</th><th>B v3</th><th>A1-B</th><th>A2-B</th><th>A1重叠</th><th>A2重叠</th></tr></thead>
<tbody>{day_rows}</tbody></table>
<p class="note">生成: {pd.Timestamp.now().strftime('%Y-%m-%d %H:%M')} · 涨红跌绿 · {n}天测试期</p>
</div></body></html>"""
    (OUTPUT_DIR / "paper_ab_v2_validation.html").write_text(html, encoding="utf-8")
    print(f"  HTML: {OUTPUT_DIR / 'paper_ab_v2_validation.html'}")


if __name__ == "__main__":
    raise SystemExit(main())
