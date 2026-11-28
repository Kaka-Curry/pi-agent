# -*- coding: utf-8 -*-
"""读取 output/ 与 universe，供 Streamlit 展示。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scoring_config import (
    LEGACY_V2_RANK_COL,
    LEGACY_V2_SCORE_COL,
    PRIMARY_RANK_COL,
    PRIMARY_SCORE_COL,
)
OUTPUT = ROOT / "output"
RECAP_DIR = OUTPUT / "recap"



def resolve_score_col(df: pd.DataFrame) -> str:
    if not df.empty and PRIMARY_SCORE_COL in df.columns:
        return PRIMARY_SCORE_COL
    return LEGACY_V2_SCORE_COL


def resolve_rank_col(df: pd.DataFrame) -> str:
    if not df.empty and PRIMARY_RANK_COL in df.columns:
        return PRIMARY_RANK_COL
    return LEGACY_V2_RANK_COL


def top10_display_columns(df: pd.DataFrame) -> list[str]:
    score = resolve_score_col(df)
    rank = resolve_rank_col(df)
    cols = ["ts_code", "name", "theme_tags", "close", score, rank]
    return [c for c in cols if c in df.columns]


def pool_sort_columns(df: pd.DataFrame) -> list[str]:
    score = resolve_score_col(df)
    rank = resolve_rank_col(df)
    out = [rank, score]
    if "close" in df.columns:
        out.append("close")
    return [c for c in out if c in df.columns]


def normalize_query(q: str) -> str:
    q = (q or "").strip().upper()
    if not q:
        return ""
    if re.fullmatch(r"\d{6}", q):
        return f"{q}.SH" if q.startswith("6") else f"{q}.SZ"
    if "." not in q and len(q) == 6:
        return f"{q}.SH" if q.startswith("6") else f"{q}.SZ"
    return q


def latest_recap_path() -> Path | None:
    """优先 output/daily_recap_*.md，其次 output/recap/daily_recap_*.md。"""
    root_files = sorted(OUTPUT.glob("daily_recap_*.md"), reverse=True)
    if root_files:
        return root_files[0]
    files = sorted(RECAP_DIR.glob("daily_recap_*.md"), reverse=True)
    return files[0] if files else None


def load_all_scores() -> pd.DataFrame:
    path = OUTPUT / "signal_demo_all.csv"
    if not path.exists():
        return pd.DataFrame()
    from universe import attach_stock_names

    return attach_stock_names(pd.read_csv(path))


def load_top10() -> pd.DataFrame:
    path = OUTPUT / "signal_demo_top10.csv"
    if not path.exists():
        return pd.DataFrame()
    from universe import attach_stock_names

    return attach_stock_names(pd.read_csv(path))


def lookup_stock(query: str, all_df: pd.DataFrame) -> pd.DataFrame:
    if all_df.empty or not query:
        return pd.DataFrame()
    q = query.strip()
    code = normalize_query(q)
    mask = all_df["ts_code"].astype(str).str.upper() == code
    if not mask.any() and "name" in all_df.columns:
        mask = all_df["name"].astype(str).str.contains(q, case=False, na=False)
    return all_df.loc[mask].head(5)


def extract_md_section(md: str, heading: str) -> str:
    """提取 ## heading 到下一同级 ## 之间的内容。"""
    pattern = rf"(?m)^## {re.escape(heading)}\s*\n(.*?)(?=^## |\Z)"
    m = re.search(pattern, md, re.DOTALL)
    return m.group(1).strip() if m else ""


def data_as_of(all_df: pd.DataFrame) -> str:
    if all_df.empty or "trade_date" not in all_df.columns:
        return "—"
    return str(all_df["trade_date"].iloc[0])[:10]


def tomorrow_plan_path() -> Path:
    return OUTPUT / "tomorrow_position_action_plan.md"


def pipeline_exit_ok(log_lines: list[str]) -> bool:
    """子进程流式日志中是否全部为 exit code 0。"""
    codes: list[int] = []
    for line in log_lines:
        m = re.search(r"\[exit code (-?\d+)\]", line)
        if m:
            codes.append(int(m.group(1)))
    return bool(codes) and all(c == 0 for c in codes)


RECAP_DISPLAY_SECTIONS = (
    "大盘择时（沪深300 × MA250）",
    "Top 10（可评分池）",
    "VeighNa CTA（样本内 · 按标的）",
    "实盘持仓（止盈止损 · 操作建议）",
    "明日检查",
)

RECAP_DISPLAY_SECTIONS_FULL = RECAP_DISPLAY_SECTIONS + (
    "推荐记忆（Top10 胜率 · 自动调整）",
    "C 策略指引（主线+设备 · 择时 · 分批）",
)

DUAL_RANKING_MD = OUTPUT / "v3_dual_ranking_daily.md"
DUAL_RANKING_CSV = OUTPUT / "v3_dual_ranking_daily.csv"


def load_dual_ranking_md() -> str:
    if not DUAL_RANKING_MD.is_file():
        return ""
    return DUAL_RANKING_MD.read_text(encoding="utf-8")


def load_dual_ranking_csv() -> pd.DataFrame:
    if not DUAL_RANKING_CSV.is_file():
        return pd.DataFrame()
    return pd.read_csv(DUAL_RANKING_CSV)


def dual_ranking_display_columns(df: pd.DataFrame) -> list[str]:
    cols = [
        "section",
        "ts_code",
        "name",
        "baseline_rank",
        "breakout_rank",
        "score_v3",
        "breakout_score",
        "serenity_display",
        "crowd_display",
        "rotation_display",
        "suggested_action_hint",
        "breakout_candidate_flag",
        "inertia_risk_flag",
    ]
    return [c for c in cols if c in df.columns]


def dual_ranking_summary_from_csv(df: pd.DataFrame) -> dict:
    if df.empty:
        return {}
    inter = df[df["section"] == "intersection"] if "section" in df.columns else pd.DataFrame()
    macro = str(df["macro_regime_flag"].iloc[0]) if "macro_regime_flag" in df.columns else ""
    trading = str(df["trading_regime"].iloc[0]) if "trading_regime" in df.columns else ""
    return {
        "overlap": int((df["section"] == "intersection").sum()) if "section" in df.columns else 0,
        "baseline_only": int((df["section"] == "baseline_only").sum()) if "section" in df.columns else 0,
        "breakout_only": int((df["section"] == "breakout_only").sum()) if "section" in df.columns else 0,
        "macro_regime_flag": macro,
        "trading_regime": trading,
    }

def latest_scanner_csv(kind: str) -> pd.DataFrame:
    """kind: breakout | pullback → 最新 scanner CSV。"""
    prefix = f"scanner_{kind}_"
    candidates: list[Path] = []
    for base in (OUTPUT, OUTPUT / "_archive" / "root"):
        if base.is_dir():
            candidates.extend(base.glob(f"{prefix}*.csv"))
    if not candidates:
        return pd.DataFrame()
    latest = max(candidates, key=lambda p: p.stat().st_mtime)
    df = pd.read_csv(latest)
    from universe import attach_stock_names

    if "ts_code" in df.columns:
        df = attach_stock_names(df)
    df.attrs["source_path"] = str(latest.name)
    return df


def load_position_plan_overview_line() -> str:
    path = tomorrow_plan_path()
    if not path.is_file():
        return ""
    md = path.read_text(encoding="utf-8")
    for line in md.splitlines():
        if "明日操作建议基调" in line or "整体风格" in line:
            return line.strip("- ").strip()
    return ""


def github_ai_trader_lens_json_path() -> Path:
    return OUTPUT / "github_ai_trader_lens.json"


def github_ai_trader_lens_md_path() -> Path:
    return OUTPUT / "github_ai_trader_lens.md"

