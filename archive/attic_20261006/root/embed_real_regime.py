# -*- coding: utf-8 -*-
"""embed_real_regime.py — ⑤ 用 westock 真实市场画像驱动 regime + 风险预算。

深度自检发现：原 regime 仅看指数 MA（趋势），忽略了情绪/估值。今天真实画像 =
情绪狂热 + 估值 PE 分位 92% + 中期弱势下跌 = 安装期狂热段末端（转折点风险极高）。
这种环境应自动压低风险预算，而非只看"价在 ma20 上"就判 BULL。

映射（可证伪、透明）：
  regime：技术短期极强 + 普涨 → 短期 BULL；但估值分位≥85% 或 中期弱势 → 降级为 NEUTRAL
          （即"价强但贵且中期弱"= 不得按纯牛市满仓）
  exposure_scalar（总仓位缩放 0.5~1.0）：
          估值分位≥90% → ×0.7
          情绪=狂热      → ×0.85
          中期弱势下跌   → ×0.8
          三者相乘，下限 0.5
  该标量喂给 signal_weight_fix 的 overheat 闸门，形成"真实市场→权重→仓位"闭环。

依赖：运行前用 westock data_market_overview 刷新 data/market_overview_cache.json。
"""
from __future__ import annotations
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "data" / "market_overview_cache.json"
OUT = ROOT / "data" / "real_regime.json"


def map_regime(m: dict) -> tuple[str, str]:
    tech_strong = m.get("technical_short") in ("very-strong", "strong")
    up_wide = m.get("breadth") == "up-wide"
    expensive = (m.get("valuation_pct") or 0) >= 85
    mid_bear = m.get("trend_midterm") == "bearish"
    if tech_strong and up_wide and not expensive and not mid_bear:
        return "BULL", "短期强+普涨+不贵+中期不弱 → 真牛市"
    if expensive or mid_bear:
        return "NEUTRAL", ("估值极贵(PE分位≥85%)" if expensive else "") + \
               ("+中期弱势" if mid_bear else "") + " → 不得按纯牛满仓"
    return "NEUTRAL", "价强但环境不干净 → 中性"


def exposure_scalar(m: dict) -> float:
    s = 1.0
    if (m.get("valuation_pct") or 0) >= 90:
        s *= 0.7
    if m.get("sentiment") == "euphoric":
        s *= 0.85
    if m.get("trend_midterm") == "bearish":
        s *= 0.8
    return round(max(0.5, s), 2)


def main():
    m = json.loads(CACHE.read_text(encoding="utf-8"))
    reg, why = map_regime(m)
    sc = exposure_scalar(m)
    out = {
        "as_of": m.get("as_of"),
        "source": m.get("source"),
        "regime": reg,
        "regime_reason": why,
        "exposure_scalar": sc,
        "sentiment_cn": m.get("sentiment_cn"),
        "valuation_pct": m.get("valuation_pct"),
        "trend_midterm_cn": m.get("trend_midterm_cn"),
        "use_weights": f"signal_weights_fixed.json 的 {reg} 档 × 总仓位 {sc}",
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[{m.get('as_of')}] 真实regime = {reg}（{why}）")
    print(f"  总仓位缩放 = {sc}  → 用 signal_weights_fixed 的 {reg} 档权重 × {sc}")
    print(f"  写出 {OUT}")


if __name__ == "__main__":
    main()
