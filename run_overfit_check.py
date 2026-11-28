# -*- coding: utf-8 -*-
"""
过拟合检测桥接（run_overfit_check.py）

把统一模型的「组合回测逐期收益」喂给 skill-backtest-overfit（quantskills），
用 Deflated Sharpe / PBO / Haircut / MinTRL 诚实判断哪些信号是真 alpha、哪些只是噪声。

关键修正：不只测 ML 模型（我们已知 AUC≈0.5 不可学，测它必 FAIL），
而是用同一道门 **并列测三个候选信号**，并对 n_trials 做敏感性扫描，
分离「信号本身是噪声」与「被多重检验惩罚误伤」：
  - ml        : 统一模型 LightGBM 排序（已知不可学，作对照）
  - momentum  : 朴素动量 ret_20d（历史证明跑赢 ML）
  - mainline  : 板块动量 sector_signal（我们认定的真 edge）

做法：直接 import skill 的 build_report()（绕过 CLI argparse 不确定性），自己落盘 JSON。

用法：
  .venv/bin/python run_overfit_check.py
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
RET_DIR = ROOT / "data" / "overfit"
OUT_JSON = ROOT / "data" / "overfit_report.json"


def rebalance_returns(te: pd.DataFrame, score, top_n: int = 10, hold: int = 5,
                      cost: float = 0.0015) -> list[float]:
    """按给定 score 逐再平衡期取 TopN，返回逐期组合收益（小数、已扣成本）。

    与 portfolio_backtest 同口径（cost=单边0.15%、fwd5 严格样本外），
    但 score 可以是任意列（动量 / 板块动量 / ML 概率），用于公平并列对比。
    """
    df = te.copy()
    df["_s"] = np.asarray(score, dtype=float)
    dates = sorted(df["trade_date"].unique())
    pr: list[float] = []
    for rd in dates[::hold]:
        day = df[df["trade_date"] == rd]
        if day.empty:
            continue
        top = day.sort_values("_s", ascending=False).head(top_n)
        ex = top["fwd5"].mean()
        pr.append(float(ex) - cost if pd.notna(ex) else 0.0)
    return pr


def main() -> None:
    RET_DIR.mkdir(parents=True, exist_ok=True)
    df, feats = uam.load_panel()
    out = uam.train_and_eval(df, feats)
    te = out["te"]
    if out["model"] is None or len(te) < 100:
        raise RuntimeError("test set empty / model not trained")

    sys.path.insert(0, str(SKILL_DIR))
    from overfit_report import build_report  # type: ignore

    # 候选信号
    ml_score = out["model"].predict_proba(te[feats])[:, 1]
    candidates = {
        "ml": {"score": ml_score, "desc": "统一模型 LightGBM 排序（已知 AUC≈0.5 不可学，对照）"},
        "momentum": {"score": te["ret_20d"].values, "desc": "朴素动量 ret_20d（历史跑赢 ML）"},
    }
    if "sector_signal" in te.columns:
        candidates["mainline"] = {"score": te["sector_signal"].values,
                                  "desc": "板块动量 sector_signal（认定真 edge）"}
    elif "sector_ret_20d" in te.columns:
        candidates["mainline"] = {"score": te["sector_ret_20d"].values,
                                  "desc": "板块动量 sector_ret_20d（认定真 edge）"}

    # n_trials 敏感性扫描：分离「信号本身是噪声」与「被多重检验惩罚误伤」
    sweep = [1, 5, 25]
    results = {}
    print("===== 过拟合门 · 多信号 × n_trials 敏感性 =====\n")
    for name, c in candidates.items():
        pr = rebalance_returns(te, c["score"])
        arr = np.asarray(pr, dtype=float)
        pd.Series(arr, name="ret").to_csv(RET_DIR / f"{name}_returns.csv", index=False)
        per = {}
        for nt in sweep:
            rep = build_report(selected_returns=arr, n_trials=nt, periods_per_year=252)
            per[nt] = {
                "observed_sharpe_annual": rep.get("observed_sharpe_annual"),
                "deflated_sharpe_ratio": rep.get("deflated_sharpe_ratio"),
                "passed": rep.get("passed"),
                "verdict": rep.get("verdict"),
                "minimum_track_record_length": rep.get("minimum_track_record_length"),
            }
        results[name] = {"desc": c["desc"], "n_periods": int(arr.size), "sweep": per}
        print(f"--- {name} ({c['desc']})  T={arr.size} ---")
        for nt in sweep:
            p = per[nt]
            print(f"  n_trials={nt:>2}  DSR={p['deflated_sharpe_ratio']}  "
                  f"夏普={p['observed_sharpe_annual']}  MinTRL={p['minimum_track_record_length']}  "
                  f"verdict={p['verdict']}")
        print()

    OUT_JSON.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    survivors_nt1 = [n for n, r in results.items() if r["sweep"][1]["passed"]]
    survivors_nt25 = [n for n, r in results.items() if r["sweep"][25]["passed"]]
    print(f"[诚实汇总] n_trials=1（单一假设、无多重检验）下 PASS：{survivors_nt1 or '无'}")
    print(f"[诚实汇总] n_trials=25（多重检验惩罚）下 PASS：{survivors_nt25 or '无'}")
    print(f"[诚实声明] 我们未真挖 25 个随机配置；n_trials=25 的惩罚偏严。真正判据看 n_trials=1 + MinTRL。")
    print(f"[落盘] {OUT_JSON}  + 各信号收益 {RET_DIR}/")


if __name__ == "__main__":
    main()
