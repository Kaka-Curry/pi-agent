# -*- coding: utf-8 -*-
"""实盘持仓配置（generate_position_action_plan / 复盘 / 卫星仓共用）。"""

from __future__ import annotations

from datetime import datetime

PLAN_DATE = datetime.now().strftime("%Y-%m-%d")

# 2026-09-14 Kaka 回写持仓（14 只：进取 11 + 稳健 3），成本为真实成交/持仓成本，
# 非占位。真值权威源是 data/holdings.json + data/dual_account_holdings.json；
# 本表仅作 holdings.json 缺失时的种子（holdings_loader._default_from_config）。
# ⚠️ 旧表是 2026-06-11 的 12 只 × 占位 500 股，其 _market_value 求和 ≈774,715
# 曾长期冒充「总资金」并污染所有仓位百分比；本次替换即修掉该历史坑。
_RAW_HOLDINGS = [
    # ---- 进取仓（成本合计 373,744.55；2026-09-15 Kaka 回写）----
    ("603259.SH", 156.720, 200),  # 药明康德
    ("603650.SH", 68.310, 200),   # 彤程新材
    ("688530.SH", 62.000, 447),   # 欧莱新材
    ("688362.SH", 57.805, 200),   # 甬矽电子
    ("688001.SH", 64.434, 920),   # 华兴源创
    ("600176.SH", 44.087, 300),   # 中国巨石
    ("688807.SH", 327.356, 231),  # 优迅股份
    ("002008.SZ", 98.752, 200),   # 大族激光
    ("688700.SH", 65.503, 843),   # 东威科技
    ("601869.SH", 369.182, 100),  # 长飞光纤
    ("300620.SZ", 294.513, 100),  # 光库科技
    # ---- 稳健仓（成本合计 66,214.00；2026-09-15 Kaka 回写：广立微卖出，换入三环集团）----
    ("002428.SZ", 87.680, 200),   # 云南锗业
    ("301312.SZ", 78.000, 300),   # 智立方
    ("300408.SZ", 126.390, 200),  # 三环集团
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
