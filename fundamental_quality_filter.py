"""
fundamental_quality_filter.py — OQS式质地入选闸门 (实验 #2 产出)
================================================================
用途：在 ML 动量排序之外，先做一层「基本面质地硬排除」——把亏损股/极端
      泡沫股从候选池剔除，避免选中无盈利、估值失控的标的(对应 OQS 🔴)。

设计依据(见 ml_quality_filter_test.py 的 walk-forward 验证)：
  - 闸门会剔除 ML top10% 选股里的 ~26.7% (亏损/泡沫)，确能挡垃圾；
  - 但过滤后 5日真实收益略降(+1.29% vs +1.42%)，IC 由 +0.0210 降到 +0.0034
    → 说明它降风险、略牺牲短线动量。故定位为「风险硬排除」，不是排序特征。

数据依赖：panel_long.parquet 的 pe/pb (已验证 total_mv 稀疏不可靠，未使用)。
阈值(可调)： pe in (0,200] 且 pb <= 30
================================================================
"""
from __future__ import annotations
import pandas as pd

PANEL_PARQUET = "data/all_a/panel_long.parquet"

PE_MAX = 200.0
PB_MAX = 30.0


def quality_ok_series(df: pd.DataFrame) -> pd.Series:
    """对含 pe/pb 列的 DataFrame，返回每只(行)是否通过质地闸门。"""
    pe = pd.to_numeric(df["pe"], errors="coerce")
    pb = pd.to_numeric(df["pb"], errors="coerce")
    ok = pe.notna() & (pe > 0) & (pe <= PE_MAX) & pb.notna() & (pb <= PB_MAX)
    return ok.fillna(False)


def attach_quality(df: pd.DataFrame,
                   date_col: str = "trade_date",
                   code_col: str = "ts_code") -> pd.DataFrame:
    """把 pe/pb 从 panel_long 并入 df(需含 ts_code + trade_date)，新增 quality_ok 列。"""
    pan = pd.read_parquet(PANEL_PARQUET)
    pan["date"] = pd.to_datetime(pan["date"])
    fund = pan[["ts_code", "date", "pe", "pb"]].copy()
    fund["ts_code"] = fund["ts_code"].astype(str)
    out = df.merge(fund, left_on=[code_col, date_col], right_on=["ts_code", "date"], how="left")
    out = out.drop(columns=["date"] if "date" in out.columns and date_col != "date" else [])
    out["quality_ok"] = quality_ok_series(out)
    return out


def demo_latest() -> pd.DataFrame:
    """对最新交易日候选池演示：返回每只的质量状态与 PE/PB。"""
    from ml_model_retrain import load_and_prepare_panel
    panel, _ = load_and_prepare_panel()
    panel = attach_quality(panel)
    latest = panel["trade_date"].max()
    sub = panel[panel["trade_date"] == latest].copy()
    sub["pe"] = pd.to_numeric(sub["pe"], errors="coerce")
    sub["pb"] = pd.to_numeric(sub["pb"], errors="coerce")
    sub = sub.sort_values("ts_code")
    return sub[["ts_code", "quality_ok", "pe", "pb"]]


if __name__ == "__main__":
    res = demo_latest()
    n = len(res)
    passed = int(res["quality_ok"].sum())
    print(f"最新候选池 {n} 只 | 通过质地闸门 {passed} 只 | 被排除(🔴) {n-passed} 只")
    excl = res[~res["quality_ok"]]
    print(f"\n被排除标的(pe/pb 缺失或越界，多为亏损/泡沫):")
    for _, r in excl.iterrows():
        pe = f"{r['pe']:.1f}" if pd.notna(r["pe"]) else "NaN"
        pb = f"{r['pb']:.1f}" if pd.notna(r["pb"]) else "NaN"
        print(f"  {r['ts_code']:<12s} pe={pe:<8s} pb={pb}")
