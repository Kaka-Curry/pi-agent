#!/usr/bin/env python3
"""
5-Lens 聚合器 —— 消费所有统一后的透镜输出，生成跨透镜交叉信号。

输出:
    output/unified/master_aggregated.json    — 完整聚合结果
    output/unified/consensus_top10.csv       — 共识Top10 CSV
    output/unified/daily_lens_report.md      — 每日透镜报告

用法:
    python aggregator.py                     # 聚合全部透镜
    python aggregator.py --min-consensus 3   # 至少3个透镜一致才纳入共识
"""

import json
import csv
import os
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Set, Tuple
from collections import Counter, defaultdict

PROJECT_ROOT = Path(__file__).resolve().parent.parent
UNIFIED_DIR = PROJECT_ROOT / "output" / "unified"

LENS_IDS = [
    "external_systems", "kronos_forecast", "a_stock_ml",
    "trading_agents", "ml_rank", "github_ai_trader", "limitup_t1"
]

ACTION_SCORE = {"buy": 3, "hold": 1, "reduce": -1, "discuss": 2, "watch": 0, "none": 0}
DIRECTION_SCORE = {"up": 1, "down": -1, "flat": 0, "unknown": 0}


def load_all_unified() -> List[Dict]:
    """加载所有统一透镜输出"""
    lenses = []
    for lens_id in LENS_IDS:
        path = UNIFIED_DIR / f"{lens_id}_unified.json"
        if path.exists():
            with open(path, "r", encoding="utf-8") as f:
                lenses.append(json.load(f))
        else:
            print(f"  ⚠️  {lens_id}_unified.json 不存在，跳过")
    return lenses


def aggregate_signals(lenses: List[Dict], min_consensus: int = 2) -> Dict:
    """核心聚合逻辑"""
    # lens -> set of ts_codes
    lens_stocks: Dict[str, Set[str]] = {}
    # ts_code -> list of signals from all lenses
    stock_signals: Dict[str, List[Dict]] = defaultdict(list)

    for lens in lenses:
        lens_id = lens["lens_meta"]["lens_id"]
        stocks = set()
        for sig in lens.get("signals", []):
            ts_code = sig["ts_code"]
            if ts_code and not ts_code.startswith("_"):  # skip meta signals
                stocks.add(ts_code)
                stock_signals[ts_code].append({
                    "lens_id": lens_id,
                    "action": sig.get("action", "none"),
                    "direction": sig.get("direction", "unknown"),
                    "confidence": sig.get("confidence", 0.5),
                    "reasons": sig.get("reasons", []),
                    "lens_signals": sig.get("lens_signals", {}),
                })
        lens_stocks[lens_id] = stocks

    # 计算共识
    consensus_stocks = []  # 多透镜一致看多
    divergence_stocks = []  # 多透镜分歧
    all_stocks = set()
    for stocks in lens_stocks.values():
        all_stocks |= stocks

    for ts_code in all_stocks:
        sigs = stock_signals[ts_code]
        n_lenses = len(sigs)
        if n_lenses < min_consensus:
            continue

        actions = [ACTION_SCORE.get(s["action"], 0) for s in sigs]
        directions = [DIRECTION_SCORE.get(s["direction"], 0) for s in sigs]

        total_action = sum(actions)
        avg_action = total_action / n_lenses
        action_agree = sum(1 for a in actions if a > 0)

        if action_agree >= min_consensus and avg_action >= 1.5:
            consensus_stocks.append({
                "ts_code": ts_code,
                "n_lenses": n_lenses,
                "action_score": avg_action,
                "n_buy": sum(1 for a in actions if a >= 3),
                "n_positive": action_agree,
                "lens_ids": [s["lens_id"] for s in sigs],
                "best_action": "buy" if avg_action >= 2 else "hold",
            })
        elif action_agree >= 1 and sum(1 for a in actions if a < 0) >= 1:
            divergence_stocks.append({
                "ts_code": ts_code,
                "n_lenses": n_lenses,
                "n_bullish": action_agree,
                "n_bearish": sum(1 for a in actions if a < 0),
                "lens_ids": [s["lens_id"] for s in sigs],
            })

    # 透镜重叠矩阵
    lens_ids = list(lens_stocks.keys())
    overlap_matrix = {}
    for l1 in lens_ids:
        overlap_matrix[l1] = {}
        for l2 in lens_ids:
            if l1 == l2:
                overlap_matrix[l1][l2] = len(lens_stocks[l1])
            else:
                overlap_matrix[l1][l2] = len(lens_stocks[l1] & lens_stocks[l2])

    # 排序
    consensus_stocks.sort(key=lambda x: (-x["action_score"], -x["n_buy"]))
    divergence_stocks.sort(key=lambda x: (-abs(x["n_bullish"] - x["n_bearish"])))

    return {
        "generated_at": datetime.now().isoformat(),
        "n_lenses": len(lenses),
        "n_stocks_total": len(all_stocks),
        "lens_stocks_map": {k: len(v) for k, v in lens_stocks.items()},
        "consensus_stocks": consensus_stocks,
        "divergence_stocks": divergence_stocks,
        "lens_overlap_matrix": overlap_matrix,
        "stock_details": {ts: sigs for ts, sigs in stock_signals.items()},
    }


def generate_report(result: Dict) -> str:
    """生成每日 Markdown 报告"""
    lines = []
    lines.append(f"# 📊 5-Lens 每日聚合报告")
    lines.append(f"**生成时间**: {result['generated_at'][:19]}")
    lines.append(f"**参与透镜**: {result['n_lenses']} 个")
    lines.append(f"**覆盖股票**: {result['n_stocks_total']} 只")
    lines.append("")

    # 透镜覆盖
    lines.append("## 🔭 各透镜覆盖")
    lines.append("| 透镜 | 股票数 |")
    lines.append("|------|--------|")
    for lens_id, n in result["lens_stocks_map"].items():
        lines.append(f"| {lens_id} | {n} |")
    lines.append("")

    # 共识股票
    lines.append(f"## ✅ 共识看好 ({len(result['consensus_stocks'])} 只)")
    if result["consensus_stocks"]:
        lines.append("| 代码 | 透镜数 | 动作分 | 买入信号 | 建议 |")
        lines.append("|------|--------|--------|----------|------|")
        for s in result["consensus_stocks"][:10]:
            lines.append(f"| {s['ts_code']} | {s['n_lenses']} | {s['action_score']:.2f} | {s['n_buy']}/{s['n_positive']} | {s['best_action']} |")
    else:
        lines.append("_无满足共识阈值的股票_")
    lines.append("")

    # 分歧股票
    lines.append(f"## ⚠️ 透镜分歧 ({len(result['divergence_stocks'])} 只)")
    if result["divergence_stocks"]:
        lines.append("| 代码 | 透镜数 | 看多 | 看空 |")
        lines.append("|------|--------|------|------|")
        for s in result["divergence_stocks"][:10]:
            lines.append(f"| {s['ts_code']} | {s['n_lenses']} | {s['n_bullish']} | {s['n_bearish']} |")
    else:
        lines.append("_无显著分歧_")
    lines.append("")

    # 透镜重叠矩阵
    lines.append("## 🔗 透镜重叠矩阵")
    lens_ids = sorted(result["lens_overlap_matrix"].keys())
    lines.append("|  | " + " | ".join(l[:12] for l in lens_ids) + " |")
    lines.append("|" + "|".join(["---"] * (len(lens_ids) + 1)) + "|")
    for l1 in lens_ids:
        row = [str(result["lens_overlap_matrix"][l1].get(l2, 0)) for l2 in lens_ids]
        lines.append(f"| {l1[:12]} | " + " | ".join(row) + " |")
    lines.append("")

    lines.append("---")
    lines.append("*由 5-Lens 聚合器自动生成*")
    return "\n".join(lines)


def main(min_consensus: int = 2):
    print(f"🔄 聚合 {min_consensus}+ 透镜共识...")
    lenses = load_all_unified()
    if not lenses:
        print("❌ 没有可用的透镜输出，请先运行 lens_adapters.py --all")
        return

    print(f"  📥 加载了 {len(lenses)} 个透镜")
    result = aggregate_signals(lenses, min_consensus)

    # 写 JSON
    json_path = UNIFIED_DIR / "master_aggregated.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"  ✅ JSON: {json_path}")

    # 写共识 CSV
    if result["consensus_stocks"]:
        csv_path = UNIFIED_DIR / "consensus_top10.csv"
        with open(csv_path, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=["ts_code", "n_lenses", "action_score", "n_buy", "n_positive", "best_action", "lens_ids"])
            writer.writeheader()
            for s in result["consensus_stocks"]:
                s["lens_ids"] = ";".join(s["lens_ids"])
                writer.writerow(s)
        print(f"  ✅ CSV: {csv_path} ({len(result['consensus_stocks'])} 行)")

    # 写报告
    report = generate_report(result)
    report_path = UNIFIED_DIR / "daily_lens_report.md"
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(report)
    print(f"  ✅ 报告: {report_path}")

    # 汇总
    print(f"\n📊 聚合结果:")
    print(f"  共识看好: {len(result['consensus_stocks'])} 只")
    if result["consensus_stocks"]:
        for s in result["consensus_stocks"][:5]:
            print(f"    • {s['ts_code']}: {s['n_lenses']}个透镜一致, 动作分={s['action_score']:.2f}")
    print(f"  透镜分歧: {len(result['divergence_stocks'])} 只")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="5-Lens 聚合器")
    parser.add_argument("--min-consensus", type=int, default=2, help="最少共识透镜数 (default: 2)")
    args = parser.parse_args()
    main(args.min_consensus)
