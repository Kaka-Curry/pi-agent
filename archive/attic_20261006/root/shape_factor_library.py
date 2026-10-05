# -*- coding: utf-8 -*-
"""被市场认证的形态因子库 + 全量 IC 检验。

四类因子，均从日线 OHLCV 计算：
  A. 单日 K 线形态（8 个，对照基线）
  B. 经典蜡烛形态（锤子/射击之星/十字星/吞没，连续化）
  C. 学术认证因子（CLV / MAX效应 / 偏度 / 52周高点 / Amihud非流动性）
  D. 量价形态（量比 / 放量 / 缩量）

IC：每日横截面 Spearman 秩相关 → 按 |ICIR| 排序。
用法：python shape_factor_library.py [--fwd fwd_1d]
"""
from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from pkg.data import loader

EPS = 1e-9


def build_panel() -> pd.DataFrame:
    df = loader.load_pool_daily().sort_values(["ts_code", "trade_date"]).copy()
    g = df.groupby("ts_code", group_keys=False)
    pc = g["close"].shift(1)
    rng = (df["high"] - df["low"]).replace(0, np.nan)

    # ── A. 单日形态 ──
    df["open_gap"] = df["open"] / pc - 1
    df["open_pos"] = (df["open"] - df["low"]) / rng
    df["close_pos"] = (df["close"] - df["low"]) / rng
    df["close_strength"] = df["close"] / df["open"] - 1
    df["upper_shadow"] = (df["high"] - df[["open", "close"]].max(axis=1)) / pc
    df["lower_shadow"] = (df[["open", "close"]].min(axis=1) - df["low"]) / pc
    df["amplitude"] = rng / pc
    df["body_ratio"] = (df["close"] - df["open"]).abs() / rng

    # ── B. 蜡烛形态（连续化强度）──
    body = (df["close"] - df["open"]).abs() / pc
    df["hammer"] = df["lower_shadow"] / (body + EPS)          # 下影线/实体 → 锤子
    df["shooting_star"] = df["upper_shadow"] / (body + EPS)   # 上影线/实体 → 射击之星
    df["doji"] = 1.0 - df["body_ratio"]                       # 十字星程度
    # 吞没：阳包阴/阴包阳（实体吞没前一日实体）
    prev_open = g["open"].shift(1)
    prev_close = g["close"].shift(1)
    bull_engulf = (df["close"] > df["open"]) & (prev_close < prev_open) & \
                  (df["close"] >= prev_open) & (df["open"] <= prev_close)
    bear_engulf = (df["close"] < df["open"]) & (prev_close > prev_open) & \
                  (df["open"] >= prev_close) & (df["close"] <= prev_open)
    df["engulfing"] = bull_engulf.astype(float) - bear_engulf.astype(float)

    # ── C. 学术认证因子 ──
    df["clv"] = ((df["close"] - df["low"]) - (df["high"] - df["close"])) / rng  # -1~+1
    df["clv_2d"] = (df["clv"] + g["clv"].shift(1)) / 2

    df["ret_1d"] = df["close"] / pc - 1
    df["max_ret20"] = g["ret_1d"].transform(lambda s: s.rolling(20).max())   # MAX 效应
    df["skew20"] = g["ret_1d"].transform(lambda s: s.rolling(20).skew())     # 偏度
    df["high52"] = df["close"] / g["close"].transform(lambda s: s.rolling(250).max()) - 1
    # Amihud 非流动性：|ret|/成交额 的 20 日均值
    df["amihud"] = g["ret_1d"].transform(
        lambda s: (s.abs() / (df.loc[s.index, "amount"] + EPS)).rolling(20).mean())

    # ── D. 量价形态 ──
    df["vol_ratio"] = df["vol"] / g["vol"].transform(lambda s: s.rolling(20).mean())  # 量比
    df["vol_ratio_5"] = df["vol"] / g["vol"].transform(lambda s: s.rolling(5).mean())
    df["up_vol_share"] = (df["vol"] * (df["close"] > df["open"])) / (df["vol"] + EPS)  # 上涨量占比

    # 前向收益
    df["fwd_1d"] = g["close"].shift(-1) / df["close"] - 1
    df["fwd_5d"] = g["close"].shift(-5) / df["close"] - 1
    return df


def ic_ir(df: pd.DataFrame, factor: str, fwd: str, min_stocks: int = 30) -> tuple[float, float, int]:
    ics = []
    for _, s in df.dropna(subset=[factor, fwd]).groupby("trade_date"):
        if len(s) < min_stocks or s[factor].nunique() < 3 or s[fwd].nunique() < 3:
            continue
        ics.append(s[factor].corr(s[fwd], method="spearman"))
    ics = pd.Series(ics, dtype=float)
    if ics.empty or ics.std() == 0:
        return np.nan, np.nan, len(ics)
    return ics.mean(), ics.mean() / ics.std(), len(ics)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fwd", default="fwd_1d", choices=["fwd_1d", "fwd_5d"])
    args = ap.parse_args()

    df = build_panel()
    print(f"面板: {df['ts_code'].nunique()} 只 × {df['trade_date'].nunique()} 日")
    print(f"目标: {args.fwd}\n")

    factors = [
        # A. 单日形态
        "open_gap", "open_pos", "close_pos", "close_strength",
        "upper_shadow", "lower_shadow", "amplitude", "body_ratio",
        # B. 蜡烛形态
        "hammer", "shooting_star", "doji", "engulfing",
        # C. 学术认证
        "clv", "clv_2d", "max_ret20", "skew20", "high52", "amihud",
        # D. 量价
        "vol_ratio", "vol_ratio_5", "up_vol_share",
    ]

    rows = []
    for f in factors:
        m, ir, n = ic_ir(df, f, args.fwd)
        rows.append({"factor": f, "ic_mean": m, "icir": ir, "n_days": n})
    out = pd.DataFrame(rows).sort_values("icir", key=abs, ascending=False)

    print(f"{'因子':<18}{'IC均值':>10}{'ICIR':>10}{'n天':>8}  方向")
    for _, r in out.iterrows():
        direction = "负向(反转)" if r["icir"] < -0.05 else ("正向(动量)" if r["icir"] > 0.05 else "弱/无")
        print(f"{r['factor']:<18}{r['ic_mean']:>+10.4f}{r['icir']:>+10.3f}{int(r['n_days']):>8}  {direction}")


if __name__ == "__main__":
    main()
