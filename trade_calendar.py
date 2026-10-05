# -*- coding: utf-8 -*-
"""交易日历解析：认节假日的「下一交易日」，降级必须出声。

由来（2026-09-27，G14 补跑）：多处把「下一交易日」写成 `asof + 1 天，只跳周末`
（`while weekday() >= 5: +1`），**不认节假日** ⇒ 2026-09-24 收盘后算出的下一交易日
成了 20260925（中秋节休市），`output/prewave_now_plan.json` 的执行日落在休市日，
计划当天根本无从执行。交易所日历口径与仓库既有用法一致：
tushare `trade_cal(exchange="SSE", is_open=1)`（见 fetch_limit_flow_data.py /
limitup_t1_lens.py）。

用法：
    from trade_calendar import next_trade_day_with_source
    day, src = next_trade_day_with_source("20260924")
    # ('20260928', 'tushare_trade_cal')

取不到日历（无 token / 无网络 / tushare 未装）时**不静默降级**：退回跳周末，
并把来源标成 `weekday_fallback(<原因>)` —— 调用方必须把它写进产物，让
「这份计划的执行日是猜的」可见。
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Iterable, Optional, Sequence

ROOT = Path(__file__).resolve().parent
TOKEN_FILE = ROOT / "tushare_token.txt"

# 日历窗口：一次取 asof 之后约 400 天，够覆盖长假；按 (start, end) 缓存
_CACHE: dict[tuple[str, str], list[str]] = {}


def _to_date(x) -> dt.date:
    """接受 'YYYYMMDD' / 'YYYY-MM-DD' / date / datetime / pd.Timestamp。"""
    if isinstance(x, dt.datetime):
        return x.date()
    if isinstance(x, dt.date):
        return x
    s = str(x).strip().replace("-", "")[:8]
    if len(s) != 8 or not s.isdigit():
        raise ValueError(f"无法识别的日期：{x!r}")
    return dt.datetime.strptime(s, "%Y%m%d").date()


def open_days(
    start,
    end,
    *,
    token_file: Optional[Path] = None,
    exchange: str = "SSE",
) -> list[str]:
    """交易所开市日（'YYYYMMDD' 升序）。取不到就抛异常，不返回假数据。"""
    s, e = _to_date(start).strftime("%Y%m%d"), _to_date(end).strftime("%Y%m%d")
    key = (s, e)
    if key in _CACHE:
        return _CACHE[key]

    import tushare as ts  # 延迟导入：不在导入期强制依赖

    tf = Path(token_file) if token_file else TOKEN_FILE
    if not tf.is_file():
        raise FileNotFoundError(f"缺交易日历所需 token 文件：{tf}")
    token = tf.read_text(encoding="utf-8").strip()
    if not token:
        raise ValueError(f"token 文件为空：{tf}")

    cal = ts.pro_api(token).trade_cal(exchange=exchange, start_date=s, end_date=e)
    days = sorted(
        str(d) for d in cal.loc[cal["is_open"] == 1, "cal_date"].tolist()
    )
    if not days:
        raise ValueError(f"日历返回空窗口 {s}-{e}（exchange={exchange}）")
    _CACHE[key] = days
    return days


def _weekday_skip(asof, n: int = 1) -> dt.date:
    """旧口径：只跳周末（不认节假日）。仅作降级用。"""
    d = _to_date(asof)
    step = 0
    while step < n:
        d += dt.timedelta(days=1)
        if d.weekday() < 5:
            step += 1
    return d


def next_trade_day(
    asof,
    n: int = 1,
    *,
    cal: Optional[Sequence[str]] = None,
) -> Optional[str]:
    """asof **之后**第 n 个交易日（'YYYYMMDD'）；窗口内没有则 None。

    cal 传入交易日序列（'YYYYMMDD'）可完全离线；不传则走 tushare 日历。
    """
    d = _to_date(asof)
    key = d.strftime("%Y%m%d")
    days: Iterable[str] = (
        sorted(set(str(c) for c in cal))
        if cal is not None
        else open_days(key, (d + dt.timedelta(days=400)).strftime("%Y%m%d"))
    )
    future = [x for x in days if x > key]
    if len(future) >= n:
        return future[n - 1]
    return None


def next_trade_day_with_source(asof, n: int = 1) -> tuple[str, str]:
    """(下一交易日, 来源)。来源 = 'tushare_trade_cal' 或 'weekday_fallback(<原因>)'。"""
    try:
        day = next_trade_day(asof, n)
        if day:
            return day, "tushare_trade_cal"
        reason = "日历窗口内无后续交易日"
    except Exception as exc:  # noqa: BLE001 —— 降级但必须带原因
        reason = f"{type(exc).__name__}: {exc}"
    reason = " ".join(str(reason).split())[:160]
    return _weekday_skip(asof, n).strftime("%Y%m%d"), f"weekday_fallback({reason})"
