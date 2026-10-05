# -*- coding: utf-8 -*-
"""
单只/批量产业链审查（LLM 版）：使用 prompts/chain_reviewer_system.md，
对持仓或指定代码输出拆链 + 小票弹性 + 仓位纪律（Markdown + JSON）。

运行前建议已有 signal_demo / trend_fund_matrix（每日全流程 run_v2_signal_daily.command 步骤 3 会自动生成）。

  cd adaptive_factor_search
  python ollama_chain_reviewer.py              # 默认：当前 HOLDINGS 全部
  python ollama_chain_reviewer.py --code 002384.SZ
  python ollama_chain_reviewer.py --top 5      # signal_demo top5 未持仓候选

（已挂入 run_v2_signal_daily.command 步骤 5，仅周三；Ollama 未启动时自动跳过。）

输出：
  output/chain_review/{ts_code}.md
  output/chain_review/_index.md
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests

from universe import STOCK_NAME_MAP
import logging

try:
    from storage_watchlist import CORE_WATCH23_CODES
except ImportError:
    CORE_WATCH23_CODES = []

ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / "output" / "chain_review"
PROMPT_FILE = ROOT / "prompts" / "chain_reviewer_system.md"
INPUT_MATRIX = ROOT / "output" / "trend_fund_matrix.csv"
INPUT_SIGNAL = ROOT / "output" / "signal_demo_all.csv"
INPUT_TOP10 = ROOT / "output" / "signal_demo_top10.csv"
INPUT_CPO_PRIMARY = ROOT / "output" / "signal_demo_cpo_primary.csv"

CPO_THEME_KEYWORDS = ("CPO", "光芯片", "测试", "硅光", "光引擎", "光模块")

OLLAMA_MODEL = "qwen3:14b"
OLLAMA_URL = "http://localhost:11434/api/generate"
REQUEST_TIMEOUT_SEC = 360

JSON_START = "===JSON_START==="
JSON_END = "===JSON_END==="

QUADRANT_LETTER = {
    "A_core_trend_fund": "A",
    "B_trend_strong_fund_mid": "B",
    "C_trend_strong_fund_weak": "C",
    "D_trend_mid_fund_strong": "D",
    "E_trend_low_fund_strong": "E",
    "F_trend_low_fund_weak": "F",
    "G_other": "G",
}


def load_system_prompt() -> str:
    if not PROMPT_FILE.exists():
        raise FileNotFoundError(f"缺少 System Prompt 文件: {PROMPT_FILE}")
    return PROMPT_FILE.read_text(encoding="utf-8").strip()


def ask_ollama(prompt: str, system: str) -> str:
    body = {
        "model": OLLAMA_MODEL,
        "system": system,
        "prompt": prompt,
        "stream": False,
        "think": False,
        "options": {"temperature": 0.3, "num_predict": 3200},
    }
    resp = requests.post(OLLAMA_URL, json=body, timeout=REQUEST_TIMEOUT_SEC)
    resp.raise_for_status()
    text = (resp.json().get("response") or "").strip()
    if not text:
        raise RuntimeError("Ollama 返回空内容")
    return text


def strip_think(text: str) -> str:
    """去掉 qwen3 等模型可能输出的思考块。"""
    open_tag, close_tag = "<think>", "</think>"
    lower = text.lower()
    while open_tag in lower:
        i = lower.find(open_tag)
        j = lower.find(close_tag, i + len(open_tag))
        if j == -1:
            return text[:i].strip()
        text = text[:i] + text[j + len(close_tag) :]
        lower = text.lower()
    return text.strip()


def split_md_json(text: str) -> tuple[str, dict | None]:
    text = strip_think(text)
    if JSON_START in text and JSON_END in text:
        md, rest = text.split(JSON_START, 1)
        js = rest.split(JSON_END, 1)[0].strip()
        try:
            return md.strip(), json.loads(js)
        except json.JSONDecodeError:  # AUDIT-OK: split_md_json 多策略解析：本策略失败静默进入下一策略，最终返回 None 显式表示失败
            pass
    m = re.search(r"\{[\s\S]*\}\s*$", text)
    if m:
        try:
            return text[: m.start()].strip(), json.loads(m.group(0))
        except json.JSONDecodeError:  # AUDIT-OK: 同上：备用正则策略失败后同样返回 None，下游可判
            pass
    return text.strip(), None


def load_matrix_row(ts_code: str) -> dict:
    if not INPUT_MATRIX.exists():
        return {}
    df = pd.read_csv(INPUT_MATRIX)
    row = df[df["ts_code"].astype(str) == ts_code]
    if row.empty:
        return {}
    r = row.iloc[0].to_dict()
    ql = str(r.get("quadrant_label") or "")
    r["quadrant_letter"] = QUADRANT_LETTER.get(ql, "?")
    return r


def load_signal_row(ts_code: str) -> dict:
    if not INPUT_SIGNAL.exists():
        return {}
    df = pd.read_csv(INPUT_SIGNAL)
    row = df[df["ts_code"].astype(str) == ts_code]
    if row.empty:
        return {}
    cols = [
        "ts_code",
        "name",
        "score_v2",
        "ret_60d",
        "score_trend_60",
        "score_pullback_20",
        "rank_today_v2",
    ]
    return {c: row.iloc[0].get(c) for c in cols if c in row.columns}


def default_holdings_codes() -> list[str]:
    try:
        from generate_position_action_plan import HOLDINGS

        return [h["ts_code"] for h in HOLDINGS]
    except ImportError as exc:
        logging.warning("[SILENT-FAIL] HOLDINGS 导入失败，默认持仓列表退化为空: %s", exc)
        return []


def top_candidate_codes(n: int) -> list[str]:
    if not INPUT_TOP10.exists():
        return []
    df = pd.read_csv(INPUT_TOP10).head(n)
    held = set(default_holdings_codes())
    return [c for c in df["ts_code"].astype(str).tolist() if c not in held]


def cpo_primary_theme_codes(n: int = 5) -> list[str]:
    """CPO 主榜中 theme 含 CPO/光芯片/测试 等、且未持仓的前 N 只。"""
    if not INPUT_CPO_PRIMARY.exists():
        return []
    df = pd.read_csv(INPUT_CPO_PRIMARY)
    held = set(default_holdings_codes())
    out: list[str] = []
    for _, row in df.iterrows():
        code = str(row.get("ts_code", ""))
        if not code or code in held:
            continue
        tags = str(row.get("theme_tags") or "")
        if any(k in tags for k in CPO_THEME_KEYWORDS):
            out.append(code)
        if len(out) >= n:
            break
    return out


def weekly_cpo_review_codes() -> list[str]:
    """周三批量：核心 10 + 卫星仓 + CPO 主榜主题候选 Top5（去重）。"""
    codes: list[str] = []
    codes.extend(CORE_WATCH23_CODES)
    codes.extend(cpo_primary_theme_codes(5))
    return list(dict.fromkeys(codes))


def build_user_prompt(ts_code: str, name: str, holding: dict | None) -> str:
    matrix = load_matrix_row(ts_code)
    signal = load_signal_row(ts_code)
    lines = [
        "请对以下标的做产业链审查，严格按 System Prompt 中的 Markdown + JSON 结构输出。",
        "",
        "## 标的",
        f"- ts_code: {ts_code}",
        f"- name: {name or STOCK_NAME_MAP.get(ts_code, '')}",
    ]
    if holding:
        shares = holding.get("shares")
        pct = holding.get("position_pct")
        if shares is not None:
            lines.append(f"- 当前持仓: {shares} 股")
        if pct is not None:
            lines.append(f"- 仓位占比（成本口径）: {pct}%")
    if matrix:
        lines.extend(
            [
                "",
                "## 量化上下文（程序已算，勿重算）",
                f"- score_v2: {matrix.get('score_v2')}",
                f"- fundamental_score: {matrix.get('fundamental_score')}",
                f"- quadrant: {matrix.get('quadrant_letter')} ({matrix.get('quadrant_label')})",
                f"- trend_side / fund_side: {matrix.get('trend_side')} / {matrix.get('fund_side')}",
            ]
        )
    if signal:
        lines.extend(
            [
                f"- ret_60d: {signal.get('ret_60d')}",
                f"- rank_today_v2: {signal.get('rank_today_v2')}",
            ]
        )
    lines.extend(
        [
            "",
            "若公开信息不足，请在证据矩阵中如实标注推断与假设，禁止编造公告或订单。",
            f"生成时间参考: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        ]
    )
    return "\n".join(lines)


def review_one(ts_code: str, system: str, holding: dict | None = None) -> Path:
    name = (holding or {}).get("name") or STOCK_NAME_MAP.get(ts_code, "")
    prompt = build_user_prompt(ts_code, name, holding)
    raw = ask_ollama(prompt, system)
    md, parsed = split_md_json(raw)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUTPUT_DIR / f"{ts_code.replace('.', '_')}.md"
    body = md
    if parsed:
        body += f"\n\n{JSON_START}\n{json.dumps(parsed, ensure_ascii=False, indent=2)}\n{JSON_END}\n"
    out.write_text(body + "\n", encoding="utf-8")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="产业链审查官（Ollama qwen3:14b）")
    parser.add_argument("--code", action="append", help="指定 ts_code，可重复")
    parser.add_argument("--top", type=int, default=0, help="追加 signal top N 未持仓候选")
    parser.add_argument(
        "--weekly-cpo",
        action="store_true",
        help="周三批量：核心观察窗23 + CPO主榜主题Top5",
    )
    args = parser.parse_args()

    system = load_system_prompt()
    holdings_map: dict[str, dict] = {}
    try:
        from generate_position_action_plan import HOLDINGS

        for h in HOLDINGS:
            holdings_map[h["ts_code"]] = h
    except ImportError as exc:
        logging.warning("[SILENT-FAIL] HOLDINGS 导入失败，holdings_map 退化为空: %s", exc)
        pass

    codes: list[str] = []
    if args.weekly_cpo:
        codes.extend(weekly_cpo_review_codes())
    if args.code:
        codes.extend(args.code)
    elif not args.weekly_cpo:
        codes.extend(default_holdings_codes())
    if args.top > 0:
        codes.extend(top_candidate_codes(args.top))
    codes = list(dict.fromkeys(codes))
    if not codes:
        print("无待审查代码。请更新 HOLDINGS 或使用 --code")
        return

    print(f"ollama_chain_reviewer.py | model={OLLAMA_MODEL} | n={len(codes)}")
    index_lines = [f"# 产业链审查索引\n\n生成: {datetime.now().isoformat(timespec='seconds')}\n"]
    for code in codes:
        print(f"  → {code} ...")
        try:
            path = review_one(code, system, holdings_map.get(code))
            index_lines.append(f"- [{code}]({path.name})")
            print(f"     ok → {path}")
        except Exception as e:
            index_lines.append(f"- {code} **失败**: {e}")
            print(f"     fail: {e}")

    index_path = OUTPUT_DIR / "_index.md"
    index_path.write_text("\n".join(index_lines) + "\n", encoding="utf-8")
    print(f"索引 → {index_path}")


if __name__ == "__main__":
    main()
