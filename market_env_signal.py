#!/usr/bin/env python
"""选股 alpha 的环境信号（audit-only 透镜）。

2026-09-05 发现：精选池 20 日已实现波动（p_vol20）决定选股 alpha 的大小。
T+4 口径下：

  | 环境        | 天数 | 推荐绝对 | 池内其余 | 超额    | 日胜率 | IR    |
  |-------------|------|----------|----------|---------|--------|-------|
  | 高波 ≥4.2%  | 94   | +2.78%   | +1.20%   | +1.63%  | 60.9%  | 0.368 |
  | 低波 <4.2%  | 378  | +1.67%   | +1.29%   | +0.43%  | 51.0%  | 0.161 |

四重闸门：留一法 min +82.3bp 全正 / 分段 前半+57.7·后半+57.4bp /
阈值邻域平滑驼峰（非尖峰）/ 分年 2024 +63.5 · 2025 +169.9 · 2026 +21.2bp 三年全正。

**它调节的是换仓节奏，不是仓位。** 仓位回测里所有调节方案都不如恒定满仓
（低波动日超额虽小但仍是正期望，减仓就是少赚）。真正该看的是成本：

  低波动日换仓的盈亏平衡单边成本 = 0.351%
  高波动日                      = 1.199%   （容错空间 3.4 倍）

用法：
    ./.venv/bin/python market_env_signal.py
产出：
    output/market_env_signal.json
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

import alpha_driver as AD

OUT = Path("output/market_env_signal.json")

# 阈值来源：500 天重放样本的扫描结果，且经留一法 + 分段 + 分年三重闸门验证。
# 取 0.042（邻域峰值），不是分位数——分位数是前视偏差（项目铁律）。
THR = 0.042
BREAKEVEN_LOW = 0.00351     # 低波动环境换仓的盈亏平衡单边成本
BREAKEVEN_HIGH = 0.01199    # 高波动环境


def build(asof: str | None = None) -> dict:
    f = AD.market_features()          # 已内置 _sanity() 取值范围断言
    col = f["p_vol20"].dropna()
    if col.empty:
        raise RuntimeError("p_vol20 全为空——市场特征计算异常，拒绝产出假信号")

    asof = asof or str(col.index[-1])
    if asof not in col.index:
        raise RuntimeError(
            f"数据日 {asof} 不在特征表里（最后一天 = {col.index[-1]}）。"
            "as_of 必须是数据日不是运行日。")
    v = float(col.loc[asof])
    high = v >= THR

    # 历史分位仅作参考描述，不参与判定（判定用绝对阈值）
    pct = float((col <= v).mean())

    hi_note = "盈亏平衡单边成本 1.20%，容错空间充裕"
    lo_note = "盈亏平衡单边成本 0.35%——小资金冲击成本容易逼近此值"
    if high:
        advice = "预期收益高，按 T+4 正常调仓"
        detail = (f"池内 20 日波动 {v:.2%} ≥ {THR:.1%}。历史上此类环境的 T+4 超额 "
                  f"+1.63%（低波环境仅 +0.43%），日胜率 60.9%，推荐绝对收益 +2.78%。"
                  f"{hi_note}。")
    else:
        advice = "预期收益偏低，但仍须按 T+4 调仓"
        detail = (f"池内 20 日波动 {v:.2%} < {THR:.1%}。历史上此类环境的 T+4 超额仅 "
                  f"+0.43%（高波环境 +1.63%），推荐绝对收益 +1.67%。{lo_note}。"
                  "\n**但不要因此停止调仓**：端到端回测显示「低波动不换仓」净亏 "
                  "−0.240%/批（留一法全负），因为持仓会累积老化。正确做法是降低收益预期，"
                  "而不是停止调仓。")

    # 分位数与绝对阈值常常给出相反结论，必须显式解释，否则用户会以为算错了
    # （例：2026-09-04 的 3.87% 处在 78% 分位，却仍判为低 alpha）。
    # 判定**只用绝对阈值**——分位数是全样本统计量，随样本变化而漂移，
    # 用它定规则等于拿未来数据回看（前视偏差，项目铁律）。
    conflict = (pct >= 0.70) != high
    if conflict:
        detail += (f"\n注意：{v:.2%} 处在历史 {pct:.0%} 分位（听起来很高），"
                   f"但判定用**绝对阈值** {THR:.1%} 而非分位数——分位数随样本漂移，"
                   f"用它定规则是前视偏差。全样本中位数仅 {col.median():.2%}。"
                   "两者不一致时以绝对阈值为准。")

    return {
        "trade_date": asof,
        "p_vol20": round(v, 6),
        "threshold": THR,
        "env": "HIGH_ALPHA" if high else "LOW_ALPHA",
        "hist_percentile": round(pct, 4),
        "advice": advice,
        "detail": detail,
        "breakeven_cost_one_way": BREAKEVEN_HIGH if high else BREAKEVEN_LOW,
        "ref": {
            "sample": "500 天重放 / 476 推荐日，T+1 开盘买 → T+4 收盘卖，基准=池内其余",
            "gates": ["留一法 min +82.3bp 全正",
                      "时间分段 前半+57.7 / 后半+57.4 bp",
                      "阈值邻域平滑驼峰（0.042 见顶）",
                      "分年 2024 +63.5 / 2025 +169.9 / 2026 +21.2 bp 全正"],
            "caveat": ("阈值由 17 特征 × 2 方向 × 12 阈值 ≈ 408 组合扫出，存在多重检验问题。"
                       "按强方向性线索使用，不要当确定性规律。"),
        },
        "note": "这是换仓节奏信号，不是仓位开关——低波动日仍是正期望，不应减仓",
        "signal_summary": f"env={'HIGH_ALPHA' if high else 'LOW_ALPHA'} "
                          f"p_vol20={v:.2%} {advice}",
    }


def main() -> int:
    d = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(d, indent=2, ensure_ascii=False))
    print(f"数据日 {d['trade_date']}   池内 20 日波动 {d['p_vol20']:.2%}"
          f"（历史分位 {d['hist_percentile']:.0%}）")
    print(f"环境：{d['env']}   →  {d['advice']}")
    print(f"{d['detail']}")
    print(f"\n⚠️ {d['note']}")
    print(f"⚠️ {d['ref']['caveat']}")
    print(f"\n→ 已写 {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
