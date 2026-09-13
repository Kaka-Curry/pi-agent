# -*- coding: utf-8 -*-
"""
主线引擎 (Mainline Engine) —— 4个可落地的改进方案

  1. mainline — 主线共振识别：同板块强势股聚集(≥3) + 资金净流入 → 主升浪确认
                解决: "评分排前列时肉已吃完" → 主升浪板块提前标记，放松超涨过滤(不碰→可小仓)
  2. breakout — 突破建仓计划：主线内龙头 "突破新高买1/3 + 缩量回踩5日线加1/3" 两段式
                解决: "不敢追高" → 用1/3试探仓参与，不一把梭
  3. tier     — 组合分层：弹性主线仓(目标30%) vs 稳定底仓(目标70%)
                解决: "持仓全涨但幅度不高" → 组合结构问题，允许高弹性配置
  4. pullback — 回调介入池：回撤≥20% + 缩量企稳 → 介入观察
                解决: "创新药已涨完不敢进" → 提前埋伏回调板块，等企稳信号

数据源:
  data/input_data_with_factors.csv   长表(2022-01~今)，含全部因子(ret/vol/net_mf/ma...)
  universe.py                        theme_tags_for / CANDIDATE_TS_CODES / STOCK_NAME_MAP
  l2_sector_rotation.py              SECTOR_RULES(14子板块) / _classify_sector
  data/dual_account_holdings.json    双账户持仓

用法:
  python mainline_engine.py mainline [--top N]      # 主线共振识别
  python mainline_engine.py breakout                # 突破建仓计划
  python mainline_engine.py tier                    # 组合分层
  python mainline_engine.py pullback [--sector 创新药] # 回调介入池
  python mainline_engine.py all                     # 全部
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from universe import CANDIDATE_TS_CODES, STOCK_NAME_MAP, theme_tags_for
from l2_sector_rotation import SECTOR_RULES, _classify_sector

INPUT_PATH = ROOT / "data" / "input_data_with_factors.csv"
HOLDINGS_PATH = ROOT / "data" / "dual_account_holdings.json"

# ── 参数 ─────────────────────────────────────────────────────
STRONG_5D = 0.08      # 强势股: 5日涨幅≥8%
STRONG_20D = 0.25     # 或 20日涨幅≥25%
MAINLINE_MIN = 3      # 同板块强势股≥3只
PULLBACK_THRESHOLD = -0.20   # 回调介入池: 距60日高点回撤≥20%
BREAKOUT_PROXIMITY = -0.05   # 距120日高点5%内=逼近突破

# 弹性仓标签（高弹性主线）—— 命中即归"弹性仓"
# 注: net_mf_amount字段量级失真(实为几十元~几万元)，不可用于资金判定 → 主线"资金"用板块量能(vol_ratio_5_20)替代
ELASTIC_TAGS = [
    "光模块一线", "CPO核心", "光引擎", "光芯片", "激光器",
    "光器件", "光纤", "光模块",
    "存储", "模组", "主控", "DRAM", "NOR", "MCU",
    "算力PCB", "PCB钻针", "GPU", "AI芯片", "算力",
    "创新药", "减肥药", "GLP-1",
]

# ── 数据装载 ─────────────────────────────────────────────────

def _load_latest_snapshot() -> pd.DataFrame:
    """读取最新交易日截面（含全部因子）。"""
    df = pd.read_csv(INPUT_PATH)
    latest = df["trade_date"].max()
    snap = df[df["trade_date"] == latest].copy()
    snap["name"] = snap["ts_code"].map(STOCK_NAME_MAP).fillna(snap["ts_code"])
    snap["sector"] = snap["ts_code"].map(
        lambda c: _classify_sector(c, theme_tags_for(c))
    )
    return snap, latest


def _sector_agg(snap: pd.DataFrame) -> pd.DataFrame:
    """按板块聚合强度指标（资金用板块量能替代: net_mf_amount字段量级失真）。"""
    rows = []
    for sector, g in snap.groupby("sector"):
        if len(g) < 2:
            continue
        strong = g[(g["ret_5d"] >= STRONG_5D) | (g["ret_20d"] >= STRONG_20D)]
        rows.append({
            "sector": sector,
            "member_count": len(g),
            "n_strong": len(strong),
            "strong_names": "、".join(strong["name"].tolist()),
            "avg_vol_ratio": g["vol_ratio_5_20"].mean(),
            "avg_ret_5d": g["ret_5d"].mean(),
            "avg_ret_20d": g["ret_20d"].mean(),
        })
    return pd.DataFrame(rows)


def _is_elastic(tags: list[str]) -> bool:
    return any(t in ELASTIC_TAGS for t in tags)


# ── 方案1: 主线共振识别 ───────────────────────────────────────

def mainline(top: int = 12) -> str:
    snap, date = _load_latest_snapshot()
    agg = _sector_agg(snap)

    def status(r):
        if r["n_strong"] >= MAINLINE_MIN and r["avg_vol_ratio"] > 1.0 and r["avg_ret_5d"] > 0:
            return "CONFIRMED"
        if r["n_strong"] >= MAINLINE_MIN:
            return "CANDIDATE"
        return ""

    agg["status"] = agg.apply(status, axis=1)
    mains = agg[(agg["status"] != "") & (agg["sector"] != "其他")].sort_values(
        ["status", "n_strong"], ascending=[True, False]
    )
    lines = [f"主线共振识别 · {date}（强势=5日≥8%或20日≥25%，同板块≥{MAINLINE_MIN}只，排除杂项'其他'）",
             "=" * 78]
    if mains.empty:
        lines.append("当前无主线共振板块。")
    else:
        lines.append(f"{'板块':<12s}{'状态':<11s}{'强势/成员':>8s}{'量能':>7s}{'5日':>8s}{'20日':>8s}  强势股")
        lines.append("-" * 78)
        for _, r in mains.head(top).iterrows():
            st = "🔴主升浪" if r["status"] == "CONFIRMED" else "🟡候选"
            lines.append(
                f"{r['sector']:<12s}{st:<10s}{r['n_strong']:>3d}/{r['member_count']:<3d}"
                f"{r['avg_vol_ratio']:>7.2f}{r['avg_ret_5d']:>+7.1%}{r['avg_ret_20d']:>+7.1%}  {r['strong_names'][:34]}"
            )
        confirmed = mains[mains["status"] == "CONFIRMED"]["sector"].tolist()
        if confirmed:
            lines.append("")
            lines.append(f"✓ 已确认主线: {', '.join(confirmed)} → 对板块内标的放松超涨过滤，允许1/3小仓分批")
        lines.append("注: 确认=强股≥3+板块量能>1(放量)+5日为正；候选=仅强股≥3，观察量能是否跟上")
    return "\n".join(lines)


# ── 方案2: 突破建仓计划 ───────────────────────────────────────

def breakout() -> str:
    df = pd.read_csv(INPUT_PATH)
    latest = df["trade_date"].max()
    snap = df[df["trade_date"] == latest].copy()
    snap["name"] = snap["ts_code"].map(STOCK_NAME_MAP).fillna(snap["ts_code"])
    snap["sector"] = snap["ts_code"].map(
        lambda c: _classify_sector(c, theme_tags_for(c))
    )

    # 主线板块（同板块强势股≥3，排除"其他"）
    strong = snap[(snap["ret_5d"] >= STRONG_5D) | (snap["ret_20d"] >= STRONG_20D)]
    mains = (
        strong[strong["sector"] != "其他"].groupby("sector").size()
        .loc[lambda s: s >= MAINLINE_MIN].index.tolist()
    )
    if not mains:
        return "当前无主线板块，突破建仓计划暂停。先跑 mainline 识别主线。"

    # 每只股票近120日最高价（用于判断是否突破新高）
    hist = df.groupby("ts_code").tail(120).groupby("ts_code")["high"].max().rename("high_120d")
    snap = snap.merge(hist, left_on="ts_code", right_index=True, how="left")
    snap["dist_high"] = snap["close"] / snap["high_120d"] - 1.0

    pool = snap[snap["sector"].isin(mains)].copy()
    hot = pool[pool["dist_high"] >= BREAKOUT_PROXIMITY].sort_values(
        "dist_high", ascending=False
    )
    waiting = pool[pool["dist_high"] < BREAKOUT_PROXIMITY]

    lines = [f"突破建仓计划 · {latest}（主线板块: {', '.join(mains)}；两段式=1/3突破+1/3回踩）",
             "=" * 84]
    if hot.empty:
        lines.append("主线内暂无标的贴近/突破120日新高——等板块回调或放量突破，不预埋。")
    else:
        lines.append(f"{'名称':<8s}{'板块':<11s}{'现价':>8s}{'距120日高':>9s}{'量比5/20':>9s}{'状态':>6s}  计划")
        lines.append("-" * 84)
        for _, r in hot.iterrows():
            d = r["dist_high"]
            vr = r["vol_ratio_5_20"]
            if d >= 0:
                state, plan = "已突破", "买1/3突破仓；回踩5日线不破加1/3"
            else:
                state, plan = "逼近", "等放量突破新高再动，不预埋"
            if d >= 0 and vr < 1:
                plan = "已突破但缩量，先观察不放量不加仓"
            lines.append(
                f"{r['name']:<8s}{r['sector']:<11s}{r['close']:>8.1f}{d:>+8.1%}{vr:>9.2f}{state:>6s}  {plan}"
            )
    if len(waiting):
        lines.append(f"\n另有 {len(waiting)} 只主线成员距120日高>5%（未到高点，等回踩，不列出）。")
    lines.append("")
    lines.append("逻辑位: 跌破ma20且逻辑证伪才清仓；单只浮亏-10%为硬风控，非短线止损。")
    return "\n".join(lines)


# ── 方案3: 组合分层 ───────────────────────────────────────────

def tier() -> str:
    if not HOLDINGS_PATH.exists():
        return f"持仓文件不存在: {HOLDINGS_PATH}"
    data = json.loads(HOLDINGS_PATH.read_text(encoding="utf-8"))

    rows = []
    for account in ("aggressive", "stable"):
        acc = data.get(account, {})
        for h in acc.get("holdings", []):
            tags = theme_tags_for(h["ts_code"])
            role = "弹性" if _is_elastic(tags) else "稳定"
            rows.append({
                "account": "进取" if account == "aggressive" else "稳健",
                "name": h["name"],
                "shares": h["shares"],
                "cost": h["cost_price"],
                "last": h.get("last_price", 0),
                "mv": h.get("market_value", h["shares"] * h.get("last_price", 0)),
                "role": role,
                "tags": "、".join(tags[:3]),
            })
    pos = pd.DataFrame(rows)
    total_mv = pos["mv"].sum()
    if total_mv <= 0:
        return "持仓市值为0，无法分层。"

    elastic_mv = pos[pos["role"] == "弹性"]["mv"].sum()
    elastic_pct = elastic_mv / total_mv
    target = 0.30
    diff = elastic_pct - target

    lines = [f"组合分层 · 弹性目标{target:.0%}/稳定{1-target:.0%}", "=" * 76]
    lines.append(f"{'账户':<5s}{'名称':<8s}{'市值':>10s}{'占比':>7s}{'层':>4s}  标签")
    lines.append("-" * 76)
    for _, r in pos.sort_values("mv", ascending=False).iterrows():
        lines.append(
            f"{r['account']:<5s}{r['name']:<8s}{r['mv']:>10.0f}{r['mv']/total_mv:>6.1%}"
            f"{r['role']:>4s}  {r['tags']}"
        )
    lines.append("-" * 76)
    lines.append(f"弹性仓占比 {elastic_pct:.1%}（目标{target:.0%}）→ 偏离 {diff:+.1%}")
    if diff > 0.10:
        lines.append("⚠️ 弹性超配，控制追高；新钱优先补稳定底仓")
    elif diff < -0.10:
        lines.append("💡 弹性低配，当前组合偏慢牛——主线确认时可增配高弹性标的(小仓)")
    else:
        lines.append("✅ 比例在合理区间")
    if "asof" in data:
        lines.append(f"注: 持仓快照 {data.get('asof')}，last_price为当日盘中价。")
    return "\n".join(lines)


# ── 方案4: 回调介入池 ─────────────────────────────────────────

def pullback(sector_kw: str = "创新药", min_drop: float = PULLBACK_THRESHOLD) -> str:
    df = pd.read_csv(INPUT_PATH)
    latest = df["trade_date"].max()
    snap = df[df["trade_date"] == latest].copy()
    snap["name"] = snap["ts_code"].map(STOCK_NAME_MAP).fillna(snap["ts_code"])
    snap["tags"] = snap["ts_code"].map(theme_tags_for)

    # 板块过滤: 关键词命中标签 或 命中SECTOR_RULES中的板块名
    mask = snap["tags"].apply(lambda ts: any(sector_kw in t for t in ts))
    pool = snap[mask].copy()
    if pool.empty:
        return f"池内无「{sector_kw}」板块标的（最新截面 {latest}）。换关键词再试。"

    # 近60日最高点 → 回撤
    hist = df.groupby("ts_code").tail(60).groupby("ts_code")["high"].max().rename("high_60d")
    pool = pool.merge(hist, left_on="ts_code", right_index=True, how="left")
    pool["drawdown"] = pool["close"] / pool["high_60d"] - 1.0

    cand = pool[pool["drawdown"] <= min_drop].copy()
    cand["calm"] = (cand["vol_ratio_5_20"] < 1.2) & (cand["ret_5d"] > 0)

    lines = [f"回调介入池 · {latest} · 板块[{sector_kw}] · 阈值回撤≤{min_drop:.0%}", "=" * 80]
    if cand.empty:
        lines.append(f"无标的回撤超过{min_drop:.0%}。当前板块或仍在高位，等回调不追。")
        lines.append("-" * 80)
        for _, r in pool.sort_values("drawdown").head(8).iterrows():
            lines.append(
                f"{r['name']:<8s} 现价{r['close']:>8.1f} 回撤{r['drawdown']:>+7.1%}"
                f" 量比{r['vol_ratio_5_20']:>5.2f} 5日{r['ret_5d']:>+6.1%}"
            )
        return "\n".join(lines)

    lines.append(f"{'名称':<8s}{'现价':>8s}{'距60日高':>9s}{'量比':>6s}{'5日':>7s}{'企稳':>4s}  触发条件")
    lines.append("-" * 80)
    for _, r in cand.sort_values("drawdown").iterrows():
        depth = "深" if r["drawdown"] <= -0.35 else ("中" if r["drawdown"] <= -0.25 else "浅")
        calm = "✓" if r["calm"] else "✗"
        trigger = "缩量企稳(量比<1.2且5日转正)分批进1/3" if r["calm"] else "等缩量企稳(量比<1.2且5日转正)再进"
        lines.append(
            f"{r['name']:<8s}{r['close']:>8.1f}{r['drawdown']:>+8.1%}"
            f"{r['vol_ratio_5_20']:>6.2f}{r['ret_5d']:>+6.1%}{calm:>4s}  [{depth}]{trigger}"
        )
    lines.append("")
    lines.append("纪律: 回调介入池是『等』不是『买』——缩量企稳信号+板块量能转强才分批；逻辑破坏则放弃。")
    return "\n".join(lines)


# ── CLI ───────────────────────────────────────────────────────

def main() -> None:
    ap = argparse.ArgumentParser(description="主线引擎: 4个可落地改进方案")
    ap.add_argument("cmd", nargs="?", default="all",
                    choices=["mainline", "breakout", "tier", "pullback", "all"])
    ap.add_argument("--sector", default="创新药", help="回调介入池的板块关键词")
    ap.add_argument("--top", type=int, default=6, help="主线识别输出数量")
    args = ap.parse_args()

    if args.cmd in ("mainline", "all"):
        print(mainline(args.top))
        print()
    if args.cmd in ("breakout", "all"):
        print(breakout())
        print()
    if args.cmd in ("tier", "all"):
        print(tier())
        print()
    if args.cmd in ("pullback", "all"):
        print(pullback(args.sector))


if __name__ == "__main__":
    main()
