#!/usr/bin/env python
"""换手惩罚扫描 —— 排名接近时保留原持仓，能不能白省一笔成本。

动机：T+4 持有期下每次调仓换手 78.4%，一年 62 次。换手是要付钱的，
而「第 10 名 vs 第 11 名」的分数差往往落在噪音里 —— 为了这点分差换股，
付的是确定的成本，换的是不确定的收益。给已在组合里的票一点点分数加成
（滞回 / hysteresis），就能在不明显损失 alpha 的前提下压低换手。

做法：重放时旁路 dump 每天前 20 名及排序分（--dump-top 20），
**离线**扫描所有加成档位 —— 一次 14 分钟重放换完整档位曲线。

忠实度自证：δ=0 时模拟出的 Top10 必须与真实 picks 高度重合，
否则说明离线近似（fund 过滤在 50 名预池上做，这里只有 20 名）不可靠，
脚本会显式报出重合率，不许默默继续。

用法：.venv/bin/python turnover_scan.py [--cost 0.20] [--h 4]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from backfill_recommendations import OUT_CSV, _price_wide  # noqa: E402
from universe import CANDIDATE_TS_CODES  # noqa: E402

OUT_JSON = Path(__file__).parent / "data" / "turnover_scan.json"
TOP_N = 10


def simulate(dump: pd.DataFrame, delta: float, bottom_pct: float) -> dict[str, set]:
    """按 (score_v3 + delta if 昨日持仓) 逐日重排取前 10。

    离线近似：fund 过滤原本在 50 名预池上做，这里只有前 20 名，
    改为在 20 名内剔除基本面最差的 bottom_pct —— 偏差由忠实度检验兜底。
    """
    out: dict[str, set] = {}
    prev: set = set()
    for td, g in dump.groupby("trade_date"):
        g = g.dropna(subset=["score_v3"]).copy()
        if g.empty:
            continue
        # 基本面底部过滤（近似）
        if "fundamental_score_v3" in g.columns and g["fundamental_score_v3"].notna().any():
            n = len(g)
            k = int(np.floor(bottom_pct * n))
            if k > 0 and n > k + TOP_N - 1:
                cutoff = g["fundamental_score_v3"].nsmallest(k).max()
                g = g[g["fundamental_score_v3"] > cutoff].copy()
        if len(g) < TOP_N:
            g = dump[dump.trade_date == td].dropna(subset=["score_v3"]).copy()
        adj = g["score_v3"].to_numpy(dtype=float).copy()
        if delta and prev:
            adj += np.isin(g["ts_code"].to_numpy(), list(prev)).astype(float) * delta
        g = g.assign(_adj=adj).nlargest(TOP_N, "_adj")
        cur = set(g["ts_code"])
        out[td] = cur
        prev = cur
    return out


def jaccard_turnover(seq: dict[str, set]) -> float:
    """相邻两次调仓的换手率 = 1 - 重叠率。"""
    ks = sorted(seq)
    v = []
    for a, b in zip(ks, ks[1:]):
        A, B = seq[a], seq[b]
        if A or B:
            v.append(1 - len(A & B) / len(A | B))
    return float(np.mean(v)) if v else 1.0


def returns(seq: dict[str, set], pool: list[str], h: int) -> pd.DataFrame:
    """T+1 开盘买 → T+h 收盘卖；基准 = 同规则下的池内其余中位数。"""
    wo, wc, dates = _price_wide()
    O = wo.reindex(pool).values.astype(float)
    C = wc.reindex(pool).values.astype(float)
    idx = {c: i for i, c in enumerate(pool)}
    n_d = len(dates)
    pos = {d: i for i, d in enumerate(dates)}
    rows = []
    for td, codes in seq.items():
        i = pos.get(td)
        if i is None or i + h >= n_d:
            continue
        pk = np.array([idx[c] for c in codes if c in idx])
        rest = np.array([idx[c] for c in pool if c not in codes])
        if not len(pk) or not len(rest):
            continue
        entry, exitp = O[:, i + 1], C[:, i + h]
        with np.errstate(divide="ignore", invalid="ignore"):
            r = np.where(entry > 0, exitp / entry - 1, np.nan)
        rp, rb = r[pk], r[rest]
        rp, rb = rp[np.isfinite(rp)], rb[np.isfinite(rb)]
        if not len(rp) or not len(rb):
            continue
        rows.append({"trade_date": td, "r": float(rp.mean()),
                     "bench": float(np.median(rb))})
    return pd.DataFrame(rows)


def main() -> int:
    ap = argparse.ArgumentParser(description="换手惩罚扫描")
    ap.add_argument("--cost", type=float, default=0.20, help="单边成本 %%")
    ap.add_argument("--h", type=int, default=4, help="持有周期（默认 T+4）")
    ap.add_argument("--bottom-pct", type=float, default=0.10,
                    help="基本面底部剔除比例（近似主线 filter_bottom_pct）")
    a = ap.parse_args()

    dump_p = OUT_CSV.parent / "rec_backfill_topN.csv"
    if not dump_p.exists() or not OUT_CSV.exists():
        print(f"❌ 需要 {dump_p.name} 与 {OUT_CSV.name}，"
              f"请先跑 backfill_recommendations.py --days 500 --dump-top 20")
        return 1
    dump = pd.read_csv(dump_p, dtype={"trade_date": str})
    real = pd.read_csv(OUT_CSV, dtype={"trade_date": str})
    real_sets = (real.groupby("trade_date")["ts_code"].apply(set)
                 .sort_index().to_dict())
    print(f"读 {dump_p.name}：{len(dump)} 行 / {dump['trade_date'].nunique()} 天"
          f"（每天前 {dump.groupby('trade_date').size().max()} 名）")
    print(f"持有 T+{a.h}，单边成本 {a.cost:.2f}%\n")

    # ── 忠实度自证：δ=0 必须复现真实 Top10 ──
    base = simulate(dump, 0.0, a.bottom_pct)
    common = sorted(set(base) & set(real_sets))
    ov = [len(base[d] & real_sets[d]) / TOP_N for d in common]
    match = float(np.mean(ov)) if ov else 0.0
    print(f"【忠实度自证】δ=0 模拟 Top10 vs 真实 picks：平均重合 {match:.1%}"
          f"（{len(common)} 天可比）")
    if match < 0.85:
        print(f"  ❌ 重合率过低 —— 离线近似（fund 过滤只在 20 名内做）"
              f"不可靠，结论作废，请改用重放实测。")
        return 1
    print(f"  ✅ 近似可接受（偏差主要来自基本面底部过滤在 50 名预池 vs 20 名）\n")

    wo, _c, _d = _price_wide()
    pool = [c for c in CANDIDATE_TS_CODES if c in wo.index]

    # 分数尺度：加成档位必须相对分数跨度来定，不能拍脑袋
    sd = dump.groupby("trade_date")["score_v3"].apply(
        lambda s: s.nlargest(TOP_N + 5).std())
    scale = float(np.nanmedian(sd))
    print(f"score_v3 前 15 名日内标准差中位数 = {scale:.4f}"
          f"（档位按它的倍数给）\n")

    deltas = [0.0] + [round(scale * f, 6) for f in
                      (0.05, 0.10, 0.20, 0.35, 0.50, 0.75, 1.0)]
    rows = []
    rebal_per_year = 250 / a.h
    for dlt in deltas:
        seq = simulate(dump, dlt, a.bottom_pct)
        to = jaccard_turnover(seq)
        rr = returns(seq, pool, a.h)
        if rr.empty:
            continue
        ex = rr["r"] - rr["bench"]
        daily = ex.groupby(rr["trade_date"]).mean().dropna()
        t = float(daily.mean() / (daily.std(ddof=1) / np.sqrt(len(daily))))
        cost_per_year = rebal_per_year * to * 2 * a.cost / 100
        rows.append({
            "delta": dlt, "delta_k": dlt / scale if scale else 0.0,
            "turnover": to, "mean_ret": float(rr["r"].mean()),
            "mean_bench": float(rr["bench"].mean()),
            "mean_excess": float(ex.mean()),
            "t_clustered": t, "days_positive": int((daily > 0).sum()),
            "n_days": int(len(daily)),
            "cost_pct_per_year": cost_per_year * 100,
            "net_bp_per_rebal": float(ex.mean()) * 1e4
                                - to * 2 * a.cost / 100 * 1e4,
        })

    print("=" * 104)
    print(f"换手惩罚扫描（持有 T+{a.h}，单边成本 {a.cost:.2f}%）")
    print("=" * 104)
    print(f"{'加成δ':>9}{'δ/σ':>7}{'换手':>9}{'超额':>9}{'t聚类':>8}{'日为胜':>10}"
          f"{'成本/年':>10}{'净bp/次':>10}")
    print("-" * 104)
    for r in rows:
        print(f"{r['delta']:>9.4f}{r['delta_k']:>7.2f}{r['turnover']:>9.1%}"
              f"{r['mean_excess']:>+9.2%}{r['t_clustered']:>+8.2f}"
              f"{r['days_positive']:>6}/{r['n_days']:<4}"
              f"{r['cost_pct_per_year']:>10.1f}{r['net_bp_per_rebal']:>+10.1f}")

    # ── 留一法：净收益（扣成本后）相对 δ=0 的提升，去掉任意一天仍为正 ──
    print("\n【留一法闸门】净 bp/次 相对 δ=0，去掉任意一天是否仍为正")
    gates = {}
    seqs = {r["delta"]: simulate(dump, r["delta"], a.bottom_pct) for r in rows}
    rets = {d: returns(s, pool, a.h).set_index("trade_date")
            for d, s in seqs.items()}
    for r in rows:
        dlt = r["delta"]
        if dlt == 0.0:
            continue
        a_ = rets[dlt]
        b_ = rets[0.0]
        common2 = sorted(set(a_.index) & set(b_.index))
        if len(common2) < 30:
            print(f"  δ={dlt:.4f}  ⚠️ 可比日仅 {len(common2)}")
            continue
        fa = (a_.loc[common2, "r"] - a_.loc[common2, "bench"])
        fb = (b_.loc[common2, "r"] - b_.loc[common2, "bench"])
        # 净额要扣掉**换手差**带来的成本差
        adv = (fa.mean() - fb.mean()
               - (r["turnover"] - rows[0]["turnover"]) * 2 * a.cost / 100)
        gains = []
        for d in common2:
            keep = [x for x in common2 if x != d]
            gains.append(float(fa.loc[keep].mean() - fb.loc[keep].mean()
                               - (r["turnover"] - rows[0]["turnover"])
                               * 2 * a.cost / 100))
        g = np.array(gains)
        gates[f"{dlt:.4f}"] = {"net_adv_bp": adv * 1e4, "min_bp": float(g.min()) * 1e4,
                               "pass": bool((g > 0).all())}
        print(f"  δ={dlt:.4f}（{r['delta_k']:.2f}σ） 净优势 {adv*1e4:>+7.2f} bp/次  "
              f"最差留一 {g.min()*1e4:>+7.2f}  "
              f"{'✅ 过闸' if (g > 0).all() else '❌ 不过闸'}")

    if rows:
        best = max(rows, key=lambda r: r["net_bp_per_rebal"])
        print(f"\n  → 净收益最优：δ={best['delta']:.4f}（{best['delta_k']:.2f}σ）  "
              f"换手 {best['turnover']:.1%}（基线 {rows[0]['turnover']:.1%}）  "
              f"净 {best['net_bp_per_rebal']:+.1f} bp/次")

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps({
        "generated": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"),
        "hold_h": a.h, "cost_one_way_pct": a.cost,
        "score_scale_sd": scale, "fidelity_match": match,
        "rows": rows, "loo_gates": gates,
    }, indent=2, ensure_ascii=False))
    print(f"\n→ 已写 {OUT_JSON.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
