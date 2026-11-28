# -*- coding: utf-8 -*-
"""ML overlay 融合权重扫描（2026-09-06）。

⚠️⚠️ 前提修正（2026-09-13，读本脚本前必看）⚠️⚠️
本脚本开头把 `w=0.35` 称作「现状」，**这个说法是错的**。
2026-09-13 代码级核实：**生产选股链不消费 ML** ——
`signal_demo.py` / `live_primary_picks.py` / `v3_action_guide.py` /
`generate_position_action_plan.py` 对 `ml_rank` / `final_score` / `adjusted_score`
的引用计数**全为 0**，选股排序列是 `rank_today_v3`（纯 score_v3）；
`ml_daily_score.py` 是在 signal_demo **之后**把 ML 列附着到 CSV 供展示。
⇒ **w=0 与 w=0.35 在生产链上产出完全相同的名单。**
因此本脚本扫的不是「现状调参」，而是**反事实**：
「若把 ML 接进选股链，w 取多少」。
另：本脚本样本仅 40 天（2026-06-12~08-28），因为 `load_score_v3()` 读的是
每日归档 `output/_archive/dated/`。大样本版见 `ml_weight_scan_full.py`
（复用 500 天重放 dump + walk-forward OOS 预测，样本约 440 天）。
保留本脚本的理由：它是**逐日重训**的最严格 walk-forward，
可作为 `ml_weight_scan_full.py` 的模型口径交叉对照（后者是 9 折滚动）。

背景
----
主链：`adjusted_score = L1 × L2 × (0.65 × score_v3_rank + 0.35 × ml_rank)`
（`scoring_config.ML_MODEL_ALPHA / GAMMA`）。这个 0.35 **从未被扫描验证过**。

触发本检验的两个事实：
1. 旁路模型 `ml_rank_latest.joblib` 的严格 walk-forward OOS（567 天）显示
   ML 全池 IC 单调衰减：2024H1 +0.042 → 2024H2 +0.072 → 2025H1 +0.068
   → 2025H2 +0.028 → **2026H1 −0.044**，Top10% 超额 −1.38%/期。
2. 但 `paper_ab_v2`（同窗口 walk-forward）显示纯 ML Top10 比纯 score_v3
   **好 +22bp/期（24/40 胜）** —— 即「ML 绝对值为负」不等于「ML 相对 v3 更差」。

两者不矛盾：2026 年整个选股体系都跑输池内，ML 只是**输得少一点**。
所以正确问题不是「要不要去掉 ML」，而是「0.35 这个权重是否最优」。

方法
----
对每个有历史 score_v3 的日期，用 embargo 之前的全部数据训练 LGBM
（与 paper_ab_v2 完全一致的 walk-forward，严格无前视），预测当日全池，
保存逐票 (ml_rank, v3_rank, fwd_5d)。然后离线扫描权重 w：

    score(w) = (1-w) × v3_rank + w × ml_rank     # w=0.35 即现状

每天取 Top10，超额 = Top10 均值 − 池内等权均值。
判据（与留一法闸门一致）：量级 + 显著性（配对 t）+ 留一最差，三者同时看。

用法
----
    ./.venv/bin/python ml_weight_scan.py            # 跑 walk-forward + 扫描
    ./.venv/bin/python ml_weight_scan.py --reuse    # 复用已保存的逐票数据
"""

from __future__ import annotations

import argparse
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import lightgbm as lgb

from paper_ab_v2 import (  # 复用同一套加载与参数，保证与 A/B 结论同口径
    LABEL_HORIZON,
    LGBM_PARAMS,
    load_enriched,
    load_score_v3,
)

OUT_DIR = ROOT / "output"
DAILY_CSV = OUT_DIR / "ml_weight_scan_daily.csv"
SCAN_CSV = OUT_DIR / "ml_weight_scan.csv"
FINE_CSV = OUT_DIR / "ml_weight_scan_fine.csv"

TOP_N = 10
CURRENT_W = 0.35          # 主链现状
WEIGHTS = [0.0, 0.10, 0.20, 0.30, 0.35, 0.50, 0.70, 1.00]
FINE_WEIGHTS = [
    0.0, 0.15, 0.20, 0.25, 0.30, 0.32, 0.35, 0.38, 0.40, 0.45, 0.50, 0.60, 0.70, 1.00,
]


# ── 统计工具（与留一法闸门同口径）──────────────────────────────

def _pair_stats(diffs: np.ndarray) -> dict:
    """配对差统计：均值(bp)、t、留一最差。n<20 返回 nan（样本量下限保护）。"""
    d = np.asarray(diffs, dtype=float)
    d = d[np.isfinite(d)]
    n = len(d)
    if n < 20:
        return {"n": n, "mean_bp": np.nan, "t": np.nan, "loo_worst_bp": np.nan}
    m = float(d.mean())
    sd = float(d.std(ddof=1))
    t = m / (sd / np.sqrt(n)) if sd > 0 else np.nan
    loo = np.array([np.delete(d, i).mean() for i in range(n)])
    return {"n": n, "mean_bp": m * 1e4, "t": t, "loo_worst_bp": float(loo.min()) * 1e4}


# ── Step 1: walk-forward 生成逐票预测 ─────────────────────────

def build_daily_predictions() -> pd.DataFrame:
    print("=" * 66)
    print("Step 1 · walk-forward 生成逐票预测（与 paper_ab_v2 同口径）")
    print("=" * 66)

    panel, features = load_enriched()
    score_v3 = load_score_v3()
    merged = panel.merge(score_v3, on=["trade_date", "ts_code"], how="inner")
    merged = merged.dropna(subset=["score_v3", f"fwd_{LABEL_HORIZON}d"])
    if merged.empty:
        raise SystemExit("❌ panel 与 score_v3 无重叠，无法扫描")

    dates = sorted(merged["trade_date"].unique())
    embargo = LABEL_HORIZON + 2
    print(f"  panel {len(panel)} 行 / {panel['trade_date'].nunique()} 天")
    print(f"  merged {len(merged)} 行 / {len(dates)} 天  → 开始 walk-forward")

    out = []
    for i, test_date in enumerate(dates, 1):
        train_cutoff = test_date - pd.Timedelta(days=embargo)
        train = panel[panel["trade_date"] < train_cutoff]
        if len(train) < 5000:
            continue
        test = merged[merged["trade_date"] == test_date].copy()
        if len(test) < TOP_N:
            continue

        model = lgb.LGBMRegressor(**LGBM_PARAMS)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.fit(train[features].to_numpy(dtype=float),
                      train["y_rank"].to_numpy(dtype=float))

        test["ml_pred"] = model.predict(test[features].to_numpy(dtype=float))
        test["ml_rank"] = test["ml_pred"].rank(pct=True)
        test["v3_rank"] = test["score_v3"].rank(pct=True)
        out.append(test[["trade_date", "ts_code", "ml_rank", "v3_rank",
                         f"fwd_{LABEL_HORIZON}d"]].copy())

        if i % 10 == 0 or i == len(dates):
            print(f"    {i}/{len(dates)}  {pd.Timestamp(test_date).date()}")

    daily = pd.concat(out, ignore_index=True)
    daily["trade_date"] = pd.to_datetime(daily["trade_date"]).dt.strftime("%Y-%m-%d")
    daily.to_csv(DAILY_CSV, index=False, encoding="utf-8-sig")
    print(f"  已保存 {DAILY_CSV}  ({len(daily)} 行 / {daily['trade_date'].nunique()} 天)")
    return daily


# ── Step 2: 权重扫描 ──────────────────────────────────────────

def _per_day_excess(daily: pd.DataFrame, weights: list[float]) -> dict[float, dict]:
    ret_col = f"fwd_{LABEL_HORIZON}d"
    per_day = {w: {} for w in weights}
    for d, g in daily.groupby("trade_date"):
        g = g.dropna(subset=["ml_rank", "v3_rank", ret_col])
        if len(g) < TOP_N:
            continue
        base = float(g[ret_col].mean())
        for w in weights:
            sc = (1.0 - w) * g["v3_rank"] + w * g["ml_rank"]
            top = g.assign(_s=sc).nlargest(TOP_N, "_s")
            per_day[w][d] = float(top[ret_col].mean()) - base
    return per_day


def _rows_from_per_day(per_day: dict, weights: list[float], current_w: float) -> pd.DataFrame:
    rows = []
    baseline = pd.Series(per_day[current_w])
    for w in weights:
        s = pd.Series(per_day[w])
        st = _pair_stats(s.to_numpy())                      # 绝对表现
        # 与现状 w=0.35 的配对差
        common = s.index.intersection(baseline.index)
        dlt = (s[common] - baseline[common]).to_numpy()
        dst = _pair_stats(dlt) if w != current_w else {"n": len(common),
                                                       "mean_bp": 0.0, "t": np.nan,
                                                       "loo_worst_bp": 0.0}
        rows.append({
            "w": w,
            "n_days": st["n"],
            "excess_bp": st["mean_bp"],
            "t_vs_pool": st["t"],
            "loo_worst_bp": st["loo_worst_bp"],
            "win_rate": float((s > 0).mean()),
            "delta_vs_035_bp": dst["mean_bp"],
            "delta_t": dst["t"],
            "delta_loo_worst_bp": dst["loo_worst_bp"],
        })
    return pd.DataFrame(rows)


def scan_weights(
    daily: pd.DataFrame,
    *,
    weights: list[float] | None = None,
    current_w: float = CURRENT_W,
    out_csv: Path | None = None,
) -> pd.DataFrame:
    print("\n" + "=" * 66)
    print("Step 2 · 权重扫描  score(w) = (1-w)×v3_rank + w×ml_rank")
    print("=" * 66)

    weights = list(weights or WEIGHTS)
    dates = sorted(daily["trade_date"].unique())
    print(f"  样本 {len(dates)} 天（{dates[0]} ~ {dates[-1]}）\n")

    per_day = _per_day_excess(daily, weights)
    res = _rows_from_per_day(per_day, weights, current_w)
    pd.set_option("display.width", 200)
    show = res.copy()
    show["标记"] = ["← 现状" if w == current_w else "" for w in show.w]
    print(show.round(2).to_string(index=False))

    dest = out_csv or SCAN_CSV
    res.to_csv(dest, index=False, encoding="utf-8-sig")
    print(f"\n  已保存 {dest}")

    # ── 判定 ──
    print("\n" + "=" * 66)
    cur = res[res.w == current_w].iloc[0]
    print(f"现状 w={current_w}: 超额 {cur.excess_bp:+.1f} bp/期  "
          f"t={cur.t_vs_pool:+.2f}  留一最差 {cur.loo_worst_bp:+.1f} bp  "
          f"胜率 {cur.win_rate:.1%}")

    # 候选：优于现状（正 delta）且留一最差 > 0 且 n 足够
    cands = res[(res.w != current_w)
                & (res.delta_vs_035_bp > 0)
                & (res.delta_loo_worst_bp > 0)
                & (res.delta_t.notna())]
    if cands.empty:
        print("\n✅ 没有任何权重能在「留一最差 > 0」下优于现状")
        print(f"   → 维持 w={current_w}。0.35 虽未专门扫描过，但在可测窗口内是最优或等价的。")
    else:
        best = cands.sort_values("delta_vs_035_bp", ascending=False).iloc[0]
        print(f"\n🟡 存在更优权重：w={best.w}  "
              f"增量 {best.delta_vs_035_bp:+.1f} bp/期（t={best.delta_t:+.2f}），"
              f"留一最差 {best.delta_loo_worst_bp:+.1f} bp")
        print("   ⚠️ 但样本仅 40 天且全在 2026（单一市场状态），"
              "调权重前须再确认：不是对单一窗口的过拟合。")

    # 单调性检查：若超额随 w 单调，说明方向明确；若锯齿，说明是噪声
    seq = res.sort_values("w")
    diffs = np.diff(seq.excess_bp.to_numpy())
    mono = (diffs > 0).all() or (diffs < 0).all()
    print(f"\n单调性：{'单调（方向可信）' if mono else '非单调（警惕噪声）'}"
          f"   超额随 w 变化：{' → '.join(f'{w}:{v:+.0f}' for w, v in zip(seq.w, seq.excess_bp))}")
    print("=" * 66)
    return res


def scan_fine(daily: pd.DataFrame, current_w: float = CURRENT_W) -> pd.DataFrame:
    """细网格 + 前后半窗。半窗 n<20 时 t/loo 为 nan，只报超额与胜率。"""
    print("\n" + "=" * 66)
    print("Step 2b · 细网格  " + ",".join(str(w) for w in FINE_WEIGHTS))
    print("=" * 66)
    dates = sorted(pd.Series(daily["trade_date"].unique()))
    mid = dates[len(dates) // 2]
    slices = {
        "all": daily,
        "first_half": daily[daily["trade_date"] <= mid],
        "second_half": daily[daily["trade_date"] > mid],
    }
    chunks = []
    for name, sl in slices.items():
        n_d = sl["trade_date"].nunique()
        print(f"\n── {name}  {n_d} 天  {sl['trade_date'].min()} ~ {sl['trade_date'].max()}")
        per_day = _per_day_excess(sl, FINE_WEIGHTS)
        res = _rows_from_per_day(per_day, FINE_WEIGHTS, current_w)
        res.insert(0, "window", name)
        print(res.round(2).to_string(index=False))
        chunks.append(res)
        if n_d < 20:
            print(f"   ⚠ {name} n={n_d}<20，t/loo 不作闸门依据。")
    out = pd.concat(chunks, ignore_index=True)
    out.to_csv(FINE_CSV, index=False, encoding="utf-8-sig")
    print(f"\n  已保存 {FINE_CSV}")
    all_w = out[out.window == "all"]
    cands = all_w[(all_w.w != current_w)
                  & (all_w.delta_vs_035_bp > 0)
                  & (all_w.delta_loo_worst_bp > 0)
                  & (all_w.delta_t.abs() >= 1.96)]
    if cands.empty:
        print(f"\n✅ 细网格无显著更优权重（需 Δ>0 且留一最差>0 且 |t|≥1.96）→ 维持 w={current_w}")
    else:
        best = cands.sort_values("delta_vs_035_bp", ascending=False).iloc[0]
        print(f"\n🟡 细网格显著更优：w={best.w}  Δ={best.delta_vs_035_bp:+.1f}bp t={best.delta_t:+.2f}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reuse", action="store_true",
                    help="复用已保存的逐票预测，跳过 walk-forward")
    ap.add_argument("--fine", action="store_true",
                    help="细网格 + 前后半窗（复用 daily csv）")
    args = ap.parse_args()

    if args.reuse and DAILY_CSV.is_file():
        daily = pd.read_csv(DAILY_CSV, dtype={"ts_code": str})
        print(f"复用 {DAILY_CSV}  ({len(daily)} 行)")
    else:
        daily = build_daily_predictions()
    scan_weights(daily)
    if args.fine:
        scan_fine(daily)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
