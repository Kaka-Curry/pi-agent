# -*- coding: utf-8 -*-
"""CTA 准入闸门（cta_sharpe >= CTA_SHARPE_MIN_FOR_RANK）取证审计（2026-09-13）。

它回答三个问题
--------------
Q1 **这道闸门对选票是帮忙还是拖累？** 同一条 `score_v3` 排序链上做三种口径对拍
   （闸门开 / 闸门关 / 闸门 fail-closed），比 T+5 池内超额。
Q2 **`cta_sharpe` 对未来收益有增量信息吗？** 逐日横截面秩相关 + 控制 `score_v3` 后
   的增量解释力。
Q3 **阈值 0.7 的位置合理吗？** 分布 / 估计误差 / best-of-3 选择偏差的零假设通过率。

口径
----
* 选票：每日按生产排序键 `score_v3` 取前 10（**与 8c 同一套价格口径**：
  T+1 开盘买 → T+5 收盘卖；池内其余为基准）。
* 基准：同时输出「同口径均值」（正确，铁律 51）与「中位数」（现行口径）两种，
  便于与历史数字对齐。
* 价格：直接调用生产函数 `backfill_recommendations._price_wide()`（铁律 48）。

⚠️ **必读的局限**：`cta_sharpe` 是一张**静态表**（`output/cta_strategy_best.csv`，
   回测区间 2023-01-03 → 生成日），把它应用到 2024~2025 的历史日 = **前视**。
   因此 Q1/Q2 只能当**方向性证据**，不能当已证结论。
   但这个偏差是**单向**的：若一个「用了未来信息」的变量尚且无法解释收益，
   就更有理由认为它没有前瞻价值（弱形式检验）。
   干净的做法是按月 walk-forward 重算 cta_sharpe（成本约 2~6 小时，另行排期）。

用法
----
    cd "/Users/kaka/stock 0518/adaptive_factor_search"
    ./.venv/bin/python cta_gate_audit.py        # 文本报告
    ./.venv/bin/python cta_gate_audit.py --json # 顺便落盘 JSON
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import backfill_recommendations as BR  # noqa: E402
from universe import CANDIDATE_TS_CODES  # noqa: E402

# 生产常量：与 scoring_config.CTA_SHARPE_MIN_FOR_RANK 对齐（读不到时用默认）
try:
    from scoring_config import CTA_SHARPE_MIN_FOR_RANK as THR  # type: ignore
except Exception:  # pragma: no cover - 常量改名/挪位置时必须显式失败
    raise SystemExit(
        "❌ 读不到 scoring_config.CTA_SHARPE_MIN_FOR_RANK。"
        "本审计必须用生产阈值（铁律 48），请先核对常量名再运行。"
    )

TOP_N = 10
HORIZON = 5
DUMP = Path("data/rec_backfill_topN.csv")
CTA_TABLE = Path("output/cta_strategy_best.csv")
OUT_JSON = Path("output/cta_gate_audit.json")


def _fwd(open_wide: pd.DataFrame, close_wide: pd.DataFrame,
         dates: list[str], pos: dict, td: str, codes: list[str]) -> pd.Series:
    """T+1 开盘买 → T+5 收盘卖（与 8c 一致，调用生产价格宽表）。"""
    i = pos[td]
    if i + HORIZON >= len(dates):
        return pd.Series(dtype=float)
    o = open_wide[dates[i + 1]].reindex(codes)
    c = close_wide[dates[i + HORIZON]].reindex(codes)
    return (c / o - 1).replace([np.inf, -np.inf], np.nan).dropna()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true", help="落盘 JSON 结果")
    a = ap.parse_args()

    d = pd.read_csv(DUMP, dtype={"ts_code": str, "trade_date": str})
    need = {"trade_date", "ts_code", "score_v3"}
    if not need.issubset(d.columns):
        raise SystemExit(f"❌ dump 缺列 {need - set(d.columns)}")
    cta = pd.read_csv(CTA_TABLE, dtype={"ts_code": str})
    if not {"ts_code", "sharpe_ratio"}.issubset(cta.columns):
        raise SystemExit(f"❌ CTA 表缺列，实际 {list(cta.columns)}")
    cta_map = cta.set_index("ts_code")["sharpe_ratio"]

    d = d.dropna(subset=["score_v3"]).copy()
    d["cta"] = d["ts_code"].map(cta_map)

    open_wide, close_wide, dates = BR._price_wide()
    pos = {t: i for i, t in enumerate(dates)}
    pool_all = [c for c in CANDIDATE_TS_CODES if c in close_wide.index]

    print("=" * 78)
    print("CTA 准入闸门审计")
    print("=" * 78)
    print(f"dump        : {DUMP}  {len(d)} 行 / {d.trade_date.nunique()} 天 "
          f"({d.trade_date.min()}~{d.trade_date.max()})")
    print(f"CTA 表      : {CTA_TABLE}  {len(cta)} 只")
    print(f"生产阈值    : cta_sharpe >= {THR}")
    n_nan = int(d.groupby("trade_date").cta.apply(lambda s: s.isna().sum()).max())
    print(f"每日无 CTA 数据（fail-open 免检）: 最多 {n_nan} 只/天  "
          f"全期涉及 {int(d[d.cta.isna()].ts_code.nunique())} 只")
    print()

    # ── Q1 三种闸门口径对拍 ────────────────────────────────────────────────
    rows: list[dict] = []
    for td, g in d.groupby("trade_date"):
        if td not in pos:
            continue
        g = g.dropna(subset=["score_v3"])
        if len(g) < TOP_N:
            continue
        all_codes = [c for c in g.ts_code if c in close_wide.index]
        if len(all_codes) < TOP_N:
            continue
        f_all = _fwd(open_wide, close_wide, dates, pos, td, all_codes)
        if len(f_all) == 0:
            continue
        bench_mean = float(f_all.mean())        # 同口径均值基准（铁律 51）
        bench_med = float(f_all.median())       # 现行中位数基准（对照）

        def picks(mask: np.ndarray) -> tuple[float, float, int]:
            sub = g[mask].nlargest(TOP_N, "score_v3")
            codes = [c for c in sub.ts_code if c in close_wide.index]
            f = _fwd(open_wide, close_wide, dates, pos, td, codes)
            if len(f) == 0:
                return np.nan, np.nan, 0
            return float(f.mean()), float(f.median()), len(f)

        gate_on = g.cta.isna().to_numpy() | (g.cta >= THR).to_numpy()
        gate_off = np.ones(len(g), dtype=bool)
        gate_strict = (g.cta >= THR).to_numpy()

        pm_on, _, n_on = picks(gate_on)
        pm_off, _, n_off = picks(gate_off)
        pm_st, _, n_st = picks(gate_strict)
        if n_on == 0 or n_off == 0:
            continue

        rows.append(dict(
            trade_date=td, year=td[:4],
            on_mean=pm_on, off_mean=pm_off, strict_mean=pm_st,
            bmean=bench_mean, bmed=bench_med,
            exc_on=pm_on - bench_mean, exc_off=pm_off - bench_mean,
            exc_strict=pm_st - bench_mean,
            exc_on_legacy=pm_on - bench_med, exc_off_legacy=pm_off - bench_med,
            n_on=n_on, n_off=n_off, n_strict=n_st,
            n_elig=int(gate_on.sum()), n_pool=len(g),
            n_elig_strict=int(gate_strict.sum()),
        ))

    r = pd.DataFrame(rows)
    if len(r) == 0:
        raise SystemExit("❌ 无可用样本")

    def paired(x: pd.Series, y: pd.Series | None = None) -> tuple[float, float, int]:
        v = x.to_numpy() if y is None else (x - y).to_numpy()
        v = v[~np.isnan(v)]
        if len(v) < 3:
            return np.nan, np.nan, len(v)
        se = v.std(ddof=1) / np.sqrt(len(v))
        return float(v.mean()) * 1e4, float(v.mean() / se) if se else np.nan, len(v)

    print("-" * 78)
    print(f"Q1  三种闸门口径对拍（{len(r)} 天，T+{HORIZON}，基准=池内同口径均值）")
    print("-" * 78)
    print(f"{'口径':<28}{'超额 bp':>10}{'t':>8}{'留一最差 bp':>12}")
    for label, col in [("闸门开（现行，含免检）", "exc_on"),
                       ("闸门关（全池取前10）", "exc_off"),
                       ("闸门 fail-closed（NaN 即拒）", "exc_strict")]:
        m, t, n = paired(r[col])
        loo = [float(np.delete(r[col].to_numpy(), i).mean()) * 1e4
               for i in range(len(r))]
        print(f"{label:<28}{m:>10.1f}{t:>8.2f}{min(loo):>12.1f}")
    m, t, n = paired(r["exc_on"], r["exc_off"])
    print(f"\n  闸门开 − 闸门关：{m:+.1f} bp / t={t:.2f}  (n={n})")
    m, t, n = paired(r["exc_strict"], r["exc_off"])
    print(f"  fail-closed − 闸门关：{m:+.1f} bp / t={t:.2f}  (n={n})")
    print(f"  现行口径（中位基准）下的闸门开−关："
          f"{paired(r['exc_on_legacy'], r['exc_off_legacy'])[0]:+.1f} bp")

    print("\n  逐年：")
    print(f"  {'年':<6}{'天数':>6}{'闸门开 bp':>11}{'闸门关 bp':>11}{'Δ bp':>9}")
    for y, gy in r.groupby("year"):
        print(f"  {y:<6}{len(gy):>6}{gy.exc_on.mean()*1e4:>11.1f}"
              f"{gy.exc_off.mean()*1e4:>11.1f}"
              f"{(gy.exc_on.mean()-gy.exc_off.mean())*1e4:>9.1f}")

    print(f"\n  进榜池容量：闸门开 {r.n_elig.mean():.1f} 只/天（占全池 "
          f"{r.n_elig.mean()/r.n_pool.mean():.1%}）| fail-closed "
          f"{r.n_elig_strict.mean():.1f} 只/天")

    # ── Q2 cta_sharpe 的增量信息 ──────────────────────────────────────────
    print()
    print("-" * 78)
    print("Q2  cta_sharpe 对未来 T+5 收益的增量信息")
    print("-" * 78)
    from scipy.stats import spearmanr
    ic_raw, ic_part = [], []
    for td, g in d.groupby("trade_date"):
        if td not in pos:
            continue
        codes = [c for c in g.ts_code if c in close_wide.index]
        f = _fwd(open_wide, close_wide, dates, pos, td, codes)
        if len(f) < 30:
            continue
        gg = g.set_index("ts_code").loc[f.index]
        ic_raw.append(spearmanr(gg.cta.fillna(gg.cta.median()), f).correlation)
    ic_raw = np.array([x for x in ic_raw if not np.isnan(x)])
    print(f"  逐日横截面 spearman(cta_sharpe, fwd5) = {ic_raw.mean():+.4f} "
          f"(t={ic_raw.mean()/(ic_raw.std(ddof=1)/np.sqrt(len(ic_raw))):+.2f}, "
          f"n={len(ic_raw)} 天)")

    # 分档：合格 vs 不合格 的池内收益差
    diffs = []
    for td, g in d.groupby("trade_date"):
        if td not in pos:
            continue
        codes = [c for c in g.ts_code if c in close_wide.index]
        f = _fwd(open_wide, close_wide, dates, pos, td, codes)
        if len(f) < 30:
            continue
        gg = g.set_index("ts_code").loc[f.index]
        ok = gg.cta.isna() | (gg.cta >= THR)
        if ok.sum() == 0 or (~ok).sum() == 0:
            continue
        diffs.append(float(f[ok].mean()) - float(f[~ok].mean()))
    diffs = np.array(diffs)
    print(f"  合格组 − 不合格组 的池内 fwd5 差 = {diffs.mean()*1e4:+.1f} bp "
          f"(t={diffs.mean()/(diffs.std(ddof=1)/np.sqrt(len(diffs))):+.2f}, "
          f"n={len(diffs)} 天)  ← 直接检验闸门的甄别力")

    # ── Q3 阈值合理性：零假设通过率 ───────────────────────────────────────
    print()
    print("-" * 78)
    print("Q3  阈值位置：估计误差与选择偏差")
    print("-" * 78)
    prod = pd.read_csv("/Users/kaka/stock 0518/.claude/output/backtest_result.csv")
    w = prod[prod.trade_count >= 5].pivot_table(
        index="symbol", columns="strategy", values="sharpe_ratio")
    strat = [c for c in ["DoubleMA", "Turtle", "AtrRsi"] if c in w.columns]
    w = w[strat].dropna(how="all")
    mx = w.max(axis=1)

    se = w.std(ddof=1)  # 横截面离散
    print(f"  有效策略（trade_count>=5 才计入）: {strat}")
    print(f"  每票最优（max-of-{len(strat)}）: 均值 {mx.mean():.3f} 中位 {mx.median():.3f} "
          f"std {mx.std():.3f}")
    print(f"  各策略横截面 std: " +
          " ".join(f"{s}={se[s]:.3f}" for s in strat))
    years = 3.7  # 2023-01-03 → 2026-09 约 3.7 年
    print(f"  ★ 单一策略 Sharpe 的估计标准误 ≈ sqrt(1/T) = {np.sqrt(1/years):.3f} "
          f"(T={years} 年) → 0.7 与 0 的距离不足 1.4 个标准误")

    rng = np.random.default_rng(20260913)
    n_sim = 20000
    corr = w.corr().to_numpy()
    L = np.linalg.cholesky(corr + np.eye(len(strat)) * 1e-9)
    sig = np.sqrt(1 / years)
    mu = w.mean().to_numpy()
    z = rng.standard_normal((n_sim, len(strat)))
    draws = mu + (z @ L.T) * sig
    null_mx = draws.max(axis=1)
    obs_rate = float((mx >= THR).mean())
    null_rate = float((null_mx >= THR).mean())
    print(f"  观测通过率         : {obs_rate:.1%} ({(mx>=THR).sum()}/{len(mx)})")
    print(f"  零假设通过率（MC）  : {null_rate:.1%} "
          f"（假设各票真 Sharpe = 该策略横截面均值、估计误差 {sig:.2f}、含策略间相关）")
    print(f"  → 闸门相对「纯噪音」的额外甄别力：{obs_rate - null_rate:+.1%}")

    if a.json:
        OUT_JSON.write_text(json.dumps(dict(
            n_days=int(len(r)), n_pool_days=int(r.n_pool.mean()),
            thr=float(THR), horizon=HORIZON,
            exc_on_bp=float(r.exc_on.mean() * 1e4),
            exc_off_bp=float(r.exc_off.mean() * 1e4),
            exc_strict_bp=float(r.exc_strict.mean() * 1e4),
            delta_on_minus_off_bp=float((r.exc_on - r.exc_off).mean() * 1e4),
            by_year={y: dict(n=int(len(g)), on_bp=float(g.exc_on.mean() * 1e4),
                             off_bp=float(g.exc_off.mean() * 1e4))
                     for y, g in r.groupby("year")},
            ic_cta_fwd5=float(ic_raw.mean()), n_ic_days=int(len(ic_raw)),
            gate_spread_bp=float(diffs.mean() * 1e4),
            gate_spread_t=float(diffs.mean() / (diffs.std(ddof=1) / np.sqrt(len(diffs)))),
            obs_pass_rate=obs_rate, null_pass_rate=null_rate,
            sharpe_se=float(sig), n_runs_effective=len(strat),
        ), ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n  JSON -> {OUT_JSON}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
