# -*- coding: utf-8 -*-
"""Stage 2/2：CTA 准入闸门的「去前视」评估（只在项目 .venv 跑）。

配套 Stage 1：``.claude/cta_walkforward_compute.py``（veighna 环境，产
``output/cta_wf_rows_<asof>_<cost>.csv``）。

它回答的问题
------------
生产的准入闸门用的是 **静态** ``cta_sharpe`` 表（回测窗口 2023-01-03 → 生成日），
套用到历史交易日即**前视**。8c 重放链（`select_live_execution_topn`）同样吃这张表
→ 8c 报出的历史超额里混入了这道闸门的前视收益。

本脚本对每个 as-of 日 A，**只用 A 之前的数据**重算 cta_sharpe，再用它筛 A 之后的
交易日，比较：静态表（含前视） / walk-forward（无前视） / 不加闸门 三种口径。

⚠️ 三个 as-of 日的样本期长度不同 → 只能比**同一窗口内**三者的差，不能跨 A 比高低。

用法
----
    cd "/Users/kaka/stock 0518/adaptive_factor_search"
    ./.venv/bin/python cta_walkforward_eval.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import backfill_recommendations as BR  # noqa: E402
from universe import CANDIDATE_TS_CODES  # noqa: E402

THR = 0.7
HORIZON = 5
TOP_N = 10
MIN_TRADES = 5
AS_OF = ["20240820", "20250220", "20250820"]
COSTS = ["cur", "fullcost"]
OUT_JSON = Path("output/cta_walkforward_audit.json")


def _stats(vals: list[float]) -> tuple[float, float, int, float]:
    v = np.array([x for x in vals if not np.isnan(x)])
    if len(v) < 3:
        return np.nan, np.nan, len(v), np.nan
    se = v.std(ddof=1) / np.sqrt(len(v))
    loo = min(float(np.delete(v, i).mean()) for i in range(len(v)))
    return float(v.mean() * 1e4), float(v.mean() / se) if se else np.nan, len(v), loo * 1e4


def main() -> int:
    d = pd.read_csv("data/rec_backfill_topN.csv", dtype={"ts_code": str, "trade_date": str})
    d = d.dropna(subset=["score_v3"])
    static = pd.read_csv("output/cta_strategy_best.csv",
                         dtype={"ts_code": str}).set_index("ts_code")["sharpe_ratio"]
    open_wide, close_wide, dates = BR._price_wide()
    pos = {t: i for i, t in enumerate(dates)}
    print("=" * 82)
    print("CTA 闸门 · 去前视检验")
    print("=" * 82)
    print(f"重放样本 {d.trade_date.nunique()} 天 "
          f"({d.trade_date.min()}~{d.trade_date.max()}) | 阈值 {THR} | T+{HORIZON}")
    print(f"静态表 {len(static)} 只，通过率 {(static>=THR).mean():.1%}")

    out: dict = {"thr": THR, "horizon": HORIZON, "as_of": {}}
    for as_of in AS_OF:
        d2 = d[d.trade_date > as_of]
        if len(d2) == 0:
            print(f"\nas-of {as_of}: 之后无样本，跳过")
            continue
        for cost in COSTS:
            f = Path("output") / f"cta_wf_rows_{as_of}_{cost}.csv"
            if not f.is_file():
                print(f"\nas-of {as_of} / {cost}: 缺 {f.name}，先跑 Stage 1")
                continue
            rows = pd.read_csv(f, dtype={"ts_code": str})
            ok = rows[rows.trade_count >= MIN_TRADES]
            wf = ok.groupby("ts_code").sharpe_ratio.max()

            j = pd.DataFrame({"static": static, "wf": wf}).dropna()
            print()
            print("-" * 82)
            print(f"as-of {as_of} | 成本 {cost} | 重算票数 {len(wf)}/{rows.ts_code.nunique()} "
                  f"（有合格策略的才计）")
            print(f"  同票静态 vs walk-forward: |Δ| 中位 {j.eval('wf-static').abs().median():.3f} "
                  f"最大 {j.eval('wf-static').abs().max():.3f}")
            print(f"  阈值穿越：静态合格→wf 不合格 "
                  f"{int(((j.static>=THR)&(j.wf<THR)).sum())} 只 | 反向 "
                  f"{int(((j.static<THR)&(j.wf>=THR)).sum())} 只"
                  f"  （共 {len(j)} 只）")
            print(f"  wf 通过率 {float((wf>=THR).mean()):.1%} vs 静态 {float((static>=THR).mean()):.1%}")

            acc = {"static": [], "wf": [], "off": [], "n_elig": [], "n_elig_st": []}
            for td, g in d2.groupby("trade_date"):
                if td not in pos:
                    continue
                g = g.dropna(subset=["score_v3"])
                codes = [c for c in g.ts_code if c in close_wide.index]
                if len(codes) < TOP_N:
                    continue
                i = pos[td]
                if i + HORIZON >= len(dates):
                    continue
                o = open_wide[dates[i + 1]].reindex(codes)
                c = close_wide[dates[i + HORIZON]].reindex(codes)
                fr = (c / o - 1).replace([np.inf, -np.inf], np.nan).dropna()
                if len(fr) == 0:
                    continue
                bench = float(fr.mean())
                gg = g.set_index("ts_code")

                def exc(mask: pd.Series | None) -> float:
                    sub = gg if mask is None else gg[mask.fillna(False)]
                    sub = sub[sub.index.isin(fr.index)].nlargest(TOP_N, "score_v3")
                    if len(sub) == 0:
                        return np.nan
                    return float(fr.reindex(sub.index).mean()) - bench

                st = static.reindex(gg.index)
                w = wf.reindex(gg.index)
                m_st = st.isna() | (st >= THR)
                m_wf = w.isna() | (w >= THR)
                acc["static"].append(exc(m_st))
                acc["wf"].append(exc(m_wf))
                acc["off"].append(exc(None))
                acc["n_elig"].append(int(m_wf.sum()))
                acc["n_elig_st"].append(int(m_st.sum()))

            print(f"  A 之后样本 {len(acc['off'])} 天 | 进榜池 静态 "
                  f"{np.mean(acc['n_elig_st']):.1f} 只/天 vs wf {np.mean(acc['n_elig']):.1f} 只/天")
            print(f"  {'口径':<18}{'超额 bp':>10}{'t':>8}{'留一最差 bp':>13}")
            rec = {}
            for k, lab in [("static", "静态表(含前视)"), ("wf", "walk-forward(无前视)"),
                           ("off", "不加闸门")]:
                m, t, n, loo = _stats(acc[k])
                print(f"  {lab:<18}{m:>10.1f}{t:>8.2f}{loo:>13.1f}")
                rec[k] = dict(bp=m, t=t, n=n, loo_worst_bp=loo)
            ms, mw, mo = rec["static"]["bp"], rec["wf"]["bp"], rec["off"]["bp"]
            print(f"  → 静态 − wf = {ms - mw:+.1f} bp  |  wf − 不加闸门 = {mw - mo:+.1f} bp")
            print(f"  ★ 判读：若「静态−wf」≈「静态−不加闸门」而「wf−不加闸门」≈0，"
                  f"则闸门价值主要来自前视。")
            rec.update(dict(n_days=len(acc["off"]),
                            n_elig_wf=float(np.mean(acc["n_elig"])),
                            n_elig_static=float(np.mean(acc["n_elig_st"])),
                            wf_pass_rate=float((wf >= THR).mean()),
                            static_pass_rate=float((static >= THR).mean()),
                            delta_median=float(j.eval("wf-static").abs().median()),
                            cross_ok_to_bad=int(((j.static >= THR) & (j.wf < THR)).sum()),
                            cross_bad_to_ok=int(((j.static < THR) & (j.wf >= THR)).sum()),
                            static_minus_wf_bp=ms - mw, wf_minus_off_bp=mw - mo))
            out["as_of"].setdefault(as_of, {})[cost] = rec

    OUT_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nJSON -> {OUT_JSON}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
