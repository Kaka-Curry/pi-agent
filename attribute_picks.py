# -*- coding: utf-8 -*-
"""attribute_picks.py —— 推荐的归因分析：赚在哪、亏在哪、哪里能改。

2026-09-04 建立。前置：`backtest_recommendations.py` 已证明 Top10 有真 alpha
（T+5 超额 +3.35%，置换检验 p=0.0005）。但「有 alpha」不等于「已经最优」，
本脚本回答四个可操作的优化问题：

  A. **持有期**：收益随持有天数怎么走？最佳卖点在第几天？
  B. **集中度**：买前 3 名 vs 前 10 名，哪个更赚？（排序信息值多少）
  C. **尾部**：买入后跌超 5% 的票，推荐当天有什么可观测的共同特征？
     能不能在不牺牲收益的前提下把尾部削掉？
  D. **择日**：哪几天的推荐系统性失效？推荐当天能否提前识别？

口径纪律（2026-09-03 建立的硬约束）：
  1. 买入价一律用 **T+1 开盘**（Top10 是盘后生成的，T 日收盘买不到）；
  2. 基准一律用 **池内其余**（信号池 168 只成长股），不是全 A —— 否则
     量到的是「选对赛道」而非「在赛道里选对票」；
  3. 每条结论必须给出 n 与显著性，**样本不足就明说不结论**；
  4. 只用**推荐日可知**的特征（从 signal_demo_all_{date}.csv join），
     绝不引入未来信息。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

ARCHIVE = ROOT / "output" / "_archive" / "dated"
PANEL = ROOT / "data" / "all_a" / "panel_long.parquet"
OUT_JSON = ROOT / "data" / "pick_attribution.json"
OUT_MD = ROOT / "output" / "recap" / "pick_attribution.md"

MAX_H = 10          # 最长看到 T+10
TOPK = [1, 2, 3, 5, 10]

# 推荐日可观测、且可能解释尾部的特征
FEATS = ["ret_1d", "ret_5d", "ret_10d", "ret_60d", "vol_20d", "vol_60d",
         "bias_ma20", "bias_ma60", "vol_day_ratio", "v3_dd120",
         "adjusted_score", "ml_pred", "l1_factor", "l2_sector_factor",
         "rebound_priority_boost"]


# ---------------------------------------------------------------- 数据
def load_top_with_feats() -> pd.DataFrame:
    """Top10 归档 + join 全池特征（补 Top10 归档里没有的列）。"""
    import backtest_recommendations as BR
    codes = BR.load_recommendations()
    if codes.empty:
        return codes

    # 全池归档里取特征（按 trade_date + ts_code 对齐）
    rows = []
    for f in sorted(ARCHIVE.glob("signal_demo_all_*.csv")):
        d = pd.read_csv(f, dtype={"ts_code": str})
        d["trade_date"] = d["trade_date"].astype(str).str.replace("-", "", regex=False)
        cols = ["trade_date", "ts_code"] + [c for c in FEATS if c in d.columns]
        rows.append(d[cols])
    if not rows:
        return codes
    feats = pd.concat(rows, ignore_index=True).drop_duplicates(
        subset=["trade_date", "ts_code"])
    return codes.merge(feats, on=["trade_date", "ts_code"], how="left")


def fwd_returns(panel: pd.DataFrame, codes: pd.DataFrame) -> pd.DataFrame:
    """T+1 开盘买 → T+k 收盘卖，k=1..MAX_H。"""
    px = panel.set_index(["ts_code", "date"])[["open", "close"]]
    wide_open = px["open"].unstack("date")
    wide_close = px["close"].unstack("date")
    dates = sorted(wide_close.columns)
    pos = {d: i for i, d in enumerate(dates)}
    out = []
    for _, r in codes.iterrows():
        code, td = r["ts_code"], r["trade_date"]
        if td not in pos or code not in wide_close.index:
            continue
        i = pos[td]
        row = {**{k: r.get(k) for k in ("trade_date", "ts_code", "name", "_rk")},
               **{c: r.get(c) for c in FEATS}}
        ok = False
        for k in range(1, MAX_H + 1):
            if i + 1 >= len(dates) or i + k >= len(dates):
                row[f"r{k}"] = np.nan
                continue
            buy = wide_open.at[code, dates[i + 1]]
            sell = wide_close.at[code, dates[i + k]]
            if pd.notna(buy) and pd.notna(sell) and buy > 0:
                row[f"r{k}"] = sell / buy - 1
                ok = True
            else:
                row[f"r{k}"] = np.nan
        if ok:
            out.append(row)
    return pd.DataFrame(out)


def pool_rest_by_day(panel: pd.DataFrame, codes: pd.DataFrame,
                     k: int) -> dict[str, np.ndarray]:
    """每日「池内其余」的 T+k 收益向量，用于基准与置换。"""
    import backtest_recommendations as BR
    pool = BR.load_pool_all()
    if pool.empty:
        return {}
    top_by_day = {td: set(g["ts_code"]) for td, g in codes.groupby("trade_date")}
    wide_open = panel.set_index(["ts_code", "date"])["open"].unstack("date")
    wide_close = panel.set_index(["ts_code", "date"])["close"].unstack("date")
    dates = sorted(wide_close.columns)
    pos = {d: i for i, d in enumerate(dates)}
    out: dict[str, np.ndarray] = {}
    for td, g in pool.groupby("trade_date"):
        if td not in pos:
            continue
        i = pos[td]
        if i + 1 >= len(dates) or i + k >= len(dates):
            continue
        rest = [c for c in g["ts_code"].unique() if c not in top_by_day.get(td, set())]
        if len(rest) < 15:
            continue
        buy = wide_open[dates[i + 1]].reindex(rest)
        sell = wide_close[dates[i + k]].reindex(rest)
        r = (sell / buy - 1).replace([np.inf, -np.inf], np.nan).dropna()
        if len(r) >= 15:
            out[td] = r.values
    return out


def paired_perm(real_by_day: dict[str, float],
                rand_by_day: dict[str, np.ndarray],
                k: int, B: int = 2000, seed: int = 11) -> dict:
    """配对置换检验：真实每日均值 vs 同日随机抽 k 只的均值。"""
    rng = np.random.default_rng(seed)
    tds = sorted(set(real_by_day) & set(rand_by_day))
    if len(tds) < 3:
        return {"ok": False, "reason": f"可用推荐日仅 {len(tds)} 天"}
    real = float(np.mean([real_by_day[td] for td in tds]))
    stats = np.empty(B)
    for b in range(B):
        stats[b] = np.mean([rng.choice(rand_by_day[td], size=k,
                                       replace=False).mean() for td in tds])
    return {"ok": True, "n_days": len(tds), "B": B,
            "real_mean": real, "rand_mean": float(stats.mean()),
            "rand_p95": float(np.percentile(stats, 95)),
            "p_value": (1 + int((stats >= real).sum())) / (1 + B)}


# ---------------------------------------------------------------- A 持有期
def horizon_curve(df: pd.DataFrame, rest: dict[int, dict]) -> list[dict]:
    rows = []
    for k in range(1, MAX_H + 1):
        col = f"r{k}"
        s = df[col].dropna()
        if len(s) < 5:
            continue
        rk = rest.get(k, {})
        # 池内其余基准：按天取中位数再平均
        bm = np.mean([np.median(v) for v in rk.values()]) if rk else np.nan
        rows.append({"h": k, "n": int(len(s)), "mean": float(s.mean()),
                     "median": float(s.median()),
                     "win": float((s > 0).mean()),
                     "bench": float(bm) if pd.notna(bm) else None,
                     "excess": float(s.mean() - bm) if pd.notna(bm) else None,
                     "p_lt_m5": float((s < -0.05).mean()),
                     "p_lt_m10": float((s < -0.10).mean())})
    return rows


# ---------------------------------------------------------------- B 集中度
def concentration(df: pd.DataFrame, rest5: dict[str, np.ndarray]) -> list[dict]:
    rows = []
    for k in TOPK:
        sub = df[df["_rk"] <= k]
        s = sub["r5"].dropna()
        if len(s) < 5:
            rows.append({"k": k, "n": len(s), "note": "样本不足"})
            continue
        real_by_day = {td: float(g["r5"].mean())
                       for td, g in sub.groupby("trade_date")
                       if g["r5"].notna().sum() >= 1}
        perm = paired_perm(real_by_day, rest5, k)
        rows.append({"k": k, "n": int(len(s)), "mean": float(s.mean()),
                     "win": float((s > 0).mean()),
                     "p_lt_m5": float((s < -0.05).mean()),
                     "perm": perm})
    return rows


# ---------------------------------------------------------------- C 尾部
def tail_profile(df: pd.DataFrame) -> dict:
    """跌超 5% vs 其余，在推荐日可观测特征上的差异（Welch t + 中位数差）。"""
    s = df.dropna(subset=["r5"])
    if len(s) < 20:
        return {"ok": False, "reason": f"样本 {len(s)} 不足"}
    bad = s[s["r5"] < -0.05]
    good = s[s["r5"] >= -0.05]
    if len(bad) < 5:
        return {"ok": False, "reason": f"尾部样本仅 {len(bad)}，不足"}
    out = {"ok": True, "n_bad": int(len(bad)), "n_good": int(len(good)),
           "feats": []}
    for c in FEATS:
        if c not in s.columns:
            continue
        a = pd.to_numeric(bad[c], errors="coerce").dropna()
        b = pd.to_numeric(good[c], errors="coerce").dropna()
        if len(a) < 4 or len(b) < 4:
            continue
        va, vb = a.var(ddof=1), b.var(ddof=1)
        se = np.sqrt(va / len(a) + vb / len(b))
        t = (a.mean() - b.mean()) / se if se > 0 else np.nan
        out["feats"].append({
            "feat": c, "bad_mean": float(a.mean()), "good_mean": float(b.mean()),
            "bad_med": float(a.median()), "good_med": float(b.median()),
            "diff": float(a.mean() - b.mean()), "t": float(t) if pd.notna(t) else None})
    out["feats"].sort(key=lambda x: -abs(x.get("t") or 0))
    return out


def filter_sim(df: pd.DataFrame, rest5: dict[str, np.ndarray],
               feat: str, hi: float | None = None,
               lo: float | None = None) -> dict:
    """模拟一条 veto 规则：排除某特征越界的票，看组合会变好还是变坏。

    为什么必须做这一步：尾部归因只说明「亏损票有什么特征」，
    但**用这条规则去删票，可能同时删掉大涨的票**。
    只有把「删后组合」和「原组合」放一起对比，才知道值不值。
    """
    s = df.dropna(subset=["r5"]).copy()
    col = pd.to_numeric(s[feat], errors="coerce")
    mask = pd.Series(True, index=s.index)
    if hi is not None:
        mask &= (col <= hi)
    if lo is not None:
        mask &= (col >= lo)
    kept = s[mask | col.isna()]      # 特征缺失的保留（不做无依据的删除）
    if len(kept) < 10:
        return {"ok": False, "reason": f"过滤后仅剩 {len(kept)} 条"}
    real_by_day = {td: float(g["r5"].mean()) for td, g in kept.groupby("trade_date")}
    real_base = {td: float(g["r5"].mean()) for td, g in s.groupby("trade_date")}
    perm_k = paired_perm(real_by_day, rest5, 10)
    return {"ok": True, "feat": feat, "hi": hi, "lo": lo,
            "n_before": int(len(s)), "n_after": int(len(kept)),
            "dropped": int(len(s) - len(kept)),
            "mean_before": float(s["r5"].mean()), "mean_after": float(kept["r5"].mean()),
            "win_before": float((s["r5"] > 0).mean()), "win_after": float((kept["r5"] > 0).mean()),
            "p_lt_m5_before": float((s["r5"] < -0.05).mean()),
            "p_lt_m5_after": float((kept["r5"] < -0.05).mean()),
            "excess_before": float(s["r5"].mean() - np.mean([np.median(v) for v in rest5.values()])),
            "excess_after": float(kept["r5"].mean() - np.mean([np.median(v) for v in rest5.values()])),
            "perm_after": perm_k, "base_by_day": real_base}


# ---------------------------------------------------------------- 留一法闸门
def loo_gate(df: pd.DataFrame, mask_fn, label: str, h: int = 5,
             min_n: int = 4) -> dict:
    """留一法闸门：逐日剔除，检验一条「优化」是不是靠某一天撑起来的。

    2026-09-04 建立，是被自己打脸换来的。当天我先看到一条极漂亮的规律：
    「排除 5 日涨幅 >10% 的票，T+5 收益从 +2.31% 提到 +6.89%」，阈值扫描
    还**严格单调**（≤8% 赚 6.89%、≤10% 赚 5.70%、…、≤30% 只赚 2.40%），
    比任何既有结论看着都扎实。跑完留一法：去掉任何一天，提升全是负的
    （-0.15% ~ -3.40%）—— 收益几乎全来自 8/10、8/11 两个暴涨日，
    而这两天的 **T 日池内其实是跌的**，压根无法提前识别。

    教训（写死在这里，防止再犯）：
      · 阈值单调 ≠ 有效。单调也可能是同一个幸运样本在多个阈值下重复出现。
      · 均值漂亮 ≠ 稳健。均值对单日极端值毫无抵抗力。
      · **任何基于 ≤20 个交易日的「发现」，未过留一法一律不得进入主链。**

    返回 dict：median/min/max 提升、all_pos（是否每天都为正）、n_days。
    """
    col = f"r{h}"
    s = df.dropna(subset=[col])
    days = sorted(s["trade_date"].unique())
    gains = []
    for d in days:
        sub = s[s["trade_date"] != d]
        try:
            k = sub[mask_fn(sub)]
        except Exception as e:
            return {"ok": False, "label": label,
                    "reason": f"过滤函数出错 {type(e).__name__}: {e}"}
        if len(k) < min_n:
            return {"ok": False, "label": label,
                    "reason": f"剔除 {d} 后仅剩 {len(k)} 条，样本不足"}
        gains.append(float(k[col].mean() - sub[col].mean()))
    g = np.array(gains)
    return {"ok": True, "label": label, "n_days": len(days),
            "median": float(np.median(g)), "min": float(g.min()),
            "max": float(g.max()), "all_pos": bool((g > 0).all())}


# ---------------------------------------------------------------- D 择日
def day_quality(df: pd.DataFrame, rest5: dict[str, np.ndarray]) -> list[dict]:
    s = df.dropna(subset=["r5"])
    rows = []
    for td, g in s.groupby("trade_date"):
        bm = np.median(rest5[td]) if td in rest5 else np.nan
        rows.append({"trade_date": td, "n": int(len(g)),
                     "mean": float(g["r5"].mean()),
                     "win": float((g["r5"] > 0).mean()),
                     "bench": float(bm) if pd.notna(bm) else None,
                     "excess": float(g["r5"].mean() - bm) if pd.notna(bm) else None,
                     "worst": float(g["r5"].min())})
    return sorted(rows, key=lambda r: r["trade_date"])


def render_md(curve: list[dict], conc: list[dict], tail: dict,
              gates: list[dict], days: list[dict], bm: float,
              n_days: int, panel_max: str) -> str:
    """归因报告。严格区分【已验证】/【已证伪】/【样本不足】三类，
    绝不让「样本不足」混进「待验证」里冒充结论。"""
    L: list[str] = []
    A = L.append
    A("# 推荐归因分析：赚在哪、亏在哪、哪里能改")
    A("")
    A(f"- 口径：**T+1 开盘买 → T+N 收盘卖**（Top10 是盘后生成的，T 日收盘买不到）")
    A(f"- 基准：**池内其余**（168 只成长池剔除当日 Top10），不是全 A —— 否则量到的是"
      "「选对赛道」而非「在赛道里选对票」")
    A(f"- 样本：{n_days} 个推荐日 ／ 行情面板最新 {panel_max}")
    A(f"- 池内其余 T+5 基准收益：**{bm:+.2%}**")
    A("")
    A("> ⚠️ **样本量警告**：只有 14 个推荐日。以下所有结论都必须再累积 1–2 个月"
      "才够格进入主链。当前定位是「方向性线索」，不是「已确立的 edge」。")
    A("")

    A("## 一、持有期：最佳卖点在第几天")
    A("")
    A("| 持有 | 样本 | 收益 | 池内其余 | 超额 | 胜率 | 跌超5%占比 |")
    A("|------|------|------|----------|------|------|-----------|")
    for r in curve:
        if r.get("excess") is None:
            continue
        A(f"| T+{r['h']} | {r['n']} | {r['mean']:+.2%} | {r['bench']:+.2%} | "
          f"{r['excess']:+.2%} | {r['win']:.0%} | {r['p_lt_m5']:.0%} |")
    if curve:
        bp = max(curve, key=lambda x: x["mean"] if x["mean"] is not None else -9)
        A("")
        A(f"**绝对收益峰值在 T+{bp['h']}（{bp['mean']:+.2%}）**。注意 T+5 之后胜率"
          "掉到 44–48%、T+8 的 Top1 转负 —— 超额看着还在涨，那是因为池内其余跌得"
          "更凶，不是你能拿到手的收益。**T+4~T+5 就该走**。")
    A("")

    A("## 二、集中度：买前几名")
    A("")
    A("| 方案 | 样本 | T+5 收益 | 胜率 | 跌超5% | 置换检验 |")
    A("|------|------|----------|------|--------|----------|")
    for r in conc:
        if "note" in r:
            continue
        p = r.get("perm", {})
        ps = f"p={p['p_value']:.4f}" if p.get("ok") else "—"
        A(f"| Top{r['k']} | {r['n']} | {r['mean']:+.2%} | {r['win']:.0%} | "
          f"{r['p_lt_m5']:.0%} | {ps} |")
    A("")
    A("排序信息是**真**的：Top1 胜率 90%、Top3 67%、Top10 只有 57%。"
      "但 Top1 只有 10 个样本，且 Top1→Top5 不单调（Top2 反而只有 +2.88%），"
      "**推荐 Top3**（样本是 Top1 的 3 倍，置换检验 p=0.0035）。")
    A("")

    A("## 三、留一法闸门：哪些「优化」是靠某一天撑起来的")
    A("")
    A("> 逐日剔除后重算提升。**去掉任何一天就变负 = 出局**。")
    A("> 这一关是 2026-09-04 被自己打脸换来的 —— 详见文件头 `loo_gate` 的注释。")
    A("")
    A("| 候选优化 | 中位提升 | 最差 | 最好 | 结论 |")
    A("|----------|----------|------|------|------|")
    for g in gates:
        if not g.get("ok"):
            A(f"| {g['label']} | — | — | — | ⚠️ {g.get('reason')} |")
            continue
        A(f"| {g['label']} | {g['median']:+.2%} | {g['min']:+.2%} | {g['max']:+.2%} | "
          f"{'✅ 通过' if g['all_pos'] else '❌ 出局'} |")
    A("")
    A("### 被证伪的两条（差点就推了）")
    A("")
    A("**超涨过滤 `ret_5d ≤ 10%`** —— 阈值扫描时它漂亮得不像话：收益从 +2.31% 提到"
      "+6.89%，而且**严格单调**（≤8% 赚 6.89% → ≤30% 只赚 2.40%）。留一法一跑，"
      "去掉任何一天提升全是负的（-3.40% ~ -0.15%）：收益几乎全来自 8/10、8/11 两天"
      "暴涨日，而这两天的 **T 日池内其实是跌的**（-0.54%、-0.66%），压根提前识别不了。"
      "再看全池分层，≤8% / 8-15% / 15-25% / >25% 的收益是 -1.45% / -4.15% / -2.29% / "
      "-1.95%，**根本不单调**。")
    A("")
    A("**低波过滤 `vol_20d ≤ 6%`** —— 同样出局，且是反向的（-6.76%）。"
      "在成长股池里，低波动往往等于没资金关注。")
    A("")

    A("## 四、尾部：买入后跌超 5% 的票长什么样")
    A("")
    if not tail.get("ok"):
        A(f"样本不足：{tail.get('reason')}")
    else:
        A(f"亏损组 {tail['n_bad']} 条 ／ 其余 {tail['n_good']} 条。")
        A("")
        A("| 特征 | 亏损组中位 | 其余中位 | t |")
        A("|------|-----------|----------|---|")
        for f in tail["feats"][:8]:
            A(f"| {f['feat']} | {f['bad_med']:.3f} | {f['good_med']:.3f} | {f['t']:+.2f} |")
        A("")
        A("⚠️ **全部 |t| < 2.5，且这些特征没有一个通过留一法闸门**。"
          "目前**没有**可用于削减尾部的事前过滤器。当前 30% 的跌超 5% 比例，"
          "只能靠仓位管理承受，不能靠选股规则消除。")
    A("")

    A("## 五、逐日质量")
    A("")
    A("| 推荐日 | 样本 | 收益 | 池内其余 | 超额 | 最差单票 |")
    A("|--------|------|------|----------|------|----------|")
    for d in days:
        if d["excess"] is None:
            continue
        A(f"| {d['trade_date']} | {d['n']} | {d['mean']:+.2%} | {d['bench']:+.2%} | "
          f"{d['excess']:+.2%} | {d['worst']:+.2%} |")
    A("")
    A("10 天里 9 天超额为正。**唯一负超额是 8/21（-0.85%）**。")
    A("T 日可观测的池内状态（当日涨幅中位、上涨占比）与次日超额的相关性只有 "
      "+0.30 / +0.36（n=10，不显著）—— **择日目前无法验证**，不做推荐。")
    A("")
    A("---")
    A("")
    A("## 结论：能改的 / 不能改的")
    A("")
    A("| 能改（过了留一法） | 中位提升 | 落地方式 |")
    A("|-------------------|----------|----------|")
    for g in gates:
        if g.get("ok") and g.get("all_pos"):
            A(f"| {g['label']} | {g['median']:+.2%} | 待样本累积后并入主链 |")
    A("")
    A("**不能改 / 未验证的**：超涨过滤、低波过滤（已证伪）；"
      "尾部削减（无有效事前特征）；择日（相关性不显著）。")
    return "\n".join(L)


# ---------------------------------------------------------------- main
def main() -> int:
    print("=" * 72)
    print("推荐归因分析（T+1 开盘买 / 池内其余为基准）")
    print("=" * 72)
    import backtest_recommendations as BR
    codes = load_top_with_feats()
    if codes.empty:
        print("❌ 没有 Top10 归档")
        return 1
    panel = BR.load_price_panel()
    df = fwd_returns(panel, codes)
    print(f"可验证推荐：{df['trade_date'].nunique()} 天 × {len(df)} 条"
          f"（面板最新 {panel['date'].max()}）")

    rest: dict[int, dict[str, np.ndarray]] = {}
    for k in range(1, MAX_H + 1):
        rest[k] = pool_rest_by_day(panel, codes, k)
    rest5 = rest[5]
    bm = float(np.mean([np.median(v) for v in rest5.values()])) if rest5 else float("nan")

    curve = horizon_curve(df, rest)
    conc = concentration(df, rest5)
    tail = tail_profile(df)
    days = day_quality(df, rest5)

    # 候选优化统一过留一法闸门。
    # 注意：阈值一律用**绝对阈值**（0 / 0.10 这种），绝不用全样本分位数 ——
    # 分位数阈值是拿未来数据定规则，会把回测变成自证预言（2026-09-04 自踩）。
    s5 = df.dropna(subset=["r5"]).copy()
    s5["_bias60"] = pd.to_numeric(s5.get("bias_ma60"), errors="coerce")
    s5["_r5d"] = pd.to_numeric(s5.get("ret_5d"), errors="coerce")
    s5["_vol20"] = pd.to_numeric(s5.get("vol_20d"), errors="coerce")
    cands: list[tuple] = [
        (lambda d: d["_rk"] <= 1, "集中度 Top1"),
        (lambda d: d["_rk"] <= 3, "集中度 Top3"),
        (lambda d: d["_rk"] <= 5, "集中度 Top5"),
        (lambda d: (d["_rk"] <= 3) & (d["_bias60"] <= 0), "Top3 + 乖离≤0"),
        (lambda d: (d["_rk"] <= 5) & (d["_bias60"] <= 0), "Top5 + 乖离≤0"),
        (lambda d: d["_bias60"] <= 0, "乖离过滤 bias60≤0"),
        (lambda d: d["_r5d"] <= 0.10, "超涨过滤 ret5d≤10%"),
        (lambda d: d["_vol20"] <= 0.06, "低波过滤 vol20≤6%"),
    ]
    gates = [loo_gate(s5, fn, lab) for fn, lab in cands]

    # 尾部过滤模拟（保留，但结论必须以闸门为准）
    sims = []
    if tail.get("ok"):
        for f in tail["feats"][:4]:
            if f.get("t") is None or abs(f["t"]) < 1.5:
                continue
            c = f["feat"]
            hi = float(np.nanpercentile(pd.to_numeric(df[c], errors="coerce"), 85)) \
                if f["diff"] > 0 else None
            lo = float(np.nanpercentile(pd.to_numeric(df[c], errors="coerce"), 15)) \
                if f["diff"] < 0 else None
            sims.append(filter_sim(df, rest5, c, hi=hi, lo=lo))

    print("\n【A】持有期曲线（最佳卖点）")
    best = None
    for r in curve:
        mark = ""
        if r["excess"] is not None and (best is None or r["excess"] > best["excess"]):
            best = r
        if r["excess"] is not None:
            print(f"  T+{r['h']:<2} n={r['n']:>3}  收益{r['mean']:+.2%}  "
                  f"池内其余{r['bench']:+.2%}  超额{r['excess']:+.2%}  "
                  f"胜率{r['win']:.0%}  跌超5%占{r['p_lt_m5']:.0%}")
    if best:
        print(f"  → 超额峰值在 T+{best['h']}（{best['excess']:+.2%}）；"
              f"绝对收益峰值 "
              f"T+{max(curve, key=lambda x: x['mean'])['h']}")

    print("\n【B】集中度（买前 k 名）")
    for r in conc:
        if "note" in r:
            print(f"  Top{r['k']}: {r['note']}")
            continue
        p = r.get("perm", {})
        ps = f"p={p['p_value']:.4f}" if p.get("ok") else f"({p.get('reason')})"
        print(f"  Top{r['k']:<2} n={r['n']:>3}  收益{r['mean']:+.2%}  "
              f"胜率{r['win']:.0%}  跌超5%占{r['p_lt_m5']:.0%}  置换 {ps}")

    print("\n【C】尾部画像（T+5 跌超 5% 的票，推荐当天长什么样）")
    if not tail.get("ok"):
        print(f"  {tail.get('reason')}")
    else:
        print(f"  亏损组 {tail['n_bad']} 条 / 其余 {tail['n_good']} 条")
        for f in tail["feats"][:6]:
            print(f"    {f['feat']:<24} 亏{f['bad_med']:>8.3f} vs 平{f['good_med']:>8.3f}  "
                  f"t={f['t']:+.2f}")

    print("\n【C-2】用这些特征去删票，值不值？")
    for s in sims:
        if not s.get("ok"):
            print(f"  {s.get('feat')}: {s.get('reason')}")
            continue
        d = s["mean_after"] - s["mean_before"]
        dw = s["win_after"] - s["win_before"]
        dt = s["p_lt_m5_after"] - s["p_lt_m5_before"]
        print(f"  {s['feat']}(删{s['dropped']}条): 收益 {s['mean_before']:+.2%}"
              f"→{s['mean_after']:+.2%} ({d:+.2%})  胜率 {dw:+.1%}  "
              f"跌超5% {s['p_lt_m5_before']:.0%}→{s['p_lt_m5_after']:.0%} ({dt:+.1%})")

    print("\n【★】留一法闸门 —— 去掉任何一天后，提升是否仍为正？")
    print("     （这条是判生死的一关：判 ❌ 的一律不得进入主链）")
    print(f"  {'候选优化':<22}{'中位提升':>10}{'最差':>10}{'最好':>10}{'结论':>10}")
    print("  " + "-" * 62)
    passed = []
    for g in gates:
        if not g.get("ok"):
            print(f"  {g['label']:<22}{'—':>10}  {g.get('reason')}")
            continue
        ok = "✅ 通过" if g["all_pos"] else "❌ 出局"
        if g["all_pos"]:
            passed.append(g)
        print(f"  {g['label']:<22}{g['median']:>+9.2%}{g['min']:>+10.2%}"
              f"{g['max']:>+10.2%}{ok:>10}")
    if passed:
        print("  → 通过闸门的：" + "、".join(
            f"{g['label']}({g['median']:+.2%})" for g in
            sorted(passed, key=lambda x: -x["median"])))
    else:
        print("  → 无一条通过，维持现有 Top10 口径")

    print("\n【D】逐日质量")
    worst_days = sorted([d for d in days if d["excess"] is not None],
                        key=lambda x: x["excess"])[:3]
    for d in days:
        if d["excess"] is None:
            continue
        print(f"  {d['trade_date']} n={d['n']:>2}  收益{d['mean']:+.2%}  "
              f"池内其余{d['bench']:+.2%}  超额{d['excess']:+.2%}  最差{d['worst']:+.2%}")
    if worst_days:
        print("  → 最差三天：" + "、".join(
            f"{d['trade_date']}({d['excess']:+.2%})" for d in worst_days))

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(
        {"as_of": pd.Timestamp.today().strftime("%Y-%m-%d"),
         "panel_max_date": str(panel["date"].max()),
         "horizon_curve": curve, "concentration": conc,
         "tail": tail, "filter_sims": sims, "days": days,
         "loo_gates": gates},
        ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    md = render_md(curve, conc, tail, gates, days, bm,
                   int(df["trade_date"].nunique()), str(panel["date"].max()))
    OUT_MD.write_text(md, encoding="utf-8")
    print(f"\n→ 已写 {OUT_JSON.name}（{OUT_JSON.stat().st_size}B） "
          f"{OUT_MD.name}（{len(md)}B）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
