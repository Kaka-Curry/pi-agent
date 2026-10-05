# -*- coding: utf-8 -*-
"""
Phase 1 综合验证：全流水线 ①→②→②.5→⑤（结构）跑通验证。

运行：python3 verify_phase1.py
输出：核心候选清单（C表雏形）
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from market_gate import detect_gate, format_gate_markdown
from position_layer import compute_position_layer, format_position_summary
from stability_check import check_stability, format_stability_summary


def load_scores_latest() -> dict:
    """加载 scores_all 最新日期 + STOCK_NAME_MAP"""
    import pandas as pd
    from universe import STOCK_NAME_MAP

    scores_dir = ROOT / "output" / "recap"
    files = sorted(scores_dir.glob("scores_all_*.csv"))
    if not files:
        return {"scores": None, "map": STOCK_NAME_MAP, "date": ""}
    
    df = pd.read_csv(str(files[-1]), dtype={"ts_code": str})
    return {
        "scores": df,
        "map": STOCK_NAME_MAP,
        "date": files[-1].stem.replace("scores_all_", "")[:8],
    }


# ── 执行 ─────────────────────────────────────────────────────

print("# ═══════════════════════════════════════════")
print("# Phase 1 综合验证 · 选股引擎 v1.3")
print("# ═══════════════════════════════════════════\n")

# 第一步：市场闸门
print("## ① 市场与资金闸门\n")
gate = detect_gate()
print(format_gate_markdown(gate))
print()

# 防御模式或全局阻断 → 停止输出候选
if gate.gate_mode in ("防御", "全局阻断"):
    print(f"> ⚠️ **{gate.gate_mode}** 模式下禁止新建，以下分析仅供持仓体检。\n")
    if gate.gate_mode == "全局阻断":
        print("## ⛔ 全局阻断 — 仅可持有/减仓\n")
        sys.exit(0)

# 第二步：位置分层 + 主线 + 结构
print("## ② 位置分层 · 主线检查 · 结构通过\n")
pos = compute_position_layer()
print(format_position_summary(pos))
print()

# 第五步：企稳确认
print("## ⑤ 企稳确认\n")
stab = check_stability()
print(format_stability_summary(stab))
print()

# ── A 表雏形：合并位置 + 结构 + 企稳 ──
print("---")
print("## 📋 综合候选（A 表雏形）\n")
print("筛选条件：主线通过 + 低位/中位 + (企稳或结构通过)\n")

scores_data = load_scores_latest()
name_map = scores_data["map"]
scores_df = scores_data["scores"] if scores_data["scores"] is not None else None

if scores_df is not None:
    pos_stocks = pos.get("stocks", [])
    stab_stocks = stab.get("stocks", {})

    candidates = []
    for s in pos_stocks:
        code = s["code"]
        st = stab_stocks.get(code, {})
        
        # 主线通过是硬门槛
        if not s["mainline_pass"]:
            continue
            
        # 只接受低位/中位
        if s["position_tier"] == "高":
            continue
        
        stability = st.get("stability", "未企稳")
        structure = s["structure_pass"]
        
        # 企稳或结构通过均可
        if stability not in ("企稳", "强企稳") and not structure:
            continue
        
        name = name_map.get(code, s.get("name", code))
        scor = scores_df[scores_df["ts_code"] == code]
        score_v3 = float(scor["score_v3"].iloc[0]) if not scor.empty and "score_v3" in scor.columns else 0
        
        candidates.append({
            "code": code,
            "name": name,
            "tier": s["position_tier"],
            "stability": stability,
            "structure": "✅" if structure else "❌",
            "rng120": s["rng120"],
            "bias": s["bias_ma20"],
            "score_v3": score_v3,
            "mainline": s["mainline_reason"],
        })
    
    # 按 score_v3 排序
    candidates.sort(key=lambda x: x["score_v3"], reverse=True)
    
    print(f"全池候选 {len(candidates)} 只（主线通过+低/中位+企稳或结构）\n")
    print("| # | 代码 | 名称 | 位置 | 企稳 | 结构 | rng120 | bias | score_v3 | 主线理由 |")
    print("|---|------|------|------|------|------|--------|------|----------|----------|")
    for i, c in enumerate(candidates[:30], 1):
        rng_s = f"{c['rng120']:.0%}" if c['rng120'] is not None else "—"
        bias_s = f"{c['bias']:.1%}" if c['bias'] is not None else "—"
        print(
            f"| {i} | {c['code']} | {c['name']} | {c['tier']} | "
            f"{c['stability']} | {c['structure']} | {rng_s} | {bias_s} | "
            f"{c['score_v3']:.3f} | {c['mainline']} |"
        )
    print()

    # B 表雏形：闸位暂缓
    print("---")
    print("## 📋 闸位暂缓（B 表雏形）\n")
    print("以下标的逻辑过关但被闸位卡住：\n")
    
    blocked = []
    for s in pos_stocks:
        code = s["code"]
        st = stab_stocks.get(code, {})
        
        if not s["mainline_pass"]:
            continue
        if s["position_tier"] == "高":
            continue
        stability = st.get("stability", "未企稳")
        structure = s["structure_pass"]
        
        # 已过企稳或结构的已在上表
        if stability in ("企稳", "强企稳") or structure:
            continue
        
        name = name_map.get(code, s.get("name", code))
        scor = scores_df[scores_df["ts_code"] == code]
        score_v3 = float(scor["score_v3"].iloc[0]) if not scor.empty and "score_v3" in scor.columns else 0
        
        block_reasons = []
        if not structure:
            block_reasons.append("结构未过")
        if stability not in ("企稳", "强企稳"):
            block_reasons.append(f"未企稳({stability})")
        
        blocked.append({
            "code": code, "name": name,
            "tier": s["position_tier"],
            "score_v3": score_v3,
            "blocked_by": "|".join(block_reasons),
        })
    
    blocked.sort(key=lambda x: x["score_v3"], reverse=True)
    print("| 代码 | 名称 | 位置 | score_v3 | 闸因 | 解锁条件 |")
    print("|------|------|------|----------|------|----------|")
    for c in blocked[:20]:
        unlock = []
        if "结构未过" in c["blocked_by"]:
            unlock.append("等MA5>MA10或放量或资金净流入")
        if "未企稳" in c["blocked_by"]:
            unlock.append("等低点不创新低或收复MA20")
        print(
            f"| {c['code']} | {c['name']} | {c['tier']} | "
            f"{c['score_v3']:.3f} | {c['blocked_by']} | {'; '.join(unlock)} |"
        )

print("\n# ═══════════════════════════════════════════")
print("# Phase 1 验证完成")
print("# ═══════════════════════════════════════════")
