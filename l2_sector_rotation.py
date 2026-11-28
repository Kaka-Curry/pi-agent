# -*- coding: utf-8 -*-
"""
L2 板块轮动层 (Sector Rotation Layer)

三层架构的中间层：在L1大盘择时之后、L3个股打分之前，判断板块轮动方向。

设计思路：
  基于候选池自身的价格/资金流数据，计算每个板块集群的4个指标：
    1. 动量 — 5日/20日板块均涨幅
    2. 资金 — 板块净流入资金（sum net_mf_amount）
    3. 宽度 — 板块内上涨家数占比
    4. 换手 — 板块平均成交额变化率

  合成0-100板块温度分，映射为4档：
    HOT  (>=70) — 强势板块，可超配
    WARM (50-70) — 正常板块，标配
    COOL (30-50) — 弱势板块，低配
    COLD (<30) — 最弱板块，回避

  输出sector_factor乘数：
    HOT  → 1.15  (加分15%)
    WARM → 1.00  (不变)
    COOL → 0.85  (减分15%)
    COLD → 0.70  (减分30%)

用法：
  from l2_sector_rotation import assess_sector_rotation
  snap = assess_sector_rotation()
  for s in snap.sectors:
      print(f"{s.name}: {s.label} ({s.score:.1f}) factor={s.factor}")
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent

INPUT_PATH = ROOT / "data" / "input_data.csv"
ENRICHMENT_PATH = ROOT / "data" / "enrichment_daily.csv"
OUTPUT_JSON = ROOT / "output" / "l2_sector_rotation.json"
OUTPUT_HTML = ROOT / "output" / "l2_sector_rotation_{date}.html"

# ── 板块分类规则（细化版 v2）──────────────────────────────────
# 从原来的7大板块拆分为14个细分子板块
# 按优先级匹配（先匹配先归类），越具体的规则越靠前

SECTOR_RULES: list[tuple[str, list[str]]] = [
    # ── CPO细分为5个子板块 ──
    ("CPO光模块", ["光模块", "CPO核心", "光引擎"]),
    ("CPO设备", ["耦合设备", "CPO设备", "贴片封装", "排巴检测", "CPO链", "激光设备"]),
    ("CPO器件", ["光器件", "光芯片", "FAU", "隔离器", "L3光学", "光学元件", "光学膜", "旋片", "光纤"]),
    ("CPO测试", ["测试设备", "示波器", "硅光测试", "光电测试"]),
    ("CPO材料", ["L1衬底", "InP", "靶材", "化合物半导体"]),

    # ── 半导体细分为3个子板块 ──
    ("半导体设备", ["半导体设备", "刻蚀", "EDA"]),
    ("半导体材料", ["半导体材料"]),
    ("半导体设计", ["射频芯片", "GPU", "AI芯片", "SoC", "芯片测试"]),

    # ── 存储独立 ──
    ("存储", ["存储", "DRAM", "MCU", "模组", "主控", "存储控制", "内存接口"]),

    # ── 创新药细分为3个子板块 ──
    ("CXO", ["CRO"]),
    ("创新药", ["创新药", "减肥药", "GLP-1", "医药"]),
    ("医疗器械", ["医疗器械"]),

    # ── 算力细分为2个子板块 ──
    ("算力PCB", ["算力PCB", "PCB材料", "铜箔", "PCB钻针", "覆铜板", "连接器", "FPC"]),
    ("算力基建", ["数据中心", "服务器", "液冷", "AI服务器", "算力"]),

    # ── 其他板块 ──
    ("新能源", ["光伏", "锂电", "新能源", "储能"]),
    ("消费电子", ["消费电子", "面板", "苹果链"]),
]

# 板块温度阈值
HOT_THRESHOLD = 70.0
WARM_THRESHOLD = 50.0
COOL_THRESHOLD = 30.0

# 板块因子乘数
FACTOR_HOT = 1.15
FACTOR_WARM = 1.00
FACTOR_COOL = 0.85
FACTOR_COLD = 0.70

# 动量权重
MOMENTUM_WEIGHT = 0.35
FLOW_WEIGHT = 0.25
BREADTH_WEIGHT = 0.25
TURNOVER_WEIGHT = 0.15


@dataclass
class SectorInfo:
    """单个板块的轮动信息"""
    name: str = ""
    member_count: int = 0
    score: float = 50.0          # 0-100 板块温度
    label: str = "WARM"          # HOT / WARM / COOL / COLD
    factor: float = 1.00         # 板块因子乘数

    # 指标详情
    ret_1d: float = 0.0          # 当日均涨幅
    ret_5d: float = 0.0         # 5日均涨幅
    ret_20d: float = 0.0         # 20日均涨幅
    momentum_score: float = 50.0
    net_flow_yi: float = 0.0     # 净流入(亿)
    flow_score: float = 50.0
    up_ratio: float = 0.0        # 上涨家数占比
    breadth_score: float = 50.0
    turnover_change: float = 0.0 # 成交额变化率
    turnover_score: float = 50.0

    # 成员代码
    members: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return d


@dataclass
class SectorRotationSnapshot:
    """L2板块轮动快照"""
    trade_date: str = ""
    sectors: list[SectorInfo] = field(default_factory=list)
    hot_sectors: list[str] = field(default_factory=list)
    cold_sectors: list[str] = field(default_factory=list)
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ── 板块分类 ──────────────────────────────────────────────────

def _classify_sector(ts_code: str, tags: list[str]) -> str:
    """根据主题标签将股票归入板块。"""
    tag_str = "、".join(tags)
    for sector_name, keywords in SECTOR_RULES:
        if any(kw in tag_str for kw in keywords):
            return sector_name
    return "其他"


_SECTOR_RET_SRC = {"sector_ret_5d": "ret_5d", "sector_ret_20d": "ret_20d"}


def attach_sector_momentum(df: pd.DataFrame) -> pd.DataFrame:
    """同日同 L2 板块的个股 ret_5d / ret_20d 均值，写入 sector_ret_*。无前视。

    单成员板块记 0。调用：script_0a_calculate_factors（写入 data/input_data_with_factors.csv）、
    feedback.ml_rank_model.fill_sector_momentum。用户：把板块动量写进生产因子表。
    """
    if df.empty or "ts_code" not in df.columns:
        return df
    out = df.copy()
    need = [col for col, src in _SECTOR_RET_SRC.items() if src in out.columns]
    if not need:
        return out
    from universe import theme_tags_for

    uniq = out["ts_code"].astype(str).unique()
    mapping = {tc: _classify_sector(tc, theme_tags_for(tc)) for tc in uniq}
    out["_l2_sector"] = out["ts_code"].astype(str).map(mapping)
    keys = ["trade_date", "_l2_sector"] if "trade_date" in out.columns else ["_l2_sector"]
    for col in need:
        src = _SECTOR_RET_SRC[col]
        mean = out.groupby(keys)[src].transform("mean")
        cnt = out.groupby(keys)["ts_code"].transform("nunique")
        out[col] = pd.to_numeric(mean, errors="coerce").where(cnt >= 2, 0.0)
    return out.drop(columns=["_l2_sector"])


def _build_sector_map() -> dict[str, str]:
    """构建 ts_code → sector 映射。

    2026-09-03 修正：原 `except ImportError: return {}` 静默返回空映射。
    板块轮动是本框架**唯一实证的 edge 来源之一**（主线 beta t=+2.68），
    空映射会让所有板块归类失败却照常输出，形似有效实则瞎掉。
    改为显式告警，让"映射未构建"与"该股确实无板块"可区分。
    """
    try:
        from universe import CANDIDATE_TS_CODES, theme_tags_for
    except ImportError as exc:
        print(
            f"[L2] ⚠️ 板块映射构建失败（ImportError: {exc}）→ 板块轮动**无映射可用**，"
            f"本轮板块信号不可信"
        )
        return {}
    mapping = {}
    for code in CANDIDATE_TS_CODES:
        tags = theme_tags_for(code)
        mapping[code] = _classify_sector(code, tags)
    if not mapping:
        print("[L2] ⚠️ 板块映射为空（CANDIDATE_TS_CODES 无有效条目）→ 板块轮动不可信")
    return mapping


# ── 数据加载 ──────────────────────────────────────────────────

def _load_pool_data(as_of: pd.Timestamp | None = None) -> pd.DataFrame:
    """加载候选池价格数据，合并资金流。"""
    if not INPUT_PATH.exists():
        return pd.DataFrame()

    df = pd.read_csv(INPUT_PATH, parse_dates=["trade_date"])
    df["ts_code"] = df["ts_code"].astype(str)

    # 合并资金流数据
    if ENRICHMENT_PATH.exists():
        enr = pd.read_csv(ENRICHMENT_PATH, parse_dates=["trade_date"])
        enr["ts_code"] = enr["ts_code"].astype(str)
        merge_cols = ["trade_date", "ts_code", "net_mf_amount"]
        if "net_mf_amount" in enr.columns:
            df = df.merge(enr[merge_cols], on=["trade_date", "ts_code"], how="left")

    if as_of is not None:
        df = df[df["trade_date"] <= as_of]

    # 添加板块标签
    sector_map = _build_sector_map()
    if sector_map:
        df["sector"] = df["ts_code"].map(sector_map).fillna("其他")
    else:
        df["sector"] = "其他"

    # 计算涨跌幅
    df = df.sort_values(["ts_code", "trade_date"])
    df["ret_1d"] = df.groupby("ts_code")["close"].pct_change()

    return df


# ── 指标计算 ──────────────────────────────────────────────────

def _calc_sector_momentum(df: pd.DataFrame, as_of: pd.Timestamp) -> pd.DataFrame:
    """计算各板块的动量指标。"""
    # 取最近20+5天的数据
    lookback = as_of - pd.Timedelta(days=40)
    recent = df[df["trade_date"] >= lookback].copy()

    results = []
    for sector, group in recent.groupby("sector"):
        # 当日截面
        today = group[group["trade_date"] == as_of]
        if today.empty:
            # 找最近的一天
            latest_date = group["trade_date"].max()
            today = group[group["trade_date"] == latest_date]

        if today.empty:
            continue

        # 1日涨幅
        ret_1d = today["ret_1d"].mean()

        # 5日涨幅：取5天前的close和今天的close
        dates_sorted = sorted(group["trade_date"].unique())
        if len(dates_sorted) >= 6:
            date_5d = dates_sorted[-6]  # 5个交易日前
            date_today = dates_sorted[-1]
            start_prices = group[group["trade_date"] == date_5d].set_index("ts_code")["close"]
            end_prices = group[group["trade_date"] == date_today].set_index("ts_code")["close"]
            common = start_prices.index.intersection(end_prices.index)
            if len(common) > 0:
                rets_5d = (end_prices.loc[common] / start_prices.loc[common] - 1)
                ret_5d = rets_5d.mean()
            else:
                ret_5d = 0.0
        else:
            ret_5d = 0.0

        # 20日涨幅
        if len(dates_sorted) >= 21:
            date_20d = dates_sorted[-21]
            start_prices = group[group["trade_date"] == date_20d].set_index("ts_code")["close"]
            end_prices = group[group["trade_date"] == dates_sorted[-1]].set_index("ts_code")["close"]
            common = start_prices.index.intersection(end_prices.index)
            if len(common) > 0:
                rets_20d = (end_prices.loc[common] / start_prices.loc[common] - 1)
                ret_20d = rets_20d.mean()
            else:
                ret_20d = 0.0
        else:
            ret_20d = 0.0

        # 宽度：当日上涨家数占比
        up_ratio = float((today["ret_1d"] > 0).mean()) if len(today) > 0 else 0.5

        # 资金净流入
        if "net_mf_amount" in today.columns:
            # 取最近5天的累计净流入
            last_5d = group[group["trade_date"] >= dates_sorted[-6]] if len(dates_sorted) >= 6 else group
            net_flow = last_5d["net_mf_amount"].sum() / 1e8  # 转为亿
        else:
            net_flow = 0.0

        # 换手变化率：最近5日均量 vs 前5日均量
        if "amount" in group.columns and len(dates_sorted) >= 10:
            recent_amt = group[group["trade_date"] >= dates_sorted[-6]]["amount"].mean()
            prev_amt = group[(group["trade_date"] >= dates_sorted[-11]) & (group["trade_date"] < dates_sorted[-6])]["amount"].mean()
            if prev_amt and prev_amt > 0:
                turnover_change = (recent_amt / prev_amt - 1)
            else:
                turnover_change = 0.0
        else:
            turnover_change = 0.0

        results.append({
            "sector": sector,
            "member_count": len(today),
            "ret_1d": ret_1d,
            "ret_5d": ret_5d,
            "ret_20d": ret_20d,
            "up_ratio": up_ratio,
            "net_flow_yi": net_flow,
            "turnover_change": turnover_change,
            "members": today["ts_code"].tolist(),
        })

    return pd.DataFrame(results)


def _score_sectors(sector_df: pd.DataFrame) -> list[SectorInfo]:
    """将板块指标转化为0-100温度分（相对排名法）。"""
    if sector_df.empty:
        return []

    n = len(sector_df)
    # 相对排名法：对每个指标做横截面排名，避免全面HOT/COLD
    # pct_rank: 0-1, 乘以100映射到0-100
    def _rank_score(s: pd.Series, ascending: bool = True) -> pd.Series:
        """对Series做排名，返回0-100分。ascending=True表示越大越好。"""
        r = s.rank(method="average", pct=True)
        if not ascending:
            r = 1 - r
        return r * 100

    # 各指标的横截面排名分
    mom_ranks = (
        0.6 * _rank_score(sector_df["ret_5d"]) +
        0.4 * _rank_score(sector_df["ret_20d"])
    )
    flow_ranks = _rank_score(sector_df["net_flow_yi"])
    breadth_ranks = _rank_score(sector_df["up_ratio"])
    turnover_ranks = _rank_score(sector_df["turnover_change"])

    sectors = []
    for i, (_, row) in enumerate(sector_df.iterrows()):
        momentum_score = float(mom_ranks.iloc[i])
        flow_score = float(flow_ranks.iloc[i])
        breadth_score = float(breadth_ranks.iloc[i])
        turnover_score = float(turnover_ranks.iloc[i])

        # 合成温度分（相对排名，不会全部HOT或全部COLD）
        score = (
            MOMENTUM_WEIGHT * momentum_score
            + FLOW_WEIGHT * flow_score
            + BREADTH_WEIGHT * breadth_score
            + TURNOVER_WEIGHT * turnover_score
        )

        # 映射标签和因子
        if score >= HOT_THRESHOLD:
            label = "HOT"
            factor = FACTOR_HOT
        elif score >= WARM_THRESHOLD:
            label = "WARM"
            factor = FACTOR_WARM
        elif score >= COOL_THRESHOLD:
            label = "COOL"
            factor = FACTOR_COOL
        else:
            label = "COLD"
            factor = FACTOR_COLD

        sectors.append(SectorInfo(
            name=row["sector"],
            member_count=int(row["member_count"]),
            score=round(score, 1),
            label=label,
            factor=factor,
            ret_1d=round(float(row["ret_1d"]), 4),
            ret_5d=round(float(row["ret_5d"]), 4),
            ret_20d=round(float(row["ret_20d"]), 4),
            momentum_score=round(momentum_score, 1),
            net_flow_yi=round(float(row["net_flow_yi"]), 2),
            flow_score=round(flow_score, 1),
            up_ratio=round(float(row["up_ratio"]), 3),
            breadth_score=round(breadth_score, 1),
            turnover_change=round(float(row["turnover_change"]), 3),
            turnover_score=round(turnover_score, 1),
            members=row["members"] if isinstance(row["members"], list) else [],
        ))

    # 按温度分排序
    sectors.sort(key=lambda s: s.score, reverse=True)
    return sectors


# ── 主函数 ────────────────────────────────────────────────────

def assess_sector_rotation(
    as_of: str | pd.Timestamp | None = None,
) -> SectorRotationSnapshot:
    """
    执行L2板块轮动评估。

    参数：
        as_of: 评估日期 (None=最新)

    返回：SectorRotationSnapshot
    """
    df = _load_pool_data()
    if df.empty:
        return SectorRotationSnapshot()

    if as_of is not None:
        as_of_ts = pd.to_datetime(as_of)
        df = df[df["trade_date"] <= as_of_ts]
    else:
        as_of_ts = df["trade_date"].max()

    sector_df = _calc_sector_momentum(df, as_of_ts)
    sectors = _score_sectors(sector_df)

    hot = [s.name for s in sectors if s.label == "HOT"]
    cold = [s.name for s in sectors if s.label == "COLD"]

    # 生成摘要
    if hot and cold:
        summary = f"强势板块: {', '.join(hot)}；回避板块: {', '.join(cold)}"
    elif hot:
        summary = f"强势板块: {', '.join(hot)}；无特别弱势板块"
    elif cold:
        summary = f"回避板块: {', '.join(cold)}；无特别强势板块"
    else:
        summary = "各板块温度适中，无明显轮动信号"

    return SectorRotationSnapshot(
        trade_date=as_of_ts.strftime("%Y-%m-%d"),
        sectors=sectors,
        hot_sectors=hot,
        cold_sectors=cold,
        summary=summary,
    )


def get_sector_factor(ts_code: str, snap: SectorRotationSnapshot | None = None) -> float:
    """
    获取某只股票所属板块的因子乘数。

    参数：
        ts_code: 股票代码
        snap: 板块轮动快照（None=实时计算）

    返回：板块因子乘数 (0.70-1.15)
    """
    if snap is None:
        snap = assess_sector_rotation()

    sector_map = _build_sector_map()
    sector_name = sector_map.get(ts_code, "其他")

    for s in snap.sectors:
        if s.name == sector_name:
            return s.factor

    return FACTOR_WARM  # 默认


def save_snapshot(snap: SectorRotationSnapshot) -> Path:
    """保存L2快照到JSON。"""
    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_JSON.write_text(
        json.dumps(snap.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return OUTPUT_JSON


def load_snapshot(path: Path | None = None) -> SectorRotationSnapshot | None:
    """从落盘 JSON 读回 L2 快照（不重算、不写盘）。

    用途：独立入口必须拿到**主链算过的同一份** L2 板块温度，否则板块倾斜
    （HOT 1.15 / COLD 0.70）会被静默抹平为全 1.0。

    注意：`get_sector_factor(ts_code, snap=None)` 会**实时重算并写盘**，
    因此绝不能把 None 传给它当作「加载」——那是副作用，不是加载。
    读不到 / 解析失败时出声并返回 None（调用方必须显式处理）。
    """
    p = path or OUTPUT_JSON
    if not p.exists():
        print(f"[SILENT-FAIL] L2 快照不存在: {p} — 不得退化为全 1.0，请先跑主链 step_2")
        return None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"[SILENT-FAIL] L2 快照解析失败: {p} ({exc}) — 不得退化为全 1.0")
        return None
    if not isinstance(raw, dict):
        print(f"[SILENT-FAIL] L2 快照格式异常（非 dict）: {p} — 不得退化为全 1.0")
        return None
    s_known = {f.name for f in fields(SectorInfo)}
    sectors: list[SectorInfo] = []
    for sd in raw.get("sectors") or []:
        if not isinstance(sd, dict):
            continue
        sectors.append(SectorInfo(**{k: v for k, v in sd.items() if k in s_known}))
    if not sectors:
        print(f"[SILENT-FAIL] L2 快照 sectors 为空: {p} — 无法还原板块因子")
        return None
    snap = SectorRotationSnapshot(
        trade_date=str(raw.get("trade_date") or ""),
        sectors=sectors,
        hot_sectors=list(raw.get("hot_sectors") or []),
        cold_sectors=list(raw.get("cold_sectors") or []),
        summary=str(raw.get("summary") or ""),
    )
    if not snap.trade_date:
        print(f"[SILENT-FAIL] L2 快照无 trade_date: {p} — 无法做数据日一致性校验")
    bad = [s.name for s in sectors if not (0.5 <= float(s.factor) <= 1.5)]
    if bad:
        print(f"[SILENT-FAIL] L2 快照存在越界 factor 的板块 {bad[:5]}: {p}")
    return snap


# ── HTML报告 ─────────────────────────────────────────────────

def generate_html_report(snap: SectorRotationSnapshot) -> str:
    """生成L2板块轮动HTML报告。"""
    label_colors = {
        "HOT": ("#D85A30", "#FAECE7"),
        "WARM": ("#BA7517", "#FAEEDA"),
        "COOL": ("#5F7FA8", "#EBF1F8"),
        "COLD": ("#1D9E75", "#E1F5EE"),  # 中国股市绿=跌
    }

    cards = ""
    for s in snap.sectors:
        color, bg = label_colors.get(s.label, ("#5F5E5A", "#F1EFE8"))
        # 涨红跌绿
        ret_color = "#D85A30" if s.ret_5d > 0 else "#1D9E75" if s.ret_5d < 0 else "#5F5E5A"
        flow_color = "#D85A30" if s.net_flow_yi > 0 else "#1D9E75" if s.net_flow_yi < 0 else "#5F5E5A"

        cards += f"""
        <div style="background:{bg};border:1px solid {color};border-radius:8px;padding:12px;margin-bottom:8px">
            <div style="display:flex;justify-content:space-between;align-items:center">
                <div>
                    <span style="font-size:14px;font-weight:700;color:{color}">{s.label}</span>
                    <span style="font-size:14px;color:#333;margin-left:8px">{s.name}</span>
                    <span style="font-size:11px;color:#888;margin-left:4px">({s.member_count}只)</span>
                </div>
                <div style="text-align:right">
                    <span style="font-size:16px;font-weight:700;color:{color}">{s.score:.1f}</span>
                    <span style="font-size:11px;color:#888;margin-left:4px">×{s.factor:.2f}</span>
                </div>
            </div>
            <div style="display:flex;gap:16px;margin-top:6px;font-size:11px;color:#666">
                <span>5日 <b style="color:{ret_color}">{s.ret_5d:+.2%}</b></span>
                <span>20日 <b style="color:{ret_color}">{s.ret_20d:+.2%}</b></span>
                <span>净流入 <b style="color:{flow_color}">{s.net_flow_yi:+.1f}亿</b></span>
                <span>上涨 {s.up_ratio:.0%}</span>
                <span>动量={s.momentum_score:.0f} 资金={s.flow_score:.0f} 宽度={s.breadth_score:.0f}</span>
            </div>
        </div>"""

    return f"""<div style="font-family:ui-sans-serif,system-ui,sans-serif;max-width:640px;margin:0 auto;padding:16px">
    <h2 style="font-size:15px;font-weight:500;color:#2C2C2A;margin:0 0 4px">L2 板块轮动 · {snap.trade_date}</h2>
    <div style="font-size:12px;color:#5F5E5A;margin-bottom:12px">{snap.summary}</div>
    {cards}
</div>"""


# ── CLI ───────────────────────────────────────────────────────

if __name__ == "__main__":
    snap = assess_sector_rotation()
    print(f"\n{'='*60}")
    print(f"L2 板块轮动 · {snap.trade_date}")
    print(f"{'='*60}")
    print(f"\n{'板块':<10s} {'标签':<6s} {'温度':>6s} {'因子':>6s}  {'5日涨':>8s}  {'20日涨':>8s}  {'净流入':>8s}  {'宽度':>6s}")
    print("-" * 80)
    for s in snap.sectors:
        print(f"{s.name:<10s} {s.label:<6s} {s.score:>6.1f} {'×'+str(s.factor):>6s}  "
              f"{s.ret_5d:>+7.2%}  {s.ret_20d:>+7.2%}  {s.net_flow_yi:>+7.1f}亿  {s.up_ratio:>5.0%}")
    print(f"\n{snap.summary}")

    save_snapshot(snap)
    print(f"\n已保存: {OUTPUT_JSON}")
