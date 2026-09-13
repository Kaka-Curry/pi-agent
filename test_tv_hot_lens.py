# -*- coding: utf-8 -*-
"""TV 热门透镜一期+二期：公式与裁决。"""
import numpy as np
import pandas as pd

from indicators.tv_hot_utils import (
    classify_row,
    rsi,
    score_ohlc,
    squeeze_state,
    structure_state,
    supertrend,
    williams_vix_fix,
)
from tv_hot_lens import _score_one, render_markdown


def _trend_up(n: int = 80, start: float = 10.0) -> pd.DataFrame:
    close = start + np.linspace(0, 8, n) + 0.05 * np.sin(np.linspace(0, 6, n))
    high = close + 0.15
    low = close - 0.15
    dates = pd.bdate_range("2024-01-02", periods=n)
    return pd.DataFrame(
        {"trade_date": dates.strftime("%Y-%m-%d"), "high": high, "low": low, "close": close}
    )


def _crash_tail(n: int = 80) -> pd.DataFrame:
    df = _trend_up(n)
    df.loc[df.index[-1], "low"] = float(df["close"].iloc[-2]) * 0.82
    df.loc[df.index[-1], "close"] = float(df["close"].iloc[-2]) * 0.88
    df.loc[df.index[-1], "high"] = float(df["close"].iloc[-2]) * 0.95
    return df


def test_squeeze_on_when_bands_inside_keltner():
    n = 40
    close = pd.Series(np.full(n, 100.0))
    close.iloc[-8:] = 100.0 + np.array([0.02, -0.01, 0.01, 0.0, -0.02, 0.01, 0.0, 0.01])
    high = close + 0.05
    low = close - 0.05
    sq = squeeze_state(high, low, close)
    assert bool(sq["squeeze_on"].iloc[-1])


def test_supertrend_up_on_steady_rise():
    df = _trend_up()
    st = supertrend(df["high"], df["low"], df["close"])
    assert float(st["st_trend"].iloc[-1]) > 0


def test_vix_fix_spikes_on_crash_bar():
    df = _crash_tail()
    vx = williams_vix_fix(df["high"], df["low"], df["close"])
    assert bool(vx["vix_spike"].iloc[-1])


def test_rsi_oversold_after_drop():
    close = pd.Series(np.concatenate([np.full(20, 50.0), np.linspace(50, 30, 15)]))
    last = float(rsi(close).iloc[-1])
    assert last < 30


def test_classify_avoid_beats_setup():
    row = classify_row(
        squeeze_on=False,
        squeeze_on_prev=True,
        momentum=-1.0,
        momentum_prev=-0.5,
        st_trend=1.0,
        st_trend_prev=1.0,
        wt1=-70.0,
        wt2=-72.0,
        wt1_prev=-80.0,
        wt2_prev=-82.0,
        vix_spike=True,
        adx=25.0,
        plus_di=22.0,
        minus_di=18.0,
        rsi_v=35.0,
        close=10.0,
        close_prev=9.8,
        bb_lower=9.5,
        bb_lower_prev=9.6,
        ma20=9.7,
        macd_line=0.1,
        macd_sig=0.05,
        macd_line_prev=0.04,
        macd_sig_prev=0.06,
        week_cross="",
    )
    assert row["verdict"] == "AVOID"
    assert "RELEASE_DN" in row["tags"]


def test_classify_setup_on_wt_os_exit():
    row = classify_row(
        squeeze_on=False,
        squeeze_on_prev=False,
        momentum=0.2,
        momentum_prev=0.1,
        st_trend=1.0,
        st_trend_prev=1.0,
        wt1=-50.0,
        wt2=-52.0,
        wt1_prev=-55.0,
        wt2_prev=-54.0,
        vix_spike=False,
        adx=18.0,
        plus_di=20.0,
        minus_di=15.0,
        rsi_v=45.0,
        close=12.0,
        close_prev=11.8,
        bb_lower=11.0,
        bb_lower_prev=11.0,
        ma20=11.5,
        macd_line=0.2,
        macd_sig=0.1,
        macd_line_prev=0.15,
        macd_sig_prev=0.12,
        week_cross="",
    )
    assert "WT_OS_EXIT" in row["tags"]
    assert row["verdict"] == "SETUP_OK"


def test_score_ohlc_trend_up_not_crash():
    out = score_ohlc(_trend_up())
    assert out["ok"] is True
    assert out["close"] is not None
    assert out["verdict"] in {"WATCH", "SETUP_OK", "AVOID"}
    assert "ST_UP" in out["tags"] or "ST_DN" in out["tags"]


def test_score_one_blank_when_short():
    grp = pd.DataFrame({"high": [1, 2], "low": [0.5, 1], "close": [0.8, 1.5]})
    row = _score_one(grp, {"ts_code": "AAA.SZ", "name": "测"})
    assert row["verdict"] == "WATCH"
    assert row["note"] == "日线不足"


def test_render_mentions_audit_only():
    md = render_markdown(
        {
            "asof": "2026-09-04",
            "holdings": [],
            "eligible_top": [],
            "setup_ok": [],
        }
    )
    assert "不写回 score_v3" in md
    assert "SETUP_OK" in md
    assert "结构只标 WATCH" in md


def _msb_break_df(*, vol_last: float = 200.0, vol_base: float = 100.0, n: int = 40) -> pd.DataFrame:
    close = np.full(n, 100.0)
    high = close + 0.3
    low = close - 0.3
    open_ = close.copy()
    high[15] = 110.0
    close[15] = 108.0
    open_[15] = 107.0
    open_[-2] = 109.0
    close[-2] = 107.0
    high[-2] = 109.2
    low[-2] = 106.8
    open_[-1] = 108.0
    close[-1] = 111.5
    high[-1] = 112.0
    low[-1] = 107.8
    vol = np.full(n, vol_base)
    vol[-1] = vol_last
    dates = pd.bdate_range("2024-01-02", periods=n)
    return pd.DataFrame(
        {
            "trade_date": dates.strftime("%Y-%m-%d"),
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "vol": vol,
        }
    )


def _watch_kwargs(**extra):
    base = dict(
        squeeze_on=False,
        squeeze_on_prev=False,
        momentum=0.1,
        momentum_prev=0.1,
        st_trend=1.0,
        st_trend_prev=1.0,
        wt1=-20.0,
        wt2=-22.0,
        wt1_prev=-21.0,
        wt2_prev=-23.0,
        vix_spike=False,
        adx=15.0,
        plus_di=18.0,
        minus_di=16.0,
        rsi_v=45.0,
        close=12.0,
        close_prev=11.8,
        bb_lower=11.0,
        bb_lower_prev=11.0,
        ma20=11.5,
        macd_line=0.2,
        macd_sig=0.1,
        macd_line_prev=0.15,
        macd_sig_prev=0.12,
        week_cross="",
    )
    base.update(extra)
    return base


def test_structure_msb_bull_and_last_red_body_ob():
    df = _msb_break_df()
    st = structure_state(df["open"], df["high"], df["low"], df["close"], df["vol"])
    assert st["msb"] == "BULL"
    assert "MSB_BULL" in st["tags"]
    assert st["ob_side"] == "BULL"
    assert st["ob_low"] == 107.0
    assert st["ob_high"] == 109.0
    assert "OB_BULL" in st["tags"]


def test_structure_sr_break_needs_volume():
    df_loud = _msb_break_df(vol_last=200.0)
    df_quiet = _msb_break_df(vol_last=100.0)
    loud = structure_state(
        df_loud["open"], df_loud["high"], df_loud["low"], df_loud["close"], df_loud["vol"]
    )
    quiet = structure_state(
        df_quiet["open"], df_quiet["high"], df_quiet["low"], df_quiet["close"], df_quiet["vol"]
    )
    assert loud["sr_break"] == "UP"
    assert "SR_BREAK_UP" in loud["tags"]
    assert quiet["sr_break"] == ""
    assert "SR_BREAK_UP" not in quiet["tags"]
    assert quiet["msb"] == "BULL"


def test_msb_bull_alone_stays_watch():
    row = classify_row(**_watch_kwargs(struct_tags=["MSB_BULL", "OB_BULL"]))
    assert "MSB_BULL" in row["tags"]
    assert row["verdict"] == "WATCH"
