# -*- coding: utf-8 -*-
"""
mainline 跨周期分环境验证（补 M4 短板，2026-08-15）

问题：run_overfit_check 只把 mainline 放在「测试期 2025-07→2026-08」(科技大牛市) 上过门，
无法回答「板块动量 edge 在震荡/熊市是否还成立」——而这正是 2026-08 估值极贵、转折点风险高时
最该知道的。

做法（严格防未来函数）：
  - 信号 = sector_ret_20d（纯截面动量，无标签泄漏；run_overfit_check 里的 mainline 候选即它）
  - 在全面板（2022-01→2026-08，含 2022 熊 + 2023-24 震荡 + 2025-26 牛）上做 TopN 再平衡
  - 按再平衡日的 regime(BULL/NEUTRAL/BEAR，来自沪深300 ma20/ma60) 拆分，分别看 edge
  - 每段时间外收益喂过拟合门 build_report，得到 DSR/MinTRL 诚实判据

口径：Top10 / 持有5日 / 再平衡 / 单边0.15%成本 / fwd5 严格样本外
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import unified_alpha_model as uam  # noqa: E402

SKILL_DIR = Path.home() / ".workbuddy/skills/skill-backtest-overfit/scripts"
OUT_JSON = ROOT / "data" / "mainline_crosscycle.json"


def rebalance_full(df: pd.DataFrame, score_col: str, top_n: int = 10,
                   hold: int = 5, cost: float = 0.0015):
    """全面板再平衡，返回逐期 (组合收益, 基准收益, regime, 日期)。"""
    df = df.sort_values("trade_date")
    dates = sorted(df["trade_date"].unique())
    rows = []
    for rd in dates[::hold]:
        day = df[df["trade_date"] == rd]
        if day.empty:
            continue
        top = day.sort_values(score_col, ascending=False).head(top_n)
        ex = top["fwd5"].mean()
        mk = day["mkt_fwd5"].iloc[0]          # 该日沪深300前推收益（全宇宙同值）
        rg = day["regime"].iloc[0]            # 该日 regime（全宇宙同值）
        if pd.notna(ex) and pd.notna(mk):
            rows.append((float(ex) - cost, float(mk), rg, rd))
    return rows


def summarize(name: str, pr: list[float], pm: list[float], regime: str | None = None):
    arr = np.asarray(pr)
    amk = np.asarray(pm)
    n = arr.size
    mean_ret = arr.mean()
    mean_exc = (arr - amk).mean()
    hit = (arr > amk).mean()
    ann = (np.prod(1 + arr) ** (252 / (n * 5)) - 1) if n > 0 else 0.0
    out = {
        "n_periods": int(n),
        "mean_period_ret_pp": round(mean_ret * 100, 3),
        "mean_excess_pp": round(mean_exc * 100, 3),
        "hit_rate_vs_mkt": round(float(hit), 3),
        "ann_return_pct": round(ann * 100, 2),
        "regime": regime,
    }
    # 过拟合门
    sys.path.insert(0, str(SKILL_DIR))
    from overfit_report import build_report  # type: ignore
    rep = build_report(selected_returns=arr, n_trials=1, periods_per_year=252)
    out["DSR_nt1"] = rep.get("deflated_sharpe_ratio")
    out["observed_sharpe_annual"] = rep.get("observed_sharpe_annual")
    out["MinTRL"] = rep.get("minimum_track_record_length")
    out["passed_nt1"] = rep.get("passed")
    out["verdict_nt1"] = rep.get("verdict")
    return out, arr


def main() -> None:
    df, feats = uam.load_panel()
    print(f"[面板] 全样本 {len(df):,} 行，{df.trade_date.min().date()} → {df.trade_date.max().date()}")

    rows = rebalance_full(df, "sector_ret_20d")
    pr = [r[0] for r in rows]
    pm = [r[1] for r in rows]
    rg = [r[2] for r in rows]
    print(f"[再平衡] 全周期共 {len(rows)} 个再平衡期\n")

    results: dict = {}
    full, full_arr = summarize("full(2022-2026 全周期)", pr, pm, regime="ALL")
    results["full"] = full
    print(f"=== 全周期 ===  n={full['n_periods']}  均收益={full['mean_period_ret_pp']}pp  "
          f"均超额={full['mean_excess_pp']}pp  胜率={full['hit_rate_vs_mkt']}  "
          f"DSR={full['DSR_nt1']}  MinTRL={full['MinTRL']}  verdict={full['verdict_nt1']}")

    for r in ["BULL", "NEUTRAL", "BEAR"]:
        idx = [i for i, x in enumerate(rg) if x == r]
        if not idx:
            print(f"\n=== {r} === 无样本"); continue
        sub = summarize(r, [pr[i] for i in idx], [pm[i] for i in idx], regime=r)
        results[r] = sub[0]
        s = sub[0]
        print(f"\n=== {r} ===  n={s['n_periods']}  均收益={s['mean_period_ret_pp']}pp  "
              f"均超额={s['mean_excess_pp']}pp  胜率={s['hit_rate_vs_mkt']}  "
              f"DSR={s['DSR_nt1']}  MinTRL={s['MinTRL']}  verdict={s['verdict_nt1']}")

    OUT_JSON.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n[落盘] {OUT_JSON}")

    # ── 给 PM 的诚实结论 ──
    print("\n===== 给 PM 的跨周期结论 =====")
    bear = results.get("BEAR")
    neu = results.get("NEUTRAL")
    bull = results.get("BULL")
    if bear and bear["n_periods"] >= 10:
        verdict = "成立" if bear["mean_excess_pp"] > 0 and bear["hit_rate_vs_mkt"] > 0.5 else "不成立"
        print(f"1) 熊市 edge {verdict}：均超额 {bear['mean_excess_pp']}pp / 胜率 {bear['hit_rate_vs_mkt']}")
    else:
        print("1) 熊市样本不足（n<10），无法判定 mainline 在熊市是否保真 —— 保守按『熊市降仓』处理")
    if neu and neu["n_periods"] >= 10:
        verdict = "成立" if neu["mean_excess_pp"] > 0 and neu["hit_rate_vs_mkt"] > 0.5 else "不成立"
        print(f"2) 震荡市 edge {verdict}：均超额 {neu['mean_excess_pp']}pp / 胜率 {neu['hit_rate_vs_mkt']}")
    else:
        print("2) 震荡市样本不足")
    print(f"3) 当前(2026-08) regime=狂热末端/转折点风险高 → 依 playbook L1：本就不满仓(BEAR/CRASH 降仓)")


if __name__ == "__main__":
    main()
