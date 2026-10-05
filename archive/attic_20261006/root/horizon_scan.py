#!/usr/bin/env python
"""持有周期扫描 —— 回答「推荐买入后该拿多久」。

背景（2026-09-05）：500 天重放显示 T+10 超额 +3.80% > T+5 +2.05%，
看起来「拿越久越好」。但周期越长绝对收益自然越高，这是**尺度假象**。
本脚本用两种资金口径把尺度归一化，并做按日配对检验 + 留一法闸门。

口径 A（单批轮动，资金只够一批）：年化 = (1+超额)^(250/N) - 1，扣双边成本
口径 B（满仓滚动，资金分 N 批同时跑）：日均超额 × 250 - 日均成本
两者都可能对，取决于实际资金占用方式，所以都算，都标口径。

注意：这里**不能**复用 attribute_picks.loo_gate —— 那个函数是「逐日剔除后
重算**行过滤**的收益差」，而本脚本要检验的是「两个周期的差」这种任意指标，
硬套会算错。改成预计算宽表后做通用留一（O(天数×周期数)，秒级）。

用法：
  ./.venv/bin/python horizon_scan.py
  ./.venv/bin/python horizon_scan.py --cost 0.15   # 单边成本 0.15%
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from backfill_recommendations import OUT_CSV, forward_returns  # noqa: E402

OUT_JSON = Path(__file__).parent / "data" / "horizon_scan.json"
HORIZONS = [1, 2, 3, 4, 5, 7, 10, 15, 20]
TRADING_DAYS = 250
REF = 5  # 配对检验的基准周期


def build(wide: pd.DataFrame, n: int) -> pd.Series:
    """第 d 天推荐的票，拿到 T+n 的日均超额（按持有天数归一化）。"""
    sub = wide.dropna(subset=[f"r{n}", f"bench{n}"])
    return ((sub[f"r{n}"] - sub[f"bench{n}"]).groupby(sub["trade_date"]).mean()) / n


def paired(series: dict[int, pd.Series], n: int) -> dict:
    """T+n 与 T+REF 的日均超额之差（按日聚类，配对检验）。

    两周期可验证天数不同（末尾几天长周期算不出），必须取交集再配对，
    否则是拿不同样本在比。公共日集合在留一法里保持固定，避免索引漂移。
    """
    if n == REF:
        return {"n_days": int(series[n].size), "diff_per_day": 0.0,
                "t_paired": np.nan, "days_n_wins": 0}
    common = series[n].index.intersection(series[REF].index)
    if len(common) < 10:
        return {}
    diff = series[n].loc[common] - series[REF].loc[common]
    t = (float(diff.mean() / (diff.std(ddof=1) / np.sqrt(len(diff))))
         if diff.std(ddof=1) > 0 else np.nan)
    return {"n_days": int(len(common)), "diff_per_day": float(diff.mean()),
            "t_paired": t, "days_n_wins": int((diff > 0).sum())}


def turnover(df: pd.DataFrame, n: int) -> float:
    """口径A 下每次调仓的实际换手率。

    不能假设「每轮全换一批」—— 实测 Top10 相邻两天平均保留 52.8%，
    按全换算成本会把短周期冤枉死（T+1 年成本被算成 100%）。
    这里按真实间隔 N 天算两批 Top10 的重叠。
    """
    sets = (df.groupby("trade_date")["ts_code"].apply(set)
            .sort_index())
    keys = list(sets.index)
    ov = []
    for i in range(len(keys) - n):
        a, b = sets[keys[i]], sets[keys[i + n]]
        if a and b:
            ov.append(len(a & b) / len(a | b))
    return float(1 - np.mean(ov)) if ov else 1.0


def loo_generic(series: dict[int, pd.Series], n: int, days: list) -> dict:
    """通用留一法：去掉任意一天，T+n vs T+REF 的日均优势是否仍为正。

    与 attribute_picks.loo_gate 的区别：那个针对行过滤，这个针对任意指标。
    判据同款 —— **去掉任何一天就变号 = 不过闸**。
    """
    s_n, s_ref = series[n], series[REF]
    common = s_n.index.intersection(s_ref.index)
    base = float(s_n.loc[common].mean() - s_ref.loc[common].mean())
    gains = []
    for d in days:
        keep = common.difference([d])
        if len(keep) < 10:
            continue
        gains.append(float(s_n.loc[keep].mean() - s_ref.loc[keep].mean()))
    if not gains:
        return {"ok": False, "reason": "样本不足"}
    g = np.array(gains)
    return {"ok": True, "base": base, "n_days": len(gains),
            "median": float(np.median(g)), "min": float(g.min()),
            "max": float(g.max()), "worst": float(g.min()),
            "pass": bool((g > 0).all())}


def main() -> int:
    ap = argparse.ArgumentParser(description="持有周期扫描")
    ap.add_argument("--cost", type=float, default=0.20,
                    help="单边交易成本 %%（含佣金+印花税+冲击，默认 0.20）")
    a = ap.parse_args()

    if not OUT_CSV.exists():
        print(f"❌ 找不到 {OUT_CSV}")
        return 1
    df = pd.read_csv(OUT_CSV, dtype={"trade_date": str})
    print(f"读 {OUT_CSV.name}：{len(df)} 行 / {df['trade_date'].nunique()} 个推荐日")
    print(f"单边成本假设 {a.cost:.2f}%\n")

    wide, _bm, _ctx = forward_returns(df, tuple(HORIZONS))
    series = {n: build(wide, n) for n in HORIZONS if f"r{n}" in wide.columns}

    rows = []
    for n in HORIZONS:
        col, bcol = f"r{n}", f"bench{n}"
        if col not in wide.columns:
            continue
        sub = wide.dropna(subset=[col])
        if len(sub) < 50:
            continue
        ex = sub[col] - sub[bcol]
        mean_ex = float(ex.mean())
        rounds = TRADING_DAYS / n
        to = turnover(df, n)
        # 口径A：每轮只有「换手的那部分」付成本，不是整批重买
        cost_a = rounds * 2 * a.cost / 100 * to
        cost_b = (2 * a.cost / 100) / n * TRADING_DAYS  # N 批并行摊销
        rows.append({
            "h": n, "turnover": to, "n_obs": int(len(sub)), "n_days": int(sub["trade_date"].nunique()),
            "mean_ret": float(sub[col].mean()), "mean_bench": float(sub[bcol].mean()),
            "mean_excess": mean_ex,
            "daily_excess_bp": mean_ex / n * 1e4,
            "annual_A_rotate": ((1 + mean_ex) ** rounds - 1 - cost_a) * 100,
            "annual_B_rolling": (mean_ex / n * TRADING_DAYS - cost_b) * 100,
            "cost_A_pct": cost_a * 100, "cost_B_pct": cost_b * 100,
            "win_rate": float((sub[col] > 0).mean()),
            "days_positive": int((ex.groupby(sub["trade_date"]).mean() > 0).sum()),
            "pct_lt_m5": float((sub[col] < -0.05).mean()),
            "pct_lt_m10": float((sub[col] < -0.10).mean()),
            "tail_per_day_pct": float((sub[col] < -0.05).mean()) / n * 100,
            **{f"p_{k}": v for k, v in paired(series, n).items()},
        })

    print("=" * 108)
    print("持有周期扫描（口径：T+1 开盘买 → T+N 收盘卖，基准 = 池内其余；成本单边 "
          f"{a.cost:.2f}%）")
    print("=" * 108)
    print(f"{'周期':<6}{'样本':>7}{'超额':>9}{'日均bp':>9}{'年化A':>10}{'年化B':>10}"
          f"{'胜率':>8}{'日为胜':>10}{'跌>5%':>8}{'日均尾部':>9}{'配对t':>8}")
    print("-" * 108)
    for r in rows:
        pt = r.get("p_t_paired", np.nan)
        pt_s = "    —" if not np.isfinite(pt) else f"{pt:>+8.2f}"
        print(f"  T+{r['h']:<3}{r['n_obs']:>7}{r['mean_excess']:>+9.2%}"
              f"{r['daily_excess_bp']:>9.1f}"
              f"{r['annual_A_rotate']:>+10.1f}{r['annual_B_rolling']:>+10.1f}"
              f"{r['win_rate']:>8.1%}{r['days_positive']:>6}/{r['n_days']:<4}"
              f"{r['pct_lt_m5']:>8.1%}{r['tail_per_day_pct']:>9.2f}{pt_s:>8}")

    # ── 跨年稳健性：500 天里 2026 贡献了最大超额，必须确认
    #    「短周期更优」不是某一年撑起来的 ──
    df["yr"] = df["trade_date"].str[:4]
    yrs = sorted(df["yr"].unique())
    print("\n【跨年稳健性】各年日均超额（bp/天）—— 看「最优周期」是否年年一致")
    print(f"{'年份':<8}{'推荐日':>7}" + "".join([f"{'T+'+str(n):>9}" for n in HORIZONS])
          + f"{'最优':>8}")
    by_year = {}
    for y in yrs:
        sub = df[df["yr"] == y]
        yy = sub["trade_date"].nunique()
        vals = []
        for n in HORIZONS:
            if n not in series:
                vals.append(np.nan)
                continue
            s = series[n]
            m = s.index.to_series().str[:4] == y
            vals.append(float(s[m].mean()) * 1e4 if m.sum() >= 20 else np.nan)
        arr = np.array(vals, dtype=float)
        best_i = int(np.nanargmax(arr)) if np.isfinite(arr).any() else -1
        best_h = HORIZONS[best_i] if best_i >= 0 else None
        by_year[y] = {"n_rec_days": int(yy),
                      "daily_bp": {f"T+{n}": (None if not np.isfinite(v) else round(v, 1))
                                   for n, v in zip(HORIZONS, vals)},
                      "best": best_h}
        best_s = f"T+{best_h}" if best_h else "—"
        print(f"  {y:<6}{yy:>7}" + "".join(
            [f"{v:>9.1f}" if np.isfinite(v) else f"{'—':>9}" for v in vals])
            + f"{best_s:>8}")

    # ── 合并对比：单个 T+N vs T+5 的配对 t 只有 +0.9~+1.5，都不显著。
    #    方向一致（短全正、长全负）比任何单个 t 更有信息量，
    #    所以把短周期(1-4)与长周期(7-20)各自合并后再配对检验。 ──
    SHORT, LONG = [1, 2, 3, 4], [7, 10, 15, 20]
    s_idx = series[SHORT[0]].index
    for n in SHORT[1:] + LONG:
        s_idx = s_idx.intersection(series[n].index)
    if len(s_idx) >= 30:
        sh = sum(series[n].loc[s_idx] for n in SHORT) / len(SHORT)
        lg = sum(series[n].loc[s_idx] for n in LONG) / len(LONG)
        diff = sh - lg
        t = float(diff.mean() / (diff.std(ddof=1) / np.sqrt(len(diff))))
        gains = []
        for d in s_idx:
            keep = s_idx.difference([d])
            gains.append(float(sh.loc[keep].mean() - lg.loc[keep].mean()))
        g = np.array(gains)
        contrast = {
            "n_days": int(len(s_idx)),
            "short_bp_per_day": float(sh.mean() * 1e4),
            "long_bp_per_day": float(lg.mean() * 1e4),
            "gap_bp_per_day": float(diff.mean() * 1e4),
            "t_paired": t,
            "days_short_wins": int((diff > 0).sum()),
            "loo_min_bp": float(g.min() * 1e4),
            "pass": bool((g > 0).all()),
        }
        print("\n【合并对比】短周期(T+1~4) 均值 vs 长周期(T+7~20) 均值，按日配对")
        print(f"  短 {sh.mean()*1e4:.2f} bp/天  长 {lg.mean()*1e4:.2f} bp/天  "
              f"差 {diff.mean()*1e4:+.2f} bp/天")
        print(f"  配对 t = {t:+.2f}   短周期胜 {int((diff>0).sum())}/{len(diff)} 天  "
              f"最差留一 {g.min()*1e4:+.2f} bp  "
              f"{'✅ 过闸' if (g > 0).all() else '❌ 不过闸'}")
    else:
        contrast = {}
        print(f"\n⚠️ 合并对比样本不足（公共日 {len(s_idx)} 天）")

    days = sorted(set().union(*[set(s.index) for s in series.values()]))
    print("\n【留一法闸门】—— 「T+N 日均优于 T+5」，去掉任意一天是否变号")
    gates = {}
    for n in HORIZONS:
        if n == REF or n not in series:
            continue
        g = loo_generic(series, n, days)
        gates[f"T+{n}_vs_T+5"] = g
        if not g.get("ok"):
            print(f"  T+{n:<3} ⚠️ {g['reason']}")
            continue
        print(f"  T+{n:<3} 优势 {g['base']*1e4:>+7.2f} bp/天  最差留一 {g['worst']*1e4:>+7.2f}  "
              f"{'✅ 过闸' if g['pass'] else '❌ 不过闸'}")

    best_a = max(rows, key=lambda r: r["annual_A_rotate"])
    best_b = max(rows, key=lambda r: r["annual_B_rolling"])

    # ── 成本敏感性：结论对成本假设稳不稳 ──
    print("\n【成本敏感性】口径A（单批轮动）在不同单边成本下的最优周期")
    print(f"{'单边成本':<10}" + "".join([f"{'T+'+str(r['h']):>10}" for r in rows]))
    sens = {}
    for c in [0.05, 0.10, 0.20, 0.30, 0.50]:
        vals = []
        for r in rows:
            n = r["h"]
            ca = (TRADING_DAYS / n) * 2 * c / 100 * r["turnover"]
            vals.append(((1 + r["mean_excess"]) ** (TRADING_DAYS / n) - 1 - ca) * 100)
        best = rows[int(np.argmax(vals))]["h"]
        sens[f"{c:.2f}%"] = {"best": int(best),
                             "by_h": {f"T+{r['h']}": round(v, 1)
                                      for r, v in zip(rows, vals)}}
        print(f"  {c:>6.2f}%  " + "".join([f"{v:>+10.1f}" for v in vals])
              + f"   → T+{best}")
    print("  （年化为超额复利口径，非绝对收益；含幸存者偏差，只看相对排序）")

    print(f"\n  → 口径A（单批轮动）最优：T+{best_a['h']}  年化 {best_a['annual_A_rotate']:+.1f}%"
          f"（换手 {best_a['turnover']:.1%}）")
    print(f"  → 口径B（满仓滚动）最优：T+{best_b['h']}  年化 {best_b['annual_B_rolling']:+.1f}%")

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps({
        "generated": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"),
        "cost_one_way_pct": a.cost,
        "n_rec_days": int(df["trade_date"].nunique()),
        "horizons": rows, "loo_gates": gates, "by_year": by_year,
        "cost_sensitivity": sens,
    }, indent=2, ensure_ascii=False))
    print(f"\n→ 已写 {OUT_JSON.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
