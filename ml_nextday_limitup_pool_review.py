#!/usr/bin/env python3
"""盘前涨停观察池 · 日复盘（胜率与有效性）  audit-only

输入:
  output/nextday_limitup_pool_YYYYMMDD.csv   由 ml_nextday_limitup.py predict 生成
                                             (asof=YYYYMMDD 收盘, 候选=次一交易日)
  data/all_a/panel_long.parquet              全A日线面板
输出:
  output/dsh_nextday_limitup_pool_review.md
  output/dsh_nextday_limitup_pool_review.json
  output/dsh_nextday_limitup_pool_review_ledger.csv   (累积, 按 asof 幂等)

口径(与 ml_nextday_limitup 标签定义一致):
  命中   = 次一交易日 ret_1d >= 0.099  (即次日涨停)
  基线   = 同日全市场涨停占比
  可买基线 = 剔除 T-1 已涨停(封板不可买)后的涨停占比  ← 与候选池过滤口径对齐
  lift   = P@N / 基线
  胜率   = 次日收涨(ret_1d > 0)概率
  有效性 = 次日等权平均收益 (ret_1d 均值)

定位: 观察池是盘前雷达、非交易信号。本脚本只做事后审计, 不改主链、不下单。
数据来源: 本机 adaptive_factor_search 全A面板。不构成任何投资建议。
"""
import os, re, glob, json
import pandas as pd, numpy as np

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "output")
PANEL = os.path.join(ROOT, "data", "all_a", "panel_long.parquet")
LIMIT = 0.099
LEDGER = os.path.join(OUT, "dsh_nextday_limitup_pool_review_ledger.csv")
MD = os.path.join(OUT, "dsh_nextday_limitup_pool_review.md")
JS = os.path.join(OUT, "dsh_nextday_limitup_pool_review.json")


def load_panel():
    p = pd.read_parquet(PANEL, columns=["ts_code", "date", "ret_1d", "open",
                                        "pre_close", "industry"])
    p["date"] = p["date"].astype("int64")
    return p


def find_pools():
    out = {}
    for f in glob.glob(os.path.join(OUT, "nextday_limitup_pool_*.csv")):
        m = re.search(r"nextday_limitup_pool_(\d{8})\.csv$", f)
        if m:
            out[int(m.group(1))] = f
    return dict(sorted(out.items()))


def topk_precision(mg, k):
    """mg 已按概率降序; 返回前 k 只中的命中率(按有效样本计)"""
    sub = mg.head(k)
    v = sub["ret_1d"].notna().values
    if v.sum() == 0:
        return None, 0
    h = (sub.loc[v, "ret_1d"] >= LIMIT).sum()
    return h / v.sum(), int(h)


def review_one(p, dates_idx, asof, path):
    rec = {"asof": asof, "n": 0, "status": ""}
    cand = pd.read_csv(path, encoding="utf-8-sig")
    cand = cand.dropna(subset=["ts_code"])
    cand = cand.sort_values("涨停概率%", ascending=False).reset_index(drop=True)
    rec["n"] = int(len(cand))
    if len(cand) == 0:
        rec["status"] = "空池"
        return rec, None

    i = dates_idx.get(asof)
    if i is None:
        rec["status"] = "asof不在面板"
        return rec, None
    if i + 1 >= len(dates_idx):
        rec["status"] = "pending(次日行情未出)"
        rec["outcome_date"] = None
        return rec, None

    all_dates = sorted(dates_idx.keys())
    outcome = int(all_dates[i + 1])
    rec["outcome_date"] = outcome

    d0 = p[p["date"] == asof]
    d1 = p[p["date"] == outcome][["ts_code", "ret_1d", "open", "pre_close"]]
    if len(d1) == 0:
        rec["status"] = "pending(次日行情未出)"
        rec["outcome_date"] = None
        return rec, None

    # 基线
    mkt = d1["ret_1d"].dropna()
    base_all = float((mkt >= LIMIT).mean()) if len(mkt) else np.nan
    lim_d0 = set(d0.loc[d0["ret_1d"] >= LIMIT, "ts_code"])
    tradeable = d1[~d1["ts_code"].isin(lim_d0)]["ret_1d"].dropna()
    base_trade = float((tradeable >= LIMIT).mean()) if len(tradeable) else np.nan

    mg = cand.merge(d1, on="ts_code", how="left")
    ret = mg["ret_1d"].values
    n_eval = int(np.nansum(~np.isnan(ret)))
    n_missing = int(len(mg) - n_eval)
    hits = int((mg["ret_1d"][mg["ret_1d"].notna()] >= LIMIT).sum())
    p_at_n = hits / n_eval if n_eval else np.nan
    valid_ret = mg["ret_1d"].dropna()
    mean_ret = float(valid_ret.mean()) if len(valid_ret) else np.nan
    med_ret = float(valid_ret.median()) if len(valid_ret) else np.nan
    win = float((valid_ret > 0).mean()) if len(valid_ret) else np.nan
    # 次日开盘跳空(可买性参考): 建议池多需盘中封板确认
    if mg["pre_close"].notna().any():
        gap = (mg["open"] / mg["pre_close"] - 1).dropna()
        gap_mean = float(gap.mean()) if len(gap) else np.nan
    else:
        gap_mean = np.nan

    rec.update({
        "status": "已复盘",
        "n_eval": n_eval, "n_missing": n_missing,
        "hits": hits, "p_at_n": p_at_n,
        "base_all": base_all, "base_tradeable": base_trade,
        "lift": (p_at_n / base_all) if base_all else np.nan,
        "lift_tradeable": (p_at_n / base_trade) if base_trade else np.nan,
        "mean_ret": mean_ret, "median_ret": med_ret, "win_rate": win,
        "gap_open": gap_mean,
    })
    for k in (5, 10, 20, 30):
        pr, h = topk_precision(mg, k)
        rec[f"p_at_{k}"] = pr
        rec[f"hits_{k}"] = h
    rec["mkt_n"] = int(len(mkt))
    return rec, mg


def build_md(summary, rows, calib, monthly, pending):
    L = []
    L.append("# 盘前涨停观察池 · 日复盘（胜率与有效性）\n")
    L.append("数据来源：本机 adaptive_factor_search 全A日线面板 | 观察池为盘前雷达、非交易信号 | "
             "不构成任何投资建议\n")
    ev = [r for r in rows if r.get("status") == "已复盘"]
    if ev:
        tn = sum(r["n_eval"] for r in ev)
        th = sum(r["hits"] for r in ev)
        agg_p = th / tn if tn else np.nan
        wb = (sum(r["base_all"] * r["mkt_n"] for r in ev) /
              sum(r["mkt_n"] for r in ev)) if sum(r["mkt_n"] for r in ev) else np.nan
        L.append("## 一、累计战绩（全样本汇总）\n")
        L.append("| 指标 | 数值 |")
        L.append("|---|---|")
        L.append(f"| 已复盘池数 | {len(ev)} |")
        L.append(f"| 累计候选数（有效样本） | {tn} |")
        L.append(f"| 累计命中（次日涨停） | {th} |")
        L.append(f"| **累计 P@N（涨停达成率）** | **{agg_p*100:.2f}%** |")
        L.append(f"| 全市场基线（加权） | {wb*100:.2f}% |")
        L.append(f"| **累计 lift** | **{agg_p/wb:.2f}x** |" if wb else "| 累计 lift | n/a |")
        mr = np.nanmean([r["mean_ret"] for r in ev])
        wr = np.nanmean([r["win_rate"] for r in ev])
        L.append(f"| 次日等权平均收益 | {mr*100:+.2f}% |")
        L.append(f"| 次日收涨胜率 | {wr*100:.2f}% |")
        L.append("")

    L.append("## 二、逐池明细\n")
    L.append("| asof | 结果日 | 池n | 命中 | P@N | 基线 | lift | 次日均值 | 胜率 | 状态 |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        if r.get("status") == "已复盘":
            L.append("| {asof} | {od} | {n} | {h} | {p:.1f}% | {b:.2f}% | {lf:.1f}x | "
                     "{mr:+.2f}% | {w:.1f}% | 已复盘 |".format(
                         asof=r["asof"], od=r["outcome_date"], n=r["n_eval"],
                         h=r["hits"], p=r["p_at_n"] * 100, b=r["base_all"] * 100,
                         lf=r["lift"], mr=r["mean_ret"] * 100, w=r["win_rate"] * 100))
        else:
            L.append(f"| {r['asof']} | - | {r['n']} | - | - | - | - | - | - | {r['status']} |")
    L.append("")

    if ev:
        L.append("## 三、分层命中率（按模型概率降序）\n")
        L.append("| 分层 | 候选数 | 命中 | 命中率 |")
        L.append("|---|---|---|---|")
        for k in (5, 10, 20, 30):
            hk = sum(r.get(f"hits_{k}", 0) for r in ev)
            nk = sum(min(k, r["n_eval"]) for r in ev)
            L.append(f"| Top{k} | {nk} | {hk} | {hk/nk*100:.1f}% |" if nk else f"| Top{k} | 0 | 0 | - |")
        L.append("")

    if calib:
        L.append("## 四、概率分档校准（是否越信越准）\n")
        L.append("| 概率档 | 样本 | 命中 | 实际命中率 |")
        L.append("|---|---|---|---|")
        for b, (s, h) in calib.items():
            L.append(f"| {b} | {s} | {h} | {h/s*100:.1f}% |" if s else f"| {b} | 0 | 0 | - |")
        L.append("")

    if monthly:
        L.append("## 五、按月胜率\n")
        L.append("| 月份 | 池数 | 候选 | 命中 | P@N | 次日均值 |")
        L.append("|---|---|---|---|---|---|")
        for m, v in monthly.items():
            L.append(f"| {m} | {v['pools']} | {v['n']} | {v['hits']} | "
                     f"{v['hits']/v['n']*100:.1f}% | {v['mean_ret']*100:+.2f}% |" if v['n']
                     else f"| {m} | {v['pools']} | 0 | 0 | - | - |")
        L.append("")

    if pending:
        L.append("## 六、待复盘（次日行情未出）\n")
        for a in pending:
            L.append(f"- asof={a}")
        L.append("")

    L.append("## 局限（显式）\n")
    L.append("- 收盘口径 ret_1d；未计交易成本、未计滑点；观察池需盘中封板确认才可成交。")
    L.append("- 样本小（每池仅 Top30），命中率方差大；lift 对比的是全市场基数，非风险调整后收益。")
    L.append("- AUC/命中率衡量排序与命中能力，**不等于可实现收益**。")
    L.append("- 观察池为并行研究模块，非 score_v3 主链，不产生交易指令。")
    L.append("- 数据来源：通达信本地数据 / 本机全A面板；以上结论不构成投资建议。")
    return "\n".join(L)


def main():
    p = load_panel()
    all_dates = np.sort(p["date"].unique())
    dates_idx = {int(d): i for i, d in enumerate(all_dates)}
    pools = find_pools()
    print(f"发现 {len(pools)} 个观察池: {sorted(pools.keys())}")

    rows, matched = [], []
    for asof, path in pools.items():
        rec, mg = review_one(p, dates_idx, asof, path)
        rows.append(rec)
        if mg is not None and rec.get("status") == "已复盘":
            mg = mg.copy()
            mg["asof"] = asof
            matched.append(mg)
        tag = rec.get("status", "")
        extra = (f"命中 {rec['hits']}/{rec['n_eval']} P@N={rec['p_at_n']*100:.1f}% "
                 f"lift={rec['lift']:.1f}x") if tag == "已复盘" else tag
        print(f"  [{asof}] {extra}")

    # 校准
    calib = {}
    if matched:
        M = pd.concat(matched, ignore_index=True)
        M = M[M["ret_1d"].notna()].copy()
        M["hit"] = (M["ret_1d"] >= LIMIT).astype(int)
        bins = [(-1, 75), (75, 80), (80, 85), (85, 101)]
        names = ["<75%", "75-80%", "80-85%", ">=85%"]
        for (lo, hi), nm in zip(bins, names):
            s = M[(M["涨停概率%"] > lo) & (M["涨停概率%"] <= hi)]
            calib[nm] = (int(len(s)), int(s["hit"].sum()))

    # 按月
    monthly = {}
    ev = [r for r in rows if r.get("status") == "已复盘"]
    for r in ev:
        m = str(r["asof"])[:6]
        v = monthly.setdefault(m, {"pools": 0, "n": 0, "hits": 0, "ret": []})
        v["pools"] += 1
        v["n"] += r["n_eval"]
        v["hits"] += r["hits"]
        v["ret"].append(r["mean_ret"])
    for m, v in monthly.items():
        v["mean_ret"] = float(np.nanmean(v["ret"]))
        del v["ret"]

    pending = [r["asof"] for r in rows if r.get("status", "").startswith("pending")]

    # ledger (幂等)
    led_cols = ["asof", "outcome_date", "n", "n_eval", "n_missing", "hits", "p_at_n",
                "base_all", "base_tradeable", "lift", "lift_tradeable",
                "mean_ret", "median_ret", "win_rate", "gap_open",
                "p_at_5", "p_at_10", "p_at_20", "p_at_30", "status"]
    led_new = pd.DataFrame([{c: r.get(c) for c in led_cols} for r in rows])
    if os.path.exists(LEDGER):
        old = pd.read_csv(LEDGER)
        keep = old[~old["asof"].isin(led_new["asof"])]
        led = pd.concat([keep, led_new], ignore_index=True)
    else:
        led = led_new
    led = led.sort_values("asof").reset_index(drop=True)
    led.to_csv(LEDGER, index=False, encoding="utf-8-sig")

    md = build_md(None, rows, calib, monthly, pending)
    with open(MD, "w", encoding="utf-8") as f:
        f.write(md)

    summary = {
        "generated_for_pools": sorted(pools.keys()),
        "reviewed": len(ev), "pending": pending,
        "cum": {
            "n": sum(r["n_eval"] for r in ev),
            "hits": sum(r["hits"] for r in ev),
            "p_at_n": (sum(r["hits"] for r in ev) / sum(r["n_eval"] for r in ev)) if ev else None,
            "mean_ret": float(np.nanmean([r["mean_ret"] for r in ev])) if ev else None,
            "win_rate": float(np.nanmean([r["win_rate"] for r in ev])) if ev else None,
        },
        "calibration": {k: {"n": v[0], "hits": v[1]} for k, v in calib.items()},
        "monthly": monthly,
        "rows": rows,
    }
    with open(JS, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    print(f"\n已写: {MD}\n       {JS}\n       {LEDGER}")


if __name__ == "__main__":
    main()
