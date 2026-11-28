#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tests/test_minute_no_lookahead.py — 分钟层门禁
============================================
跑法（.venv 里没装 pytest，自带 runner 兜底）：
    ./.venv/bin/python tests/test_minute_no_lookahead.py
    /Users/kaka/miniconda3/bin/python3 -m pytest tests/test_minute_no_lookahead.py -q

与 test_factor_discovery_no_lookahead.py 同一约定：
  每个测试都要能在【没有真实数据】时跑；依赖真实库的用 skip 兜底。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    import pytest
    HAS_PYTEST = True
except ImportError:                                        # pragma: no cover
    HAS_PYTEST = False

    class _Mark:
        def __getattr__(self, _):
            def deco(*a, **k):
                if a and callable(a[0]):
                    return a[0]

                def inner(f):
                    return f
                return inner
            return deco

    class _Pytest:
        mark = _Mark()
        approx = staticmethod(lambda v, **k: v)
    pytest = _Pytest()                                     # type: ignore

from pkg.minute import fingerprint as F  # noqa: E402
from pkg.minute import reader as R  # noqa: E402

DB_OK = R.DBS["dyn"].exists()


# ================================================================ 工具
def synth_bars(n_days: int = 30, n_codes: int = 4, seed: int = 3,
               base: float = 10.0) -> pd.DataFrame:
    """
    造一个结构规整的分钟长表：每天 16 根，价格有确定性成分 + 噪声。
    用于验证特征数值与因果性，不依赖真实数据。
    """
    rng = np.random.default_rng(seed)
    rows = []
    dates = [f"2026{m:02d}{d:02d}" for m in range(1, 13) for d in range(1, 4)]
    dates = dates[:n_days]
    for ci in range(n_codes):
        code = f"6000{ci:02d}.SH"
        px = base + ci
        for d in dates:
            p = px
            for b in range(R.BARS_PER_DAY):
                step = rng.normal(0, 0.004)
                o = p
                c = p * (1 + step)
                hi = max(o, c) * (1 + abs(rng.normal(0, 0.002)))
                lo = min(o, c) * (1 - abs(rng.normal(0, 0.002)))
                rows.append({
                    "ts_code": code, "trade_date": d,
                    "trade_date_raw": d,
                    "trade_time": pd.Timestamp(f"{d[:4]}-{d[4:6]}-{d[6:]} "
                                               f"{R.BAR_END_MINUTES[b]}:00"),
                    "bar_idx": b, "open": o, "high": hi, "low": lo, "close": c,
                    "vol": float(rng.integers(1000, 5000)),
                    "amount": np.nan, "source": "synth",
                    "n_bars": R.BARS_PER_DAY,
                })
                p = c
            px = p
    return pd.DataFrame(rows)


def flat_bars(closes_per_day: list[list[float]], code="600000.SH"):
    """
    按给定的逐日逐根收盘价造 bars（open=前一根 close，high/low=当根区间）。
    用于精确核对固定时点收益。
    """
    rows = []
    for di, day in enumerate(closes_per_day):
        d = f"202601{di+1:02d}"
        for b, cl in enumerate(day):
            rows.append({
                "ts_code": code, "trade_date": d, "trade_date_raw": d,
                "trade_time": pd.Timestamp(
                    f"2026-01-{di+1:02d} {R.BAR_END_MINUTES[b]}:00"),
                "bar_idx": b, "open": cl, "high": cl, "low": cl, "close": cl,
                "vol": 1000.0, "amount": np.nan, "source": "synth",
                "n_bars": R.BARS_PER_DAY,
            })
    return pd.DataFrame(rows)


# ================================================================ A 数值正确性
def test_fixed_timepoint_returns_match_hand_calc():
    """
    固定时点收益必须可手算复现。
    构造：16 根收盘价 = 100,101,...,115（每根 +1%）。
      09:30→10:00  = 第2根/第1根 - 1        （open = 首根 close）
      14:30→15:00  = 末根/第14根 - 1
    """
    day = [100.0 * (1.01 ** i) for i in range(16)]
    bars = flat_bars([day])
    fp = F.daily_fingerprint(bars)
    r = fp.iloc[0]
    assert abs(r["d_ret_open30"] - (day[1] / day[0] - 1)) < 1e-9
    assert abs(r["d_ret_tail30"] - (day[15] / day[13] - 1)) < 1e-9
    assert abs(r["d_ret_am"] - (day[7] / day[0] - 1)) < 1e-9
    assert abs(r["d_ret_pm"] - (day[15] / day[7] - 1)) < 1e-9
    assert abs(r["d_ret_last15"] - (day[15] / day[14] - 1)) < 1e-9
    # 隔夜/日内复合关系：开→收 必须等于 上午 × 下午 的复合
    lhs = 1 + r["d_ret_day"]
    rhs = (1 + r["d_ret_am"]) * (1 + r["d_ret_pm"])
    assert abs(lhs - rhs) < 1e-9, "开→收 与 上午×下午 不自洽"


def test_volume_distribution_features_are_partitions():
    """量占比必须构成分割（早+晚 <= 1），重心 0/1 对应极端集中。"""
    day = [10.0] * 16
    bars = flat_bars([day])
    bars.loc[bars.bar_idx < 8, "vol"] = 100.0
    bars.loc[bars.bar_idx >= 8, "vol"] = 0.0
    r = F.daily_fingerprint(bars).iloc[0]
    assert abs(r["d_vol_share_am"] - 1.0) < 1e-9
    assert abs(r["d_vol_share_tail30"] - 0.0) < 1e-9
    assert r["d_vol_time_centroid"] < 0.5, "量全在上半场，重心应偏早"
    assert abs(r["d_vol_hhi"] - (1 / 8)) < 1e-9, "8 根等量 -> HHI = 1/8"

    bars2 = flat_bars([day])
    bars2.loc[bars2.bar_idx < 15, "vol"] = 0.0
    bars2.loc[bars2.bar_idx == 15, "vol"] = 500.0
    r2 = F.daily_fingerprint(bars2).iloc[0]
    assert abs(r2["d_vol_time_centroid"] - 1.0) < 1e-9
    assert abs(r2["d_max_bar_vol_share"] - 1.0) < 1e-9


def test_slope_weights_handle_partial_windows():
    """
    回归测试：rolling.apply 在窗口未满时传【变长】数组。
    曾因权重按 window 预生成而 shapes not aligned 直接报错。
    判据：对线性序列，任意长度下斜率都必须等于真实斜率。
    """
    for n in (2, 5, 12, 20):
        y = 3.0 + 1.7 * np.arange(n, dtype=float)
        assert abs(float(np.dot(F._slope_weights(n), y)) - 1.7) < 1e-9, \
            f"长度 {n} 的窗口斜率算错"


# ================================================================ B 因果性
def test_window_features_are_causal():
    """
    核心不变量：截断未来数据后，重叠部分的前窗特征必须【逐位不变】。
    （这是最强的一条：只要实现里混进了任一未来信息，差值必然非 0。）
    """
    bars = synth_bars(n_days=40)
    fp = F.daily_fingerprint(bars)
    w_full = F.window_features(fp, window=20)

    keep_dates = sorted(fp.index.get_level_values(0).unique())[:30]
    fp_cut = fp.loc[fp.index.get_level_values(0).isin(keep_dates)]
    w_cut = F.window_features(fp_cut, window=20)

    common = w_cut.index.intersection(w_full.index)
    assert len(common) > 0, "截断后应有重叠样本"
    a = w_full.loc[common].fillna(-999.0)
    b = w_cut.loc[common].fillna(-999.0)
    assert np.allclose(a.to_numpy(), b.to_numpy()), \
        "前窗特征在截断未来数据后发生变化 —— 存在前视泄漏"


def test_window_features_exclude_current_day():
    """
    窗口必须止于 T-1：把 T 日当日指纹改成极端值，w 特征不得改变。
    """
    bars = synth_bars(n_days=40)
    fp = F.daily_fingerprint(bars)
    w0 = F.window_features(fp, window=20)

    T = sorted(fp.index.get_level_values(0).unique())[-5]
    fp2 = fp.copy()
    m = fp2.index.get_level_values(0) == T
    fp2.loc[m, "d_close_loc"] = 1.0
    fp2.loc[m, "d_vwap_dev"] = 99.0
    w1 = F.window_features(fp2, window=20)

    for col in ("w20_close_loc_mean", "w20_vwap_dev_mean"):
        a = w0.loc[(T, slice(None)), col]
        b = w1.loc[(T, slice(None)), col]
        assert np.allclose(a.to_numpy(), b.to_numpy(), equal_nan=True), \
            f"{col} 受 T 日当日值影响 —— 窗口未排除当日"


# ================================================================ C 读取层
@pytest.mark.skipif(not DB_OK, reason="分钟库不存在")
def test_reader_filters_incomplete_days():
    """残缺日（bar 数 < 16）必须被剔除——实测存在 2 根/15 根的脏日。"""
    b = R.load_bars("dyn", start="20260901", end="20260924", min_bars=16,
                    verbose=False)
    assert (b.groupby(["ts_code", "trade_date"]).size() >= 16).all()
    assert b["bar_idx"].max() == R.BARS_PER_DAY - 1
    assert set(b["source"].unique()) <= {"sina", "tx"}


@pytest.mark.skipif(not DB_OK, reason="分钟库不存在")
def test_reader_reports_amount_is_unusable():
    """
    锁住已知数据缺陷：amount 缺失率极高，任何成交额加权特征都不可用。
    若某次采集修复了它，本测试会失败 —— 那是好事，提示可以升级特征集。
    """
    ac = R.amount_coverage("dyn")
    assert ac["usable"] is False, "amount 已变得可用，请升级 fingerprint 特征集"
    assert all(x["null_pct"] > 50 for x in ac["by_source"])


@pytest.mark.skipif(not DB_OK, reason="分钟库不存在")
def test_reader_coverage_shows_early_sparsity():
    """覆盖度：域是逐步回填的，早期日期股票极少 —— 跨截面研究必须从 ≥300 只起。"""
    cov = R.coverage("dyn", min_bars=16)
    assert cov["trade_date"].is_monotonic_increasing
    first_300 = cov[cov["n_code"] >= 300]["trade_date"].min()
    assert str(first_300) > "20260301", \
        f"覆盖 >=300 只的首日应在 2026-03，实得 {first_300}"
    assert cov["n_code"].max() >= 1000


# ================================================================ D 口径护栏
def test_up_dn_vol_is_return_proxy_not_independent():
    """
    `up_dn_vol` 是涨幅马甲（与当日涨幅强相关），保留只为对照。
    判据：单调上涨日必须给出 > 1 的比值 —— 它只反映涨跌，不含额外信息。
    """
    up = [100.0 * (1.01 ** i) for i in range(16)]
    r = F.daily_fingerprint(flat_bars([up])).iloc[0]
    assert r["d_up_dn_vol"] > 1.0
    down = [100.0 * (0.99 ** i) for i in range(16)]
    r2 = F.daily_fingerprint(flat_bars([down])).iloc[0]
    assert r2["d_up_dn_vol"] < 1.0


def test_close_loc_uses_day_extremes_is_bounded():
    """
    close_loc ∈ [0,1] 是 T 收盘可观测的状态量，不是收益主张。
    这里锁住它的边界（防止有人误当成收益指标用）。
    """
    day = [10.0] * 16
    bars = flat_bars([day])
    bars.loc[bars.bar_idx == 5, "high"] = 12.0
    bars.loc[bars.bar_idx == 6, "low"] = 8.0
    r = F.daily_fingerprint(bars).iloc[0]
    assert 0.0 <= r["d_close_loc"] <= 1.0
    assert r["d_pullback_from_high"] <= 0.0, "距高点必为负（恒真式，勿当收益用）"


# ================================================================ 报告渲染
def _fake_payload() -> dict:
    return {
        "generated_at": "2026-09-27 00:00:00",
        "window": 20, "window_alt": 10, "top_n": 10, "hold": 5,
        "min_bars": 16, "perm": 200,
        "data": {"db": "dyn_min15", "start": "20260320", "end": "20260924",
                 "n_dates": 130, "coverage_median": 880, "coverage_first_300":
                 "20260323", "first_300": "20260320", "domain_pairs": 1},
        "events": {"def": "x", "n_events": 384, "n_pool": 22624,
                   "base_rate": 0.017, "n_event_days": 68},
        "n_features": 21, "n_features_sig_at_196": 12,
        "direction_verdict": [], "n_directional": 2, "n_both_extremes_bad": 14,
        "source_era": {
            "sina": {"n_rows": 3760, "n_days": 14,
                     "baseline": {"mean": -0.01769, "t_stat": -1.64},
                     "w20_range_pct_slope": {
                         "abs": {"mean": -0.03028, "t_stat": -2.5},
                         "alpha": {"mean": -0.01259, "t_stat": -2.88}}},
            "tx": {"n_rows": 17168, "n_days": 51,
                   "baseline": {"mean": 0.01398, "t_stat": 2.59},
                   "w20_range_pct_slope": {
                       "abs": {"mean": 0.01617, "t_stat": 2.33},
                       "alpha": {"mean": 0.0022, "t_stat": 0.51}}},
        },
        "caveats": ["c1", "c2"],
    }


def test_report_renders_source_era_section():
    """
    回归测试：`source_era` 曾经【算了但没渲染进报告】——
    最决定性的结论（整体显著性由切点前 14 个交易日撑起）只存在于 JSON，
    交付物里完全看不见。这类「算完忘了渲染」的静默失败必须锁住。
    """
    from run_intraday_accumulation import render_md
    p = _fake_payload()
    md = render_md(p, pd.DataFrame(), pd.DataFrame(), {"mean": 0.00916,
                                                       "t_stat": 1.81,
                                                       "n_days": 65})
    assert "数据源切换对照" in md, "报告缺少数据源对照章节"
    assert "14" in md and "51" in md
    assert "-0.0177" in md and "0.0140" in md
    # 必须显式声明「无法分离源偏移 vs regime」，不得把相关性说成因果
    assert "共线" in md and "无法分离" in md, "缺少识别问题的显式声明"
    # 必须声明这是日历切点，不是逐行源切分
    assert "日历切点" in md


def test_report_separates_latex_free_percentages():
    """报告里不得出现未格式化的 None 字面量泄漏到关键结论行。"""
    from run_intraday_accumulation import render_md
    md = render_md(_fake_payload(), pd.DataFrame(), pd.DataFrame(),
                   {"mean": 0.00916, "t_stat": 1.81, "n_days": 65})
    line = [x for x in md.splitlines() if "读法" in x]
    assert line, "缺少读法行"
    assert "None" not in line[0]


# ================================================================ runner
def _run_all() -> int:
    if HAS_PYTEST:
        return int(pytest.main([__file__, "-q"]))

    fns = [(n, f) for n, f in sorted(globals().items())
           if n.startswith("test_") and callable(f)]
    n_pass, n_fail = 0, 0
    print("未检测到 pytest，使用自带 runner")
    print("-" * 60)
    for name, fn in fns:
        if "reader" in name and not DB_OK:
            print(f"SKIP {name}（分钟库不存在）")
            continue
        try:
            fn()
            print(f"PASS {name}")
            n_pass += 1
        except Exception as exc:                            # noqa: BLE001
            print(f"FAIL {name}: {type(exc).__name__}: {exc}")
            n_fail += 1
    print("-" * 60)
    print(f"\n{'='*60}\n通过 {n_pass}，失败 {n_fail}")
    return 1 if n_fail else 0


if __name__ == "__main__":
    raise SystemExit(_run_all())
