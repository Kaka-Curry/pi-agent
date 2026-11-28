# -*- coding: utf-8 -*-
"""存储链观察名单：复盘段落与 Markdown 导出。"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from scoring_config import PRIMARY_RANK_COL, PRIMARY_SCORE_COL, LEGACY_V2_RANK_COL, LEGACY_V2_SCORE_COL

from universe import (
    STORAGE_WATCHLIST,
    STORAGE_WATCHLIST_CODES,
    attach_stock_names,
    format_theme_tags,
)

ROOT = Path(__file__).resolve().parent
OUT_MD = ROOT / "output" / "storage_watchlist.md"
OUT_CSV = ROOT / "output" / "storage_watchlist_snapshot.csv"


def load_scores_snapshot(scores_path: Path | None = None) -> pd.DataFrame:
    recap_dir = ROOT / "output" / "recap"
    if scores_path is None:
        candidates = sorted(recap_dir.glob("scores_all_*.csv"), reverse=True)
        scores_path = candidates[0] if candidates else ROOT / "output" / "signal_demo_all.csv"
    if not scores_path.exists():
        return pd.DataFrame()
    df = pd.read_csv(scores_path)
    return attach_stock_names(df[df["ts_code"].isin(STORAGE_WATCHLIST_CODES)].copy())


def format_storage_watchlist_section(df: pd.DataFrame, data_date: str = "") -> str:
    if df.empty:
        return (
            "## 存储观察名单\n\n"
            "> 固定 7 只；评分快照缺失，请运行 signal_demo / daily_core。\n"
        )
    rank_col = PRIMARY_RANK_COL if PRIMARY_RANK_COL in df.columns else LEGACY_V2_RANK_COL
    score_col = PRIMARY_SCORE_COL if PRIMARY_SCORE_COL in df.columns else LEGACY_V2_SCORE_COL
    view = df.sort_values(rank_col, na_position="last")
    cols = [c for c in [
        "ts_code", "name", "theme_tags", "close", rank_col, score_col,
        "score_trend_60", "score_pullback_20", "bias_ma20", "ret_60d", "cta_sharpe",
    ] if c in view.columns]
    tbl = view[cols].copy()
    if "bias_ma20" in tbl.columns:
        tbl["bias_ma20"] = (tbl["bias_ma20"] * 100).round(2)
    if "ret_60d" in tbl.columns:
        tbl["ret_60d"] = (tbl["ret_60d"] * 100).round(1)
    rename = {
        "ts_code": "代码", "name": "名称", "theme_tags": "标签", "close": "收盘",
        PRIMARY_RANK_COL: "v3排名", LEGACY_V2_RANK_COL: "v2排名",
        PRIMARY_SCORE_COL: "score_v3", LEGACY_V2_SCORE_COL: "score_v2",
        "score_trend_60": "趋势60",
        "score_pullback_20": "回踩分", "bias_ma20": "乖离MA20%", "ret_60d": "60日%",
        "cta_sharpe": "CTA_Sharpe",
    }
    tbl = tbl.rename(columns=rename)
    lines = [
        "## 存储观察名单",
        "",
        f"> 数据日：**{data_date or '—'}** | 固定 **{len(STORAGE_WATCHLIST)}** 只",
        "",
        "| 代码 | 名称 | 标签 |",
        "|------|------|------|",
    ]
    for code, name in STORAGE_WATCHLIST:
        lines.append(f"| {code} | {name} | {format_theme_tags(code) or '—'} |")
    lines += ["", "### 评分快照", "", tbl.to_markdown(index=False), ""]
    return "\n".join(lines)


def write_storage_watchlist_report(scores_path: Path | None = None) -> Path:
    df = load_scores_snapshot(scores_path)
    date = str(df["trade_date"].iloc[0])[:10] if not df.empty and "trade_date" in df.columns else ""
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text(format_storage_watchlist_section(df, date), encoding="utf-8")
    if not df.empty:
        df.to_csv(OUT_CSV, index=False, encoding="utf-8-sig")
    return OUT_MD


# 长期核心仓（CPO/光互连 · Serenity 瓶颈链 · ≥12 个月低换手）
# 688 科创板最小买入 200 股；300/002 为 100 股
LONG_HOLD_CORE10: list[tuple[str, str, str, str]] = [
    ("688048.SH", "长光华芯", "L2 光芯片", "科创 200 股起；回踩区；核心锚"),
    ("688807.SH", "优迅股份", "L2 光芯片", "科创 1 手首建；430–445"),
    ("688312.SH", "燕麦科技", "L6 测试", "科创；硅光/CPO 测试；82–88"),
    ("688313.SH", "仕佳光子", "L2 硅光", "科创 1 手；162–172"),
    ("688025.SH", "杰普特", "L6 设备/测试", "1 手≈8 万；等 395–410"),
    ("300394.SZ", "天孚通信", "L5 光引擎", "创业板 100 股；乖离过热等 400–430"),
    ("301183.SZ", "东田微", "L3 FAU/隔离器", "创业板 100 股；210–230"),
    ("002428.SZ", "云南锗业", "L1 InP/衬底", "主板 100 股；85–92；等 recap"),
    ("002008.SZ", "大族激光", "设备辅", "主板 100 股；≤5%"),
    ("300308.SZ", "中际旭创", "L5 模块锚", "等 1100–1160；1 手≈12 万"),
]

LONG_HOLD_CORE10_CODES = [c for c, *_ in LONG_HOLD_CORE10]

OUT_LONG_HOLD_MD = ROOT / "output" / "long_hold_core10.md"
OUT_LONG_HOLD_CSV = ROOT / "output" / "long_hold_core10_snapshot.csv"

# 买点/权重元数据（Web 看板与 snapshot CSV 共用）
LONG_HOLD_META: dict[str, dict] = {
    "688048.SH": {
        "layer": "L2光芯片",
        "target_weight_pct": 13,
        "list_status": "可持有/加",
        "buy_zone_low": 385,
        "buy_zone_high": 400,
    },
    "688807.SH": {
        "layer": "L2光芯片",
        "target_weight_pct": 9,
        "list_status": "首建",
        "buy_zone_low": 430,
        "buy_zone_high": 445,
    },
    "688312.SH": {
        "layer": "L6测试",
        "target_weight_pct": 9,
        "list_status": "可持有/加",
        "buy_zone_low": 82,
        "buy_zone_high": 88,
    },
    "688313.SH": {
        "layer": "L2硅光",
        "target_weight_pct": 7,
        "list_status": "首建",
        "buy_zone_low": 162,
        "buy_zone_high": 172,
    },
    "688025.SH": {
        "layer": "L6设备测试",
        "target_weight_pct": 6,
        "list_status": "等回调",
        "buy_zone_low": 395,
        "buy_zone_high": 410,
    },
    "300394.SZ": {
        "layer": "L5光引擎",
        "target_weight_pct": 11,
        "list_status": "等回踩",
        "buy_zone_low": 400,
        "buy_zone_high": 430,
    },
    "301183.SZ": {
        "layer": "L3 FAU",
        "target_weight_pct": 3,
        "list_status": "首建",
        "buy_zone_low": 210,
        "buy_zone_high": 230,
    },
    "002428.SZ": {
        "layer": "L1 InP",
        "target_weight_pct": 3,
        "list_status": "首建",
        "buy_zone_low": 85,
        "buy_zone_high": 92,
    },
    "002008.SZ": {
        "layer": "设备辅",
        "target_weight_pct": 5,
        "list_status": "可持有/加",
        "buy_zone_low": 128,
        "buy_zone_high": 138,
    },
    "300308.SZ": {
        "layer": "L5模块锚",
        "target_weight_pct": 9,
        "list_status": "等回踩",
        "buy_zone_low": 1100,
        "buy_zone_high": 1160,
    },
}


# 分批建仓整手（与 output/long_hold_core10.md 一致）
LONG_HOLD_PLAN_SHARES: dict[str, int] = {
    "688048.SH": 200,
    "688807.SH": 200,
    "688312.SH": 400,
    "688313.SH": 200,
    "688025.SH": 200,
    "300394.SZ": 100,
    "301183.SZ": 100,
    "002428.SZ": 100,
    "002008.SZ": 100,
    "300308.SZ": 100,
}

LONG_HOLD_BATCH1_SHARES: dict[str, int] = {
    "688048.SH": 200,
    "688807.SH": 200,
    "688312.SH": 400,
    "688313.SH": 200,
    "002008.SZ": 100,
}

DEFAULT_BACKTEST_CAPITAL = 445_000
DEFAULT_BACKTEST_CASH_PCT = 0.12


def _board_and_min_lot(ts_code: str) -> tuple[str, int]:
    code = ts_code.split(".")[0]
    if code.startswith("688") or code.startswith("689"):
        return "科创板", 200
    if code.startswith("300") or code.startswith("301"):
        return "创业板", 100
    return "主板", 100


def write_long_hold_core10_snapshot(all_scores: pd.DataFrame) -> Path | None:
    """刷新长期核心 10 快照 CSV（daily_core / Web 看板共用）。"""
    if all_scores.empty:
        return None
    snap = attach_stock_names(all_scores.copy())
    by_code = snap.set_index("ts_code", drop=False)
    rows = []
    data_date = ""
    if "trade_date" in snap.columns:
        data_date = str(snap["trade_date"].iloc[0])[:10]
    for code, name, _role, _note in LONG_HOLD_CORE10:
        meta = LONG_HOLD_META.get(code, {})
        board, min_lot = _board_and_min_lot(code)
        r = by_code.loc[code] if code in by_code.index else None
        row = {
            "trade_date": data_date,
            "ts_code": code,
            "name": name,
            "board": board,
            "min_lot": min_lot,
            "layer": meta.get("layer", ""),
            "target_weight_pct": meta.get("target_weight_pct"),
            "list_status": meta.get("list_status", ""),
            "buy_zone_low": meta.get("buy_zone_low"),
            "buy_zone_high": meta.get("buy_zone_high"),
        }
        if r is not None:
            for col in (
                "close",
                "ret_60d",
                "bias_ma20",
                "score_pullback_20",
                "score_v2",
                "rank_today_v2",
                "theme_tags",
            ):
                if col in r.index:
                    row[col] = r[col]
        rows.append(row)
    df = pd.DataFrame(rows)
    OUT_LONG_HOLD_CSV.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT_LONG_HOLD_CSV, index=False, encoding="utf-8-sig")
    return OUT_LONG_HOLD_CSV


# 卫星仓 10（与核心 10 合计 20 只 · 单票 ≤3% · 卫星合计 ≤25%）
LONG_HOLD_SATELLITE10: list[tuple[str, str, str, str]] = [
    ("300502.SZ", "新易盛", "L5 模块", "模块锚；与308互补；等640–680"),
    ("002281.SZ", "光迅科技", "L5 模块", "垂直整合；205–218极小底仓"),
    ("300757.SZ", "罗博特科", "L4 耦合", "硅光耦合龙头；等590–620"),
    ("688628.SH", "优利德", "L6 测试", "泛测试；80–88；≤2%"),
    ("600206.SH", "有研新材", "L1 InP", "428对照；预增；27–31"),
    ("688677.SH", "海泰新光", "L3 光学", "精密光学件；138–148"),
    ("300620.SZ", "光库科技", "L3 光器件", "调制器/无源；280–300等回撤"),
    ("002975.SZ", "博杰股份", "L6 检测", "CPO检测；125–135等MA20"),
    ("688498.SH", "源杰科技", "L2 芯片", "价高参照；1240–1320观察"),
    ("002957.SZ", "科瑞技术", "L4 耦合", "贴片/耦合；52–58等回踩"),
]

LONG_HOLD_SATELLITE10_CODES = [c for c, *_ in LONG_HOLD_SATELLITE10]

# 延伸 3 只（观察窗第 21–23 · 算力 PCB / 光纤 / 方邦对照）
LONG_HOLD_EXTENSION3: list[tuple[str, str, str, str]] = [
    ("002384.SZ", "东山精密", "算力PCB延伸", "观察窗；205–225；算力链与CPO分账复盘"),
    ("601869.SH", "长飞光纤", "L3光纤/无源", "观察窗；400–430；等乖离回落再开"),
    ("688020.SH", "方邦股份", "L1 EM屏蔽", "观察窗；140–152；源杰形态对照；≤1.5%"),
]

LONG_HOLD_EXTENSION3_CODES = [c for c, *_ in LONG_HOLD_EXTENSION3]
LONG_HOLD_EXTENSION2 = LONG_HOLD_EXTENSION3  # 兼容
LONG_HOLD_EXTENSION2_CODES = LONG_HOLD_EXTENSION3_CODES

# 核心观察窗 23 = 核心10 + 卫星10（含源杰）+ 延伸3（含方邦）
CORE_WATCH23_CODES = (
    LONG_HOLD_CORE10_CODES + LONG_HOLD_SATELLITE10_CODES + LONG_HOLD_EXTENSION3_CODES
)
CORE_WATCH22_CODES = CORE_WATCH23_CODES  # 兼容旧名
LONG_HOLD_UNIVERSE20_CODES = CORE_WATCH23_CODES

OUT_LONG_HOLD_SATELLITE_CSV = ROOT / "output" / "long_hold_satellite10_snapshot.csv"
OUT_LONG_HOLD_SATELLITE_MD = ROOT / "output" / "long_hold_satellite10.md"
OUT_CORE_WATCH23_CSV = ROOT / "output" / "core_watch23_snapshot.csv"
OUT_CORE_WATCH23_MD = ROOT / "output" / "core_watch23.md"
OUT_CORE_WATCH22_CSV = OUT_CORE_WATCH23_CSV  # 兼容
OUT_CORE_WATCH22_MD = OUT_CORE_WATCH23_MD

# 账户级纪律：80% 围绕 23 只，20% 现金/其它
CORE_WATCH23_DISCIPLINE: dict = {
    "portfolio_watch23_max_pct": 80,
    "portfolio_watch22_max_pct": 80,
    "portfolio_cash_min_pct": 20,
    "core_bucket_max_pct": 60,
    "satellite_bucket_max_pct": 18,
    "extension_bucket_max_pct": 6,
    "single_core_max_pct": 15,
    "single_satellite_max_pct": 3,
    "single_extension_max_pct": 2,
    "core_min_hold_days": 365,
    "satellite_min_hold_days": 90,
    "extension_min_hold_days": 60,
    "max_bias_ma20_new_open": 0.15,
    "min_pullback_score_add": 0.85,
    "rebalance_review_days": 10,
    "stop_loss_type": "structure_only",
}
CORE_WATCH22_DISCIPLINE = CORE_WATCH23_DISCIPLINE  # 兼容

LONG_HOLD_SATELLITE_META: dict[str, dict] = {
    "300502.SZ": {
        "layer": "L5模块",
        "target_weight_pct": 2.5,
        "list_status": "等回踩",
        "buy_zone_low": 640,
        "buy_zone_high": 680,
    },
    "002281.SZ": {
        "layer": "L5模块",
        "target_weight_pct": 2,
        "list_status": "极小底仓",
        "buy_zone_low": 205,
        "buy_zone_high": 218,
    },
    "300757.SZ": {
        "layer": "L4耦合",
        "target_weight_pct": 2,
        "list_status": "等回调",
        "buy_zone_low": 590,
        "buy_zone_high": 620,
    },
    "688628.SH": {
        "layer": "L6测试",
        "target_weight_pct": 2,
        "list_status": "卫星",
        "buy_zone_low": 80,
        "buy_zone_high": 88,
    },
    "600206.SH": {
        "layer": "L1 InP",
        "target_weight_pct": 2,
        "list_status": "对照428",
        "buy_zone_low": 27,
        "buy_zone_high": 31,
    },
    "688677.SH": {
        "layer": "L3光学",
        "target_weight_pct": 2,
        "list_status": "等回踩",
        "buy_zone_low": 138,
        "buy_zone_high": 148,
    },
    "300620.SZ": {
        "layer": "L3光器件",
        "target_weight_pct": 2,
        "list_status": "等回撤",
        "buy_zone_low": 280,
        "buy_zone_high": 300,
    },
    "002975.SZ": {
        "layer": "L6检测",
        "target_weight_pct": 2,
        "list_status": "等MA20",
        "buy_zone_low": 125,
        "buy_zone_high": 135,
    },
    "688498.SH": {
        "layer": "L2芯片",
        "target_weight_pct": 2,
        "list_status": "观察",
        "buy_zone_low": 1240,
        "buy_zone_high": 1320,
    },
    "002957.SZ": {
        "layer": "L4耦合",
        "target_weight_pct": 2,
        "list_status": "过热等回踩",
        "buy_zone_low": 52,
        "buy_zone_high": 58,
    },
}


LONG_HOLD_EXTENSION_META: dict[str, dict] = {
    "002384.SZ": {
        "layer": "算力PCB",
        "watch_tier": "extension",
        "target_weight_pct": 2,
        "list_status": "延伸观察",
        "buy_zone_low": 205,
        "buy_zone_high": 225,
        "min_hold_days": 60,
    },
    "601869.SH": {
        "layer": "L3光纤",
        "watch_tier": "extension",
        "target_weight_pct": 2,
        "list_status": "等回踩",
        "buy_zone_low": 400,
        "buy_zone_high": 430,
        "min_hold_days": 60,
    },
    "688020.SH": {
        "layer": "L1 EM屏蔽",
        "watch_tier": "extension",
        "target_weight_pct": 1.5,
        "list_status": "源杰对照",
        "buy_zone_low": 140,
        "buy_zone_high": 152,
        "min_hold_days": 60,
    },
}


def _all_watch23_meta() -> dict[str, dict]:
    """合并 23 只元数据（含 watch_tier / min_hold_days）。"""
    out: dict[str, dict] = {}
    for code, meta in LONG_HOLD_META.items():
        out[code] = {**meta, "watch_tier": "core", "min_hold_days": CORE_WATCH23_DISCIPLINE["core_min_hold_days"]}
    for code, meta in LONG_HOLD_SATELLITE_META.items():
        out[code] = {
            **meta,
            "watch_tier": "satellite",
            "min_hold_days": CORE_WATCH23_DISCIPLINE["satellite_min_hold_days"],
        }
    for code, meta in LONG_HOLD_EXTENSION_META.items():
        out[code] = {**meta}
    return out


CORE_WATCH23_META = _all_watch23_meta()
CORE_WATCH22_META = CORE_WATCH23_META  # 兼容

SATELLITE_STORAGE_NOTES = [
    (c, n, note) for c, n, _role, note in LONG_HOLD_SATELLITE10
]



def write_long_hold_satellite10_snapshot(all_scores: pd.DataFrame) -> Path | None:
    """刷新卫星仓 10 快照 CSV（daily_core / Web 看板共用）。"""
    if all_scores.empty:
        return None
    snap = attach_stock_names(all_scores.copy())
    by_code = snap.set_index("ts_code", drop=False)
    rows = []
    data_date = ""
    if "trade_date" in snap.columns:
        data_date = str(snap["trade_date"].iloc[0])[:10]
    for code, name, _role, _note in LONG_HOLD_SATELLITE10:
        meta = LONG_HOLD_SATELLITE_META.get(code, {})
        board, min_lot = _board_and_min_lot(code)
        r = by_code.loc[code] if code in by_code.index else None
        row = {
            "trade_date": data_date,
            "ts_code": code,
            "name": name,
            "board": board,
            "min_lot": min_lot,
            "layer": meta.get("layer", ""),
            "target_weight_pct": meta.get("target_weight_pct"),
            "list_status": meta.get("list_status", ""),
            "buy_zone_low": meta.get("buy_zone_low"),
            "buy_zone_high": meta.get("buy_zone_high"),
        }
        if r is not None:
            for col in (
                "close",
                "ret_60d",
                "bias_ma20",
                "score_pullback_20",
                "score_v2",
                "rank_today_v2",
                "theme_tags",
            ):
                if col in r.index:
                    row[col] = r[col]
        rows.append(row)
    df = pd.DataFrame(rows)
    OUT_LONG_HOLD_SATELLITE_CSV.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT_LONG_HOLD_SATELLITE_CSV, index=False, encoding="utf-8-sig")
    return OUT_LONG_HOLD_SATELLITE_CSV


def write_core_watch23_snapshot(all_scores: pd.DataFrame) -> Path | None:
    """刷新核心观察窗 23 只统一快照 CSV。"""
    if all_scores.empty:
        return None
    snap = attach_stock_names(all_scores.copy())
    by_code = snap.set_index("ts_code", drop=False)
    rows = []
    data_date = ""
    if "trade_date" in snap.columns:
        data_date = str(snap["trade_date"].iloc[0])[:10]
    tiers = [
        ("core", LONG_HOLD_CORE10),
        ("satellite", LONG_HOLD_SATELLITE10),
        ("extension", LONG_HOLD_EXTENSION3),
    ]
    meta_map = _all_watch23_meta()
    for tier, stock_list in tiers:
        for code, name, role, note in stock_list:
            meta = meta_map.get(code, {})
            board, min_lot = _board_and_min_lot(code)
            r = by_code.loc[code] if code in by_code.index else None
            row = {
                "trade_date": data_date,
                "watch_tier": tier,
                "ts_code": code,
                "name": name,
                "board": board,
                "min_lot": min_lot,
                "layer": meta.get("layer", role),
                "target_weight_pct": meta.get("target_weight_pct"),
                "min_hold_days": meta.get("min_hold_days"),
                "list_status": meta.get("list_status", ""),
                "buy_zone_low": meta.get("buy_zone_low"),
                "buy_zone_high": meta.get("buy_zone_high"),
                "role_note": note,
            }
            if r is not None:
                for col in (
                    "close",
                    "ret_60d",
                    "bias_ma20",
                    "score_pullback_20",
                    "score_v2",
                    "rank_today_v2",
                    "theme_tags",
                ):
                    if col in r.index:
                        row[col] = r[col]
            rows.append(row)
    df = pd.DataFrame(rows)
    OUT_CORE_WATCH23_CSV.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT_CORE_WATCH23_CSV, index=False, encoding="utf-8-sig")
    return OUT_CORE_WATCH23_CSV


write_core_watch22_snapshot = write_core_watch23_snapshot  # 兼容


def _fmt_rank(v) -> str:
    if pd.isna(v):
        return "—"
    f = float(v)
    return str(int(f)) if f == int(f) else str(f)


def format_long_hold_core10_section(all_scores: pd.DataFrame, data_date: str = "") -> str:
    """长期核心 10 只复盘段（固定名单 + 当日 score 快照）。"""
    if all_scores.empty:
        return "## 核心观察窗 23（CPO/光互连 · 80% 仓位池）\n\n> 无评分数据。\n"

    snap = attach_stock_names(all_scores.copy())
    by_code = snap.set_index("ts_code", drop=False) if "ts_code" in snap.columns else snap

    rows = []
    for code, name, role, note in LONG_HOLD_CORE10:
        r = by_code.loc[code] if code in by_code.index else None
        rank = score = bias = "—"
        if r is not None:
            rank = _fmt_rank(r.get(PRIMARY_RANK_COL) or r.get(LEGACY_V2_RANK_COL))
            sv = r.get(PRIMARY_SCORE_COL) or r.get(LEGACY_V2_SCORE_COL)
            score = f"{float(sv):.2f}" if pd.notna(sv) else "—"
            b = r.get("bias_ma20")
            bias = f"{float(b) * 100:+.1f}%" if pd.notna(b) else "—"
        rows.append(
            {
                "代码": code,
                "名称": name,
                "v3排名": rank,
                "score_v3": score,
                "乖离MA20": bias,
                "角色": role,
                "持有要点": note,
            }
        )
    tbl = pd.DataFrame(rows)

    sat_rows = []
    for code, name, role, note in LONG_HOLD_SATELLITE10:
        r = by_code.loc[code] if code in by_code.index else None
        rank = score = bias = "—"
        if r is not None:
            rank = _fmt_rank(r.get(PRIMARY_RANK_COL) or r.get(LEGACY_V2_RANK_COL))
            sv = r.get(PRIMARY_SCORE_COL) or r.get(LEGACY_V2_SCORE_COL)
            score = f"{float(sv):.2f}" if pd.notna(sv) else "—"
            b = r.get("bias_ma20")
            bias = f"{float(b) * 100:+.1f}%" if pd.notna(b) else "—"
        meta = LONG_HOLD_SATELLITE_META.get(code, {})
        sat_rows.append(
            {
                "代码": code,
                "名称": name,
                "v3排名": rank,
                "score_v3": score,
                "乖离MA20": bias,
                "层级": role,
                "目标%": meta.get("target_weight_pct"),
                "说明": note,
            }
        )
    sat_tbl = pd.DataFrame(sat_rows)
    ext_rows = []
    for code, name, role, note in LONG_HOLD_EXTENSION3:
        meta = LONG_HOLD_EXTENSION_META.get(code, {})
        ext_rows.append(
            {
                "代码": code,
                "名称": name,
                "层级": role,
                "目标%": meta.get("target_weight_pct"),
                "说明": note,
            }
        )
    ext_tbl = pd.DataFrame(ext_rows)
    sat_lines = [
        "",
        "### 卫星仓 10（观察窗第 11–20 只）",
        "",
        sat_tbl.to_markdown(index=False),
        "",
        "### 延伸 3（观察窗第 21–23 只 · 含方邦）",
        "",
        ext_tbl.to_markdown(index=False),
        "",
    ]

    lines = [
        "## 核心观察窗 23（CPO/光互连 · 80% 仓位池）",
        "",
        f"> 数据日：**{data_date or '—'}** | **23 只≤80%仓位** | 详表 `output/core_watch23.md` | "
        "**688≥200股、300/002/600≥100股**",
        "",
        "**纪律**：23只合计≤80%；乖离MA20>15%禁新开；核心≥12月/卫星≥3月/延伸≥60日；10日调仓日只看不换。",
        "",
        "### 核心 10（第 1–10 只）",
        "",
        tbl.to_markdown(index=False),
        "",
        *sat_lines,
        "",
    ]
    return "\n".join(lines)


def format_recap_storage_sections(
    all_scores: pd.DataFrame,
    *,
    scores_path: Path | None = None,
    data_date: str = "",
) -> tuple[str, str]:
    """返回 (存储观察名单段, 长期核心10段)。"""
    storage_df = load_scores_snapshot(scores_path)
    if storage_df.empty and not all_scores.empty:
        storage_df = attach_stock_names(
            all_scores[all_scores["ts_code"].isin(STORAGE_WATCHLIST_CODES)].copy()
        )
    if not data_date and not storage_df.empty and "trade_date" in storage_df.columns:
        data_date = str(storage_df["trade_date"].iloc[0])[:10]
    if not data_date and not all_scores.empty and "trade_date" in all_scores.columns:
        data_date = str(all_scores["trade_date"].iloc[0])[:10]
    write_long_hold_core10_snapshot(all_scores)
    write_long_hold_satellite10_snapshot(all_scores)
    write_core_watch22_snapshot(all_scores)
    return (
        format_storage_watchlist_section(storage_df, data_date),
        "",
    )


if __name__ == "__main__":
    print(write_storage_watchlist_report())
