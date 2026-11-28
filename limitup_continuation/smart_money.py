"""
主力行为学标签（研究版）。
Called by: banhou_radar_daily / alert flow.
No file I/O — pure tagging on factor rows.
"""
from __future__ import annotations

from typing import List, Tuple

import numpy as np
import pandas as pd

TAG_META = {
    "distribution_bait": (
        "诱多出货板",
        "高位/高连板+高换手+多次开板：吸引追板后次日低开砸盘，把散户留在山顶。",
    ),
    "wash_auction": (
        "对倒诱多",
        "极端放量但封单弱：制造「大资金进场」假象，实际对倒拉升诱跟风。",
    ),
    "fake_breakout": (
        "假突破收割",
        "突破平台却收盘位弱：引诱突破买盘，次日跌破打开止损链。",
    ),
    "climax_dump": (
        "情绪高潮派发",
        "连板高度过高+乖离过大：情绪顶用板出货，散户接最后一棒。",
    ),
    "late_seal_trap": (
        "尾盘偷袭板",
        "尾盘才封死：减少分时质疑，隔夜博弈收割次日冲高卖盘。",
    ),
    "healthy_thrust": (
        "良性主升",
        "早封、少开板、温和换手、趋势未破：更像主升推动而非收割。",
    ),
    "theme_resonance": (
        "主线共振",
        "科技主线+行业多股涨停：抱团行情，风险是跟错节奏。",
    ),
}


def tag_smart_money(r: pd.Series) -> Tuple[List[str], str]:
    tags: List[str] = []
    bias20 = float(r.get("bias_ma20") or np.nan)
    turn = float(r.get("turnover_ratio") or np.nan)
    opens = float(r.get("open_times") or 0)
    boards = float(r.get("limit_times") or 1)
    seal = float(r.get("seal_ratio") or np.nan)
    spike = float(r.get("vol_spike") or np.nan)
    first = float(r.get("first_seal_min") or np.nan)
    height = float(r.get("mkt_board_height") or np.nan)
    close_loc = float(r.get("close_loc") or np.nan)
    brk = float(r.get("break_platform") or 0)
    early = float(r.get("early_seal") or 0)
    tech = float(r.get("is_tech") or 0)
    ind_n = float(r.get("ind_limit_n") or np.nan)
    above20 = float(r.get("above_ma20") or 0)

    if (pd.notna(bias20) and bias20 >= 0.18) or boards >= 3:
        if (pd.notna(turn) and turn >= 18) or opens >= 2:
            tags.append("distribution_bait")
    if pd.notna(spike) and spike >= 3.0 and (pd.isna(seal) or seal < 0.05):
        tags.append("wash_auction")
    if brk >= 1 and (pd.notna(close_loc) and close_loc < 0.55):
        tags.append("fake_breakout")
    if pd.notna(height) and height >= 7 and pd.notna(bias20) and bias20 >= 0.12:
        tags.append("climax_dump")
    if pd.notna(first) and first >= 120:
        tags.append("late_seal_trap")

    healthy = (
        early >= 1
        and opens <= 1
        and (pd.isna(turn) or 4 <= turn <= 22)
        and above20 >= 1
        and "distribution_bait" not in tags
        and "climax_dump" not in tags
    )
    if healthy:
        tags.append("healthy_thrust")
    if tech >= 1 and pd.notna(ind_n) and ind_n >= 3:
        tags.append("theme_resonance")
    if not tags:
        tags.append("wash_auction" if pd.notna(spike) and spike >= 2 else "late_seal_trap")

    priority = [
        "distribution_bait",
        "climax_dump",
        "wash_auction",
        "fake_breakout",
        "late_seal_trap",
        "theme_resonance",
        "healthy_thrust",
    ]
    tags = sorted(set(tags), key=lambda t: priority.index(t) if t in priority else 99)
    name, tip = TAG_META.get(tags[0], (tags[0], ""))
    return tags, f"{name}：{tip}"


def apply_smart_money_tags(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    out = df.copy()
    tags_list, notes = [], []
    for _, r in out.iterrows():
        tags, note = tag_smart_money(r)
        tags_list.append("|".join(tags))
        notes.append(note)
    out["smart_money_tags"] = tags_list
    out["smart_money_note"] = notes
    out["harvest_risk"] = out["smart_money_tags"].apply(
        lambda s: int(
            any(
                t in str(s)
                for t in (
                    "distribution_bait",
                    "climax_dump",
                    "wash_auction",
                    "fake_breakout",
                    "late_seal_trap",
                )
            )
        )
    )
    return out
