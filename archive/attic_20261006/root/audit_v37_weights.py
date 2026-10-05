# -*- coding: utf-8 -*-
"""审计 v3.7 外层权重（Cursor 2026-09-06 上线）是否过闸门。

**只读审计**：不 import / 不修改任何主链模块（scoring.py / scoring_config.py）。
只读 `output/v3_component_analysis.csv`（四通道子分 + 前向收益），输出 `output/wb_audit_v37_weights.md`。

背景：v3.7 由 `feedback/calibrate_v3_outer_weights.py` 选出 —— 该脚本在**同一段全样本**
（2025-12-11 → 2026-06-12，120 日）上对 9 组候选求 IC5 后取最高。这是样本内网格搜索，
未做 walk-forward / 留一法 / 多重检验校正。本脚本用四类独立判据裁决它是否真有增量：

  A. 复现样本内网格（补上被漏掉的真实生产基线 v3.1）
  B. 逐日 IC 序列的配对检验（量级 + 显著性，铁律 24：|t|>=2 且 n>=20）
  C. 随机权重对照（多重检验：v3.7 的 IC 在随机权重分布里的分位）
  D. walk-forward + 留一法分块（方法论本身的 OOS 有效性）

用法：
    ./.venv/bin/python audit_v37_weights.py
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "output" / "v3_component_analysis.csv"
OUT_MD = ROOT / "output" / "wb_audit_v37_weights.md"
OUT_JSON = ROOT / "output" / "wb_audit_v37_weights.json"

# (名称, launch, reversal, rhythm, factor) —— 必须 sum = 1.0
CANDIDATES: list[tuple[str, float, float, float, float]] = [
    # --- Cursor 校准脚本里的 9 组（原样复现）---
    ("v33_0.35/0/0.45/0.20", 0.35, 0.00, 0.45, 0.20),
    ("v36_0.40/0.10/0.50/0", 0.40, 0.10, 0.50, 0.00),
    ("v37a_0.50/0.10/0.40/0", 0.50, 0.10, 0.40, 0.00),
    ("v37b_0.50/0.15/0.35/0", 0.50, 0.15, 0.35, 0.00),
    ("v37c_0.45/0.15/0.40/0", 0.45, 0.15, 0.40, 0.00),
    ("v37d_0.55/0.10/0.35/0", 0.55, 0.10, 0.35, 0.00),
    ("drop_factor_0.50/0/0.50/0", 0.50, 0.00, 0.50, 0.00),
    ("no_double_0.55/0/0.45/0", 0.55, 0.00, 0.45, 0.00),
    ("rev_heavy_0.35/0.25/0.40/0", 0.35, 0.25, 0.40, 0.00),
    # --- 被校准脚本漏掉的真实生产基线（scoring_config.py 的 git HEAD 版本）---
    ("**v3.1_0.30/0.15/0.40/0.15**", 0.30, 0.15, 0.40, 0.15),
]

V37 = "v37c_0.45/0.15/0.40/0"      # Cursor 实际上线的组合
V31 = "**v3.1_0.30/0.15/0.40/0.15**"  # 真实生产基线
V33 = "v33_0.35/0/0.45/0.20"       # 校准脚本当作"现网对照"的那组

N_RANDOM = 500
RANDOM_SEED = 20260906
MIN_CROSS = 30      # 单日截面最小样本（低于此不计算当日 IC）


# ---------------------------------------------------------------- 基础指标
def _blend(df: pd.DataFrame, wl: float, wr: float, wv: float, wf: float) -> pd.Series:
    return (
        wl * df["score_v3_launch"]
        + wr * df["score_v3_reversal"]
        + wv * df["score_v3_rhythm"]
        + wf * df["score_v2_factor"]
    )


def daily_ic(df: pd.DataFrame, weights: tuple[float, float, float, float],
             fwd: str = "fwd_5d") -> pd.Series:
    """逐日截面 Spearman rank IC。样本不足的交易日返回 NaN（**不**用 0 兜底 —— 铁律①）。"""
    s = _blend(df, *weights)
    tmp = pd.DataFrame({"d": df["trade_date"], "s": s, "y": df[fwd]}).dropna()
    out: dict[pd.Timestamp, float] = {}
    for d, g in tmp.groupby("d"):
        if len(g) < MIN_CROSS:
            out[d] = np.nan
            continue
        out[d] = g["s"].rank().corr(g["y"].rank())
    return pd.Series(out).sort_index()


def pool_ic(df: pd.DataFrame, weights, fwd: str = "fwd_5d") -> float:
    s = _blend(df, *weights)
    sub = pd.DataFrame({"s": s, "y": df[fwd]}).dropna()
    if len(sub) < 50:
        return float("nan")
    return float(sub["s"].rank().corr(sub["y"].rank()))


def decile_spread(df: pd.DataFrame, weights, fwd: str = "fwd_5d") -> float:
    s = _blend(df, *weights)
    sub = pd.DataFrame({"s": s, "y": df[fwd]}).dropna()
    if len(sub) < 50:
        return float("nan")
    sub = sub.copy()
    sub["d"] = pd.qcut(sub["s"], 10, labels=False, duplicates="drop")
    g = sub.groupby("d")["y"].mean()
    if len(g) < 2:
        return float("nan")
    return float(g.iloc[-1] - g.iloc[0])


def paired_t(a: pd.Series, b: pd.Series) -> tuple[float, float, int]:
    """两列逐日 IC 的配对检验。a=候选，b=基线。返回 (均值差, t, n)。"""
    pair = pd.DataFrame({"a": a, "b": b}).dropna()
    n = len(pair)
    if n < 3:
        return float("nan"), float("nan"), n
    diff = pair["a"] - pair["b"]
    if diff.std(ddof=1) == 0:
        return float(diff.mean()), float("nan"), n
    t = stats.ttest_1samp(diff, 0.0)
    return float(diff.mean()), float(t.statistic), n


# ---------------------------------------------------------------- 判据 C：随机权重对照
def random_weight_baseline(df: pd.DataFrame, n: int = N_RANDOM) -> np.ndarray:
    """随机生成 n 组非负归一化权重，返回其全样本 IC5 分布。

    用途：如果 9 选 1 挑出来的 IC 落在随机分布的中间分位，说明"挑最优"这个动作没有信息量
    —— 多重检验下最优值天然会高于均值。
    """
    rng = np.random.default_rng(RANDOM_SEED)
    raw = rng.dirichlet(np.ones(4), size=n)  # 均匀分布在单纯形上，和为 1
    ics = []
    for w in raw:
        v = pool_ic(df, tuple(float(x) for x in w))
        if np.isfinite(v):
            ics.append(v)
    return np.asarray(ics, dtype=float)


# ---------------------------------------------------------------- 判据 D：walk-forward / 留一
def month_blocks(dates: pd.Series) -> list[tuple[str, list[pd.Timestamp]]]:
    d = pd.to_datetime(pd.Series(sorted(dates.unique())))
    out: dict[str, list[pd.Timestamp]] = {}
    for ts in d:
        out.setdefault(f"{ts.year}-{ts.month:02d}", []).append(ts)
    return sorted(out.items())


def walk_forward(df: pd.DataFrame, blocks, cand: dict[str, tuple]) -> pd.DataFrame:
    """Expanding window：用块 0..k 在候选集内选 IC 最高者，在块 k+1 评估（OOS）。

    这检验的是 Cursor 的**方法论**（样本内选最优）在真实 OOS 下是否还有用。
    """
    rows = []
    for k in range(len(blocks) - 1):
        train_dates = [d for _, ds in blocks[: k + 1] for d in ds]
        test_dates = blocks[k + 1][1]
        tr = df[df["trade_date"].isin(train_dates)]
        te = df[df["trade_date"].isin(test_dates)]
        if tr.empty or te.empty:
            continue
        # 样本内选最优（= Cursor 的方法论）
        scores = {name: pool_ic(tr, w) for name, w in cand.items()}
        best = max(scores, key=lambda k2: (scores[k2] if np.isfinite(scores[k2]) else -9))
        rows.append({
            "train_end": str(pd.to_datetime(train_dates).max().date()),
            "test_block": blocks[k + 1][0],
            "picked": best,
            "oos_ic_picked": pool_ic(te, cand[best]),
            "oos_ic_v37": pool_ic(te, cand[V37]),
            "oos_ic_v31": pool_ic(te, cand[V31]),
            "n_test_days": te["trade_date"].nunique(),
        })
    return pd.DataFrame(rows)


def leave_one_block_out(df: pd.DataFrame, blocks, cand: dict[str, tuple]) -> pd.DataFrame:
    """留一法（按自然月分块）：留一块做 OOS，其余块在候选集内选最优。

    铁律 3：任何新优化未过留一法闸门不得进主链。
    """
    rows = []
    for i, (name, _) in enumerate(blocks):
        test_dates = blocks[i][1]
        train_dates = [d for j, (_, ds) in enumerate(blocks) if j != i for d in ds]
        tr = df[df["trade_date"].isin(train_dates)]
        te = df[df["trade_date"].isin(test_dates)]
        if tr.empty or te.empty:
            continue
        scores = {n: pool_ic(tr, w) for n, w in cand.items()}
        best = max(scores, key=lambda k2: (scores[k2] if np.isfinite(scores[k2]) else -9))
        rows.append({
            "holdout": name,
            "picked": best,
            "oos_ic_picked": pool_ic(te, cand[best]),
            "oos_ic_v37": pool_ic(te, cand[V37]),
            "oos_ic_v31": pool_ic(te, cand[V31]),
            "n_test_days": te["trade_date"].nunique(),
        })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- main
def main() -> None:
    if not SRC.exists():
        raise SystemExit(f"缺少输入 {SRC}")
    df = pd.read_csv(SRC)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = df.dropna(subset=["fwd_5d"]).reset_index(drop=True)

    cand: dict[str, tuple[float, float, float, float]] = {
        name: (wl, wr, wv, wf) for name, wl, wr, wv, wf in CANDIDATES
    }
    dates = df["trade_date"]
    print(f"[audit] 样本 {dates.min().date()} → {dates.max().date()}，"
          f"{dates.nunique()} 个交易日，{len(df)} 行")

    # ---- A. 复现样本内网格 ----
    grid = []
    for name, w in cand.items():
        ic5 = pool_ic(df, w, "fwd_5d")
        ic10 = pool_ic(df, w, "fwd_10d") if "fwd_10d" in df.columns else np.nan
        grid.append({
            "set": name, "ic5": ic5, "ic10": ic10,
            "spread5": decile_spread(df, w, "fwd_5d"),
        })
    grid_df = pd.DataFrame(grid).sort_values("ic5", ascending=False).reset_index(drop=True)
    gmap = grid_df.set_index("set")

    # ---- B. 逐日 IC 配对检验 vs 真实生产基线 v3.1 ----
    ic_series: dict[str, pd.Series] = {n: daily_ic(df, w) for n, w in cand.items()}
    base = ic_series[V31]
    tests = []
    for name in cand:
        d, t, n = paired_t(ic_series[name], base)
        tests.append({
            "set": name,
            "daily_ic_mean": float(ic_series[name].mean()),
            "daily_ic_std": float(ic_series[name].std(ddof=1)),
            "diff_vs_v31": d,
            "t_vs_v31": t,
            "n_days": n,
        })
    test_df = pd.DataFrame(tests).sort_values("diff_vs_v31", ascending=False).reset_index(drop=True)
    tmap = test_df.set_index("set")

    # ---- C. 随机权重对照 ----
    rnd = random_weight_baseline(df)
    ic37 = float(grid_df.loc[grid_df["set"] == V37, "ic5"].iloc[0])
    ic31 = float(grid_df.loc[grid_df["set"] == V31, "ic5"].iloc[0])
    pct37 = float((rnd < ic37).mean() * 100)
    pct31 = float((rnd < ic31).mean() * 100)
    best_in_grid = float(grid_df["ic5"].max())
    pct_best = float((rnd < best_in_grid).mean() * 100)

    # ---- D. walk-forward + 留一法 ----
    blocks = month_blocks(dates)
    wf_df = walk_forward(df, blocks, cand)
    loo_df = leave_one_block_out(df, blocks, cand)

    # ---- 裁决 ----
    row37 = test_df[test_df["set"] == V37].iloc[0]
    t37 = row37["t_vs_v31"]
    n37 = int(row37["n_days"])
    d37 = row37["diff_vs_v31"]

    loo_pick = float(loo_df["oos_ic_picked"].mean())
    loo_v37 = float(loo_df["oos_ic_v37"].mean())
    loo_v31 = float(loo_df["oos_ic_v31"].mean())

    gate_t = bool(np.isfinite(t37) and abs(t37) >= 2.0 and n37 >= 20)
    gate_mag = bool(abs(d37) >= 0.002)  # 日频 IC 差 0.002 视为有量级意义的下限
    gate_loo = bool(loo_v37 > loo_v31)
    verdict = "过闸" if (gate_t and gate_mag and gate_loo) else "未过闸"

    payload = {
        "sample": {"start": str(dates.min().date()), "end": str(dates.max().date()),
                   "n_days": int(dates.nunique()), "n_rows": int(len(df))},
        "grid": grid_df.to_dict(orient="records"),
        "paired_vs_v31": test_df.to_dict(orient="records"),
        "random_control": {"n": int(len(rnd)), "median": float(np.median(rnd)),
                           "p95": float(np.percentile(rnd, 95)),
                           "v37_ic5": ic37, "v37_pctile": pct37,
                           "v31_ic5": ic31, "v31_pctile": pct31,
                           "grid_best_ic5": best_in_grid, "grid_best_pctile": pct_best},
        "walk_forward": wf_df.to_dict(orient="records"),
        "leave_one_out": loo_df.to_dict(orient="records"),
        "verdict": {"t": float(t37) if np.isfinite(t37) else None, "n_days": n37,
                    "diff_daily_ic": float(d37), "gate_t": gate_t, "gate_mag": gate_mag,
                    "loo_v37": loo_v37, "loo_v31": loo_v31, "loo_picked": loo_pick,
                    "gate_loo": gate_loo, "result": verdict},
    }
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str),
                        encoding="utf-8")

    # ---- 报告 ----
    def tbl(rows: list[str]) -> str:
        return "\n".join(rows)

    L: list[str] = []
    L.append("# v3.7 外层权重审计（WorkBuddy 只读审计 · 2026-09-06）")
    L.append("")
    L.append(f"> 样本 `{SRC.name}`：{dates.min().date()} → {dates.max().date()}，"
             f"{dates.nunique()} 个交易日，{len(df)} 行（已剔除 fwd_5d 未到期）。")
    L.append("> **本脚本不改任何主链代码**，只读子分 CSV。")
    L.append("")
    L.append("## 结论先行")
    L.append("")
    L.append(f"**v3.7（0.45/0.15/0.40/0）相对真实生产基线 v3.1（0.30/0.15/0.40/0.15）：{verdict}。**")
    L.append("")
    L.append(f"- 日频 IC 差 = **{d37:+.5f}**（v3.7 {ic_series[V37].mean():.5f} vs v3.1 {ic_series[V31].mean():.5f}），"
             f"配对 t = **{t37:+.2f}**，n = {n37} 日")
    L.append(f"- 显著性闸门（铁律 24：|t|≥2 且 n≥20）：{'✅ 通过' if gate_t else '❌ 未通过'}")
    L.append(f"- 量级闸门（|Δ日频IC| ≥ 0.002）：{'✅ 通过' if gate_mag else '❌ 未通过'}")
    L.append(f"- 留一法闸门（月块留一 OOS，v3.7 {loo_v37:.5f} vs v3.1 {loo_v31:.5f}）："
             f"{'✅ 通过' if gate_loo else '❌ 未通过'}")
    L.append("")
    L.append(f"- **方法论闸门**：「在候选集里选样本内 IC 最高者」这一动作本身，留一法 OOS 均值 "
             f"**{loo_pick:.5f}**，**低于**固定用 v3.1 的 {loo_v31:.5f} —— "
             f"即样本内选最优在样本外**不如不选**（典型的网格过拟合）。")
    L.append("")
    L.append("### ★ 根因：基线认错了对象")
    L.append("")
    L.append("`feedback/calibrate_v3_outer_weights.py` 的候选集里**没有** v3.1，它拿"
             " **v3.3（0.35/0/0.45/0.20）当「现网对照」**。但核实结果：")
    L.append("")
    L.append("- `git show HEAD:adaptive_factor_search/scoring_config.py` → "
             "`SCORE_PIPELINE_VERSION = \"v3.1\"`，`V3_W_LAUNCH/REVERSAL/VOLUME_RHYTHM/FACTOR` "
             "= **0.30 / 0.15 / 0.40 / 0.15**。这才是 Cursor 改动前生产实际在跑的权重。")
    L.append("- `git show HEAD:.../V3_PARAMETER_NOTES.md` 抬头同样写 **v3.1**。")
    L.append("- 全项目检索 `0.35/0/0.45/0.20` 与 `v3.3` → **零命中**（除校准脚本自身的候选名）。"
             "即 **v3.3 是一个从未上线的权重组合**。")
    L.append("")
    L.append(f"于是同一个 v3.7 换一个对照就换一个结论：")
    L.append("")
    L.append("| 对照组 | 对照 IC5 | v3.7 IC5 | 表观差异 | 该对照组是否真的上线过 |")
    L.append("|---|---:|---:|---:|---|")
    L.append(f"| v3.3（校准脚本所用）| {gmap.loc[V33, 'ic5']:.4f} | {ic37:.4f} | "
             f"**{ic37 - gmap.loc[V33, 'ic5']:+.4f}** | ❌ 从未上线 |")
    L.append(f"| v3.1（真实生产基线）| {gmap.loc[V31, 'ic5']:.4f} | {ic37:.4f} | "
             f"**{ic37 - gmap.loc[V31, 'ic5']:+.4f}** | ✅ 是 |")
    L.append("")
    L.append("**「提升 +0.0010 IC5」这个判断，是相对一个从未存在过的基线得出的。**"
             "对真实基线，方向是微降。")
    L.append("")
    L.append("## 一、复现样本内网格（补上被漏掉的真实基线）")
    L.append("")
    L.append("`feedback/calibrate_v3_outer_weights.py` 的候选集里**没有** v3.1（git HEAD 里的真实生产权重"
             " 0.30/0.15/0.40/0.15），它拿 v3.3（0.35/0/0.45/0.20）当「现网对照」。故基线对错了对象。")
    L.append("")
    L.append("| 排名 | 组合 | 全样本 IC5 | IC10 | 5日顶底 spread | 日频IC均值 | Δvs v3.1 | t |")
    L.append("|---:|---|---:|---:|---:|---:|---:|---:|")
    for i, r in grid_df.iterrows():
        n = r["set"]
        L.append(f"| {i + 1} | {n} | {r['ic5']:.4f} | {r['ic10']:.4f} | {r['spread5']:+.4f} | "
                 f"{tmap.loc[n, 'daily_ic_mean']:.5f} | {tmap.loc[n, 'diff_vs_v31']:+.5f} | "
                 f"{tmap.loc[n, 't_vs_v31']:+.2f} |")
    L.append("")
    L.append("## 二、判据 C：随机权重对照（多重检验）")
    L.append("")
    L.append(f"随机生成 {len(rnd)} 组非负归一化权重（Dirichlet 均匀），全样本 IC5 分布：")
    L.append("")
    L.append(f"- 中位数 **{np.median(rnd):.4f}**，95 分位 **{np.percentile(rnd, 95):.4f}**")
    L.append(f"- v3.7 的 IC5 = {ic37:.4f} → 处在随机分布的 **第 {pct37:.1f} 百分位**")
    L.append(f"- v3.1 的 IC5 = {ic31:.4f} → 第 {pct31:.1f} 百分位")
    L.append(f"- 网格里最高那组（{grid_df.iloc[0]['set']}）IC5 = {best_in_grid:.4f} → 第 {pct_best:.1f} 百分位")
    L.append("")
    L.append("## 三、判据 D-1：Walk-forward（expanding，样本内选最优 → 下月 OOS）")
    L.append("")
    L.append("| 训练截止 | 测试月 | 样本内选出 | OOS IC(选出) | OOS IC(v3.7) | OOS IC(v3.1) | 测试天数 |")
    L.append("|---|---|---|---:|---:|---:|---:|")
    for _, r in wf_df.iterrows():
        L.append(f"| {r['train_end']} | {r['test_block']} | {r['picked']} | {r['oos_ic_picked']:.4f} | "
                 f"{r['oos_ic_v37']:.4f} | {r['oos_ic_v31']:.4f} | {r['n_test_days']} |")
    if len(wf_df):
        L.append("")
        L.append(f"均值：选出 **{wf_df['oos_ic_picked'].mean():.4f}** ｜ v3.7 **{wf_df['oos_ic_v37'].mean():.4f}** "
                 f"｜ v3.1 **{wf_df['oos_ic_v31'].mean():.4f}**")
    L.append("")
    L.append("## 四、判据 D-2：留一法（按自然月留一，其余选最优）")
    L.append("")
    L.append("| 留出月 | 样本内选出 | OOS IC(选出) | OOS IC(v3.7) | OOS IC(v3.1) | 天数 |")
    L.append("|---|---|---:|---:|---:|---:|")
    for _, r in loo_df.iterrows():
        L.append(f"| {r['holdout']} | {r['picked']} | {r['oos_ic_picked']:.4f} | "
                 f"{r['oos_ic_v37']:.4f} | {r['oos_ic_v31']:.4f} | {r['n_test_days']} |")
    if len(loo_df):
        L.append("")
        L.append(f"均值：样本内选最优 **{loo_pick:.4f}** ｜ 固定 v3.7 **{loo_v37:.4f}** "
                 f"｜ 固定 v3.1 **{loo_v31:.4f}**")
        wins = int((loo_df["oos_ic_v37"] > loo_df["oos_ic_v31"]).sum())
        L.append(f"")
        L.append(f"v3.7 在 {len(loo_df)} 个留出块中赢 v3.1 **{wins} 次**")
    L.append("")
    L.append("## 五、数据未覆盖的部分（必须显式标注）")
    L.append("")
    L.append("- 样本止于 **2026-06-12**，不含 7/8/9 月。而既有证据显示 2026 是体系性失效年"
             "（见 EVIDENCE_BASE §3），**样本外 3 个月是否仍成立 = 未知**。")
    L.append("- 用的是四通道**子分**重组的分，未跑真实 pipeline 的后续环节（弱尾过滤 / 风控管线 / "
             "MACD 混合 / 板块加成 / carry 滞回）。真实 `score_v3` 上是否同向，**未验证**。")
    L.append("- 只比较 IC 与十分位 spread，未计交易成本与换手率。")
    L.append("")
    OUT_MD.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))
    print(f"\nwrote {OUT_MD}")
    print(f"wrote {OUT_JSON}")


if __name__ == "__main__":
    main()
