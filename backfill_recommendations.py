# -*- coding: utf-8 -*-
"""backfill_recommendations.py — 历史推荐重放（把可验证样本从 14 天扩到 N 天）。

════════════════════════════════════════════════════════════════════════
为什么需要它
════════════════════════════════════════════════════════════════════════
`backtest_recommendations.py` 验证的是「系统推荐的票买进去赚不赚」，
结论是 alpha 为真（T+5 超额 +3.35%，置换检验 p=0.0005）。
但它只有 **14 个可验证推荐日** —— 只够「方向性线索」，不够进主链。

Top10 是每天盘后跑 `signal_demo.py` 产出的，而 signal_demo 从
`data/input_data_with_factors.csv`（全历史因子面板，2022-01-04 起 1132 日）
里取 **max(trade_date)** 的截面。既然输入是完整历史面板，
那么**把面板按 T 截断后重跑同一条评分链，就等价于「在 T 日盘后跑一次」**。

════════════════════════════════════════════════════════════════════════
前视偏差检查（写本脚本前逐项读源码确认，不是假设）
════════════════════════════════════════════════════════════════════════
signal_demo.main 的调用链里，有几个环节**传入了完整 base_df**，
必须确认它们内部按日期隔离，否则重放即前视：

| 环节 | 传参 | 前视风险 | 结论 |
|------|------|----------|------|
| get_latest_snapshot(base) | 截断后 base | 取 max(trade_date) | ✅ 无 |
| attach_volume_rhythm_snapshot(base, snap) | 完整 base | 按 (ts_code, trade_date) merge | ✅ 无（base 已截断） |
| set_market_stance(snap) | 仅当日快照 | — | ✅ 无 |
| score_cross_section(snap) | 仅当日快照 | — | ✅ 无 |
| attach_fund_v3_snapshot(snap, T) | 传 T | 内部 build_pit_fundamental_panel(hist,[T]) 是 **PIT** | ✅ 无 |
| attach_sector_momentum_blend(out) | **不传日期** | 用的 out["sector_ret_20d"] 是快照自带列 | ✅ 无 |

**唯一躲不掉的两处（不是代码 bug，是数据本身的性质）**：
1. **ML overlay 前视**：生产链在 signal_demo 之后还跑 `ml_daily_score.py`，
   用的模型是 `output/models/ml_rank_latest.joblib`（2026-08-31 训练）。
   拿它给 2022 年的截面打分 = 用未来模型。→ **本脚本只重放 score_v3 主链，
   不含 ML 层**，并在所有产出里显式标注。
2. **幸存者偏差**：`universe.CANDIDATE_TS_CODES` 是**今天**的精选池。
   实测 2022-01-04 的 133 只**全部**落在今天 193 只里（历史独有 = 0），
   即因子表是「用当前池回溯拉的历史」。→ 绝对收益会偏高，**不可当真**；
   但基准取「池内其余」，同属幸存者池，**池内超额受影响小**，
   这才是本报告的主口径。

════════════════════════════════════════════════════════════════════════
用法
────────────────────────────────────────────────────────────────────────
  # 1) 先验证重放能复现归档（必须通过，否则后面全是假的）
  ./.venv/bin/python backfill_recommendations.py --verify

  # 2) 批量重放，产出历史 Top10（默认近 250 个交易日）
  ./.venv/bin/python backfill_recommendations.py --days 250

  # 3) 只重放并写盘，不回测
  ./.venv/bin/python backfill_recommendations.py --days 250 --no-eval
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

INPUT_PATH = ROOT / "data" / "input_data_with_factors.csv"
ARCHIVE = ROOT / "output" / "_archive" / "dated"
OUT_JSON = ROOT / "data" / "rec_backfill.json"
OUT_CSV = ROOT / "data" / "rec_backfill_picks.csv"

# 重放区间下限。2022 年早期因子缺失严重（见 --verify 的逐日诊断），
# 太早的截面 assert_v2_input_factors 会直接失败。
DEFAULT_START = "20240101"


# ---------------------------------------------------------------- 重放核心
def load_panel() -> pd.DataFrame:
    """读全历史因子面板（只读一次，后续按 T 切片，避免重复 IO）。"""
    df = pd.read_csv(INPUT_PATH, dtype={"ts_code": str})
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    return df.sort_values(["trade_date", "ts_code"]).reset_index(drop=True)


class Replay:
    """单日重放结果。

    status 三态，**不可合并**：
      ok       —— 系统当天产出 Top10，可回测
      risk_off —— 系统当天**主动**不推荐（soft risk-off 触发），
                  这是策略行为不是失败。过去把它当失败，会漏掉
                  「风控到底有没有躲开暴跌」这个极重要的检验。
      failed   —— 重放/数据出错，必须点名原因
    """

    __slots__ = ("status", "asof", "top", "risk", "reason", "notes")

    def __init__(self, status, asof=None, top=None, risk=None, reason="",
                 notes=None):
        self.status, self.asof, self.top = status, asof, top
        self.risk, self.reason = risk or {}, reason
        self.notes = notes or []


def replay_one(base_full: pd.DataFrame, as_of: pd.Timestamp, *,
               carry_bonus: float = 0.0, prev_codes: set | None = None,
               force_no_gate: bool = False,
               verbose: bool = False) -> Replay:
    """在 as_of 日盘后重跑一次评分链。

    永远返回 Replay 对象（不返回 None / 空表）。空表会被下游读成
    「有数据但全为空」，比显式状态危险得多（2026-09-03 教训）。

    force_no_gate：绕过 soft risk-off 闸门，强制出 Top10（**审计专用**）。
    用途 = 测量「危机日本该拿到多少 alpha」，从而判断风控停手的机会成本。
    正常生产绝不能开。出的票会打上 `_forced_nogate` 标记，便于区分。

    carry_bonus：给**昨日已持有**的票在 score_v3 上加成的绝对值（滞回）。
    目的是压低换手——「第 10 名 vs 第 11 名」的分差常在噪音里，为这点分差
    换股付的是确定成本。加成直接加在 score_v3 上再进真实选股链，
    **不复制选股逻辑**（选股链含 apply_high_ret60_inertia_block 等条件过滤，
    离线复现不了 —— 2026-09-05 实测：离线模拟与真实 Top10 重合仅 26.7%）。
    """
    # 惰性导入：这些模块 import 时带 side effect，且只在真正重放时才需要
    from scoring import (assert_v2_input_factors, get_latest_snapshot,
                         score_cross_section, set_market_stance)
    from universe import CANDIDATE_TS_CODES, attach_stock_names
    from volume_factors import attach_volume_rhythm_snapshot
    from live_primary_picks import select_live_execution_topn

    # ① 截断到 as_of —— 这一步是「无前视」的全部保证
    base = base_full[base_full["trade_date"] <= as_of]
    if base.empty:
        return Replay("failed", reason=f"{as_of.date()} 截断后无数据")
    base = base[base["ts_code"].isin(CANDIDATE_TS_CODES)]
    if base.empty:
        return Replay("failed", reason=f"{as_of.date()} 池内无数据")

    try:
        assert_v2_input_factors(base)
    except Exception as e:
        return Replay("failed", reason=f"因子校验 {type(e).__name__}: {e}")

    try:
        latest, df_latest = get_latest_snapshot(base)
        if df_latest is None or df_latest.empty:
            return Replay("failed", asof=latest, reason="当日快照为空")
        # ② get_latest_snapshot 取 max(trade_date)：as_of 非交易日时，
        #    实际算的是它之前的最后一个交易日，必须用它回写日期
        df_latest = attach_volume_rhythm_snapshot(base, df_latest)
        set_market_stance(df_latest)
        df_scored = attach_stock_names(score_cross_section(df_latest))
        # 基本面是加分项，失败退回纯技术不算致命 ——
        # 但**必须留痕**：批量重放时 verbose=False，静默失败等于没发生过
        notes: list[str] = []
        try:
            from fund_v3_daily import attach_fund_v3_snapshot
            df_scored = attach_fund_v3_snapshot(df_scored, latest)
        except Exception as e:
            notes.append(f"fund_v3 附着失败 {type(e).__name__}: {e}")
        from v3_stage import apply_v32_live_overlays
        df_scored = apply_v32_live_overlays(df_scored, base, latest)
        _maybe_dump(df_scored, latest)
        # 滞回加成：**直接调用生产同一个函数**，不自建副本。
        # 2026-09-13 实测故障：本地副本缺 `v3_lead_chase` 排除条件
        # （生产对追高票不给加成：m = m & ~v3_lead_chase），于是重放会把
        # 生产刻意不加成的票也加上去 → 与归档不一致。
        # 同一条链只能有一处实现，复制即分叉。
        if carry_bonus and prev_codes:
            from live_primary_picks import apply_carry_hysteresis
            df_scored = apply_carry_hysteresis(
                df_scored, prev_codes, bonus=carry_bonus)
        pick = select_live_execution_topn(df_scored, base, latest,
                                          default_top_n=10,
                                          soft_risk_off=None if not force_no_gate else False)
        risk = {
            "active": bool(pick.risk.active),
            "severity": str(pick.risk.severity),
            "crisis": str(pick.risk.crisis_level),
            "top_n": int(pick.risk.top_n),
            "skip_new": bool(pick.risk.skip_new_entries),
            "reasons": list(pick.risk.reasons or []),
            "mode": str(pick.selection_mode),
        }
        top = pick.top
        if top is None or top.empty:
            # ③ 关键区分：空 Top10 是**风控主动不出票**，不是失败
            return Replay("risk_off", asof=latest, risk=risk, notes=notes)
        top = top.copy()
        top["_asof"] = pd.Timestamp(latest)
        if force_no_gate:
            top["_forced_nogate"] = True
            # 闸门被绕过时，risk 里仍保留真实 DEFCON，供下游按危机日分组
            risk["forced_nogate"] = True
        return Replay("ok", asof=latest, top=top, risk=risk, notes=notes)
    except Exception as e:
        # ④ 异常原因绝不吞掉：批量重放时也会收集，见 backfill()
        return Replay("failed", reason=f"{type(e).__name__}: {e}")


# ---------------------------------------------------------------- 一致性验证
def verify(n_recent: int = 6) -> int:
    """重放最近 N 个已归档交易日，与归档比对。

    这是整个扩样本工程的地基：**重放必须能复现生产链**，
    否则后面 1000 天的回测全是在测一个不存在的系统。

    ⚠️ 生产链每天先跑**换手滞回**（`live_primary_picks.CARRY_BONUS_ENABLED`，
    δ=0.03）再选股。重放漏掉这一层会得到「每天恒差一个 δ」的**假分叉**——
    2026-09-13 实测 `max|Δ|` 恒为 3.00e-02，一度被误判成「重放不支持 v3.7」，
    实际重放 import 的就是生产代码、从无分叉。prev_codes 必须与生产同源
    （`load_prev_picks` 读 reco_performance_log.csv），**不能**用重放自身
    前一日结果自链 —— 那是另一条链。

    判据是「**最近连续若干交易日**是否逐位一致」。早于评分代码变更日的归档
    （如 2026-09-04，v3.5/v3.6/v3.7 在其后才上线）**本就不可复现**，
    属正常历史差异，不代表当前链有问题。
    """
    print("=" * 78)
    print("重放一致性验证 —— 重放结果必须与归档逐位一致（或差异可解释）")
    print("=" * 78)

    base = load_panel()
    arch_all = sorted(ARCHIVE.glob("signal_demo_top10_*.csv"))
    if not arch_all:
        print("❌ 无归档可比对")
        return 1
    dates = sorted({p.stem.split("_")[-1] for p in arch_all})[-n_recent:]

    # 生产链每一天都会先跑「换手滞回」再选股（signal_demo 内 CARRY_BONUS_ENABLED）。
    # 重放漏掉这一层，就会出现「每天恒差一个 δ」的假分叉 —— 2026-09-13 实测：
    # max|Δ| 恒为 3.00e-02，恰好等于 CARRY_BONUS_VALUE。
    # prev_codes 必须与生产同源（load_prev_picks 读 output/reco_performance_log.csv），
    # **不能**用「重放自己前一日的结果自链」——那是另一条链，样本外行为不同。
    from live_primary_picks import (CARRY_BONUS_ENABLED, CARRY_BONUS_VALUE,
                                    load_prev_picks)
    print(f"\n生产滞回：{'开' if CARRY_BONUS_ENABLED else '关'}"
          f"（δ={CARRY_BONUS_VALUE}）")
    if CARRY_BONUS_ENABLED:
        print("  → 逐日按生产同源复现（读 reco_performance_log.csv 取昨日推荐）")

    rows = []
    for d in dates:
        ap = ARCHIVE / f"signal_demo_top10_{d}.csv"
        if not ap.exists():
            continue
        a = pd.read_csv(ap, dtype={"ts_code": str})
        cb, pc = 0.0, None
        if CARRY_BONUS_ENABLED:
            _codes, _prev_dt = load_prev_picks(pd.Timestamp(d))
            if _codes:
                cb, pc = CARRY_BONUS_VALUE, _codes
        t0 = time.time()
        rp = replay_one(base, pd.Timestamp(d), carry_bonus=cb, prev_codes=pc,
                        verbose=True)
        dt = time.time() - t0
        if rp.status != "ok":
            rows.append({"date": d, "ok": False,
                         "note": f"{rp.status}: {rp.reason or rp.risk.get('severity','')}"})
            continue
        r = rp.top

        # 比对口径：代码集合 + score_v3 数值
        scol = "score_v3" if "score_v3" in a.columns else None
        if scol is None:
            cand = [c for c in a.columns if c.startswith("score_v3")]
            scol = cand[0] if cand else None
        if scol is None or scol not in r.columns:
            rows.append({"date": d, "ok": False, "note": f"无 {scol} 列可比"})
            continue

        ma = a[["ts_code", scol]].dropna().set_index("ts_code")[scol]
        mr = r[["ts_code", scol]].dropna().set_index("ts_code")[scol]
        common = sorted(set(ma.index) & set(mr.index))
        if not common:
            rows.append({"date": d, "ok": False, "note": "代码集合无交集"})
            continue
        diff = (ma.loc[common] - mr.loc[common]).abs()
        rows.append({
            "date": d, "ok": True,
            "n_arch": len(ma), "n_replay": len(mr), "n_common": len(common),
            "overlap": len(common) / max(len(ma), 1),
            "max_diff": float(diff.max()), "sec": dt,
        })

    print(f"\n{'归档日':<10}{'归档':>5}{'重放':>5}{'交集':>5}{'重叠率':>8}{'max|Δscore|':>13}{'耗时':>7}")
    print("-" * 58)
    for r in rows:
        if not r.get("ok"):
            print(f"  {r['date']:<8} {'—':>5}{'—':>5}{'—':>5}{'—':>8}  {r.get('note','')}")
            continue
        flag = "✅" if r["max_diff"] < 1e-6 else ("⚠️" if r["max_diff"] < 0.05 else "❌")
        print(f"  {r['date']:<8}{r['n_arch']:>5}{r['n_replay']:>5}{r['n_common']:>5}"
              f"{r['overlap']:>8.0%}{r['max_diff']:>13.2e}{r['sec']:>6.1f}s {flag}")

    ok = [r for r in rows if r.get("ok")]
    exact = [r for r in ok if r["max_diff"] < 1e-6]
    print(f"\n可比对 {len(ok)} 天，其中逐位一致 {len(exact)} 天")
    if ok:
        print(f"平均重叠率 {np.mean([r['overlap'] for r in ok]):.0%}，"
              f"平均耗时 {np.mean([r['sec'] for r in ok]):.1f}s/天")

    # ── 验收判据：**最近连续**逐位一致天数 ──
    # 只看「一共几天一致」会被早期不可复现日稀释：真实要求是
    # 「当前生产链能否被复现」，只要最近这段连续一致即可。
    # 全区间都一致 = 完美；最近一段一致 = 重放与当前生产链同构（可回测）；
    # **最近一天都不一致 = 重放已与生产链脱节**，这是必须拦住的情况。
    streak = 0
    for r in reversed(rows):
        if r.get("ok") and r["max_diff"] < 1e-6:
            streak += 1
        else:
            break
    print(f"→ 最近连续逐位一致：**{streak} 天**（验收判据）")
    if streak == 0:
        print("\n❌ 最近一个归档日都无法复现 —— 重放与生产链已脱节，"
              "禁止用于回测。先查滞回/评分配置是否漏复现。")
        return 1
    if streak < 3:
        print(f"   ⚠️ 连续一致不足 3 天，判据偏弱，建议加查最近的评分配置改动。")

    if len(ok) < max(1, len(rows) // 2):
        print("\n❌ 可比对天数过少，重放链路不可用。")
        return 1
    if not exact:
        print("\n❌ 没有一天能逐位复现 —— 重放与生产链不一致，禁止用于回测。")
        return 1
    if len(exact) < len(ok):
        print(f"\n⚠️ {len(ok)-len(exact)} 天有偏差。早期偏差通常来自评分代码/配置改动，"
              f"\n   属**正常的历史不可复现**，但要在报告里标注：重放 ≠ 当日真实推荐。")
    else:
        print("\n✅ 全部逐位一致 —— 重放可复现生产链。")
    return 0


# ---------------------------------------------------------------- 批量重放
def backfill(days: int | None, start: str, out_csv: Path,
             eval_after: bool = True) -> int:
    base = load_panel()
    all_dates = sorted(base["trade_date"].unique())
    if days:
        all_dates = all_dates[-days:]
    else:
        all_dates = [d for d in all_dates
                     if pd.Timestamp(d).strftime("%Y%m%d") >= start]

    print(f"重放区间：{pd.Timestamp(all_dates[0]).date()} ~ "
          f"{pd.Timestamp(all_dates[-1]).date()}  共 {len(all_dates)} 个交易日")
    print("（每个交易日 = 一次完整评分链调用，含 fund_v3 基本面附着）\n")

    picks, riskoff, failed = [], [], []
    note_ct: dict[str, int] = {}
    t0 = time.time()
    prev_codes: set = set()   # 滞回用：昨日持仓
    # ⚠️ 历史（2024~2026-05）没有 reco_performance_log.csv，无法像生产那样
    # 「读昨日归档」取 prev_codes，只能用**重放自己的前一日结果**自链。
    # 这回答的是「当前这套配置放到历史上会怎样」，不是「历史当日真跑的是这个」。
    # 与实盘的偏离已在 caveats 里显式声明，禁止当作实盘历史业绩引用。
    for i, d in enumerate(all_dates, 1):
        rp = replay_one(base, pd.Timestamp(d),
                        carry_bonus=CARRY_BONUS, prev_codes=prev_codes,
                        force_no_gate=FORCE_NO_GATE)
        if rp.status == "ok" and rp.top is not None and len(rp.top):
            prev_codes = set(rp.top["ts_code"])
        # 风控停手日不清空 prev_codes：停手只意味着「今天不新开仓」，
        # 已持有的仓位并未平掉，次日仍应享受滞回加成
        # 非致命降级（如 fund_v3 附着失败）也要汇总计数，不能因为
        # verbose=False 就无声消失 —— 那是「静默失效」的标准形态
        for nt in rp.notes:
            key = nt.split(":", 1)[0]
            note_ct[key] = note_ct.get(key, 0) + 1
        # 日期格式必须与回测口径一致（%Y%m%d 无横线）。
        # 2026-09-04 踩坑：这里写成 "2026-07-02" 而回测用 "20260702"，
        # 风控停手日一条都匹配不上，检验静默输出空结果且无任何告警。
        ds = pd.Timestamp(d).strftime("%Y%m%d")
        if rp.status == "ok":
            picks.append(rp.top)
        elif rp.status == "risk_off":
            # 风控主动不出票 —— 单独记录，后面要检验它躲得对不对
            riskoff.append({"trade_date": ds, **rp.risk})
        else:
            failed.append((ds, rp.reason))
        if i % 25 == 0 or i == len(all_dates):
            el = time.time() - t0
            eta = el / i * (len(all_dates) - i)
            print(f"  {i}/{len(all_dates)}  推荐 {len(picks)}  "
                  f"风控停手 {len(riskoff)}  失败 {len(failed)}  "
                  f"已用 {el:.0f}s  预计还需 {eta:.0f}s")

    if not picks:
        print("\n❌ 无任何一天产出推荐，不写盘。")
        if failed:
            print(f"   失败 {len(failed)} 天，前 3 个原因：")
            for ds, why in failed[:3]:
                print(f"     {ds}  {why[:90]}")
        return 1

    df = pd.concat(picks, ignore_index=True)
    df["trade_date"] = pd.to_datetime(df["_asof"]).dt.strftime("%Y%m%d")
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out_csv, index=False)
    print(f"\n→ 已写 {out_csv.name}：{len(df)} 行 / "
          f"{df['trade_date'].nunique()} 个推荐日 / {df['ts_code'].nunique()} 只票")
    print(f"  风控停手 {len(riskoff)} 天（系统主动不推荐，非失败）")

    if note_ct:
        print(f"\n⚠️ 非致命降级累计 {sum(note_ct.values())} 次（不影响重放，但要如实记录）：")
        for k, v in sorted(note_ct.items(), key=lambda kv: -kv[1]):
            print(f"     {v:>4} 天  {k}")

    if failed:
        print(f"\n❌ 真失败 {len(failed)} 天 —— 这是数据/代码问题，必须修，不能忽略：")
        for ds, why in failed[:5]:
            print(f"     {ds}  {why[:90]}")

    if riskoff:
        sev = {}
        for r in riskoff:
            sev[r["severity"]] = sev.get(r["severity"], 0) + 1
        print(f"  风控停手档位分布：{sev}")

    if DUMP_ROWS:
        dump = pd.concat(DUMP_ROWS, ignore_index=True)
        p = out_csv.parent / "rec_backfill_topN.csv"
        dump.to_csv(p, index=False)
        print(f"→ 旁路取证 {p.name}：{len(dump)} 行 / "
              f"{dump['trade_date'].nunique()} 天 / 每天前 {DUMP_TOP_N} 名")

    if eval_after:
        return evaluate(df, pd.DataFrame(riskoff), len(all_dates))
    return 0


# ---------------------------------------------------------------- 回测
def _price_wide():
    import backtest_recommendations as BR
    panel = BR.load_price_panel()
    wo = panel.set_index(["ts_code", "date"])["open"].unstack("date")
    wc = panel.set_index(["ts_code", "date"])["close"].unstack("date")
    return wo, wc, sorted(wc.columns)


def forward_returns(df: pd.DataFrame, horizons=(1, 3, 5, 10),
                    riskoff: pd.DataFrame | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """给重放推荐加前向收益列 r1/r3/r5/r10，并返回每日「池内其余」基准表。

    口径固定：T+1 **开盘**买 → T+N **收盘**卖（Top10 是盘后出的，T 日收盘买不到）。
    基准取池内其余而非全 A，否则量到的是赛道 beta 不是选股 alpha。

    返回 (picks, bench)；picks 含 r{h} 与 bench 两列，供 loo_gate 直接吃。
    """
    import backtest_recommendations as BR
    wo, wc, dates = _price_wide()
    pos = {d: i for i, d in enumerate(dates)}
    from universe import CANDIDATE_TS_CODES
    pool = [c for c in CANDIDATE_TS_CODES if c in wc.index]

    def fwd(i: int, codes: list[str], n: int) -> pd.Series:
        o = wo[dates[i + 1]].reindex(codes)
        c = wc[dates[i + n]].reindex(codes)
        return (c / o - 1).replace([np.inf, -np.inf], np.nan).dropna()

    rows, brows = [], []
    for td, g in df.groupby("trade_date"):
        if td not in pos:
            continue
        i = pos[td]
        codes = [c for c in g["ts_code"] if c in wc.index]
        for n in horizons:
            if i + n >= len(dates):
                continue  # 各周期独立判断可验证性，不要按最长周期一刀切
            for c_, v in fwd(i, codes, n).items():
                rows.append({"trade_date": td, "ts_code": c_, "h": n, "r": float(v)})
            rest = [c for c in pool if c not in set(codes)]
            br = fwd(i, rest, n)
            if len(br):
                brows.append({"trade_date": td, "h": n, "bench": float(br.median())})

    # 风控停手日不在 df 里，必须单独补算，否则风控检验永远没数据
    if riskoff is not None and not riskoff.empty:
        seen = set(df["trade_date"])
        for td in riskoff["trade_date"]:
            if td in pos and td not in seen:
                i = pos[td]
                for n in horizons:
                    if i + n >= len(dates):
                        continue
                    br = fwd(i, list(pool), n)
                    if len(br):
                        brows.append({"trade_date": td, "h": n,
                                      "bench": float(br.median())})

    pk = pd.DataFrame(rows)
    bm = pd.DataFrame(brows)
    if pk.empty:
        return pk, bm
    bmap = bm.set_index(["trade_date", "h"])["bench"]
    pk["bench"] = pd.MultiIndex.from_frame(pk[["trade_date", "h"]]).map(bmap)
    # 宽表形态（r1/r3/r5/r10），供 loo_gate 与后续归因直接用
    wide = pk.pivot_table(index=["trade_date", "ts_code"], columns="h",
                          values="r").rename(columns=lambda h: f"r{h}").reset_index()
    wb = pk[["trade_date", "h", "bench"]].drop_duplicates()
    wb = wb.pivot_table(index="trade_date", columns="h",
                        values="bench").rename(columns=lambda h: f"bench{h}")
    wide = wide.merge(wb, on="trade_date", how="left")
    # ctx：置换检验需要「池内个股」收益分布，不能只给中位数，
    # 否则无法模拟「随机抽同样多只」的对照
    ctx = {"pool": pool, "dates": dates, "pos": pos, "fwd": fwd}
    return wide, bm, ctx


def evaluate(df: pd.DataFrame, riskoff: pd.DataFrame | None = None,
             n_days_total: int = 0) -> int:
    """用与 backtest_recommendations.py **同一口径** 评估：T+1 开盘买 → T+N 收盘卖。

    基准取「池内其余」而非全 A —— 否则量到的是赛道 beta 不是选股 alpha。
    另含一项独立检验：**风控停手日 vs 正常日，池内后续收益分别是多少**
    （回答「系统让我空仓，到底躲对没有」）。
    """
    import backtest_recommendations as BR  # noqa: F401  保证同口径

    HOR = [1, 3, 5, 10]
    pk, bm, ctx = forward_returns(df, HOR, riskoff)
    if pk.empty:
        print("❌ 无可验证样本（后续行情不足）")
        return 1
    pool, pos, fwd = ctx["pool"], ctx["pos"], ctx["fwd"]
    dates = ctx["dates"]

    # pk 是**宽表**：一行一票，列 r1/r3/r5/r10 + bench1/bench3/...
    # （2026-09-04 重构：forward_returns 同时供 evaluate 与 attribute_replay 用，
    #   后者要宽表给 loo_gate 吃。此处必须按宽表取值 —— 曾漏改导致 KeyError 'h'）
    res = {}
    for n in HOR:
        col, bcol = f"r{n}", f"bench{n}"
        if col not in pk.columns:
            res[n] = {"note": f"缺 {col} 列"}
            continue
        sub = pk.dropna(subset=[col])
        if len(sub) < 20:
            res[n] = {"note": f"样本不足（{len(sub)} 条）"}
            continue
        x = sub[col]
        ex = x - sub[bcol] if bcol in sub.columns else x - np.nan
        daily = ex.groupby(sub["trade_date"]).mean().dropna()
        t_naive = float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x)))) if x.std(ddof=1) > 0 else np.nan
        t_cl = (float(daily.mean() / (daily.std(ddof=1) / np.sqrt(len(daily))))
                if len(daily) > 3 and daily.std(ddof=1) > 0 else np.nan)
        res[n] = {
            "n": int(len(sub)), "n_days": int(sub["trade_date"].nunique()),
            "win_rate": float((x > 0).mean()),
            "mean_ret": float(x.mean()), "median_ret": float(np.median(x)),
            "mean_bench": float(sub[bcol].mean()) if bcol in sub.columns else None,
            "mean_excess": float(ex.mean()) if bcol in sub.columns else None,
            "t_naive": t_naive, "t_clustered": t_cl,
            "days_positive": int((daily > 0).sum()),
            "daily_excess_std": float(daily.std(ddof=1)) if len(daily) > 1 else None,
            "pct_lt_m5": float((x < -0.05).mean()),
            "pct_lt_m10": float((x < -0.10).mean()),
        }

    # ── ② 风控停手检验：系统喊停的日子，池内后面真的跌了吗 ──
    gate = {}
    if riskoff is not None and not riskoff.empty:
        bmap = bm.set_index(["trade_date", "h"])["bench"]
        for n in [5]:
            off, on = [], []
            offdays = set(riskoff["trade_date"])
            for td in sorted(bm[bm["h"] == n]["trade_date"].unique()):
                v = bmap.get((td, n))
                if v is None or not np.isfinite(v):
                    continue
                (off if td in offdays else on).append(v)
            if len(off) >= 3 and len(on) >= 3:
                gate = {
                    "horizon": n, "n_off": len(off), "n_on": len(on),
                    "pool_ret_after_riskoff": float(np.mean(off)),
                    "pool_ret_normal": float(np.mean(on)),
                    "avoided": float(np.mean(on) - np.mean(off)),
                    "worst_off_day": float(np.min(off)),
                }
            else:
                # 不可静默：匹配不上就是匹配不上，必须让人看见
                print(f"⚠️ 风控检验样本不足（停手 {len(off)} 天 / 正常 {len(on)} 天）"
                      f"—— 停手日是否落进收益面板？若持续为 0，查日期格式是否一致")
    elif riskoff is not None:
        print("⚠️ 本次重放没有风控停手日 → 无法检验风控有效性"
              "（若区间内本应有暴跌日，先查 replay_one 的 risk_off 判定）")

    # ── ③ 置换检验：不依赖分布假设 ──
    perm = {}
    sub5 = pk.dropna(subset=["r5"])
    if len(sub5) >= 50:
        rng = np.random.default_rng(7)
        byday = {}
        for td, g in sub5.groupby("trade_date"):
            i = pos.get(td)
            if i is None or i + 5 >= len(dates):
                continue
            picked = set(g["ts_code"])
            rest = [c for c in pool if c not in picked]
            rv = fwd(i, rest, 5).dropna().values
            if len(rv) >= len(picked):
                byday[td] = (len(picked), rv)
        if len(byday) >= 5:
            # 真实：每日推荐均值 → 再平均（与模拟同口径，避免大票天数权重不同）
            real_daily = np.array([sub5[sub5["trade_date"] == td]["r5"].mean()
                                   for td in byday])
            real_mean = float(real_daily.mean())
            B = 2000
            sims = np.empty(B)
            for b in range(B):
                # 一次模拟 = 每天都随机抽同样多只 → 每日均值 → 总平均
                sims[b] = np.mean([rng.choice(rv, size=k, replace=False).mean()
                                   for k, rv in byday.values()])
            perm = {
                "B": B, "n_days": len(byday),
                "real_mean": real_mean,
                "rand_mean": float(sims.mean()),
                "rand_p05": float(np.percentile(sims, 5)),
                "rand_p95": float(np.percentile(sims, 95)),
                "p_value": float((sims >= real_mean).mean()),
                "excess_vs_rand": float(real_mean - sims.mean()),
            }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps({
        "generated": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"),
        "n_rec_days": int(df["trade_date"].nunique()),
        "n_days_scanned": n_days_total,
        "n_riskoff_days": 0 if riskoff is None else int(len(riskoff)),
        # 停手日明细必须落盘：只存计数（24）不存日期，等于把
        # 「哪几天喊停、后来跌没跌」这个可复核的证据链丢掉了
        "riskoff_days": ([] if riskoff is None else
                         riskoff.to_dict(orient="records")),
        "date_range": [str(df["trade_date"].min()), str(df["trade_date"].max())],
        "caveats": [
            "不含 ML overlay（ml_rank_latest.joblib 是 2026-08-31 训练，用于历史即前视）",
            "池为当前精选池回溯，绝对收益含幸存者偏差、偏高；池内超额受影响小",
            "重放用当日评分代码，历史评分可能与当日生产代码不同（见 --verify）",
            "推荐日已剔除风控停手日 → 样本含条件偏差，风控价值见 risk_gate 一节",
            f"含换手滞回 δ={CARRY_BONUS}（与生产同配置）；2026-05-26 前无 reco 日志，"
            "prev_codes 由重放自链生成，非历史当日真实持仓",
        ],
        "by_horizon": res, "risk_gate": gate, "permutation": perm,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n" + "=" * 80)
    print("重放推荐回测（口径：T+1 开盘买 → T+N 收盘卖，基准 = 池内其余）")
    print("=" * 80)
    print(f"{'周期':<7}{'样本':>6}{'天数':>6}{'收益':>9}{'池内其余':>10}{'超额':>9}"
          f"{'胜率':>7}{'t聚类':>8}{'日为胜':>9}{'跌超5%':>8}")
    print("-" * 80)
    for n in HOR:
        r = res.get(n, {})
        if "note" in r:
            print(f"  T+{n:<4} {r['note']}")
            continue
        print(f"  T+{n:<4}{r['n']:>6}{r['n_days']:>6}{r['mean_ret']:>+9.2%}"
              f"{r['mean_bench']:>+10.2%}{r['mean_excess']:>+9.2%}{r['win_rate']:>7.1%}"
              f"{r['t_clustered']:>+8.2f}{r['days_positive']:>6}/{r['n_days']:<3}"
              f"{r['pct_lt_m5']:>8.1%}")

    if perm:
        print(f"\n【置换检验 B={perm['B']}, {perm['n_days']} 天】"
              f"真实 {perm['real_mean']:+.2%} vs 池内随机抽同样多 "
              f"{perm['rand_mean']:+.2%}（随机 5%~95% 区间 "
              f"{perm['rand_p05']:+.2%}~{perm['rand_p95']:+.2%}）")
        print(f"  → p={perm['p_value']:.4f}  "
              f"{'✅ alpha 显著' if perm['p_value'] < 0.05 else '❌ 与随机无异'}")

    if gate:
        print(f"\n【风控停手检验 T+{gate['horizon']}】—— 系统喊停的日子，池内后来跌了吗")
        print(f"  停手日 {gate['n_off']} 天：池内后续 {gate['pool_ret_after_riskoff']:+.2%}"
              f"（最差一天 {gate['worst_off_day']:+.2%}）")
        print(f"  正常日 {gate['n_on']} 天：池内后续 {gate['pool_ret_normal']:+.2%}")
        print(f"  → 每次停手平均避开 {gate['avoided']:+.2%}  "
              f"{'✅ 风控有价值' if gate['avoided'] > 0 else '⚠️ 风控在踏空'}")

    print(f"\n→ 已写 {OUT_JSON.name}")
    return 0


# 2026-09-05：重放一次要 14 分钟，只够测一个「换手惩罚」档位。
# 改为重放时顺便 dump 前 N 名及排序分，之后所有档位都能**离线扫描**，
# 一次 14 分钟投资换完整档位曲线。空列表 = 不 dump。
DUMP_TOP_N = 0
DUMP_ROWS: list[pd.DataFrame] = []
# 滞回加成：给昨日持仓的 score_v3 加多少（绝对值，按 score_v3 尺度定）。
# 默认 = **生产链的实际配置**（2026-09-13 修正）。此前默认写死 0.0，
# 使 `--days N` 重放出的 alpha 属于「无滞回」这条并不在跑的链；
# 而 verify 又漏传该参数，于是每天恒差一个 δ。想复现关闭态显式传 --carry-bonus 0。
CARRY_BONUS = 0.0
# 审计专用：绕过 soft risk-off 强制出票，用于测量危机日的机会成本。
# 生产环境必须为 False——它只是把闸门拆掉来量一下「闸门挡掉了多少收益」。
FORCE_NO_GATE = False
DUMP_COLS = ("ts_code", "score_v3", "fundamental_score_v3",
             "score_eligible_new", "rank_today_v3")


def _maybe_dump(df_scored: pd.DataFrame, asof) -> None:
    """按 score_v3 取前 N 名落盘（不影响正式选股，纯旁路取证）。"""
    if DUMP_TOP_N <= 0 or "score_v3" not in df_scored.columns:
        return
    cols = [c for c in DUMP_COLS if c in df_scored.columns]
    top = (df_scored.dropna(subset=["score_v3"])
           .nlargest(DUMP_TOP_N, "score_v3")[cols].copy())
    if top.empty:
        return
    top.insert(0, "trade_date", pd.Timestamp(asof).strftime("%Y%m%d"))
    top.insert(1, "raw_rank", range(1, len(top) + 1))
    DUMP_ROWS.append(top)


def _production_carry_bonus() -> float:
    """读生产链实际在用的滞回值（开关关则 0）。

    默认值必须来自生产配置，不能写死 —— 否则重放会静默跑在一条
    **并不存在于实盘**的链上，而报告里看不出来（2026-09-13 教训）。
    读不到时宁可显式打印并用 0，也不猜一个数。
    """
    try:
        from live_primary_picks import CARRY_BONUS_ENABLED, CARRY_BONUS_VALUE
    except Exception as e:
        print(f"⚠️ 读取生产滞回配置失败 {type(e).__name__}: {e}"
              f" → 本次按无滞回重放（结果与实盘链不同，禁止当实盘口径引用）")
        return 0.0
    return float(CARRY_BONUS_VALUE) if CARRY_BONUS_ENABLED else 0.0


def eval_only(days: int | None, start: str, out_csv: Path) -> int:
    """用已有 picks CSV 重跑评估（不重放）。

    风控停手日由「扫描区间 − 有推荐的日子」反推 —— 二者互补且唯一，
    与重放时记录的停手集合完全等价（档位 severity 会标 unknown，
    但 gate 检验只按 trade_date 匹配，不影响结论）。
    """
    if not out_csv.exists():
        print(f"❌ 找不到 {out_csv}，请先跑 --days N 重放")
        return 1
    df = pd.read_csv(out_csv, dtype={"trade_date": str})
    base = load_panel()
    all_dates = sorted(base["trade_date"].unique())
    # 扫描区间必须收敛到 picks 实际覆盖的范围。2026-09-05 踩坑：
    # 直接用 --days 默认值得到 649 天，而重放只覆盖 495 天，于是「扫描区间 −
    # 有推荐的日子」把区间外 149 天也算成风控停手（反推得 173 天，真实仅 24 天），
    # 风控检验被严重污染却毫无报错。反推法成立的唯一前提就是区间一致。
    lo, hi = df["trade_date"].min(), df["trade_date"].max()
    # 统一成 %Y%m%d 再比。2026-09-05 第二次踩同一类坑（首次是 '2026-07-02'
    # vs '20260702'）：trade_date 是 Timestamp，str() 得到 '2024-08-14 00:00:00'，
    # 与 '20240814' 逐字符比到第 5 位就 '-' < '0'，比较静默全假。
    fmt = [pd.Timestamp(d).strftime("%Y%m%d") for d in all_dates]
    all_dates = [d for d, s in zip(all_dates, fmt) if lo <= s <= hi]
    if not all_dates:
        raise RuntimeError(
            f"扫描区间为空：picks 覆盖 {lo}~{hi}，面板日期全部落在此区间外。"
            "日期格式不一致是这类 bug 的头号成因，先核对类型再往下跑。")
    picked = set(df["trade_date"].unique())
    off = sorted({pd.Timestamp(d).strftime("%Y%m%d") for d in all_dates} - picked)
    riskoff = pd.DataFrame([{"trade_date": d, "severity": "unknown"} for d in off])
    print(f"读 {out_csv.name}：{len(df)} 行 / {df['trade_date'].nunique()} 个推荐日"
          f"（{lo} ~ {hi}）")
    print(f"扫描 {len(all_dates)} 天 → 反推风控停手 {len(off)} 天"
          f"（档位未知，gate 检验只按日期匹配）\n")
    return evaluate(df, riskoff, len(all_dates))


def main() -> int:
    global CARRY_BONUS, DUMP_TOP_N, FORCE_NO_GATE
    ap = argparse.ArgumentParser(description="历史推荐重放")
    ap.add_argument("--verify", action="store_true", help="只做一致性验证")
    ap.add_argument("--days", type=int, default=None, help="重放最近 N 个交易日")
    ap.add_argument("--start", default=DEFAULT_START, help=f"起始日 YYYYMMDD（默认 {DEFAULT_START}）")
    ap.add_argument("--no-eval", action="store_true", help="只重放不回测")
    # 2026-09-05：重放要 14 分钟、评估只要 1 分钟。此前评估段一个 KeyError
    # 就让整轮重放白跑 —— 拆开后，评估段崩了不必重跑重放段。
    ap.add_argument("--eval-only", action="store_true",
                    help="不重放，直接用已有的 picks CSV 重跑评估")
    # 每多一个候选档位就要多跑 14 分钟；dump 前 N 名后可离线扫描全部档位
    ap.add_argument("--dump-top", type=int, default=0, metavar="N",
                    help="旁路 dump 每天前 N 名及排序分到 rec_backfill_topN.csv")
    ap.add_argument("--carry-bonus", type=float, default=None, metavar="X",
                    help="滞回：给昨日持仓的 score_v3 加 X，压低换手。"
                         "不传 = 采用生产链实际配置（默认 δ=0.03）；"
                         "传 0 = 显式关闭，用于对照")
    ap.add_argument("--force-no-gate", action="store_true",
                    help="审计专用：绕过 soft risk-off 强制出 Top10，"
                         "用于测量危机日被闸门挡掉的机会成本")
    ap.add_argument("--out", default=None, metavar="PATH",
                    help="输出到别处，避免小规模冒烟测试覆盖主产出 "
                         "（2026-09-05 教训：3 天测试覆盖了 476 天主文件）")
    a = ap.parse_args()
    out_csv = Path(a.out) if a.out else OUT_CSV

    if a.verify:
        return verify()
    if a.eval_only:
        return eval_only(a.days, a.start, out_csv)
    if a.dump_top:
        DUMP_TOP_N = a.dump_top
    if a.carry_bonus is None:
        CARRY_BONUS = _production_carry_bonus()
        print(f"滞回：未指定 → 采用生产链配置 δ={CARRY_BONUS}"
              f"{'（生产已关闭）' if CARRY_BONUS == 0 else '（与实盘同链）'}\n")
    else:
        CARRY_BONUS = float(a.carry_bonus)
        print(f"滞回：显式指定 δ={CARRY_BONUS}"
              f"{'（关闭，仅用于对照）' if CARRY_BONUS == 0 else '（覆盖生产配置）'}\n")
    if a.force_no_gate:
        FORCE_NO_GATE = True
        print("⚠️  --force-no-gate 已开启：绕过风控闸门强制出票（审计专用，勿用于生产）\n")
    return backfill(a.days, a.start, out_csv, eval_after=not a.no_eval)


if __name__ == "__main__":
    sys.exit(main())
