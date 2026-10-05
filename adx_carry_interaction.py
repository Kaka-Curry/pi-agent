# -*- coding: utf-8 -*-
"""
adx_carry_interaction.py — ADX overlay 与换手滞回的交互检验。

## 为什么必须做

两个优化各自都过了闸，但**验证时用的是不同的 Top10 集合**：
  · ADX（thr=20/k=3）验证于「无滞回」的 Top10
  · 滞回 δ=0.03 于 2026-09-05 开启进 live，Top10 构成随之改变
「两个都有效」不蕴含「叠加仍有效」——必须实测。

## 做法

对同一窗口分别链式重放 δ=0 与 δ=0.03 的 Top10 序列，然后在**各自**的
Top10 内部跑同样的 ADX 选择（ADX≥20 取前 3 vs Top10 等权），比较增量。

判定：滞回开启后 ADX 增量**仍过留一法闸门**，才允许两者共存。
"""

from __future__ import annotations

import argparse
import sys
import time

import pandas as pd

sys.path.insert(0, ".")

import adx_overlay_test as AOT
import backfill_recommendations as BR
import indicator_incremental_test as IIT

RECO_LOG = "output/reco_performance_log.csv"


def chain(base: pd.DataFrame, dates: list[str], bonus: float) -> dict:
    prev, out = set(), {}
    for d in dates:
        rp = BR.replay_one(base, pd.Timestamp(d),
                           carry_bonus=bonus, prev_codes=prev)
        top = set()
        if rp.status == "ok" and rp.top is not None and len(rp.top):
            top = set(rp.top["ts_code"])
            prev = top
        out[pd.Timestamp(d)] = sorted(top)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2026-08-01")
    ap.add_argument("--h", type=int, default=4)
    ap.add_argument("--thr", type=float, default=20.0)
    ap.add_argument("--k", type=int, default=3)
    args = ap.parse_args()

    log = pd.read_csv(RECO_LOG, dtype={"reco_date": str})
    dates = sorted({pd.to_datetime(x).strftime("%Y-%m-%d")
                    for x in pd.to_datetime(log["reco_date"], errors="coerce").dropna()})
    dates = [d for d in dates if d >= args.start]
    print(f"窗口 {dates[0]} ~ {dates[-1]}  共 {len(dates)} 个推荐日"
          f"｜ADX thr={args.thr} k={args.k}｜持有 T+{args.h}\n")

    base = BR.load_panel()
    t0 = time.time()
    # 对照臂的 δ 从生产配置读，不写死（铁律 48）：δ=0 恒为「关掉滞回」的对照，
    # 另一臂必须等于实盘正在用的值，否则比的是两个都不在生产的东西。
    from live_primary_picks import (CARRY_BONUS_ENABLED as _CB_EN,
                                    CARRY_BONUS_VALUE as _CB_V)
    delta_live = float(_CB_V) if _CB_EN else 0.0
    print("链式重放 δ=0 …")
    seq0 = chain(base, dates, 0.0)
    print(f"链式重放 δ={delta_live}（生产同源）…（{time.time()-t0:.0f}s）")
    seqb = chain(base, dates, delta_live)

    print("装载面板 + 构造 ADX …")
    o = IIT.load_panel(500, set(dates))
    adx = IIT.compute_adx(o)["adx14"]
    ex = IIT.forward_excess(o, args.h)
    keep = set(dates)
    ex = ex.loc[[d for d in ex.index if d.strftime("%Y-%m-%d") in keep]]

    print("\n" + "=" * 78)
    print("ADX 增量：滞回前 vs 滞回后")
    print("=" * 78)
    print(f"{'口径':>12}{'毛bp/期':>10}{'t':>8}{'留一最差':>10}"
          f"{'净bp/期':>10}{'分段同号':>10}  判定")
    res = {}
    for name, seq in [("δ=0", seq0), ("δ=0.03", seqb)]:
        r = AOT.run(adx, ex, seq, args.thr, args.k)
        res[name] = r
        ok = r["gate_pass_net"] and r["split_same_sign"]
        print(f"{name:>12}{r['mean_bp']:>+10.1f}{r['t']:>+8.2f}"
              f"{r['loo_min_bp']:>+10.1f}{r['net_bp_per_period']:>+10.1f}"
              f"{str(r['split_same_sign']):>10}  {'✅过闸' if ok else '❌'}")

    a, b = res["δ=0"], res["δ=0.03"]
    print(f"\n增量变化：毛 {b['mean_bp']-a['mean_bp']:+.1f} bp/期，"
          f"t {b['t']-a['t']:+.2f}，留一最差 {b['loo_min_bp']-a['loo_min_bp']:+.1f} bp")
    ok_b = b["gate_pass_net"] and b["split_same_sign"]
    print("\n" + "=" * 78)
    print("判定：" + ("✅ ADX 在滞回开启后仍过闸 → 二者可共存"
                   if ok_b else "❌ ADX 增量在滞回后失效 → 禁止叠加，二者只能选一"))
    print("=" * 78)
    return 0 if ok_b else 1


if __name__ == "__main__":
    raise SystemExit(main())
