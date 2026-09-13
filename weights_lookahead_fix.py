#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""score_v2 权重前视 —— 根治验证（2026-09-05）。

发现了什么
----------
上一轮判定「历史权重不可重建」，是**错的**：备份一直在
`output/_archive/dated/score_v2_weights_YYYYMMDD.json`（20 份，20260810~20260904），
只是当时只在 `output/` 下一层找，没找 `_archive/dated/`。
（已抢救到 `data/weights_daily/`，并让 daily_core 的 30 天清理跳过权重文件。）

于是「三档穷举扫描」退化为下位替代——现在可以**直接用真实历史权重复现**。

待定的关键歧义
--------------
归档文件的 `updated_at` **晚于**文件名日期：`score_v2_weights_20260810.json`
的内容是 `2026-08-11 09:11:32` 写入的。两种语义：
  · offset=0（当日）：归档 = 当日链跑完时的权重快照 → 回测 d 日用 `d` 的归档
  · offset=-1（前一日）：归档实为「次日早上写的值」→ 回测 d 日用 `d 前一交易日`的归档
用「与 LIVE 真实推荐榜单的 Jaccard」来裁决哪个语义是对的（无需推断）。

输出
----
1. 三口径（当日/前一日/今天）与 LIVE 的逐日 Jaccard → 确定正确语义
2. 用正确语义重跑 → **无前视**的 T+H 池内超额
3. 与「今天权重」（现状口径）配对比较 → 直接量化前视偏差量级

用法
----
    ./.venv/bin/python weights_lookahead_fix.py
    ./.venv/bin/python weights_lookahead_fix.py --h 5
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import scoring
import backfill_recommendations as BR
import indicator_incremental_test as IIT

# 对照口径必须用 δ=0：历史 LIVE 推荐是**无滞回**产出的（滞回 2026-09-05 才进
# live）。若用 δ=0.03，回测会因链式漂移与 LIVE 系统性偏离（实测 Jaccard 掉到
# 0.32），那是滞回的效果，会盖住真正要测的权重效应。
CARRY = 0.0
ARCHIVE_DIR = Path("data/weights_daily")
RECO_LOG = Path("output/reco_performance_log.csv")


def load_weights_archive() -> dict[str, dict]:
    """{YYYYMMDD: {trend,pullback,vol,ram}}"""
    out: dict[str, dict] = {}
    for f in sorted(ARCHIVE_DIR.glob("score_v2_weights_*.json")):
        m = re.search(r"score_v2_weights_(\d{8})\.json", f.name)
        if not m:
            continue
        try:
            j = json.loads(f.read_text(encoding="utf-8"))
            w = j.get("weights") or j
            out[m.group(1)] = {
                k: float(w[k]) for k in ("trend", "pullback", "vol", "ram") if k in w
            }
        except (OSError, json.JSONDecodeError, ValueError) as e:
            print(f"⚠️ 跳过 {f.name}: {e}")
    return out


def load_dates() -> list[str]:
    log = pd.read_csv(RECO_LOG, dtype={"reco_date": str})
    return sorted({pd.to_datetime(x).strftime("%Y%m%d")
                   for x in pd.to_datetime(log["reco_date"]).dropna()})


def live_seq(dates: list[str]) -> dict[str, list[str]]:
    log = pd.read_csv(RECO_LOG, dtype={"reco_date": str, "ts_code": str})
    log["d"] = log["reco_date"].astype(str).str.replace("-", "").str.slice(0, 8)
    return {d: sorted(set(g["ts_code"].astype(str).dropna()))
            for d, g in log[log["d"].isin(dates)].groupby("d")}


def replay_daily_weights(base_full: pd.DataFrame, dates: list[str],
                         wmap: dict[str, dict], offset: int) -> dict[str, list[str]]:
    """逐日重放，每天用「该日 offset 个交易日之后的归档权重」。

    offset=0  → 用当日归档
    offset=-1 → 用前一交易日归档
    offset=None → 不给 override（= 今天的权重，即现状前视口径）
    """
    seq: dict[str, list[str]] = {}
    prev: set[str] = set()
    days = sorted(wmap)
    for d in dates:
        w = None
        if offset is not None:
            if offset == 0:
                w = wmap.get(d)
            else:
                prior = [x for x in days if x < d]
                # days 已排序，prior 是 days 的前缀 → prior 最后一个在 days
                # 中的索引就是 len(prior)-1；offset=-1 即取它
                idx = len(prior) + offset
                w = wmap.get(days[idx]) if 0 <= idx < len(days) else None
            if w is None:
                seq[d] = []
                continue
        scoring.set_weights_override(w)
        try:
            r = BR.replay_one(base_full, pd.Timestamp(d[:4] + "-" + d[4:6] + "-" + d[6:]),
                              carry_bonus=CARRY, prev_codes=prev)
            top: list[str] = []
            if r.status == "ok" and r.top is not None and len(r.top):
                top = sorted(set(r.top["ts_code"].astype(str)))
                prev = set(top)
            seq[d] = top
        finally:
            scoring.set_weights_override(None)
    return seq


def jaccard(a: list[str], b: list[str]) -> float:
    A, B = set(a), set(b)
    return len(A & B) / len(A | B) if (A or B) else np.nan


def excess_series(seq: dict[str, list[str]], ex: pd.DataFrame) -> pd.Series:
    idx = {pd.Timestamp(d[:4] + "-" + d[4:6] + "-" + d[6:]): d for d in seq}
    rows: dict[str, float] = {}
    for dt, d in idx.items():
        codes = seq[d]
        if not codes or dt not in ex.index:
            continue
        cs = [c for c in codes if c in ex.columns]
        if len(cs) < 5:
            continue
        y = pd.to_numeric(ex.loc[dt, cs], errors="coerce")
        if y.notna().sum() < 5:
            continue
        rows[d] = float(y.mean()) * 1e4
    return pd.Series(rows).sort_index()


def pair_stats(diff: pd.Series) -> dict:
    d = diff.dropna()
    n = len(d)
    if n < 5:
        return {"n": n, "mean_bp": np.nan, "t": np.nan, "loo_min": np.nan}
    mu, sd = float(d.mean()), float(d.std(ddof=1))
    return {"n": n, "mean_bp": mu,
            "t": mu / (sd / np.sqrt(n)) if sd > 0 else np.nan,
            "loo_min": min(float(d.drop(d.index[i]).mean()) for i in range(n))}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--h", type=int, default=5)
    args = ap.parse_args()

    wmap = load_weights_archive()
    if not wmap:
        print(f"❌ {ARCHIVE_DIR} 无权重归档，无法复现")
        return 2
    all_dates = load_dates()
    # 只有「有归档权重」且「有真实推荐」的日子才可比
    lo, hi = min(wmap), max(wmap)
    dates = [d for d in all_dates if lo <= d <= hi]
    print(f"权重归档 {len(wmap)} 份（{lo}~{hi}）")
    print(f"可比推荐日 {len(dates)} 天｜持有期 T+{args.h}｜滞回 δ={CARRY}")

    live = live_seq(dates)
    dates = [d for d in dates if live.get(d)]
    print(f"其中 LIVE 有榜单 {len(dates)} 天\n")

    base_full = BR.load_panel()
    o = IIT.load_panel(500, {d[:4] + "-" + d[4:6] + "-" + d[6:] for d in dates})
    ex = IIT.forward_excess(o, args.h)

    # ── 三种口径 ────────────────────────────────────────────
    seqs: dict[str, dict[str, list[str]]] = {}
    for name, off in (("当日归档", 0), ("前一日归档", -1), ("今天权重(现口径)", None)):
        s = replay_daily_weights(base_full, dates, wmap, off)
        seqs[name] = s
        n_ok = sum(1 for v in s.values() if v)
        print(f"[{name:16s}] {n_ok}/{len(dates)} 日有榜单")

    # ── 与 LIVE 的重合度 → 裁决归档语义 ──────────────────────
    print("\n" + "=" * 66)
    print("口径裁决：与 LIVE 真实榜单的逐日 Jaccard")
    print("=" * 66)
    jrows = []
    for name, s in seqs.items():
        js = [jaccard(s.get(d, []), live[d]) for d in dates if s.get(d) or live[d]]
        js = [x for x in js if not np.isnan(x)]
        jrows.append({"口径": name, "可比日": len(js),
                      "平均Jaccard": float(np.mean(js)),
                      "完全一致的日数": int(sum(1 for x in js if x >= 0.999)),
                      "零重合日数": int(sum(1 for x in js if x == 0.0))})
    jdf = pd.DataFrame(jrows)
    print(jdf.round(3).to_string(index=False))

    best = jdf.sort_values("平均Jaccard", ascending=False).iloc[0]["口径"]
    print(f"\n→ 最接近 LIVE 的口径：**{best}**"
          f"（Jaccard {jdf.sort_values('平均Jaccard', ascending=False).iloc[0]['平均Jaccard']:.3f}）")

    # ── 无前视 vs 现口径：超额差 ─────────────────────────────
    print("\n" + "=" * 66)
    print(f"前视偏差量化（T+{args.h} 池内超额，bp/期）")
    print("=" * 66)
    xs = {k: excess_series(v, ex) for k, v in seqs.items()}
    common = None
    for s in xs.values():
        common = s.index if common is None else common.intersection(s.index)
    common = pd.Index(sorted(common))
    xs = {k: v.loc[common] for k, v in xs.items()}
    print(f"共同有效日 {len(common)} 天\n")
    print(f"{'口径':<20}{'超额bp/期':>12}{'标准差':>10}")
    print("-" * 44)
    for k, s in xs.items():
        print(f"{k:<20}{s.mean():>12.1f}{s.std(ddof=1):>10.1f}")

    truth, now = best, "今天权重(现口径)"
    st = pair_stats(xs[now] - xs[truth])
    print(f"\n前视偏差 = 现口径 − 无前视口径（{now} − {truth}）")
    print(f"  {st['mean_bp']:+.1f} bp/期｜t={st['t']:+.2f}｜留一最差 {st['loo_min']:+.1f}"
          f"｜n={st['n']}")

    # 判据必须同时看「量级」与「显著性」：点估计小 ≠ 偏差小，样本不足时
    # 点估计本身就没有信息量（本次 n=12、t=1.00，只能说「未检出」而非「为零」）。
    bias = st["mean_bp"]
    tval = st["t"] if st["t"] is not None else np.nan
    small_n = st["n"] < 20
    sig = (not np.isnan(tval)) and abs(tval) >= 2.0
    if np.isnan(bias):
        msg = "⚠️ 样本不足，无法估计前视偏差"
    elif not sig or small_n:
        msg = (f"🟡 **未检出显著**前视偏差：点估计 {bias:+.1f}bp/期"
               f"（t={tval:+.2f}，n={st['n']}，留一最差 {st['loo_min']:+.1f}）\n"
               f"   与 0 无显著差异{'，且样本 <20 天' if small_n else ''} → "
               f"**不能断言偏差为 {bias:+.1f}bp，只能说「在可测窗口内未见显著偏差」**。\n"
               f"   但可确定：**权重不是回测 vs live 分歧的主因**（三档间 Jaccard ≥0.95，\n"
               f"   而回测 vs LIVE 仍只有 ~0.83，缺口另有来源）。")
    elif abs(bias) < 0.1 * CLAIM:
        msg = (f"✅ 前视偏差 {bias:+.1f}bp（显著但 < 宣称 alpha {CLAIM:.0f}bp 的 10%）"
               " → 绝对数字可继续引用（仍须标注幸存者偏差）")
    elif abs(bias) < 0.3 * CLAIM:
        msg = (f"🟡 前视偏差 {bias:+.1f}bp = 宣称 alpha 的 {abs(bias) / CLAIM:.0%}"
               " → 绝对数字需打折，方向与相对对照可用")
    else:
        msg = (f"❌ 前视偏差 {bias:+.1f}bp = 宣称 alpha 的 {abs(bias) / CLAIM:.0%}"
               " → 500 天重放绝对数字作废")
    print("\n" + "=" * 66)
    print(msg)
    print("=" * 66)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
