#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""score_v2 权重前视偏差 —— 量级扫描（2026-09-05）。

背景
----
`output/score_v2_weights.json` 由 reco_memory **每日更新**，而回测历史日时
读的是「今天」的文件 → 用未来权重跑历史（前视）。已确认：
  · 回测链与真实历史推荐的重合度呈时间梯度（5/6 月 Jaccard 0.0 → 9 月 1.00）
  · 底层因子（ret_60d/vol_60d）无回溯修正，差异全来自权重
  · 历史权重**不可重建**（daily_core 的按日备份从未落盘）

但权重只有 defensive / neutral / aggressive 三档**离散值** → 可能的历史状态
是有限集合，可穷举。本脚本冻结权重到每一档，分别重放同一批日期，比较：
  1. T+H 池内超额是否同号、极差多大
  2. 不同档位的 Top10 重合度（= 前视能造成的最大榜单扰动）
  3. 各组超额的留一稳健性

判定（对准「已发表结论能否继续引用」）
--------------------------------------
宣称的选股 alpha = T+5 池内超额 +205 bp（500 天重放）。
  · 三档极差 << 205 bp 且同号 → 前视是二阶小量：绝对数字需标注口径，
    方向与相对 A/B 对照仍有效。
  · 极差接近/超过 205 bp 或出现异号 → 前视是 P0：500 天重放的绝对数字作废。

用法
----
    ./.venv/bin/python weights_lookahead_scan.py                # 全窗口
    ./.venv/bin/python weights_lookahead_scan.py --h 10         # 换持有期
    ./.venv/bin/python weights_lookahead_scan.py --start 2026-06-01
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import scoring
from scoring_config import V2_WEIGHT_BY_STANCE

import backfill_recommendations as BR
import indicator_incremental_test as IIT

# 滞回值必须**从生产配置读**，不能写死（铁律 48）。此前硬编码 0.03，
# 注释写着「与 live 保持一致」—— 但靠注释维持一致就是靠不住：
# 生产一旦调 δ，这里会静默失配，扫描结论随之为另一个系统的结论。
from live_primary_picks import (CARRY_BONUS_ENABLED as _CB_EN,
                                CARRY_BONUS_VALUE as _CB_V)
CARRY = float(_CB_V) if _CB_EN else 0.0
RECO_LOG = Path("output/reco_performance_log.csv")


def load_dates(start: str, end: str) -> list[str]:
    """回测日 = reco_performance_log 里真实发过推荐的日子。"""
    log = pd.read_csv(RECO_LOG, dtype={"reco_date": str})
    ds = sorted({pd.to_datetime(x).strftime("%Y-%m-%d")
                 for x in pd.to_datetime(log["reco_date"]).dropna()})
    return [d for d in ds if start <= d <= end]


def replay_seq(base_full: pd.DataFrame, dates: list[str],
               weights: dict[str, float] | None) -> dict[pd.Timestamp, list[str]]:
    """按给定（冻结）权重重放整段日期，返回 {日期: Top10}。

    滞回 prev 严格取「上一日」的 Top10（链式），与 live 一致。
    """
    scoring.set_weights_override(weights)
    try:
        prev: set[str] = set()
        seq: dict[pd.Timestamp, list[str]] = {}
        for d in dates:
            r = BR.replay_one(base_full, pd.Timestamp(d),
                              carry_bonus=CARRY, prev_codes=prev)
            top: list[str] = []
            if r.status == "ok" and r.top is not None and len(r.top):
                top = sorted(set(r.top["ts_code"].astype(str)))
                prev = set(top)          # 停手/失败日沿用上一日，与 live 同
            seq[pd.Timestamp(d)] = top
        return seq
    finally:
        scoring.set_weights_override(None)


def live_seq(dates: list[str]) -> dict[pd.Timestamp, list[str]]:
    """真实历史推荐（live 当天实际发出去的榜单），作为对照锚。"""
    log = pd.read_csv(RECO_LOG, dtype={"reco_date": str, "ts_code": str})
    out: dict[pd.Timestamp, list[str]] = {}
    for d in dates:
        sub = log[log["reco_date"].astype(str).str.slice(0, 10) == d]
        out[pd.Timestamp(d)] = sorted(set(sub["ts_code"].astype(str).dropna()))
    return out


def excess_series(seq: dict[pd.Timestamp, list[str]],
                  ex: pd.DataFrame) -> pd.Series:
    """每组 Top10 相对「池内其余」的 T+H 超额（bp）。"""
    rows: dict[pd.Timestamp, float] = {}
    for dt, codes in seq.items():
        if not codes or dt not in ex.index:
            continue
        cs = [c for c in codes if c in ex.columns]
        if len(cs) < 5:
            continue
        y = pd.to_numeric(ex.loc[dt, cs], errors="coerce")
        if y.notna().sum() < 5:
            continue
        rows[dt] = float(y.mean()) * 1e4      # 小数 → bp
    return pd.Series(rows).sort_index()


def pair_stats(diff: pd.Series) -> dict:
    """配对差：均值、t（聚类无关的简单 t）、留一最差。"""
    d = diff.dropna()
    n = len(d)
    if n < 5:
        return {"n": n, "mean_bp": np.nan, "t": np.nan, "loo_min": np.nan}
    mu = float(d.mean())
    sd = float(d.std(ddof=1)) if n > 1 else np.nan
    t = mu / (sd / np.sqrt(n)) if sd and sd > 0 else np.nan
    loo = min(float(d.drop(d.index[i]).mean()) for i in range(n)) if n > 2 else np.nan
    return {"n": n, "mean_bp": mu, "t": t, "loo_min": loo}


def jaccard_matrix(seqs: dict[str, dict], dates: list[pd.Timestamp]) -> pd.DataFrame:
    names = list(seqs)
    m = pd.DataFrame(index=names, columns=names, dtype=float)
    for a in names:
        for b in names:
            js = []
            for dt in dates:
                A, B = set(seqs[a].get(dt, [])), set(seqs[b].get(dt, []))
                if A or B:
                    js.append(len(A & B) / len(A | B))
            m.loc[a, b] = float(np.mean(js)) if js else np.nan
    return m


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2000-01-01")
    ap.add_argument("--end", default="2099-12-31")
    ap.add_argument("--h", type=int, default=5, help="持有期（交易日）")
    args = ap.parse_args()

    dates = load_dates(args.start, args.end)
    if len(dates) < 10:
        print(f"❌ 可用推荐日仅 {len(dates)} 天，样本不足")
        return 2
    print(f"回测窗口：{dates[0]} ~ {dates[-1]}，共 {len(dates)} 个推荐日"
          f"｜持有期 T+{args.h}｜滞回 δ={CARRY}")

    t0 = time.time()
    base_full = BR.load_panel()
    print(f"panel 载入 {time.time()-t0:.1f}s")

    t1 = time.time()
    o = IIT.load_panel(500, set(dates))
    ex = IIT.forward_excess(o, args.h)
    keep = set(pd.Timestamp(d) for d in dates)
    ex = ex.loc[[d for d in ex.index if d in keep]]
    print(f"前瞻超额矩阵 {ex.shape}，{time.time()-t1:.1f}s\n")

    # ── 各组重放 ────────────────────────────────────────────────
    groups: dict[str, dict[str, float] | None] = {
        "defensive": V2_WEIGHT_BY_STANCE["defensive"],
        "neutral": V2_WEIGHT_BY_STANCE["neutral"],
        "aggressive": V2_WEIGHT_BY_STANCE["aggressive"],
    }
    seqs: dict[str, dict[pd.Timestamp, list[str]]] = {}
    for name, w in groups.items():
        t = time.time()
        seqs[name] = replay_seq(base_full, dates, w)
        n_ok = sum(1 for v in seqs[name].values() if v)
        print(f"[{name:11s}] 重放完成 {n_ok}/{len(dates)} 日有榜单，{time.time()-t:.0f}s")

    seqs["LIVE(真实)"] = live_seq(dates)

    # ── 超额对比 ────────────────────────────────────────────────
    xs = {k: excess_series(v, ex) for k, v in seqs.items()}
    common = None
    for s in xs.values():
        common = s.index if common is None else common.intersection(s.index)
    common = pd.Index(sorted(common))
    xs = {k: v.loc[common] for k, v in xs.items()}

    print(f"\n共同有效日 {len(common)} 天")
    print(f"\n{'口径':<14}{'T+' + str(args.h) + ' 超额(bp/期)':>18}{'标准差':>10}")
    print("-" * 44)
    summ = {}
    for k, s in xs.items():
        summ[k] = float(s.mean())
        print(f"{k:<14}{s.mean():>18.1f}{s.std(ddof=1):>10.1f}")

    arms = [k for k in groups]
    vals = [summ[k] for k in arms]
    spread = max(vals) - min(vals)
    print(f"\n三档极差 = {spread:.1f} bp/期"
          f"｜同号 = {all(v > 0 for v in vals) or all(v < 0 for v in vals)}")

    # ── Top10 扰动 ──────────────────────────────────────────────
    print("\nTop10 逐日平均重合度（Jaccard）")
    jm = jaccard_matrix(seqs, list(common))
    print(jm.round(3).to_string())

    # ── 配对差（相对中间档 neutral）──────────────────────────────
    print("\n配对差 vs neutral（留一法）")
    rows = []
    for k in arms + ["LIVE(真实)"]:
        if k == "neutral":
            continue
        st = pair_stats(xs[k] - xs["neutral"])
        rows.append({"口径": k, "样本": st["n"], "差值bp/期": st["mean_bp"],
                     "t": st["t"], "留一最差": st["loo_min"]})
    print(pd.DataFrame(rows).round(2).to_string(index=False))

    # ── 判定 ────────────────────────────────────────────────────
    CLAIM = 205.0        # 500 天重放宣称的 T+5 池内超额（bp）
    print("\n" + "=" * 62)
    same_sign = all(v > 0 for v in vals) or all(v < 0 for v in vals)
    if spread < 0.25 * CLAIM and same_sign:
        verdict = ("✅ 前视是二阶小量"
                   f"（极差 {spread:.0f}bp << 宣称 alpha {CLAIM:.0f}bp，且三档同号）\n"
                   "   → 500 天重放的**绝对数字**须标注「权重口径」不可当实盘预期；\n"
                   "     方向与**相对 A/B 对照**（两组同权重）仍然有效。")
    elif spread < 0.5 * CLAIM and same_sign:
        verdict = (f"🟡 前视影响中等（极差 {spread:.0f}bp vs 宣称 {CLAIM:.0f}bp，三档同号）\n"
                   "   → 绝对数字需打折引用；结论方向可用。")
    else:
        verdict = (f"❌ 前视是 P0（极差 {spread:.0f}bp，占宣称 alpha 的 "
                   f"{spread / CLAIM:.0%}；同号={same_sign}）\n"
                   "   → 500 天重放的绝对数字作废，只能引用同权重下的相对对照。")
    print(verdict)
    print("=" * 62)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
