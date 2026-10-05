# -*- coding: utf-8 -*-
"""指标有效性账本（regime-aware, dynamic）

为什么存在
----------
经验透镜(experience_distill)只管「行为纪律 / 追高 / 仓控」这类可复用教训；
但「RPS、OQS、主力资金、ma20 支撑、超涨过滤、板块主线、基本面地板、起爆点、
估值、分歧、L1 择时」这些**指标/策略**在当前环境到底管不管用，此前没有反馈环。

本模块就是那个反馈环：
  - 每次给出前瞻性调用（买/卖/持有断言）都打上 emit 时的 L1 环境标签；
  - 若干交易日后结算（命中 / 失效 / 部分），可手填或接行情自动算；
  - 按 环境 × 指标 统计胜率与超额收益(α)；
  - 输出「当前环境该信谁、该打折谁」的综合建议，让 playbook 不再一成不变。

设计原则
--------
- audit-only：只读账本、只产出建议段，**绝不写回 score_v3 / OQS / 主评分链**；
- 单一事实源：signal_ledger.json；模块本身只是读写与统计工具；
- 环境(环境)是第一分类维度：同一指标在 BULL / NEUTRAL / BEAR 下胜率可能相反；
- 综合看：最终建议按当前环境可信度排序，并显式标注「样本不足」避免伪结论。

用法
----
  python indicator_scoreboard.py emit   --code 688012.SH --name 中微公司 \
        --regime NEUTRAL --indicator ma_support --direction bullish \
        --call "守ma20(365)不破持有，破则清仓" --horizon 5
  python indicator_scoreboard.py settle --id sig_20260813_688012_SH_ma_support \
        --status hit --actual 3.2 --bench 1.0
  python indicator_scoreboard.py show [--regime NEUTRAL]
  python indicator_scoreboard.py section --as-of 2026-08-13 --regime NEUTRAL
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, date
from pathlib import Path
from typing import Any, Optional

import lifecycle_overlay as life  # 佩雷斯产业生命周期 / 渗透率 overlay（定性框架工程外壳）
import logging

ROOT = Path(__file__).resolve().parent
LEDGER_PATH = ROOT / "signal_ledger.json"
BACKTEST_PATH = ROOT / "data" / "indicator_backtest.json"

# 指标字典：id -> 中文标签
INDICATOR_LABELS: dict[str, str] = {
    "rps": "RPS相对强度(20日)",
    "oqs": "OQS五维超涨质量",
    "fund_flow": "主力资金流(20日)",
    "ma_support": "均线支撑/回踩(ma20)",
    "overheat_filter": "超涨过滤(5日涨幅)",
    "mainline": "板块主线",
    "fundamental_floor": "基本面地板",
    "breakout": "起爆点扫描",
    "valuation": "估值(PE/PB)",
    "divergence": "分歧/背离",
    "l1_timing": "L1大盘择时",
    "behavior": "行为纪律(仓控/追高)",
}

# 分类阈值
MIN_N_REGIME = 3          # 单环境下进入「可信/失效」判定所需最少样本
LEAN_HIT = 0.60           # 胜率≥60% 且样本足 → 可信(lean on)
DISCOUNT_HIT = 0.45       # 胜率<45% 且样本足 → 失效(discount)

VALID_STATUS = {"open", "hit", "miss", "partial"}
VALID_DIR = {"bullish", "bearish", "neutral"}


# ───────────────────────────── 账本读写 ─────────────────────────────
def _load() -> dict[str, Any]:
    if LEDGER_PATH.exists():
        try:
            return json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
        except Exception as exc:
            logging.warning("[SILENT-FAIL] 指标账本 JSON 解析失败，按空账本继续: %s", exc)
            pass
    return {"version": 1, "notes": "regime-aware 指标有效性账本", "signals": []}


def _save(ledger: dict[str, Any]) -> None:
    LEDGER_PATH.write_text(
        json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _today() -> str:
    return date.today().strftime("%Y-%m-%d")


# ───────────────────────────── emit / settle ─────────────────────────────
def emit_signal(
    code: str,
    name: str,
    indicator: str,
    direction: str,
    call: str,
    regime: str,
    phase: str = "",
    horizon: int = 5,
    emit_date: Optional[str] = None,
    note: str = "",
) -> str:
    """记录一次前瞻性调用。返回 signal id（若当日同标的同指标已存在则去重更新）。"""
    if indicator not in INDICATOR_LABELS:
        raise ValueError(f"未知 indicator: {indicator}，可选 {list(INDICATOR_LABELS)}")
    if direction not in VALID_DIR:
        raise ValueError(f"direction 须为 {VALID_DIR}")
    emit_date = emit_date or _today()
    sid = f"sig_{emit_date.replace('-', '')}_{code.replace('.', '_')}_{indicator}"
    ledger = _load()
    sigs = ledger.setdefault("signals", [])
    for s in sigs:
        if s.get("id") == sid:
            # 已存在且未结算 → 更新断言/方向，保留原 emit 时间
            s.update(
                name=name, indicator=indicator, direction=direction, call=call,
                regime=regime, phase=phase, horizon=horizon, note=note,
                theme=life.theme_of(code), tier=life.lifecycle_tier(code),
                tier_adj=life.tier_weight_adj(life.lifecycle_tier(code)),
            )
            _save(ledger)
            return sid
    sigs.append(
        {
            "id": sid,
            "emit_date": emit_date,
            "code": code,
            "name": name,
            "regime": regime,
            "phase": phase,
            "regime_source": "live",  # live=emit时真实L1；estimated=回补
            "indicator": indicator,
            "direction": direction,
            "call": call,
            "horizon_days": horizon,
            "status": "open",
            "settle_date": None,
            "actual_pct": None,
            "bench_pct": None,
            "alpha": None,
            "note": note,
            "theme": life.theme_of(code),
            "tier": life.lifecycle_tier(code),
            "tier_adj": life.tier_weight_adj(life.lifecycle_tier(code)),
        }
    )
    _save(ledger)
    return sid


def settle_signal(
    sid: str,
    status: str,
    actual_pct: Optional[float] = None,
    bench_pct: Optional[float] = None,
    settle_date: Optional[str] = None,
    note: str = "",
) -> bool:
    """结算一条信号：标记命中/失效，可选填实际收益与基准超额。"""
    if status not in VALID_STATUS or status == "open":
        raise ValueError(f"settle status 须为 hit/miss/partial")
    ledger = _load()
    for s in ledger.get("signals", []):
        if s.get("id") == sid:
            s["status"] = status
            s["settle_date"] = settle_date or _today()
            if actual_pct is not None:
                s["actual_pct"] = actual_pct
            if bench_pct is not None:
                s["bench_pct"] = bench_pct
            if actual_pct is not None and bench_pct is not None:
                s["alpha"] = round(actual_pct - bench_pct, 2)
            if note:
                s["note"] = (s.get("note") or "") + " | " + note
            _save(ledger)
            return True
    return False


# ───────────────────────────── 统计 ─────────────────────────────
def _resolved(sig: dict[str, Any]) -> bool:
    return sig.get("status") in ("hit", "miss", "partial")


def scoreboard(regime: Optional[str] = None) -> list[dict[str, Any]]:
    """按 指标 聚合胜率；若给定 regime 则只统计该环境样本。"""
    ledger = _load()
    buckets: dict[str, dict[str, Any]] = {}
    for s in ledger.get("signals", []):
        if not _resolved(s):
            continue
        if regime and s.get("regime") != regime:
            continue
        ind = s["indicator"]
        b = buckets.setdefault(
            ind,
            {
                "indicator": ind,
                "label": INDICATOR_LABELS.get(ind, ind),
                "n": 0, "hit": 0, "miss": 0, "partial": 0,
                "n_regimes": set(),
                "sum_alpha": 0.0, "n_alpha": 0,
                "codes": set(),
            },
        )
        b["n"] += 1
        b["n_regimes"].add(s.get("regime"))
        b["codes"].add(s.get("code"))
        if s["status"] == "hit":
            b["hit"] += 1
        elif s["status"] == "miss":
            b["miss"] += 1
        else:
            b["partial"] += 1
        if s.get("alpha") is not None:
            b["sum_alpha"] += s["alpha"]
            b["n_alpha"] += 1
    rows = []
    for b in buckets.values():
        hit_rate = b["hit"] / b["n"] if b["n"] else 0.0
        avg_alpha = b["sum_alpha"] / b["n_alpha"] if b["n_alpha"] else None
        rows.append(
            {
                "indicator": b["indicator"],
                "label": b["label"],
                "n": b["n"],
                "hit": b["hit"],
                "miss": b["miss"],
                "partial": b["partial"],
                "hit_rate": round(hit_rate, 3),
                "avg_alpha": round(avg_alpha, 2) if avg_alpha is not None else None,
                "n_regimes": len(b["n_regimes"]),
                "n_codes": len(b["codes"]),
            }
        )
    rows.sort(key=lambda r: (-r["hit_rate"], -r["n"]))
    return rows


def regime_matrix() -> list[dict[str, Any]]:
    """环境 × 指标 命中率矩阵，用于识别「同指标在不同环境表现相反」。"""
    ledger = _load()
    cell: dict[tuple[str, str], dict[str, int]] = {}
    for s in ledger.get("signals", []):
        if not _resolved(s):
            continue
        rg = s.get("regime") or "unknown"
        ind = s["indicator"]
        c = cell.setdefault((rg, ind), {"n": 0, "hit": 0})
        c["n"] += 1
        if s["status"] == "hit":
            c["hit"] += 1
    seen_regimes = sorted({rg for (rg, _) in cell})
    seen_inds = sorted({ind for (_, ind) in cell})
    rows = []
    for rg in seen_regimes:
        row = {"regime": rg}
        for ind in seen_inds:
            c = cell.get((rg, ind))
            if c:
                row[ind] = f"{c['hit']}/{c['n']}"
            else:
                row[ind] = "-"
        rows.append(row)
    return rows


def open_signals(regime: Optional[str] = None) -> list[dict[str, Any]]:
    ledger = _load()
    out = [s for s in ledger.get("signals", []) if s.get("status") == "open"]
    if regime:
        out = [s for s in out if s.get("regime") == regime]
    return out


def current_regime_recommendation(l1_state: str) -> dict[str, Any]:
    """当前环境下：哪些指标可信(lean on)、待观察(watch)、失效(discount)。

    样本不足时回退到「全环境」数据并标注，避免小样本伪结论。
    """
    rows = scoreboard(regime=l1_state)
    if not rows:
        rows = scoreboard()  # 回退全环境
        source = "全环境(本环境样本不足)"
    else:
        source = f"本环境 {l1_state}"
    lean, watch, discount = [], [], []
    for r in rows:
        if r["n"] < MIN_N_REGIME:
            watch.append(r)
        elif r["hit_rate"] >= LEAN_HIT:
            lean.append(r)
        elif r["hit_rate"] < DISCOUNT_HIT:
            discount.append(r)
        else:
            watch.append(r)
    return {
        "l1_state": l1_state,
        "source": source,
        "lean": lean,
        "watch": watch,
        "discount": discount,
    }


# ───────────────────────────── 历史回测证据 ─────────────────────────────
def load_backtest() -> Optional[dict[str, Any]]:
    """加载 backtest_indicator_regimes.py 产出的全历史分环境回测（大样本）。"""
    if BACKTEST_PATH.exists():
        try:
            return json.loads(BACKTEST_PATH.read_text(encoding="utf-8"))
        except Exception as exc:
            logging.warning("[SILENT-FAIL] 分环境回测 JSON 解析失败: %s", exc)
            return None
    return None


def backtest_recommendation(l1_state: str) -> dict[str, Any]:
    """当前环境下：基于全历史回测（n 上万）给出 lean / watch / discount / veto。

    与 current_regime_recommendation（仅手动账本小样本）互补：回测证据样本大、
    结论稳健；手动账本是「实盘待结算」的 live 断言。两者并列呈现。
    """
    bt = load_backtest()
    if not bt:
        return {"available": False, "l1_state": l1_state}
    inds = bt.get("indicators", {})
    lean, watch, discount, veto = [], [], [], []
    for ind, spec in inds.items():
        cell = spec["by_regime"].get(l1_state) or spec["by_regime"].get("ALL")
        if not cell or cell.get("hit_rate") is None:
            continue
        if cell.get("n", 0) < 200:  # 该环境样本太少，退回全环境
            cell = spec["by_regime"].get("ALL")
            if not cell or cell.get("hit_rate") is None:
                continue
        row = {
            "indicator": ind, "label": spec["label"],
            "direction": spec["direction"], "hit_rate": cell["hit_rate"],
            "avg_alpha": cell["avg_alpha"], "n": cell["n"], "ic": cell.get("ic"),
        }
        if spec["direction"] == "bearish":
            # 超涨过滤：命中=过热后跑输基准（过滤正确）。≥51% 视为可信 veto
            if row["hit_rate"] >= 0.51:
                veto.append(row)
            else:
                watch.append(row)
        else:
            if row["hit_rate"] >= 0.52 and (row["avg_alpha"] or 0) > 0.8:
                lean.append(row)
            elif row["hit_rate"] < 0.46 or (row["avg_alpha"] is not None and row["avg_alpha"] < 0):
                discount.append(row)
            else:
                watch.append(row)
    lean.sort(key=lambda r: -(r["avg_alpha"] or 0))
    discount.sort(key=lambda r: (r["avg_alpha"] or 0))
    return {
        "available": True, "l1_state": l1_state, "as_of": bt.get("as_of"),
        "lean": lean, "watch": watch, "discount": discount, "veto": veto,
    }


def format_backtest_block(l1_state: str) -> str:
    rec = backtest_recommendation(l1_state)
    if not rec.get("available"):
        return "_（暂无 indicator_backtest.json；先跑 `python backtest_indicator_regimes.py`）_"
    lines = [
        f"**历史回测证据（全历史 2022→{rec['as_of']}，{l1_state} 环境）** — "
        "个股前5日收益减沪深300基准：\n",
    ]
    if rec["lean"]:
        lines.append("- 🟢 **本环境可信(优先参考)**：" + "、".join(
            f"{r['label']}(命中{r['hit_rate']:.0%},α{r['avg_alpha']:+.1f}pp,n={r['n']})"
            for r in rec["lean"]))
    if rec["veto"]:
        lines.append("- 🛡 **超涨过滤可信(作 veto)**：" + "、".join(
            f"{r['label']}(过热后跑输{r['hit_rate']:.0%},α{r['avg_alpha']:+.1f}pp)"
            for r in rec["veto"]))
    if rec["discount"]:
        lines.append("- 🔴 **本环境失效(打折/慎用)**：" + "、".join(
            f"{r['label']}(命中{r['hit_rate']:.0%},α{r['avg_alpha']:+.1f}pp)"
            for r in rec["discount"]))
    if rec["watch"]:
        lines.append("- ⚪ **中性(综合判断)**：" + "、".join(
            f"{r['label']}(命中{r['hit_rate']:.0%},α{r['avg_alpha']:+.1f}pp)"
            for r in rec["watch"]))
    lines.append(
        "\n> 注：单一指标命中率普遍贴近 50%，**没有银弹**；真正稳健的边缘是"
        "「板块主线 + 避开超涨」，且多指标共振(combo)在震荡市略优。回测只定「权重倾向」，"
        "不作为买卖指令。"
    )
    return "\n".join(lines) + "\n"


MODEL_JSON = ROOT / "data" / "regime_model_metrics.json"


def load_model_metrics() -> Optional[dict]:
    if MODEL_JSON.exists():
        try:
            return json.loads(MODEL_JSON.read_text(encoding="utf-8"))
        except Exception as exc:
            logging.warning("[SILENT-FAIL] 模型指标 JSON 解析失败: %s", exc)
            pass
    return None


def format_model_block(l1_state: str) -> str:
    """ML 融合模型（LightGBM 时间外验证）的当前环境结论块。"""
    m = load_model_metrics()
    if not m:
        return "_（暂无 regime_model_metrics.json；先跑 `python train_regime_model.py`）_"
    res = m.get("results", {}).get(l1_state)
    if not res or res.get("skipped"):
        return f"_（{l1_state} 环境模型样本不足，未训练）_"
    mw = m.get("model_weights", {}).get(l1_state, {}).get("by_indicator", {})
    top = sorted(mw.items(), key=lambda kv: -kv[1])[:4]
    lines = [
        f"**ML 融合模型（LightGBM 时间外验证，{l1_state} 环境）** — "
        "16 特征非线性融合预测「未来5日跑赢沪深300」：",
        f"- 测试 AUC={res['test_auc']} ｜ IC={res['test_ic']} ｜ "
        f"top档命中{res['top_hit_rate']:.0%} ｜ top档α{res['top_avg_alpha']:+.1f}pp"
        f"（测试集={res['n_test']}样本，训练期未见）",
        "- 该环境「该信谁」（模型特征重要性权重）：" + "、".join(
            f"{INDICATOR_LABELS.get(k, k)}{w:.0%}" for k, w in top),
    ]
    if res["test_auc"] >= 0.52:
        lines.append(
            "> 模型有效但幅度有限：AUC≈0.53 说明「综合看+分环境」确实优于单一指标，"
            "但提升不大——**指标是权重倾向，不是精确买卖信号**。"
        )
    else:
        lines.append(
            "> 该环境模型 AUC≈0.50（≈随机）：个股短期超额收益几乎不可预测（β 主导），"
            "更应靠「板块主线 + 仓位纪律」而非择时。"
        )
    return "\n".join(lines) + "\n"


def effective_mainline_weights(l1_state: str) -> list[tuple[str, str, float, float]]:
    """主线信号的有效权重 = 分环境 mainline 基础权重 × 生命周期位置乘子。

    这是「板块动量(mainline) × 生命周期位置(tier_weight_adj)」的工程化落地：
    同一环境里，SCALE/INFLECTION 主题的主线权重要高于 EARLY/MATURE，
    使推荐引擎在「跟强势板块」时再叠加「卖铲人/拐点」的偏置。
    """
    bt = load_backtest()
    w = bt.get("regime_weights", {}).get(l1_state) or bt.get("regime_weights", {}).get("NEUTRAL", [])
    ml = [x for x in w if x["indicator"] == "mainline"]
    base = ml[0]["weight"] if ml else 0.0
    out = []
    for th, tier in life.THEME_TIER.items():
        adj = life.tier_weight_adj(tier)
        out.append((th, tier, round(base * adj, 3), adj))
    return sorted(out, key=lambda x: -x[2])


def format_lifecycle_block(l1_state: str) -> str:
    """佩雷斯产业周期 × 渗透率 overlay 块：对「板块主线」信号按生命周期位置加权，
    并给出安装期的纪律约束。作为比 ML 更可复制、更稳健的 edge 呈现。"""
    po = life.PERIOD_OVERLAY
    rules = po["rules"]
    # 统计我们跟踪标的的档位分布
    dist: dict[str, list[str]] = {}
    for code, th in life.STOCK_THEME.items():
        dist.setdefault(life.THEME_TIER[th], []).append(code)
    tier_label = {
        "EARLY": "导入前夜(<3%)", "INFLECTION": "加速拐点(3-15%)",
        "SCALE": "陡峭主升(15-50%)", "MATURE": "成熟饱和(>50%)",
    }
    lines = [
        "**产业生命周期 × 渗透率 overlay（佩雷斯框架）** — 对「板块主线」信号按生命周期位置加权：",
        f"- 当前定性阶段：**{po['phase']}**（金融资本狂热段；钱在「卖铲人」=AI基础设施，不在终端应用）",
        "- 主线信号权重乘子：INFLECTION×1.25 / SCALE×1.15 / EARLY×0.7 / MATURE×0.6",
        f"- 🛡 安装期纪律：单主题集中度上限 {rules['single_theme_cap']:.0%} ｜ "
        f"EARLY档单票上限 {rules['early_tier_single_cap']:.0%} ｜ 保留现金缓冲={rules['keep_cash_buffer']}",
        "- 战略超配主题（卖铲人）：" + "、".join(rules["strategic_overweight"]),
    ]
    for t in ["INFLECTION", "SCALE", "EARLY", "MATURE"]:
        if t in dist:
            lines.append(
                f"  - {tier_label[t]}（adj×{life.tier_weight_adj(t)}）："
                + "、".join(dist[t])
            )
    lines.append(
        "\n> 注：渗透率为机构预测会修正；生命周期定位是「可复制的 edge」——安装期卖铲人"
        "+拐点重仓，但 EARLY 档高波动须小仓、MATURE 档防饱和；**转折点是真风险**，"
        "越接近狂热末端越要守现金缓冲。"
    )
    # 主线有效权重表（mainline × 生命周期位置）——本集成的关键落点
    emw = effective_mainline_weights(l1_state)
    if emw:
        base = emw[0][2] / emw[0][3]  # 还原基础权重
        lines.append(
            f"\n**主线有效权重（基础 {base:.0%} × 生命周期位置）— 当前环境 {l1_state}**："
        )
        for th, tier, eff, adj in emw[:8]:
            lines.append(f"  - {th}（{tier}，×{adj}）→ **{eff:.0%}**")
        lines.append("  - （仅列前 8；SCALE/INFLECTION 主题获正偏置，EARLY/MATURE 折让）")
    return "\n".join(lines) + "\n"


# ───────────────────────────── 输出 ─────────────────────────────
def format_recap_section(as_of: str, l1_state: str = "NEUTRAL") -> str:
    """给 daily_core 用的复盘段落。"""
    rec = current_regime_recommendation(l1_state)
    lines: list[str] = []
    lines.append("## 指标有效性仪表盘（regime-aware · 动态反馈环）\n")
    lines.append(
        "> 本段由 signal_ledger 自动生成。同一指标在不同市场环境胜率可能相反；"
        "样本积累中，结论会随结算不断修正，**不构成买卖指令**。\n"
    )
    lines.append(f"**当前环境 {rec['l1_state']}** · 数据源：{rec['source']}\n")

    if rec["lean"]:
        lean_str = "、".join(
            f"{r['label']}(胜率{r['hit_rate']:.0%},n={r['n']})" for r in rec["lean"]
        )
        lines.append(f"- 🟢 **本环境可信(优先参考)**：{lean_str}")
    if rec["discount"]:
        disc_str = "、".join(
            f"{r['label']}(胜率{r['hit_rate']:.0%},n={r['n']})" for r in rec["discount"]
        )
        lines.append(f"- 🔴 **本环境失效(打折/慎用)**：{disc_str}")
    if rec["watch"]:
        watch_str = "、".join(
            f"{r['label']}(胜率{r['hit_rate']:.0%},n={r['n']})" for r in rec["watch"]
        )
        lines.append(f"- ⚪ **样本不足(综合判断)**：{watch_str}")

    if not (rec["lean"] or rec["discount"] or rec["watch"]):
        lines.append("- ⚪ 暂无已结算样本，环境有效性尚未分化。")

    # 待结算信号（持仓中需跟踪验证的断言）
    opens = open_signals(regime=l1_state) or open_signals()
    if opens:
        lines.append("\n**待结算信号（本环境）** — 到期后回填实际收益以校准胜率：\n")
        for s in opens[:12]:
            tag = INDICATOR_LABELS.get(s["indicator"], s["indicator"])
            lines.append(
                f"- `{s['code']}` {s['name']} · [{tag}] {s['direction']}：{s['call']} "
                f"（emit {s['emit_date']}，观察{s['horizon_days']}日）"
            )

    # 历史回测证据块（全历史大样本，与上面的手动账本互补）
    lines.append("\n" + format_backtest_block(l1_state))

    # 环境×指标矩阵（有样本才展示，用于识别同指标跨环境表现相反）
    matrix = regime_matrix()
    if matrix and any(
        any(v not in ("-",) for k, v in row.items() if k != "regime") for row in matrix
    ):
            lines.append("\n<details><summary>环境×指标 命中率矩阵</summary>\n")
            # 取出现的指标列
            inds = sorted({k for row in matrix for k in row if k != "regime"})
            header = "| 环境 | " + " | ".join(INDICATOR_LABELS.get(i, i) for i in inds) + " |"
            sep = "|------|" + "------|" * len(inds)
            lines.append(header)
            lines.append(sep)
            for row in matrix:
                cells = " | ".join(row.get(i, "-") for i in inds)
                lines.append(f"| {row['regime']} | {cells} |")
            lines.append("\n*格式 命中/样本；- 表示无样本*")
            lines.append("</details>")

    # ML 融合模型块（最权威的大样本时间外结论，置于末尾）
    lines.append("\n" + format_model_block(l1_state))

    # 产业生命周期 × 渗透率 overlay 块（比 ML 更可复制的 edge，置于最末）
    lines.append("\n" + format_lifecycle_block(l1_state))

    return "\n".join(lines) + "\n"


# ───────────────────────────── CLI ─────────────────────────────
def _cmd_emit(args: argparse.Namespace) -> None:
    sid = emit_signal(
        code=args.code, name=args.name, indicator=args.indicator,
        direction=args.direction, call=args.call, regime=args.regime,
        phase=args.phase, horizon=args.horizon, emit_date=args.emit_date,
        note=args.note,
    )
    print(f"已记录: {sid}")


def _cmd_settle(args: argparse.Namespace) -> None:
    ok = settle_signal(
        args.id, args.status, actual_pct=args.actual, bench_pct=args.bench,
        settle_date=args.settle_date, note=args.note,
    )
    print("已结算" if ok else f"未找到 {args.id}")


def _cmd_show(args: argparse.Namespace) -> None:
    rows = scoreboard(regime=args.regime)
    print(f"# 指标有效性（{'全环境' if not args.regime else args.regime}）[手动账本]")
    for r in rows:
        print(f"{r['label']:<16} 胜率{r['hit_rate']:.0%}  n={r['n']}  "
              f"命中{r['hit']}/失效{r['miss']}/部分{r['partial']}  "
              f"均α={r['avg_alpha'] if r['avg_alpha'] is not None else '—'}")
    rec = current_regime_recommendation(args.regime or "NEUTRAL")
    print(f"\n# 当前环境 {rec['l1_state']} 建议（手动账本 · {rec['source']}）")
    print("  可信:", [r["label"] for r in rec["lean"]] or "—")
    print("  失效:", [r["label"] for r in rec["discount"]] or "—")
    print("  待观察:", [r["label"] for r in rec["watch"]] or "—")

    # 追加全历史回测证据
    btr = backtest_recommendation(args.regime or "NEUTRAL")
    if btr.get("available"):
        print(f"\n# 全历史回测建议（{btr['l1_state']} 环境，2022→{btr['as_of']}）")
        print("  可信:", [f"{r['label']}({r['hit_rate']:.0%}/α{r['avg_alpha']:+.1f})" for r in btr["lean"]] or "—")
        print("  veto:", [r["label"] for r in btr["veto"]] or "—")
        print("  失效:", [f"{r['label']}({r['hit_rate']:.0%})" for r in btr["discount"]] or "—")
        print("  中性:", [r["label"] for r in btr["watch"]] or "—")

    # 追加 ML 融合模型结论
    mm = load_model_metrics()
    if mm:
        mr = mm.get("results", {}).get(args.regime or "NEUTRAL")
        if mr and not mr.get("skipped"):
            mw = mm.get("model_weights", {}).get(args.regime or "NEUTRAL", {}).get("by_indicator", {})
            top = sorted(mw.items(), key=lambda kv: -kv[1])[:3]
            print(f"\n# ML 融合模型（{args.regime or 'NEUTRAL'} 环境）")
            print(f"  AUC={mr['test_auc']} IC={mr['test_ic']} topα={mr['top_avg_alpha']:+.1f}pp")
            print("  该信:", [f"{INDICATOR_LABELS.get(k,k)}{w:.0%}" for k, w in top] or "—")


def _cmd_backtest(args: argparse.Namespace) -> None:
    print(format_backtest_block(args.regime))


def _cmd_lifecycle(args: argparse.Namespace) -> None:
    print(format_lifecycle_block(args.regime))


def _cmd_section(args: argparse.Namespace) -> None:
    print(format_recap_section(args.as_of, args.regime))


def main() -> None:
    p = argparse.ArgumentParser(description="指标有效性账本 (regime-aware)")
    sub = p.add_subparsers(dest="cmd", required=True)

    pe = sub.add_parser("emit", help="记录一次前瞻性信号调用")
    pe.add_argument("--code", required=True)
    pe.add_argument("--name", required=True)
    pe.add_argument("--indicator", required=True, choices=list(INDICATOR_LABELS))
    pe.add_argument("--direction", required=True, choices=VALID_DIR)
    pe.add_argument("--call", required=True)
    pe.add_argument("--regime", required=True)
    pe.add_argument("--phase", default="")
    pe.add_argument("--horizon", type=int, default=5)
    pe.add_argument("--emit-date", default=None)
    pe.add_argument("--note", default="")
    pe.set_defaults(func=_cmd_emit)

    ps = sub.add_parser("settle", help="结算信号")
    ps.add_argument("--id", required=True)
    ps.add_argument("--status", required=True, choices=["hit", "miss", "partial"])
    ps.add_argument("--actual", type=float, default=None)
    ps.add_argument("--bench", type=float, default=None)
    ps.add_argument("--settle-date", default=None)
    ps.add_argument("--note", default="")
    ps.set_defaults(func=_cmd_settle)

    psh = sub.add_parser("show", help="查看胜率与建议")
    psh.add_argument("--regime", default=None)
    psh.set_defaults(func=_cmd_show)

    ps2 = sub.add_parser("section", help="生成复盘段落")
    ps2.add_argument("--as-of", default=_today())
    ps2.add_argument("--regime", default="NEUTRAL")
    ps2.set_defaults(func=_cmd_section)

    pb = sub.add_parser("backtest", help="查看全历史分环境回测建议")
    pb.add_argument("--regime", default="NEUTRAL")
    pb.set_defaults(func=_cmd_backtest)

    plf = sub.add_parser("lifecycle", help="查看产业生命周期/渗透率 overlay（佩雷斯框架）")
    plf.add_argument("--regime", default="NEUTRAL")
    plf.set_defaults(func=_cmd_lifecycle)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
