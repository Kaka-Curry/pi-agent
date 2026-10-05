#!/usr/bin/env python
"""入场时机扫描 —— Top10 盘后发布，第二天到底该什么时候买。

动机：推荐是**盘后**出的，次日集合竞价往往高开（看到推荐的人一起抢）。
若 T+1 开盘买系统性买在情绪高点，那么「晚一点买」本身就是白捡的收益，
不需要改任何选股逻辑 —— 这是成本最低的一类优化。

设计：固定**退出日**（均为 T+N 收盘），只变入场时点，
这样比较的纯粹是入场价好坏，而不是持有期长短。

  入场档位：T+1 开盘 / T+1 收盘 / T+2 开盘 / T+2 收盘
  退出档位：T+5 收盘 / T+10 收盘（N 必须 > 入场偏移，否则是未来函数）

基准：同样的入场/退出时点下「池内其余」的中位数 —— 否则量到的是
「晚买一天大盘正好跌了」这种环境差异，不是入场时点的本事。

用法：.venv/bin/python entry_timing.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from backfill_recommendations import OUT_CSV, _price_wide  # noqa: E402
from universe import CANDIDATE_TS_CODES  # noqa: E402

OUT_JSON = Path(__file__).parent / "data" / "entry_timing.json"

# (标签, 相对 T 日的偏移, 用开盘还是收盘)
ENTRIES = [("T+1开盘", 1, "o"), ("T+1收盘", 1, "c"),
           ("T+2开盘", 2, "o"), ("T+2收盘", 2, "c")]
HORIZONS = [5, 10]


def compute(picks: dict[str, set], pool: list[str]) -> dict:
    wo, wc, dates = _price_wide()
    O = wo.reindex(pool).values.astype(float)
    C = wc.reindex(pool).values.astype(float)
    # 索引必须建在**重索引之后**的行号上，用全矩阵的行号会越界
    # （2026-09-05 踩坑：idx 取的是 wo 全 5733 行的位置，数组只有 193 行）
    idx = {c: i for i, c in enumerate(pool)}
    n_d = len(dates)
    pos = {d: i for i, d in enumerate(dates)}

    rows = []
    for td, codes in picks.items():
        i = pos.get(td)
        if i is None:
            continue
        pk = [idx[c] for c in codes if c in idx]
        if not pk:
            continue
        rest = [idx[c] for c in pool if c not in set(codes)]
        pk_a = np.array(pk)
        rest_a = np.array(rest)
        for lab, e, kind in ENTRIES:
            P = O if kind == "o" else C
            if i + e >= n_d:
                continue
            entry = P[:, i + e]
            for n in HORIZONS:
                if i + n >= n_d or n <= e:
                    continue
                exitp = C[:, i + n]
                with np.errstate(divide="ignore", invalid="ignore"):
                    r = np.where(entry > 0, exitp / entry - 1, np.nan)
                rp = r[pk_a]
                rb = r[rest_a]
                rp = rp[np.isfinite(rp)]
                rb = rb[np.isfinite(rb)]
                if not len(rp) or not len(rb):
                    continue
                rows.append({"trade_date": td, "entry": lab, "h": n,
                             "r": float(rp.mean()),
                             "bench": float(np.median(rb))})
    return pd.DataFrame(rows)


def summarize(dd: pd.DataFrame) -> list[dict]:
    out = []
    for (lab, n), g in dd.groupby(["entry", "h"]):
        ex = g["r"] - g["bench"]
        daily = ex.groupby(g["trade_date"]).mean().dropna()
        t = (float(daily.mean() / (daily.std(ddof=1) / np.sqrt(len(daily))))
             if len(daily) > 3 and daily.std(ddof=1) > 0 else np.nan)
        out.append({"entry": lab, "h": int(n), "n_days": int(len(daily)),
                    "mean_ret": float(g["r"].mean()),
                    "mean_bench": float(g["bench"].mean()),
                    "mean_excess": float(ex.mean()),
                    "t_clustered": t,
                    "days_positive": int((daily > 0).sum()),
                    "win_rate": float((g["r"] > g["bench"]).mean())})
    return out


def loo_vs(dd: pd.DataFrame, h: int, cand: str, ref: str, days: list) -> dict:
    """留一法：cand 入场 vs ref 入场，去掉任意一天优势是否仍为正。"""
    a = dd[(dd.h == h) & (dd.entry == cand)].set_index("trade_date")
    b = dd[(dd.h == h) & (dd.entry == ref)].set_index("trade_date")
    common = sorted(set(a.index) & set(b.index))
    base = float((a.loc[common, "r"] - a.loc[common, "bench"]).mean()
                 - (b.loc[common, "r"] - b.loc[common, "bench"]).mean())
    gains = []
    for d in days:
        keep = [x for x in common if x != d]
        if len(keep) < 10:
            continue
        gains.append(float((a.loc[keep, "r"] - a.loc[keep, "bench"]).mean()
                           - (b.loc[keep, "r"] - b.loc[keep, "bench"]).mean()))
    if not gains:
        return {"ok": False}
    g = np.array(gains)
    return {"ok": True, "base": base, "n_days": len(g),
            "median": float(np.median(g)), "min": float(g.min()),
            "max": float(g.max()), "pass": bool((g > 0).all())}


def main() -> int:
    if not OUT_CSV.exists():
        print(f"❌ 找不到 {OUT_CSV}")
        return 1
    df = pd.read_csv(OUT_CSV, dtype={"trade_date": str})
    picks = (df.groupby("trade_date")["ts_code"].apply(set)
             .sort_index().to_dict())
    wo, _wc, _d = _price_wide()
    pool = [c for c in CANDIDATE_TS_CODES if c in wo.index]
    print(f"读 {OUT_CSV.name}：{len(picks)} 个推荐日；池内可比 {len(pool)} 只")
    print("固定退出日（T+N 收盘），只变入场时点\n")

    dd = compute(picks, pool)
    if dd.empty:
        print("❌ 无有效样本")
        return 1
    summ = summarize(dd)

    print("=" * 88)
    print("入场时机扫描（退出固定为 T+N 收盘，超额 = 推荐 − 池内其余）")
    print("=" * 88)
    print(f"{'入场':<10}{'周期':>6}{'收益':>10}{'池内其余':>10}{'超额':>10}"
          f"{'t聚类':>9}{'日为胜':>10}{'跑赢基准':>10}")
    print("-" * 88)
    for s in summ:
        print(f"  {s['entry']:<8}{'T+'+str(s['h']):>6}{s['mean_ret']:>+10.2%}"
              f"{s['mean_bench']:>+10.2%}{s['mean_excess']:>+10.2%}"
              f"{s['t_clustered']:>+9.2f}{s['days_positive']:>6}/{s['n_days']:<4}"
              f"{s['win_rate']:>10.1%}")

    days = sorted(picks)
    print("\n【留一法闸门】相对基准入场 T+1开盘（当前口径），去掉任意一天是否变号")
    gates = {}
    for n in HORIZONS:
        for lab, _e, _k in ENTRIES:
            if lab == "T+1开盘":
                continue
            g = loo_vs(dd, n, lab, "T+1开盘", days)
            gates[f"{lab}|T+{n}"] = g
            if not g.get("ok"):
                print(f"  {lab} T+{n}  ⚠️ 样本不足")
                continue
            print(f"  {lab} T+{n:<3} 超额差 {g['base']*100:>+6.3f}pp  "
                  f"最差留一 {g['min']*100:>+6.3f}pp  "
                  f"{'✅ 过闸' if g['pass'] else '❌ 不过闸'}")

    best = {n: max([s for s in summ if s["h"] == n],
                   key=lambda s: s["mean_excess"]) for n in HORIZONS}
    print("\n  → 各周期最优入场：" +
          "，".join([f"T+{n} 用 {best[n]['entry']}（超额 {best[n]['mean_excess']:+.2%}）"
                     for n in HORIZONS]))

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps({
        "generated": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"),
        "n_rec_days": len(picks), "summary": summ, "loo_gates": gates,
    }, indent=2, ensure_ascii=False))
    print(f"\n→ 已写 {OUT_JSON.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
