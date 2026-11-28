# -*- coding: utf-8 -*-
"""实盘持仓配置（generate_position_action_plan / 复盘 / 卫星仓共用）。"""

from __future__ import annotations

from datetime import datetime

PLAN_DATE = datetime.now().strftime("%Y-%m-%d")

# 2026-09-20 随「9/18 最新持仓」同步（进取 11 只 + 稳健 2 只）。
# 成本为真实持仓成本，非占位。真值权威源是 data/holdings.json +
# data/dual_account_holdings.json；本表仅作 holdings.json 缺失时的种子
# （holdings_loader._default_from_config）。
# ⚠️ 旧表是 2026-06-11 的 12 只 × 占位 500 股，其 _market_value 求和 ≈774,715
# 曾长期冒充「总资金」并污染所有仓位百分比；本次替换即修掉该历史坑。
# 账户资本口径 = 该账户持仓成本合计（Kaka 2026-09-16 拍板）：本次
# 进取 387,512.76 / 稳健 71,914.00（旧值 347,209.26 / 66,214.00 已随换仓过期）。
_RAW_HOLDINGS = [
    # ---- 进取仓（成本合计 387,512.76；2026-09-18 推送）----
    ("002008.SZ", 98.436, 400),   # 大族激光
    ("600330.SH", 29.474, 900),   # 天通股份
    ("688001.SH", 72.000, 200),   # 华兴源创
    ("002916.SZ", 382.690, 100),  # 深南电路
    ("603156.SH", 44.689, 600),   # 养元饮品
    ("301308.SZ", 342.000, 200),  # 江波龙
    ("301666.SZ", 398.230, 100),  # 大普微
    ("688205.SH", 220.760, 200),  # 德科立
    ("688700.SH", 65.590, 200),   # 东威科技
    ("601869.SH", 463.080, 100),  # 长飞光纤
    ("300620.SZ", 303.280, 100),  # 光库科技
    # ---- 稳健仓（成本合计 71,914.00；2026-09-18 推送）----
    ("301312.SZ", 78.000, 300),   # 智立方
    ("300548.SZ", 242.570, 200),  # 长芯博创
]

_market_value = sum(c * s for _, c, s in _RAW_HOLDINGS)


def _real_total_capital() -> int:
    """总资金优先取双账户配置 capital 合计。

    2026-08-29 修正：原逻辑 `TOTAL_CAPITAL = _market_value` 用的是上面 _RAW_HOLDINGS
    ——那是 **2026-06-11 的 12 只旧持仓、股数全部为占位 500**，求和得 774,715，
    与当时的真实资本（进取 350,000 + 稳健 80,000 = 430,000）严重不符，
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
