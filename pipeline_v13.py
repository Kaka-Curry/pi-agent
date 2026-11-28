# -*- coding: utf-8 -*-
"""
选股引擎v1.3 执行器 — ABC三表输出（pipeline_v13）

全流水线：市场闸门→位置分层→主线检查→结构通过→Serenity评分→
企稳确认→角色判定→ABC三表输出

用法：
    python3 pipeline_v13.py          # 自动用最新数据
    python3 pipeline_v13.py [date]   # 指定日期（如 2026-07-24）

输出：
    output/pipeline_v13_report.json  # 结构化 JSON
    stdout                           # 格式化中文报告
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parent

# ── 路径 ──────────────────────────────────────────────────────
HOLDINGS_PATH = ROOT / "data" / "holdings.json"
SCORES_DIR = ROOT / "output" / "recap"
OUT_JSON = ROOT / "output" / "pipeline_v13_report.json"

# 风险参数（§4 风险预算）
MAX_SINGLE_POS = 0.15    # 单票≤15%
MAX_SINGLE_POS_ELASTIC = 0.10  # 弹性单票≤10%
MAX_BOARD_POS = 0.40     # 单板块≤40%
MAX_ELASTIC_TOTAL = 0.30 # 弹性总≤30%
MAX_C_TABLE = 4           # C表≤4只
EXPENSIVE_THR = 100.0     # 贵价股阈值


def load_all_modules() -> dict[str, Any]:
    """运行或加载全部流水线模块。"""
    # 动态导入（模块都已 sys.path 可用）
    import market_gate
    import position_layer
    import stability_check
    import serenity_v13

    gate = market_gate.detect_gate()
    pos = position_layer.compute_position_layer()
    stab = stability_check.check_stability()
    ser = serenity_v13.compute_serenity_v13()
    return {"gate": gate, "pos": pos, "stab": stab, "ser": ser}


def load_scores_all() -> pd.DataFrame:
    """加载最新 scores_all 截面。"""
    files = sorted(SCORES_DIR.glob("scores_all_*.csv"))
    if not files:
        return pd.DataFrame()
    df = pd.read_csv(str(files[-1]), dtype={"ts_code": str})
    return df


def load_holdings() -> list[dict]:
    """加载持仓数据。"""
    if not HOLDINGS_PATH.exists():
        return []
    return json.loads(HOLDINGS_PATH.read_text(encoding="utf-8"))


def build_abc_tables(
    mods: dict[str, Any],
    scores_df: pd.DataFrame,
    holdings: list[dict],
) -> dict[str, Any]:
    """
    按 v1.3 §7 输出 ABC 三表。
    """
    gate = mods["gate"]
    pos = mods["pos"]
    stab = mods["stab"]
    ser = mods["ser"]

    pos_map = {s["code"]: s for s in pos["stocks"]}
    stab_map = stab["stocks"]
    ser_map = {s["code"]: s for s in ser["stocks"]}

    # score_v3 从 scores_all 直接读取（position_layer 不传此字段）
    score3_map: dict[str, float] = {}
    if not scores_df.empty:
        sc = scores_df[["ts_code", "score_v3"]].copy()
        sc["score_v3"] = pd.to_numeric(sc["score_v3"], errors="coerce").fillna(0.0)
        score3_map = dict(zip(sc["ts_code"], sc["score_v3"]))

    # 持仓映射
    hold_by_code = {h["ts_code"]: h for h in holdings}
    hold_codes = set(hold_by_code.keys())
    free_slots = max(0, MAX_C_TABLE - sum(1 for h in holdings if h.get("role", "") in ("core", "elastic", "unknown")))

    # ── 逐票判定 ──
    a_table: list[dict] = []
    b_table: list[dict] = []

    all_codes = set()
    pos_codes = set(pos_map.keys())
    ser_codes = set(ser_map.keys())
    stab_codes = set(stab_map.keys())
    all_codes.update(pos_codes, ser_codes, stab_codes)

    for code in sorted(all_codes):
        p = pos_map.get(code, {})
        s = ser_map.get(code, {"role": "观察", "SerS": 0, "S1": 0, "S2": 0, "S3": 0,
                                "S4": 0, "S5": 0, "key_factors_pass": False,
                                "S1_reason": "", "S2_reason": "", "S3_reason": "",
                                "S4_reason": "", "S5_reason": ""})
        st = stab_map.get(code, {"stability": "数据不足", "has_lower_low": False,
                                  "recovered_ma20": False})
        name = p.get("name", s.get("name", ""))
        if not name and not scores_df.empty:
            row = scores_df[scores_df["ts_code"] == code]
            if not row.empty:
                name = str(row.iloc[0].get("name", ""))
        if not name:
            name = code

        tier = p.get("position_tier", "数据不足")
        mainline = p.get("mainline_pass", False)
        struct = p.get("structure_pass", False)
        rng120 = p.get("rng120")
        bias = p.get("bias_ma20")
        score_v3 = float(score3_map.get(code, 0.0) or 0.0)

        role = s.get("role", "观察")
        ser_s = s.get("SerS", 0)
        key_factors = s.get("key_factors_pass", False)
        stability = st.get("stability", "数据不足")

        b_reasons: list[str] = []

        # ── 闸门检查 ──
        if gate.gate_mode in ("全局阻断", "防御"):
            b_reasons.append(f"闸门={gate.gate_mode}")

        # ── Serenity ──
        counter_example = (ser_s >= 8 and s["S1"] >= 1 and s["S2"] >= 1 and s["S4"] >= 1)

        # ── 持仓已有判定 ──
        in_holdings = code in hold_codes

        # ── 汇总 ──
        # 阻塞原因必须按序检查，不能互相覆盖
        is_a_table = True
        # 闸门阻断→无条件B
        if gate.gate_mode in ("全局阻断", "防御"):
            is_a_table = False
            if "闸门=" not in str(b_reasons):
                b_reasons.append(f"闸门={gate.gate_mode}")
        # 位置高→B（拓扑不可逆）
        if tier in ("高", "数据不足"):
            is_a_table = False
            if f"位置={tier}" not in b_reasons:
                b_reasons.append(f"位置={tier}")
        # 结构不通过→B
        if not struct:
            is_a_table = False
            if "结构不通过" not in b_reasons:
                b_reasons.append("结构不通过")
        # 主线不通过且无逆主线例外→B
        if not mainline and not counter_example:
            is_a_table = False
            if "主线不通过" not in b_reasons:
                b_reasons.append("主线不通过")
        # 企稳弱→核心待企稳入B，弹性弱企稳入B
        if stability in ("弱企稳", "未企稳", "数据不足"):
            if role == "核心":
                is_a_table = False
                if "核心待企稳" not in b_reasons:
                    b_reasons.append("核心待企稳")
            elif role == "弹性":
                is_a_table = False
                if "弹性弱企稳" not in b_reasons:
                    b_reasons.append("弹性弱企稳")
        # Serenity观察→B
        if role == "观察":
            is_a_table = False
            if f"Serenity观察(SerS={ser_s})" not in b_reasons:
                b_reasons.append(f"Serenity观察(SerS={ser_s})")

        # 逆主线例外：主线不通过但因子合格→弹性入A（不覆盖其他阻塞）
        if not mainline and counter_example and is_a_table:
            pass  # 标记为弹性即可，其他阻塞仍生效

        is_elastic = (role == "弹性") or (not mainline and counter_example)

        entry = {
            "code": code,
            "name": name,
            "tier": tier,
            "mainline": mainline,
            "struct": struct,
            "role": role,
            "SerS": ser_s,
            "S1": s["S1"], "S2": s["S2"], "S3": s["S3"],
            "S4": s["S4"], "S5": s["S5"],
            "S1_reason": s.get("S1_reason", ""),
            "S2_reason": s.get("S2_reason", ""),
            "S3_reason": s.get("S3_reason", ""),
            "S4_reason": s.get("S4_reason", ""),
            "S5_reason": s.get("S5_reason", ""),
            "key_factors_pass": key_factors,
            "stability": stability,
            "score_v3": round(score_v3, 3),
            "rng120": round(rng120, 3) if rng120 is not None else None,
            "bias_ma20": round(bias, 3) if bias is not None else None,
            "in_holdings": in_holdings,
            "is_elastic": is_elastic,
            "b_reasons": b_reasons,
        }

        if is_a_table:
            a_table.append(entry)
        else:
            b_table.append(entry)

    # ── A表排序（score_v3 降序） ──
    a_table.sort(key=lambda x: x["score_v3"], reverse=True)

    # ── C表：从A表中选 ≤4 只 ──
    a_pending = [e for e in a_table if not e["in_holdings"]]
    c_table: list[dict] = []

    # 优先：非持仓+核心+强企稳+低位
    c_priority = sorted(
        a_pending,
        key=lambda x: (
            x["role"] == "核心",          # 核心优先
            x["stability"] in ("强企稳", "企稳"),  # 强企稳优先
            x["tier"] == "低",             # 低位优先
            not x["is_elastic"],           # 非弹性优先
            x["SerS"],                      # SerS越高越好
            x["score_v3"],                  # score_v3越高越好
        ),
        reverse=True,
    )
    # 计算剩余风险容量
    held_elastic_total = sum(
        h["position_pct"] for h in holdings
        if h["ts_code"] in hold_codes
    ) / 100.0

    for e in c_priority:
        if len(c_table) >= MAX_C_TABLE:
            break
        # 风险检查：单票上限
        pos_cap = MAX_SINGLE_POS_ELASTIC if e["is_elastic"] else MAX_SINGLE_POS
        # C表仓位按5%建议（§6 手数，实际要等具体计算）
        # 这里只标记建议仓位上限
        c_entry = {
            "code": e["code"],
            "name": e["name"],
            "SerS": e["SerS"],
            "role": e["role"],
            "tier": e["tier"],
            "stability": e["stability"],
            "score_v3": e["score_v3"],
            "suggest_pct": 5.0,        # 基础5%
            "cap_pct": round(pos_cap * 100, 1),
            "elastic_marked": e["is_elastic"],
            "bias_ma20": e["bias_ma20"],
            "rng120": e["rng120"],
            "S1": e["S1"], "S2": e["S2"], "S3": e["S3"],
            "S4": e["S4"], "S5": e["S5"],
        }
        c_table.append(c_entry)

    # ── B表排序（按被卡原因分组） ──
    b_table.sort(key=lambda x: x["score_v3"], reverse=True)

    return {
        "a_table": a_table,
        "b_table": b_table,
        "c_table": c_table,
        "summary": {
            "total_stocks": len(all_codes),
            "a_count": len(a_table),
            "b_count": len(b_table),
            "c_count": len(c_table),
            "free_slots": free_slots,
            "holdings_count": len(holdings),
        },
    }


def format_report(data: dict[str, Any], gate_mode: str) -> str:
    """格式化输出中文报告。"""
    s = data["summary"]
    a = data["a_table"]
    b = data["b_table"]
    c = data["c_table"]

    hold_pcts = Counter()
    if hasattr(load_holdings, '__call__'):
        pass  # 在入口处已获取

    lines = [
        "╔════════════════════════════════════════════╗",
        "║    选股引擎 v1.3 · ABC 三表输出报告        ║",
        "╚════════════════════════════════════════════╝",
        "",
        f"**市场闸门**: {gate_mode}",
        f"**全池**: {s['total_stocks']}  |  "
        f"A表候选: {s['a_count']}  |  "
        f"B表暂缓: {s['b_count']}  |  "
        f"C表执行: {s['c_count']}/{s['free_slots']} 空闲",
        f"**持仓**: {s['holdings_count']} 只",
        "",
    ]

    # ── C 表 ──────────────────────────────────────────────
    lines.append("## 🏆 C 表 — 执行仓（建议）")
    lines.append("")
    if c:
        lines.append("| # | 代码 | 名称 | SerS | 角色 | 位置 | 企稳 | score_v3 | 建议% | 上限% | bias |")
        lines.append("|---|------|------|------|------|------|------|----------|-------|-------|------|")
        for i, e in enumerate(c, 1):
            elastic_tag = "(弹性)" if e["elastic_marked"] else ""
            bias_str = f"{e['bias_ma20']:.1%}" if e.get("bias_ma20") is not None else "N/A"
            lines.append(
                f"| {i} | {e['code']} | {e['name']}{elastic_tag} | **{e['SerS']}** | "
                f"{e['role']} | {e['tier']} | {e['stability']} | {e['score_v3']:.3f} | "
                f"{e['suggest_pct']:.0f}% | {e['cap_pct']}% | {bias_str} |"
            )
    else:
        lines.append("*暂无C表候选（A表为空或已满仓）*")
    lines.append("")

    # ── A 表 ──────────────────────────────────────────────
    lines.append(f"## ✅ A 表 — 得分候选（{len(a)} 只）")
    lines.append("")
    a_core = [e for e in a if not e["is_elastic"]]
    a_elastic = [e for e in a if e["is_elastic"]]
    if a_core:
        lines.append("### 核心池")
        lines.append("")
        lines.append("| # | 代码 | 名称 | SerS | S1S2S3S4S5 | 位置 | 主线 | 结构 | 企稳 | score_v3 |")
        lines.append("|---|------|------|------|-------------|------|------|------|------|----------|")
        for i, e in enumerate(a_core[:20], 1):
            s_scores = f"{e['S1']}{e['S2']}{e['S3']}{e['S4']}{e['S5']}"
            lines.append(
                f"| {i} | {e['code']} | {e['name']} | **{e['SerS']}** | {s_scores} | "
                f"{e['tier']} | {'✅' if e['mainline'] else '❌'} | "
                f"{'✅' if e['struct'] else '❌'} | {e['stability'][:2]} | {e['score_v3']:.3f} |"
            )
        lines.append("")
    if a_elastic:
        lines.append("### 弹性池（仓位上限）")
        lines.append("")
        for i, e in enumerate(a_elastic[:10], 1):
            lines.append(f"  {i}. **{e['name']}({e['code']})** SerS={e['SerS']} "
                         f"位置={e['tier']} score_v3={e['score_v3']:.3f}")
    lines.append("")

    # ── B 表 ──────────────────────────────────────────────
    lines.append(f"## ⏸️ B 表 — 闸位暂缓（{len(b)} 只）")
    lines.append("")
    # 按被卡原因分组
    reason_groups: dict[str, list[dict]] = {}
    for e in b:
        for r in e["b_reasons"]:
            reason_groups.setdefault(r, []).append(e)
    # 以重要顺序显示
    reason_order = ["闸门=", "位置=", "结构不通过", "核心待企稳", "弹性弱企稳",
                     "主线不通过", "Serenity观察", "企稳=", "SerS="]
    displayed = set()
    for reason_key in reason_order:
        matched = [(rk, rl) for rk, rl in reason_groups.items() if reason_key in rk]
        for rk, rl in matched:
            if rk in displayed:
                continue
            displayed.add(rk)
            rl = sorted(rl, key=lambda x: x["score_v3"], reverse=True)
            lines.append(f"**{rk}** ({len(rl)} 只)")
            for e in rl[:5]:
                name = e['name']
                lines.append(f"  - {name}({e['code']}) score_v3={e['score_v3']:.3f} "
                             f"SerS={e['SerS']} 位置={e['tier']} 结构={e['struct']} "
                             f"企稳={e['stability']}")
            if len(rl) > 5:
                lines.append(f"  ... 还有 {len(rl)-5} 只")
            lines.append("")
    # 剩余未显示的原因
    for rk, rl in reason_groups.items():
        if rk in displayed:
            continue
        displayed.add(rk)
        rl = sorted(rl, key=lambda x: x["score_v3"], reverse=True)
        lines.append(f"**{rk}** ({len(rl)} 只)")
        for e in rl[:3]:
            lines.append(f"  - {e['name']}({e['code']}) score_v3={e['score_v3']:.3f}")
        if len(rl) > 3:
            lines.append(f"  ... 还有 {len(rl)-3} 只")
        lines.append("")
    lines.append("")

    # ── 持仓对照 ──────────────────────────────────────────
    holdings = load_holdings()
    lines.append("## 📋 当前持仓对照")
    lines.append("")
    lines.append("| 名称 | 代码 | 仓位% | PnL% | 角色 | A表状态 | C表状态 |")
    lines.append("|------|------|-------|------|------|----------|----------|")
    a_codes = {e["code"] for e in data["a_table"]}
    c_codes = {e["code"] for e in data["c_table"]}
    for h in holdings:
        in_a = "✅ A表" if h["ts_code"] in a_codes else "❌ 不在A"
        in_c = "✅ C表" if h["ts_code"] in c_codes else "—"
        lines.append(
            f"| {h['name']} | {h['ts_code']} | {h['position_pct']:.1f}% | "
            f"{h['pnl_pct']:+.1f}% | {h.get('role','?')} | {in_a} | {in_c} |"
        )
    lines.append("")

    # ── 风险检查 ──
    total_pct = sum(h["position_pct"] for h in holdings)
    lines.append("## ⚠️ 风险监控")
    lines.append("")
    checks = [
        ("总仓位", f"{total_pct:.1f}% (≤100% {'✅' if total_pct<=100 else '❌'})"),
        ("A表候选", f"{s['a_count']} 只"),
        ("C表上限", f"{s['c_count']}/{MAX_C_TABLE} (≤{MAX_C_TABLE} {'✅' if s['c_count']<=MAX_C_TABLE else '❌'})"),
    ]
    for name, val in checks:
        lines.append(f"- **{name}**: {val}")
    lines.append("")

    # ── 操作建议 ──
    lines.append("## 📌 操作建议")
    lines.append("")
    lines.append("### 第一优先级（周一开盘）")
    if c:
        for e in c:
            lines.append(f"- **{e['name']}({e['code']})**: "
                         f"建议建仓 {e['suggest_pct']:.0f}%（上限{e['cap_pct']}%）")
    else:
        lines.append("- 无C表候选，观望")
    lines.append("")
    lines.append("### 第二优先级（本周关注）")
    a_not_c = [e for e in data["a_table"] if e["code"] not in c_codes][:5]
    if a_not_c:
        for e in a_not_c:
            lines.append(f"- **{e['name']}({e['code']})**: SerS={e['SerS']} "
                         f"score_v3={e['score_v3']:.3f} — 等企稳强化或量价突破")
    lines.append("")
    lines.append("### 第三优先级（逢低布局）")
    b_good = [e for e in data["b_table"] if e["score_v3"] > 0.5 and "待企稳" in str(e["b_reasons"])]
    if b_good:
        for e in b_good[:3]:
            lines.append(f"- **{e['name']}({e['code']})**: SerS={e['SerS']} "
                         f"score_v3={e['score_v3']:.3f} — B表{';'.join(e['b_reasons'])}")
    lines.append("")

    # ── 免责 ──
    lines.append("---")
    lines.append("⚠️ **免责声明**: 本报告由选股引擎v1.3自动生成，仅供参考，不构成投资建议。")
    lines.append("")

    return "\n".join(lines)


def run_pipeline() -> int:
    """主入口。"""
    try:
        print("🔄 加载模块...")
        mods = load_all_modules()
        print(f"  市场: {mods['gate'].gate_mode} | 位置: {mods['pos']['n_stocks']} | "
              f"企稳: {mods['stab']['n_stocks']} | 评分: {mods['ser']['n_stocks']}")

        print("🔄 加载scores_all+持仓...")
        scores_df = load_scores_all()
        holdings = load_holdings()
        print(f"  scores_all: {scores_df.shape[0]} | 持仓: {len(holdings)}")

        print("🔄 构建ABC三表...")
        result = build_abc_tables(mods, scores_df, holdings)

        print("🔄 输出报告...")
        report = format_report(result, mods['gate'].gate_mode)
        print(report)

        # 保存 JSON
        result["gate_mode"] = mods["gate"].gate_mode
        result["gate_triggers"] = mods["gate"].triggers
        result["holdings"] = [
            {"code": h["ts_code"], "name": h["name"],
             "position_pct": h["position_pct"], "pnl_pct": h["pnl_pct"]}
            for h in holdings
        ]
        OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
        OUT_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n📄 报告已保存: {OUT_JSON}")

        return 0
    except Exception as e:
        print(f"❌ 流水线错误: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(run_pipeline())
