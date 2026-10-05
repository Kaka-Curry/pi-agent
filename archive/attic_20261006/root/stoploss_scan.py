#!/usr/bin/env python
"""止损扫描 —— 持有期内设 -X% 止损，是改善还是帮倒忙？

动机：T+5 里有 20.7% 的推荐票跌超 5%。截断左尾能改善风险调整后收益，
但也可能砍掉「先跌后涨」的票（A 股常见）。只能用数据裁，不能凭直觉。

执行规则（严格贴合 A 股 T+1）：
  · T+1 开盘买入 → T+2 是最早可卖日，所以止损检查从 T+2 收盘开始
  · 收盘价跌破 -X% → **次日开盘**卖出（当日收盘才确认，无法当日卖）
  · 未触发 → 持有到 T+N 收盘
  · 基准「池内其余」用**完全相同的规则**，否则量到的是环境差异

用法：.venv/bin/python stoploss_scan.py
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

OUT_JSON = Path(__file__).parent / "data" / "stoploss_scan.json"
STOPS = [None, -0.03, -0.05, -0.07, -0.10]
HORIZONS = [5, 10]


def run(picks: dict[str, set], pool: list[str]) -> pd.DataFrame:
    wo, wc, dates = _price_wide()
    O = wo.reindex(pool).values.astype(float)
    C = wc.reindex(pool).values.astype(float)
    idx = {c: i for i, c in enumerate(pool)}
    n_d = len(dates)
    pos = {d: i for i, d in enumerate(dates)}

    rows = []
    for td, codes in picks.items():
        i = pos.get(td)
        if i is None:
            continue
        pk = np.array([idx[c] for c in codes if c in idx])
        if not len(pk):
            continue
        rest = np.array([idx[c] for c in pool if c not in set(codes)])
        entry = O[:, i + 1]
        for n in HORIZONS:
            if i + n >= n_d:
                continue
            # 检查窗口：T+2 .. T+N 收盘（T+2 是最早可卖日）
            path = C[:, i + 2: i + n + 1]
            with np.errstate(divide="ignore", invalid="ignore"):
                ratio = np.where(entry[:, None] > 0,
                                 path / entry[:, None] - 1, np.nan)
            for X in STOPS:
                if X is None:
                    exitp = C[:, i + n]
                    stopped = np.zeros(len(pool), dtype=bool)
                else:
                    hit = np.nan_to_num(ratio, nan=1.0) <= X
                    any_hit = hit.any(axis=1)
                    first = np.argmax(hit, axis=1)          # 0-based in path
                    # 触发日 = i+2+first，卖出日 = 次日开盘 = i+3+first
                    sell_idx = i + 3 + first
                    ok = any_hit & (sell_idx < n_d)
                    # 必须按 (股票, 日期) 成对取：O[idx] 取的是**行**，
                    # 而 sell_idx 是日期列号（2026-09-05 踩坑，越界）
                    rows_i = np.arange(len(pool))
                    exit_stop = O[rows_i, np.clip(sell_idx, 0, n_d - 1)]
                    exitp = np.where(ok, exit_stop, C[:, i + n])
                    # 卖出价可能为 0/NaN（停牌），回落到持有到期
                    bad = ~np.isfinite(exitp) | (exitp <= 0)
                    if bad.any():
                        exitp = np.where(bad, C[:, i + n], exitp)
                    stopped = ok
                with np.errstate(divide="ignore", invalid="ignore"):
                    r = np.where(entry > 0, exitp / entry - 1, np.nan)
                rp = r[pk][np.isfinite(r[pk])]
                rb = r[rest][np.isfinite(r[rest])]
                if not len(rp) or not len(rb):
                    continue
                rows.append({
                    "trade_date": td, "h": n,
                    "stop": "none" if X is None else f"{X:.0%}",
                    "r": float(rp.mean()),
                    "bench": float(np.median(rb)),
                    "stop_rate": float(stopped[pk].mean()),
                })
    return pd.DataFrame(rows)


def loo_vs(dd: pd.DataFrame, h: int, cand: str, days: list) -> dict:
    """留一法：带止损 vs 不止损，去掉任意一天优势是否仍为正。"""
    a = dd[(dd.h == h) & (dd.stop == cand)].set_index("trade_date")
    b = dd[(dd.h == h) & (dd.stop == "none")].set_index("trade_date")
    common = sorted(set(a.index) & set(b.index))
    if len(common) < 20:
        return {"ok": False, "reason": f"公共日仅 {len(common)}"}
    f = lambda x: (x["r"] - x["bench"]).mean()  # noqa: E731
    base = float(f(a.loc[common]) - f(b.loc[common]))
    gains = []
    for d in days:
        keep = [x for x in common if x != d]
        gains.append(float(f(a.loc[keep]) - f(b.loc[keep])))
    g = np.array(gains)
    return {"ok": True, "base": base, "n_days": len(g),
            "median": float(np.median(g)), "min": float(g.min()),
            "max": float(g.max()), "pass": bool((g > 0).all())}


def main() -> int:
    if not OUT_CSV.exists():
        print(f"❌ 找不到 {OUT_CSV}")
        return 1
    df = pd.read_csv(OUT_CSV, dtype={"trade_date": str})
    picks = df.groupby("trade_date")["ts_code"].apply(set).sort_index().to_dict()
    wo, _c, _d = _price_wide()
    pool = [c for c in CANDIDATE_TS_CODES if c in wo.index]
    print(f"读 {OUT_CSV.name}：{len(picks)} 个推荐日；池内可比 {len(pool)} 只")
    print("止损：T+2 收盘起检查（T+1 规则下最早可卖日），触发则次日开盘卖\n")

    dd = run(picks, pool)
    if dd.empty:
        print("❌ 无有效样本")
        return 1

    print("=" * 96)
    print("止损扫描（T+1 开盘买，未触发则持有到 T+N 收盘；超额 = 推荐 − 池内其余同规则）")
    print("=" * 96)
    print(f"{'周期':<6}{'止损':>7}{'收益':>10}{'池内其余':>10}{'超额':>10}"
          f"{'t聚类':>9}{'日为胜':>10}{'触发率':>9}{'跌>5%':>9}{'跌>10%':>9}")
    print("-" * 96)

    summ = []
    for (n, st), g in dd.groupby(["h", "stop"]):
        ex = g["r"] - g["bench"]
        daily = ex.groupby(g["trade_date"]).mean().dropna()
        t = (float(daily.mean() / (daily.std(ddof=1) / np.sqrt(len(daily))))
             if len(daily) > 3 and daily.std(ddof=1) > 0 else np.nan)
        summ.append({"h": int(n), "stop": st, "n_days": int(len(daily)),
                     "mean_ret": float(g["r"].mean()),
                     "mean_bench": float(g["bench"].mean()),
                     "mean_excess": float(ex.mean()), "t": t,
                     "days_pos": int((daily > 0).sum()),
                     "stop_rate": float(g["stop_rate"].mean()),
                     "pct_lt_m5": float((g["r"] < -0.05).mean()),
                     "pct_lt_m10": float((g["r"] < -0.10).mean())})
    for s in sorted(summ, key=lambda x: (x["h"], x["stop"])):
        print(f"  T+{s['h']:<4}{s['stop']:>7}{s['mean_ret']:>+10.2%}"
              f"{s['mean_bench']:>+10.2%}{s['mean_excess']:>+10.2%}"
              f"{s['t']:>+9.2f}{s['days_pos']:>6}/{s['n_days']:<4}"
              f"{s['stop_rate']:>9.1%}{s['pct_lt_m5']:>9.1%}{s['pct_lt_m10']:>9.1%}")

    days = sorted(picks)
    print("\n【留一法闸门】相对不止损，去掉任意一天优势是否仍为正")
    gates = {}
    for n in HORIZONS:
        for st in ["-3%", "-5%", "-7%", "-10%"]:
            g = loo_vs(dd, n, st, days)
            gates[f"{st}|T+{n}"] = g
            if not g.get("ok"):
                print(f"  止损{st} T+{n}  ⚠️ {g.get('reason')}")
                continue
            print(f"  止损{st:>5} T+{n:<3} 超额差 {g['base']*100:>+6.3f}pp  "
                  f"最差留一 {g['min']*100:>+6.3f}pp  "
                  f"{'✅ 过闸' if g['pass'] else '❌ 不过闸'}")

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps({
        "generated": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"),
        "n_rec_days": len(picks), "summary": summ, "loo_gates": gates,
    }, indent=2, ensure_ascii=False))
    print(f"\n→ 已写 {OUT_JSON.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
