# -*- coding: utf-8 -*-
"""基准统计量错配审计（2026-09-13）。

问题
----
回放/归因链把「池内其余」的收益基准取成 **中位数**，而选票收益取的是 **均值**：
  · `backfill_recommendations.py:481,495`  `"bench": float(br.median())`
  · `attribute_picks.py:162,252,253,457`  `np.median(v)`
  · `backtest_recommendations.py:185`     `return float(r.median())`
下游再用 `"mean_bench": float(sub[bcol].mean())` 汇总 —— 变量**名叫 mean**，
内容却是**中位数的均值**。于是报告里的「池内超额」= 选票均值 − 池内中位数。

为什么这是错配（不是风格选择）
----------------------------
基准要回答的是「**随机挑同样只数**，期望拿到多少」。当 n 只等权时，
随机抽样的期望就是**池内均值**（E[mean of random n] = pool mean）。
拿中位数当基准，等于把基准系统性压低 —— 因为
精选池的 5 日收益是**右偏**的（均值 ≈ 2.0%，中位 ≈ 0.6%），
右尾（涨停 / 连板）只进均值不进中位。压低基准 = 抬高 alpha。

自证（本脚本同时算两个**同口径**统计）
  mean−mean   与   median−median
若两者接近，则正确量级 = 该值；若「mean−median」显著更大，即为口径虚高。

用法
----
    ./.venv/bin/python benchmark_stat_mismatch_audit.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import backfill_recommendations as BR  # noqa: E402
from universe import CANDIDATE_TS_CODES  # noqa: E402

PICKS = ROOT / "data" / "rec_backfill_picks.csv"
OUT = ROOT / "output" / "benchmark_stat_mismatch_audit.json"
H = 5


def main() -> int:
    # 只用生产函数重建价格宽表与前向收益，不复制实现（铁律 48）
    wo, wc, dates = BR._price_wide()
    pos = {d: i for i, d in enumerate(dates)}
    pool = [c for c in CANDIDATE_TS_CODES if c in wc.index]
    print(f"价格宽表 {len(dates)} 天（{dates[0]} ~ {dates[-1]}）｜池容量 {len(pool)}")

    df = pd.read_csv(PICKS, dtype={"ts_code": str})
    df["trade_date"] = df["trade_date"].astype(str)
    print(f"重放选票 {len(df)} 行 / {df['trade_date'].nunique()} 天")

    def fwd(i: int, codes: list[str], n: int) -> pd.Series:
        o = wo[dates[i + 1]].reindex(codes)
        c = wc[dates[i + n]].reindex(codes)
        return (c / o - 1).replace([np.inf, -np.inf], np.nan).dropna()

    rows = []
    for td, g in df.groupby("trade_date"):
        if td not in pos:
            continue
        i = pos[td]
        if i + H >= len(dates):
            continue
        codes = [c for c in g["ts_code"] if c in wc.index]
        pr = fwd(i, codes, H)
        br = fwd(i, [c for c in pool if c not in set(codes)], H)
        if len(pr) == 0 or len(br) == 0:
            continue
        rows.append(dict(d=td, y=td[:4], pick_mean=pr.mean(), pick_med=pr.median(),
                         pool_mean=br.mean(), pool_med=br.median()))

    r = pd.DataFrame(rows)
    if r.empty:
        raise SystemExit("❌ 无可用样本")
    print(f"可算天数 {len(r)}\n")

    def bp(a, b):
        return float((a.mean() - b.mean()) * 1e4)

    cur, ok_mean, ok_med = bp(r.pick_mean, r.pool_med), bp(r.pick_mean, r.pool_mean), bp(r.pick_med, r.pool_med)
    print("=" * 66)
    print("全样本（T+5，生产函数口径：T+1 开盘买 → T+5 收盘卖）")
    print("=" * 66)
    print(f"  选票 均值 {r.pick_mean.mean():+.4f}   中位 {r.pick_med.mean():+.4f}")
    print(f"  池内 均值 {r.pool_mean.mean():+.4f}   中位 {r.pool_med.mean():+.4f}")
    print(f"     → 右偏幅度（池内 mean−median）= {(r.pool_mean.mean()-r.pool_med.mean())*1e4:+.0f} bp\n")
    print(f"  ① 现行口径 pick_mean − pool_med  = {cur:+7.0f} bp")
    print(f"  ② 同口径   pick_mean − pool_mean = {ok_mean:+7.0f} bp   ← 正确基准")
    print(f"  ③ 同口径   pick_med  − pool_med  = {ok_med:+7.0f} bp   ← 独立自证")
    print(f"\n  虚高倍数（①/②）= {cur/ok_mean:.2f}×" if ok_mean else "")
    agree = abs(ok_mean - ok_med) < 0.25 * abs(ok_mean) if ok_mean else False
    print(f"  自证②③是否一致：{'✅ 一致 → 正确量级 ≈ %+.0f bp' % ok_mean if agree else '❌ 不一致，需再查'}")

    print("\n" + "=" * 66)
    print("逐年：现行 vs 正确")
    print("=" * 66)
    print(f"{'年':>6}{'天数':>6}{'现行 bp':>11}{'正确 bp':>11}{'虚高':>9}")
    yearly = {}
    for y, g in r.groupby("y"):
        c, o = bp(g.pick_mean, g.pool_med), bp(g.pick_mean, g.pool_mean)
        yearly[y] = {"n_days": int(len(g)), "as_reported_bp": round(c, 1),
                     "corrected_bp": round(o, 1),
                     "inflation_x": round(c / o, 2) if o else None}
        print(f"{y:>6}{len(g):>6}{c:>11.0f}{o:>11.0f}{(c/o if o else float('nan')):>8.2f}x")
    c, o = bp(r.pick_mean, r.pool_med), bp(r.pick_mean, r.pool_mean)
    print(f"{'全样本':>6}{len(r):>6}{c:>11.0f}{o:>11.0f}{c/o:>8.2f}x")

    worst = min(yearly.items(), key=lambda kv: kv[1]["corrected_bp"]) if yearly else None
    print(f"\n  ★ 记忆/证据库用的是「最差年份」口径定保守预期"
          f"（原 2024 +97bp）→ 修正后 {yearly.get('2024', {}).get('corrected_bp')} bp")

    payload = {
        "generated": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"),
        "horizon": H,
        "n_days": int(len(r)),
        "date_range": [str(r.d.min()), str(r.d.max())],
        "as_reported_bp": round(cur, 1),
        "corrected_bp": round(ok_mean, 1),
        "median_matched_bp": round(ok_med, 1),
        "inflation_x": round(cur / ok_mean, 3) if ok_mean else None,
        "pool_skew_bp": round((r.pool_mean.mean() - r.pool_med.mean()) * 1e4, 1),
        "by_year": yearly,
        "root_cause_sites": [
            "backfill_recommendations.py:481,495 (br.median())",
            "attribute_picks.py:162,252,253,457 (np.median(v))",
            "backtest_recommendations.py:185 (r.median())",
        ],
        "downstream_naming": "mean_bench = mean(median 列) —— 名为均值实为中位数",
        "scope_note": (
            "本修正影响**绝对超额水平**。用同一基准互比的候选（A vs B）差值基本抵消，"
            "相对排序大体不变；但留一法闸门的『留一最差>0』是绝对判据，"
            "边缘候选的过闸结论需用同口径复算。"
        ),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    print(f"\n→ 已写 {OUT.name}")
    print("=" * 66)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
