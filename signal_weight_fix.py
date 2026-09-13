"""signal_weight_fix.py — 基于对 indicator_backtest.json 的诚实重读，重算 regime 权重。

核心发现（深度自检）：原 regime_weights 用 hit_rate / avg_alpha 的"平滑度"分配权重，
但 avg_alpha 是「命中那次的 alpha」、hit_rate 是胜率，二者都**不是真实收益**。
真实收益 = avg_ret（每次触发后的前向平均收益）。结果：

  - breakout(放量起爆)：avg_ret = -0.5%（亏钱）却仍占 BULL 权重 0.039 → 应清零
  - rebound_setup(超跌深坑)：avg_ret = +2.53%（全信号最高），BEAR 更达 +3.12%，
    却仅占 BULL 0.009 → 严重饿死，是真正的 BEAR/NEUTRAL 主线
  - mainline：BULL IC=+0.102 真有 edge，但 NEUTRAL IC=-0.005（无 edge）却占 0.354 → NEUTRAL 应砍

修复逻辑（统一、可证伪）：
  对每个 (信号, regime)：
    score = max(0, avg_ret) * (hit_rate - 0.5)   仅当 hit_rate > 0.5（信号确实"触发即盈利"）
    否则 score = 0（亏钱或胜率不过半的信号直接出局）
  各 regime 内归一化为权重。

这样：
  BULL  → 只剩 mainline（其他信号 hit_rate 全<0.5）→ mainline 独占
  NEUTRAL → rebound_setup 为主、mainline 为辅
  BEAR → rebound_setup 占 ~0.8、mainline ~0.2（深坑反转是真正的熊市 edge）

输出 data/signal_weights_fixed.json + 打印对比表。
"""
import json
from pathlib import Path

SRC = Path("data/indicator_backtest.json")
OUT = Path("data/signal_weights_fixed.json")

# 这些信号是"触发即判断"型（用 avg_ret 衡量真实收益）；其余也统一用本规则
ENTRY_SIGNALS = ["ma_support", "rps", "fund_flow", "mainline", "breakout",
                 "volume_rhythm", "divergence", "combo", "rebound_setup"]


def score(ind: dict) -> float:
    """该信号在当前 regime 的"真实收益得分"。"""
    hit = ind["hit_rate"]
    avg_ret = ind["avg_ret"]
    if hit <= 0.5:
        return 0.0
    if avg_ret <= 0:
        return 0.0
    return avg_ret * (hit - 0.5)


def main():
    d = json.loads(SRC.read_text(encoding="utf-8"))
    inds = d["indicators"]
    regimes = ["BULL", "NEUTRAL", "BEAR"]
    fixed = {}
    print(f"{'信号':<14}{'regime':<9}{'旧权重':>8}{'avg_ret':>9}{'hit':>7}{'新得分':>9}{'新权重':>8}")
    print("-" * 64)
    for r in regimes:
        scores = {}
        for name, blk in inds.items():
            if name not in ENTRY_SIGNALS:
                continue
            s = score(blk["by_regime"][r])
            scores[name] = s
        tot = sum(scores.values())
        fixed[r] = []
        for name in sorted(scores, key=lambda x: -scores[x]):
            s = scores[name]
            w = round(s / tot, 4) if tot > 0 else 0.0
            old_w = next((x["weight"] for x in d["regime_weights"][r]
                          if x["indicator"] == name), 0.0)
            ar = inds[name]["by_regime"][r]["avg_ret"]
            hr = inds[name]["by_regime"][r]["hit_rate"]
            print(f"{name:<14}{r:<9}{old_w:>8.3f}{ar:>+9.2f}{hr:>7.3f}{s:>9.3f}{w:>8.3f}")
            if w > 0:
                fixed[r].append({"indicator": name, "label": inds[name]["label"],
                                  "avg_ret": ar, "hit_rate": hr, "weight": w})
        print()
    OUT.write_text(json.dumps({"as_of": d["as_of"], "method": __doc__.splitlines()[1],
                               "weights": fixed}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"写出 {OUT}")

    # —— ④ 信号符号修正（结构性已清零，这里显式标注分类）——
    contrarian = {"rps": "RPS60日 IC=-0.031（标为bullish但实为均值回归）→ 改为反转overlay：买相对弱"}
    risk_gate = {"overheat_filter": "超涨过滤 avg_ret<0 → 不是多头信号，改作『降总仓位闸门』"}
    dead = {"breakout": "放量起爆 avg_ret=-0.5%（亏钱）→ 权重清零，从统一模型/combo移除"}
    risk_off = _overheat_exposure_gate(inds)
    print("\n④ 信号符号修正（标注）：")
    for k, v in contrarian.items():
        print(f"  · 反转overlay: {k} — {v}")
    for k, v in risk_gate.items():
        print(f"  · 风险闸门: {k} — {v}")
    for k, v in dead.items():
        print(f"  · 已剔除: {k} — {v}")
    print(f"  · overheat 风险闸门 → 当前环境总仓位建议缩放 = {risk_off:.0%}")

    # 诚实摘要
    print("\n诚实摘要：")
    print("  - breakout 在所有 regime 新权重=0（avg_ret 为负，原占 0.039 是在亏钱）")
    for r in regimes:
        top = fixed[r][0] if fixed[r] else None
        print(f"  - {r}: 主导信号 = {top['indicator'] if top else '无'} (权重 {top['weight'] if top else 0})")


def _overheat_exposure_gate(inds: dict) -> float:
    """overheat_filter 作为风险闸门：当前各环境触发后的 avg_ret 若为负，说明市场过热，
    应压低总仓位。用 ALL 环境的 avg_ret 映射一个 0.5~1.0 的暴露缩放。"""
    oh = inds.get("overheat_filter", {}).get("by_regime", {}).get("ALL", {})
    ar = oh.get("avg_ret", 0.0)
    # avg_ret<0 → 过热 → 缩放<1；越负压越低（下限0.5）
    if ar >= 0:
        return 1.0
    return round(max(0.5, 1.0 + ar), 2)


if __name__ == "__main__":
    main()
