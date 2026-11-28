# -*- coding: utf-8 -*-
"""
本机外部系统透镜（audit-only，不参与 score_v3 / Top10）。

对照：
  - StockScanner results（RPS / Alpha / BEST_BUY）
  - stock-analysis-core/results.csv（技术复合信号）
  - 运行时：Ollama / Hermes / OpenClaw / Grok CLI

运行：
  python feedback/external_systems_lens.py

输出：
  output/external_systems_lens.json
  output/external_systems_lens.md
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

HOME = Path.home()
OUTPUT = ROOT / "output"
OUT_JSON = OUTPUT / "external_systems_lens.json"
OUT_MD = OUTPUT / "external_systems_lens.md"
TOP10_CSV = OUTPUT / "signal_demo_top10.csv"

STOCK_SCANNER = HOME / "Documents" / "trae_projects" / "StockScanner" / "results"
CORE_RESULTS = HOME / "stock-analysis-core" / "results.csv"

SCANNER_FILES = [
    "BEST_BUY_REPORT.csv",
    "Alpha_Selection_Live.csv",
    "Alpha_Multi_Factor_V52_Selection.csv",
    "RPS_Full_Market_Report.csv",
]


def _port_open(host: str, port: int, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _which(cmd: str) -> str | None:
    from shutil import which

    return which(cmd)


def _load_csv(path: Path) -> pd.DataFrame:
    if not path.is_file():
        return pd.DataFrame()
    try:
        return pd.read_csv(path, encoding="utf-8-sig")
    except Exception:
        try:
            return pd.read_csv(path)
        except Exception:
            return pd.DataFrame()


STALE_AFTER_DAYS = 30


def _file_meta(path: Path) -> dict[str, Any]:
    """返回文件的 mtime 与过期天数（stale_days）；不存在时为 None。"""
    if not path.is_file():
        return {"mtime": None, "stale_days": None}
    mt = datetime.fromtimestamp(path.stat().st_mtime).astimezone()
    age = (datetime.now().astimezone() - mt).days
    return {"mtime": mt.isoformat(timespec="seconds"), "stale_days": age}


def _norm_code(val: Any) -> str:
    s = str(val or "").strip().upper()
    if not s or s == "NAN":
        return ""
    if "." in s:
        return s
    if s.isdigit() and len(s) == 6:
        if s.startswith(("5", "6", "9")):
            return f"{s}.SH"
        return f"{s}.SZ"
    return s


def _codes_from_df(df: pd.DataFrame) -> set[str]:
    if df.empty:
        return set()
    for col in ("ts_code", "symbol", "code", "股票代码", "代码"):
        if col in df.columns:
            return {_norm_code(x) for x in df[col].dropna()} - {""}
    return set()


def _runtime_status() -> dict[str, Any]:
    grok = _which("grok") or str(HOME / ".grok" / "bin" / "grok")
    grok_ok = Path(grok).is_file() if grok else False
    grok_ver = ""
    if grok_ok:
        try:
            grok_ver = subprocess.check_output(
                [grok, "--version"], text=True, timeout=5
            ).strip()
        except Exception as exc:
            grok_ver = f"error: {exc}"
    ollama_models: list[str] = []
    try:
        out = subprocess.check_output(["ollama", "list"], text=True, timeout=8)
        for line in out.splitlines()[1:]:
            name = line.split()[0] if line.strip() else ""
            if name:
                ollama_models.append(name)
    except Exception:
        pass
    return {
        "ollama": {
            "up": _port_open("127.0.0.1", 11434),
            "models": ollama_models,
            "default_for_stock": os.environ.get("OLLAMA_MODEL", "qwen3:14b"),
        },
        "hermes_gateway": {"up": _port_open("127.0.0.1", 8642)},
        "openclaw": {
            "up_18789": _port_open("127.0.0.1", 18789),
            "up_3333": _port_open("127.0.0.1", 3333),
        },
        "grok_build": {
            "installed": grok_ok,
            "path": grok if grok_ok else None,
            "version": grok_ver,
            "config": str(HOME / ".grok" / "config.toml"),
        },
        "sibling_projects": {
            "a_stock_analysis": (HOME / "a_stock_analysis").is_dir(),
            "stock_analysis_core": (HOME / "stock-analysis-core").is_dir(),
            "trading_agents": (HOME / "TradingAgents").is_dir(),
            "stock_scanner": STOCK_SCANNER.is_dir(),
            "kronos": (HOME / "Kronos").is_dir(),
            "ai_trader": (HOME / "AI trader").is_dir(),
        },
    }


def _scanner_overlap(top10: set[str]) -> dict[str, Any]:
    blocks: list[dict[str, Any]] = []
    for name in SCANNER_FILES:
        path = STOCK_SCANNER / name
        df = _load_csv(path)
        codes = _codes_from_df(df)
        hit = sorted(top10 & codes)
        blocks.append(
            {
                "file": name,
                "exists": path.is_file(),
                "rows": int(len(df)),
                "universe": len(codes),
                "overlap_with_top10": hit,
                "overlap_n": len(hit),
                **_file_meta(path),
            }
        )
    return {"root": str(STOCK_SCANNER), "files": blocks}


def _core_overlap(top10: set[str]) -> dict[str, Any]:
    df = _load_csv(CORE_RESULTS)
    if df.empty:
        return {"exists": CORE_RESULTS.is_file(), "path": str(CORE_RESULTS), "overlap": []}
    codes = _codes_from_df(df)
    sub = df.copy()
    if "symbol" in sub.columns:
        sub["_code"] = sub["symbol"].map(_norm_code)
    else:
        sub["_code"] = ""
    hits = []
    for code in sorted(top10 & codes):
        row = sub[sub["_code"] == code]
        if row.empty:
            continue
        r = row.iloc[0]
        def _f(key: str) -> float:
            v = pd.to_numeric(r.get(key), errors="coerce")
            if pd.isna(v):
                return 0.0
            return float(v)

        hits.append(
            {
                "ts_code": code,
                "overall_signal": _f("overall_signal"),
                "volume_breakout": _f("volume_breakout"),
                "macd_crossover": _f("macd_crossover"),
                "data_date": str(r.get("data_date") or ""),
            }
        )
    return {
        "exists": True,
        "path": str(CORE_RESULTS),
        "rows": int(len(df)),
        "overlap": hits,
        "overlap_n": len(hits),
        **_file_meta(CORE_RESULTS),
    }


def _render_md(payload: dict[str, Any]) -> str:
    rt = payload["runtime"]
    lines = [
        "# 外部系统透镜（audit-only）",
        "",
        f"- 生成时间：{payload['generated_at']}",
        f"- Top10 样本：{payload['top10_n']} 只",
        "",
        "## 运行时",
        f"- Ollama `:11434`：{'UP' if rt['ollama']['up'] else 'DOWN'} · 模型 {', '.join(rt['ollama']['models'][:6]) or '—'}",
        f"- Hermes `:8642`：{'UP' if rt['hermes_gateway']['up'] else 'DOWN'}",
        f"- OpenClaw：18789={'UP' if rt['openclaw']['up_18789'] else 'DOWN'} · 3333={'UP' if rt['openclaw']['up_3333'] else 'DOWN'}",
        f"- Grok Build：{'已安装 ' + (rt['grok_build']['version'] or '') if rt['grok_build']['installed'] else '未安装'}",
        "",
        "## StockScanner ∩ Top10",
    ]
    for f in payload["stock_scanner"]["files"]:
        status = "✓" if f["exists"] else "✗"
        stale = (
            f" ⚠️ 过期 {f['stale_days']} 天（交集仅供参考）"
            if (f.get("stale_days") or 0) > STALE_AFTER_DAYS
            else ""
        )
        lines.append(
            f"- {status} `{f['file']}`{stale} · 交集 {f['overlap_n']} · {', '.join(f['overlap_with_top10']) or '无'}"
        )
    lines.extend(["", "## stock-analysis-core ∩ Top10"])
    core = payload["stock_analysis_core"]
    if not core.get("exists"):
        lines.append("- 无 results.csv")
    else:
        core_stale = (
            f" ⚠️ 过期 {core.get('stale_days')} 天（交集仅供参考）"
            if (core.get("stale_days") or 0) > STALE_AFTER_DAYS
            else ""
        )
        lines.append(f"- 文件行数 {core.get('rows', 0)} · 交集 {core.get('overlap_n', 0)}{core_stale}")
        for h in core.get("overlap") or []:
            lines.append(
                f"  - {h['ts_code']}: overall={h['overall_signal']} "
                f"vol_break={h['volume_breakout']} macd={h['macd_crossover']} ({h['data_date']})"
            )
    lines.extend(
        [
            "",
            "## 纪律",
            "- 本报告不改 score_v3 / 持仓计划。",
            "- 交集仅作交叉验证；冲突时以生产主分为准。",
            "- 系统地图见仓库根目录 `SYSTEMS.md`。",
            "- 可选：`bash scripts/run_grok_stock_review.sh`",
        ]
    )
    return "\n".join(lines) + "\n"


def main() -> int:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    top_df = _load_csv(TOP10_CSV)
    top10 = _codes_from_df(top_df)
    payload: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "top10_n": len(top10),
        "top10": sorted(top10),
        "runtime": _runtime_status(),
        "stock_scanner": _scanner_overlap(top10),
        "stock_analysis_core": _core_overlap(top10),
        "audit_only": True,
        "primary_score": "score_v3",
    }
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.write_text(_render_md(payload), encoding="utf-8")
    print(f"wrote {OUT_MD}")
    print(f"wrote {OUT_JSON}")
    print(
        f"Top10={len(top10)} · core overlap="
        f"{payload['stock_analysis_core'].get('overlap_n', 0)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
