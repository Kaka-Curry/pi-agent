#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V3 Top20 高亮规则引擎
======================
自动检测：
  🟢 连续上榜    — 近5个采样交易日中>=3天在Top20
  🔔 首进Top20   — 今日首次进入Top20（历史数据中从未进入过）
  📉 从Top5回落  — 历史曾进Top5，今日仍在Top20但排名下降
  ⚠️ 掉出Top50   — 曾进Top5，今日跌出Top50（已出局）
  🔥 行业集中    — 某行业在Top20中占比>=30%且环比上升
  💀 覆灭        — 曾进Top5，今日完全不在可评分池中

用法:
  python top20_highlight_rules.py [--today YYYY-MM-DD]
"""

import csv
import os
import sys
from collections import defaultdict, Counter
from datetime import datetime, timedelta

# ── 配置 ──────────────────────────────────────────
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_ROOT = os.path.join(PROJECT_ROOT, "output", "_archive", "recap")
TODAY_CSV = os.path.join(PROJECT_ROOT, "output", "recap", "scores_all_20260721.csv")

# 交易日期对应表 (archive_dir -> trade_date)
ARCHIVE_TRADE_DATE_MAP = {
    # (archive_dir_name, actual_trade_date, label)
    ("20260708", "2026-07-08"),
    ("20260709", "2026-07-09"),
    ("20260712", "2026-07-10"),
    ("20260713", "2026-07-13"),
    ("20260714", "2026-07-14"),
    ("20260715", "2026-07-15"),
    ("20260717", "2026-07-17"),
}

# 近期基准日（自动使用最近N个有效交易日）
LOOKBACK_WINDOW = 5
# 连续上榜阈值
PERSISTENCE_THRESHOLD = 3  # 5天中>=3天
# 行业集中度阈值
SECTOR_CONCENTRATION_THRESHOLD = 0.30  # 30%
# Top50警戒范围
DANGER_RANK_THRESHOLD = 50


# ── 数据加载 ──────────────────────────────────────
def load_data_for_date(date_str: str) -> dict:
    """加载指定交易日的全量评分数据"""
    result = {}
    # 先查今天
    if os.path.exists(TODAY_CSV):
        with open(TODAY_CSV, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                if row.get("trade_date", "") == date_str and row.get("rank_today_v3", "").strip():
                    code = row["ts_code"]
                    result[code] = {
                        "rank": int(float(row["rank_today_v3"])),
                        "name": row["name"],
                        "score_v3": float(row.get("score_v3", 0)),
                        "theme_tags": row.get("theme_tags", ""),
                    }
        if result:
            return result

    # 再查历史归档
    for archive, trade_date in ARCHIVE_TRADE_DATE_MAP:
        if trade_date == date_str:
            path = os.path.join(DATA_ROOT, archive, f"scores_all_{archive}.csv")
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8-sig") as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        if row.get("trade_date", "") == date_str and row.get("rank_today_v3", "").strip():
                            code = row["ts_code"]
                            result[code] = {
                                "rank": int(float(row["rank_today_v3"])),
                                "name": row["name"],
                                "score_v3": float(row.get("score_v3", 0)),
                                "theme_tags": row.get("theme_tags", ""),
                            }
                return result

    return result


def load_all_historical_data() -> dict:
    """加载所有历史数据"""
    all_data = {}
    for archive, trade_date in ARCHIVE_TRADE_DATE_MAP:
        data = load_data_for_date(trade_date)
        if data:
            all_data[trade_date] = data
    return all_data


def _extract_sector(tag: str) -> str:
    """将theme_tags映射为宽泛行业分类"""
    if not tag:
        return "其他"
    t = tag.lower()
    if "半导体设备" in t or "刻蚀" in t or "薄膜" in t or "涂胶" in t:
        return "半导体设备"
    if "封测" in t or "先进封装" in t:
        return "封测"
    if "光模块" in t or "cpo" in t or "硅光" in t:
        return "光模块/CPO"
    if "ai芯片" in t or "算力" in t or "cpu" in t:
        return "AI芯片/算力"
    if "存储" in t or "内存" in t:
        return "存储"
    if "半导体材料" in t or "cmp" in t or "覆铜板" in t:
        return "半导体材料"
    if "半导体" in t or "晶圆代工" in t or "芯片" in t:
        return "其他半导体"
    if "医药" in t or "创新药" in t:
        return "医药"
    if "测试" in t or "检测" in t or "面板" in t:
        return "检测/面板"
    if "pcb" in t:
        return "PCB"
    if "军工" in t:
        return "军工"
    return tag.split("、")[0] if "、" in tag else (tag[:6] if tag else "其他")


# ── 规则引擎 ──────────────────────────────────────
class Top20HighlightEngine:
    def __init__(self, lookback_window: int = LOOKBACK_WINDOW):
        self.lookback_window = lookback_window
        self.historical = load_all_historical_data()
        self.all_trade_dates = sorted(self.historical.keys())

    def analyze(self, today_str: str) -> dict:
        """
        主分析函数，返回结果字典。
        result = {
            'buy_candidates': [...],    # 今日Top20带标记
            'persistent': [...],        # 连续上榜票
            'first_timers': [...],      # 首进Top20
            'top5_slide': [...],        # Top5→仍在Top20
            'top5_crashed': [...],      # Top5→跌出Top50
            'sector_concentration': {...},  # 行业集中度
            'sector_trend': [...],      # 行业集中度变化趋势
        }
        """
        today_data = load_data_for_date(today_str)
        if not today_data:
            raise ValueError(f"无 {today_str} 的数据")

        result = {}

        # ── 获取近N个有效交易日（含今天） ──
        recent_dates = [d for d in self.all_trade_dates if d <= today_str][-self.lookback_window:]
        if today_str not in recent_dates:
            recent_dates.append(today_str)
        recent_dates.sort()
        prev_dates = [d for d in recent_dates if d < today_str]

        # ── 构建每个股票在近期的排名轨迹 ──
        ticker_info = defaultdict(lambda: {"name": "", "date_ranks": {}})
        for d in recent_dates:
            data = self.historical.get(d, {})
            if d == today_str:
                data = today_data
            for code, info in data.items():
                ticker_info[code]["name"] = info["name"]
                ticker_info[code]["date_ranks"][d] = info["rank"]

        # ── 1. 连续上榜 ──
        persistent = []
        for code, info in ticker_info.items():
            ranks = info["date_ranks"]
            count = sum(1 for d in recent_dates if d in ranks and ranks[d] <= 20)
            if count >= PERSISTENCE_THRESHOLD:
                persistent.append((count, code, info["name"]))
        persistent.sort(key=lambda x: -x[0])
        result["persistent"] = persistent

        # ── 2. 首进Top20 ──
        today_top20 = {code for code, info in today_data.items() if info["rank"] <= 20}
        prev_top20 = set()
        for d in prev_dates:
            data = self.historical.get(d, {})
            for code, info in data.items():
                if info["rank"] <= 20:
                    prev_top20.add(code)
        first_timers = today_top20 - prev_top20
        result["first_timers"] = sorted(
            [(today_data[c]["name"], c, today_data[c]["rank"]) for c in first_timers],
            key=lambda x: x[2],
        )

        # ── 3. Top5回落（仍在Top20内） ──
        top5_slide = []
        for code, info in today_data.items():
            r = info["rank"]
            if r > 20:
                continue
            best_prev_rank = 999
            best_prev_date = ""
            for d in prev_dates:
                if code in self.historical.get(d, {}):
                    pr = self.historical[d][code]["rank"]
                    if pr <= best_prev_rank:
                        best_prev_rank = pr
                        best_prev_date = d
            if best_prev_rank <= 5:
                top5_slide.append((best_prev_rank, best_prev_date, code, info["name"], r))
        top5_slide.sort(key=lambda x: x[4])
        result["top5_slide"] = top5_slide

        # ── 4. Top5暴跌（跌出Top50/消失） ──
        top5_crashed = []
        for d in prev_dates:
            data = self.historical.get(d, {})
            for code, info in data.items():
                if info["rank"] <= 5:
                    curr_info = today_data.get(code)
                    if curr_info is None:
                        top5_crashed.append((info["name"], code, info["rank"], d, "💀 已不在池"))
                    elif curr_info["rank"] > DANGER_RANK_THRESHOLD:
                        top5_crashed.append(
                            (info["name"], code, info["rank"], d, f"📉 #{curr_info['rank']}（跌出Top50）")
                        )
        result["top5_crashed"] = top5_crashed

        # ── 5. 行业集中度 ──
        sector_counts_now = Counter()
        for code in today_top20:
            sector = _extract_sector(today_data[code].get("theme_tags", ""))
            sector_counts_now[sector] += 1
        total_in_top20 = len(today_top20)
        sector_pct_now = {
            s: c / total_in_top20 for s, c in sector_counts_now.most_common()
        }
        result["sector_now"] = sector_pct_now

        # 环比变化（与上一个交易日对比）
        sector_trend = []
        if prev_dates:
            prev_date = prev_dates[-1]
            prev_data = self.historical.get(prev_date, {})
            prev_top20_set = {c for c, i in prev_data.items() if i["rank"] <= 20}
            prev_sector_counts = Counter()
            for c in prev_top20_set:
                sector = _extract_sector(prev_data[c].get("theme_tags", ""))
                prev_sector_counts[sector] += 1
            prev_total = len(prev_top20_set)
            for sector, pct in sector_pct_now.items():
                prev_pct = prev_sector_counts.get(sector, 0) / prev_total if prev_total > 0 else 0
                change = pct - prev_pct
                if change > 0.05:  # 环比上升超过5个百分点 → 高亮
                    sector_trend.append((sector, prev_pct, pct, change, "🔥 集中度上升"))
                elif change < -0.05:
                    sector_trend.append((sector, prev_pct, pct, change, "💨 集中度下降"))
                else:
                    sector_trend.append((sector, prev_pct, pct, change, "—"))
        result["sector_trend"] = sector_trend

        # ── 6. 组合买入候选清单 ──
        buy_candidates = []
        for code, info in sorted(today_data.items(), key=lambda x: x[1]["rank"]):
            if info["rank"] > 20:
                break
            flags = []
            if any(code == pc for _, pc, _ in persistent):
                flags.append("🟢连续上榜")
            if any(code == fc for _, fc, _ in result["first_timers"]):
                flags.append("🔔首进Top20")
            for _, _, pc, _, cr in top5_slide:
                if code == pc:
                    flags.append("📉从Top5回落")
                    break
            buy_candidates.append({
                "rank": info["rank"],
                "code": code,
                "name": info["name"],
                "score_v3": info["score_v3"],
                "theme": info["theme_tags"],
                "flags": flags,
            })
        result["buy_candidates"] = buy_candidates

        return result


# ── 格式化输出 ────────────────────────────────────
def format_report(result: dict, today_str: str) -> str:
    lines = []
    lines.append(f"# V3 Top20 高亮复盘 · {today_str}")
    lines.append("")
    lines.append("> 规则：🟢连续上榜(5日中>=3次) | 🔔首进Top20 | 📉从Top5回落(→仍在Top20)")
    lines.append("> ⚠️从Top5暴跌(→跌出Top50) | 🔥行业集中度上升(环比>5pct)")
    lines.append("")

    # ── 买入候选 ──
    lines.append("## 🎯 今日买入候选清单")
    lines.append("")
    lines.append(f"{'排名':<4} {'名称':<12} {'代码':<12} {'V3评分':<8} {'标记'}")
    lines.append("-" * 60)
    for item in result["buy_candidates"]:
        flag_str = " ".join(item["flags"]) if item["flags"] else "—"
        lines.append(f"{item['rank']:<4} {item['name']:<12} {item['code']:<12} {item['score_v3']:<8.4f} {flag_str}")
    lines.append("")

    # ── 连续上榜 ──
    lines.append("## 🟢 连续上榜（近5日>=3次在Top20）")
    lines.append("")
    if result["persistent"]:
        for cnt, code, name in result["persistent"]:
            lines.append(f"  {name}({code}) — {cnt}/5次")
    else:
        lines.append("  无")
    lines.append("")

    # ── 首进Top20 ──
    lines.append("## 🔔 首进Top20")
    lines.append("")
    if result["first_timers"]:
        for name, code, rank in result["first_timers"]:
            lines.append(f"  {name}({code}) — 排名#{rank}")
    else:
        lines.append("  无")
    lines.append("")

    # ── Top5回落 ──
    lines.append("## 📉 从Top5回落到Top20内")
    lines.append("")
    if result["top5_slide"]:
        for prev_r, prev_d, code, name, now_r in result["top5_slide"]:
            lines.append(f"  {name}({code}): 曾#{prev_r}({prev_d}) → 今日#{now_r}")
    else:
        lines.append("  无")
    lines.append("")

    # ── Top5暴跌 ──
    lines.append("## ⚠️ 从Top5暴跌出Top50")
    lines.append("")
    if result["top5_crashed"]:
        for name, code, prev_r, prev_d, status in result["top5_crashed"]:
            lines.append(f"  {name}({code}): 曾#{prev_r}({prev_d}) → {status}")
    else:
        lines.append("  无")
    lines.append("")

    # ── 行业集中度 ──
    lines.append("## 🔥 行业集中度")
    lines.append("")
    lines.append(f"{'行业':<14} {'占比':<8} {'环比变化':<10}")
    lines.append("-" * 40)
    for sector, prev_pct, pct, change, flag in result["sector_trend"]:
        arrow = f"{change*100:+.1f}pct" if abs(change) >= 0.01 else "持平"
        lines.append(f"  {sector:<14} {pct*100:>5.1f}%   {arrow:<8} {flag}")
    lines.append("")

    return "\n".join(lines)


# ── 主入口 ────────────────────────────────────────
if __name__ == "__main__":
    today = "2026-07-21"
    if len(sys.argv) > 1 and sys.argv[1].startswith("--today="):
        today = sys.argv[1].split("=", 1)[1]

    engine = Top20HighlightEngine()
    result = engine.analyze(today)
    report = format_report(result, today)
    print(report)

    # 写入文件
    output_path = os.path.join(PROJECT_ROOT, "output", f"top20_highlight_{today.replace('-', '')}.md")
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(report)
    print(f"\n报告已写入: {output_path}")
