# -*- coding: utf-8 -*-
"""TV 热门指标（日线 OHLC，audit-only）。

公式对齐社区常用实现，不是 TradingView 付费脚本原文：
- Squeeze：布林(20,2) vs 肯特纳(20, 1.5·ATR)，动量用 LazyBear 中轴差的 linreg
- SuperTrend：Kivanc 口径 ATR(10)×3
- WaveTrend：LazyBear n1=10 / n2=21
- Williams VIX Fix：ChrisMoody 人造 VIX + 布林/分位尖刺
- ADX+DI：Wilder 14
- MACD：12/26/9；周线 = 日线重采样 W-FRI
- 布林+RSI：RSI14 + 布林(20,2)
- 二期结构：确认枢轴 MSB/CHoCH、破前实体订单块、带量 S/R（只进 tags，不单独 SETUP_OK）

不写 score_v3，不进扫描过滤。
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

BB_LEN = 20
BB_MULT = 2.0
KC_LEN = 20
KC_ATR_MULT = 1.5
SQZ_MOM_LEN = 20
ST_ATR = 10
ST_MULT = 3.0
WT_N1 = 10
WT_N2 = 21
WT_SIGNAL = 4
WT_OS1 = -60.0
WT_OS2 = -53.0
VIX_PD = 22
VIX_BB = 20
VIX_MULT = 2.0
VIX_LB = 50
VIX_PH = 0.85
ADX_LEN = 14
ADX_TREND = 20.0
RSI_LEN = 14
RSI_OS = 40.0
MACD_FAST = 12
MACD_SLOW = 26
MACD_SIG = 9
MA20 = 20
PIVOT_L = 5
PIVOT_R = 5
OB_LOOKBACK = 8
SR_VOL_MA = 20
SR_VOL_MULT = 1.5
MSB_FRESH_BARS = 3


def _ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def _sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def _true_range(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    prev = close.shift(1)
    return pd.concat(
        [high - low, (high - prev).abs(), (low - prev).abs()],
        axis=1,
    ).max(axis=1)


def wilder_atr(high: pd.Series, low: pd.Series, close: pd.Series, n: int) -> pd.Series:
    tr = _true_range(high, low, close)
    return tr.ewm(alpha=1 / n, min_periods=n, adjust=False).mean()


def rsi(close: pd.Series, n: int = RSI_LEN) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0.0)
    down = (-d).clip(lower=0.0)
    avg_up = up.ewm(alpha=1 / n, min_periods=n, adjust=False).mean()
    avg_down = down.ewm(alpha=1 / n, min_periods=n, adjust=False).mean()
    rs = avg_up / avg_down.replace(0.0, np.nan)
    return 100.0 - (100.0 / (1.0 + rs))


def macd(
    close: pd.Series,
    fast: int = MACD_FAST,
    slow: int = MACD_SLOW,
    signal: int = MACD_SIG,
) -> tuple[pd.Series, pd.Series, pd.Series]:
    line = _ema(close, fast) - _ema(close, slow)
    sig = _ema(line, signal)
    return line, sig, line - sig


def adx_di(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    n: int = ADX_LEN,
) -> tuple[pd.Series, pd.Series, pd.Series]:
    up = high.diff()
    down = -low.diff()
    plus_dm = np.where((up > down) & (up > 0), up, 0.0)
    minus_dm = np.where((down > up) & (down > 0), down, 0.0)
    atr = wilder_atr(high, low, close, n).replace(0.0, np.nan)
    plus_di = 100.0 * pd.Series(plus_dm, index=close.index).ewm(
        alpha=1 / n, adjust=False
    ).mean() / atr
    minus_di = 100.0 * pd.Series(minus_dm, index=close.index).ewm(
        alpha=1 / n, adjust=False
    ).mean() / atr
    dx = (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan) * 100.0
    adx = dx.ewm(alpha=1 / n, min_periods=n, adjust=False).mean()
    return adx, plus_di, minus_di


def bollinger(
    close: pd.Series, n: int = BB_LEN, mult: float = BB_MULT
) -> tuple[pd.Series, pd.Series, pd.Series]:
    mid = _sma(close, n)
    sd = close.rolling(n, min_periods=n).std(ddof=0)
    return mid + mult * sd, mid, mid - mult * sd


def _linreg_last(y: np.ndarray) -> float:
    if y.size < 3 or not np.isfinite(y).all():
        return float("nan")
    x = np.arange(y.size, dtype=float)
    slope, intercept = np.polyfit(x, y, 1)
    return float(intercept + slope * (y.size - 1))


def squeeze_state(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    *,
    bb_len: int = BB_LEN,
    bb_mult: float = BB_MULT,
    kc_len: int = KC_LEN,
    kc_mult: float = KC_ATR_MULT,
    mom_len: int = SQZ_MOM_LEN,
) -> pd.DataFrame:
    """返回 squeeze_on / momentum / release（相对前一根）。"""
    bb_u, bb_m, bb_l = bollinger(close, bb_len, bb_mult)
    atr = wilder_atr(high, low, close, kc_len)
    kc_mid = _sma(close, kc_len)
    kc_u = kc_mid + kc_mult * atr
    kc_l = kc_mid - kc_mult * atr
    on = (bb_l > kc_l) & (bb_u < kc_u)
    hh = high.rolling(mom_len, min_periods=mom_len).max()
    ll = low.rolling(mom_len, min_periods=mom_len).min()
    basis = (hh + ll) / 2.0
    basis = (basis + _sma(close, mom_len)) / 2.0
    delta = (close - basis).to_numpy(dtype=float)
    mom = np.full(len(close), np.nan)
    for i in range(mom_len - 1, len(close)):
        mom[i] = _linreg_last(delta[i - mom_len + 1 : i + 1])
    mom_s = pd.Series(mom, index=close.index)
    prev_on = on.shift(1)
    release = prev_on.fillna(False) & (~on.fillna(False))
    return pd.DataFrame(
        {
            "squeeze_on": on,
            "momentum": mom_s,
            "release": release,
            "bb_mid": bb_m,
            "bb_upper": bb_u,
            "bb_lower": bb_l,
        }
    )


def supertrend(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    *,
    atr_len: int = ST_ATR,
    mult: float = ST_MULT,
) -> pd.DataFrame:
    """Kivanc SuperTrend：trend +1 多 / -1 空。"""
    atr = wilder_atr(high, low, close, atr_len)
    src = (high + low) / 2.0
    up = (src - mult * atr).to_numpy(dtype=float)
    dn = (src + mult * atr).to_numpy(dtype=float)
    c = close.to_numpy(dtype=float)
    n = len(c)
    f_up = np.full(n, np.nan)
    f_dn = np.full(n, np.nan)
    trend = np.ones(n, dtype=float)
    for i in range(n):
        if not np.isfinite(up[i]) or not np.isfinite(dn[i]):
            continue
        if i == 0 or not np.isfinite(f_up[i - 1]):
            f_up[i] = up[i]
            f_dn[i] = dn[i]
            trend[i] = 1.0
            continue
        f_up[i] = max(up[i], f_up[i - 1]) if c[i - 1] > f_up[i - 1] else up[i]
        f_dn[i] = min(dn[i], f_dn[i - 1]) if c[i - 1] < f_dn[i - 1] else dn[i]
        prev = trend[i - 1]
        if prev < 0 and c[i] > f_dn[i - 1]:
            trend[i] = 1.0
        elif prev > 0 and c[i] < f_up[i - 1]:
            trend[i] = -1.0
        else:
            trend[i] = prev
    st = np.where(trend > 0, f_up, f_dn)
    return pd.DataFrame(
        {"st_trend": trend, "st_line": st},
        index=close.index,
    )


def wavetrend(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    *,
    n1: int = WT_N1,
    n2: int = WT_N2,
    sig: int = WT_SIGNAL,
) -> pd.DataFrame:
    hlc3 = (high + low + close) / 3.0
    esa = _ema(hlc3, n1)
    d = _ema((hlc3 - esa).abs(), n1)
    ci = (hlc3 - esa) / (0.015 * d.replace(0.0, np.nan))
    wt1 = _ema(ci, n2)
    wt2 = _sma(wt1, sig)
    return pd.DataFrame({"wt1": wt1, "wt2": wt2}, index=close.index)


def williams_vix_fix(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    *,
    pd_len: int = VIX_PD,
    bb_len: int = VIX_BB,
    mult: float = VIX_MULT,
    lb: int = VIX_LB,
    ph: float = VIX_PH,
) -> pd.DataFrame:
    hh = close.rolling(pd_len, min_periods=pd_len).max()
    wvf = (hh - low) / hh.replace(0.0, np.nan) * 100.0
    mid = _sma(wvf, bb_len)
    sd = wvf.rolling(bb_len, min_periods=bb_len).std(ddof=0)
    upper = mid + mult * sd
    range_high = wvf.rolling(lb, min_periods=min(lb, 20)).max() * ph
    spike = (wvf >= upper) | (wvf >= range_high)
    return pd.DataFrame({"wvf": wvf, "vix_spike": spike}, index=close.index)


def weekly_macd_last(
    close: pd.Series,
    dates: pd.Series,
) -> dict[str, float | str | None]:
    """日线收盘重采样到周五，算周线 MACD 最新一根。"""
    empty: dict[str, float | str | None] = {
        "week_macd": None,
        "week_signal": None,
        "week_hist": None,
        "week_cross": "",
    }
    if close.empty:
        return empty
    idx = pd.to_datetime(dates.astype(str), errors="coerce")
    s = pd.Series(close.to_numpy(dtype=float), index=idx).dropna()
    if s.empty:
        return empty
    w = s.resample("W-FRI").last().dropna()
    if len(w) < MACD_SLOW + MACD_SIG:
        return empty
    line, sig, hist = macd(w)
    lm, sm, hm = float(line.iloc[-1]), float(sig.iloc[-1]), float(hist.iloc[-1])
    prev_line = float(line.iloc[-2]) if len(line) > 1 else float("nan")
    prev_sig = float(sig.iloc[-2]) if len(sig) > 1 else float("nan")
    cross = ""
    if np.isfinite(lm) and np.isfinite(sm) and np.isfinite(prev_line) and np.isfinite(prev_sig):
        if prev_line <= prev_sig and lm > sm:
            cross = "WEEK_GOLD"
        elif prev_line >= prev_sig and lm < sm:
            cross = "WEEK_DEAD"
    return {
        "week_macd": None if not np.isfinite(lm) else round(lm, 4),
        "week_signal": None if not np.isfinite(sm) else round(sm, 4),
        "week_hist": None if not np.isfinite(hm) else round(hm, 4),
        "week_cross": cross,
    }


def find_pivots(
    high: pd.Series,
    low: pd.Series,
    *,
    left: int = PIVOT_L,
    right: int = PIVOT_R,
) -> list[tuple[int, str, float]]:
    """已确认枢轴，按时间升序。(idx, 'H'|'L', price)。"""
    h = high.to_numpy(dtype=float)
    l = low.to_numpy(dtype=float)
    n = len(h)
    out: list[tuple[int, str, float]] = []
    for k in range(left, n - right):
        left_h = h[k - left : k]
        right_h = h[k + 1 : k + right + 1]
        left_l = l[k - left : k]
        right_l = l[k + 1 : k + right + 1]
        if np.isfinite(h[k]) and h[k] > np.nanmax(left_h) and h[k] >= np.nanmax(right_h):
            out.append((k, "H", float(h[k])))
        if np.isfinite(l[k]) and l[k] < np.nanmin(left_l) and l[k] <= np.nanmin(right_l):
            out.append((k, "L", float(l[k])))
    out.sort(key=lambda x: (x[0], 0 if x[1] == "L" else 1))
    return out


def _last_body_ob(
    open_: np.ndarray,
    close: np.ndarray,
    end: int,
    *,
    want_bear: bool,
    lookback: int = OB_LOOKBACK,
) -> tuple[float, float, int] | None:
    start = max(0, end - lookback)
    for j in range(end - 1, start - 1, -1):
        o, c = float(open_[j]), float(close[j])
        if not np.isfinite(o) or not np.isfinite(c):
            continue
        bear = c < o
        if want_bear and bear:
            return (min(o, c), max(o, c), j)
        if not want_bear and not bear:
            return (min(o, c), max(o, c), j)
    return None


def structure_state(
    open_: pd.Series,
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    vol: pd.Series | None = None,
    *,
    left: int = PIVOT_L,
    right: int = PIVOT_R,
) -> dict[str, Any]:
    """日线简易 MSB / 订单块 / 带量 S/R。无前视：枢轴在 +right 才确认。"""
    empty = {
        "tags": [],
        "msb": "",
        "choch": False,
        "ob_side": "",
        "ob_low": None,
        "ob_high": None,
        "in_ob": False,
        "sr_break": "",
        "last_sh": None,
        "last_sl": None,
    }
    n = len(close)
    if n < left + right + 3:
        return empty
    o = open_.to_numpy(dtype=float)
    h = high.to_numpy(dtype=float)
    l = low.to_numpy(dtype=float)
    c = close.to_numpy(dtype=float)
    v = vol.to_numpy(dtype=float) if vol is not None else None
    vol_ma = None
    if v is not None:
        vol_ma = pd.Series(v).rolling(SR_VOL_MA, min_periods=5).mean().to_numpy()

    last_sh: tuple[int, float] | None = None
    last_sl: tuple[int, float] | None = None
    trend = 0
    last_msb: dict[str, Any] | None = None

    for i in range(n):
        k = i - right
        if k >= left:
            left_h, right_h = h[k - left : k], h[k + 1 : k + right + 1]
            left_l, right_l = l[k - left : k], l[k + 1 : k + right + 1]
            if np.isfinite(h[k]) and h[k] > np.nanmax(left_h) and h[k] >= np.nanmax(right_h):
                last_sh = (k, float(h[k]))
            if np.isfinite(l[k]) and l[k] < np.nanmin(left_l) and l[k] <= np.nanmin(right_l):
                last_sl = (k, float(l[k]))

        if i == 0 or not np.isfinite(c[i]) or not np.isfinite(c[i - 1]):
            continue
        if last_sh is not None and last_sh[0] < i and c[i - 1] <= last_sh[1] < c[i]:
            choch = trend < 0
            ob = _last_body_ob(o, c, i, want_bear=True)
            last_msb = {
                "bar": i,
                "side": "BULL",
                "choch": choch,
                "ob_low": None if ob is None else ob[0],
                "ob_high": None if ob is None else ob[1],
            }
            trend = 1
        elif last_sl is not None and last_sl[0] < i and c[i - 1] >= last_sl[1] > c[i]:
            choch = trend > 0
            ob = _last_body_ob(o, c, i, want_bear=False)
            last_msb = {
                "bar": i,
                "side": "BEAR",
                "choch": choch,
                "ob_low": None if ob is None else ob[0],
                "ob_high": None if ob is None else ob[1],
            }
            trend = -1

        if last_msb is not None:
            ol, oh = last_msb.get("ob_low"), last_msb.get("ob_high")
            if ol is not None and oh is not None and np.isfinite(c[i]):
                if last_msb["side"] == "BULL" and c[i] < ol:
                    last_msb = None
                elif last_msb["side"] == "BEAR" and c[i] > oh:
                    last_msb = None

    tags: list[str] = []
    i = n - 1
    msb = ""
    choch = False
    if last_msb is not None and i - int(last_msb["bar"]) <= MSB_FRESH_BARS:
        msb = str(last_msb["side"])
        choch = bool(last_msb["choch"])
        tags.append("MSB_BULL" if msb == "BULL" else "MSB_BEAR")
        if choch:
            tags.append("CHOCH_BULL" if msb == "BULL" else "CHOCH_BEAR")

    ob_side = ""
    ob_low = ob_high = None
    in_ob = False
    if last_msb is not None:
        ob_low = last_msb.get("ob_low")
        ob_high = last_msb.get("ob_high")
        if ob_low is not None and ob_high is not None:
            ob_side = str(last_msb["side"])
            tags.append("OB_BULL" if ob_side == "BULL" else "OB_BEAR")
            if np.isfinite(h[i]) and np.isfinite(l[i]) and l[i] <= ob_high and h[i] >= ob_low:
                in_ob = True
                tags.append("IN_OB")

    sr_break = ""
    pivots = find_pivots(high, low, left=left, right=right)
    resistances = [p[2] for p in pivots if p[1] == "H" and p[0] < i][-6:]
    supports = [p[2] for p in pivots if p[1] == "L" and p[0] < i][-6:]
    vol_ok = True
    if v is not None and vol_ma is not None:
        vm = vol_ma[i]
        vol_ok = bool(np.isfinite(v[i]) and np.isfinite(vm) and vm > 0 and v[i] >= SR_VOL_MULT * vm)
    if vol_ok and i > 0 and np.isfinite(c[i]) and np.isfinite(c[i - 1]):
        for lvl in reversed(resistances):
            if c[i - 1] <= lvl < c[i]:
                sr_break = "UP"
                tags.append("SR_BREAK_UP")
                break
        if not sr_break:
            for lvl in reversed(supports):
                if c[i - 1] >= lvl > c[i]:
                    sr_break = "DN"
                    tags.append("SR_BREAK_DN")
                    break

    return {
        "tags": tags,
        "msb": msb,
        "choch": choch,
        "ob_side": ob_side,
        "ob_low": None if ob_low is None else round(float(ob_low), 2),
        "ob_high": None if ob_high is None else round(float(ob_high), 2),
        "in_ob": in_ob,
        "sr_break": sr_break,
        "last_sh": None if last_sh is None else round(last_sh[1], 2),
        "last_sl": None if last_sl is None else round(last_sl[1], 2),
    }


def _finite(v: Any) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(x):
        return None
    return x


def classify_row(
    *,
    squeeze_on: bool | None,
    squeeze_on_prev: bool | None,
    momentum: float | None,
    momentum_prev: float | None,
    st_trend: float | None,
    st_trend_prev: float | None,
    wt1: float | None,
    wt2: float | None,
    wt1_prev: float | None,
    wt2_prev: float | None,
    vix_spike: bool | None,
    adx: float | None,
    plus_di: float | None,
    minus_di: float | None,
    rsi_v: float | None,
    close: float | None,
    close_prev: float | None,
    bb_lower: float | None,
    bb_lower_prev: float | None,
    ma20: float | None,
    macd_line: float | None,
    macd_sig: float | None,
    macd_line_prev: float | None,
    macd_sig_prev: float | None,
    week_cross: str = "",
    struct_tags: list[str] | None = None,
) -> dict[str, Any]:
    """把最新一根打成 tags / verdict。AVOID 优先于 SETUP_OK。"""
    tags: list[str] = []
    mom = _finite(momentum)
    released = bool(squeeze_on_prev) and not bool(squeeze_on)
    if squeeze_on:
        tags.append("SQUEEZE_ON")
    if released and mom is not None:
        tags.append("RELEASE_UP" if mom > 0 else "RELEASE_DN")
    st = _finite(st_trend)
    st_p = _finite(st_trend_prev)
    if st is not None:
        tags.append("ST_UP" if st > 0 else "ST_DN")
        if st_p is not None and st != st_p:
            tags.append("ST_FLIP_UP" if st > 0 else "ST_FLIP_DN")
    w1, w2 = _finite(wt1), _finite(wt2)
    w1p, w2p = _finite(wt1_prev), _finite(wt2_prev)
    wt_os_prev = w1p is not None and w1p <= WT_OS2
    if w1 is not None and w2 is not None and w1p is not None and w2p is not None:
        if w1p <= w2p and w1 > w2:
            tags.append("WT_CROSS_UP")
            if wt_os_prev:
                tags.append("WT_OS_EXIT")
        elif w1p >= w2p and w1 < w2:
            tags.append("WT_CROSS_DN")
    if w1 is not None and w1 <= WT_OS1:
        tags.append("WT_OS_DEEP")
    elif w1 is not None and w1 <= WT_OS2:
        tags.append("WT_OS")
    if vix_spike:
        tags.append("VIX_SPIKE")
    adx_v, pdi, mdi = _finite(adx), _finite(plus_di), _finite(minus_di)
    adx_strong = adx_v is not None and adx_v >= ADX_TREND
    if adx_strong:
        tags.append("ADX_TREND")
        if pdi is not None and mdi is not None:
            tags.append("DI_BULL" if pdi > mdi else "DI_BEAR")
    px, px_p = _finite(close), _finite(close_prev)
    bbl, bbl_p = _finite(bb_lower), _finite(bb_lower_prev)
    rsi_n = _finite(rsi_v)
    if (
        px is not None
        and px_p is not None
        and bbl is not None
        and bbl_p is not None
        and rsi_n is not None
        and px_p <= bbl_p
        and px > bbl
        and rsi_n <= RSI_OS
    ):
        tags.append("BB_RSI_LONG")
    ma = _finite(ma20)
    if px is not None and ma is not None:
        tags.append("ABOVE_MA20" if px >= ma else "BELOW_MA20")
    ml, ms = _finite(macd_line), _finite(macd_sig)
    mlp, msp = _finite(macd_line_prev), _finite(macd_sig_prev)
    if ml is not None and ms is not None:
        tags.append("MACD_POS" if ml > ms else "MACD_NEG")
        if mlp is not None and msp is not None:
            if mlp <= msp and ml > ms:
                tags.append("MACD_GOLD")
            elif mlp >= msp and ml < ms:
                tags.append("MACD_DEAD")
    if week_cross:
        tags.append(week_cross)
    if struct_tags:
        for t in struct_tags:
            if t and t not in tags:
                tags.append(t)

    avoid = (
        "RELEASE_DN" in tags
        or "ST_FLIP_DN" in tags
        or ("ST_DN" in tags and "ADX_TREND" in tags and "DI_BEAR" in tags)
    )
    setup = False
    if not avoid:
        setup = (
            ("RELEASE_UP" in tags and "ADX_TREND" in tags and "ST_UP" in tags)
            or ("WT_OS_EXIT" in tags)
            or ("VIX_SPIKE" in tags and "ABOVE_MA20" in tags)
            or ("BB_RSI_LONG" in tags and "ST_UP" in tags)
        )
    if avoid:
        verdict = "AVOID"
    elif setup:
        verdict = "SETUP_OK"
    else:
        verdict = "WATCH"
    return {
        "tags": tags,
        "hits": len(tags),
        "verdict": verdict,
        "momentum": None if mom is None else round(mom, 4),
        "adx": None if adx_v is None else round(adx_v, 2),
        "rsi": None if rsi_n is None else round(rsi_n, 2),
    }


def score_ohlc(df: pd.DataFrame) -> dict[str, Any]:
    """df 必须按日期升序，含 high/low/close，可选 trade_date。"""
    need = max(BB_LEN, ST_ATR, WT_N2, VIX_PD, ADX_LEN) + 2
    if df is None or df.empty or len(df) < need:
        return {
            "ok": False,
            "note": "日线不足",
            "tags": [],
            "hits": 0,
            "verdict": "WATCH",
            "close": None,
        }
    high = pd.to_numeric(df["high"], errors="coerce")
    low = pd.to_numeric(df["low"], errors="coerce")
    close = pd.to_numeric(df["close"], errors="coerce")
    open_ = (
        pd.to_numeric(df["open"], errors="coerce")
        if "open" in df.columns
        else close
    )
    vol = pd.to_numeric(df["vol"], errors="coerce") if "vol" in df.columns else None
    sq = squeeze_state(high, low, close)
    st = supertrend(high, low, close)
    wt = wavetrend(high, low, close)
    vx = williams_vix_fix(high, low, close)
    adx, pdi, mdi = adx_di(high, low, close)
    rsi_s = rsi(close)
    _bb_u, bb_m, bb_l = bollinger(close)
    ma20 = _sma(close, MA20)
    ml, ms, mh = macd(close)
    dates = df["trade_date"] if "trade_date" in df.columns else pd.Series(range(len(df)))
    week = weekly_macd_last(close, dates)
    struct = structure_state(open_, high, low, close, vol)

    i = len(df) - 1
    p = i - 1
    row = classify_row(
        squeeze_on=bool(sq["squeeze_on"].iloc[i]) if pd.notna(sq["squeeze_on"].iloc[i]) else None,
        squeeze_on_prev=bool(sq["squeeze_on"].iloc[p]) if p >= 0 and pd.notna(sq["squeeze_on"].iloc[p]) else None,
        momentum=_finite(sq["momentum"].iloc[i]),
        momentum_prev=_finite(sq["momentum"].iloc[p]) if p >= 0 else None,
        st_trend=_finite(st["st_trend"].iloc[i]),
        st_trend_prev=_finite(st["st_trend"].iloc[p]) if p >= 0 else None,
        wt1=_finite(wt["wt1"].iloc[i]),
        wt2=_finite(wt["wt2"].iloc[i]),
        wt1_prev=_finite(wt["wt1"].iloc[p]) if p >= 0 else None,
        wt2_prev=_finite(wt["wt2"].iloc[p]) if p >= 0 else None,
        vix_spike=bool(vx["vix_spike"].iloc[i]) if pd.notna(vx["vix_spike"].iloc[i]) else None,
        adx=_finite(adx.iloc[i]),
        plus_di=_finite(pdi.iloc[i]),
        minus_di=_finite(mdi.iloc[i]),
        rsi_v=_finite(rsi_s.iloc[i]),
        close=_finite(close.iloc[i]),
        close_prev=_finite(close.iloc[p]) if p >= 0 else None,
        bb_lower=_finite(bb_l.iloc[i]),
        bb_lower_prev=_finite(bb_l.iloc[p]) if p >= 0 else None,
        ma20=_finite(ma20.iloc[i]),
        macd_line=_finite(ml.iloc[i]),
        macd_sig=_finite(ms.iloc[i]),
        macd_line_prev=_finite(ml.iloc[p]) if p >= 0 else None,
        macd_sig_prev=_finite(ms.iloc[p]) if p >= 0 else None,
        week_cross=str(week.get("week_cross") or ""),
        struct_tags=list(struct.get("tags") or []),
    )
    px = _finite(close.iloc[i])
    return {
        "ok": True,
        "note": "",
        "close": None if px is None else round(px, 2),
        "st_line": None if _finite(st["st_line"].iloc[i]) is None else round(float(st["st_line"].iloc[i]), 2),
        "macd_hist": None if _finite(mh.iloc[i]) is None else round(float(mh.iloc[i]), 4),
        "week_macd": week.get("week_macd"),
        "week_hist": week.get("week_hist"),
        "bb_mid": None if _finite(bb_m.iloc[i]) is None else round(float(bb_m.iloc[i]), 2),
        **row,
        "msb": struct.get("msb") or "",
        "ob_side": struct.get("ob_side") or "",
        "ob_low": struct.get("ob_low"),
        "ob_high": struct.get("ob_high"),
        "in_ob": bool(struct.get("in_ob")),
        "sr_break": struct.get("sr_break") or "",
    }
