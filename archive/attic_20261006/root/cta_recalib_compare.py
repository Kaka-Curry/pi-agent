# -*- coding: utf-8 -*-
"""CTA 成本口径 + 聚合口径重算前后对比（2026-09-13）。

三组对比（旧表在 `output/_bak_prectafix_20260913/`）：
  A 成本口径净效应   : 旧 `sharpe_ratio`(=旧 max)  vs  新 `sharpe_max`
                       （两者都是 max 口径；差异只来自 相对滑点+全成本 与 BollChannel 修复）
  B 聚合口径净效应   : 新 `sharpe_max`  vs  新 `sharpe_ratio`(=中位数)
  C 准入通过率       : 阈值 0.7 下的 通过票数 / 比例（旧 vs 新 max vs 新中位数）

用法
----
    cd "/Users/kaka/stock 0518/adaptive_factor_search"
    ./.venv/bin/python cta_recalib_compare.py
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

THR = 0.7
OLD = Path("output/_bak_prectafix_20260913/cta_strategy_best.csv")
NEW = Path("output/cta_strategy_best.csv")
OUT = Path("output/cta_recalib_compare.json")


def _lbl(rate: float, n: int) -> str:
    return f"{n} 只 ({rate:.1%})"


def main() -> int:
    for p in (OLD, NEW):
        if not p.is_file():
            raise SystemExit(f"❌ 缺 {p}")

    old = pd.read_csv(OLD, dtype={"ts_code": str}).set_index("ts_code")
    new = pd.read_csv(NEW, dtype={"ts_code": str}).set_index("ts_code")
    j = pd.DataFrame({
        "old_max": old["sharpe_ratio"],
        "new_max": new["sharpe_max"],
        "new_median": new["sharpe_ratio"],
        "n_strat": new.get("n_strategies"),
        "old_best": old.get("best_strategy"),
        "new_best": new.get("best_strategy"),
    })

    both = j.dropna(subset=["old_max", "new_max"])
    print("=" * 84)
    print("CTA 重算对比（成本口径 + BollChannel 修复 + 中位数聚合）")
    print("=" * 84)
    print(f"旧表 {len(old)} 只 | 新表 {len(new)} 只 | 共同票 {len(both)} 只")
    if "n_strategies" in new.columns:
        print(f"新表合格策略数分布: {new['n_strategies'].value_counts().sort_index().to_dict()}")

    rep: dict = {}

    # ── A 成本口径 ────────────────────────────────────────────────────────
    d = both["new_max"] - both["old_max"]
    print()
    print("-" * 84)
    print("A 成本口径净效应（相对 8bp + 全成本 + BollChannel 修复；均为 max 口径）")
    print(f"  Sharpe 均值 {both['old_max'].mean():.4f} → {both['new_max'].mean():.4f} "
          f"（{d.mean():+.4f}）")
    print(f"  Sharpe 中位 {both['old_max'].median():.4f} → {both['new_max'].median():.4f} "
          f"（{both['new_max'].median() - both['old_max'].median():+.4f}）")
    rep["A_cost"] = dict(
        mean_old=float(both["old_max"].mean()), mean_new=float(both["new_max"].mean()),
        median_old=float(both["old_max"].median()), median_new=float(both["new_max"].median()),
    )

    # ── B 聚合口径 ────────────────────────────────────────────────────────
    dd = new["sharpe_max"] - new["sharpe_ratio"]
    print()
    print("-" * 84)
    print("B 聚合口径净效应（max → 中位数）")
    print(f"  Sharpe 均值 {new['sharpe_max'].mean():.4f} → {new['sharpe_ratio'].mean():.4f} "
          f"（{dd.mean():+.4f}）")
    print(f"  max − 中位数：均值 {dd.mean():.4f} 中位 {dd.median():.4f} 最大 {dd.max():.4f}")
    rep["B_agg"] = dict(
        mean_max=float(new["sharpe_max"].mean()), mean_median=float(new["sharpe_ratio"].mean()),
        gap_mean=float(dd.mean()), gap_median=float(dd.median()),
    )

    # ── C 通过率 ──────────────────────────────────────────────────────────
    print()
    print("-" * 84)
    print(f"C 准入通过率（阈值 {THR}）")
    o_pass = old["sharpe_ratio"] >= THR
    nm_pass = new["sharpe_max"] >= THR
    nmed_pass = new["sharpe_ratio"] >= THR
    print(f"  旧表(max, 旧成本)     : {_lbl(o_pass.mean(), int(o_pass.sum()))}")
    print(f"  新表(max, 新成本)     : {_lbl(nm_pass.mean(), int(nm_pass.sum()))}")
    print(f"  新表(中位, 新成本)    : {_lbl(nmed_pass.mean(), int(nmed_pass.sum()))}")
    rep["C_pass"] = dict(
        old_max=[float(o_pass.mean()), int(o_pass.sum())],
        new_max=[float(nm_pass.mean()), int(nm_pass.sum())],
        new_median=[float(nmed_pass.mean()), int(nmed_pass.sum())],
    )

    # ── 失格 / 新增 ───────────────────────────────────────────────────────
    common = new.index.intersection(old.index)
    o = old.loc[common, "sharpe_ratio"] >= THR
    n = new.loc[common, "sharpe_max"] >= THR
    lost = sorted(common[o & ~n])
    gained = sorted(common[~o & n])
    print()
    print(f"  成本口径下失格（旧合格→新不合格）{len(lost)} 只，新增合格 {len(gained)} 只（共同票 {len(common)}）")
    if lost:
        print("  失格: " + ", ".join(lost[:20]) + (" ..." if len(lost) > 20 else ""))
    rep["lost_on_cost"] = lost
    rep["gained_on_cost"] = gained

    # BollChannel 是否开始贡献最优
    if "new_best" in new.columns:
        vc = new["best_strategy"].value_counts().to_dict()
        print()
        print(f"  新表最优策略分布: {vc}")
        rep["best_strategy_dist"] = {str(k): int(v) for k, v in vc.items()}

    OUT.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nJSON -> {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
