#!/usr/bin/env python
"""新指标增量检验：多周期 MACD 与 ADX/+DI 是否给选股系统带来横截面增量？

背景（2026-09-05）：Kaka 从抖音拿到「TradingView 十大指标」清单。经先验评估，
其中 8 项与现有特征共线或是纯择时信号，只有两项值得实测：
  ① 多周期 MACD（更高周期 MACD 金死叉状态）—— 与已验证的 macd_trend 同源但多一维
  ② ADX + DI（趋势强度）—— 与趋势「方向」类特征正交，我方特征库无

**设计要点（对齐项目铁律）**
  · 布局统一「行=日期、列=股票」，从根上规避 axis=0/1 踩坑（铁律 17）
  · 分组一律**绝对阈值**，禁用横截面分位数（= 前视，铁律 2）
  · 因变量 = T+1 开盘买 → T+H 收盘卖的**池内超额**（个股 − 当日池内其余），不是绝对收益
  · 闸门 = 留一法（逐日剔除，提升须全正）+ 日聚类 t + 共线检查
  · 全部特征带**取值范围断言**（_sanity），越界直接 RuntimeError

用法：
    ./.venv/bin/python indicator_incremental_test.py
    ./.venv/bin/python indicator_incremental_test.py --h 4 --days 500
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

OUT_JSON = Path("data/indicator_incremental_test.json")
PICKS_CSV = Path("data/rec_backfill_post_defcon.csv")
PANEL = Path("data/all_a/panel_long.parquet")


# ---------------------------------------------------------------- 数据装载

def load_panel(days: int, picks_dates: set[str]) -> dict[str, pd.DataFrame]:
    """返回行=日期、列=股票的 OHLC 宽表。"""
    d = pd.read_parquet(PANEL)
    from universe import CANDIDATE_TS_CODES

    d = d[d["ts_code"].isin(CANDIDATE_TS_CODES)].copy()
    d["date"] = pd.to_datetime(d["date"].astype(str), format="%Y%m%d", errors="coerce")
    d = d.dropna(subset=["date"])
    # 只保留评估日附近的窗口（特征需要 ~150 日预热）
    dates = sorted(picks_dates)
    start = pd.to_datetime(dates[0]) - pd.Timedelta(days=280)
    end = pd.to_datetime(dates[-1]) + pd.Timedelta(days=15)
    d = d[(d["date"] >= start) & (d["date"] <= end)]

    out = {}
    for col in ["open", "high", "low", "close"]:
        w = d.pivot_table(index="date", columns="ts_code", values=col, aggfunc="last")
        out[col] = w.sort_index()
        # 铁律：宽表必须非空且形状一致
        assert w.shape[0] > 100, f"{col} 宽表行数异常: {w.shape}"
    common = out["close"].columns
    for k in out:
        out[k] = out[k][common]
    return out


# ---------------------------------------------------------------- 特征构造

def _sanity(name: str, w: pd.DataFrame, lo: float, hi: float, max_nan_ratio: float = 0.6):
    """取值范围断言：中枢必须落在常识区间，否则静默算错无人发现（铁律 17）。"""
    med = float(np.nanmedian(w.values))
    nan_ratio = float(np.isnan(w.values).mean())
    ok = (lo <= med <= hi) and (nan_ratio <= max_nan_ratio)
    if not ok:
        raise RuntimeError(
            f"_sanity 失败: {name} median={med:.4f} 期望[{lo},{hi}] nan={nan_ratio:.1%}"
        )
    print(f"  _sanity {name:16s} median={med:8.4f} nan={nan_ratio:5.1%} ✅")


def compute_adx(o: dict[str, pd.DataFrame], n: int = 14) -> dict[str, pd.DataFrame]:
    """Wilder ADX / +DI / -DI。行=日期。"""
    h, l, c = o["high"], o["low"], o["close"]
    pc = c.shift(1)                       # 沿日期（行）移动
    ph, pl = h.shift(1), l.shift(1)

    # True Range = 三者逐元素最大值（fmax 忽略 NaN，避免停牌日污染整列）
    tr = pd.DataFrame(
        np.fmax.reduce([(h - l).values, (h - pc).abs().values, (l - pc).abs().values]),
        index=h.index, columns=h.columns,
    )

    up = h - ph
    dn = pl - l
    plus_dm = pd.DataFrame(
        np.where((up > dn) & (up > 0), up, 0.0), index=h.index, columns=h.columns
    )
    minus_dm = pd.DataFrame(
        np.where((dn > up) & (dn > 0), dn, 0.0), index=h.index, columns=h.columns
    )

    a = 1.0 / n
    atr = tr.ewm(alpha=a, adjust=False).mean()
    pdi = 100 * plus_dm.ewm(alpha=a, adjust=False).mean() / atr.replace(0, np.nan)
    mdi = 100 * minus_dm.ewm(alpha=a, adjust=False).mean() / atr.replace(0, np.nan)
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    adx = dx.ewm(alpha=a, adjust=False).mean()

    _sanity("adx14", adx, 5, 60)
    _sanity("pdi14", pdi, 5, 60)
    return {"adx14": adx, "pdi14": pdi, "mdi14": mdi, "di_spread": pdi - mdi}


def _macd_hist(close_w: pd.DataFrame, fast=12, slow=26, sig=9) -> tuple:
    ema_f = close_w.ewm(span=fast, adjust=False).mean()
    ema_s = close_w.ewm(span=slow, adjust=False).mean()
    macd = ema_f - ema_s
    signal = macd.ewm(span=sig, adjust=False).mean()
    return macd, signal, macd - signal


def _encode_trend(macd: pd.DataFrame, signal: pd.DataFrame) -> pd.DataFrame:
    """与 add_technical_indicators.compute_macd_trend 完全一致的编码，保证可比。"""
    t = pd.DataFrame(0.0, index=macd.index, columns=macd.columns)
    t[(macd > 0) & (macd > signal)] = 2
    t[(macd <= 0) | (macd <= signal)] = 0
    t[(macd > signal) & (macd <= 0)] = 1
    t[(macd < signal) & (macd > 0)] = -1
    t[(macd < 0) & (macd < signal)] = -2
    return t


def compute_macd_features(o: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """日线 macd_trend（对照）+ 周线 macd_mtf_state（新）。

    周线构造：每 5 个交易日取该周最后一根 close 合成周 bar，算 MACD 后
    **shift(1)** 对齐到日频——周线 MACD 在周五收盘后才确定，周六（下一交易日）才可用，
    绝不能让 T 日看到当周未完成的数据（前视）。
    """
    c = o["close"]
    m_d, s_d, _ = _macd_hist(c)
    macd_trend = _encode_trend(m_d, s_d)

    wk = c.resample("W-FRI").last().dropna(how="all")
    m_w, s_w, _ = _macd_hist(wk)
    hist_w = (m_w - s_w).shift(1)                    # 周线值下一周才可用
    cross_w = np.sign(m_w - s_w).diff().shift(1)     # 金叉=+2 / 死叉=-2
    # 回对齐到日频（ffill = 该周内沿用上一周已确定的值）
    hist_d = hist_w.reindex(c.index, method="ffill")
    cross_d = cross_w.reindex(c.index, method="ffill")

    state = pd.DataFrame(0.0, index=c.index, columns=c.columns)
    state[hist_d > 0] = 1
    state[(hist_d > 0) & (cross_d > 0)] = 2
    state[hist_d < 0] = -1
    state[(hist_d < 0) & (cross_d < 0)] = -2

    _sanity("macd_trend(日)", macd_trend, -2, 2)
    _sanity("macd_mtf_state(周)", state, -2, 2)
    return {"macd_trend": macd_trend, "macd_mtf_state": state}


def compute_vol(o: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    r = o["close"].pct_change()
    vol60 = r.rolling(60).std() * np.sqrt(252)
    _sanity("vol_60d", vol60, 0.1, 1.2)
    return {"vol_60d": vol60}


# ---------------------------------------------------------------- 前向收益

def forward_excess(o: dict[str, pd.DataFrame], h: int) -> pd.DataFrame:
    """T+1 开盘买 → T+H 收盘卖的收益；再减当日池内其余均值 = 池内超额。"""
    op, cl = o["open"], o["close"]
    buy = op.shift(-1)                 # T+1 开盘
    sell = cl.shift(-(1 + h))          # T+1 起第 H 个交易日收盘
    ret = sell / buy - 1.0
    ret = ret.replace([np.inf, -np.inf], np.nan)
    # 池内超额 = 个股 − 当日「其余」均值。
    # 注意：DataFrame 直接减 Series 会沿**列**对齐（列是股票、Series 索引是日期）
    # → 静默全 NaN。这里走 numpy，绕开对齐陷阱。
    R = ret.values
    valid = ~np.isnan(R)
    n_valid = valid.sum(axis=1, keepdims=True)
    sum_valid = np.nansum(R, axis=1, keepdims=True)
    own = np.where(valid, R, 0.0)
    denom = np.maximum(n_valid - valid.astype(float), 1.0)   # 有效元素减自身
    other_mean = (sum_valid - own) / denom
    ex = pd.DataFrame(R - other_mean, index=ret.index, columns=ret.columns)
    assert np.isfinite(ex.values[~np.isnan(ex.values)]).all()
    _sanity(f"fwd_excess_T+{h}", ex, -0.05, 0.05)
    return ex


# ---------------------------------------------------------------- 检验

def daily_ic(feat: pd.DataFrame, ex: pd.DataFrame) -> pd.Series:
    """每日横截面 Spearman IC。"""
    out = {}
    for dt in ex.index:
        f = feat.loc[dt]
        y = ex.loc[dt]
        m = f.notna() & y.notna()
        if m.sum() < 20:
            continue
        rho, _ = stats.spearmanr(f[m], y[m])
        out[dt] = rho
    return pd.Series(out)


def loo_paired(diffs: pd.Series) -> tuple[float, float, float]:
    """配对差值序列的留一法 + t。返回 (mean_bp, t, loo_min_bp)。"""
    v = diffs.dropna().values
    if len(v) < 10:
        return float("nan"), float("nan"), float("nan")
    t = float(stats.ttest_1samp(v, 0).statistic)
    tot = v.sum()
    loo = (tot - v) / (len(v) - 1)
    return float(v.mean() * 1e4), t, float(loo.min() * 1e4)


def topn_internal_test(feats, ex, picks_csv: Path, h: int):
    """在**已选出的 Top10 内部**用新特征再分层——这才是系统真实可用的增量场景。

    （全池横截面 IC 是必要条件，不是充分条件：系统只从 Top10 里买。）
    另加 vol_60d 中性化双重排序：检验 ADX 效应是否只是波动率的影子。
    """
    p = pd.read_csv(picks_csv, usecols=["trade_date", "ts_code", "rank_today_v3"],
                    dtype={"trade_date": str})
    p = p[p["rank_today_v3"] <= 10]
    p["dt"] = pd.to_datetime(p["trade_date"], format="%Y%m%d", errors="coerce")
    p = p.dropna(subset=["dt"])

    out = {}
    for name in ["adx14", "di_spread", "macd_mtf_state"]:
        f = feats[name]
        rows = []
        for dt, g in p.groupby("dt"):
            if dt not in f.index or dt not in ex.index:
                continue
            codes = [c for c in g["ts_code"] if c in f.columns]
            if len(codes) < 6:
                continue
            fv = f.loc[dt, codes].astype(float)
            yv = ex.loc[dt, codes].astype(float)
            m = fv.notna() & yv.notna()
            fv, yv = fv[m], yv[m]
            if len(fv) < 6:
                continue
            # 特征最高的 3 只 vs 最低的 3 只（贴近实际：从 10 只里再挑一半）
            k = max(2, len(fv) // 3)
            hi = yv[fv.nlargest(k).index].mean()
            lo = yv[fv.nsmallest(k).index].mean()
            rows.append({"dt": dt, "diff": hi - lo})
        s = pd.Series([r["diff"] for r in rows], index=[r["dt"] for r in rows])
        mean_bp, t, loo_min = loo_paired(s)
        out[f"{name}_top_hi_vs_lo"] = {
            "mean_bp": mean_bp, "t": t, "loo_min_bp": loo_min, "n_days": int(len(s)),
            "gate_pass": bool(loo_min > 0 and t > 2.0),
        }
        print(f"  Top10内 {name:16s} 高3-低3: {mean_bp:+7.1f} bp/期  t={t:+5.2f} "
              f"留一最差 {loo_min:+7.1f}  n={len(s)} → "
              f"{'✅过闸' if out[f'{name}_top_hi_vs_lo']['gate_pass'] else '❌不过闸'}")

    # vol_60d 中性化：先按波动绝对阈值分 3 层，层内再看 ADX≥25 的效应
    adx, vol = feats["adx14"], feats["vol_60d"]
    bands = [(0, 0.45), (0.45, 0.6), (0.6, 9)]
    print("\n  vol_60d 中性化后 ADX≥25 效应（层内 高−低，bp/期）:")
    for lo_b, hi_b in bands:
        rows = []
        for dt in ex.index:
            if dt not in adx.index:
                continue
            a, v, y = adx.loc[dt], vol.loc[dt], ex.loc[dt]
            m = a.notna() & v.notna() & y.notna() & (v >= lo_b) & (v < hi_b)
            if m.sum() < 20:
                continue
            a, y = a[m], y[m]
            up = y[a >= 25]
            dn = y[a < 25]
            if len(up) < 5 or len(dn) < 5:
                continue
            rows.append(up.mean() - dn.mean())
        s = pd.Series(rows)
        mean_bp, t, loo_min = loo_paired(s)
        out[f"adx25_within_vol[{lo_b},{hi_b})"] = {
            "mean_bp": mean_bp, "t": t, "loo_min_bp": loo_min, "n_days": int(len(s)),
            "gate_pass": bool(loo_min > 0 and t > 2.0),
        }
        print(f"    vol∈[{lo_b},{hi_b}): {mean_bp:+7.1f} bp  t={t:+5.2f} "
              f"留一最差 {loo_min:+7.1f}  n={len(s)} → "
              f"{'✅过闸' if out[f'adx25_within_vol[{lo_b},{hi_b})']['gate_pass'] else '❌不过闸'}")
    return out


def cross_section_corr(a: pd.DataFrame, b: pd.DataFrame) -> float:
    """两特征的日均横截面相关系数（共线检查）。"""
    vals = []
    for dt in a.index:
        x, y = a.loc[dt], b.loc[dt]
        m = x.notna() & y.notna()
        if m.sum() < 20:
            continue
        vals.append(np.corrcoef(x[m], y[m])[0, 1])
    return float(np.nanmean(vals))


def loo_generic(ic: pd.Series) -> tuple[float, float]:
    """留一法：逐日剔除后重算 IC 均值，返回 (最差值, 最好值)。"""
    v = ic.dropna().values
    if len(v) < 10:
        return float("nan"), float("nan")
    tot = v.sum()
    means = (tot - v) / (len(v) - 1)
    return float(means.min()), float(means.max())


def group_report(feat: pd.DataFrame, ex: pd.DataFrame, name: str,
                 thresholds: list[float] | None) -> pd.DataFrame:
    """按绝对阈值分组（离散特征用其唯一值）看池内超额单调性。"""
    rows = []
    if thresholds is None:
        buckets = sorted([v for v in np.unique(feat.values) if not pd.isna(v)])
        masks = [(f"state={int(b)}", feat == b) for b in buckets]
    else:
        edges = thresholds
        masks = []
        for i in range(len(edges) - 1):
            lo, hi = edges[i], edges[i + 1]
            m = (feat >= lo) & (feat < hi)
            masks.append((f"[{lo},{hi})", m))
        masks.append((f">={edges[-1]}", feat >= edges[-1]))

    for label, m in masks:
        vals = ex[m].stack()
        vals = vals.replace([np.inf, -np.inf], np.nan).dropna()
        if len(vals) < 200:
            continue
        rows.append({
            "group": label, "n": len(vals),
            "excess_bp": vals.mean() * 1e4,
            "t": stats.ttest_1samp(vals, 0).statistic,
        })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- 主流程

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--h", type=int, default=4, help="持有期（默认 4 = 已验证最优 T+4）")
    ap.add_argument("--days", type=int, default=500)
    args = ap.parse_args()

    picks = pd.read_csv(PICKS_CSV, usecols=["trade_date"], dtype=str)
    picks_dates = sorted(set(picks["trade_date"].dropna()))
    print(f"评估日 {len(picks_dates)} 天：{picks_dates[0]} ~ {picks_dates[-1]}，持有期 T+{args.h}")

    print("\n[1/4] 装载面板 …")
    o = load_panel(args.days, picks_dates)
    print(f"  宽表 {o['close'].shape}（行=日期 列=股票）")

    print("\n[2/4] 构造特征 …")
    feats = {}
    feats.update(compute_adx(o))
    feats.update(compute_macd_features(o))
    feats.update(compute_vol(o))

    print("\n[3/4] 前向池内超额 …")
    ex = forward_excess(o, args.h)
    ex = ex.loc[[d for d in ex.index if d.strftime("%Y%m%d") in set(picks_dates)]]

    print("\n[4/4] 检验 …")
    targets = {
        "adx14": [0, 15, 20, 25, 35],
        "di_spread": None,
        "macd_mtf_state": None,
        "macd_trend": None,
        "vol_60d": [0, 0.3, 0.45, 0.6],
    }
    summary, detail = {}, {}
    for name, thr in targets.items():
        ic = daily_ic(feats[name], ex)
        n = len(ic)
        mean = float(ic.mean())
        tval = float(stats.ttest_1samp(ic.dropna(), 0).statistic)
        lo, hi = loo_generic(ic)
        g = group_report(feats[name], ex, name, thr)
        summary[name] = {
            "ic_mean": mean, "ic_t": tval, "n_days": n,
            "ic_pos_ratio": float((ic > 0).mean()),
            "loo_min": lo, "loo_max": hi,
            "gate_pass": bool(lo > 0 and tval > 2.0),
        }
        detail[name] = {"groups": g.to_dict("records"),
                        "corr_macd_trend": None, "corr_vol60": None}
        print(f"\n  {name}: IC={mean:+.4f} t={tval:+.2f} 正比例={summary[name]['ic_pos_ratio']:.1%} "
              f"留一[{lo:+.4f},{hi:+.4f}] → {'✅过闸' if summary[name]['gate_pass'] else '❌不过闸'}")
        print(g.to_string(index=False, float_format=lambda x: f"{x:8.3f}"))

    print("\n  共线检查（日均横截面相关）:")
    for name in ["adx14", "di_spread", "macd_mtf_state", "vol_60d"]:
        c1 = cross_section_corr(feats[name], feats["macd_trend"])
        c2 = cross_section_corr(feats[name], feats["vol_60d"])
        detail[name]["corr_macd_trend"] = c1
        detail[name]["corr_vol60"] = c2
        flag = "⚠️共线" if max(abs(c1), abs(c2)) >= 0.7 else ""
        print(f"    {name:16s} vs macd_trend {c1:+.3f} | vs vol_60d {c2:+.3f}  {flag}")

    if not OUT_JSON.parent.exists():
        OUT_JSON.parent.mkdir(parents=True)
    topn = topn_internal_test(feats, ex, PICKS_CSV, args.h)

    OUT_JSON.write_text(json.dumps(
        {"h": args.h, "n_days": len(picks_dates), "summary": summary,
         "detail": detail, "topn_internal": topn},
        ensure_ascii=False, indent=2, default=float))
    print(f"\n→ {OUT_JSON}")


if __name__ == "__main__":
    main()
