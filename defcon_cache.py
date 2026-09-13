# -*- coding: utf-8 -*-
"""
DEFCON 快照缓存：确保同一管线运行内所有模块使用同一 DEFCON 判定。

问题：signal_demo / holdings_guardian / generate_position_action_plan 各自调用
detect_market_crisis()，可能因数据时间差导致 DEFCON 不一致。

方案：daily_core 首先计算 DEFCON 并写入 CRISIS_JSON；后续模块通过 get_defcon()
读取缓存。若缓存不存在或不匹配请求日期，则重新计算并更新缓存。

用法:
    # 替代 detect_market_crisis(as_of=...)
    from defcon_cache import get_defcon
    crisis = get_defcon(as_of=as_of_ts)
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from market_crisis_alert import (
    CRISIS_JSON,
    CrisisSnapshot,
    PRICE_PATH,
    detect_market_crisis,
)

# 缓存有效期内允许多少秒偏差（同一交易日内视为有效）
_CACHE_TOLERANCE_DAYS = 0


def _load_cached() -> CrisisSnapshot | None:
    """从 CRISIS_JSON 加载最近一次缓存的 DEFCON 快照。"""
    if not CRISIS_JSON.exists():
        return None
    try:
        raw = json.loads(CRISIS_JSON.read_text(encoding="utf-8"))
        keys = CrisisSnapshot.__dataclass_fields__
        return CrisisSnapshot(**{k: raw[k] for k in keys if k in raw})
    except Exception as exc:
        # 2026-09-03 修正（第 6 波静默失效治理）：原 `except: return None` 静默。
        # 缓存损坏 → 每轮都重新计算（**方向是安全的**，但会静默变慢，
        # 且"缓存一直读不出来"这个故障永远不会暴露）。现在显式告警一次。
        print(f"[defcon_cache] ⚠️ DEFCON 缓存解析失败（{type(exc).__name__}: {exc}）"
              f"→ {CRISIS_JSON} 损坏，本轮改为重新计算（结果仍可信，但每轮都会重算）")
        return None


def _is_cache_valid(cached: CrisisSnapshot | None, as_of: pd.Timestamp | None) -> bool:
    """判断缓存是否对请求日期有效。"""
    if cached is None:
        return False
    if as_of is None:
        return True  # 无指定日期 → 用缓存
    cached_date = pd.to_datetime(cached.trade_date)
    requested_date = pd.to_datetime(as_of)
    # 同一交易日 → 缓存有效
    return cached_date.date() == requested_date.date()


def _save_cache(crisis: CrisisSnapshot) -> None:
    """将 DEFCON 快照写入 CRISIS_JSON。"""
    CRISIS_JSON.parent.mkdir(parents=True, exist_ok=True)
    CRISIS_JSON.write_text(
        json.dumps(crisis.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def get_defcon(
    prices: pd.DataFrame | None = None,
    *,
    as_of: pd.Timestamp | str | None = None,
    compute_streak: bool = True,
    force_refresh: bool = False,
) -> CrisisSnapshot:
    """
    获取 DEFCON 快照（带缓存）。

    优先从 CRISIS_JSON 读取缓存；若缓存不存在、日期不匹配或 force_refresh=True，
    则重新调用 detect_market_crisis() 计算并更新缓存。

    参数同 detect_market_crisis()，额外支持 force_refresh。
    """
    if not force_refresh:
        cached = _load_cached()
        if _is_cache_valid(cached, as_of if as_of is not None else None):
            # 缓存命中；若请求方需要 streak 但缓存中 streak=0，则重新计算
            if compute_streak and cached.streak_days == 0 and cached.active:
                pass  # fall through to recompute
            else:
                return cached

    # 缓存未命中 → 重新计算
    crisis = detect_market_crisis(
        prices=prices,
        as_of=as_of,
        compute_streak=compute_streak,
    )
    # 仅缓存当日快照：若请求日期为 None（= 最新日）或与数据最新日一致时才写缓存。
    # 历史日期（hangover 检查）不覆盖缓存。
    if as_of is None or _is_latest_date(crisis, prices):
        _save_cache(crisis)
    return crisis


def _is_latest_date(crisis: CrisisSnapshot, prices: pd.DataFrame | None) -> bool:
    """判断 crisis.trade_date 是否为数据中的最新交易日。"""
    try:
        if prices is not None:
            latest = pd.to_datetime(prices["trade_date"]).max()
            return pd.to_datetime(crisis.trade_date).date() == latest.date()
        # 无 prices 传入 → 读 PRICE_PATH 判断
        if PRICE_PATH.exists():
            df = pd.read_csv(PRICE_PATH, usecols=["trade_date"], nrows=1)
            # 只读最后一行
            df_full = pd.read_csv(PRICE_PATH, usecols=["trade_date"])
            latest = pd.to_datetime(df_full["trade_date"]).max()
            return pd.to_datetime(crisis.trade_date).date() == latest.date()
    except Exception as exc:
        # 2026-09-03 修正（第 6 波静默失效治理）：原 `except: pass` 后 return False。
        # False = "缓存不是最新" → 走重算，方向安全；但**判断失败**与
        # "确实不是最新"混为一谈，行情文件坏了也看不出来。
        print(f"[defcon_cache] ⚠️ 最新交易日判断失败（{type(exc).__name__}: {exc}）"
              f"→ 无法确认 DEFCON 日期是否最新，按『非最新』处理并重新计算")
    return False


def clear_cache() -> None:
    """清除 DEFCON 缓存（用于管线开始前强制刷新）。"""
    if CRISIS_JSON.exists():
        CRISIS_JSON.unlink()


if __name__ == "__main__":
    snap = get_defcon()
    print(json.dumps(snap.to_dict(), ensure_ascii=False, indent=2))
    print(f"\n缓存文件: {CRISIS_JSON}")
