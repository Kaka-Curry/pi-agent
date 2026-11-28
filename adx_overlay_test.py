#!/usr/bin/env python
"""ADX 集中能否落地：Top10 内按 ADX 挑 k 只 vs Top10 等权，净收益是否真的更高？

由来：indicator_incremental_test.py 发现「Top10 内 ADX 高3 − 低3 = +107.6 bp/期，
留一法全正」。但那是**组内排序差**，不等于可落地——
系统关心的是「换成 ADX 集中后，我的组合是变好还是变差」，且必须扣掉换手成本。

**判定标准（项目铁律）**
  · 因变量 = 池内超额（个股 − 当日池内其余），基准统一，与 §3.5 口径一致
  · 底线：**留一法最差 > 0**（去掉任何一天仍为正）
  · 分段：前半 / 后半提升量**同号**（铁律 20：用绝对水平会被环境放大器骗）
  · 净收益 = 毛提升 − 换手增量成本（单边 0.20%，与 turnover_scan 同口径）
  · 阈值扫描 3×3 = 9 组合 → **多重检验**，过闸也只能当方向性线索（铁律 21）

用法：
    ./.venv/bin/python adx_overlay_test.py --h 4
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

import indicator_incremental_test as IIT

OUT_JSON = Path("data/adx_overlay_test.json")
COST_ONE_WAY_PCT = 0.20      # 与 turnover_scan.py 默认一致
TRADING_DAYS = 242


def _turnover(sets: list[set]) -> float:
    """相邻两期集合的对称差 / (2×平均大小)，与 turnover_scan 口径一致。"""
    if len(sets) < 2:
        return float("nan")
    vals = []
    for a, b in zip(sets[:-1], sets[1:]):
        if not a and not b:
            continue
        vals.append(len(a ^ b) / max(len(a | b), 1))
    return float(np.mean(vals)) if vals else float("nan")


def _pair_stats(diffs: pd.Series) -> dict:
    v = diffs.dropna().values
    if len(v) < 20:
        return {"mean_bp": float("nan"), "t": float("nan"), "loo_min_bp": float("nan"),
                "n": int(len(v)), "gate_pass": False}
    t = float(stats.ttest_1samp(v, 0).statistic)
    tot = v.sum()
    loo = (tot - v) / (len(v) - 1)
    return {"mean_bp": float(v.mean() * 1e4), "t": t, "loo_min_bp": float(loo.min() * 1e4),
            "n": int(len(v)), "gate_pass": bool(loo.min() > 0 and t > 2.0)}


def build_matrix(feat: pd.DataFrame, ex: pd.DataFrame, top10: dict[str, list],
                 score: dict[tuple, float] | None):
    """把 Top10 每天的 ADX / 超额 / score 排成定长矩阵，供向量化置换检验。"""
    dates = sorted(d for d in top10 if d in feat.index and d in ex.index)
    codes = sorted({c for d in dates for c in top10[d]})
    n, m = len(dates), 10
    A = np.full((n, m), np.nan)
    Y = np.full((n, m), np.nan)
    S = np.full((n, m), np.nan)
    for i, dt in enumerate(dates):
        cs = [c for c in top10[dt] if c in feat.columns and c in ex.columns][:m]
        A[i, :len(cs)] = feat.loc[dt, cs].values
        Y[i, :len(cs)] = ex.loc[dt, cs].values
        if score:
            S[i, :len(cs)] = [score.get((dt, c), np.nan) for c in cs]
    return dates, A, Y, S


def weighted_test(A: np.ndarray, Y: np.ndarray, dates, power: float = 1.0) -> dict:
    """ADX 加权（不改变持股数量，风险敞口不变）——最容易落地的形式。

    权重 ∝ ADX 在当日 Top10 内的排名（1..n）^power，归一化。
    对照 = Top10 等权。这样排除了「少买几只」的一切争议。
    """
    diffs = []
    for i in range(len(dates)):
        a, y = A[i], Y[i]
        m = ~np.isnan(a) & ~np.isnan(y)
        if m.sum() < 6:
            continue
        a, y = a[m], y[m]
        r = pd.Series(a).rank().values ** power
        w = r / r.sum()
        diffs.append(float((w * y).sum() - y.mean()))
    s = pd.Series(diffs, index=pd.DatetimeIndex(dates[:len(diffs)]))
    st = _pair_stats(s)
    yrs = pd.Series(s.index).dt.year
    st["by_year_bp"] = {str(yy): float(s[yrs.values == yy].mean() * 1e4)
                        for yy in sorted(set(yrs))}
    half = len(s) // 2
    st["first_half_bp"] = float(s.iloc[:half].mean() * 1e4)
    st["second_half_bp"] = float(s.iloc[half:].mean() * 1e4)
    st["split_same_sign"] = bool(st["first_half_bp"] * st["second_half_bp"] > 0)
    return st


def perm_test(Y: np.ndarray, k: int, observed_bp: float, B: int = 2000,
              seed: int = 7) -> dict:
    """置换检验：Top10 内**随机**挑 k 只，481 天平均提升的经验分布。

    目的：排除「只是少买几只导致方差放大」的替代解释——
    §4.6 已证 Top3 集中度无效，若这里随机挑也能拿到同等提升，则 ADX 无信息。
    """
    rng = np.random.default_rng(seed)
    n, m = Y.shape
    valid = ~np.isnan(Y)
    base = np.nanmean(np.where(valid, Y, np.nan), axis=1)
    means = np.empty(B)
    for b in range(B):
        r = rng.random((n, m))
        r[~valid] = np.inf                       # 缺失位排到最后
        idx = np.argsort(r, axis=1)[:, :k]
        sel = np.take_along_axis(np.where(valid, Y, np.nan), idx, axis=1)
        means[b] = np.nanmean(np.nanmean(sel, axis=1) - base)
    p = float((means >= observed_bp / 1e4).mean())
    return {"random_mean_bp": float(means.mean() * 1e4),
            "random_std_bp": float(means.std() * 1e4),
            "p_value": p, "B": B}


def score_topk_test(S: np.ndarray, Y: np.ndarray, dates, k: int) -> dict:
    """负对照：按 score_v3 取前 k（§4.6 已知不过闸），验证框架能复现既有结论。"""
    diffs = []
    for i in range(len(dates)):
        s, y = S[i], Y[i]
        m = ~np.isnan(s) & ~np.isnan(y)
        if m.sum() < 6:
            continue
        s, y = s[m], y[m]
        kk = min(k, len(s))
        diffs.append(float(y[np.argsort(-s)[:kk]].mean() - y.mean()))
    return _pair_stats(pd.Series(diffs))


def run(feat: pd.DataFrame, ex: pd.DataFrame, top10: dict[str, list],
        thr: float, k: int) -> dict:
    """按 ADX≥thr 在 Top10 内取最高 k 只；不足 k 只则退化为 Top10 等权（真实可执行）。"""
    dates = sorted(top10)
    diffs, sel_sets, base_sets, used = [], [], [], []
    for dt in dates:
        codes = [c for c in top10[dt] if c in feat.columns and c in ex.columns]
        if len(codes) < 6 or dt not in feat.index or dt not in ex.index:
            continue
        a = feat.loc[dt, codes].astype(float)
        y = ex.loc[dt, codes].astype(float)
        m = a.notna() & y.notna()
        a, y = a[m], y[m]
        if len(a) < 6:
            continue
        base = float(y.mean())
        elig = a[a >= thr]
        if len(elig) >= k:
            picked = elig.nlargest(k).index
        elif len(elig) >= 2:
            picked = elig.index                     # 不足 k 只就买全部合格者
        else:
            picked = a.index                        # 一个都不合格 → 等权，不集中
        diffs.append(float(y[picked].mean() - base))
        sel_sets.append(set(picked))
        base_sets.append(set(a.index))
        used.append(dt)

    s = pd.Series(diffs, index=pd.DatetimeIndex(used))
    st = _pair_stats(s)
    to_sel = _turnover(sel_sets)
    to_base = _turnover(base_sets)
    rebal_per_year = TRADING_DAYS / 4                # 持有 T+4
    # COST_ONE_WAY_PCT 是**百分数**（0.20 表示 0.20%），先 /100 再算；
    # ×2 = 卖旧 + 买新双边，×1e4 换 bp
    cost_bp_per_period = (to_sel - to_base) * 2 * (COST_ONE_WAY_PCT / 100) * 1e4
    st.update({
        "thr": thr, "k": k,
        "turnover_sel": to_sel, "turnover_base": to_base,
        "cost_bp_per_period": float(cost_bp_per_period),
        "net_bp_per_period": st["mean_bp"] - cost_bp_per_period,
        "net_bp_per_day": (st["mean_bp"] - cost_bp_per_period) / 4,
        "cost_pct_per_year": float((to_sel - to_base) * rebal_per_year * 2
                                   * COST_ONE_WAY_PCT / 100),
        "gate_pass_net": bool(st["loo_min_bp"] - cost_bp_per_period > 0 and st["t"] > 2.0),
    })
    # 按年分解（§3.5 口径：2026 是强 alpha 年，必须看是否只靠它）
    yrs = pd.Series(s.index).dt.year
    st["by_year_bp"] = {str(y): float(s[yrs.values == y].mean() * 1e4)
                        for y in sorted(set(yrs))}
    # 分段：前半 / 后半同号（铁律 20：分段必须看提升量，且同号）
    half = len(s) // 2
    st["first_half_bp"] = float(s.iloc[:half].mean() * 1e4)
    st["second_half_bp"] = float(s.iloc[half:].mean() * 1e4)
    st["split_same_sign"] = bool(st["first_half_bp"] * st["second_half_bp"] > 0)
    return st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--h", type=int, default=4)
    args = ap.parse_args()

    picks = pd.read_csv(IIT.PICKS_CSV, usecols=["trade_date", "ts_code",
                                                "rank_today_v3", "score_v3"],
                        dtype={"trade_date": str})
    picks = picks[picks["rank_today_v3"] <= 10]
    picks["dt"] = pd.to_datetime(picks["trade_date"], format="%Y%m%d", errors="coerce")
    picks = picks.dropna(subset=["dt"])
    top10 = {dt: g["ts_code"].tolist() for dt, g in picks.groupby("dt")}
    dates = sorted(set(picks["trade_date"]))
    print(f"评估日 {len(dates)} 天，Top10 名单 {len(top10)} 组，持有 T+{args.h}")

    print("装载面板 + 构造特征 …")
    o = IIT.load_panel(500, dates)
    adx = IIT.compute_adx(o)["adx14"]
    ex = IIT.forward_excess(o, args.h)
    ex = ex.loc[[d for d in ex.index if d.strftime("%Y%m%d") in set(dates)]]

    print("\n阈值 × 集中度扫描（单边成本 0.20%）")
    print(f"{'thr':>5}{'k':>3}{'毛bp/期':>10}{'t':>7}{'留一最差':>10}"
          f"{'换手sel':>9}{'换手base':>10}{'成本bp':>9}{'净bp/期':>10}{'净bp/天':>9}  判定")
    rows = []
    for thr in (20.0, 25.0, 30.0):
        for k in (3, 5):
            r = run(adx, ex, top10, thr, k)
            rows.append(r)
            verdict = ("✅净过闸" if r["gate_pass_net"] and r["split_same_sign"]
                       else "❌")
            if r["gate_pass_net"] and not r["split_same_sign"]:
                verdict = "⚠️分段异号"
            print(f"{thr:>5.0f}{k:>3}{r['mean_bp']:>+10.1f}{r['t']:>+7.2f}"
                  f"{r['loo_min_bp']:>+10.1f}{r['turnover_sel']:>9.3f}"
                  f"{r['turnover_base']:>10.3f}{r['cost_bp_per_period']:>+9.1f}"
                  f"{r['net_bp_per_period']:>+10.1f}{r['net_bp_per_day']:>+9.1f}  {verdict}")

    print("\n分段（前半 / 后半，毛提升 bp/期）:")
    for r in rows:
        print(f"  thr={r['thr']:.0f} k={r['k']}: 前半 {r['first_half_bp']:+7.1f} | "
              f"后半 {r['second_half_bp']:+7.1f} → "
              f"{'同号 ✅' if r['split_same_sign'] else '异号 ❌'}")

    print("\n按年（毛提升 bp/期，§3.5 要求看是否只靠 2026）:")
    for r in rows:
        ys = " | ".join(f"{k}:{v:+.1f}" for k, v in r["by_year_bp"].items())
        print(f"  thr={r['thr']:.0f} k={r['k']}: {ys}")

    # ---- 决定性对照：随机挑 k 只（排除集中度/方差放大的替代解释） ----
    score_map = {(dt, c): s for dt, c, s in
                 zip(picks["dt"], picks["ts_code"], picks["score_v3"])}
    dates_m, A, Y, S = build_matrix(adx, ex, top10, score_map)
    print("\n置换检验（Top10 内随机挑 k 只，B=2000）——排除「少买几只=方差放大」:")
    perm = {}
    for k in (3, 5):
        obs = next(r["mean_bp"] for r in rows if r["k"] == k and r["thr"] == 25.0)
        p = perm_test(Y, k, obs)
        perm[f"k={k}"] = p
        print(f"  k={k}: ADX 实测 {obs:+.1f} bp | 随机期望 {p['random_mean_bp']:+.1f} ± "
              f"{p['random_std_bp']:.1f} bp | p={p['p_value']:.4f} "
              f"→ {'ADX 有真信息 ✅' if p['p_value'] < 0.05 else '与随机无异 ❌'}")

    print("\n负对照（按 score_v3 取前 k，§4.6 已知 Top3 不过闸 → 用于自证框架）:")
    neg = {}
    for k in (3, 5):
        r = score_topk_test(S, Y, dates_m, k)
        neg[f"k={k}"] = r
        print(f"  score_top{k}: {r['mean_bp']:+.1f} bp t={r['t']:+.2f} "
              f"留一最差 {r['loo_min_bp']:+.1f} → "
              f"{'过闸' if r['gate_pass'] else '❌不过闸（与既有结论一致）'}")

    print("\nADX 加权（持股数不变，敞口不变 → 最易落地）:")
    wt = {}
    for p in (1.0, 2.0):
        r = weighted_test(A, Y, dates_m, power=p)
        wt[f"power={p}"] = r
        ys = " | ".join(f"{k}:{v:+.1f}" for k, v in r["by_year_bp"].items())
        print(f"  power={p}: {r['mean_bp']:+.1f} bp/期 t={r['t']:+.2f} "
              f"留一最差 {r['loo_min_bp']:+.1f} 分段 {'同号✅' if r['split_same_sign'] else '异号❌'} "
              f"→ {'✅过闸' if r['gate_pass'] and r['split_same_sign'] else '❌'}")
        print(f"      按年: {ys}")

    OUT_JSON.write_text(json.dumps({"h": args.h, "cost_way_pct": COST_ONE_WAY_PCT,
                                    "rows": rows, "permutation": perm,
                                    "neg_control": neg, "weighted": wt},
                                   ensure_ascii=False, indent=2, default=float))
    print(f"\n→ {OUT_JSON}")


if __name__ == "__main__":
    main()
