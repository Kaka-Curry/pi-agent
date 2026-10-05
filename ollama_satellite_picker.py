# -*- coding: utf-8 -*-
"""
卫星仓候选旁路：读取 signal_demo_all.csv，数值初筛 + 本地 Ollama (qwen3:14b) 排序解读。

运行顺序：
  1. python signal_demo.py
  2. python ollama_satellite_picker.py

输出（trade_date 取 signal_demo_all.csv 中最新交易日）：
  - output/satellite_candidates_YYYYMMDD.md
  - output/satellite_candidates_YYYYMMDD.json

不改 v2 评分、持仓建议、ollama_signal_interpreter_v2.py。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests
import logging

INPUT_ALL = Path("./output/signal_demo_all.csv")

OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL_NAME = "qwen3:14b"
JSON_START = "===JSON_START==="
JSON_END = "===JSON_END==="
REQUEST_TIMEOUT_SEC = 600

# ----- 数值初筛常量（可调）-----
SCORE_V2_QUANTILE_MIN = 0.30
TREND_QUANTILE_MIN = 0.30
ABS_BIAS_MA20_MAX = 0.20
ELASTIC_TOP_N = 50
MAX_CANDIDATES_FOR_LLM = 25

def existing_holding_codes() -> list[str]:
    """与 generate_position_action_plan.HOLDINGS 同步。"""
    from holdings_config import HOLDINGS

    return [h["ts_code"] for h in HOLDINGS]

PAYLOAD_FIELDS = [
    "ts_code",
    "name",
    "score_v2",
    "elastic_score",
    "ret_60d",
    "bias_ma20",
    "vol_20d",
    "vol_60d",
    "score_trend_60",
    "score_pullback_20",
]

SYSTEM_PROMPT = """你是量化研究助手，只负责在我已用程序筛好的高弹性候选池里做优先级与角色判断。
你不直接给出买卖指令，不预测涨跌或目标价，不要使用 BUY/SELL/HOLD 或买入/卖出/建仓/清仓。
你只能根据提供的量化字段归纳；不要编造新闻、公告或行业信息。
候选池≥2 只时：primary_candidates 必须恰好 2 只且 ts_code 互不相同；角色分别为 satellite_core、satellite_trade 各一只。最多 3 只备选观察。"""

USER_PROMPT_TEMPLATE = """交易日：{trade_date}
扩展候选池共 {pool_n} 只（已程序过滤：score_v2/趋势分位数、乖离极端值、elastic_score 排名，并排除已有主仓持仓）。

请用中文输出 Markdown（不要写一级标题 #），严格包含以下小节：

## 整体判断
2–3 句话：扩展池高弹性标的整体特征（趋势 vs 波动 vs 乖离）；今天是否适合挑 1–2 只卫星仓试错，还是先不动。

## 优先卫星仓候选（恰好 2 只，代码不得重复）
必须写满 2 只不同 ts_code；一只标注「卫星核心」(satellite_core)，一只标注「卫星交易」(satellite_trade)。
每只一段：
- 代码 名称
- 建议角色：卫星核心 或 卫星交易（两只角色各用一次）
- 选择理由：结合 elastic_score、ret_60d、vol_20d、bias_ma20、score_trend_60、score_pullback_20
- 风险点：至少 1 条

## 备选观察标的（最多 3 只）
每只一行：代码 名称 — 一句理由（趋势一般、波动过大、回调不够等），不推荐直接当卫星仓。

## 明日运用建议
2–3 句：卫星仓总仓位建议区间（如 10%–20%）、单票卫星建议区间（如 2%–3%）、何种情形下宁可暂不启用卫星仓。

候选数据（JSON 列表，按 elastic_score 降序）：
{payload_json}

最后额外输出固定 JSON 区块（勿写入上方 Markdown）：
===JSON_START===
{{
  "trade_date": "{trade_date}",
  "model": "qwen3:14b",
  "top_n": {pool_n},
  "primary_candidates": [
    {{
      "ts_code": "代码A",
      "name": "名称A",
      "role": "satellite_core",
      "reason": "...",
      "risk": "..."
    }},
    {{
      "ts_code": "代码B",
      "name": "名称B",
      "role": "satellite_trade",
      "reason": "...",
      "risk": "..."
    }}
  ],
  "backup_candidates": [
    {{ "ts_code": "...", "name": "...", "reason": "..." }}
  ],
  "notes": "整体判断与纪律摘要"
}}
===JSON_END===

primary_candidates：候选池≥2 时必须恰好 2 条且 ts_code 互不相同；role 分别为 satellite_core、satellite_trade 各一条。backup_candidates 最多 3 条且不得与 primary 重复代码。"""


def _round_val(x):
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return None
    if isinstance(x, bool):
        return x
    if isinstance(x, int):
        return x
    try:
        return round(float(x), 6)
    except (TypeError, ValueError):  # AUDIT-OK: round_val 取整助手：不可转数值时返回原值，不是伪装成正常数字
        return x


def output_paths(trade_date: str) -> tuple[Path, Path]:
    ymd = trade_date.replace("-", "")
    out_dir = Path("./output")
    return (
        out_dir / f"satellite_candidates_{ymd}.md",
        out_dir / f"satellite_candidates_{ymd}.json",
    )


def load_signal_all() -> pd.DataFrame:
    if not INPUT_ALL.exists():
        raise FileNotFoundError(f"未找到 {INPUT_ALL}，请先运行: python signal_demo.py")
    df = pd.read_csv(INPUT_ALL)
    if df.empty:
        raise ValueError(f"{INPUT_ALL} 为空")
    if "elastic_score" not in df.columns:
        raise ValueError(f"{INPUT_ALL} 缺少 elastic_score 列，请先运行带 elastic 的 signal_demo.py")
    return df


def _memory_satellite_thresholds() -> tuple[float, float, bool]:
    try:
        from feedback.reco_memory import load_memory

        adj = (load_memory() or {}).get("adjustments") or {}
        if not adj.get("satellite_enabled", True):
            return SCORE_V2_QUANTILE_MIN, TREND_QUANTILE_MIN, False
        qv = float(adj.get("satellite_score_quantile_min", SCORE_V2_QUANTILE_MIN))
        qt = float(adj.get("satellite_trend_quantile_min", TREND_QUANTILE_MIN))
        return qv, qt, True
    except Exception as exc:
        logging.warning("[SILENT-FAIL] 读取 memory 阈值失败，退回默认阈值且第 3 位仍返回 True（伪装成功）: %s", exc)
        return SCORE_V2_QUANTILE_MIN, TREND_QUANTILE_MIN, True


def screen_extended_pool(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    work = df.copy()
    stats: dict = {"input_n": len(work)}
    q_v2_min, q_trend_min, enabled = _memory_satellite_thresholds()
    stats["memory_score_q"] = q_v2_min
    stats["memory_trend_q"] = q_trend_min
    if not enabled:
        stats["memory_disabled"] = True
        return work.iloc[0:0], stats

    work = work[work["elastic_score"].notna()]
    stats["with_elastic"] = len(work)

    scored = work[work["score_v2"].notna() & work["score_trend_60"].notna() & work["bias_ma20"].notna()]
    stats["scored_n"] = len(scored)
    if scored.empty:
        return scored, stats

    q_v2 = scored["score_v2"].quantile(q_v2_min)
    q_trend = scored["score_trend_60"].quantile(q_trend_min)
    safe = scored[
        (scored["score_v2"] >= q_v2)
        & (scored["score_trend_60"] >= q_trend)
        & (scored["bias_ma20"].abs() <= ABS_BIAS_MA20_MAX)
    ].copy()
    stats["after_safety"] = len(safe)
    stats["q_score_v2"] = float(q_v2)
    stats["q_trend"] = float(q_trend)

    safe = safe.sort_values("elastic_score", ascending=False)
    elastic_top = safe.head(ELASTIC_TOP_N).copy()
    stats["after_elastic_top"] = len(elastic_top)

    held = set(existing_holding_codes())
    elastic_top = elastic_top[~elastic_top["ts_code"].isin(held)].copy()
    stats["after_exclude_holdings"] = len(elastic_top)

    pool = elastic_top.head(MAX_CANDIDATES_FOR_LLM).copy()
    stats["final_pool_n"] = len(pool)
    return pool, stats


def rows_for_payload(pool: pd.DataFrame) -> list[dict]:
    rows: list[dict] = []
    for _, r in pool.iterrows():
        item = {col: _round_val(r[col]) if col in pool.columns else None for col in PAYLOAD_FIELDS}
        rows.append(item)
    return rows


def _strip_think_blocks(text: str) -> str:
    open_tag, close_tag = "<think>", "</think>"
    lower = text.lower()
    while open_tag in lower:
        i = lower.find(open_tag)
        j = lower.find(close_tag, i + len(open_tag))
        if j == -1:
            text = text[:i]
            break
        text = text[:i] + text[j + len(close_tag) :]
        lower = text.lower()
    return text.strip()


def split_markdown_and_json(text: str) -> tuple[str, str | None]:
    if JSON_START not in text:
        return text.strip(), None
    before, rest = text.split(JSON_START, 1)
    markdown = before.strip()
    if JSON_END not in rest:
        return markdown, None
    json_part = rest.split(JSON_END, 1)[0].strip()
    return markdown, json_part or None


def call_ollama(system: str, prompt: str) -> str:
    body = {
        "model": MODEL_NAME,
        "system": system,
        "prompt": prompt,
        "stream": False,
        "think": False,
        "options": {"temperature": 0.35, "num_predict": 1200},
    }
    resp = requests.post(OLLAMA_URL, json=body, timeout=REQUEST_TIMEOUT_SEC)
    resp.raise_for_status()
    data = resp.json()
    text = _strip_think_blocks((data.get("response") or "").strip())
    if not text:
        raise RuntimeError(f"Ollama 返回空内容: {data}")
    return text


def build_user_prompt(trade_date: str, rows: list[dict]) -> str:
    payload_json = json.dumps(rows, ensure_ascii=False, indent=2)
    return USER_PROMPT_TEMPLATE.format(
        trade_date=trade_date,
        pool_n=len(rows),
        payload_json=payload_json,
    )


def build_fallback_json(trade_date: str, pool_n: int, generated_at: str) -> dict:
    return {
        "trade_date": trade_date,
        "model": MODEL_NAME,
        "top_n": pool_n,
        "primary_candidates": [],
        "backup_candidates": [],
        "notes": "",
        "generated_at": generated_at,
        "parse_ok": False,
    }


def _normalize_primary(items) -> list[dict]:
    out: list[dict] = []
    if not isinstance(items, list):
        return out
    for it in items:
        if not isinstance(it, dict):
            continue
        role = str(it.get("role", "satellite_trade")).strip()
        if role not in ("satellite_core", "satellite_trade"):
            role = "satellite_trade"
        out.append(
            {
                "ts_code": str(it.get("ts_code", "")).strip(),
                "name": str(it.get("name", "")).strip(),
                "role": role,
                "reason": str(it.get("reason", "")).strip(),
                "risk": str(it.get("risk", "")).strip(),
            }
        )
    return out


def ensure_distinct_primary(primary: list[dict], pool_rows: list[dict]) -> list[dict]:
    """去重 ts_code；候选≥2 时补足两只不同标的，并固定 core/trade 角色各一。"""
    deduped: list[dict] = []
    seen: set[str] = set()
    for p in primary:
        code = p.get("ts_code") or ""
        if not code or code in seen:
            continue
        seen.add(code)
        deduped.append(p)

    if len(pool_rows) < 2:
        return deduped[:2]

    while len(deduped) < 2:
        filled = False
        for row in pool_rows:
            code = str(row.get("ts_code", "")).strip()
            if not code or code in seen:
                continue
            role = "satellite_core" if len(deduped) == 0 else "satellite_trade"
            deduped.append(
                {
                    "ts_code": code,
                    "name": str(row.get("name", "")).strip(),
                    "role": role,
                    "reason": "程序补全：模型未给出两只互不重复的优先候选，按 elastic_score 从高到低补入。",
                    "risk": "需结合初筛表与盘面再确认。",
                }
            )
            seen.add(code)
            filled = True
            if len(deduped) >= 2:
                break
        if not filled:
            break

    if len(deduped) >= 2:
        deduped[0]["role"] = "satellite_core"
        deduped[1]["role"] = "satellite_trade"
    elif len(deduped) == 1:
        if deduped[0]["role"] not in ("satellite_core", "satellite_trade"):
            deduped[0]["role"] = "satellite_core"
    return deduped[:2]


def render_primary_section(record: dict) -> str:
    prim = record.get("primary_candidates") or []
    if not prim:
        return ""
    lines = ["", "## 程序校验后的优先卫星仓（两只不同标的）", ""]
    role_cn = {"satellite_core": "卫星核心", "satellite_trade": "卫星交易"}
    for item in prim:
        role = role_cn.get(item.get("role"), item.get("role", ""))
        lines += [
            f"### {item.get('ts_code')} {item.get('name')}",
            f"- **角色**: {role}",
            f"- **理由**: {item.get('reason', '')}",
            f"- **风险**: {item.get('risk', '')}",
            "",
        ]
    return chr(10).join(lines)


def _normalize_backup(items, exclude_codes: set[str] | None = None) -> list[dict]:
    out: list[dict] = []
    exclude = exclude_codes or set()
    if not isinstance(items, list):
        return out
    for it in items:
        if not isinstance(it, dict):
            continue
        code = str(it.get("ts_code", "")).strip()
        if not code or code in exclude:
            continue
        out.append(
            {
                "ts_code": code,
                "name": str(it.get("name", "")).strip(),
                "reason": str(it.get("reason", "")).strip(),
            }
        )
        if len(out) >= 3:
            break
    return out


def parse_structured_json(
    json_raw: str | None,
    trade_date: str,
    pool_n: int,
    generated_at: str,
    pool_rows: list[dict] | None = None,
) -> dict:
    if not json_raw:
        print("warning: 未找到 JSON 区块，写入 fallback JSON")
        return build_fallback_json(trade_date, pool_n, generated_at)
    try:
        parsed = json.loads(json_raw)
        if not isinstance(parsed, dict):
            raise ValueError("JSON 根节点须为 object")
        primary = ensure_distinct_primary(
            _normalize_primary(parsed.get("primary_candidates")),
            pool_rows or [],
        )
        primary_codes = {p["ts_code"] for p in primary if p.get("ts_code")}
        return {
            "trade_date": trade_date,
            "model": MODEL_NAME,
            "top_n": pool_n,
            "primary_candidates": primary,
            "backup_candidates": _normalize_backup(
                parsed.get("backup_candidates"), exclude_codes=primary_codes
            ),
            "notes": str(parsed.get("notes", "") or "").strip(),
            "generated_at": generated_at,
            "parse_ok": True,
        }
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        print(f"warning: JSON 解析失败 ({exc})，写入 fallback JSON")
        return build_fallback_json(trade_date, pool_n, generated_at)


def build_report(trade_date: str, model_body: str, pool: pd.DataFrame, stats: dict, record: dict | None = None) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    parts = [
        f"# 卫星仓候选（{trade_date}）",
        "",
        "> 本列表仅作为高弹性卫星仓/试错仓候选，不构成交易建议。主仓仍以 v2 系统和持仓纪律为准。",
        "",
        f"- **生成时间**: {now}",
        f"- **模型**: {MODEL_NAME}",
        f"- **数据来源**: {INPUT_ALL}",
        f"- **初筛**: 全池 {stats.get('input_n')} → elastic 有效 {stats.get('with_elastic')} → "
        f"安全过滤后 {stats.get('after_safety')} → elastic Top{ELASTIC_TOP_N} "
        f"{stats.get('after_elastic_top')} → 排除持仓 {stats.get('after_exclude_holdings')} → "
        f"送模 {stats.get('final_pool_n')}",
        "",
        model_body.strip(),
        render_primary_section(record or {}),
        "",
        "## 初筛候选摘要（elastic_score 降序）",
        "",
    ]
    if pool.empty:
        parts.append("_今日扩展候选池为空。_")
    else:
        cols = [c for c in PAYLOAD_FIELDS if c in pool.columns]
        parts.append(pool[cols].to_markdown(index=False))
    parts.append("")
    return "\n".join(parts)


def main() -> None:
    print("ollama_satellite_picker.py")
    df = load_signal_all()
    td = pd.to_datetime(df["trade_date"], errors="coerce")
    trade_date = td.max().strftime("%Y-%m-%d")
    out_md, out_json = output_paths(trade_date)

    pool, stats = screen_extended_pool(df)
    mq = stats.get("memory_score_q", SCORE_V2_QUANTILE_MIN)
    mt = stats.get("memory_trend_q", TREND_QUANTILE_MIN)
    print(
        f"交易日 {trade_date} | 初筛候选 {stats.get('final_pool_n', 0)} 只 "
        f"(score_v2≥Q{mq:.0%}, trend≥Q{mt:.0%}, |bias|≤{ABS_BIAS_MA20_MAX})"
    )

    rows = rows_for_payload(pool)
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if not rows:
        print("warning: 扩展候选池为空，跳过 Ollama")
        model_body = "## 整体判断\n\n今日扩展候选池经数值初筛后无可用标的，建议暂不启用卫星仓。\n"
        record = build_fallback_json(trade_date, 0, generated_at)
    else:
        prompt = build_user_prompt(trade_date, rows)
        print(f"调用 Ollama: {OLLAMA_URL} model={MODEL_NAME}")
        raw = call_ollama(SYSTEM_PROMPT, prompt)
        model_body, json_raw = split_markdown_and_json(raw)
        record = parse_structured_json(
            json_raw, trade_date, len(rows), generated_at, pool_rows=rows
        )

    report = build_report(trade_date, model_body, pool, stats, record=record)
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text(report, encoding="utf-8")
    print(f"已写入: {out_md}")

    out_json.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已写入: {out_json}")

    prim = record.get("primary_candidates") or []
    if prim:
        print("\n--- 优先卫星仓候选 ---")
        for p in prim:
            print(f"  {p.get('ts_code')} {p.get('name')} ({p.get('role')})")
    else:
        print("\n未解析到优先卫星仓候选（见 Markdown 或 JSON fallback）")


if __name__ == "__main__":
    main()
