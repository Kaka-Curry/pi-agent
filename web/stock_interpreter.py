# -*- coding: utf-8 -*-
"""单股得分解读：DeepSeek API（OpenAI 兼容）→ Ollama → 本机规则摘要。"""

from __future__ import annotations

from llm_secrets import (
    DEEPSEEK_DEFAULT_BASE_URL,
    DEEPSEEK_DEFAULT_MODEL,
    get_deepseek_base_url,
    get_deepseek_model,
)

import json
import os
from pathlib import Path
from typing import Any, Iterator

import pandas as pd
import requests

from scoring_config import (
    LEGACY_V2_RANK_COL,
    LEGACY_V2_SCORE_COL,
    PRIMARY_RANK_COL,
    PRIMARY_SCORE_COL,
    V3_1D_W_BIAS,
    V3_1D_W_FACTOR,
    V3_1D_W_PULLBACK,
    V3_1D_W_RET5,
    V3_1D_W_VOL_RATIO,
    V3_TARGET_HORIZON,
    V3_W_FACTOR,
    V3_W_LAUNCH,
    V3_W_REVERSAL,
    V3_W_VOLUME_RHYTHM,
)

ROOT = Path(__file__).resolve().parent.parent
PROFILE_CSV = ROOT / "output" / "stock_factor_profile.csv"
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434/api/generate")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3:14b")

SYSTEM_PROMPT = """你是量化研究助理，解读单只股票在因子打分体系中的位置与风险点。
生产主分是 score_v4（池内排名 rank_today_v4）；score_v3 是 v3.7 legacy 对照；score_v2 仅作对照。
score_v4 面向 5～10 日启动/反转（horizon=5-10d），主权重：launch + reversal + volume_rhythm + factor（见 v3_weights）；默认不与 CTA 融合。
对照分 score_v3_1d（次日口径）权重见 v3_1d_weights，勿与生产主分混读。
若 JSON 中含 extra_context.tradingview_technicals，请结合振荡/均线技术汇总与因子分对照，勿与因子结论简单等同；TV 指标验证的也是次日，可与 v3 口径对照但权重独立。
要求：
- 用简体中文，分点说明，约 300–500 字
- 只解释已有数据，不预测涨跌、不给目标价、不下买卖指令
- 优先说明 score_v4、rank_today_v4、可评分状态、v3.7 legacy 分项与 score_v2 对照（若有）
- 若反馈画像显示某因子与收益负相关，要点名提醒
- 结尾一句「纪律提示」：数据截止日与样本不足时的局限"""


def _round(v: Any, n: int = 4) -> Any:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    try:
        return round(float(v), n)
    except (TypeError, ValueError):
        return v


def _row_to_payload(
    row: pd.Series,
    *,
    pool_size: int,
    extra_context: dict | None = None,
) -> dict:
    d = row.to_dict()
    rank = d.get(PRIMARY_RANK_COL) or d.get(LEGACY_V2_RANK_COL)
    rank_v2 = d.get(LEGACY_V2_RANK_COL)
    eligible = d.get("score_eligible_new")
    sv3 = d.get(PRIMARY_SCORE_COL)
    sv2 = d.get(LEGACY_V2_SCORE_COL)
    payload: dict[str, Any] = {
        "ts_code": str(d.get("ts_code", "")),
        "name": str(d.get("name", "")),
        "theme_tags": str(d.get("theme_tags", "")),
        "trade_date": str(d.get("trade_date", ""))[:10],
        "close": _round(d.get("close"), 2),
        PRIMARY_SCORE_COL: _round(sv3 if pd.notna(sv3) else sv2),
        PRIMARY_RANK_COL: int(rank) if pd.notna(rank) else None,
        LEGACY_V2_SCORE_COL: _round(sv2),
        LEGACY_V2_RANK_COL: int(rank_v2) if pd.notna(rank_v2) else None,
        "score_v3_base": _round(d.get("score_v3_base")),
        "score_v2_factor": _round(d.get("score_v2_factor")),
        "score_v2_core": _round(d.get("score_v2_core")),
        "score_cta_norm": _round(d.get("score_cta_norm")),
        "fund_v3": _round(d.get("fund_v3")),
        "fundamental_score_v3": _round(d.get("fundamental_score_v3")),
        "v3_horizon": V3_TARGET_HORIZON,
        "v3_weights": {
            "launch": V3_W_LAUNCH,
            "reversal": V3_W_REVERSAL,
            "volume_rhythm": V3_W_VOLUME_RHYTHM,
            "factor": V3_W_FACTOR,
        },
        "v3_1d_weights": {
            "factor": V3_1D_W_FACTOR if "V3_1D_W_FACTOR" in dir() else None,
            "ret5": V3_1D_W_RET5,
            "pullback": V3_1D_W_PULLBACK,
            "vol_ratio": V3_1D_W_VOL_RATIO,
            "bias_ma20": V3_1D_W_BIAS,
        },
        "pool_size": pool_size,
        "score_eligible_new": bool(eligible) if pd.notna(eligible) else None,
        "score_pullback_20": _round(d.get("score_pullback_20")),
        "score_trend_60": _round(d.get("score_trend_60")),
        "vol_factor": _round(d.get("vol_factor")),
        "ret_60d": _round(d.get("ret_60d")),
        "bias_ma20": _round(d.get("bias_ma20")),
        "bias_ma60": _round(d.get("bias_ma60")),
        "vol_20d": _round(d.get("vol_20d")),
        "cta_sharpe": _round(d.get("cta_sharpe")),
        "cta_best_strategy": str(d.get("cta_best_strategy", "") or ""),
        "factors_valid_count_new": (
            int(d["factors_valid_count_new"])
            if pd.notna(d.get("factors_valid_count_new"))
            else None
        ),
    }
    payload["factor_profiles"] = _load_factor_profiles(payload["ts_code"])
    if extra_context:
        payload["extra_context"] = extra_context
    return payload


def _load_factor_profiles(ts_code: str) -> list[dict]:
    if not PROFILE_CSV.exists():
        return []
    df = pd.read_csv(PROFILE_CSV)
    sub = df[df["ts_code"].astype(str) == ts_code]
    if sub.empty:
        return []
    out: list[dict] = []
    for _, r in sub.iterrows():
        out.append(
            {
                "factor_name": str(r.get("factor_name", "")),
                "direction_tag": str(r.get("direction_tag", "") or ""),
                "confidence_tag": str(r.get("confidence_tag", "") or ""),
                "corr_3d": _round(r.get("corr_3d")),
                "spread_ret_3d": _round(r.get("spread_ret_3d")),
            }
        )
    return out


def _build_user_prompt(payload: dict) -> str:
    return (
        "请解读以下单股打分快照（JSON），输出 Markdown：\n\n"
        f"```json\n{json.dumps(payload, ensure_ascii=False, indent=2)}\n```"
    )


def interpret_deepseek(
    payload: dict,
    *,
    api_key: str,
    model: str = DEEPSEEK_DEFAULT_MODEL,
    base_url: str = DEEPSEEK_DEFAULT_BASE_URL,
) -> str:
    url = base_url.rstrip("/") + "/chat/completions"
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": _build_user_prompt(payload)},
        ],
        "temperature": 0.3,
        "stream": False,
    }
    resp = requests.post(
        url,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json=body,
        timeout=120,
    )
    resp.raise_for_status()
    data = resp.json()
    return str(data["choices"][0]["message"]["content"]).strip()


def interpret_deepseek_stream(
    payload: dict,
    *,
    api_key: str,
    model: str = DEEPSEEK_DEFAULT_MODEL,
    base_url: str = DEEPSEEK_DEFAULT_BASE_URL,
) -> Iterator[str]:
    url = base_url.rstrip("/") + "/chat/completions"
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": _build_user_prompt(payload)},
        ],
        "temperature": 0.3,
        "stream": True,
    }
    with requests.post(
        url,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json=body,
        stream=True,
        timeout=120,
    ) as resp:
        resp.raise_for_status()
        for line in resp.iter_lines(decode_unicode=True):
            if not line or not line.startswith("data: "):
                continue
            chunk = line[6:].strip()
            if chunk == "[DONE]":
                break
            try:
                obj = json.loads(chunk)
                delta = obj["choices"][0]["delta"].get("content", "")
                if delta:
                    yield delta
            except (json.JSONDecodeError, KeyError, IndexError):
                continue


def interpret_ollama(payload: dict) -> str:
    prompt = SYSTEM_PROMPT + "\n\n" + _build_user_prompt(payload)
    resp = requests.post(
        OLLAMA_URL,
        json={"model": OLLAMA_MODEL, "prompt": prompt, "stream": False},
        timeout=180,
    )
    resp.raise_for_status()
    return str(resp.json().get("response", "")).strip()


def interpret_local_rules(payload: dict) -> str:
    """无 API 时的结构化摘要。"""
    name = payload.get("name") or payload.get("ts_code")
    lines = [
        f"## {name}（{payload.get('ts_code')}）— 本机规则摘要",
        "",
        f"- **数据截止**：{payload.get('trade_date') or '—'}",
        f"- **主题**：{payload.get('theme_tags') or '—'}",
        f"- **收盘价**：{payload.get('close')}",
        f"- **score_v4**：{payload.get(PRIMARY_SCORE_COL)}（池内排名 "
        f"#{payload.get(PRIMARY_RANK_COL)} / {payload.get('pool_size')}）",
    ]
    if payload.get("score_eligible_new") is False:
        lines.append("- **可评分**：否 — 因子缺失或不在 v3 榜池，解读仅供参考")
    else:
        lines.append("- **可评分**：是")
    lines.extend(
        [
            "",
            "### v3 分项（对照）",
            f"- score_v2（对照）：{payload.get(LEGACY_V2_SCORE_COL)} · 排名 #{payload.get(LEGACY_V2_RANK_COL)}",
            f"- score_v3_base：{payload.get('score_v3_base')} · score_v2_factor：{payload.get('score_v2_factor')}",
            f"- fund_v3：{payload.get('fund_v3')} · CTA norm：{payload.get('score_cta_norm')}",
            "",
            "### 主要因子",
            f"- 回踩分 score_pullback_20：{payload.get('score_pullback_20')}",
            f"- 趋势60 score_trend_60：{payload.get('score_trend_60')}",
            f"- 波动因子 vol_factor：{payload.get('vol_factor')}",
            f"- 60日收益 ret_60d：{payload.get('ret_60d')}",
            f"- MA20 乖离 bias_ma20：{payload.get('bias_ma20')}",
        ]
    )
    cta = payload.get("cta_best_strategy")
    if cta:
        lines.append(f"- CTA 样本内最优策略：{cta}（Sharpe {payload.get('cta_sharpe')}）")
    profiles = payload.get("factor_profiles") or []
    if profiles:
        lines.append("")
        lines.append("### 历史因子画像（推荐记忆）")
        for p in profiles[:6]:
            lines.append(
                f"- {p.get('factor_name')}: {p.get('direction_tag')} "
                f"（置信 {p.get('confidence_tag')}，corr_3d={p.get('corr_3d')}）"
            )
    lines.extend(
        [
            "",
            "### 纪律提示",
            "以上为因子截面解读，非投资建议；样本少时 corr 标签可能为 insufficient_sample。",
        ]
    )
    return "\n".join(lines)


def interpret_stock_row(
    row: pd.Series,
    *,
    pool_size: int,
    provider: str,
    api_key: str = "",
    deepseek_model: str = DEEPSEEK_DEFAULT_MODEL,
    deepseek_base_url: str = DEEPSEEK_DEFAULT_BASE_URL,
    use_stream: bool = False,
    extra_context: dict | None = None,
) -> str | Iterator[str]:
    payload = _row_to_payload(row, pool_size=pool_size, extra_context=extra_context)
    if provider == "deepseek":
        if not api_key:
            raise ValueError("未配置 DeepSeek API Key")
        model = deepseek_model or get_deepseek_model()
        base_url = deepseek_base_url or get_deepseek_base_url()
        if use_stream:
            return interpret_deepseek_stream(
                payload,
                api_key=api_key,
                model=model,
                base_url=base_url,
            )
        return interpret_deepseek(
            payload,
            api_key=api_key,
            model=model,
            base_url=base_url,
        )
    if provider == "ollama":
        return interpret_ollama(payload)
    return interpret_local_rules(payload)
