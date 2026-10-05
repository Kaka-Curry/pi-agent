# -*- coding: utf-8 -*-
"""CTA 准入闸门「有效性」记分卡（2026-09-13，只在项目 .venv 跑）。

前序脚本回答了「闸门开/关比收益」；本脚本回答更根上的问题：

    **闸门有效性的前提假设 —— 「cta_sharpe 高的票，未来 T+5 确实更好」——
      在无前视口径下成立吗？**

静态表口径下 `合格组 − 不合格组 = +63bp (t=6.89)`（见 cta_gate_audit.py），
看似铁证；但静态表含前视，而这道差本身就是「闸门该不该存在」的全部理由。
若在 walk-forward（无前视）口径下这道差归零，则闸门失去存在依据。

同时输出四个维度：
  D1 甄别力  : wf 口径下 合格组 − 不合格组 的池内 fwd5 差（核心）
  D2 收益    : wf vs 不加闸门 的池内超额
  D3 风险    : 超额序列 std / 下行偏差 / 累计超额 MDD / 命中率
  D4 破坏度  : 闸门砍掉的票在 score_v3 内的排名分布 + 被砍票的事后表现

依赖 Stage 1 产出 output/cta_wf_rows_<asof>_<cost>.csv。

用法
----
    cd "/Users/kaka/stock 0518/adaptive_factor_search"
    ./.venv/bin/python cta_gate_effectiveness.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import backfill_recommendations as BR  # noqa: E402

from scoring_config import CTA_SHARPE_MIN_FOR_RANK as THR  # noqa: E402

HORIZON = 5
TOP_N = 10
MIN_TRADES = 5
AS_OF = ["20240820", "20250220", "20250820"]
COSTS = ["cur", "fullcost"]
OUT_JSON = Path("output/cta_gate_effectiveness.json")


def _m_t(vals: list[float]) -> tuple[float, float, int]:
    v = np.array([x for x in vals if not np.isnan(x)], dtype=float)
    if len(v) < 3:
        return np.nan, np.nan, len(v)
    se = v.std(ddof=1) / np.sqrt(len(v))
    return float(v.mean() * 1e4), float(v.mean() / se) if se else np.nan, len(v)


def _risk(vals: list[float]) -> dict:
    """把逐日池内超额序列折算成风险指标（bp）。"""
    v = np.array([x for x in vals if not np.isnan(x)], dtype=float)
    if len(v) < 5:
        return {}
    cum = np.cumsum(v)
    mdd = float((cum - np.maximum.accumulate(cum)).min() * 1e4)
    dn = v[v < 0]
    return dict(
        std_bp=float(v.std(ddof=1) * 1e4),
        downsid_bp=float(dn.std(ddof=1) * 1e4) if len(dn) > 1 else float("nan"),
        mdd_bp=mdd,
        hit=float((v > 0).mean()),
        p05_bp=float(np.percentile(v, 5) * 1e4),
        worst_bp=float(v.min() * 1e4),
    )


def main() -> int:
    d = pd.read_csv("data/rec_backfill_topN.csv", dtype={"ts_code": str, "trade_date": str})
    d = d.dropna(subset=["score_v3"])
    static = pd.read_csv("output/cta_strategy_best.csv",
                         dtype={"ts_code": str}).set_index("ts_code")["sharpe_ratio"]
    open_wide, close_wide, dates = BR._price_wide()
    pos = {t: i for i, t in enumerate(dates)}

    print("=" * 84)
    print("CTA 闸门有效性记分卡")
    print("=" * 84)
    print(f"阈值 {THR} | T+{HORIZON} | 基准 = 池内同口径均值（铁律 51）")

    out: dict = {"thr": THR, "horizon": HORIZON, "as_of": {}}

    for as_of in AS_OF:
        d2 = d[d.trade_date > as_of]
        if len(d2) == 0:
            continue
        for cost in COSTS:
            f = Path("output") / f"cta_wf_rows_{as_of}_{cost}.csv"
            if not f.is_file():
                print(f"\nas-of {as_of} / {cost}: 缺 {f.name}")
                continue
            rows = pd.read_csv(f, dtype={"ts_code": str})
            ok_rows = rows[rows.trade_count >= MIN_TRADES]
            wf = ok_rows.groupby("ts_code").sharpe_ratio.max()

            acc = dict(wf_exc=[], st_exc=[], off_exc=[], spread=[], spread_st=[],
                       n_ok=[], n_bad=[], n_nan=[], n_st=[],
                       cut_ranks=[], cut_fwd=[], keep_fwd=[], novel=[])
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
                w = wf.reindex(gg.index)
                m = w.isna() | (w >= THR)
                w_fr, m_fr = w.reindex(fr.index), m.reindex(fr.index)
                m_st = (w >= THR)                      # fail-closed：NaN 直接拒
                m_st_fr = m_st.reindex(fr.index)

                # D1 甄别力：合格组 vs 不合格组（同池同口径）
                if m_fr.sum() > 0 and (~m_fr).sum() > 0:
                    acc["spread"].append(float(fr[m_fr].mean()) - float(fr[~m_fr].mean()))
                    acc["n_ok"].append(int(m_fr.sum()))
                    acc["n_bad"].append(int((~m_fr).sum()))
                acc["n_nan"].append(int(w.isna().sum()))
                # D1' 严格口径（fail-closed）：完全剔除 NaN 票后重算
                if m_st_fr.sum() > 1 and (~m_st_fr).sum() > 1:
                    acc["spread_st"].append(
                        float(fr[m_st_fr].mean()) - float(fr[~m_st_fr].mean()))

                # D2 收益（含 fail-closed 变体）
                for key, mask in (("wf_exc", m), ("st_exc", m_st), ("off_exc", None)):
                    sub = gg if mask is None else gg[mask.fillna(False)]
                    sub = sub[sub.index.isin(fr.index)].nlargest(TOP_N, "score_v3")
                    if len(sub) == 0:
                        continue
                    ev = fr.reindex(sub.index)
                    acc[key].append(float(ev.mean()) - bench)
                    if key == "off_exc":
                        # D4 破坏度：全池前 10 中，被 wf 闸门砍掉的是哪些 rank
                        top = gg[gg.index.isin(fr.index)].nlargest(TOP_N, "score_v3")
                        cut = [r for r, ts in enumerate(top.index, start=1)
                               if bool(m.reindex([ts]).iloc[0] == False)]  # noqa: E712
                        acc["cut_ranks"].extend(cut)
                        if cut:
                            acc["cut_fwd"].append(float(fr.reindex(
                                [t for r, t in enumerate(top.index, start=1) if r in cut]).mean()) - bench)
                        kept = [t for r, t in enumerate(top.index, start=1) if r not in cut]
                        if kept:
                            acc["keep_fwd"].append(float(fr.reindex(kept).mean()) - bench)

            if not acc["off_exc"]:
                continue

            n_days = len(acc["off_exc"])
            print()
            print("-" * 84)
            print(f"as-of {as_of} | 成本 {cost} | 评估期 {n_days} 天 "
                  f"(全池均 {np.mean(acc['n_ok'])+np.mean(acc['n_bad']):.0f} 只/天)")

            # D1
            m1, t1, n1 = _m_t(acc["spread"])
            m1s, t1s, n1s = _m_t(acc["spread_st"])
            print(f"  D1 甄别力  合格组−不合格组 = {m1:+.1f} bp (t={t1:+.2f}, n={n1} 天)"
                  f"   [闸门存在的唯一理由]")
            print(f"     fail-closed 变体（剔除 NaN 免检票）= {m1s:+.1f} bp (t={t1s:+.2f}, n={n1s})")
            print(f"     组容量：合格 {np.mean(acc['n_ok']):.0f} 只 vs 不合格 "
                  f"{np.mean(acc['n_bad']):.0f} 只/天 | NaN 免检票 {np.mean(acc['n_nan']):.1f} 只/天")

            # D2
            mw, tw, _ = _m_t(acc["wf_exc"])
            ms, ts, _ = _m_t(acc["st_exc"])
            mo, to, _ = _m_t(acc["off_exc"])
            print(f"  D2 收益    wf 闸门 {mw:+.1f} bp (t={tw:+.2f}) | "
                  f"不加闸门 {mo:+.1f} bp (t={to:+.2f}) | Δ {mw-mo:+.1f} bp")
            print(f"     fail-closed 闸门 {ms:+.1f} bp (t={ts:+.2f}) | "
                  f"Δ vs 不加闸门 {ms-mo:+.1f} bp")

            # D3
            rw, ro = _risk(acc["wf_exc"]), _risk(acc["off_exc"])
            print(f"  D3 风险    超额std  {rw['std_bp']:>7.0f} vs {ro['std_bp']:>7.0f} bp"
                  f" | 累计超额MDD {rw['mdd_bp']:>8.0f} vs {ro['mdd_bp']:>8.0f} bp")
            print(f"             命中率   {rw['hit']:>7.1%} vs {ro['hit']:>7.1%}"
                  f" | 最差单日 {rw['worst_bp']:>7.0f} vs {ro['worst_bp']:>7.0f} bp")

            # D4
            cr = np.array(acc["cut_ranks"])
            if len(cr):
                hist = {int(k): int(v) for k, v in
                        zip(*np.unique(cr, return_counts=True))}
                print(f"  D4 破坏度  闸门砍掉前10中的 rank 分布: {hist}")
                mc, _, _ = _m_t(acc["cut_fwd"])
                mk, _, _ = _m_t(acc["keep_fwd"])
                print(f"             被砍票事后超额 {mc:+.1f} bp  vs  留下票 {mk:+.1f} bp"
                      f"   → {'砍错了' if mc > mk else '砍对了'}")

            out["as_of"].setdefault(as_of, {})[cost] = dict(
                n_days=n_days, d1_spread_bp=m1, d1_t=t1,
                d1_strict_bp=m1s, d1_strict_t=t1s,
                n_ok_avg=float(np.mean(acc["n_ok"])), n_bad_avg=float(np.mean(acc["n_bad"])),
                n_nan_avg=float(np.mean(acc["n_nan"])),
                wf_bp=mw, wf_t=tw, strict_bp=ms, strict_t=ts, off_bp=mo, off_t=to,
                delta_bp=mw - mo, delta_strict_bp=ms - mo,
                risk_wf=rw, risk_off=ro,
                cut_rank_hist={int(k): int(v) for k, v in
                               zip(*np.unique(cr, return_counts=True))} if len(cr) else {},
                cut_fwd_bp=_m_t(acc["cut_fwd"])[0],
                keep_fwd_bp=_m_t(acc["keep_fwd"])[0],
            )

    OUT_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nJSON -> {OUT_JSON}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
