# -*- coding: utf-8 -*-
"""
Serenity S1-S5 五因子评分（selection-engine v1.3 · 流水线③）

将 scores_all + input_data_with_factors + enrichment_daily 映射到
S1-S5 0-2分量表（选股引擎v1.3 §3）。

输出: SerS_total + 单因子分 + 角色门槛（核心/弹性/观察）

规则文档: SELECTION_ENGINE.md §3
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
SCORES_DIR = ROOT / "output" / "recap"
FACTORS_PATH = ROOT / "data" / "input_data_with_factors.csv"
ENRICH_PATH = ROOT / "data" / "enrichment_daily.csv"
OUTPUT_JSON = ROOT / "output" / "serenity_v13.json"

# ── 供应链位置关键词（复用 serenity_layer.py 的词汇表） ──────
_UPSTREAM_KW = (
    "半导体设备", "L1", "衬底", "材料", "EDA", "芯片IP",
    "测试设备", "光芯片", "隔离器", "耦合设备", "靶材",
    "电子化学品", "CMP", "刻蚀", "薄膜", "清洗", "涂胶",
    "真空设备", "半导体材料", "封装材料", "焊接材料",
)

_BOTTLENECK_KW = (
    "半导体设备", "测试设备", "EDA", "芯片IP", "L1",
    "衬底", "刻蚀", "薄膜", "CMP", "封装材料", "HBM",
    "光芯片", "电芯片", "DSP", "TIA", "Driver", "保偏",
    "MPO", "FA", "钨", "镀膜", "测试座", "探针",
)

_DOWNSTREAM_KW = (
    "光模块", "模组", "数据中心", "AI服务器",
    "消费电子", "医药", "非主线观察",
)

# ── 核心门槛 ──────────────────────────────────────────────────
CORE_THR = 7       # 总分≥7
ELASTIC_THR = 5    # 总分≥5


# ==============================================================
# 数据加载
# ==============================================================

def _load_latest_scores() -> tuple[pd.DataFrame, str]:
    """加载最新 scores_all 截面。"""
    files = sorted(SCORES_DIR.glob("scores_all_*.csv"))
    if not files:
        return pd.DataFrame(), ""
    df = pd.read_csv(str(files[-1]), dtype={"ts_code": str})
    date_str = files[-1].stem.replace("scores_all_", "")[:8]
    return df, date_str


def _load_factors_latest(as_of: pd.Timestamp) -> pd.DataFrame:
    """加载 input_data_with_factors 最新截面。"""
    df = pd.read_csv(FACTORS_PATH, parse_dates=["trade_date"], dtype={"ts_code": str})
    latest = df[df["trade_date"] == as_of].copy()
    return latest


def _load_enrichment_latest(as_of: pd.Timestamp) -> pd.DataFrame:
    """加载 enrichment_daily 最新截面。"""
    if not ENRICH_PATH.exists():
        return pd.DataFrame()
    df = pd.read_csv(ENRICH_PATH, parse_dates=["trade_date"], dtype={"ts_code": str})
    latest = df[df["trade_date"] == as_of].copy()
    return latest


# ==============================================================
# 因子打分
# ==============================================================

def _match_any(text: str, keywords: tuple[str, ...]) -> bool:
    return any(k in text for k in keywords)


# ── S1 需求 ───────────────────────────────────────────────────

def score_S1(
    row: pd.Series,
    top_industries: set[str],
    top_concepts: set[str],
) -> tuple[int, str]:
    """
    S1 需求已确认。
    2分: 有公开 capex/出货/招标可验证
    1分: 行业趋势明确，公司层无硬数据
    0分: 纯题材/概念
    """
    theme = str(row.get("theme_tags", "") or "")
    ret_5d = float(row.get("ret_5d", row.get("ret_10d", 0)) or 0)
    vol_day = float(row.get("vol_day_ratio", 0) or 0)
    net_mf = float(row.get("net_mf_amount", 0) or 0)
    sec_ret_5d = float(row.get("sector_ret_5d", 0) or 0)
    score_pre = float(row.get("score_v3_pre_rebound", 0) or 0)
    bottleneck_bonus = float(row.get("bottleneck_bonus", 0) or 0)

    reasons: list[str] = []

    # 2分信号：价格+量+资金+主题同时验证需求存在
    has_volume_price = (
        (ret_5d > 0.02 and vol_day > 1.15)  # 放量上涨
        or (net_mf > 0 and vol_day > 1.2)     # 量+资金
    )
    has_capex_proxy = (
        _match_any(theme, ("光模块", "CPO", "HBM", "存储", "Ethernet", "800G"))
        and ret_5d > 0.01
        and vol_day > 1.0
    )
    has_bottleneck_demand = (
        bottleneck_bonus > 0
        and ret_5d > 0.01
        and vol_day > 1.0
    )

    if has_volume_price and has_bottleneck_demand:
        reasons.append("瓶颈+量价验证需求")
        return 2, ";".join(reasons)
    if has_capex_proxy:
        reasons.append("赛道出货信号+量价正向")
        return 2, ";".join(reasons)
    if has_volume_price:
        reasons.append("量价验证需求")
        return 2, ";".join(reasons)

    # 1分信号：行业趋势明确
    in_top_sector = _match_any(theme, tuple(top_industries)) or any(
        t.strip() in top_industries for t in theme.split("、")
    )
    has_sector_momentum = sec_ret_5d > 0.01 or score_pre > 0
    if in_top_sector or has_sector_momentum:
        reasons.append("行业趋势明确")
        if in_top_sector:
            reasons.append("主线行业")
        return 1, ";".join(reasons)

    # 0分：无硬数据
    reasons.append("纯题材/无需求验证")
    return 0, ";".join(reasons)


# ── S2 供给 ───────────────────────────────────────────────────

def score_S2(theme_tags: str, bottleneck_bonus: float = 0) -> tuple[int, str]:
    """
    S2 供给够窄。
    2分: 国产玩家≤3，或市占>40%/认证墙
    1分: 玩家4-8，公司前三
    0分: 红海、无壁垒
    """
    text = str(theme_tags) if pd.notna(theme_tags) else ""

    reasons: list[str] = []

    # 2分：瓶颈关键词命中
    if _match_any(text, _BOTTLENECK_KW):
        reasons.append("瓶颈/高壁垒")
        return 2, ";".join(reasons)

    # 1分：上游但非严格瓶颈
    if _match_any(text, _UPSTREAM_KW):
        reasons.append("上游/中等壁垒")
        return 1, ";".join(reasons)

    if bottleneck_bonus > 0:
        reasons.append("bottleneck_bonus正值")
        return 1, ";".join(reasons)

    # 0分：下游/红海
    if _match_any(text, _DOWNSTREAM_KW):
        reasons.append("下游/红海")
        return 0, ";".join(reasons)

    reasons.append("壁垒不明确(默认1分)")
    return 1, ";".join(reasons)


# ── S3 关注度 ─────────────────────────────────────────────────

def score_S3(
    row: pd.Series,
    top_concepts: set[str],
    crowd_threshold: float = 0.90,
) -> tuple[int, str]:
    """
    S3 关注度可控。
    2分: 非一致预期，拥挤度不高
    1分: 有关注但未极端拥挤
    0分: 高度拥挤
    """
    theme = str(row.get("theme_tags", "") or "")
    rank = float(row.get("rank_today_v3", row.get("rank_today", 50)) or 50)
    total_n = 159  # pool size
    rank_pct = rank / total_n  # 0=top, 1=bottom
    vol_day = float(row.get("vol_day_ratio", 0) or 0)
    vol = float(row.get("score_volatility", 0) or 0)
    ret_60d = float(row.get("ret_60d", 0) or 0)

    reasons: list[str] = []

    # 拥挤指标：排名靠前(高关注)+量异常+高波动
    # rank_pct越小表示排名越靠前（rank_today_v3=1是第一名）
    # 注意在这里rank_today_v3是排名数字，1=最好，所以rank_pct越小越好
    is_crowded_rank = rank_pct < 0.30  # 前30%
    is_high_volume = vol_day > 1.3
    is_high_vol = vol > 0.7
    is_top_concept = _match_any(theme, tuple(top_concepts)) or any(
        t.strip() in top_concepts for t in theme.split("、")
    )

    crowded_count = sum([is_crowded_rank, is_high_volume, is_high_vol, is_top_concept])

    if crowded_count >= 3:
        reasons.append(f"拥挤({crowded_count}/4指标)")
        return 0, ";".join(reasons)

    if crowded_count == 2:
        reasons.append(f"中度关注({crowded_count}/4)")
        return 1, ";".join(reasons)

    # 2分：低关注
    reasons.append(f"关注度低({crowded_count}/4)")
    return 2, ";".join(reasons)


# ── S4 价值捕获 ───────────────────────────────────────────────

def score_S4(theme_tags: str, fundamental_score: float = 0) -> tuple[int, str]:
    """
    S4 价值捕获。
    2分: 卡增量BOM/关键制程设备/接口/材料咽喉
    1分: 平台龙头但可替代
    0分: 纯组装/跟风
    """
    text = str(theme_tags) if pd.notna(theme_tags) else ""
    reasons: list[str] = []

    # 咽喉/瓶颈级
    bottleneck_specific = (
        "光芯片", "电芯片", "DSP", "TIA", "Driver",
        "保偏", "MPO", "FA", "钨", "镀膜",
        "测试座", "探针", "HBM", "IP", "EDA",
        "衬底", "刻蚀", "薄膜", "CMP",
    )
    if _match_any(text, bottleneck_specific):
        reasons.append("咽喉/制程临界")
        return 2, ";".join(reasons)

    # 平台龙头
    platform_keywords = (
        "半导体设备", "测试设备", "封装材料",
        "半导体材料", "材料", "电子化学品",
    )
    if _match_any(text, platform_keywords):
        reasons.append("平台龙头")
        return 1, ";".join(reasons)

    if fundamental_score > 60:
        reasons.append(f"基本分{fundamental_score:.0f}>60")
        return 1, ";".join(reasons)

    # 组装/跟风
    if _match_any(text, _DOWNSTREAM_KW):
        reasons.append("组装/跟风")
        return 0, ";".join(reasons)

    reasons.append("位置不明确(默认1分)")
    return 1, ";".join(reasons)


# ── S5 催化剂 ─────────────────────────────────────────────────

def score_S5(row: pd.Series) -> tuple[int, str]:
    """
    S5 催化剂。
    2分: 订单/产能/客户导入有可跟踪节点
    1分: 有预期无明确时间表
    0分: 无催化剂
    """
    reasons: list[str] = []

    # 可用信号
    lu_count = float(row.get("rebound_lu_count", 0) or 0)
    lu_streak = float(row.get("rebound_lu_streak", 0) or 0)
    score_pre = float(row.get("score_v3_pre_rebound", 0) or 0)
    ret_5d = float(row.get("ret_5d", row.get("ret_10d", 0)) or 0)
    vol_day = float(row.get("vol_day_ratio", 0) or 0)
    bottleneck = float(row.get("bottleneck_bonus", 0) or 0)
    net_mf = float(row.get("net_mf_amount", 0) or 0)

    # 2分：可跟踪节点活跃
    if lu_count > 0 and lu_streak > 0:
        reasons.append(f"涨停活跃({int(lu_count)}次/{int(lu_streak)}连)")
        return 2, ";".join(reasons)

    if score_pre > 0.5 and vol_day > 1.15:
        reasons.append(f"预反弹强+放量(score_pre={score_pre:.2f})")
        return 2, ";".join(reasons)

    if ret_5d > 0.03 and vol_day > 1.2:
        reasons.append(f"放量上攻({ret_5d*100:.1f}%量比{vol_day:.2f})")
        return 2, ";".join(reasons)

    if net_mf > 0 and ret_5d > 0.02:
        reasons.append("资金流入+上涨")
        return 2, ";".join(reasons)

    # 1分：有预期无明确时间
    if score_pre > 0:
        reasons.append(f"有预期(score_pre={score_pre:.2f})")
        return 1, ";".join(reasons)

    if bottleneck > 0:
        reasons.append("供应链位置催化")
        return 1, ";".join(reasons)

    ret_10d = float(row.get("ret_10d", row.get("ret_5d", 0)) or 0)
    if ret_10d > 0:
        reasons.append(f"近10日正向({ret_10d*100:.1f}%)")
        return 1, ";".join(reasons)

    reasons.append("无催化剂")
    return 0, ";".join(reasons)


# ==============================================================
# 综合评分
# ==============================================================

def compute_serenity_v13(
    as_of: str | None = None,
) -> dict[str, Any]:
    """
    执行 Serenity v1.3 S1-S5 评分。
    
    返回包含每只股票 S1-S5 单分 + 总分 + 角色门槛的数据结构。
    """
    # ── 加载数据 ──
    scores_df, _ = _load_latest_scores()
    if scores_df.empty:
        return {"error": "无 scores_all 数据", "stocks": []}

    # 从实际数据推断 as_of 日期（文件名是创建时间，不可靠）
    actual_dates = scores_df["trade_date"].dropna().unique()
    if len(actual_dates) > 0:
        as_of_dt = pd.to_datetime(str(actual_dates[-1]))
    elif as_of is not None:
        as_of_dt = pd.to_datetime(as_of)
    else:
        as_of_dt = pd.Timestamp.now().normalize()

    factors_df = _load_factors_latest(as_of_dt)
    enrich_df = _load_enrichment_latest(as_of_dt)

    # ── 推断主线主题（复用 position_layer 部分逻辑） ──
    top_industries: set[str] = set()
    top_concepts: set[str] = set()
    # 从 theme_tags 的频率推断
    all_themes: list[str] = []
    for t in scores_df["theme_tags"].dropna().astype(str):
        all_themes.extend(x.strip() for x in t.split("、") if x.strip())
    theme_freq = pd.Series(all_themes).value_counts()
    top_industries = set(theme_freq.head(10).index.tolist())
    # 涨停概念Top10
    limit_up_themes: list[str] = []
    for _, r in scores_df.iterrows():
        r1 = float(r.get("ret_1d", 0) or 0)
        t = str(r.get("theme_tags", "") or "")
        if r1 >= 0.095:
            limit_up_themes.extend(x.strip() for x in t.split("、") if x.strip())
    if limit_up_themes:
        lu_freq = pd.Series(limit_up_themes).value_counts()
        top_concepts = set(lu_freq.head(10).index.tolist())

    # ── 合并因子 ──
    merged = scores_df.copy()
    if not factors_df.empty:
        factor_cols = [
            c for c in (
                "ret_5d", "ret_10d", "ret_20d", "ret_60d",
                "obv_slope_5d",
                "net_mf_amount", "buy_lg_amount", "sell_lg_amount",
                "hk_ratio", "hk_ratio_chg",
                "vol_ratio_5_20", "ma5", "ma20",
            ) if c in factors_df.columns
        ]
        merged = merged.merge(
            factors_df[["ts_code"] + factor_cols],
            on="ts_code", how="left",
        )
    if not enrich_df.empty:
        ecols = [c for c in enrich_df.columns if c not in merged.columns
                 and c not in ("trade_date", "ts_code")]
        merged = merged.merge(
            enrich_df[["ts_code"] + [c for c in ecols if c in enrich_df.columns]],
            on="ts_code", how="left",
        )

    # ── 逐票打分 ──
    stocks = []
    for _, row in merged.iterrows():
        code = row["ts_code"]
        name = row.get("name", "")
        theme = str(row.get("theme_tags", "") or "")
        bottleneck = float(row.get("bottleneck_bonus", 0) or 0)

        s1, s1_reason = score_S1(row, top_industries, top_concepts)
        s2, s2_reason = score_S2(theme, bottleneck)
        s3, s3_reason = score_S3(row, top_concepts)
        s4, s4_reason = score_S4(theme, float(row.get("fundamental_score_v3", 0) or 0))
        s5, s5_reason = score_S5(row)

        total = s1 + s2 + s3 + s4 + s5

        # 角色判定
        key_factors = (s1 >= 1) and (s2 >= 1) and (s4 >= 1)
        if total >= CORE_THR and key_factors:
            role = "核心"
        elif total >= ELASTIC_THR:
            role = "弹性"
        else:
            role = "观察"

        stocks.append({
            "code": code,
            "name": name,
            "S1": s1, "S1_reason": s1_reason,
            "S2": s2, "S2_reason": s2_reason,
            "S3": s3, "S3_reason": s3_reason,
            "S4": s4, "S4_reason": s4_reason,
            "S5": s5, "S5_reason": s5_reason,
            "SerS": total,
            "role": role,
            "key_factors_pass": key_factors,
        })

    return {
        "as_of": as_of_dt.strftime("%Y-%m-%d"),
        "n_stocks": len(stocks),
        "top_industries": list(top_industries),
        "top_concepts": list(top_concepts),
        "stocks": stocks,
    }


def save_serenity(data: dict[str, Any]) -> Path:
    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    # Make serializable
    clean = {
        "as_of": data["as_of"],
        "n_stocks": data["n_stocks"],
        "top_industries": data["top_industries"],
        "top_concepts": data["top_concepts"],
        "stocks": data["stocks"],
    }
    OUTPUT_JSON.write_text(
        json.dumps(clean, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return OUTPUT_JSON


def format_serenity_summary(data: dict[str, Any]) -> str:
    stocks = data.get("stocks", [])
    if not stocks:
        return "无数据"

    role_counts: dict[str, int] = {}
    for s in stocks:
        role_counts[s["role"]] = role_counts.get(s["role"], 0) + 1

    lines = [
        f"### 🧬 Serenity S1-S5 评分 · {data['as_of']}",
        "",
        f"**全池 {data['n_stocks']} 只** ｜ "
        f"核心 {role_counts.get('核心', 0)} ｜ "
        f"弹性 {role_counts.get('弹性', 0)} ｜ "
        f"观察 {role_counts.get('观察', 0)}",
        "",
        f"主线行业 Top10: {', '.join(data['top_industries'][:8])}",
        f"涨停概念 Top10: {', '.join(data['top_concepts'][:8])}",
        "",
    ]

    # 按 SerS 降序排列，只展示核心及以上
    core = [s for s in stocks if s["role"] in ("核心", "弹性")]
    core.sort(key=lambda x: x["SerS"], reverse=True)

    if core:
        lines.append("**核心/弹性候选（按 SerS 降序）：**")
        lines.append("")
        lines.append("| 排名 | 代码 | 名称 | SerS | S1 | S2 | S3 | S4 | S5 | 角色 | key |")
        lines.append("|------|------|------|------|----|----|----|----|----|------|-----|")
        for i, s in enumerate(core, 1):
            key_ok = "✅" if s["key_factors_pass"] else "❌"
            lines.append(
                f"| {i} | {s['code']} | {s['name']} | **{s['SerS']}** | "
                f"{s['S1']} | {s['S2']} | {s['S3']} | {s['S4']} | {s['S5']} | "
                f"{s['role']} | {key_ok} |"
            )
        lines.append("")

        # 明细
        lines.append("**原因明细（Top 15）：**")
        lines.append("")
        for s in core[:15]:
            lines.append(f"- **{s['name']}({s['code']})** SerS={s['SerS']} {s['role']}")
            lines.append(f"  S1={s['S1']}({s['S1_reason']}) S2={s['S2']}({s['S2_reason']})")
            lines.append(f"  S3={s['S3']}({s['S3_reason']}) S4={s['S4']}({s['S4_reason']})")
            lines.append(f"  S5={s['S5']}({s['S5_reason']})")
            lines.append("")

    return "\n".join(lines)


if __name__ == "__main__":
    data = compute_serenity_v13()
    print(format_serenity_summary(data))
    save_serenity(data)
