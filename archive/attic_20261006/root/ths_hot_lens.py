#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ths_hot_lens.py — 同花顺「涨停复盘」audit-only 透镜

******************************************************************************
定位：**审计透镜，不进主链**。产物只写 output/，主链任何模块都不读它。
晋升进主分必须单独决策 + Kaka 确认。

★ 数据源定性（2026-09-10 实测纠正，勿再误称"热点题材"）：
    端点 `getharden` = get harden(涨停)，返回的是**当日涨停股 + 涨停原因**，
    不是泛热点题材。实测 n=3391：**99.8% 当日涨停、100% 收盘=最高价**。
    reason 字段是「涨停原因」（含"中报预增"等业绩类，非纯题材），
    仅凭 reason 文本推断它是"题材热点"是**错的**——我曾犯过这个错。
******************************************************************************

要回答的三个问题（均可证伪）：
    Q1 追涨：涨停股本身 T+1 开盘买入 → T+N 收盘卖出，相对全市场是否有超额？
    Q2 生命周期：题材「首日启动」vs「持续过热」，后续表现有无差异？
    Q3 扩散：某行业当日多只涨停，该行业**非涨停跟风股**次日是否跟涨？
             （这一条才是对 L2 板块轮动真正可能有增量的）

为什么必须分「含一字板 / 剔除一字板」两个口径（血泪教训）：
    ml_nextday_limitup 曾因未做此分层，把「打板雷达」误判成「隔夜买入信号」——
    可实现口径下 Top30 是 −0.222%/日 (t=−2.29)，越集中越差。
    热点股里大量是当日涨停票，T+1 开盘一字板根本买不到，
    「全样本」收益是不可实现的**上界**，绝不能当决策依据。

口径定义：
    fwd(N) = close[T+N] / open[T+1] - 1        （T日盘后看热点 → T+1开盘买 → T+N收盘卖）
    超额    = 个股 fwd(N) − 同日全市场等权 fwd(N)   （池内超额，绝对收益含幸存者偏差）

分层：
    A. 全样本（上界，不可实现）
    B. 剔除一字板（open==high==low==close）—— **主口径，可实现**
    C. 剔除全部涨停（ret_1d >= 9.8%）
    D. 按题材词频分层：热门题材(当日>=3只) vs 冷门题材(1只)

统计：
    配对 t 检验（每日热点组均值 vs 当日全市场均值，逐日配对），消除市场整体涨跌影响

用法：
    /Users/kaka/miniconda3/bin/python ths_hot_lens.py --days 120
    /Users/kaka/miniconda3/bin/python ths_hot_lens.py --days 60 --horizons 1,3,5

依赖：pandas, numpy, requests, scipy(可选，缺则用正态近似)
"""

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import requests

ROOT = os.path.dirname(os.path.abspath(__file__))
OUTDIR = os.path.join(ROOT, "output")
PANEL = os.path.join(ROOT, "data", "all_a", "panel_long.parquet")

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
HOT_URL = ("http://zx.10jqka.com.cn/event/api/getharden/"
           "date/{d}/orderby/date/orderway/desc/charset/GBK/")

try:
    from scipy import stats as _st
    _HAVE_SCIPY = True
except ImportError:
    _HAVE_SCIPY = False


class LensError(RuntimeError):
    pass


# ---------------------------------------------------------------- 1. 取热点

def fetch_hot(day: str, tries=3):
    """取单个自然日的热点。返回 list[dict]。
    ⚠️ 必须校验返回条目的 date 字段 == 请求日：非交易日可能返回前一日数据，
       若直接用请求日当数据日，会把同一批数据重复计入（静默污染）。"""
    last = None
    for i in range(tries):
        try:
            r = requests.get(HOT_URL.format(d=day), headers={"User-Agent": UA}, timeout=10)
            j = r.json()
            if j.get("errocode") not in (0, "0", None):
                raise LensError(f"errocode={j.get('errocode')} {j.get('errormsg')}")
            return j.get("data") or []
        except Exception as e:
            last = e
            if i < tries - 1:
                time.sleep(0.8 * (2 ** i))
    raise LensError(f"取热点失败 {day}: {type(last).__name__}: {last}")


def fetch_hot_range(days: int, trade_days: set, end: str = None):
    """拉最近 days 个自然日，只保留 trade_days 内的日子，并校验条目日期一致。"""
    end_d = datetime.strptime(end, "%Y%m%d").date() if end else datetime.now().date()
    rows = []
    bad_date = 0
    for back in range(days + 5):
        d = (end_d - timedelta(days=back)).strftime("%Y-%m-%d")
        d8 = d.replace("-", "")
        if d8 not in trade_days:
            continue
        items = fetch_hot(d)
        for it in items:
            # ⚠️ 日期校验：条目自带 date，必须等于请求日
            if (it.get("date") or "").replace("-", "") != d8:
                bad_date += 1
                continue
            rows.append({
                "date": d8,
                "code": str(it.get("code") or "").zfill(6),
                "name": it.get("name") or "",
                "reason": it.get("reason") or "",
            })
        if len(rows) and len(rows) % 500 < 40:
            print(f"    … 已累计 {len(rows)} 条（截至 {d}）", flush=True)
    if bad_date:
        print(f"  ⚠️ 丢弃 {bad_date} 条日期不自洽的条目（非交易日返回了前一日数据）")
    if not rows:
        raise LensError("热点数据全空，无法审计")
    return pd.DataFrame(rows).drop_duplicates(subset=["date", "code"])


# ---------------------------------------------------------------- 2. 取行情

def load_panel():
    if not os.path.exists(PANEL):
        raise LensError(f"缺少面板数据 {PANEL}")
    df = pd.read_parquet(PANEL)
    df["date"] = df["date"].astype(str)
    need = {"ts_code", "date", "open", "high", "low", "close", "pre_close", "ret_1d"}
    miss = need - set(df.columns)
    if miss:
        raise LensError(f"面板缺字段 {miss}")
    df["code"] = df["ts_code"].str.split(".").str[0]
    return df


# ---------------------------------------------------------------- 3. 构建检验

def build_forward(panel: pd.DataFrame, horizons=(1, 3, 5)):
    """给每只股票每个交易日，计算 fwd(N) = close[T+N]/open[T+1] - 1
    以及一字板/涨停标记。返回按 (code,date) 索引的宽表。"""
    p = panel.sort_values(["code", "date"]).copy()
    g = p.groupby("code", sort=False)
    # T+1 开盘（买入价）
    p["open_t1"] = g["open"].shift(-1)
    # 一字板：T日四价合一（绝对一字，必然买不到）
    p["is_yiziban"] = (
        (p["open"] == p["high"]) & (p["high"] == p["low"]) & (p["low"] == p["close"])
    )
    p["is_limitup"] = p["ret_1d"] >= 0.098      # 主板/创业板近似涨停（20%板会漏，见局限）
    for n in horizons:
        p[f"close_t{n}"] = g["close"].shift(-n)
        p[f"fwd{n}"] = p[f"close_t{n}"] / p["open_t1"] - 1
    return p


def paired_ttest(a, b):
    """配对 t 检验。a/b 为等长序列。scipy 缺失时用正态近似。"""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    d = a - b
    d = d[~np.isnan(d)]
    n = len(d)
    if n < 3:
        return n, float("nan"), float("nan"), float("nan")
    m = d.mean()
    se = d.std(ddof=1) / np.sqrt(n)
    if se == 0:
        return n, m, float("nan"), float("nan")
    t = m / se
    if _HAVE_SCIPY:
        p = 2 * (1 - _st.t.cdf(abs(t), df=n - 1))
    else:
        p = 2 * (1 - _norm_cdf(abs(t)))
    return n, m, t, p


def _norm_cdf(x):
    import math
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def theme_streak(hot: pd.DataFrame):
    """计算每个 (题材,日期) 的连续出现天数 streak。
    streak=1 表示该题材当日首次出现（近几日没出现过）。"""
    hot = hot.copy()
    hot["themes"] = hot["reason"].map(theme_of)
    days = sorted(hot["date"].unique())
    idx = {d: i for i, d in enumerate(days)}
    tdays = {}
    for _, r in hot.iterrows():
        for t in r["themes"]:
            tdays.setdefault(t, set()).add(r["date"])
    recs = []
    for t, ds in tdays.items():
        for d in ds:
            s, i = 1, idx[d] - 1
            while i >= 0 and days[i] in ds:
                s += 1
                i -= 1
            recs.append((t, d, s))
    return pd.DataFrame(recs, columns=["theme", "date", "streak"])


def analyze_theme_lifecycle(hot: pd.DataFrame, px: pd.DataFrame, bench, horizons):
    """Q2 题材生命周期：新题材 vs 持续 vs 过热"""
    st = theme_streak(hot)
    m = hot.merge(px, on=["code", "date"], how="inner")
    m["themes"] = m["reason"].map(theme_of)
    rows = []
    for _, r in m.iterrows():
        for t in r["themes"]:
            rows.append({"theme": t, "date": r["date"], "code": r["code"],
                         "is_yiziban": r["is_yiziban"],
                         **{f"fwd{n}": r[f"fwd{n}"] for n in horizons}})
    tm = pd.DataFrame(rows).merge(st, on=["theme", "date"], how="left")
    tm = tm[~tm["is_yiziban"]]
    return _report(tm, bench, horizons,
                   [("新题材 streak=1", tm["streak"] == 1),
                    ("持续 streak=2", tm["streak"] == 2),
                    ("过热 streak>=3", tm["streak"] >= 3),
                    ("老题材 streak>=5", tm["streak"] >= 5)])


def analyze_industry_spillover(hot: pd.DataFrame, px: pd.DataFrame, bench, horizons):
    """Q3 行业扩散：当日该行业涨停家数 → 该行业【非涨停】跟风股后续收益"""
    if "industry" not in px.columns:
        return pd.DataFrame([{"layer": "面板无 industry 字段，跳过"}])
    hot_ind = hot.merge(px[["code", "date", "industry"]], on=["code", "date"], how="left")
    zt_n = hot_ind.groupby(["date", "industry"])["code"].nunique().rename("zt_n")
    ind_tot = px.groupby(["date", "industry"])["code"].nunique().rename("ind_n")
    ratio = pd.concat([zt_n, ind_tot], axis=1).reset_index()
    # ⚠️ 必须限定在热点覆盖的日期内：否则「0只涨停」档会把面板全部历史
    #    （2022 年至今）都算进来，与其他档样本不可比（静默污染）
    hot_dates = set(hot["date"].unique())
    px = px[px["date"].isin(hot_dates)].copy()
    zt = set(zip(hot["date"], hot["code"]))
    px["is_zt"] = [(d, c) in zt for d, c in zip(px["date"], px["code"])]
    follow = px[(~px["is_zt"]) & (~px["is_yiziban"])].copy()
    follow = follow.merge(ratio[["date", "industry", "zt_n"]], on=["date", "industry"], how="left")
    follow["zt_n"] = follow["zt_n"].fillna(0)
    follow["bucket"] = pd.cut(follow["zt_n"], [-1, 0, 1, 2, 4, 99],
                              labels=["0只涨停", "1只", "2只", "3-4只", ">=5只"])
    return _report(follow, bench, horizons,
                   [(b, follow["bucket"] == b) for b in
                    ["0只涨停", "1只", "2只", "3-4只", ">=5只"]], min_n=100)


def _report(df, bench, horizons, layers, min_n=1):
    """通用：按层做逐日配对 t 检验"""
    out = []
    for label, mask in layers:
        s = df[mask] if mask is not None else df
        s = s.dropna(subset=[f"fwd{horizons[0]}"])
        if len(s) < min_n:
            out.append({"layer": label, "n": len(s)})
            continue
        rec = {"layer": label, "n": len(s), "n_days": s["date"].nunique()}
        last = horizons[-1]
        for n in horizons:
            c = f"fwd{n}"
            gg = s.groupby("date")[c].mean().to_frame("h").join(
                bench[[c]].rename(columns={c: "b"})).dropna()
            nn, md, tv, pv = paired_ttest(gg["h"].values, gg["b"].values)
            rec[f"fwd{n}_excess"] = round(md * 100, 3)
            rec[f"fwd{n}_t"] = round(tv, 2) if tv == tv else None
            if n == last:
                rec["fwd_p"] = round(pv, 4) if pv == pv else None
                rec["fwd_win"] = round((gg["h"].values > gg["b"].values).mean() * 100, 1)
        out.append(rec)
    return pd.DataFrame(out)


def theme_of(reason: str):
    """从 reason 字符串切题材词。reason 形如 '创投+人工智能+铝电解电容器'"""
    if not reason:
        return []
    parts = re.split(r"[+＋、,，/|]", reason)
    return [x.strip() for x in parts if x.strip()]


# ---------------------------------------------------------------- 4. 分析

def analyze(hot: pd.DataFrame, px: pd.DataFrame, horizons=(1, 3, 5), bench=None):
    fwd_cols = [f"fwd{n}" for n in horizons]
    if bench is None:
        bench = px.groupby("date")[fwd_cols].mean()
    bench = bench[fwd_cols]

    m = hot.merge(px, on=["code", "date"], how="inner", suffixes=("", "_px"))
    if m.empty:
        raise LensError("热点与行情匹配 0 条 —— 代码口径可能不一致（静默失败）")
    match_rate = len(m) / len(hot)
    print(f"  匹配率 {len(m)}/{len(hot)} = {match_rate:.1%}")
    if match_rate < 0.5:
        raise LensError(f"匹配率仅 {match_rate:.1%} < 50%，疑似代码口径不一致，终止")

    # 题材词频（当日该题材出现次数）
    hot2 = hot.copy()
    hot2["themes"] = hot2["reason"].map(theme_of)
    theme_cnt = {}
    for d, grp in hot2.groupby("date"):
        cnt = {}
        for ts in grp["themes"]:
            for t in ts:
                cnt[t] = cnt.get(t, 0) + 1
        theme_cnt[d] = cnt
    def _theme_n(row):
        ts = theme_of(row["reason"])
        if not ts:
            return np.nan
        return max([theme_cnt.get(row["date"], {}).get(t, 1) for t in ts])
    m["theme_n"] = m.apply(_theme_n, axis=1)

    out = []
    layers = [
        ("A 全样本（上界·不可实现）", m),
        ("B 剔除一字板（主口径·可实现）", m[~m["is_yiziban"]]),
        ("C 剔除全部涨停", m[~m["is_limitup"]]),
        ("D1 热门题材(当日>=3只)", m[(m["theme_n"] >= 3) & (~m["is_yiziban"])]),
        ("D2 冷门题材(当日仅1只)", m[(m["theme_n"] == 1) & (~m["is_yiziban"])]),
    ]
    for label, sub in layers:
        if sub.empty:
            out.append({"layer": label, "n": 0})
            continue
        rec = {"layer": label, "n": len(sub),
               "n_days": sub["date"].nunique(),
               "yiziban_pct": round(sub["is_yiziban"].mean() * 100, 1)}
        for n in horizons:
            c = f"fwd{n}"
            s = sub.dropna(subset=[c])
            if s.empty:
                continue
            # 逐日配对：热点组当日均值 vs 全市场当日均值
            gg = s.groupby("date")[c].mean().to_frame("hot")
            gg = gg.join(bench[[c]].rename(columns={c: "mkt"})).dropna()
            nn, md, tv, pv = paired_ttest(gg["hot"].values, gg["mkt"].values)
            rec[f"fwd{n}_mean"] = round(s[c].mean() * 100, 3)
            rec[f"fwd{n}_excess"] = round(md * 100, 3)     # 池内超额（pp/期）
            rec[f"fwd{n}_t"] = round(tv, 3) if tv == tv else None
            rec[f"fwd{n}_p"] = round(pv, 5) if pv == pv else None
            rec[f"fwd{n}_win"] = round((gg["hot"].values > gg["mkt"].values).mean() * 100, 1)
            rec[f"fwd{n}_ndays"] = nn
        out.append(rec)
    return pd.DataFrame(out), m


# ---------------------------------------------------------------- 5. 主流程

def main():
    ap = argparse.ArgumentParser(description="同花顺热点 audit-only 透镜")
    ap.add_argument("--days", type=int, default=120, help="回溯自然日数")
    ap.add_argument("--horizons", default="1,3,5", help="持有期，逗号分隔")
    ap.add_argument("--end", default=None, help="结束日 YYYYMMDD，默认今天")
    a = ap.parse_args()
    horizons = tuple(int(x) for x in a.horizons.split(",") if x.strip())
    os.makedirs(OUTDIR, exist_ok=True)

    print("=== 同花顺热点 audit-only 透镜 ===")
    print("⚠️ 本脚本只写 output/，不进主链\n")

    print("[1/4] 读面板…")
    panel = load_panel()
    trade_days = set(panel["date"].unique())
    print(f"  面板 {panel.shape[0]:,} 行 / {panel['code'].nunique()} 只 / "
          f"{panel['date'].min()}~{panel['date'].max()}")

    print(f"\n[2/4] 拉热点（最近 {a.days} 自然日内的交易日）…")
    hot = fetch_hot_range(a.days, trade_days, a.end)
    print(f"  ✅ {len(hot)} 条 / {hot['date'].nunique()} 个交易日 / "
          f"{hot['date'].min()}~{hot['date'].max()}")

    print("\n[3/4] 构建前向收益…")
    px = build_forward(panel, horizons)
    # 只保留能算全 horizon 的样本
    fwdc = [f"fwd{n}" for n in horizons]
    px = px.dropna(subset=["open_t1"] + fwdc, how="all")
    print(f"  可计算样本 {len(px):,} 行")

    print("\n[4/5] Q1 追涨：涨停股本身的前向收益…")
    fwdc = [f"fwd{n}" for n in horizons]
    bench = px[~px["is_yiziban"]].groupby("date")[fwdc].mean()   # 统一基准
    res, merged = analyze(hot, px, horizons, bench=bench)
    print(f"\n{res.to_string(index=False)}")

    print("\n[5/5] Q2/Q3…")
    lc = analyze_theme_lifecycle(hot, px, bench, horizons)
    print("\n--- Q2 题材生命周期（剔除一字板）---")
    print(lc.to_string(index=False))
    sp = analyze_industry_spillover(hot, px, bench, horizons)
    print("\n--- Q3 行业扩散：涨停家数 → 该行业非涨停跟风股 ---")
    print(sp.to_string(index=False))

    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    csv1 = os.path.join(OUTDIR, f"ths_hot_lens_result_{stamp}.csv")
    res.to_csv(csv1, index=False, encoding="utf-8-sig")
    csv3 = os.path.join(OUTDIR, f"ths_hot_lens_lifecycle_{stamp}.csv")
    lc.to_csv(csv3, index=False, encoding="utf-8-sig")
    csv4 = os.path.join(OUTDIR, f"ths_hot_lens_spillover_{stamp}.csv")
    sp.to_csv(csv4, index=False, encoding="utf-8-sig")

    # 题材热度 TOP
    hot2 = hot.copy()
    hot2["themes"] = hot2["reason"].map(theme_of)
    tc = {}
    for ts in hot2["themes"]:
        for t in ts:
            tc[t] = tc.get(t, 0) + 1
    top_themes = pd.DataFrame(sorted(tc.items(), key=lambda x: -x[1])[:30],
                              columns=["题材", "出现次数"])
    csv2 = os.path.join(OUTDIR, f"ths_hot_lens_themes_{stamp}.csv")
    top_themes.to_csv(csv2, index=False, encoding="utf-8-sig")

    print(f"\n近 {hot['date'].nunique()} 个交易日题材词频 TOP15：")
    print(top_themes.head(15).to_string(index=False))

    print(f"\n产物：\n  {csv1}\n  {csv2}")
    print("\n⚠️ audit-only：以上不构成进主链的依据。晋升需单独决策 + Kaka 确认。")
    return res


if __name__ == "__main__":
    try:
        main()
    except LensError as e:
        print(f"\n❌ 透镜失败（不影响主链）: {e}")
        sys.exit(2)
