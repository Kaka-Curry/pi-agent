#!/usr/bin/env python3
"""
5-Lens 统一输出适配器

将各透镜的原始 JSON 输出转换为 Unified Lens Schema v1 格式。
用法:
    python lens_adapters.py --lens external_systems  # 转换单个透镜
    python lens_adapters.py --all                      # 转换全部透镜
    python lens_adapters.py --lens kronos --output /tmp/kronos_unified.json

输出路径:
    output/unified/{lens_id}_unified.json
"""

import json
import sys
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

# ── 项目路径 ───────────────────────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = PROJECT_ROOT / "output"
UNIFIED_DIR = OUTPUT_DIR / "unified"


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def load_raw(lens_id: str) -> dict:
    """加载原始透镜输出 JSON"""
    mapping = {
        "external_systems": "external_systems_lens.json",
        "kronos_forecast": "kronos_lens.json",
        "a_stock_ml": "a_stock_ml_lens.json",
        "trading_agents": "trading_agents_lens.json",
        "ml_rank": "ml_rank_lens.json",
        "github_ai_trader": "github_ai_trader_lens.json",
        "limitup_t1": "limitup_t1_lens.json",
        "limitup_continuation": "limitup_continuation_lens.json",
    }
    filename = mapping.get(lens_id)
    if not filename:
        raise ValueError(f"未知透镜 ID: {lens_id}")
    path = OUTPUT_DIR / filename
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def build_meta(lens_id: str, data: dict, name: str) -> dict:
    """构建统一的 lens_meta"""
    return {
        "lens_id": lens_id,
        "lens_name": name,
        "generated_at": data.get("generated_at", datetime.now().isoformat()),
        "trade_date": data.get("trade_date") or data.get("signal_date"),
        "audit_only": data.get("audit_only", True),
        "status": "ok" if data else "skipped",
    }


# ── 各透镜适配函数 ──────────────────────────────────────

def adapt_external_systems(data: dict) -> dict:
    """StockScanner + stock-analysis-core 透镜"""
    meta = build_meta("external_systems", data, "外部系统透镜(StockScanner+stock-analysis-core)")
    signals = []
    for ts_code in data.get("top10", []):
        signals.append({
            "ts_code": ts_code,
            "name": "",
            "source": "top10",
            "direction": "unknown",
            "confidence": 0.5,
            "action": "none",
            "reasons": [],
            "lens_signals": {
                "in_top10": True,
            }
        })
    ss = data.get("stock_scanner", {})
    sac = data.get("stock_analysis_core", {})
    return {
        "schema_version": "1.0.0",
        "lens_meta": meta,
        "signals": signals,
        "summary": {
            "n_total": len(signals),
            "n_valid": len(signals),
            "stock_scanner_files": list(ss.keys()) if ss else [],
            "stock_analysis_core_files": list(sac.keys()) if sac else [],
        }
    }


def adapt_kronos(data: dict) -> dict:
    """Kronos 时序预测透镜"""
    meta = build_meta("kronos_forecast", data, "Kronos时序预测透镜")
    signals = []
    for row in data.get("rows", []):
        direction = row.get("direction", "flat")
        conf = 0.7 if direction == "up" else (0.6 if direction == "down" else 0.5)
        action_map = {"up": "buy", "down": "reduce", "flat": "hold"}
        signals.append({
            "ts_code": row.get("ts_code", ""),
            "name": row.get("name", ""),
            "source": "top10",
            "direction": direction,
            "confidence": conf,
            "action": action_map.get(direction, "none"),
            "reasons": [f"Kronos 5日预测: {direction}, 中位数收益={row.get('fwd_median_ret', 0):.2%}"],
            "lens_signals": {
                "pred_len": row.get("pred_len", 5),
                "fwd_median_ret": row.get("fwd_median_ret"),
                "fwd_end_ret": row.get("fwd_end_ret"),
                "pred_closes": row.get("pred_closes", []),
                "last_close": row.get("last_close"),
            }
        })
    return {
        "schema_version": "1.0.0",
        "lens_meta": meta,
        "signals": signals,
        "summary": {
            "n_total": data.get("n_total", 0),
            "n_valid": data.get("n_ok", 0),
            "direction_up": sum(1 for s in signals if s["direction"] == "up"),
            "direction_down": sum(1 for s in signals if s["direction"] == "down"),
            "pred_len": data.get("pred_len", 5),
        }
    }


def adapt_a_stock_ml(data: dict) -> dict:
    """a_stock_analysis 市场阶段透镜"""
    meta = build_meta("a_stock_ml", data, "A股市场阶段ML透镜")
    signals = []
    for row in data.get("rows", []):
        chase = row.get("chase_allowed", False)
        guidance = row.get("action_guidance", "")
        action = "buy" if "建仓" in guidance else ("reduce" if "减仓" in guidance else "hold")
        signals.append({
            "ts_code": row.get("ts_code", ""),
            "name": row.get("name", ""),
            "source": row.get("source", "top10"),
            "direction": "unknown",
            "confidence": row.get("phase_confidence", 0.5),
            "action": action,
            "reasons": row.get("reasons", []),
            "lens_signals": {
                "market_phase": row.get("market_phase", ""),
                "phase_zh": row.get("phase_zh", ""),
                "chase_allowed": chase,
                "action_guidance": guidance,
                "position_guidance": row.get("position_guidance", ""),
                "strategy_action": row.get("strategy_action", ""),
                "xgb_bundle_present": row.get("xgb_bundle_present", False),
            }
        })
    return {
        "schema_version": "1.0.0",
        "lens_meta": meta,
        "signals": signals,
        "summary": {
            "n_total": data.get("n_rows", 0),
            "n_valid": len(signals),
            "engine_status": data.get("engine_status", ""),
            "xgb_status": data.get("xgb_status", ""),
        }
    }


def adapt_trading_agents(data: dict) -> dict:
    """TradingAgents 多角色辩论透镜"""
    meta = build_meta("trading_agents", data, "TradingAgents多角色辩论透镜")
    signals = []
    decision_action_map = {"action": "buy", "discuss": "discuss", "watch": "hold"}
    for row in data.get("rows", []):
        decision = row.get("decision", "watch")
        transcript = row.get("transcript", {})
        reasons = [transcript.get(k, "") for k in ["technical", "bull", "bear"] if transcript.get(k)]
        signals.append({
            "ts_code": row.get("ts_code", ""),
            "name": row.get("name", ""),
            "source": "top10",
            "direction": "unknown",
            "confidence": 0.7 if decision == "action" else (0.5 if decision == "discuss" else 0.3),
            "action": decision_action_map.get(decision, "none"),
            "reasons": reasons,
            "lens_signals": {
                "decision": decision,
                "mode": row.get("mode", ""),
                "risk": transcript.get("risk", ""),
                "manager": transcript.get("manager", ""),
            }
        })
    return {
        "schema_version": "1.0.0",
        "lens_meta": meta,
        "signals": signals,
        "summary": {
            "n_total": data.get("n_rows", 0),
            "n_valid": len(signals),
            "mode": data.get("mode", ""),
            "ollama_up": data.get("ollama_up", False),
            "top_actions": {
                "buy": sum(1 for s in signals if s["action"] == "buy"),
                "hold": sum(1 for s in signals if s["action"] == "hold"),
                "discuss": sum(1 for s in signals if s["action"] == "discuss"),
            }
        }
    }


def adapt_ml_rank(data: dict) -> dict:
    """自有 ML 排序透镜"""
    meta = build_meta("ml_rank", data, "自有ML排序透镜")
    signals = []

    # ML Top10
    for row in data.get("ml_top", []):
        signals.append({
            "ts_code": row.get("ts_code", ""),
            "name": row.get("name", ""),
            "source": "ml_top",
            "direction": "unknown",
            "confidence": row.get("score_ml", 0.5),
            "action": "buy" if row.get("score_ml", 0) > 0.6 else "hold",
            "reasons": [f"ML评分: {row.get('score_ml', 0):.3f}, in_prod_top: {row.get('in_prod_top', False)}"],
            "lens_signals": {
                "score_ml": row.get("score_ml"),
                "score_v3": row.get("score_v3"),
                "score_v3_ml": row.get("score_v3_ml"),
                "in_prod_top": row.get("in_prod_top", False),
            }
        })

    # Prod Top10 with ML scores
    for row in data.get("prod_top", []):
        signals.append({
            "ts_code": row.get("ts_code", ""),
            "name": row.get("name", ""),
            "source": "top10",
            "direction": "unknown",
            "confidence": 0.5,
            "action": "none",
            "reasons": [f"ML排序: {row.get('ml_rank', '?')}"],
            "lens_signals": {
                "score_v3": row.get("score_v3"),
                "score_ml": row.get("score_ml"),
                "ml_rank": row.get("ml_rank"),
            }
        })

    # Holdings
    for row in data.get("holdings", []):
        signals.append({
            "ts_code": row.get("ts_code", ""),
            "name": row.get("name", ""),
            "source": "holding",
            "direction": "unknown",
            "confidence": 0.5,
            "action": "hold",
            "reasons": [f"持仓ML评分: {row.get('score_ml', 0):.3f}"],
            "lens_signals": {
                "score_ml": row.get("score_ml"),
                "ml_rank": row.get("ml_rank"),
            }
        })

    return {
        "schema_version": "1.0.0",
        "lens_meta": meta,
        "signals": signals,
        "summary": {
            "n_total": len(signals),
            "n_valid": len(signals),
            "oos_ic_mean": data.get("oos_ic_mean"),
            "oos_top10_avg_5d": data.get("oos_top10_avg_5d"),
            "overlap_prod_top10": data.get("overlap_prod_top10"),
            "model_status": data.get("model_status", ""),
        }
    }


def adapt_github_ai_trader(data: dict) -> dict:
    """GitHub AI Trader 参考透镜"""
    meta = build_meta("github_ai_trader", data, "GitHub AI Trader参考透镜")
    signals = []
    for row in data.get("lens_rows", []):
        category = row.get("category", "")
        action_map = {"action": "buy", "discuss": "discuss"}
        signals.append({
            "ts_code": row.get("ts_code", ""),
            "name": "",
            "source": "top10",
            "direction": "unknown",
            "confidence": 0.6 if category == "action" else 0.4,
            "action": action_map.get(category, "watch"),
            "reasons": row.get("reasons", []),
            "lens_signals": {
                "category": category,
            }
        })
    return {
        "schema_version": "1.0.0",
        "lens_meta": meta,
        "signals": signals,
        "summary": {
            "n_total": len(signals),
            "n_valid": len(signals),
            "counts": data.get("counts", {}),
        }
    }


def adapt_limitup_t1(data: dict) -> dict:
    """涨停 T-1 技术透镜"""
    meta = build_meta("limitup_t1", data, "涨停T-1技术透镜")
    rules = data.get("rules", [])
    takeaways = data.get("takeaways", [])
    signals = [{
        "ts_code": "_META_",
        "name": "涨停T-1统计信号",
        "source": "expanded",
        "direction": "unknown",
        "confidence": data.get("match_rate", 0.5),
        "action": "none",
        "reasons": takeaways,
        "lens_signals": {
            "n_limit_events": data.get("n_limit_events", 0),
            "n_t1_matched": data.get("n_t1_matched", 0),
            "match_rate": data.get("match_rate", 0),
            "notable_lifts": data.get("notable_lifts", []),
            "rules": rules,
        }
    }]
    return {
        "schema_version": "1.0.0",
        "lens_meta": meta,
        "signals": signals,
        "summary": {
            "n_total": data.get("n_limit_events", 0),
            "n_valid": data.get("n_t1_matched", 0),
            "match_rate": data.get("match_rate", 0),
            "n_notable_lifts": len(data.get("notable_lifts", [])),
            "top_takeaway": takeaways[0] if takeaways else "",
        }
    }


def adapt_limitup_continuation(data: dict) -> dict:
    """涨停板延续信号透镜"""
    meta = build_meta("limitup_continuation", data, "涨停板延续信号透镜")
    summary = data.get("summary", {})
    takeaways = data.get("takeaways", [])
    signals = []

    # Top10 重叠标的
    for r in data.get("continuation_in_top10", []):
        signals.append({
            "ts_code": r["ts_code"],
            "name": r.get("name", ""),
            "source": "continuation_top10_overlap",
            "direction": "bullish",
            "confidence": r.get("score_total", 50) / 100.0,
            "action": "watch",
            "reasons": ["涨停延续候选且在Top10中——关注次日溢价风险"],
            "lens_signals": {
                "score_total": r.get("score_total", 0),
                "is_tech": r.get("is_tech", 0),
                "industry": r.get("industry", ""),
            }
        })

    # prelimit 预筛标的
    for r in data.get("prelimit_candidates", []):
        if r.get("in_signal_all"):
            signals.append({
                "ts_code": r["ts_code"],
                "name": r.get("name", ""),
                "source": "prelimit_in_signal",
                "direction": "watch",
                "confidence": r.get("prelimit_score", 50) / 100.0,
                "action": "none",
                "reasons": [f"涨停预筛标的（smart_money: {r.get('smart_money_tags', '')}）"],
                "lens_signals": {
                    "prelimit_score": r.get("prelimit_score", 0),
                    "smart_money_tags": r.get("smart_money_tags", ""),
                    "harvest_risk": r.get("harvest_risk"),
                    "board": r.get("board", ""),
                }
            })

    return {
        "schema_version": "1.0.0",
        "lens_meta": meta,
        "signals": signals,
        "summary": {
            "n_total": summary.get("n_continuation", 0) + summary.get("n_prelimit", 0),
            "n_valid": summary.get("n_cont_in_top10", 0) + summary.get("n_prelimit_in_signal", 0),
            "n_cont_in_top10": summary.get("n_cont_in_top10", 0),
            "n_prelimit_in_signal": summary.get("n_prelimit_in_signal", 0),
            "top_takeaway": takeaways[0] if takeaways else "",
        }
    }


# ── 适配器注册表 ────────────────────────────────────────

ADAPTERS = {
    "external_systems": ("外部系统透镜(StockScanner+stock-analysis-core)", adapt_external_systems),
    "kronos_forecast": ("Kronos时序预测透镜", adapt_kronos),
    "a_stock_ml": ("A股市场阶段ML透镜", adapt_a_stock_ml),
    "trading_agents": ("TradingAgents多角色辩论透镜", adapt_trading_agents),
    "ml_rank": ("自有ML排序透镜", adapt_ml_rank),
    "github_ai_trader": ("GitHub AI Trader参考透镜", adapt_github_ai_trader),
    "limitup_t1": ("涨停T-1技术透镜", adapt_limitup_t1),
    "limitup_continuation": ("涨停板延续信号透镜", adapt_limitup_continuation),
}


def adapt_lens(lens_id: str, output_path: Optional[str] = None) -> dict:
    """转换单个透镜"""
    name, adapter_fn = ADAPTERS[lens_id]
    raw = load_raw(lens_id)
    if not raw:
        print(f"  ⚠️  {lens_id}: 无原始数据，跳过")
        return {}
    unified = adapter_fn(raw)
    unified["lens_meta"]["runtime_sec"] = 0  # placeholder

    # 写入统一输出
    out_path = Path(output_path) if output_path else (UNIFIED_DIR / f"{lens_id}_unified.json")
    ensure_dir(out_path.parent)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(unified, f, ensure_ascii=False, indent=2)

    n_sig = len(unified.get("signals", []))
    print(f"  ✅ {lens_id}: {n_sig} 条信号 → {out_path.name}")
    return unified


def adapt_all() -> List[dict]:
    """转换全部透镜"""
    results = []
    for lens_id in ADAPTERS:
        result = adapt_lens(lens_id)
        if result:
            results.append(result)
    return results


# ── CLI ──────────────────────────────────────────────────
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="5-Lens 统一输出适配器")
    parser.add_argument("--lens", type=str, help="转换单个透镜 (ID)")
    parser.add_argument("--all", action="store_true", help="转换全部透镜")
    parser.add_argument("--output", type=str, help="自定义输出路径")
    args = parser.parse_args()

    if args.all:
        print(f"🔄 转换全部 {len(ADAPTERS)} 个透镜...")
        adapt_all()
        print(f"\n📁 统一输出: {UNIFIED_DIR}/")
    elif args.lens:
        if args.lens not in ADAPTERS:
            print(f"❌ 未知透镜: {args.lens}")
            print(f"   可用: {', '.join(ADAPTERS.keys())}")
            sys.exit(1)
        adapt_lens(args.lens, args.output)
    else:
        parser.print_help()
