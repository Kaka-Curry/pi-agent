#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pkg/factor/panel.py — 因子研究统一数据面板
==========================================
抽取自三份重复实现，口径与既有生产脚本保持一致。

口径铁律：
  - 信号日 d：因子只用 <= d 的数据（rolling 天然满足）
  - 前瞻收益：从 d 的【下一交易日】起算复利到下一月末（T+1），杜绝前视
  - 收益矩阵先过 data_hygiene.clean_ret_matrix（去除北交所新股 +2004% 等极值）

数据源：
  data/all_a/ret_matrix.parquet   1147 日 x ~5733 只 日收益（宽表）
  data/all_a/panel_long.parquet   602 万行 长表
      列：ts_code date open high low pre_close close ret_1d amount
          turnover_rate total_mv circ_mv pe pb industry market

已知局限（不掩饰）：
  - panel_long 的 pe / pb / total_mv 是否为财报 PIT 口径未验证。
    若其按公告日回填，则估值类因子存在前视风险。使用估值原子前请先跑
    test_fundamentals_freshness.py 确认。
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
RET = ROOT / "data" / "all_a" / "ret_matrix.parquet"
PANEL = ROOT / "data" / "all_a" / "panel_long.parquet"

MIN_STOCKS = 300      # 单期最少可用股票数，低于则跳过该期
N_DECILES = 10

# ---------------------------------------------------------------- 单位口径
# ⚠️ panel_long.parquet 落盘时【未】做单位归一，是 tushare 原始口径：
#      amount                 = 千元   (tushare daily)
#      total_mv / circ_mv     = 万元   (tushare daily_basic)
#      OHLC / pre_close       = 元
# 实测校验（20260924 全A 5557 只）：amount 均值 300,362 → 千元=3.0 亿/只，
#   与该日全市场成交额吻合；若按元读则=30 万元/只，明显失真。
# DATA_CONVENTIONS.md 的规范单位是 amount=元，且其存储口径表【未登记本表】，
#   pkg/data/loader.py 也【未覆盖本表】。跨表比量能前必须归一，否则错 1000 倍且不报错
#   （正是 DATA_CONVENTIONS.md「关键坑」第 1 条警告的失效模式）。
UNIT_TO_CANONICAL = {
    "amount": 1000.0,      # 千元 -> 元
    "total_mv": 10000.0,   # 万元 -> 元
    "circ_mv": 10000.0,    # 万元 -> 元
}

# 可作为原子的基础字段（panel_long 中真实存在的列）
RAW_COLS = [
    "open", "high", "low", "pre_close", "close", "ret_1d",
    "amount", "turnover_rate", "total_mv", "circ_mv", "pe", "pb",
]
GROUP_COLS = ["industry", "market"]


# ------------------------------------------------------------------ 日历
def month_end_dates(ret: pd.DataFrame) -> list[str]:
    """每个自然月的最后一个交易日（index 为 YYYYMMDD 字符串）。"""
    s = pd.Series(ret.index, index=ret.index)
    return [v.iloc[-1] for _, v in s.groupby(s.str[:6])]


def all_dates(ret: pd.DataFrame) -> list[str]:
    return list(ret.index)


# ------------------------------------------------------------------ 收益
def load_returns(clean: bool = True, verbose: bool = True) -> pd.DataFrame:
    """日收益宽表。index=YYYYMMDD(升序)，columns=ts_code。"""
    raw = pd.read_parquet(RET).sort_index()
    if not clean:
        return raw
    from data_hygiene import clean_ret_matrix, hygiene_report
    if verbose:
        print("  清洗前:", hygiene_report(raw, "raw"))
    ret = clean_ret_matrix(raw)
    if verbose:
        print("  清洗后:", hygiene_report(ret, "cleaned"))
    return ret


def forward_returns(ret: pd.DataFrame, dates: list[str]) -> pd.DataFrame:
    """
    未来 1 个月收益（T+1 起算，避免前视）：
    从月末 d 的【下一交易日】复利到下一月末。

    index = 月末日 d（信号日），values = 该期持有收益。
    注意：末尾日期因无下一月而被丢弃（dates[:-1]），这是有意的。
    """
    idx = list(ret.index)
    pos = {dt: i for i, dt in enumerate(idx)}
    rows, keys = [], []
    for i, d in enumerate(dates[:-1]):
        nxt = dates[i + 1]
        p = pos.get(d)
        if p is None or p + 1 >= len(idx):
            continue
        seg = ret.loc[idx[p + 1]:nxt]
        if seg.empty:
            continue
        fwd = np.expm1(np.log1p(seg).sum(min_count=1))
        rows.append(fwd)
        keys.append(d)
    return pd.DataFrame(rows, index=keys)


# ------------------------------------------------------------------ 日频字段
def load_daily_fields(
    cols: list[str] | None = None,
    start: str | None = None,
    end: str | None = None,
    as_float32: bool = True,
    canonical_units: bool = True,
    verbose: bool = True,
) -> dict[str, pd.DataFrame]:
    """
    把 panel_long 的指定列透视成 {列名: 日频宽表}。
    index=YYYYMMDD(升序)，columns=ts_code。

    start / end 用来裁窗口（'20200101' 形式），可显著降低内存。

    canonical_units=True（默认）：按 UNIT_TO_CANONICAL 转成规范单位（元）。
      设为 False 可拿到 tushare 原始口径（千元 / 万元），仅在核对上游时使用。
    """
    cols = list(cols or RAW_COLS)
    import pyarrow.parquet as pq

    filters = []
    if start:
        filters.append(("date", ">=", start))
    if end:
        filters.append(("date", "<=", end))

    tbl = pq.read_table(
        PANEL, columns=["ts_code", "date"] + cols,
        filters=filters if filters else None,
    )
    df = tbl.to_pandas()
    if verbose:
        print(f"  panel_long 载入 {len(df):,} 行 "
              f"({df['date'].min()} -> {df['date'].max()})，"
              f"单位{'已归一->元' if canonical_units else '保持tushare原始(千元/万元)'}")

    out: dict[str, pd.DataFrame] = {}
    for c in cols:
        w = df.pivot(index="date", columns="ts_code", values=c).sort_index()
        # pandas 3.0 的 pd.to_numeric 不再接受二维 DataFrame，故仅在确有非数值列时逐列转换
        if not all(pd.api.types.is_numeric_dtype(d) for d in w.dtypes):
            w = w.apply(pd.to_numeric, errors="coerce")
        if canonical_units and c in UNIT_TO_CANONICAL:
            w = w * UNIT_TO_CANONICAL[c]
        if as_float32:
            w = w.astype("float32")
        out[c] = w
    return out


def load_groups(
    cols: list[str] | None = None,
    start: str | None = None,
    end: str | None = None,
) -> dict[str, pd.DataFrame]:
    """分组字段（industry / market），保持字符串，不做数值转换。"""
    cols = list(cols or GROUP_COLS)
    import pyarrow.parquet as pq

    filters = []
    if start:
        filters.append(("date", ">=", start))
    if end:
        filters.append(("date", "<=", end))

    tbl = pq.read_table(
        PANEL, columns=["ts_code", "date"] + cols,
        filters=filters if filters else None,
    )
    df = tbl.to_pandas()
    out: dict[str, pd.DataFrame] = {}
    for c in cols:
        out[c] = df.pivot(index="date", columns="ts_code", values=c).sort_index()
    return out


def align_to(panel: dict[str, pd.DataFrame], ref: pd.DataFrame
             ) -> dict[str, pd.DataFrame]:
    """把一组宽表对齐到 ref 的 index 与 columns。"""
    return {
        k: v.reindex(index=ref.index, columns=ref.columns)
        for k, v in panel.items()
    }
