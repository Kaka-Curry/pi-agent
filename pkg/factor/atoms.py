#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pkg/factor/atoms.py — 原子层
===========================
表达式树的叶子节点。分两类：

  RAW       直接取自 panel_long 的原始字段（无加工）
  SEMANTIC  预定义的有经济含义派生量，作为搜索起点（避免搜索器从零瞎试）

方向约定：所有语义原子已统一为「值越大 => 预期未来收益越高」的直觉方向，
便于人读。但搜索器不依赖该先验（允许 neg / sub 反转）。

已知局限：
  pe / pb / total_mv 是否财报 PIT 口径未验证（见 panel.py 顶部说明）。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import panel as P

RAW_ATOMS = [
    "close", "high", "low", "open", "pre_close", "ret_1d",
    "amount", "turnover_rate", "total_mv", "circ_mv", "pe", "pb",
]

# 语义原子 -> 中文释义（报告里展示，也是人工审阅的抓手）
SEMANTIC_DOC: dict[str, str] = {
    "ep": "盈利收益率 1/PE（仅 pe>0）",
    "bp": "账面市值比 1/PB（仅 pb>0）",
    "size": "-log(总市值)，小市值为正",
    "log_amount": "log(成交额)，流动性",
    "log_turnover": "log(换手率)",
    "illiq": "-log(成交额)，非流动性",
    "close_pos": "(close-low)/(high-low)，日内收盘位置",
    "hl_range": "(high-low)/pre_close，振幅",
    "gap": "open/pre_close-1，跳空",
    "ret_1d": "日收益",
}

_SMALL = 1e-9


def build_semantic(raw: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """由 RAW 字段派生语义原子。缺失字段自动跳过。"""
    out: dict[str, pd.DataFrame] = {}

    if "pe" in raw:
        pe = raw["pe"].replace([np.inf, -np.inf], np.nan)
        out["ep"] = 1.0 / pe.where(pe > 0)
    if "pb" in raw:
        pb = raw["pb"].replace([np.inf, -np.inf], np.nan)
        out["bp"] = 1.0 / pb.where(pb > 0)
    if "total_mv" in raw:
        mv = raw["total_mv"].replace([np.inf, -np.inf], np.nan)
        out["size"] = -np.log(mv.where(mv > 0))
    if "amount" in raw:
        amt = raw["amount"].replace([np.inf, -np.inf], np.nan)
        pos = amt.where(amt > 0)
        out["log_amount"] = np.log(pos)
        out["illiq"] = -np.log(pos)
    if "turnover_rate" in raw:
        tr = raw["turnover_rate"].replace([np.inf, -np.inf], np.nan)
        out["log_turnover"] = np.log(tr.where(tr > 0))
    if {"high", "low", "close"} <= set(raw):
        hi, lo, cl = raw["high"], raw["low"], raw["close"]
        rng = (hi - lo).replace(0.0, np.nan)
        out["close_pos"] = (cl - lo) / rng
        if "pre_close" in raw:
            pc = raw["pre_close"].replace(0.0, np.nan)
            out["hl_range"] = (hi - lo) / pc
    if {"open", "pre_close"} <= set(raw):
        pc = raw["pre_close"].replace(0.0, np.nan)
        out["gap"] = raw["open"] / pc - 1.0

    return {k: v for k, v in out.items() if v is not None}


def load_atom_panel(
    start: str | None = None,
    end: str | None = None,
    include_raw: bool = True,
    include_semantic: bool = True,
    verbose: bool = True,
) -> tuple[dict[str, pd.DataFrame], pd.DataFrame | None]:
    """
    返回 (原子面板, 行业面板)。
    原子面板 index=交易日升序，columns=ts_code。

    include_raw 建议保持 True：语义原子需要原始字段派生，即使最终不暴露 raw。
    """
    raw = P.load_daily_fields(P.RAW_COLS, start=start, end=end, verbose=verbose)
    atoms: dict[str, pd.DataFrame] = {}
    if include_semantic:
        atoms.update(build_semantic(raw))
    if include_raw:
        atoms.update({k: v for k, v in raw.items()})

    ind = None
    if include_semantic:
        try:
            ind = P.load_groups(["industry"], start=start, end=end)["industry"]
        except Exception as exc:  # noqa: BLE001
            if verbose:
                print(f"  [warn] industry 面板载入失败，行业中性化不可用: {exc}")
            ind = None

    if verbose:
        print(f"  原子数: {len(atoms)}（raw={len(raw) if include_raw else 0}, "
              f"semantic={len(SEMANTIC_DOC) if include_semantic else 0} 上限）")
    return atoms, ind
