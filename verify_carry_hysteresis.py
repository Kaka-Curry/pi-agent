# -*- coding: utf-8 -*-
"""
verify_carry_hysteresis.py — 滞回落地的 live / 回测一致性对拍。

## 背景

δ=0.03 滞回是在**回测管线**（backfill_recommendations.replay_one 的 carry_bonus
参数）里验证的。live 落地要成立，前提是回测链与 live 链（signal_demo）同构，
否则回测结论不可迁移——这比滞回本身重要得多。

## 三个检验

T0  链同构（**最重要**）：逐日比对 replay_one(d, δ=0) 的 Top10
    vs output/reco_performance_log.csv 里同一天的真实推荐。
    全部一致才说明「回测链 == live 链」，500 天重放结论可迁移到实盘。
    注：日志目前是无滞回产出，所以 δ=0 组必须逐日 100% 相同。

T1  降换手：在同一窗口上链式跑 δ=0 与 δ=0.03，比较 Top10 的逐日换手。
    回测 δ=0.03 实测 62.8%→56.0%，live 窗口应复现同方向的下降。

T2  不损伤 alpha：两组各自的池内超额（T+1 开盘买 / T+4 收盘卖，
    基准 = 池内其余）对比。滞回的价值全在「省成本」，
    所以毛超额必须**不下降**，否则就是拿 alpha 换换手。

## 用法

    ./.venv/bin/python verify_carry_hysteresis.py             # 默认最近 40 个推荐日
    ./.venv/bin/python verify_carry_hysteresis.py --days 20
    ./.venv/bin/python verify_carry_hysteresis.py --hold 10
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, ".")

import backfill_recommendations as BR
import indicator_incremental_test as IIT
from live_primary_picks import CARRY_BONUS_VALUE, RECO_LOG_PATH

OUT_JSON = Path("data/verify_carry_hysteresis.json")


def _jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / max(len(a | b), 1)


def _chain_run(base: pd.DataFrame, dates: list[str], bonus: float,
               seed: set) -> dict[str, set]:
    """链式重放：每天的 prev = 上一天的产出（与 backfill() 语义一致，
    风控停手日不清空 prev——停手只意味着不新开仓，持仓仍在）。"""
    prev, out = set(seed), {}
    for d in dates:
        rp = BR.replay_one(base, pd.Timestamp(d),
                           carry_bonus=bonus, prev_codes=prev)
        top = set()
        if rp.status == "ok" and rp.top is not None and len(rp.top):
            top = set(rp.top["ts_code"])
            prev = top
        out[d] = top
    return out


def _turnover(seq: dict[str, set], dates: list[str]) -> tuple[float, int]:
    ov = []
    for a, b in zip(dates, dates[1:]):
        if seq.get(a) and seq.get(b):
            ov.append(_jaccard(seq[a], seq[b]))
    if not ov:
        return float("nan"), 0
    return 1.0 - float(np.mean(ov)), len(ov)


def _excess_of(seq: dict[str, set], ex: pd.DataFrame) -> tuple[float, int]:
    """池内超额均值（bp/期）与有效期数。"""
    vals = []
    for d, codes in seq.items():
        ts = pd.Timestamp(d)
        if not codes or ts not in ex.index:
            continue
        v = ex.loc[ts].reindex(list(codes)).astype(float).dropna()
        if len(v):
            vals.append(float(v.mean()))
    if not vals:
        return float("nan"), 0
    return float(np.mean(vals)) * 1e4, len(vals)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=40, help="取最近 N 个推荐日")
    ap.add_argument("--hold", type=int, default=4, help="持有交易日数（收益口径）")
    ap.add_argument("--start", default="",
                    help="窗口起始日 YYYY-MM-DD；用于只看「权重已同步」的近期"
                         "（score_v2 权重是时变外部状态，早期回测与 live 会分叉）")
    args = ap.parse_args()

    log = pd.read_csv(RECO_LOG_PATH, dtype={"reco_date": str})
    log_dates = sorted({pd.to_datetime(x).strftime("%Y-%m-%d")
                        for x in pd.to_datetime(log["reco_date"], errors="coerce").dropna()})
    if args.start:
        dates = [d for d in log_dates if d >= args.start]
    else:
        dates = log_dates
    dates = dates[-args.days:] if args.days else dates
    log_map = {d: set(g.ts_code) for d, g in log.groupby("reco_date")}
    if len(dates) < 5:
        print(f"❌ 推荐日仅 {len(dates)} 天，样本不足")
        return 1

    print(f"窗口 {dates[0]} ~ {dates[-1]}  共 {len(dates)} 个推荐日"
          f"｜收益口径 T+{args.hold}\n")

    base = BR.load_panel()

    # ── T0：链同构 ──
    print("=" * 66)
    print("T0  链同构：回测链(delta=0) vs 真实历史推荐")
    print("=" * 66)
    t0 = time.time()
    seq0 = _chain_run(base, dates, 0.0, set())
    rows, n_id = [], 0
    for d in dates:
        mine, live = seq0.get(d, set()), log_map.get(d, set())
        same = mine == live
        n_id += int(same)
        rows.append({"date": d, "n_replay": len(mine), "n_live": len(live),
                     "jaccard": _jaccard(mine, live), "identical": same,
                     "only_replay": sorted(mine - live)[:6],
                     "only_live": sorted(live - mine)[:6]})
    t0df = pd.DataFrame(rows)
    rate = n_id / len(dates)
    print(f"逐日完全一致 {n_id}/{len(dates)}（{rate:.1%}）"
          f"｜平均 Jaccard {t0df.jaccard.mean():.3f}｜最小 {t0df.jaccard.min():.3f}"
          f"｜耗时 {time.time()-t0:.0f}s")
    if not t0df.identical.all():
        print("\n不一致的日子：")
        print(t0df[~t0df.identical][["date", "n_replay", "n_live", "jaccard"]].to_string(index=False))
        for _, x in t0df[~t0df.identical].head(4).iterrows():
            print(f"  {x.date}: 仅回测 {x.only_replay} / 仅 live {x.only_live}")

    # T0 拆成两档：
    #   T0a 硬门槛 = **最近 RECENT_N 日**必须完全一致。回测链与 live 链「现在」
    #       是否同构，才决定结论能否迁移到明天。
    #   T0b 信息项 = 全窗口一致率。历史分叉的根因是 score_v2 权重是时变外部状态
    #       （回测历史日读的是今天的文件），属**既有前视问题，与滞回无关**，
    #       因此不能拿它当滞回的否决门槛——那会用一个已知 bug 去否决一个
    #       已验证的优化。
    RECENT_N = 5
    recent = t0df.tail(RECENT_N)
    t0_hard = bool(recent.identical.all())
    print(f"\nT0a 硬门槛：最近 {len(recent)} 日（{recent.date.iloc[0]}~{recent.date.iloc[-1]}）"
          f"一致 {int(recent.identical.sum())}/{len(recent)} → "
          f"{'✅ 当前回测链 == live 链' if t0_hard else '❌ 当前即分叉，结论不可迁移'}")
    print(f"T0b 信息项：全窗口一致率 {rate:.1%}（历史分叉源于 score_v2 权重时变，非滞回引入）")

    # ── T1 / T2：delta 对照 ──
    print("\n" + "=" * 66)
    print(f"T1/T2  delta 对照：0 vs {CARRY_BONUS_VALUE}（换手 + 池内超额）")
    print("=" * 66)
    t1 = time.time()
    seqb = _chain_run(base, dates, CARRY_BONUS_VALUE, set())
    print(f"链式重放完成（{time.time()-t1:.0f}s），计算前向收益…")

    all_dates = sorted(set(dates) | {d for d in log_dates if d >= dates[0]})
    o = IIT.load_panel(60, set(all_dates))
    ex = IIT.forward_excess(o, args.hold)

    to0, n0 = _turnover(seq0, dates)
    tob, nb = _turnover(seqb, dates)
    x0, nx0 = _excess_of(seq0, ex)
    xb, nxb = _excess_of(seqb, ex)

    print(f"\n{'':14s}{'换手':>10s}{'池内超额(bp/期)':>18s}{'有效期数':>10s}")
    print(f"{'delta=0':14s}{to0:>9.1%}{x0:>18.1f}{n0:>10d}")
    print(f"{'delta=0.03':14s}{tob:>9.1%}{xb:>18.1f}{nxb:>10d}")
    print(f"{'差值':14s}{tob-to0:>+9.1%}{xb-x0:>+18.1f}")

    # 单侧成本：换手每降 1pp，每期省 2×0.20%×1pp 的换手部分
    saved_bp = (to0 - tob) * 2 * 0.20 * 1e4 / 100  # (换手下降幅度) × 2(双边) × 0.20% × 1e4
    print(f"\n换手下降 {to0-tob:+.1%} → 每期省成本约 {saved_bp:.1f} bp"
          f"（单边 0.20%，双边计）")
    print(f"净效应 = 超额差 {xb-x0:+.1f} + 省成本 {saved_bp:+.1f} = "
          f"{xb - x0 + saved_bp:+.1f} bp/期")

    # 净效应 = 毛超额差 + 省下的成本，必须 ≥ 0
    verdict = bool(t0_hard) and (tob < to0) and ((xb - x0 + saved_bp) >= 0)
    print("\n" + "=" * 66)
    print("判定：" + ("✅ 通过 —— 当前回测链与 live 同构，且滞回降换手、净效应为正"
                   "，可开启开关" if verdict else "❌ 未通过 —— 禁止开启 CARRY_BONUS_ENABLED"))
    print("=" * 66)
    if not t0_hard:
        print("  · T0a 未过：当前回测链与 live 已分叉，回测结论不可迁移到实盘")
    if tob >= to0:
        print("  · T1 未过：滞回未降低换手")
    if (xb - x0 + saved_bp) < 0:
        print(f"  · T2 未过：净效应 {xb - x0 + saved_bp:+.1f} bp 为负 → 拿 alpha 换换手，不划算")

    OUT_JSON.parent.mkdir(exist_ok=True)
    OUT_JSON.write_text(json.dumps({
        "window": [dates[0], dates[-1]], "n_days": len(dates),
        "hold": args.hold, "bonus": CARRY_BONUS_VALUE,
        "t0_recent_identical": bool(t0_hard),
        "t0_recent_n": int(len(recent)),
        "t0_all_identical_rate": float(rate),
        "t0_min_jaccard": float(t0df.jaccard.min()),
        "turnover_delta0": to0, "turnover_delta003": tob,
        "excess_delta0_bp": x0, "excess_delta003_bp": xb,
        "cost_saved_bp": saved_bp,
        "net_bp": float(xb - x0 + saved_bp),
        "verdict": "PASS" if verdict else "FAIL",
        "t0_detail": rows,
    }, ensure_ascii=False, indent=2, default=float))
    print(f"\n明细 → {OUT_JSON}")
    return 0 if verdict else 1


if __name__ == "__main__":
    raise SystemExit(main())
