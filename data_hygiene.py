#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
data_hygiene.py — 全A面板数据清洗地基（所有下游实证共用）
============================================================
为什么需要（真实发现，2026-08-15）：
  真·全A ret_matrix 里最大单日收益 = +2004.0（+200,400%，920227.BJ 北交所新股），
  另有 338 个 >+100%、562 个 >+50%。A股单日涨跌幅上限最高 30%（北交所），
  超过即数据错误（多为上市首日 pre_close 基准失效）。
  这些极值会彻底破坏任何"收益型"回测：单个 +200400% 就能造出 65% 年化、MDD 698%。

关键区分（务必牢记）：
  - RankIC 类指标基于排名 → 对极值免疫 → 无需清洗也可信。
  - 收益型回测（组合净值/MDD/年化）→ 被极值彻底污染 → 必须先清洗。

清洗规则（保守、可解释、不引入前视）：
  1. IPO 剔除：每只股票上市后前 N 个交易日剔除（默认 20），去掉新股首日/次新炒作的
     基准失效与极端波动。用"该股在面板中出现的前 N 行"近似上市初期。
  2. 极值剔除：|ret_1d| > MAX_ABS_RET（默认 0.5 = 50%）置为 NaN。
     依据：A股主板 ±10%、创业板/科创板 ±20%、北交所 ±30%，50% 已远超所有制度上限，
     超出者必为数据错误而非真实可交易收益。注意是"置 NaN 剔除"而非"截断保留"，
     因为这些价格本身不可信，截断会保留一个虚构的 +50% 收益。
  3. 流动性过滤（可选）：日成交额 < MIN_AMOUNT（千元）视为不可交易，置 NaN。
     默认 0 = 关闭，交由调用方按策略容量决定。

用法：
  from data_hygiene import clean_panel, clean_ret_matrix, max_drawdown
  panel = clean_panel(panel_long_df)
  ret   = clean_ret_matrix(ret_matrix_df)   # 宽表(date x ts_code)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# ---- 清洗参数（集中在此，便于审计与敏感性测试）----
IPO_SKIP_DAYS = 20      # 剔除每股面板内前 N 个交易日
MAX_ABS_RET = 0.50      # |日收益| 超过此值判为数据错误（远超北交所 30% 制度上限）
MIN_AMOUNT_KYUAN = 0.0  # 日成交额下限(千元)，0=不过滤


def hygiene_report(ret: pd.DataFrame, label: str = "") -> dict:
    """对宽表收益矩阵出一份可审计的极值体检报告。"""
    v = ret.values.astype(float)
    f = v[~np.isnan(v)]
    if len(f) == 0:
        return {"label": label, "n": 0}
    return {
        "label": label,
        "n_obs": int(len(f)),
        "min": round(float(f.min()), 4),
        "max": round(float(f.max()), 4),
        "n_gt_50pct": int((f > 0.5).sum()),
        "n_gt_100pct": int((f > 1.0).sum()),
        "n_lt_neg50pct": int((f < -0.5).sum()),
        "p99_9": round(float(np.percentile(f, 99.9)), 4),
    }


def clean_panel(panel: pd.DataFrame,
                ipo_skip: int = IPO_SKIP_DAYS,
                max_abs_ret: float = MAX_ABS_RET,
                min_amount: float = MIN_AMOUNT_KYUAN) -> pd.DataFrame:
    """
    清洗长表面板。要求列含 ts_code,date,ret_1d（amount 可选）。
    返回新 DataFrame（不改原对象），并附 _hygiene_dropped 属性说明剔除量。
    """
    df = panel.copy()
    n0 = len(df)
    df = df.sort_values(["ts_code", "date"])

    # 1) IPO 初期剔除：每股前 ipo_skip 行
    if ipo_skip > 0:
        rank_in_stock = df.groupby("ts_code").cumcount()
        df = df[rank_in_stock >= ipo_skip]
    n_after_ipo = len(df)

    # 2) 极值剔除（置 NaN 后丢弃，不做截断保留）
    if max_abs_ret is not None:
        bad = df["ret_1d"].abs() > max_abs_ret
        df = df[~bad]
    n_after_ext = len(df)

    # 3) 流动性过滤
    if min_amount and "amount" in df.columns:
        df = df[df["amount"].fillna(0) >= min_amount]

    df = df.reset_index(drop=True)
    df.attrs["_hygiene"] = {
        "rows_in": n0,
        "dropped_ipo": n0 - n_after_ipo,
        "dropped_extreme": n_after_ipo - n_after_ext,
        "dropped_illiquid": n_after_ext - len(df),
        "rows_out": len(df),
        "ipo_skip_days": ipo_skip,
        "max_abs_ret": max_abs_ret,
    }
    return df


def clean_ret_matrix(ret: pd.DataFrame,
                     ipo_skip: int = IPO_SKIP_DAYS,
                     max_abs_ret: float = MAX_ABS_RET) -> pd.DataFrame:
    """
    清洗宽表收益矩阵 (index=date, columns=ts_code)。
    - 每列（个股）首个非 NaN 之后的前 ipo_skip 个观测置 NaN（IPO 初期）
    - |ret| > max_abs_ret 置 NaN（数据错误）
    """
    r = ret.copy().astype(float)

    # 极值置 NaN
    if max_abs_ret is not None:
        r = r.mask(r.abs() > max_abs_ret)

    # IPO 初期：每列有效观测的前 ipo_skip 个置 NaN
    if ipo_skip > 0:
        valid = r.notna()
        # 每列累计有效观测序号（从 0 开始）
        order = valid.cumsum() - 1
        r = r.mask(valid & (order < ipo_skip))

    return r


def max_drawdown(equity: pd.Series | np.ndarray) -> float:
    """
    正确的百分比最大回撤（相对峰值），返回正数小数（0.35 = -35%）。
    修复历史 bug：旧代码用 (cummax - equity).max() 得到的是绝对跌幅，
    在净值增长后会给出 >1 的不可能值（曾出现 6.98 = 698%）。
    """
    e = pd.Series(np.asarray(equity, dtype=float)).dropna()
    if len(e) == 0:
        return float("nan")
    if (e <= 0).any():  # 净值触零/为负，回撤记为 100%
        return 1.0
    peak = e.cummax()
    dd = (peak - e) / peak
    return float(dd.max())


def equity_from_returns(period_returns: pd.Series | np.ndarray) -> pd.Series:
    """由周期收益序列复利成净值曲线（起点 1.0）。"""
    r = pd.Series(np.asarray(period_returns, dtype=float)).fillna(0.0)
    return (1.0 + r).cumprod()


def perf_stats(period_returns: pd.Series | np.ndarray,
               periods_per_year: float) -> dict:
    """
    统一的绩效统计：几何年化 + 正确 MDD + 年化波动 + Calmar。
    periods_per_year: 日频=252，月频=12。
    """
    r = pd.Series(np.asarray(period_returns, dtype=float)).dropna()
    if len(r) == 0:
        return {}
    eq = equity_from_returns(r)
    n_years = len(r) / periods_per_year
    ann_ret = float(eq.iloc[-1] ** (1 / n_years) - 1) if n_years > 0 and eq.iloc[-1] > 0 else float("nan")
    vol = float(r.std() * np.sqrt(periods_per_year))
    mdd = max_drawdown(eq)
    return {
        "ann_ret": round(ann_ret, 4),
        "vol": round(vol, 4),
        "MDD": round(mdd, 4),
        "Calmar": round(ann_ret / mdd, 3) if mdd and mdd > 0 and not np.isnan(ann_ret) else None,
        "sharpe_naive": round(ann_ret / vol, 3) if vol > 0 and not np.isnan(ann_ret) else None,
        "n_periods": int(len(r)),
    }


if __name__ == "__main__":
    from pathlib import Path
    root = Path(__file__).resolve().parent
    rm = pd.read_parquet(root / "data" / "all_a" / "ret_matrix.parquet")
    print("清洗前:", hygiene_report(rm, "raw"))
    rc = clean_ret_matrix(rm)
    print("清洗后:", hygiene_report(rc, "cleaned"))
