#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pkg/minute/fingerprint.py — 日内指纹 + 吸筹期前窗聚合
====================================================
设计纪律（来自本项目已验证的方法论，违反其一结论即不可信）：

① **只用固定时点，不用日内极值构造收益指标。**
   "低点→收盘涨幅"数学上恒 ≥ 0（收盘价永远 ≥ 当日最低价），那是恒真式不是发现。
   故所有 `ret_*` 一律是「固定时刻收盘价之比」。
   ※ 例外说明：`close_loc` / `pullback_from_high` 确实用到当日高低点，
     但它们不是收益主张，而是【T 日收盘时即可观测的状态量】，
     且不用于计算任何可交易收益 —— 这是允许的，别与上面的禁令混淆。

② **前窗聚合必须严格因果**：`window_features()` 在 T 日给出的值只用到
   [T-W, T-1] 的 bar（内部 `.shift(1)`），不含 T 日自身。

③ **amount 不可用**（缺失 ~97%，见 reader 文档）。故 VWAP 用 **vol 加权典型价**
   `(H+L+C)/3` 代理，不叫 vwap，叫 `vwap_proxy`，避免与真 VWAP 混淆。

④ **`up_dn_vol` 是涨幅马甲**（与当日涨幅 Spearman ≈ +0.74，2026-09-18 实测）。
   保留它只为做对照，报告里必须标注；不要把它当独立信号。

输出两族列：
  d_*  逐日指纹（T 日收盘可得）
  w_*  前 W 日聚合（T 日开盘前可得）
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import reader as R

# 上午 8 根（idx 0..7），下午 8 根（idx 8..15）
N_AM = 8


def daily_fingerprint(bars: pd.DataFrame) -> pd.DataFrame:
    """
    (code, date, bar) 长表 -> 逐日指纹。
    返回 index=(trade_date, ts_code) 的宽表，列名以 d_ 开头。
    """
    if bars.empty:
        return pd.DataFrame()

    idx = ["trade_date", "ts_code"]
    piv = {}
    for f in ("open", "high", "low", "close", "vol"):
        piv[f] = bars.pivot_table(index=idx, columns="bar_idx", values=f,
                                  aggfunc="last").sort_index()
    # 对齐列（个别日可能缺根，但 min_bars 已过滤；仍统一补 0..15）
    cols = list(range(R.BARS_PER_DAY))
    o = piv["open"].reindex(columns=cols)
    h = piv["high"].reindex(columns=cols)
    l = piv["low"].reindex(columns=cols)
    c = piv["close"].reindex(columns=cols)
    v = piv["vol"].reindex(columns=cols).fillna(0.0)

    O = o.to_numpy(dtype=float)
    H = h.to_numpy(dtype=float)
    L = l.to_numpy(dtype=float)
    C = c.to_numpy(dtype=float)
    V = v.to_numpy(dtype=float)

    eps = 1e-12
    res = pd.DataFrame(index=c.index)

    # ---------- 固定时点收益 ----------
    res["d_ret_day"] = C[:, -1] / (O[:, 0] + eps) - 1.0
    res["d_ret_open30"] = C[:, 1] / (O[:, 0] + eps) - 1.0          # 09:30→10:00
    res["d_ret_am"] = C[:, N_AM - 1] / (O[:, 0] + eps) - 1.0       # 09:30→11:30
    res["d_ret_pm"] = C[:, -1] / (C[:, N_AM - 1] + eps) - 1.0      # 11:30→15:00
    res["d_ret_tail30"] = C[:, -1] / (C[:, -3] + eps) - 1.0        # 14:30→15:00
    res["d_ret_mid"] = C[:, 11] / (C[:, 3] + eps) - 1.0            # 10:00→14:00
    res["d_ret_open15"] = C[:, 0] / (O[:, 0] + eps) - 1.0          # 首根
    res["d_ret_last15"] = C[:, -1] / (C[:, -2] + eps) - 1.0        # 末根

    # ---------- 量能分布（"资金何时介入"的核心） ----------
    Vsum = V.sum(axis=1)
    safe = Vsum > 0
    Vs = np.where(safe, Vsum, 1.0)
    res["d_vol_sum"] = Vsum
    res["d_vol_share_open30"] = (V[:, :2].sum(axis=1) / Vs)
    res["d_vol_share_am"] = (V[:, :N_AM].sum(axis=1) / Vs)
    res["d_vol_share_tail30"] = (V[:, -2:].sum(axis=1) / Vs)
    res["d_vol_share_last15"] = (V[:, -1] / Vs)
    res["d_max_bar_vol_share"] = (V.max(axis=1) / Vs)
    res["d_vol_hhi"] = ((V / Vs[:, None]) ** 2).sum(axis=1)

    bars_i = np.arange(R.BARS_PER_DAY, dtype=float)
    # 成交量时间重心：0=全部集中在首根，1=全部集中在末根
    res["d_vol_time_centroid"] = (V * bars_i).sum(axis=1) / Vs / (R.BARS_PER_DAY - 1)
    with np.errstate(invalid="ignore"):
        res["d_vmax_bar_idx"] = np.nan
        res.loc[safe, "d_vmax_bar_idx"] = V[safe].argmax(axis=1) / (R.BARS_PER_DAY - 1)
        res.loc[safe, "d_high_bar_idx"] = np.nan_to_num(H[safe].argmax(axis=1)) / (R.BARS_PER_DAY - 1)
        res.loc[safe, "d_low_bar_idx"] = np.nan_to_num(L[safe].argmin(axis=1)) / (R.BARS_PER_DAY - 1)

    # ---------- 价格位置 / 波动 ----------
    Hm, Lm = H.max(axis=1), L.min(axis=1)
    tp = (H + L + C) / 3.0                                        # 典型价
    vwap_proxy = (tp * V).sum(axis=1) / Vs
    res["d_vwap_proxy"] = vwap_proxy
    res["d_vwap_dev"] = C[:, -1] / (vwap_proxy + eps) - 1.0        # 收盘 vs 均价
    res["d_close_loc"] = (C[:, -1] - Lm) / (Hm - Lm + eps)         # 收盘在日内区间位置
    res["d_pullback_from_high"] = C[:, -1] / (Hm + eps) - 1.0       # ≤0
    res["d_range_pct"] = (Hm - Lm) / (vwap_proxy + eps)
    res["d_range_over_open"] = (Hm - Lm) / (O[:, 0] + eps)
    res["d_open_pos"] = (O[:, 0] - Lm) / (Hm - Lm + eps)           # 开盘在日内区间位置

    br = np.diff(C, axis=1) / (C[:, :-1] + eps)                    # 15 个逐根收益
    res["d_intraday_vol"] = np.nanstd(br, axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        a, b = br[:, :-1], br[:, 1:]
        ma, mb = np.nanmean(a, axis=1), np.nanmean(b, axis=1)
        ca = a - ma[:, None]
        cb = b - mb[:, None]
        denom = np.sqrt((ca ** 2).sum(axis=1) * (cb ** 2).sum(axis=1))
        res["d_bar_ret_ac1"] = np.where(denom > eps, (ca * cb).sum(axis=1) / denom, np.nan)

    # 逐根收益的方向与量：上涨根量 / 下跌根量（涨幅马甲，见模块顶部④）
    up = br > 0
    dn = br < 0
    vup = (V[:, 1:] * up).sum(axis=1)
    vdn = (V[:, 1:] * dn).sum(axis=1)
    res["d_up_dn_vol"] = vup / (vdn + eps)
    res["d_up_bar_frac"] = up.mean(axis=1)

    # 日内价格的线性趋势斜率（对 bar 序号回归，normalize 后无量纲）
    y = np.where(np.isfinite(C), C, np.nan)
    yc = y - np.nanmean(y, axis=1)[:, None]
    xw = bars_i - bars_i.mean()
    res["d_trend_slope"] = np.nansum(yc * xw, axis=1) / (np.sum(xw ** 2) + eps) \
        / (vwap_proxy + eps)

    # 上午高点是否已出现 + 收盘是否回吐（"冲高回落"形态，纯 T 收盘可观测）
    res["d_am_high_flag"] = (np.nan_to_num(H[:, :N_AM].max(axis=1))
                             >= Hm - eps).astype(float)
    res["d_ret_am_then_pm"] = res["d_ret_pm"] - res["d_ret_am"]

    return res


# ---------------------------------------------------------------- 前窗聚合
# 需要做「窗口均值」的列
_WINSOR = 0.01     # 逐日指纹的横截面极值压缩，防止单日异常值主导窗口均值


def _slope_weights(n: int) -> np.ndarray:
    """OLS 斜率 = w·y，w 与窗口内容无关 ⇒ 可复用同一权重做加权滚动和。"""
    w = _W_CACHE.get(n)
    if w is None:
        i = np.arange(n, dtype=float)
        ic = i - i.mean()
        w = ic / (ic ** 2).sum()
        _W_CACHE[n] = w
    return w


_W_CACHE: dict[int, np.ndarray] = {}


def window_features(fp: pd.DataFrame, window: int = 20,
                    min_obs: int | None = None) -> pd.DataFrame:
    """
    把逐日指纹聚合成「T 日开盘前可得」的前窗特征（严格只用 [T-W, T-1]）。

    返回 index=(trade_date, ts_code)（T 的候选日），列名以 w{window}_ 开头。
    min_obs：窗口内至少要有这么多天有效指纹，否则该行整体为 NaN。
             默认按窗口自适应（60%），且必须 <= window（pandas 会直接报错）。
    """
    if fp.empty or window < 2:
        return pd.DataFrame()

    # ⚠️ min_obs 必须 <= window，否则 rolling 构造时 pandas 直接 ValueError。
    #    曾因默认值写成固定 12、而 --window-alt 用 10 而中断。
    if min_obs is None:
        min_obs = max(2, int(round(window * 0.6)))
    min_obs = int(min( max(min_obs, 2), window))

    d = fp.sort_index()
    dates = d.index.get_level_values(0).unique().sort_values()
    codes = d.index.get_level_values(1).unique()

    wide = {col: d[col].unstack("ts_code").reindex(index=dates, columns=codes)
            for col in d.columns}

    def roll_mean(x):
        # 关键：先滚动再 shift(1) —— 保证 T 日不含 T 日自身
        return x.rolling(window, min_periods=min_obs).mean().shift(1)

    def roll_std(x):
        return x.rolling(window, min_periods=min_obs).std().shift(1)

    def roll_slope(x):
        # ⚠️ rolling.apply 在窗口未满（min_periods<window）时传入的是【变长】数组，
        #    权重必须按实际长度现算，否则 shapes not aligned 直接报错（踩过）。
        def f(y):
            if len(y) < 2 or not np.isfinite(y).all():
                return np.nan
            return float(np.dot(_slope_weights(len(y)), y))
        return x.rolling(window, min_periods=min_obs).apply(f, raw=True).shift(1)

    out: dict[str, pd.DataFrame] = {}
    pf = f"w{window}_"

    # ---- 水平量：均值
    for col in ["d_vol_time_centroid", "d_vol_hhi", "d_max_bar_vol_share",
                "d_vol_share_tail30", "d_vol_share_am", "d_close_loc",
                "d_vwap_dev", "d_range_pct", "d_up_bar_frac", "d_trend_slope"]:
        if col in wide:
            out[pf + col[2:] + "_mean"] = roll_mean(wide[col])

    # ---- 稳定性：方差
    for col in ["d_vwap_dev", "d_close_loc"]:
        if col in wide:
            out[pf + col[2:] + "_std"] = roll_std(wide[col])

    # ---- 趋势：斜率（资金介入时点/量能集中度是否在演变）
    for col in ["d_vol_time_centroid", "d_vol_hhi", "d_close_loc",
                "d_vol_share_tail30", "d_range_pct"]:
        if col in wide:
            out[pf + col[2:] + "_slope"] = roll_slope(wide[col])

    # ---- 方向占比（吸筹期是否"涨的天数多"）
    if "d_ret_day" in wide:
        up = (wide["d_ret_day"] > 0).astype(float)
        out[pf + "frac_up_days"] = roll_mean(up)
        out[pf + "ret_day_mean"] = roll_mean(wide["d_ret_day"])
        out[pf + "ret_day_abs_mean"] = roll_mean(wide["d_ret_day"].abs())

    # ---- 量能转放：近 5 日均量 / 窗口均量（>1 = 量能正在放大）
    if "d_vol_sum" in wide:
        vs = wide["d_vol_sum"]
        base = vs.rolling(window, min_periods=min_obs).mean().shift(1)
        recent = vs.rolling(5, min_periods=3).mean().shift(1)
        out[pf + "vol_expansion"] = recent / (base + 1e-9)

    res = pd.concat(out, axis=1) if out else pd.DataFrame()
    if res.empty:
        return res

    # 显式构造 MultiIndex，不用 DataFrame.stack()：
    # pandas 3.0 改了 stack 的默认行为（dropna/future_stack），跨版本不可靠。
    # ⚠️ 注意维数：out[f] 的形状是 (交易日 × 股票)，特征名在 dict 的 key 上，
    #    不在列上。故要先堆成 3D (date, code, feat) 再 reshape（踩过）。
    # 保留「部分列 NaN」的行（某些特征缺但该行仍可用），只丢全 NaN 行。
    names = list(out)
    if not names:
        return pd.DataFrame()
    ref = out[names[0]]
    arr = np.stack([out[f].to_numpy(dtype=float) for f in names], axis=-1)
    # ⚠️ 不要用 res.columns 当 codes：pd.concat(dict, axis=1) 会把 dict 的 key
    #    变成列的【多层索引】，res.columns 实际是 (特征, 代码) 的组合（踩过）。
    mi = pd.MultiIndex.from_product([ref.index, ref.columns],
                                    names=["trade_date", "ts_code"])
    flat = pd.DataFrame(arr.reshape(-1, len(names)), index=mi, columns=names)
    return flat.dropna(how="all")
