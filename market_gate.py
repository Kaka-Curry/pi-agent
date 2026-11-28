# -*- coding: utf-8 -*-
"""
市场与资金闸门（selection-engine v1.3 · 流水线①）

决定「现在能不能买」——未判定本闸门模式前，不得输出买入/加仓。
与 market_crisis_alert DEFCON 对齐。

输出: gate_mode, triggers[], defense_active, local_limits[], cash_floor

依赖:
  - data/index_000300_daily_full.csv (沪深300日线)
  - data/input_data_with_factors.csv (全池因子日线)
  - market_crisis_alert.py (广度危机DEFCON)
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
CSI300_PATH = ROOT / "data" / "index_000300_daily_full.csv"
SSE_PATH = ROOT / "data" / "index_000001_daily_full.csv"  # 上证
STAR50_PATH = ROOT / "data" / "index_000688_daily_full.csv"  # 科创50
HSGT_PATH = ROOT / "data" / "moneyflow_hsgt_daily.csv"
MKT_AMT_PATH = ROOT / "data" / "market_amount_daily.csv"
LIMIT_PATH = ROOT / "data" / "market_limit_daily.csv"  # 全市场涨跌停家数
SCORES_PATH = ROOT / "output" / "recap"
OUTPUT_JSON = ROOT / "output" / "market_gate_status.json"


# ── 阈值 ──────────────────────────────────────────────────────
G1_VOL_FACTOR = 1.2        # 放量系数
G2_LIMITDOWN = 50          # 跌停≥50
G2_LIMITUP = 30            # 涨停<30
G3_VOL_FACTOR = 0.7        # 成交额萎缩系数
G3_STREAK = 3              # 连续3日
G4_NORTH_DAYS = 5          # 北向连续5日
G4_NORTH_OUTFLOW = 200     # 累计净流出>200亿

D1_DROP_PCT = 0.03         # 单日跌幅>3%
D2_LIMITDOWN = 100         # 跌停>100只
D4_VOL_FACTOR = 0.6        # 成交额萎缩系数
D4_STREAK = 2              # 连续≥2日

L1_RNG120_THR = 0.20       # 科创50 rng120 < 20%
L2_THEME_THR = 0.40        # 单一主题涨停占比>40%

EXIT_DEFENSE_STREAK = 3    # 连续3日不触发退出防御
EXIT_NEW_CAP = 0.10        # 首日新建增量≤10%

# DEFCON 读取失败时的哨兵值。**不能**用 "OK" 兜底：那等于在闸门 JSON 里
# 写「无危机」，下游（Gate 报告 / 明日操作指引）会照常展示成安全的绿色状态
# —— 风控闸门静默解除（2026-09-03 修正，详见 _load_crisis / _check_D5）。
CRISIS_UNKNOWN = "UNKNOWN"


@dataclass
class MarketGateSnapshot:
    trade_date: str = ""
    gate_mode: str = "正常"       # 正常 | 局部限制 | 全局阻断 | 防御
    defense_active: bool = False
    triggers: list[str] = field(default_factory=list)     # ["G1","D1","D3","L1"]
    defense_reasons: list[str] = field(default_factory=list)
    local_limits: list[str] = field(default_factory=list) # ["L1","L2:主题名"]
    cash_floor: float = 0.0       # 防御模式下现金≥50%
    exposure_cap: float = 1.0     # 权益上限（防御50%/正常100%）
    crisis_level: str = "OK"
    crisis_active: bool = False
    warnings: list[str] = field(default_factory=list)  # 数据缺失/降级告警（非交易信号）
    note: str = ""
    gate_summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ── 数据加载 ──────────────────────────────────────────────────

def _parse_trade_date(s: pd.Series) -> pd.Series:
    """支持 YYYYMMDD int/str 与已是日期的列。"""
    if pd.api.types.is_datetime64_any_dtype(s):
        return s
    # int 20260724 → 不能直接 to_datetime（会被当成 ns）
    if pd.api.types.is_integer_dtype(s) or pd.api.types.is_float_dtype(s):
        return pd.to_datetime(s.astype("Int64").astype(str), format="%Y%m%d", errors="coerce")
    sample = str(s.dropna().iloc[0]) if s.notna().any() else ""
    if len(sample) == 8 and sample.isdigit():
        return pd.to_datetime(s.astype(str), format="%Y%m%d", errors="coerce")
    return pd.to_datetime(s, errors="coerce")


def _enrich_index(df: pd.DataFrame) -> pd.DataFrame:
    df = df.dropna(subset=["close"]).copy()
    df["trade_date"] = _parse_trade_date(df["trade_date"])
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df["amount"] = pd.to_numeric(df.get("amount", 0), errors="coerce").fillna(0)
    # 阈值比较一律用收盘相对昨收的小数收益。tushare `pct_chg` 是百分点
    #（8/24 上证 -0.5939 = -0.59%）。旧逻辑 `abs>1.5 才 /100` 会把
    # |涨跌|≤1.5% 的日子当成已经是小数，D1 把 -0.59% 误判成 -59%。
    if "pre_close" in df.columns:
        pre = pd.to_numeric(df["pre_close"], errors="coerce")
        df["pct_chg"] = df["close"] / pre.replace(0, np.nan) - 1.0
    else:
        df["pct_chg"] = df["close"].pct_change()
    df = df.sort_values("trade_date").reset_index(drop=True)
    df["ma20"] = df["close"].rolling(20).mean()
    df["ma60"] = df["close"].rolling(60).mean()
    df["vol_ma20"] = df["amount"].rolling(20).mean()
    df["vol_ma60"] = df["amount"].rolling(60).mean()
    return df


def _load_index(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    return _enrich_index(pd.read_csv(path))


def _load_csi300() -> pd.DataFrame:
    """沪深300（兼容旧调用 / 代理回退）。"""
    return _load_index(CSI300_PATH)


def _load_market_amount() -> pd.DataFrame:
    if not MKT_AMT_PATH.exists():
        return pd.DataFrame()
    df = pd.read_csv(MKT_AMT_PATH)
    df["trade_date"] = _parse_trade_date(df["trade_date"])
    df["amount_yi"] = pd.to_numeric(df["amount_yi"], errors="coerce")
    df = df.dropna(subset=["amount_yi"]).sort_values("trade_date").reset_index(drop=True)
    df["amt_ma60"] = df["amount_yi"].rolling(60).mean()
    return df


def _load_hsgt() -> pd.DataFrame:
    if not HSGT_PATH.exists():
        return pd.DataFrame()
    df = pd.read_csv(HSGT_PATH)
    df["trade_date"] = _parse_trade_date(df["trade_date"])
    df["north_money"] = pd.to_numeric(df.get("north_money"), errors="coerce")
    return df.dropna(subset=["north_money"]).sort_values("trade_date").reset_index(drop=True)


def _load_limit_daily() -> pd.DataFrame:
    """全市场涨跌停家数：列 trade_date,n_up,n_down,n_broken,n_total。"""
    if not LIMIT_PATH.exists():
        return pd.DataFrame()
    df = pd.read_csv(LIMIT_PATH)
    df["trade_date"] = _parse_trade_date(df["trade_date"])
    for c in ("n_up", "n_down", "n_broken", "n_total"):
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0).astype(int)
    return df.dropna(subset=["trade_date"]).sort_values("trade_date").reset_index(drop=True)


def _limit_counts(lim: pd.DataFrame, as_of: pd.Timestamp) -> tuple[int | None, int | None]:
    if lim.empty:
        return None, None
    row = lim[lim["trade_date"] == as_of]
    if row.empty:
        return None, None
    return int(row.iloc[0]["n_up"]), int(row.iloc[0]["n_down"])


def _load_pool_latest(as_of: pd.Timestamp) -> pd.DataFrame:
    """从 scores_all 加载全池最新截面。"""
    date_str = as_of.strftime("%Y%m%d")
    for ext in ["", "_20260725_162518", "_20260725_161046"]:
        path = SCORES_PATH / f"scores_all_{date_str}{ext}.csv"
        if path.exists():
            df = pd.read_csv(path, dtype={"ts_code": str})
            return df
    # fallback: 使用同名目录
    dir_path = SCORES_PATH.parent / "_archive" / "recap" / date_str
    candidates = sorted(dir_path.glob("scores_all_*.csv"))
    if candidates:
        return pd.read_csv(str(candidates[-1]), dtype={"ts_code": str})
    return pd.DataFrame()


def _load_crisis(as_of: pd.Timestamp | None = None) -> Any | None:
    """从 defcon_cache 获取 DEFCON（确保与其他模块一致）。

    读取失败返回 None —— **None 的语义是「未知」，不是「无危机」**。
    2026-09-03 修正：原实现 `except Exception: return None` 静默，
    调用方 `_check_D5` 把 None 当成 "OK" 输出，等于危机闸门静默解除。
    现在读取失败会显式打印告警。
    """
    try:
        from defcon_cache import get_defcon
        crisis = get_defcon(as_of=as_of, compute_streak=False)
        return crisis
    except Exception as exc:
        print(f"[market_gate] ⚠️ DEFCON 读取失败（{type(exc).__name__}: {exc}）"
              f"→ D5 危机闸门**未生效**，不等于『无危机』，请人工确认市场状态")
        return None


def _crisis_exposure_cap(level: str | None) -> float | None:
    """取 market_crisis_alert 的 DEFCON 分档权益上限（2026-09-06 新增）。

    两套闸门**相互独立**：market_gate 的「防御模式」固定给 0.50，
    market_crisis_alert 的 DEFCON 分档给 0.30/0.45/0.55/1.00。
    若同时生效而各说各话，实盘不知道听谁的 —— 且**固定取 0.50 是错的**：

        DEFCON1 上限 0.30，防御模式给 0.50 → 反而把敞口**放宽**了 1.67 倍。

    正确做法是取 min（永远从严）：
        DEFCON1 → min(0.50, 0.30) = 0.30   DEFCON2 → min(0.50, 0.45) = 0.45
        DEFCON3 → min(0.50, 0.55) = 0.50   OK/未知 → 0.50（不改变原行为）

    读取失败返回 None —— 语义是「未知」，调用方**保持原有上限**并另行告警，
    绝不能当成 1.00（那等于危机时解除上限）。
    """
    if not level or level in ("OK", CRISIS_UNKNOWN):
        return None
    try:
        from market_crisis_alert import EXPOSURE_CAP
        cap = EXPOSURE_CAP.get(level)
    except Exception as exc:
        print(f"[market_gate] ⚠️ DEFCON 权益上限读取失败"
              f"（{type(exc).__name__}: {exc}）→ 保持本模块原上限，请人工确认")
        return None
    if cap is None:
        print(f"[market_gate] ⚠️ 未知 DEFCON 等级 {level!r}，无对应权益上限 → 保持原上限")
    return cap


# ── 闸门检测 ──────────────────────────────────────────────────

def _row_on(px: pd.DataFrame, as_of: pd.Timestamp) -> pd.Series | None:
    row = px[px["trade_date"] == as_of]
    if row.empty:
        return None
    return row.iloc[0]


def _below_ma60_volume(px: pd.DataFrame, as_of: pd.Timestamp) -> bool:
    r = _row_on(px, as_of)
    if r is None or pd.isna(r.get("ma60")):
        return False
    return bool(r["close"] < r["ma60"] and r["amount"] > r["vol_ma20"] * G1_VOL_FACTOR)


def _check_G1(sse: pd.DataFrame, star: pd.DataFrame, csi: pd.DataFrame, as_of: pd.Timestamp) -> tuple[bool, str]:
    """G1: 上证∧科创50 同时放量跌破 MA60；缺指数则回退沪深300。"""
    if not sse.empty and not star.empty:
        if _below_ma60_volume(sse, as_of) and _below_ma60_volume(star, as_of):
            return True, "G1:上证∧科创50同时放量跌破MA60"
        return False, ""
    if not csi.empty and _below_ma60_volume(csi, as_of):
        return True, "G1:沪深300放量跌破MA60（代理上证∧科创50）"
    return False, ""


def _check_G2(
    lim: pd.DataFrame, pool_latest: pd.DataFrame, as_of: pd.Timestamp
) -> tuple[bool, str]:
    """G2: 全市场跌停≥50且涨停<30；优先 limit_list_d 汇总。"""
    n_up, n_down = _limit_counts(lim, as_of)
    src = "全市场"
    if n_up is None:
        r1 = pd.to_numeric(pool_latest.get("ret_1d", pd.Series(dtype=float)), errors="coerce")
        n_down = int((r1 <= -0.095).sum())
        n_up = int((r1 >= 0.095).sum())
        src = "池代理"
    if n_down >= G2_LIMITDOWN and n_up < G2_LIMITUP:
        return True, f"G2:{src}跌停{n_down}≥{G2_LIMITDOWN}且涨停{n_up}<{G2_LIMITUP}"
    return False, ""


def _check_G3(mkt: pd.DataFrame, as_of: pd.Timestamp) -> tuple[bool, str]:
    """G3: 两市成交额连续3日 < 60日均量×0.7。"""
    if mkt.empty:
        return False, ""
    sub = mkt[mkt["trade_date"] <= as_of].tail(G3_STREAK + 5)
    if len(sub) < G3_STREAK:
        return False, ""
    recent = sub.tail(G3_STREAK)
    if recent["amt_ma60"].isna().any():
        return False, ""
    bad = (recent["amount_yi"] < recent["amt_ma60"] * G3_VOL_FACTOR).all()
    if bad:
        return True, f"G3:两市额连续{G3_STREAK}日<{G3_VOL_FACTOR:.0%}×60日均"
    return False, ""


def _check_G4(hsgt: pd.DataFrame, as_of: pd.Timestamp) -> tuple[bool, str]:
    """G4: 北向连续5日累计净流出 > 200亿。north_money 单位：万元。"""
    if hsgt.empty:
        return False, ""
    sub = hsgt[hsgt["trade_date"] <= as_of].tail(G4_NORTH_DAYS)
    if len(sub) < G4_NORTH_DAYS:
        return False, ""
    # 万元 → 亿
    cum_yi = float(sub["north_money"].sum()) / 10000.0
    if cum_yi < -G4_NORTH_OUTFLOW:
        return True, f"G4:北向近{G4_NORTH_DAYS}日累计{cum_yi:.0f}亿 < -{G4_NORTH_OUTFLOW}亿"
    return False, ""


def _check_D1(sse: pd.DataFrame, csi: pd.DataFrame, as_of: pd.Timestamp) -> tuple[bool, str]:
    """D1: 上证（优先）或沪深300 单日跌幅 > 3%。"""
    for name, px in (("上证", sse), ("沪深300", csi)):
        if px.empty:
            continue
        r = _row_on(px, as_of)
        if r is None:
            continue
        pct = r["pct_chg"]
        if pd.notna(pct) and pct <= -D1_DROP_PCT:
            return True, f"D1:{name}单日{pct*100:.1f}%≤-{D1_DROP_PCT*100:.0f}%"
    return False, ""


def _check_D2(
    lim: pd.DataFrame, pool_latest: pd.DataFrame, as_of: pd.Timestamp
) -> tuple[bool, str]:
    """D2: 跌停>100；优先全市场。"""
    n_up, n_down = _limit_counts(lim, as_of)
    src = "全市场"
    if n_down is None:
        r1 = pd.to_numeric(pool_latest.get("ret_1d", pd.Series(dtype=float)), errors="coerce")
        n_down = int((r1 <= -0.095).sum())
        src = "池代理"
    if n_down > D2_LIMITDOWN:
        return True, f"D2:{src}跌停{n_down}>{D2_LIMITDOWN}"
    return False, ""


def _check_D3(star: pd.DataFrame, csi: pd.DataFrame, as_of: pd.Timestamp) -> tuple[bool, str]:
    """D3: 科创50 收盘跌破近120日最低；缺则沪深300代理。"""
    px, label = (star, "科创50") if not star.empty else (csi, "沪深300代理科创50")
    if px.empty:
        return False, ""
    recent = px[px["trade_date"] <= as_of].tail(180)
    if len(recent) < 120:
        return False, ""
    low_120 = float(recent["low"].min()) if "low" in recent.columns else float(recent["close"].min())
    r = _row_on(recent, as_of)
    if r is None:
        return False, ""
    if float(r["close"]) <= low_120:
        return True, f"D3:{label}收盘{float(r['close']):.1f}≤120日最低{low_120:.1f}"
    return False, ""


def _check_D4(mkt: pd.DataFrame, csi: pd.DataFrame, as_of: pd.Timestamp) -> tuple[bool, str]:
    """D4: 两市额连续萎缩至60日均×0.6；缺则沪深300额代理。"""
    if not mkt.empty:
        sub = mkt[mkt["trade_date"] <= as_of].tail(D4_STREAK + 5)
        if len(sub) >= D4_STREAK and not sub.tail(D4_STREAK)["amt_ma60"].isna().any():
            recent = sub.tail(D4_STREAK)
            if (recent["amount_yi"] < recent["amt_ma60"] * D4_VOL_FACTOR).all():
                return True, f"D4:两市额连续≥{D4_STREAK}日<{D4_VOL_FACTOR:.0%}×60日均"
        return False, ""
    if csi.empty:
        return False, ""
    recent = csi[csi["trade_date"] <= as_of].tail(D4_STREAK + 5)
    if len(recent) < D4_STREAK + 5:
        return False, ""
    recent = recent.tail(D4_STREAK + 5).copy()
    recent["vol_ratio"] = recent["amount"] / recent["vol_ma60"].replace(0, np.nan)
    if int((recent.tail(D4_STREAK)["vol_ratio"] < D4_VOL_FACTOR).sum()) >= D4_STREAK:
        return True, f"D4:沪深300额连续萎缩（代理两市）"
    return False, ""


def _check_D5(as_of: pd.Timestamp | None = None) -> tuple[bool, str, str]:
    """D5: market_crisis_alert DEFCON。

    返回 (是否触发, 原因, DEFCON等级)；读取失败时等级为 CRISIS_UNKNOWN，
    **不可用 "OK" 兜底**（2026-09-03 修正，与 l1_market_timing 同病）。
    """
    crisis = _load_crisis(as_of)
    if crisis is None:
        return False, "", CRISIS_UNKNOWN
    if crisis.level in ("DEFCON1", "DEFCON2", "DEFCON3"):
        return True, f"D5:Guardian {crisis.level}", crisis.level
    return False, "", getattr(crisis, "level", "OK") or "OK"


def _check_L1(star: pd.DataFrame, csi: pd.DataFrame, as_of: pd.Timestamp) -> tuple[bool, str]:
    """L1: 科创50 rng120<20%；缺则沪深300代理。"""
    px, label = (star, "科创50") if not star.empty else (csi, "沪深300代理科创50")
    if px.empty:
        return False, ""
    recent = px[px["trade_date"] <= as_of].tail(180)
    if len(recent) < 120:
        return False, ""
    h120 = float(recent["close"].max())
    l120 = float(recent["close"].min())
    r = _row_on(recent, as_of)
    if r is None:
        return False, ""
    rng = (float(r["close"]) - l120) / (h120 - l120) if (h120 - l120) > 0 else 1.0
    if rng < L1_RNG120_THR:
        return True, f"L1:{label} rng120={rng:.1%}<{L1_RNG120_THR:.0%}"
    return False, ""


def _check_L2(pool_latest: pd.DataFrame) -> tuple[bool, list[str]]:
    """L2: 近5日涨停集中度：单一主题占比>40%。"""
    if pool_latest is None or pool_latest.empty or "theme_tags" not in pool_latest.columns:
        return False, []
    # 从 theme_tags 聚合涨停日
    latest_theme = pool_latest["theme_tags"].fillna("其他").astype(str)
    # 涨停股
    r1 = pd.to_numeric(pool_latest["ret_1d"], errors="coerce") if "ret_1d" in pool_latest.columns else pd.Series(dtype=float)
    limit_codes = pool_latest.loc[r1.fillna(-1.0) >= 0.095] if len(r1) else pool_latest.iloc[0:0]
    if len(limit_codes) < 3:
        return False, []
    # 统计主题分布
    theme_counts: dict[str, int] = {}
    for _, row in limit_codes.iterrows():
        tags = str(row.get("theme_tags", "") or "")
        for t in tags.split("、"):
            t = t.strip()
            if t:
                theme_counts[t] = theme_counts.get(t, 0) + 1
    if not theme_counts:
        return False, []
    total = sum(theme_counts.values())
    hot_themes = [t for t, c in theme_counts.items() if c / total > L2_THEME_THR]
    if hot_themes:
        details = ";".join(f"{t}({theme_counts[t]}/{total})" for t in hot_themes)
        return True, [f"L2:{details}"]
    return False, []


# ── 主检测函数 ────────────────────────────────────────────────

def detect_gate(
    as_of: str | pd.Timestamp | None = None,
) -> MarketGateSnapshot:
    """
    执行流水线① 市场与资金闸门检测。
    
    返回 MarketGateSnapshot，包含 gate_mode / triggers / defense_active 等。
    """
    csi = _load_csi300()
    sse = _load_index(SSE_PATH)
    star = _load_index(STAR50_PATH)
    mkt = _load_market_amount()
    hsgt = _load_hsgt()
    lim = _load_limit_daily()

    if as_of is not None:
        as_of_ts = pd.to_datetime(as_of)
    else:
        candidates = []
        for px in (csi, sse, star):
            if not px.empty and px["trade_date"].notna().any():
                candidates.append(px["trade_date"].max())
        as_of_ts = max(candidates) if candidates else pd.Timestamp("2026-07-24")

    pool_latest = _load_pool_latest(as_of_ts)

    # ── A. 全局阻断检测 ──
    block_triggers: list[str] = []
    block_reasons: list[str] = []

    g1_on, g1_reason = _check_G1(sse, star, csi, as_of_ts)
    if g1_on:
        block_triggers.append("G1")
        block_reasons.append(g1_reason)

    g2_on, g2_reason = _check_G2(lim, pool_latest, as_of_ts)
    if g2_on:
        block_triggers.append("G2")
        block_reasons.append(g2_reason)

    g3_on, g3_reason = _check_G3(mkt, as_of_ts)
    if g3_on:
        block_triggers.append("G3")
        block_reasons.append(g3_reason)

    g4_on, g4_reason = _check_G4(hsgt, as_of_ts)
    if g4_on:
        block_triggers.append("G4")
        block_reasons.append(g4_reason)

    global_block = len(block_triggers) > 0

    # ── D. 防御模式检测 ──
    defense_triggers: list[str] = []
    defense_reasons: list[str] = []

    d1_on, d1_reason = _check_D1(sse, csi, as_of_ts)
    if d1_on:
        defense_triggers.append("D1")
        defense_reasons.append(d1_reason)

    d2_on, d2_reason = _check_D2(lim, pool_latest, as_of_ts)
    if d2_on:
        defense_triggers.append("D2")
        defense_reasons.append(d2_reason)

    d3_on, d3_reason = _check_D3(star, csi, as_of_ts)
    if d3_on:
        defense_triggers.append("D3")
        defense_reasons.append(d3_reason)

    d4_on, d4_reason = _check_D4(mkt, csi, as_of_ts)
    if d4_on:
        defense_triggers.append("D4")
        defense_reasons.append(d4_reason)

    d5_on, d5_reason, crisis_level = _check_D5(as_of_ts)
    if d5_on:
        defense_triggers.append("D5")
        defense_reasons.append(d5_reason)

    gate_warnings: list[str] = []
    if crisis_level == CRISIS_UNKNOWN:
        gate_warnings.append(
            "⚠️ DEFCON 状态未知（读取失败）—— D5 危机闸门**未生效**；"
            "本 gate_mode 不等于『确认无危机』，请人工确认市场状态后再执行新建仓"
        )

    defense_active = len(defense_triggers) > 0
    crisis_active = d5_on

    # ── B. 局部限制检测（仅无全局阻断时） ──
    local_triggers: list[str] = []
    local_limits: list[str] = []

    if not global_block:
        l1_on, l1_reason = _check_L1(star, csi, as_of_ts)
        if l1_on:
            local_triggers.append("L1")
            local_limits.append(l1_reason)

        l2_on, l2_limits = _check_L2(pool_latest)
        if l2_on:
            local_triggers.append("L2")
            local_limits.extend(l2_limits)
    
    # ── 综合判定 gate_mode ──
    all_triggers = block_triggers + defense_triggers + local_triggers
    all_reasons = block_reasons + defense_reasons + local_limits
    
    if global_block:
        gate_mode = "全局阻断"
        cash_floor = 0.0
        exposure_cap = 0.0
        note = "全局阻断：所有新建暂停，仅可持有/减仓/硬退出卖"
    elif defense_active:
        gate_mode = "防御"
        cash_floor = 0.50
        exposure_cap = 0.50
        # 与 Crisis Guardian 的 DEFCON 分档上限取 min（从严）。详见 _crisis_exposure_cap。
        _ccap = _crisis_exposure_cap(crisis_level)
        if _ccap is not None and _ccap < exposure_cap:
            note = (f"防御模式：新建暂停，弹性降仓，现金≥50%；"
                    f"权益上限由 DEFCON {crisis_level} 从严至 {_ccap:.0%}")
            exposure_cap = _ccap
        else:
            note = "防御模式：新建暂停，弹性降仓，现金≥50%"
    elif local_triggers:
        gate_mode = "局部限制"
        cash_floor = 0.0
        exposure_cap = 1.0
        note = "局部限制生效，不影响已占席核心持有宽"
    else:
        gate_mode = "正常"
        cash_floor = 0.0
        exposure_cap = 1.0
        note = "无异常信号，流水线照常"
    
    gate_summary = f"gate_mode={gate_mode} 触发:{','.join(all_triggers) if all_triggers else '无'}"
    if defense_active:
        gate_summary += f" 防御中 cash_floor≥{cash_floor:.0%}"
    
    return MarketGateSnapshot(
        trade_date=as_of_ts.strftime("%Y-%m-%d"),
        gate_mode=gate_mode,
        defense_active=defense_active,
        triggers=all_triggers,
        defense_reasons=defense_reasons,
        local_limits=local_limits,
        cash_floor=cash_floor,
        exposure_cap=exposure_cap,
        crisis_level=crisis_level,
        crisis_active=crisis_active,
        warnings=gate_warnings,
        note=note,
        gate_summary=gate_summary,
    )


def save_gate_status(gate: MarketGateSnapshot) -> Path:
    """保存闸门状态到 JSON。"""
    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_JSON.write_text(
        json.dumps(gate.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return OUTPUT_JSON


def format_gate_markdown(gate: MarketGateSnapshot) -> str:
    """格式化为可读文本。"""
    emoji = {"正常": "🟢", "局部限制": "🟡", "防御": "🔴", "全局阻断": "⛔"}
    e = emoji.get(gate.gate_mode, "⚪")
    
    lines = [
        f"### {e} 市场闸门 · {gate.trade_date}",
        "",
        f"**gate_mode** = `{gate.gate_mode}` ｜ DEFCON `{gate.crisis_level}`",
        f"**现金下限** {gate.cash_floor:.0%} ｜ **权益上限** {gate.exposure_cap:.0%}",
        "",
    ]
    
    if gate.triggers:
        lines.append(f"**触发条款**：{', '.join(gate.triggers)}")
        lines.append("")
    
    if gate.defense_reasons:
        lines.append("防御原因：")
        for r in gate.defense_reasons:
            lines.append(f"- {r}")
        lines.append("")
    
    if gate.local_limits:
        lines.append("局部限制：")
        for r in gate.local_limits:
            lines.append(f"- {r}")
        lines.append("")

    # 数据缺失/降级告警（非交易信号，但必须可见——否则风控失效无人知晓）
    for w in getattr(gate, "warnings", []) or []:
        lines.append(f"**{w}**")
        lines.append("")

    lines.append(f"> {gate.note}")
    return "\n".join(lines)


if __name__ == "__main__":
    gate = detect_gate()
    print(format_gate_markdown(gate))
    save_gate_status(gate)
