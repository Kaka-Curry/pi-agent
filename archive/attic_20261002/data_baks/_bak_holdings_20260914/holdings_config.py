# -*- coding: utf-8 -*-
"""实盘持仓配置（generate_position_action_plan / 复盘 / 卫星仓共用）。"""

from __future__ import annotations

from datetime import datetime

PLAN_DATE = datetime.now().strftime("%Y-%m-%d")

# 2026-06-11 收盘价作参考成本；股数均为占位 500（可按实际修改）
_RAW_HOLDINGS = [
    ("603629.SH", 139.30, 500),   # 利通电子
    ("300657.SZ", 44.01, 500),    # 弘信电子
    ("603501.SH", 86.01, 500),    # 豪威集团
    ("688563.SH", 49.18, 500),    # 航材股份
    ("300760.SZ", 146.88, 500),   # 迈瑞医疗
    ("003009.SZ", 55.11, 500),    # 中天火箭
    ("300181.SZ", 13.08, 500),    # 佐力药业
    ("603259.SH", 97.07, 500),    # 药明康德
    ("002407.SZ", 38.19, 500),    # 多氟多
    ("300757.SZ", 620.00, 500),   # 罗博特科
    ("920186.BJ", 88.60, 500),    # 中科仪
    ("688820.SH", 172.00, 500),   # 盛合晶微
]

_market_value = sum(c * s for _, c, s in _RAW_HOLDINGS)


def _real_total_capital() -> int:
    """总资金优先取双账户配置 capital 合计。

    2026-08-29 修正：原逻辑 `TOTAL_CAPITAL = _market_value` 用的是上面 _RAW_HOLDINGS
    ——那是 **2026-06-11 的 12 只旧持仓、股数全部为占位 500**，求和得 774,715，
    与当前实际（进取 350,000 + 稳健 80,000 = 430,000）严重不符，
    导致报告显示「总资金参考 774,715」误导判断。
    改为动态读取 data/dual_account_holdings.json，读取失败时回退旧值。

    2026-09-03 修正（第 6 波静默失效治理）：两条回退路径原来都**静默**——
    ① 文件不存在 → 直接落到 return；② 读取/解析异常 → `except: pass`。
    两条都会把 _market_value (≈774,715) 这个本文件注释里已认定**错误**的
    2026-06-11 占位口径重新写回报告，而所有仓位百分比随之全错、报告格式正常。
    现在两条路径都必须显式告警。
    """
    _DUAL_REL = "data/dual_account_holdings.json"
    try:
        import json
        from pathlib import Path

        p = Path(__file__).resolve().parent / "data" / "dual_account_holdings.json"
        if not p.exists():
            print(
                f"[holdings_config] ⚠️ 双账户资本文件不存在：{_DUAL_REL} → "
                f"回退到 _market_value={int(round(_market_value)):,}"
                f"（**2026-06-11 旧持仓占位口径：12只×500股**，不是真实账户资金），"
                f"本轮所有仓位百分比不可信"
            )
        else:
            raw = json.loads(p.read_text(encoding="utf-8"))
            cap = sum(float((raw.get(a) or {}).get("capital") or 0)
                      for a in ("aggressive", "stable"))
            if cap > 0:
                return int(round(cap))
            print(
                f"[holdings_config] ⚠️ {_DUAL_REL} 中未取到 aggressive/stable 的 "
                f"capital 字段 → 回退到 _market_value="
                f"{int(round(_market_value)):,}（2026-06-11 占位口径，非真实资金）"
            )
    except Exception as exc:
        print(
            f"[holdings_config] ⚠️ 总资本读取/解析失败（{type(exc).__name__}: {exc}）→ "
            f"回退到 _market_value={int(round(_market_value)):,}，"
            f"这是 **2026-06-11 旧持仓的占位口径（12只×500股）**，不是真实账户资金；"
            f"本轮所有仓位百分比不可信，请先修复 {_DUAL_REL}"
        )
    return int(round(_market_value))


TOTAL_CAPITAL = _real_total_capital()

HOLDINGS = [
    {
        "ts_code": code,
        "name": "",
        "cost_price": cost,
        "shares": shares,
        "position_pct": round(cost * shares / _market_value * 100, 2) if _market_value else 0.0,
        "last_price": None,
        "pnl_pct": None,
        "role": "unknown",
    }
    for code, cost, shares in _RAW_HOLDINGS
]
