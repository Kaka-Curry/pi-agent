# -*- coding: utf-8 -*-
"""ML 融合权重扫描 —— **大样本版**（2026-09-13）。

背景 / 为什么需要这个脚本
------------------------
`ml_weight_scan.py`（2026-09-06）只跑出 **40 天**（2026-06-12 ~ 2026-08-28），
因为它的 `score_v3` 来自 **每日归档** `output/_archive/dated/*/scores_all_*.csv`，
而归档只累积了约 40 天。40 天且全在 2026（单一市场状态）→ 无法分辨
「某权重真的更优」与「对单一窗口的过拟合」。这是该项目反复踩过的坑
（MEMORY 铁律 2：小样本结论被大样本推翻是常态）。

本脚本换掉两个数据源，把样本从 40 天扩到 ~440 天：
  ① `score_v3` ← **500 天重放的取证 dump**
     `data/rec_backfill_topN.csv`
     产出命令：`backfill_recommendations.py --days 500 --dump-top 250 --no-eval`
     （`_maybe_dump` 按 score_v3 取前 N 名；N=250 > 池容量 ~193，故等于全池）
  ② `ml_pred` ← **严格 walk-forward OOS 预测**
     `output/models/ml_rank_oos_predictions.csv`（567 天 / 193 只，2024-02-06 ~ 2026-06-16）
     由 `feedback/train_ml_rank_model.py` 产出（756/63/5 滚动窗，9 折），**无前视**。
     此处**不能**用生产模型 `ml_rank_latest.joblib` —— 它是 2026-09-04 训练的，
     拿去给 2024 年打分就是前视（`backfill_recommendations.py` 开头的注释已经写明这点）。

★ 本脚本回答什么问题 —— 以及**不**回答什么
------------------------------------------
**代码级事实（2026-09-13 核实）**：生产选股链**不使用 ML**。
  · `signal_demo.py`            → 引用 `ml_rank/final_score/adjusted_score` **0 次**
  · `live_primary_picks.py`     → **0 次**（选股排序列是 `rank_today_v3`，纯 v3）
  · `v3_action_guide.py`        → **0 次**
  · `generate_position_action_plan.py` → **0 次**
  · `monday_e_plan.py`          → 3 次，全部是**把 ml_rank/final_score 写进报告文本**给人看
  · `ml_daily_score.py`         → 在 signal_demo **之后**把 ML 列附着到 CSV；
                                  其 step 8 重写 top10 CSV 时**只加列、不改成员**
所以：**ML 权重 0 vs 0.35 在生产链上产出完全相同的名单。** 「现网 ML 拖累 2026」
这个推断不成立 —— 它根本没进选股回路。

→ 因此本脚本扫的是**反事实**（counterfactual）问题：
   **「若把 ML 接进选股链，w 取多少才最优？」**
   这是决策「要不要接 / 接多少」的前置证据，不是对现状的审计。

口径（与 `ml_weight_scan.py` 完全一致，便于互参）
-----------------------------------------------
    score(w) = (1-w) × v3_rank + w × ml_rank      # w=0.35 即主链声明的现状
每日取 Top10，超额 = Top10 `fwd_5d` 均值 − 当日池内等权均值。
判据（与留一法闸门一致）：**量级 + 配对 t + 留一最差，三者同时看**，另按年分解。

⚠️ 已知局限（写进结论，不要粉饰）
  · `fwd_5d` 来自精选池回溯 → **绝对收益含幸存者偏差**，只有池内超额可读。
  · ML 模型与 `ml_weight_scan.py` 不完全相同（那份逐日重训，本份 9 折滚动）。
    为此脚本内置 **40 天窗口交叉核对**（`--crosscheck`），用同一 ML 复现旧结论，
    若方向一致 → 说明模型差异不改变结论；若相反 → 必须如实报告。
  · 本扫描只做「Top10 等权」一种组合口径，不涉及仓位/风控闸门。

用法
----
    ./.venv/bin/python ml_weight_scan_full.py                 # 全样本扫描
    ./.venv/bin/python ml_weight_scan_full.py --crosscheck    # 附 40 天窗口交叉核对
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent

REC_DUMP = ROOT / "data" / "rec_backfill_topN.csv"
OOS_CSV = ROOT / "output" / "models" / "ml_rank_oos_predictions.csv"
OUT_CSV = ROOT / "output" / "ml_weight_scan_full.csv"
OUT_BYYEAR = ROOT / "output" / "ml_weight_scan_full_by_year.csv"
DAILY_CSV = ROOT / "output" / "ml_weight_scan_full_daily.csv"

TOP_N = 10
CURRENT_W = 0.35              # 主链声明的权重（scoring_config.ML_MODEL_GAMMA）
WEIGHTS = [0.0, 0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40, 0.50, 0.60, 0.70, 1.00]

# 旧扫描（ml_weight_scan.py）的 40 天窗口，用于交叉核对
LEGACY_WINDOW = ("20260612", "20260828")


# 统计工具与 ml_weight_scan.py **共用同一实现**（铁律：同一条链只能有一处实现）
from ml_weight_scan import _pair_stats  # noqa: E402


# ── 数据装配 ──────────────────────────────────────────────────

def load_merged(verbose: bool = True) -> pd.DataFrame:
    """重放 dump(score_v3) ⨝ OOS 预测(ml_pred, fwd_5d)，按 (日期, 代码) 内连接。"""
    if not REC_DUMP.is_file():
        raise SystemExit(
            f"❌ 缺 {REC_DUMP}\n"
            f"   先跑：./.venv/bin/python backfill_recommendations.py "
            f"--days 500 --dump-top 250 --no-eval"
        )
    if not OOS_CSV.is_file():
        raise SystemExit(f"❌ 缺 {OOS_CSV}（walk-forward OOS 预测）")

    d = pd.read_csv(REC_DUMP, dtype={"ts_code": str, "trade_date": str})
    need_d = {"trade_date", "ts_code", "score_v3"}
    if not need_d.issubset(d.columns):
        raise SystemExit(f"❌ dump 缺列 {need_d - set(d.columns)}，实际 {list(d.columns)}")
    # 额外带上稳健性检查要用的列（存在才带，缺了就由 robustness() 报出来）
    extra_d = [c for c in ("score_eligible_new", "rank_today_v3") if c in d.columns]
    d = d[["trade_date", "ts_code", "score_v3", *extra_d]].dropna(subset=["score_v3"])

    o = pd.read_csv(OOS_CSV, dtype={"ts_code": str})
    need_o = {"trade_date", "ts_code", "score_ml", "fwd_5d"}
    if not need_o.issubset(o.columns):
        raise SystemExit(f"❌ OOS 缺列 {need_o - set(o.columns)}，实际 {list(o.columns)}")
    o = o[["trade_date", "ts_code", "score_ml", "fwd_5d"]].rename(
        columns={"score_ml": "ml_pred"})
    o["trade_date"] = pd.to_datetime(o["trade_date"]).dt.strftime("%Y%m%d")

    m = d.merge(o, on=["trade_date", "ts_code"], how="inner")
    if m.empty:
        raise SystemExit("❌ dump 与 OOS 无交集（日期格式或池不一致）")

    # 截面排名 —— 必须在**同一天内**排（沿时间轴运算的错误是本项目第一号坑）
    m["v3_rank"] = m.groupby("trade_date")["score_v3"].rank(pct=True)
    m["ml_rank"] = m.groupby("trade_date")["ml_pred"].rank(pct=True)
    # 池容量警戒：样本不足的日期会在 _per_day_excess 里被跳过，但要留痕
    sz = m.groupby("trade_date").size()
    if verbose:
        print(f"  重放 dump  {len(d):>7} 行 / {d['trade_date'].nunique():>3} 天")
        print(f"  OOS 预测   {len(o):>7} 行 / {o['trade_date'].nunique():>3} 天")
        print(f"  交集       {len(m):>7} 行 / {m['trade_date'].nunique():>3} 天  "
              f"({m['trade_date'].min()} ~ {m['trade_date'].max()})")
        print(f"  池容量     min {sz.min()} / 中位 {int(sz.median())} / max {sz.max()}"
              f"   （<{TOP_N} 的日期 {int((sz < TOP_N).sum())} 天）")
        print(f"  池内重叠   {m['ts_code'].nunique()} 只")
    return m


def _per_day_excess(daily: pd.DataFrame, weights: list[float]) -> dict[float, dict]:
    """每 (日, w) → Top10 超额（相对当日池内等权）。与 ml_weight_scan 同口径。"""
    per_day = {w: {} for w in weights}
    for d, g in daily.groupby("trade_date"):
        g = g.dropna(subset=["ml_rank", "v3_rank", "fwd_5d"])
        if len(g) < TOP_N:
            continue
        base = float(g["fwd_5d"].mean())
        for w in weights:
            sc = (1.0 - w) * g["v3_rank"] + w * g["ml_rank"]
            top = g.assign(_s=sc).nlargest(TOP_N, "_s")
            per_day[w][d] = float(top["fwd_5d"].mean()) - base
    return per_day


def _rows(per_day: dict, weights: list[float], current_w: float) -> pd.DataFrame:
    rows = []
    baseline = pd.Series(per_day[current_w])
    for w in weights:
        s = pd.Series(per_day[w])
        st = _pair_stats(s.to_numpy())
        common = s.index.intersection(baseline.index)
        if w == current_w:
            dst = {"n": len(common), "mean_bp": 0.0, "t": np.nan, "loo_worst_bp": 0.0}
        else:
            dst = _pair_stats((s[common] - baseline[common]).to_numpy())
        rows.append({
            "w": w,
            "n_days": st["n"],
            "excess_bp": st["mean_bp"],
            "t_vs_pool": st["t"],
            "loo_worst_bp": st["loo_worst_bp"],
            "win_rate": float((s > 0).mean()),
            "delta_vs_035_bp": dst["mean_bp"],
            "delta_t": dst["t"],
            "delta_loo_worst_bp": dst["loo_worst_bp"],
        })
    return pd.DataFrame(rows)


def _verdict(res: pd.DataFrame, current_w: float, label: str) -> None:
    cur = res[res.w == current_w]
    if cur.empty:
        print(f"\n⚠️ {label}：样本中无 w={current_w} 行（权重列表配置错误？）")
        return
    cur = cur.iloc[0]
    print(f"\n── {label} 判定 ──")
    print(f"  现状 w={current_w}: 超额 {cur.excess_bp:+.1f} bp/期  "
          f"t={cur.t_vs_pool:+.2f}  留一最差 {cur.loo_worst_bp:+.1f} bp  "
          f"胜率 {cur.win_rate:.1%}  (n={int(cur.n_days)} 天)")

    # 与 ml_weight_scan.py 相同的三道闸：Δ>0 且 留一最差>0 且 |t|≥1.96
    cands = res[(res.w != current_w)
                & (res.delta_vs_035_bp > 0)
                & (res.delta_loo_worst_bp > 0)
                & (res.delta_t.notna())]
    if cands.empty:
        print(f"  ✅ 无任何权重在「留一最差 > 0」下优于 w={current_w} → 维持现状")
    else:
        best = cands.sort_values("delta_vs_035_bp", ascending=False).iloc[0]
        strong = cands[cands.delta_t.abs() >= 1.96]
        tag = "🟢 且统计显著" if not strong.empty else "🟡 但 Δt 未过 1.96"
        print(f"  {tag}：w={best.w}  Δ={best.delta_vs_035_bp:+.1f} bp/期"
              f"（Δt={best.delta_t:+.2f}），Δ留一最差 {best.delta_loo_worst_bp:+.1f} bp")

    seq = res.sort_values("w")
    diffs = np.diff(seq.excess_bp.to_numpy())
    mono = bool((diffs > 0).all() or (diffs < 0).all())
    print(f"  单调性：{'单调（方向可信）' if mono else '非单调（警惕噪声）'}")
    print("  超额随 w：" + " → ".join(f"{w:g}:{v:+.0f}" for w, v in zip(seq.w, seq.excess_bp)))


def scan(m: pd.DataFrame, weights: list[float], current_w: float) -> pd.DataFrame:
    print("\n" + "=" * 72)
    print("Step 2 · 全样本权重扫描  score(w) = (1-w)×v3_rank + w×ml_rank")
    print("=" * 72)
    dates = sorted(m["trade_date"].unique())
    print(f"  样本 {len(dates)} 天（{dates[0]} ~ {dates[-1]}）\n")
    per_day = _per_day_excess(m, weights)
    res = _rows(per_day, weights, current_w)
    show = res.copy()
    show["标记"] = ["← 现状" if w == current_w else "" for w in show.w]
    print(show.round(2).to_string(index=False))
    res.to_csv(OUT_CSV, index=False, encoding="utf-8-sig")
    print(f"\n  已保存 {OUT_CSV}")
    _verdict(res, current_w, "全样本")

    # 逐年分解（硬纪律：不看单一窗口，要看逐年是否一致）
    print("\n" + "=" * 72)
    print("Step 3 · 逐年分解（判 alpha 是稳定还是只在某一年）")
    print("=" * 72)
    m2 = m.copy()
    m2["year"] = m2["trade_date"].str[:4]
    chunks = []
    for yr, sl in m2.groupby("year"):
        n_d = sl["trade_date"].nunique()
        print(f"\n── {yr}  {n_d} 天 ──")
        if n_d < TOP_N:
            print(f"   跳过（n={n_d} < {TOP_N}）")
            continue
        r = _rows(_per_day_excess(sl, weights), weights, current_w)
        r.insert(0, "year", yr)
        print(r.round(2).to_string(index=False))
        chunks.append(r)
    if chunks:
        byyear = pd.concat(chunks, ignore_index=True)
        byyear.to_csv(OUT_BYYEAR, index=False, encoding="utf-8-sig")
        print(f"\n  已保存 {OUT_BYYEAR}")
        # 逐年一致性 = 该权重在每一年 Δ 都 > 0
        piv = byyear.pivot_table(index="w", columns="year", values="delta_vs_035_bp")
        if CURRENT_W in piv.index:
            piv = piv.drop(index=CURRENT_W)
        consistent = piv[(piv > 0).all(axis=1)]
        if consistent.empty:
            print("\n  ✅ 没有任何权重能做到「逐年 Δ 全为正」→ 无稳健更优解")
        else:
            print(f"\n  🟡 逐年 Δ 全为正的权重：{sorted(consistent.index.tolist())}")
            print(consistent.round(1).to_string())
    return res


def crosscheck(m: pd.DataFrame, weights: list[float], current_w: float) -> None:
    """与旧 ml_weight_scan.py 做**方向性**交叉核对。

    为什么不是同窗口对比：旧扫描的窗口是 2026-06-12~08-28，而本样本受
    walk-forward OOS 预测的截止（2026-06-16）限制，窗口内只剩 3 天，
    做不了同窗对比。退而取**方向一致性**：两边都看「w=0.35 相对 w=0
    是更好还是更差」，若方向一致，说明 ML 模型口径差异（逐日重训 vs 9 折滚动）
    不改变结论。

    ⚠️ 只比**方向**，不比**绝对水平** —— 两者的池/选票口径不同，
    绝对 bp 不可直接相减。
    """
    print("\n" + "=" * 72)
    print("Step 4 · 与旧 ml_weight_scan.py 的方向性交叉核对")
    print("=" * 72)
    sl = m[m["trade_date"] >= "2026"]
    n_d = sl["trade_date"].nunique()
    if n_d < TOP_N:
        print(f"  ⚠️ 2026 子样本仅 {n_d} 天，无法核对")
        return
    print(f"  2026 子样本 {n_d} 天（旧扫描窗口 {LEGACY_WINDOW[0]}~{LEGACY_WINDOW[1]}"
          f" 落在 walk-forward OOS 截止 {m['trade_date'].max()} 之后，"
          f"同窗只剩 3 天 → 改为方向比对）\n")
    res = _rows(_per_day_excess(sl, [0.0, current_w]), [0.0, current_w], current_w)
    print(res.round(2).to_string(index=False))
    mine = res[res.w == 0.0].iloc[0]
    my_dir = "0.35 更好" if mine.delta_vs_035_bp < 0 else "0.35 更差"
    print(f"\n  本扫描（9 折滚动 OOS 模型）：w=0 → {mine.excess_bp:+.1f} bp，"
          f"相对 w=0.35 差 {mine.delta_vs_035_bp:+.1f} bp  ⇒ {my_dir}")

    old = ROOT / "output" / "ml_weight_scan.csv"
    if old.is_file():
        o = pd.read_csv(old)
        r0 = o[o.w == 0.0]
        r35 = o[o.w == current_w]
        if not r0.empty and not r35.empty:
            d_old = float(r0.excess_bp.iloc[0] - r35.excess_bp.iloc[0])
            old_dir = "0.35 更好" if d_old < 0 else "0.35 更差"
            print(f"  旧扫描（逐日重训模型，40 天 2026）：w=0 → {r0.excess_bp.iloc[0]:+.1f} bp，"
                  f"相对 w=0.35 差 {d_old:+.1f} bp  ⇒ {old_dir}")
            verdict = "✅ 方向一致" if old_dir == my_dir else "❌ 方向相反"
            print(f"\n  {verdict} —— "
                  f"{'模型口径差异不改变结论。' if old_dir == my_dir else '必须查清差异来源后再下结论。'}")
    print("\n  ⚠️ 绝对 bp 不可跨表比较：本扫描 = 纯 score_v3 前 10；"
          "生产 8c = 软风控 + 配额 + fund_v3 过滤后的 Top10。")


def robustness(m: pd.DataFrame, weights: list[float], current_w: float) -> None:
    """稳健性：① 可交易性过滤是否已在 dump 内生效；② 生产式选票对 w 是否不敏感。"""
    print("\n" + "=" * 72)
    print("Step 5 · 稳健性检查")
    print("=" * 72)

    n_bad = int((~m["score_eligible_new"].astype(bool)).sum()) if "score_eligible_new" in m else -1
    if n_bad < 0:
        print("  ⚠️ dump 无 score_eligible_new 列，跳过可交易性检查")
    elif n_bad == 0:
        print("  ✅ dump 内全部为 score_eligible_new=True → 可交易性过滤已在 dump 内生效，"
              "无需额外筛池")
    else:
        print(f"  ⚠️ dump 内含 {n_bad} 行 score_eligible_new=False（占 {n_bad/len(m):.1%}）"
              f" → 池基准偏松，结论需加注")

    # ⚠️ 2026-09-13 口径修正（本条纠正了 2026-09-13 早先一版的说法）：
    # dump 里的 rank_today_v3 是**全池（约193）按 score_v3 降序**的展示排名，
    # **不是实盘选票依据**。实盘（signal_demo → select_live_execution_topn）先经
    #   resolve_rank_eligible_col → score_eligible_rank（= CTA 进榜池，
    #   要求 CTA Sharpe ≥ CTA_SHARPE_MIN_FOR_RANK = 0.7，scoring_config.py:393）
    # 过滤（193 只里仅 61 只过闸），再经 apply_cont_quota_ranks 重排后取前 10。
    # 实测 2026-09-11：dump 的 rank_today_v3 前 10 与真实发出榜**仅 2/10 重合**。
    # ⇒ 下面这段只能证明「同一份固定名单对不同 w 不敏感」，
    #    **不能**当作「生产链选票不消费 ML」的经验证据；
    #    那条结论由代码级引用计数支撑（signal_demo / live_primary_picks
    #    对 ml_rank / final_score 引用 0 次），且 8c 重放选票与实盘归档 10/10 一致。
    if "rank_today_v3" in m.columns:
        print("\n  ⚠️ dump.rank_today_v3 = 全池展示排名 ≠ 实盘选票依据"
              "（9/11 与真实发出榜仅 2/10 重合；实盘另有 CTA Sharpe≥0.7 进榜门槛）。"
              "以下仅说明「固定名单对 w 不敏感」：")
        per_day = {w: {} for w in weights}
        for d, g in m.groupby("trade_date"):
            g = g.dropna(subset=["fwd_5d"])
            sel = g[g["rank_today_v3"] <= TOP_N]
            if len(sel) == 0 or len(g) < TOP_N:
                continue
            exc = float(sel["fwd_5d"].mean()) - float(g["fwd_5d"].mean())
            for w in weights:
                per_day[w][d] = exc
        res = _rows(per_day, weights, current_w)
        print(res[["w", "n_days", "excess_bp", "t_vs_pool", "delta_vs_035_bp"]]
              .round(2).to_string(index=False))
        spread = float(res["excess_bp"].max() - res["excess_bp"].min())
        if spread < 1e-6:
            print("  ✅ 固定名单对不同 w 给出同一超额（**不构成**生产链证据，理由见上方警告）。")
        else:
            print(f"  ⚠️ w 间存在差异 {spread:.1f} bp —— 与「固定列与 w 无关」的预期不符，须查清。")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--crosscheck", action="store_true",
                    help="附与旧扫描的方向性交叉核对")
    a = ap.parse_args()

    print("=" * 72)
    print("ML 融合权重扫描 · 大样本版")
    print("=" * 72)
    print("⚠️ 反事实口径：生产选股链**不消费 ML**（signal_demo / live_primary_picks")
    print("   对 ml_rank/final_score 引用 0 次）→ 本扫描回答「若接进链该取多少 w」。")
    m = load_merged()
    if m["trade_date"].nunique() < 60:
        print("\n⚠️ 样本不足 60 天，结论仅作方向参考，不得据此调权重（铁律 2）。")
    df_daily = m[["trade_date", "ts_code", "v3_rank", "ml_rank", "fwd_5d"]].copy()
    df_daily.to_csv(DAILY_CSV, index=False, encoding="utf-8-sig")
    print(f"\n  逐票明细已存 {DAILY_CSV}（供离线复算）")
    scan(m, WEIGHTS, CURRENT_W)
    robustness(m, WEIGHTS, CURRENT_W)
    if a.crosscheck:
        crosscheck(m, WEIGHTS, CURRENT_W)
    print("\n" + "=" * 72)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
