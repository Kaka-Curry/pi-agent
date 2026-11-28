# -*- coding: utf-8 -*-
"""将 VeighNa 批量回测最优策略表同步到 adaptive_factor_search/output。"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
STOCK_ROOT = ROOT.parent
VEIGHNA_BEST = STOCK_ROOT / ".claude" / "output" / "strategy_best_per_symbol.csv"
CTA_OUTPUT = ROOT / "output" / "cta_strategy_best.csv"


def vt_symbol_to_ts_code(symbol: str) -> str:
    s = str(symbol).strip().upper()
    if s.endswith(".SSE"):
        return s.replace(".SSE", ".SH")
    if s.endswith(".SZSE"):
        return s.replace(".SZSE", ".SZ")
    if s.endswith(".BSE"):
        return s.replace(".BSE", ".BJ")
    if len(s) == 6 and s.isdigit():
        if s.startswith("6"):
            return f"{s}.SH"
        if s.startswith(("0", "3")):
            return f"{s}.SZ"
        if s.startswith(("4", "8")):
            return f"{s}.BJ"
    return s


def sync_cta_csv() -> Path | None:
    if not VEIGHNA_BEST.exists():
        print(f"未找到 VeighNa 最优策略表: {VEIGHNA_BEST}")
        return None
    CTA_OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    df = pd.read_csv(VEIGHNA_BEST)
    if "symbol" in df.columns:
        df["ts_code"] = df["symbol"].map(vt_symbol_to_ts_code)
    df.to_csv(CTA_OUTPUT, index=False, encoding="utf-8-sig")
    print(f"已同步 CTA 表 -> {CTA_OUTPUT} ({len(df)} 行)")
    return CTA_OUTPUT


def load_cta_lookup() -> dict[str, dict]:
    if not CTA_OUTPUT.exists() and VEIGHNA_BEST.exists():
        sync_cta_csv()
    if not CTA_OUTPUT.exists():
        return {}
    df = pd.read_csv(CTA_OUTPUT)
    lookup: dict[str, dict] = {}
    for _, row in df.iterrows():
        ts = row.get("ts_code")
        if pd.isna(ts):
            ts = vt_symbol_to_ts_code(str(row.get("symbol", "")))
        ts = str(ts).strip().upper()
        lookup[ts] = row.to_dict()
    return lookup


def _cta_status_line() -> str:
    from datetime import datetime

    if VEIGHNA_BEST.exists():
        mtime = datetime.fromtimestamp(VEIGHNA_BEST.stat().st_mtime)
        age_h = (datetime.now() - mtime).total_seconds() / 3600
        rel = ".claude/output/strategy_best_per_symbol.csv"
        return (
            f"> VeighNa 源表：`{rel}` "
            f"（更新 {mtime.strftime('%Y-%m-%d %H:%M')}，约 {age_h:.0f} 小时前）"
        )
    return "> VeighNa 源表：未找到（可设 `RUN_VEIGHNA=1` 强制回测）"


def format_holdings_cta_table() -> str:
    try:
        from holdings_config import HOLDINGS
        from universe import STOCK_NAME_MAP
    except ImportError:
        return ""

    lookup = load_cta_lookup()
    if not lookup:
        return "（无 CTA 数据，请先完成 VeighNa 步骤）"

    lines = [
        "### 实盘持仓 · 样本内最优 CTA",
        "",
        "| 代码 | 名称 | 最优策略 | Sharpe | 样本内收益 | 交易次数 |",
        "|------|------|----------|--------|------------|----------|",
    ]
    for h in HOLDINGS:
        code = str(h["ts_code"]).strip().upper()
        name = h.get("name") or STOCK_NAME_MAP.get(code, "")
        row = lookup.get(code)
        if not row:
            lines.append(f"| {code} | {name} | — | — | — | — |")
            continue
        strat = row.get("best_strategy", "—")
        sh = row.get("sharpe_ratio")
        sh_s = f"{float(sh):.2f}" if sh is not None and pd.notna(sh) else "—"
        ret = row.get("total_return")
        ret_s = f"{float(ret):.2%}" if ret is not None and pd.notna(ret) else "—"
        tc = row.get("trade_count")
        tc_s = str(int(tc)) if tc is not None and pd.notna(tc) else "—"
        lines.append(f"| {code} | {name} | {strat} | {sh_s} | {ret_s} | {tc_s} |")
    return "\n".join(lines)


def format_cta_recap_section() -> str:
    parts = [_cta_status_line(), ""]
    holdings_blk = format_holdings_cta_table()
    if holdings_blk:
        parts.extend([holdings_blk, ""])

    if not CTA_OUTPUT.exists():
        if VEIGHNA_BEST.exists():
            sync_cta_csv()
        else:
            parts.append(
                "（未运行 VeighNa 回测。设置 `RUN_VEIGHNA=1`；"
                "产物：`.claude/output/strategy_best_per_symbol.csv`）"
            )
            return "\n".join(parts)
    df = pd.read_csv(CTA_OUTPUT)
    if df.empty:
        parts.append("（CTA 表为空）")
        return "\n".join(parts)
    cols = [
        c
        for c in [
            "ts_code",
            "best_strategy",
            "sharpe_ratio",
            "total_return",
            "trade_count",
        ]
        if c in df.columns
    ]
    view = df[cols].head(20).copy()
    if "total_return" in view.columns:
        view["total_return"] = view["total_return"].map(
            lambda x: f"{float(x):.2%}" if pd.notna(x) else "—"
        )
    if "sharpe_ratio" in view.columns:
        view["sharpe_ratio"] = view["sharpe_ratio"].map(
            lambda x: f"{float(x):.2f}" if pd.notna(x) else "—"
        )
    parts.extend(
        [
            "### 股票池 · 样本内最优（前 20）",
            "",
            f"> 同步表：`output/cta_strategy_best.csv`（共 {len(df)} 只）",
            "",
            "| " + " | ".join(view.columns) + " |",
            "| " + " | ".join(["---"] * len(view.columns)) + " |",
        ]
    )
    for row in view.itertuples(index=False):
        parts.append("| " + " | ".join(str(v) for v in row) + " |")
    return "\n".join(parts)

if __name__ == "__main__":
    sync_cta_csv()
