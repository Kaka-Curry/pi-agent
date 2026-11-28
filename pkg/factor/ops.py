#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pkg/factor/ops.py — 算子层
=========================
对齐顶层设计的三层分解：原子层(panel/atoms) -> 算子层(本文件) -> 表达式层(discovery)。

全部算子约定：
  输入 DataFrame(index=交易日升序, columns=ts_code)，输出同形 DataFrame。
  时序算子只向【过去】看（rolling / shift），结构上不可能引用未来。
  截面算子在【同一交易日内】沿股票维度运算。

算力说明：
  截面算子按日频生效（表达式可嵌套，无法只算月末）。industry_neutral
  需要逐日分组，用展平 + factorize 做单次 groupby，是搜索器的主要成本项。
  若搜索过慢，先限制 --years 缩窗口。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

MIN_P = lambda n: max(2, int(n) // 2)  # noqa: E731  滚动窗口最小有效观测


# ================================================================ 时序算子
def ts_mean(x: pd.DataFrame, n: int) -> pd.DataFrame:
    return x.rolling(int(n), min_periods=MIN_P(n)).mean()


def ts_std(x: pd.DataFrame, n: int) -> pd.DataFrame:
    return x.rolling(int(n), min_periods=MIN_P(n)).std()


def ts_sum(x: pd.DataFrame, n: int) -> pd.DataFrame:
    return x.rolling(int(n), min_periods=MIN_P(n)).sum()


def ts_min(x: pd.DataFrame, n: int) -> pd.DataFrame:
    return x.rolling(int(n), min_periods=MIN_P(n)).min()


def ts_max(x: pd.DataFrame, n: int) -> pd.DataFrame:
    return x.rolling(int(n), min_periods=MIN_P(n)).max()


def ts_rank(x: pd.DataFrame, n: int) -> pd.DataFrame:
    """当前值在过去 n 期中的分位（1=最高）。rolling.rank 需 pandas>=1.4。"""
    return x.rolling(int(n), min_periods=MIN_P(n)).rank(pct=True)


def ts_skew(x: pd.DataFrame, n: int) -> pd.DataFrame:
    return x.rolling(int(n), min_periods=max(4, int(n) // 2)).skew()


def delta(x: pd.DataFrame, n: int) -> pd.DataFrame:
    """x - x.shift(n)：n 期变化量。"""
    return x - x.shift(int(n))


def pct_change(x: pd.DataFrame, n: int) -> pd.DataFrame:
    """x / x.shift(n) - 1。分母加保护避免 0。"""
    base = x.shift(int(n)).replace(0.0, np.nan)
    return x / base - 1.0


def decay_linear(x: pd.DataFrame, n: int) -> pd.DataFrame:
    """线性衰减加权均值，最近一期权重最大（WQ 风格）。用 shift 累加实现，避免 rolling.apply。"""
    n = int(n)
    num = None
    den = 0.0
    for k in range(n):
        w = float(n - k)
        term = x.shift(k) * w
        num = term if num is None else num + term
        den += w
    return num / den


def ts_corr(x: pd.DataFrame, y: pd.DataFrame, n: int) -> pd.DataFrame:
    """
    过去 n 期 x 与 y 的逐股票滚动相关。

    注意：必须先把 y 对齐到 x。pandas 的 Rolling.corr(other) 在 other 更长时
    会把结果 reindex 到 other 的 index（返回行数 != x 行数），静默破坏
    「输出形状 = 输入形状」不变量。见 tests/test_factor_discovery_no_lookahead.py
    的 test_ts_corr_output_shape_matches_input。
    """
    return x.rolling(int(n), min_periods=MIN_P(n)).corr(_align_to(y, x))


# ================================================================ 截面算子
def cs_rank(x: pd.DataFrame) -> pd.DataFrame:
    """横截面分位（当日）。"""
    return x.rank(axis=1, pct=True)


def cs_zscore(x: pd.DataFrame) -> pd.DataFrame:
    mu = x.mean(axis=1)
    sd = x.std(axis=1).replace(0.0, np.nan)
    return x.sub(mu, axis=0).div(sd, axis=0)


def cs_demean(x: pd.DataFrame) -> pd.DataFrame:
    return x.sub(x.mean(axis=1), axis=0)


def cs_winsorize(x: pd.DataFrame, q: float = 0.01) -> pd.DataFrame:
    """按当日分位裁剪极值。"""
    lo = x.quantile(q, axis=1)
    hi = x.quantile(1.0 - q, axis=1)
    return x.clip(lower=lo, upper=hi, axis=0)


def industry_neutral(x: pd.DataFrame, ind: pd.DataFrame) -> pd.DataFrame:
    """
    行业中性化：减去同行业当日均值。
    展平成长表后单次 groupby（行业先 factorize 成整数码，省内存）。
    """
    idx, cols = x.index, x.columns
    g = ind.reindex(index=idx, columns=cols)
    v = x.to_numpy(dtype="float64", copy=False)
    gv = g.to_numpy()
    nr, nc = v.shape

    codes, _ = pd.factorize(gv.ravel(), use_na_sentinel=True)
    flat_v = v.ravel()
    ok = np.isfinite(flat_v) & (codes >= 0)
    if not ok.any():
        return x.copy()

    row_id = np.repeat(np.arange(nr, dtype=np.int64), nc)[ok]
    grp_id = codes[ok]
    vals = flat_v[ok]

    key = pd.MultiIndex.from_arrays([row_id, grp_id])
    mu = pd.Series(vals).groupby(key).transform("mean").to_numpy()

    out = flat_v.copy()
    out[ok] = vals - mu
    return pd.DataFrame(out.reshape(nr, nc), index=idx, columns=cols)


def _align_to(y: pd.DataFrame, x: pd.DataFrame) -> pd.DataFrame:
    """
    把右操作数对齐到左操作数，保证「输出形状 = 左操作数形状」。
    pandas 的算术默认是 outer-join，index 不同会静默改变结果形状。
    """
    if y.index.equals(x.index) and y.columns.equals(x.columns):
        return y
    return y.reindex(index=x.index, columns=x.columns)


# ================================================================ 逐元素 / 交互
def neg(x: pd.DataFrame) -> pd.DataFrame:
    return -x


def abs_(x: pd.DataFrame) -> pd.DataFrame:
    return x.abs()


def signed_log(x: pd.DataFrame) -> pd.DataFrame:
    """sign(x) * log1p(|x|)：压缩量纲又保留方向。"""
    return np.sign(x) * np.log1p(x.abs())


def add(x: pd.DataFrame, y: pd.DataFrame) -> pd.DataFrame:
    return x + _align_to(y, x)


def sub(x: pd.DataFrame, y: pd.DataFrame) -> pd.DataFrame:
    return x - _align_to(y, x)


def mul(x: pd.DataFrame, y: pd.DataFrame) -> pd.DataFrame:
    return x * _align_to(y, x)


def div(x: pd.DataFrame, y: pd.DataFrame) -> pd.DataFrame:
    return x / _align_to(y, x).replace(0.0, np.nan)


def ratio(x: pd.DataFrame, y: pd.DataFrame) -> pd.DataFrame:
    """x / (|y| + eps)，比 div 更抗零。"""
    yy = _align_to(y, x)
    return x / (yy.abs() + 1e-9)


# ================================================================ 注册表
# kind: ts=时序(带窗口) / cs=截面 / elem=逐元素 / bin_elem=二元逐元素 / bin_ts=二元时序
UNARY_TS = {
    "ts_mean": ts_mean,
    "ts_std": ts_std,
    "ts_sum": ts_sum,
    "ts_min": ts_min,
    "ts_max": ts_max,
    "ts_rank": ts_rank,
    "ts_skew": ts_skew,
    "delta": delta,
    "pct_change": pct_change,
    "decay_linear": decay_linear,
}
UNARY_CS = {
    "cs_rank": cs_rank,
    "cs_zscore": cs_zscore,
    "cs_demean": cs_demean,
    "cs_winsorize": cs_winsorize,
}
UNARY_ELEM = {
    "neg": neg,
    "abs": abs_,
    "signed_log": signed_log,
}
BINARY_ELEM = {
    "add": add,
    "sub": sub,
    "mul": mul,
    "div": div,
    "ratio": ratio,
}
BINARY_TS = {
    "ts_corr": ts_corr,
}
# industry_neutral 需要额外的行业面板，单列避免搜索器误用（或由 atoms 注入）
SPECIAL = {"industry_neutral"}

OPS_REGISTRY: dict[str, dict] = {}
for _k, _f in UNARY_TS.items():
    OPS_REGISTRY[_k] = {"fn": _f, "kind": "ts", "arity": 1}
for _k, _f in UNARY_CS.items():
    OPS_REGISTRY[_k] = {"fn": _f, "kind": "cs", "arity": 1}
for _k, _f in UNARY_ELEM.items():
    OPS_REGISTRY[_k] = {"fn": _f, "kind": "elem", "arity": 1}
for _k, _f in BINARY_ELEM.items():
    OPS_REGISTRY[_k] = {"fn": _f, "kind": "bin_elem", "arity": 2}
for _k, _f in BINARY_TS.items():
    OPS_REGISTRY[_k] = {"fn": _f, "kind": "bin_ts", "arity": 2}

# 搜索器默认窗口候选（交易日）
DEFAULT_WINDOWS = [5, 10, 20, 60, 120]
