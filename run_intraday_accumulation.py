#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_intraday_accumulation.py — 启动前的日内指纹（audit-only）
==========================================================
回答 Kaka 的问题：「主升浪启动前，资金到底在做什么？能否用同样形态捕捉下一只？」
这次是**分钟粒度**，不是日频截面。

为什么走分钟级：日频路径已被两轮独立证伪
  - 09-15 全A 375万行：吸筹不体现为大单净流入 / "死水横盘"反向 / 形态×触发器互斥
  - 09-27 因子发现两条：日频截面最强候选 = 风格代理，剥掉后无独立 alpha
⇒ 若吸筹过程存在，它更可能藏在日内「资金何时介入、以什么节奏介入」里。

方法（每一步都对应本项目踩过的坑）：
  ① 事件研究：`首启`（60日内首次涨停 & pos250<0.5）的前 20 日日内指纹
     vs **同域同条件未涨停**的对照（同交易日配对，剥掉当日大盘 beta）
  ② 显著性用 **Fama-MacBeth**（先按交易日取截面均值，再对日度序列做 t）——
     同日数百个事件高度相关，pooled t 会虚高 3~5 倍
  ③ 可执行口径：T-1 收盘出信号 → **T 日开盘买**（前窗止于 T-1，故开盘前全部可得）
     → T+k 收盘卖，扣双边 0.2%，**剔除一字板**（开盘即 +9.5% 以上的买不进）
  ④ 主指标是**绝对收益**，不是超额；同时给域内等权基准（"什么都不选"的期望）
  ⑤ 必须分月：单一 regime 撑起来的结论不算
  ⑥ `up_dn_vol` 是涨幅马甲，只作对照，不作为独立信号

⚠️ 域的可外推性：`dyn_min15` 的域 = Tier A∪B「低位滞涨候选池」，不是全市场。
   故所有结论只是【域内条件结论】。

用法：
  ./.venv/bin/python run_intraday_accumulation.py            # 全流程
  ./.venv/bin/python run_intraday_accumulation.py --window 10 --top-n 10
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pkg.minute import fingerprint as F  # noqa: E402
from pkg.minute import reader as R  # noqa: E402

OUT_LAB = ROOT / "output" / "minute_lab"
OUT_RES = ROOT / "output" / "research"

START = "20260320"     # 域覆盖 >=300 只/日 的起点
END = "20260924"
COST_ROUND_TRIP = 0.002      # 双边 0.2%
LIMIT_UP = 9.5               # 视为涨停的 pct_chg 阈值
MAX_POS250 = 0.50            # 事件需处于低位


# ================================================================ 数据
def load_daily() -> pd.DataFrame:
    """日线面板 + 无前视派生量。价格一律用后复权（close × adj_factor）。"""
    p = ROOT / "data" / "all_a" / "panel_all_a.parquet"
    d = pd.read_parquet(p, columns=["ts_code", "trade_date", "open", "close",
                                    "high", "low", "adj_factor", "pct_chg",
                                    "vol", "amount"])
    d = d[d["trade_date"] >= START].copy()
    d["trade_date"] = d["trade_date"].astype(str)
    d = d.sort_values(["ts_code", "trade_date"])
    g = d.groupby("ts_code", sort=False)

    # 后复权价：用于 pos250（跨 250 日窗口，用未复权会被除权打断）
    d["adj_close"] = d["close"] * d["adj_factor"]
    d["adj_open"] = d["open"] * d["adj_factor"]

    d["is_lu"] = (d["pct_chg"] >= LIMIT_UP).astype(int)
    # 60 日内是否已有涨停：先 shift(1) 再滚动 ⇒ 只看过去，无前视
    d["lu_prev60"] = g["is_lu"].transform(
        lambda s: s.shift(1).rolling(60, min_periods=1).max())
    mn = g["adj_close"].transform(lambda s: s.rolling(250, min_periods=60).min())
    mx = g["adj_close"].transform(lambda s: s.rolling(250, min_periods=60).max())
    d["pos250"] = (d["adj_close"] - mn) / (mx - mn + 1e-9)
    # ⚠️ pos250 含【当日收盘】，而本研究的可交易动作是「T 日开盘买」，
    #    故选池必须用 T-1 的状态，否则用 T 日收盘的信息去决策 = 前视。
    d["pos250_prev"] = g["pos250"].shift(1)
    # 20 日动量（截至 T-1）：用于增量检验——日内指纹不能只是它的马甲
    d["ret20_prev"] = g["adj_close"].shift(1) / g["adj_close"].shift(21) - 1.0
    # T 日开盘跳空（后复权，避免除权日误判）——用于剔除买不进的一字板
    d["gap_open"] = d["adj_open"] / g["adj_close"].shift(1) - 1.0
    return d


def build_forward(d: pd.DataFrame, ks=(1, 3, 5, 10)) -> pd.DataFrame:
    """T 日开盘买 → T+k 收盘卖 的收益（后复权）。"""
    g = d.groupby("ts_code", sort=False)
    for k in ks:
        d[f"fwd_open_to_close{k}"] = g["adj_close"].shift(-k) / d["adj_open"] - 1.0
    d["day_open_to_close"] = d["adj_close"] / d["adj_open"] - 1.0
    return d


# ================================================================ 统计工具
def fm_t(diffs: pd.Series) -> dict:
    """
    Fama-MacBeth：输入已是【按交易日聚合后的日度序列】。
    t = mean / (std / sqrt(n_days))
    """
    x = diffs.dropna().to_numpy(dtype=float)
    n = len(x)
    if n < 5:
        return {"n_days": n, "mean": None, "t": None}
    sd = x.std(ddof=1)
    t = float(x.mean() / (sd / np.sqrt(n))) if sd > 1e-12 else None
    return {"n_days": n, "mean": round(float(x.mean()), 5),
            "median": round(float(np.median(x)), 5),
            "t": round(t, 2) if t is not None else None,
            "t_stat": round(t, 2) if t is not None else None,
            "p_approx": None if t is None else (
                "<0.001" if abs(t) > 3.3 else
                ">=0.05" if abs(t) < 1.96 else "<0.05")}


def by_year_month(series_by_date: pd.Series) -> dict:
    s = series_by_date.dropna()
    if s.empty:
        return {}
    ym = pd.Series(s.index.astype(str).str[:6], index=s.index)
    return {k: round(float(v), 4) for k, v in s.groupby(ym).mean().items()}


# ================================================================ 主流程
def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", type=int, default=20)
    ap.add_argument("--window-alt", type=int, default=10)
    ap.add_argument("--top-n", type=int, default=10)
    ap.add_argument("--hold", type=int, default=5,
                    help="持有交易日数：T 日开盘买 → T+hold 收盘卖")
    ap.add_argument("--perm", type=int, default=200,
                    help="置换检验次数：日内打乱特征后重算 TopN，得经验零分布")
    ap.add_argument("--min-bars", type=int, default=16)
    args = ap.parse_args(argv)
    t0 = time.time()
    OUT_LAB.mkdir(parents=True, exist_ok=True)
    OUT_RES.mkdir(parents=True, exist_ok=True)

    print("=" * 70)
    print("启动前的日内指纹（audit-only）")
    print("=" * 70)

    # ---------------- 1. 分钟指纹
    print("[1/5] 读分钟 bar 并计算日内指纹 ...")
    bars = R.load_bars("dyn", start=START, end=END, min_bars=args.min_bars)
    cov = R.coverage("dyn", min_bars=args.min_bars)
    fp = F.daily_fingerprint(bars)
    print(f"  逐日指纹 {fp.shape}；列 {len(fp.columns)}")
    wins = {}
    for w in (args.window, args.window_alt):
        wins[w] = F.window_features(fp, window=w)
        print(f"  前 {w} 日聚合 -> {wins[w].shape}")

    # ---------------- 2. 日线 + 事件
    print("[2/5] 构造事件与对照 ...")
    d = build_forward(load_daily())

    # 只保留域内 (code, date)
    dom_pairs = set(fp.index)
    dmask = [(a, b) in dom_pairs for a, b in zip(d["trade_date"], d["ts_code"])]
    d = d[dmask].copy()
    print(f"  域内日线行 {len(d):,} | {d['ts_code'].nunique()} 只 | "
          f"{d['trade_date'].nunique()} 日")

    # 同条件池：**用 T-1 的状态**（60日内无涨停 & 低位），保证与「T 日开盘买」一致
    cond = (d["lu_prev60"] == 0) & (d["pos250_prev"] < MAX_POS250)
    pool = d[cond].copy()
    ev = pool[pool["is_lu"] == 1]
    pool["is_event"] = pool["is_lu"]
    n_days = pool["trade_date"].nunique()
    print(f"  同条件池 {len(pool):,} 行（{n_days} 日）；"
          f"其中首启事件 {len(ev):,}（基率 {len(ev)/len(pool)*100:.2f}%）")

    # ---------------- 3. 事件研究
    print(f"[3/5] 事件研究：首启前 {args.window} 日日内指纹 vs 同条件对照 ...")
    W = wins[args.window]
    feat_cols = list(W.columns)

    j = pool.set_index(["trade_date", "ts_code"]).join(W, how="inner")
    j = j.reset_index()
    print(f"  可用样本 {len(j):,} 行（事件 {int(j.is_event.sum()):,}）")

    rows = []
    for c in feat_cols:
        sub = j[["trade_date", "is_event", c]].dropna()
        if sub.empty:
            continue
        # 按交易日配对：当日事件组均值 − 当日对照组均值
        g = sub.groupby(["trade_date", "is_event"])[c].mean().unstack()
        if 1 not in g.columns or 0 not in g.columns:
            continue
        diff = (g[1] - g[0]).dropna()
        st = fm_t(diff)
        if st["mean"] is None:
            continue
        # 分月方向一致性
        bm = by_year_month(diff)
        same_sign = sum(1 for v in bm.values()
                        if v != 0 and np.sign(v) == np.sign(st["mean"]))
        ev_mean = float(sub[sub.is_event == 1][c].mean())
        ct_mean = float(sub[sub.is_event == 0][c].mean())
        rows.append({
            "feature": c,
            "event_median": round(float(sub[sub.is_event == 1][c].median()), 5),
            "control_median": round(float(sub[sub.is_event == 0][c].median()), 5),
            "event_mean": round(ev_mean, 5),
            "control_mean": round(ct_mean, 5),
            "paired_diff": st["mean"],
            "t_fm": st["t_stat"],
            "n_days": st["n_days"],
            "months": bm,
            "months_same_sign": f"{same_sign}/{len(bm)}",
            "sign_p": st["p_approx"],
        })
    ev_tab = pd.DataFrame(rows).sort_values("t_fm", key=lambda s: -s.abs())
    ev_tab.to_csv(OUT_LAB / f"event_study_w{args.window}.csv", index=False)
    print(f"  区分度最高的 8 个（按 |FM t|）:")
    print(ev_tab.head(8)[["feature", "event_median", "control_median",
                          "paired_diff", "t_fm", "months_same_sign"]]
          .to_string(index=False))

    # ---------------- 4. 可执行性
    hcol = f"fwd_open_to_close{args.hold}"
    print(f"[4/5] 可执行性：每日按指纹排序取 Top{args.top_n}，"
          f"T 日开盘买 → T+{args.hold} 收盘卖（扣 {COST_ROUND_TRIP*100:.1f}%、"
          f"剔除开盘跳空 >= {LIMIT_UP}% 的近似一字板）...")
    trade = j[~(j["gap_open"] >= LIMIT_UP / 100.0)].copy()
    trade = trade.dropna(subset=[hcol])
    print(f"  可交易样本 {len(trade):,}")

    # 域内等权基准（同日同池，什么都不选）
    base = trade.groupby("trade_date")[hcol].mean()

    def arm(feature: str, ascending: bool = False) -> dict:
        s = trade.dropna(subset=[feature])
        if s.empty:
            return {}
        pick = (s.sort_values(["trade_date", feature], ascending=[True, ascending])
                 .groupby("trade_date").head(args.top_n))
        r = pick.groupby("trade_date")[hcol].mean() - COST_ROUND_TRIP
        r = r.dropna()
        st = fm_t(r)
        alpha = (r - base.reindex(r.index)).dropna()
        sa = fm_t(alpha)
        return {
            "feature": feature,
            "abs_mean": st.get("mean"), "abs_t": st.get("t_stat"),
            "abs_win": round(float((r > 0).mean()), 3) if len(r) else None,
            "alpha_mean": sa.get("mean"), "alpha_t": sa.get("t_stat"),
            "n_days": st.get("n_days"),
            "months": by_year_month(r),
            "alpha_months": by_year_month(alpha),
        }

    # ⚠️ 必须【两个方向都测】。特征的符号本身没有先验意义，只测单方向等于
    #    事后挑方向。更关键的是：若两个方向的 Top-N 都跑输同日域内等权，
    #    那不是「方向性 alpha」，而是「**极端即差**」——
    #    该特征只能用作减法过滤器，绝不能当买入信号。
    #    （2026-09-27 实测：三个残差化后仍显著的特征，两个方向都跑输。）
    res, res_asc = [], []
    for c in feat_cols:
        d1 = arm(c, ascending=False)
        if d1:
            res.append(d1)
        d2 = arm(c, ascending=True)
        if d2:
            res_asc.append(d2)
    exe = pd.DataFrame(res).sort_values("abs_t", key=lambda s: -s.abs())
    exe_asc = pd.DataFrame(res_asc).sort_values("abs_t", key=lambda s: -s.abs())

    # 方向判定：一侧显著为正、另一侧不为正 -> 方向性；两侧皆负 -> 极端即差
    amap = {r["feature"]: r for r in exe_asc.to_dict("records")}
    dmap = {r["feature"]: r for r in exe.to_dict("records")}
    verdicts = []
    for f in dmap:
        a_d, a_a = dmap[f]["alpha_mean"], (amap.get(f) or {}).get("alpha_mean")
        t_d, t_a = dmap[f]["alpha_t"], (amap.get(f) or {}).get("alpha_t")
        if a_d is None or a_a is None:
            v = "unknown"
        elif a_d > 0 and a_a <= 0 and (t_d or 0) > 1.96:
            v = "directional_desc"
        elif a_a > 0 and a_d <= 0 and (t_a or 0) > 1.96:
            v = "directional_asc"
        elif a_d < 0 and a_a < 0:
            v = "both_extremes_bad"      # 只能做过滤器
        else:
            v = "no_edge"
        verdicts.append({"feature": f, "alpha_desc": a_d, "t_desc": t_d,
                         "alpha_asc": a_a, "t_asc": t_a, "verdict": v})
    vtab = pd.DataFrame(verdicts)
    vtab.to_csv(OUT_LAB / f"direction_verdict_w{args.window}_h{args.hold}.csv",
                index=False)
    print("  方向判定（两个方向都测）:")
    print(vtab.sort_values("verdict").to_string(index=False))
    print(f"  方向性特征 {int((vtab.verdict.str.startswith('directional')).sum())} 个 | "
          f"极端即差（仅可作过滤器）"
          f"{int((vtab.verdict == 'both_extremes_bad').sum())} 个 | "
          f"无 edge {int((vtab.verdict == 'no_edge').sum())} 个")

    # ---- 4b 置换检验（处理多重比较：21 个特征里挑最佳，本身就会挑到运气）
    # 零假设 = 「该特征的排序不含信息」⇒ 日内打乱特征后重算 TopN 组合，
    # 得到 alpha_mean 的经验零分布。注意打乱必须【日内】进行：
    # 跨日打乱会把市场整体涨跌掺进来，零分布就错了。
    print(f"[4b] 置换检验（日内打乱 × {args.perm} 次，仅对 |alpha t| 前 6 个特征）...")
    top_feats = exe.reindex(exe["alpha_t"].abs().sort_values(
        ascending=False).index).head(6)["feature"].tolist()
    trade_idx = trade.reset_index(drop=True)
    perm_rows = []
    for f in top_feats:
        s = trade_idx.dropna(subset=[f, hcol]).copy()
        obs = exe[exe.feature == f].iloc[0]
        obs_alpha = obs["alpha_mean"]
        base_local = s.groupby("trade_date")[hcol].mean()
        rng = np.random.default_rng(20260927)
        null = []
        for _ in range(int(args.perm)):
            sh = s.copy()
            sh[f] = sh.groupby("trade_date")[f].transform(
                lambda v: rng.permutation(v.to_numpy()))
            p = sh.sort_values(["trade_date", f]).groupby("trade_date").head(
                args.top_n)
            a = (p.groupby("trade_date")[hcol].mean()
                 - base_local.reindex(p.groupby("trade_date")[hcol].mean().index))
            null.append(float(a.dropna().mean()))
        null = np.array(null)
        # 双侧经验 p（+1 校正，避免 p=0）
        pemp = float((np.abs(null) >= abs(obs_alpha)).sum() + 1) / (len(null) + 1)
        perm_rows.append({
            "feature": f, "alpha_obs": obs_alpha, "t_obs": obs["alpha_t"],
            "null_mean": round(float(null.mean()), 5),
            "null_sd": round(float(null.std(ddof=1)), 5),
            "perm_p_two_sided": round(pemp, 4),
            "z_vs_null": round(float((obs_alpha - null.mean())
                                     / (null.std(ddof=1) + 1e-12)), 2),
        })
    perm_tab = pd.DataFrame(perm_rows)
    perm_tab.to_csv(OUT_LAB / f"permutation_w{args.window}_h{args.hold}.csv",
                    index=False)
    print(perm_tab.to_string(index=False))
    n_sig = int((exe["alpha_t"].abs() > 1.96).sum())
    print(f"  |alpha t|>1.96 的特征数 = {n_sig} / {len(exe)}"
          f"（纯噪声下期望 {0.05*len(exe):.1f} 个）")

    # ---- 4c 数据源切换对照（切点 2026-07-09，sina -> tx）
    # ⚠️ 这是【日历切点】而非逐行源切分：sina 实际止于 20260708，
    #    而 tx 自 20260624 起已有零星回补（15~157 行/日），20260708 当日
    #    有 873 只股票的 bar 由两源拼成。故切点前的桶里含少量 tx bar。
    #    指纹是日频聚合量，无法按行拆源，只能按日历切，此处显式声明。
    era = {}
    for name, lo, hi in [("sina", "00000000", "20260708"),
                         ("tx", "20260709", "99999999")]:
        m = (trade["trade_date"] >= lo) & (trade["trade_date"] <= hi)
        sub = trade[m]
        if sub.empty:
            continue
        b = sub.groupby("trade_date")[hcol].mean() - COST_ROUND_TRIP
        row = {"n_rows": int(len(sub)), "n_days": int(sub["trade_date"].nunique()),
               "baseline": fm_t(b)}
        for f in top_feats[:3]:
            s = sub.dropna(subset=[f])
            if s.empty:
                continue
            p = (s.sort_values(["trade_date", f]).groupby("trade_date").head(
                args.top_n))
            rr = p.groupby("trade_date")[hcol].mean() - COST_ROUND_TRIP
            al = (rr - b.reindex(rr.index)).dropna()
            row[f] = {"abs": fm_t(rr), "alpha": fm_t(al)}
        era[name] = row
    print(f"[4c] 数据源切换对照：{ {k: v['n_days'] for k, v in era.items()} }")

    # ---- 4d 增量检验（决定性）：这些日内指纹是不是「日频 20 日动量」的马甲？
    # 与因子发现轮同一条纪律：搜到的东西必须先对已知暴露做残差化，
    # 残差里还有效才算增量，否则只是换了个分母的动量。
    print("[4d] 增量检验：对 20 日动量做截面残差化后还剩多少？")
    sig_feats = exe[exe["alpha_t"].abs() > 1.96]["feature"].tolist()
    inc_rows = []
    for f in sig_feats:
        s = trade.dropna(subset=[f, "ret20_prev"]).copy()
        if s.empty:
            continue

        def _resid(g):
            if len(g) < 5:
                return pd.Series(np.nan, index=g.index)
            y = g[f].rank(pct=True)
            x = g["ret20_prev"].rank(pct=True)
            xc = x - x.mean()
            yc = y - y.mean()
            beta = float((xc * yc).sum() / ((xc ** 2).sum() + 1e-12))
            return yc - beta * xc

        try:
            s["_resid"] = s.groupby("trade_date", group_keys=False)[
                [f, "ret20_prev"]].apply(_resid)
        except Exception:                                   # noqa: BLE001
            s["_resid"] = np.nan
        if s["_resid"].notna().sum() < 100:
            continue

        def run_arm(col):
            p = s.dropna(subset=[col]).sort_values(
                ["trade_date", col]).groupby("trade_date").head(args.top_n)
            rr = p.groupby("trade_date")[hcol].mean() - COST_ROUND_TRIP
            al = (rr - base.reindex(rr.index)).dropna()
            return fm_t(al)

        # 逐日秩相关（|corr| 高 ⇒ 基本就是动量马甲）
        cors = []
        for _, g in s.groupby("trade_date"):
            if len(g) >= 10:
                c = g[f].corr(g["ret20_prev"], method="spearman")
                if pd.notna(c):
                    cors.append(abs(float(c)))
        inc_rows.append({
            "feature": f,
            "abs_corr_with_ret20": round(float(np.mean(cors)), 3) if cors else None,
            "alpha_raw": exe[exe.feature == f].iloc[0]["alpha_mean"],
            "t_raw": exe[exe.feature == f].iloc[0]["alpha_t"],
            "alpha_after_resid": run_arm("_resid").get("mean"),
            "t_after_resid": run_arm("_resid").get("t_stat"),
        })
    inc_tab = pd.DataFrame(inc_rows)
    if len(inc_tab):
        inc_tab["retained_pct"] = (
            inc_tab["alpha_after_resid"] / inc_tab["alpha_raw"] * 100).round(0)
    inc_tab.to_csv(OUT_LAB / f"incremental_w{args.window}_h{args.hold}.csv",
                   index=False)
    print(inc_tab.to_string(index=False))

    exe.to_csv(OUT_LAB / f"executable_w{args.window}_h{args.hold}.csv", index=False)
    exe_asc.to_csv(OUT_LAB / f"executable_asc_w{args.window}_h{args.hold}.csv",
                   index=False)
    bst = fm_t(base)
    print(f"  域内等权基准（同日同池）: 均值 {bst['mean']} t={bst['t_stat']} "
          f"n_days={bst['n_days']}")
    print(f"  Top{args.top_n} 组合里 |t| 最高的 6 个:")
    print(exe.head(6)[["feature", "abs_mean", "abs_t", "abs_win",
                       "alpha_mean", "alpha_t"]].to_string(index=False))
    print(f"  月收益明细（最佳）: {exe.iloc[0]['months'] if len(exe) else '—'}")

    # ---------------- 5. 落盘
    print("[5/5] 落盘 ...")
    payload = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "window": args.window, "window_alt": args.window_alt,
        "top_n": args.top_n, "hold": args.hold, "min_bars": args.min_bars,
        "perm": args.perm,
        "data": {
            "db": "dyn_min15", "start": START, "end": END,
            "n_dates": int(cov["trade_date"].nunique()),
            "coverage_median": int(cov["n_code"].median()),
            "coverage_first_300": cov[cov.n_code >= 300]["trade_date"].min(),
            "first_300": str(cov[cov.n_code >= 300]["trade_date"].min()),
            "domain_pairs": int(len(fp)),
        },
        "events": {
            "def": f"60日内首次涨停(>= {LIMIT_UP}%) & pos250<{MAX_POS250}",
            "n_events": int(len(ev)), "n_pool": int(len(pool)),
            "base_rate": round(len(ev) / max(len(pool), 1), 5),
            "n_event_days": int(ev["trade_date"].nunique()),
        },
        "baseline_domain_equal_weight": bst,
        "event_study": ev_tab.to_dict("records"),
        "executable": exe.to_dict("records"),
        "permutation": perm_tab.to_dict("records"),
        "direction_verdict": vtab.to_dict("records"),
        "n_directional": int((vtab.verdict.str.startswith("directional")).sum()),
        "n_both_extremes_bad": int((vtab.verdict == "both_extremes_bad").sum()),
        "incremental_vs_ret20": inc_tab.to_dict("records"),
        "n_features_sig_at_196": n_sig,
        "n_features": int(len(exe)),
        "source_era": era,
        "caveats": [
            "域 dyn_min15 = Tier A∪B 低位滞涨候选池，非全市场；结论不可外推。",
            "amount 缺失率 ~97%，VWAP 用 vol 加权典型价代理。",
            "数据源 2026-07-08 由 sina 切到 tx（sina 止于 0708，tx 自 0624 起零星"
            "回补）。共 880 个 (股票,交易日) 组合的 bar 由两源拼成，"
            "分布在 6 个交易日（0624/0630/0701/0703/0707/0708）⇒ "
            "这些日子的日内指纹不是单源纯净的；第四节的切分是日历切点而非逐行源切分。",
            "样本仅 2026-04~09（约 6 个月），单一 regime，分月一致性是必要条件。",
            "域本身由日频条件定义 ⇒ 已内生化一部分「低位」信息，非纯日内 alpha。",
            f"共检验 {len(exe)} 个特征，必须用置换检验的经验 p 判读，"
            f"不可只看 |t|>1.96。",
        ],
    }
    (OUT_LAB / f"intraday_accumulation_w{args.window}_h{args.hold}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    md = render_md(payload, ev_tab, exe, bst, perm_tab)
    path = OUT_LAB / f"intraday_accumulation_w{args.window}_h{args.hold}.md"
    path.write_text(md, encoding="utf-8")
    print(f"  报告 {path}")
    print(f"  用时 {time.time()-t0:.1f}s")
    return 0


def render_md(p: dict, ev_tab: pd.DataFrame, exe: pd.DataFrame,
              bst: dict, perm_tab: pd.DataFrame | None = None) -> str:
    L = []
    L.append(f"# 启动前的日内指纹（分钟级） `{p['generated_at']}`\n")
    L.append("> **audit-only**：不进 score_v3 主分链，不参与下单。\n")
    L.append(f"- 数据：`{p['data']['db']}` {p['data']['start']}→{p['data']['end']}，"
             f"覆盖中位 **{p['data']['coverage_median']}** 只/日，"
             f"可用起点 {p['data']['first_300']}（早些日期只有个位数只股票）")
    L.append(f"- 事件定义：`{p['events']['def']}` → "
             f"**{p['events']['n_events']:,}** 事件 / "
             f"{p['events']['n_event_days']} 个交易日，"
             f"同条件池基率 {p['events']['base_rate']*100:.2f}%")
    L.append(f"- 前窗 {p['window']} 日聚合（严格止于 T-1）")
    L.append(f"- 持有期 {p['hold']} 交易日；Top{p['top_n']} 组合")
    L.append("")
    L.append("## 一、事件研究：启动前 vs 同条件对照\n")
    L.append("> 同条件池 = **T-1 时** 60日内无涨停 且 pos250<0.5。"
             "差异为「按交易日配对」后的事件组均值 − 对照组均值，"
             "t 值用 Fama-MacBeth（对日度序列做检验）。\n")
    L.append("| 特征 | 事件中位 | 对照中位 | 配对差 | FM t | 分月同向 |")
    L.append("|---|---|---|---|---|---|")
    for r in ev_tab.head(15).to_dict("records"):
        L.append(f"| `{r['feature']}` | {r['event_median']} | {r['control_median']} "
                 f"| {r['paired_diff']} | **{r['t_fm']}** | {r['months_same_sign']} |")
    L.append("")
    L.append("## 二、可执行性：每日 TopN 组合\n")
    L.append(f"- 域内等权基准（同日同池、什么都不选）：均值 "
             f"**{bst.get('mean')}**，t={bst.get('t_stat')}，n_days={bst.get('n_days')}")
    L.append("- 「超额」= 组合日收益 − 同日域内等权。**主指标看绝对列**："
             "全市场中位数长期为负，超额可以长期为正而绝对为零。")
    L.append("")
    if p.get("direction_verdict"):
        L.append("### 方向判定（两个方向都测，必须看这张表）\n")
        L.append(f"- 方向性特征 **{p.get('n_directional')}** 个；"
                 f"「极端即差」（两个方向的 TopN 都跑输）"
                 f"**{p.get('n_both_extremes_bad')}** 个。")
        L.append("")
        L.append("> 特征符号本身没有先验意义，只测单方向等于事后挑方向。"
                 "若两个方向都跑输同日域内等权，那不是方向性 alpha，"
                 "而是**「极端即差」**——该特征只能作**减法过滤器**，不能当买入信号。")
        L.append("")
        L.append("| 特征 | 降序超额 | t | 升序超额 | t | 判定 |")
        L.append("|---|---|---|---|---|---|")
        for r in p["direction_verdict"]:
            L.append(f"| `{r['feature']}` | {r['alpha_desc']} | {r['t_desc']} "
                     f"| {r['alpha_asc']} | {r['t_asc']} | **{r['verdict']}** |")
        L.append("")
    if p.get("incremental_vs_ret20"):
        L.append("### 增量检验：是不是日频 20 日动量的马甲\n")
        L.append("| 特征 | 与ret20秩相关 | 原始超额 | t | 残差化后超额 | t | 保留 |")
        L.append("|---|---|---|---|---|---|---|")
        for r in p["incremental_vs_ret20"]:
            L.append(f"| `{r['feature']}` | {r['abs_corr_with_ret20']} "
                     f"| {r['alpha_raw']} | {r['t_raw']} "
                     f"| {r['alpha_after_resid']} | {r['t_after_resid']} "
                     f"| {r.get('retained_pct')}% |")
        L.append("")
    L.append("| 特征 | 绝对均值 | 绝对 t | 胜率 | 超额 vs 域等权 | 超额 t |")
    L.append("|---|---|---|---|---|---|")
    for r in exe.head(15).to_dict("records"):
        L.append(f"| `{r['feature']}` | {r['abs_mean']} | {r['abs_t']} "
                 f"| {r['abs_win']} | {r['alpha_mean']} | {r['alpha_t']} |")
    L.append("")
    if perm_tab is not None and len(perm_tab):
        L.append("## 三、置换检验（多重比较校正）\n")
        L.append(f"共检验 **{p.get('n_features')}** 个特征，"
                 f"其中 |超额 t|>1.96 的有 **{p.get('n_features_sig_at_196')}** 个"
                 f"（纯噪声下期望 {0.05*p.get('n_features', 0):.1f} 个）。")
        L.append("")
        L.append("> 零假设 = 该特征排序不含信息。做法：**日内**打乱特征后重算 TopN，"
                 f"重复 {p.get('perm', 200)} 次得经验零分布。"
                 "(必须日内打乱；跨日打乱会把大盘涨跌掺进零分布。)")
        L.append("")
        L.append("| 特征 | 观测超额 | 观测 t | 零分布均值 | 零分布 sd "
                 "| 经验 p(双侧) | 相对零分布 z |")
        L.append("|---|---|---|---|---|---|---|")
        for r in perm_tab.to_dict("records"):
            L.append(f"| `{r['feature']}` | {r['alpha_obs']} | {r['t_obs']} "
                     f"| {r['null_mean']} | {r['null_sd']} "
                     f"| **{r['perm_p_two_sided']}** | {r['z_vs_null']} |")
        L.append("")
    # ---- 四、数据源时代对照
    # 这一节曾经只写进 JSON、没进报告，导致最决定性的结论（整体显著性由
    # 14 个交易日的旧数据源撑起）在交付物里看不见。必须渲染。
    se = p.get("source_era") or {}
    if se:
        L.append("## 四、数据源切换对照（按日历切点，本报告最决定性的一节）\n")
        L.append("> **切点 = 2026-07-09**（`sina` → `tx`）。跨源会带来水平量的系统偏移，"
                 "故必须分段复核。\n")
        L.append("> ⚠️ **本节是「日历切点对照」，不是严格的「逐行源对照」**："
                 "`sina` 数据实际止于 2026-07-08，而 `tx` 自 2026-06-24 起已有零星回补"
                 "（15~157 行/日）；2026-07-08 当日有 **873 只** 股票的 bar 由两个源拼成。"
                 "⇒ 切点前的桶里含少量 `tx` bar，两段**并非**纯净的单源样本。\n")
        L.append("| 时代 | 交易日 | 域内等权基准 | t | 特征 | 绝对均值 | t | "
                 "超额 vs 域等权 | t |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        base_row = []
        feat_rows = []
        for era in ("sina", "tx"):
            v = se.get(era)
            if not v:
                continue
            b = v.get("baseline") or {}
            L.append(f"| **{era}** | {v.get('n_days')} | {b.get('mean')} "
                     f"| {b.get('t_stat')} | — | — | — | — | — |")
            base_row.append((era, b.get("mean"), b.get("t_stat"), v.get("n_days")))
            for k, val in v.items():
                if not isinstance(val, dict) or k in ("baseline", "n_rows", "n_days"):
                    continue
                ab, al = val.get("abs") or {}, val.get("alpha") or {}
                L.append(f"| {era} | {v.get('n_days')} | — | — | `{k}` "
                         f"| {ab.get('mean')} | {ab.get('t_stat')} "
                         f"| {al.get('mean')} | {al.get('t_stat')} |")
                feat_rows.append((era, k, al.get("mean"), al.get("t_stat")))
        L.append("")
        if len(base_row) == 2:
            L.append(f"> **读法**：域内等权基准从切点前的 "
                     f"{base_row[0][1]:+.4f}（t={base_row[0][2]}，{base_row[0][3]} 日）"
                     f"翻到切点后的 {base_row[1][1]:+.4f}"
                     f"（t={base_row[1][2]}，{base_row[1][3]} 日）——"
                     f"**同一批特征、同一个域，收益结构在两段之间是反号的**。")
            L.append("> ⚠️ **无法分离两种解释**：（a）数据源水平量系统偏移；"
                     "（b）真实的 regime 变化。因为切点与日历时间**完全共线**"
                     "（切点前 14 日 / 切点后 51 日，且切换期只有零星回补、"
                     "凑不出可校准的同源重叠样本）。**这是本层最根本的识别问题。**")
            sig_old = [r for r in feat_rows
                       if r[0] == "sina" and abs(r[3] or 0) > 1.96]
            sig_new = [r for r in feat_rows
                       if r[0] == "tx" and abs(r[3] or 0) > 1.96]
            L.append(f"> 超额显著的「残差存活」特征：{base_row[0][0]} 时代 "
                     f"**{len(sig_old)}/{len(feat_rows)//2}** 个，"
                     f"{base_row[1][0]} 时代（占样本 "
                     f"{base_row[1][3]/(base_row[0][3]+base_row[1][3]):.0%}）"
                     f"**{len(sig_new)}/{len(feat_rows)//2}** 个。")
            L.append("> ⇒ 若显著性只存在于旧源那一段，该结论**不能**用于当前决策。")
        L.append("")
    L.append("## 已知局限（必须连同结论一起读）\n")
    for i, c in enumerate(p["caveats"], 1):
        L.append(f"{i}. {c}")
    L.append("")
    return "\n".join(L)


if __name__ == "__main__":
    raise SystemExit(main())
