# -*- coding: utf-8 -*-
"""因子 IC 加权 vs 等权组合 的对比。

问题：score_v3 用固定权重组合因子，量化标准做法是"按历史 IC 动态加权"。
本实验在原始因子层面测：滚动 IC 加权 是否比 等权/固定权 提升复合分的横截面 IC。

无前视：t 日权重用 [t-60, t] 的历史 IC，预测 t+5 收益。
"""
from __future__ import annotations

import warnings
warnings.filterwarnings("ignore")

import numpy as np
import pandas as pd

ROOT_IN = "data/input_data_with_factors.csv"
FACTORS = ["ret_5d", "ret_20d", "ret_60d", "bias_ma20", "bias_ma60",
           "vol_20d", "vol_60d", "vol_ratio_5_20", "close_loc", "upper_shadow_ratio"]
IC_WINDOW = 60


def main() -> None:
    df = pd.read_csv(ROOT_IN, dtype={"ts_code": str})
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)

    # 前向收益
    g = df.groupby("ts_code", group_keys=False)
    df["fwd_5d"] = g["close"].shift(-5) / df["close"] - 1

    # 因子横截面 z-score
    for f in FACTORS:
        df[f] = pd.to_numeric(df[f], errors="coerce")
        df[f + "_z"] = df.groupby("trade_date")[f].transform(
            lambda s: (s - s.mean()) / (s.std() + 1e-9))

    # 每日每因子 IC（横截面 Spearman vs fwd_5d）
    daily_ics = []
    for d, sub in df.dropna(subset=["fwd_5d"]).groupby("trade_date"):
        row = {"trade_date": d}
        for f in FACTORS:
            s = sub[[f, "fwd_5d"]].dropna()
            row[f] = s[f].corr(s["fwd_5d"], method="spearman") if len(s) >= 30 else np.nan
        daily_ics.append(row)
    ic_df = pd.DataFrame(daily_ics).set_index("trade_date").sort_index()

    # 滚动 IC（60 日均值）
    roll_ic = ic_df.rolling(IC_WINDOW, min_periods=20).mean()

    # 组合
    z_cols = [f + "_z" for f in FACTORS]
    z = df.set_index("trade_date")[z_cols]

    # 等权
    equal = z.mean(axis=1)

    # IC 加权（权重 = 滚动 IC，截断到 >=0；符号保留：正IC给正权）
    w = roll_ic[FACTORS]
    w_pos = w.clip(lower=0)
    w_pos_sum = w_pos.sum(axis=1).replace(0, np.nan)
    icw = (z.values * w_pos.reindex(z.index).values).sum(axis=1) / w_pos_sum.reindex(z.index).values

    # 带符号 IC 加权（负 IC = 反转，不截断）
    w_sign_sum = w.abs().sum(axis=1).replace(0, np.nan)
    icw_sign = (z.values * w.reindex(z.index).values).sum(axis=1) / w_sign_sum.reindex(z.index).values

    # 评价：复合分的横截面 IC（预测 fwd_5d）
    def eval_ic(score: pd.Series) -> tuple[float, float]:
        m = pd.DataFrame({"s": score, "fwd": df.set_index("trade_date")["fwd_5d"]}).dropna()
        ics = []
        for _, sub in m.groupby(level=0):
            if len(sub) >= 30 and sub["s"].nunique() >= 3:
                ics.append(sub["s"].corr(sub["fwd"], method="spearman"))
        ics = pd.Series(ics)
        return ics.mean(), ics.mean() / ics.std() if ics.std() > 0 else 0

    eq_ic, eq_ir = eval_ic(equal)
    icw_ic, icw_ir = eval_ic(pd.Series(icw, index=z.index))
    icws_ic, icws_ir = eval_ic(pd.Series(icw_sign, index=z.index))

    print("=" * 60)
    print("因子组合方式对比（预测 fwd_5d）")
    print("=" * 60)
    print(f"  等权组合          IC={eq_ic:+.4f}  ICIR={eq_ir:+.3f}")
    print(f"  IC 加权(截断负值)  IC={icw_ic:+.4f}  ICIR={icw_ir:+.3f}")
    print(f"  带符号IC加权(反转) IC={icws_ic:+.4f}  ICIR={icws_ir:+.3f}")
    print(f"  带符号 vs 截断     ΔIC={icws_ic-icw_ic:+.4f}  ΔICIR={icws_ir-icw_ir:+.3f}")

    # 最近一日的权重（看看 IC 加权实际给谁高权重）
    print("\n最近一日各因子滚动 IC 及权重:")
    last = roll_ic.iloc[-1]
    print(f"  {'因子':<20}{'滚动IC':>10}{'权重(截断)':>12}")
    for f in FACTORS:
        ic = last[f]
        wgt = max(ic, 0) if not pd.isna(ic) else 0
        print(f"  {f:<20}{ic:>+10.4f}{wgt:>12.4f}")


if __name__ == "__main__":
    main()
