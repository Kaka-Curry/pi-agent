# -*- coding: utf-8 -*-
"""股票池与本地行情文件的同步状态。"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from scoring import MIN_TRADING_DAYS
from universe import CANDIDATE_TS_CODES, format_code_name

POOL_SYNC_PATH = Path("./output/pool_sync.json")


def analyze_pool_membership(existing_df: pd.DataFrame | None) -> dict:
    pool = set(CANDIDATE_TS_CODES)
    in_file = set(existing_df["ts_code"].unique()) if existing_df is not None else set()
    added = sorted(pool - in_file)
    removed = sorted(in_file - pool)
    need_backfill = []
    if existing_df is not None:
        for code in pool:
            if int((existing_df["ts_code"] == code).sum()) < MIN_TRADING_DAYS:
                need_backfill.append(code)
    return {
        "pool_size": len(pool),
        "file_size": len(in_file),
        "added": added,
        "removed": removed,
        "need_backfill": sorted(set(need_backfill) | set(added)),
    }


def save_pool_sync(info: dict, download_stats: dict | None = None) -> Path:
    payload = {**info, "download": download_stats or {}}
    POOL_SYNC_PATH.parent.mkdir(parents=True, exist_ok=True)
    POOL_SYNC_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return POOL_SYNC_PATH


def format_pool_sync_summary(info: dict) -> str:
    """
    added：已在 universe.py，但本地 input_data.csv 尚无该股（不是「刚写进 universe」）。
    need_backfill：历史条数不足 MIN_TRADING_DAYS（含 added）。
    """
    lines = [f"股票池 {info['pool_size']} 只；本地行情文件 {info['file_size']} 只。"]
    added = info.get("added") or []
    need_backfill = info.get("need_backfill") or []
    extra_backfill = sorted(set(need_backfill) - set(added))

    if added:
        lines.append(
            "本地待下载（已在 universe.py）: "
            + ", ".join(format_code_name(c) for c in added)
        )
    if extra_backfill:
        lines.append(
            "需历史回补（本地已有但条数不足）: "
            + ", ".join(format_code_name(c) for c in extra_backfill)
        )
    if info.get("removed"):
        lines.append("已从池移出（本地将剔除）: " + ", ".join(format_code_name(c) for c in info["removed"]))
    if not any([added, extra_backfill, info.get("removed")]):
        lines.append("股票池与本地数据一致，仅做增量行情更新。")
    return "\n".join(lines)
