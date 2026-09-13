# -*- coding: utf-8 -*-
"""
v2 信号旁路解读：读取 signal_demo 输出，调用本机 Ollama (qwen3:14b) 生成中文 Markdown + 结构化 JSON。
当前 Ollama 报告偏「优先级指引 + 纪律提示」，不是纯描述性总结。

运行顺序：
  1. python signal_demo.py
  2. python feedback/factor_feedback_engine.py（可选，生成反馈 CSV）
  3. python ollama_signal_interpreter_v2.py

输出：
  - output/daily_signal_report_v2_ollama.md   （人读）
  - output/daily_signal_report_v2_ollama.json （日报汇总 / 复盘 / agent 记忆用）

JSON 抽取：模型在 Markdown 后追加 ===JSON_START=== ... ===JSON_END=== 区块；
Python 用 split_markdown_and_json + json.loads，失败则 fallback（仍写 .md）。

依赖：pandas, requests（仅本地 HTTP，不接交易 API，不改评分逻辑）。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests

# ----- 路径 -----
ROOT = Path(__file__).resolve().parent
INPUT_TOP10 = ROOT / "output" / "signal_demo_top10.csv"
INPUT_ALL = ROOT / "output" / "signal_demo_all.csv"
RECO_LOG_CSV = ROOT / "output" / "reco_performance_log.csv"
WEEKLY_FEEDBACK_CSV = ROOT / "output" / "factor_weekly_feedback.csv"
STOCK_PROFILE_CSV = ROOT / "output" / "stock_factor_profile.csv"
OUTPUT_REPORT = ROOT / "output" / "daily_signal_report_v2_ollama.md"
OUTPUT_JSON = ROOT / "output" / "daily_signal_report_v2_ollama.json"

JSON_START = "===JSON_START==="
JSON_END = "===JSON_END==="
FEEDBACK_JSON_START = "===FEEDBACK_CONTEXT_JSON_START==="
FEEDBACK_JSON_END = "===FEEDBACK_CONTEXT_JSON_END==="

FEEDBACK_FACTOR_NAMES = [
    "ret_60d",
    "bias_ma20",
    "vol_20d",
    "vol_60d",
    "vol_ratio_5_20",
    "score_pullback_20",
    "score_trend_60",
]
RECO_EXAMPLE_MAX = 4
PROFILE_STOCK_MAX = 5
PROFILE_FACTOR_PER_STOCK = 3

OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL_NAME = "qwen3:14b"

TOP_N = 10
REQUEST_TIMEOUT_SEC = 180

KEY_FIELDS = [
    "ts_code",
    "name",
    "score_v2",
    "ret_60d",
    "bias_ma20",
    "vol_20d",
    "vol_60d",
    "score_eligible_new",
    "score_pullback_20",
    "score_trend_60",
    "vol_factor",
    "rank_today_v2",
]

SYSTEM_PROMPT = """你是我的量化研究助理，只负责解读、归纳和排序优先级，不直接给出买卖指令。
你不能替代交易决策，不要预测具体涨跌或目标价，不要使用夸张措辞。

输出必须结构化、简洁、可执行，尽量减少泛泛而谈。

你需要明确区分三类标的（均基于提供的量化字段，不是主观喊单）：
- 高优先关注：明天盘中重点盯的票
- 一般关注：可观察但优先级靠后
- 高风险标的：只适合小仓试错或暂不参与

不要编造新闻、公告、基本面或行业信息；只能根据提供的量化字段说话。
不要输出 BUY/SELL/买入/卖出/建仓/清仓 等交易指令。

你还会收到三类反馈上下文（昨日推荐表现、最近一周因子方向、部分个股因子画像）：
- score_v2 仍是主要排序依据，不要用一两日/一周反馈否定统一评分。
- 反馈仅用于：反思近期系统偏差、提示易错因子组合、解释个别标的需更谨慎/可更积极。
- 禁止：宣称某因子「永久有效/无效」、要求立即重写评分权重、给出具体权重数值。
- 可在报告中增加「系统最近表现反思」类内容，并在 JSON 的 feedback_notes 中简要记录发现。"""

USER_PROMPT_TEMPLATE = """以下为 v2 评分在最新交易日的 Top{top_n} 摘要（JSON）。请用中文撰写解读。

请严格按下面结构输出 Markdown（不要写一级标题 #，不要添加额外章节）。
「## 原始Top10摘要」由程序自动追加表格，你无需输出该节。

1）## 今日整体判断（务必 2 句以内）
- 第 1 句：今天这份 Top10 对「右侧趋势 + 回踩上车」风格而言，属于偏进攻窗口、观察窗口还是谨慎窗口（三选一）。
- 第 2 句：一句理由，必须结合 Top10 整体的 ret_60d、bias_ma20、vol_factor 等字段，不要空话。

2）## 明日操作关注列表（不是买卖建议）

### 高优先关注
列出 2–4 只最值得明天盘中盯紧的股票，每行格式：
- 代码 名称：理由（趋势 + 回踩 + 波动，1 句说明为何值得重点盯盘）

### 一般关注
列出 3–6 只可关注但优先级靠后的股票，每只 1 句理由。

### 高风险标的（谨慎参与或小仓试错）
列出 1–4 只波动明显偏高、或乖离较大、或趋势不够稳的股票，每只 1 句理由。

3）## 3 条明日纪律提示
用 - 列出恰好 3 条，可结合数据归纳，例如：
- 哪类票坚决不追（如 bias_ma20 明显偏高且 vol_factor 很高）
- 哪类票只允许小仓
- 何种情形下宁可空仓（如多数标的已远离舒适回踩区）

分组参考（按字段归类后写入上述三节，勿另起方法论章节）：
- 更倾向「高优先关注」：score_trend_60 在 Top10 中偏高（约前 1/3）、bias_ma20 落在 ±2% 附近、score_pullback_20 较高、vol_factor 不极端。
- 更倾向「高风险标的」：bias_ma20 明显 > 0.1，和/或 vol_factor 在 Top10 中偏高，和/或 score_trend_60 偏弱。
- 其余放入「一般关注」。

篇幅适中，每条理由具体、可核对，避免套话。不要预测涨跌，不要编造未提供的信息。

交易日：{trade_date}

Top{top_n} 数据：
{payload_json}

{feedback_section}

请结合反馈上下文：在 Markdown 中可增加简短「系统最近表现反思」（2–4 句）；在 risk_flags / tomorrow_focus 中可体现与反馈一致的风险提示。

最后额外输出一个固定区块（勿写入上方 Markdown 小节），格式严格如下：
===JSON_START===
{{
  "overall_summary": "一句中文总评",
  "watch_list": ["ts_code"],
  "aggressive_list": ["ts_code"],
  "risk_flags": ["风险要点"],
  "tomorrow_focus": ["明日关注要点"],
  "feedback_notes": ["昨日/一周反馈要点，可选 0–4 条"]
}}
===JSON_END===
watch_list = 高优先关注的 ts_code；aggressive_list = 高风险标的的 ts_code；须为合法 JSON。"""


def _round_val(x):
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return None
    if isinstance(x, (bool,)):
        return x
    if isinstance(x, (int,)):
        return x
    try:
        return round(float(x), 6)
    except (TypeError, ValueError):
        return x


def _read_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    return pd.read_csv(path)


def load_reco_performance_log() -> dict | None:
    """最近一个有 ret_1d 的推荐日摘要。"""
    df = _read_csv(RECO_LOG_CSV)
    if df.empty or "reco_date" not in df.columns:
        return None

    df = df.copy()
    df["reco_date"] = pd.to_datetime(df["reco_date"], errors="coerce")
    if "ret_1d" in df.columns:
        df["ret_1d"] = pd.to_numeric(df["ret_1d"], errors="coerce")
    else:
        return None

    valid = df[df["ret_1d"].notna()]
    if valid.empty:
        return None

    reco_date = valid["reco_date"].max()
    day = valid[valid["reco_date"] == reco_date].copy()
    rets = day["ret_1d"]
    hit_rate = None
    if "hit_1d" in day.columns:
        hits = pd.to_numeric(day["hit_1d"], errors="coerce").dropna()
        if len(hits):
            hit_rate = float(hits.mean())

    examples: list[dict] = []
    ranked = day.sort_values("ret_1d", ascending=True)
    losers = ranked.head(2)
    winners = day.sort_values("ret_1d", ascending=False).head(2)
    picked_idx: set[int] = set()
    for part in (losers, winners):
        for _, r in part.iterrows():
            if r.name in picked_idx:
                continue
            picked_idx.add(r.name)
            examples.append(
                {
                    "ts_code": str(r.get("ts_code", "")),
                    "name": str(r.get("name", "")),
                    "ret_1d": _round_val(r.get("ret_1d")),
                    "score_v2": _round_val(r.get("score_v2")),
                    "score_group": str(r.get("score_group", "") or ""),
                    "pos_stage": str(r.get("pos_stage", "") or ""),
                }
            )
            if len(examples) >= RECO_EXAMPLE_MAX:
                break
        if len(examples) >= RECO_EXAMPLE_MAX:
            break

    out: dict = {
        "reco_date": reco_date.strftime("%Y-%m-%d"),
        "sample_size": int(len(day)),
        "avg_ret_1d": _round_val(float(rets.mean())),
        "median_ret_1d": _round_val(float(rets.median())),
        "hit_rate_1d": _round_val(hit_rate) if hit_rate is not None else None,
        "index_ret_1d": None,
        "examples": examples,
    }
    return out


def load_weekly_factor_feedback() -> list[dict]:
    """最近 window_end 窗口内的因子反馈。"""
    df = _read_csv(WEEKLY_FEEDBACK_CSV)
    if df.empty or "window_end" not in df.columns:
        return []

    df = df.copy()
    df["window_end"] = pd.to_datetime(df["window_end"], errors="coerce")
    latest = df["window_end"].max()
    if pd.isna(latest):
        return []

    sub = df[df["window_end"] == latest]
    rows: list[dict] = []
    for _, r in sub.iterrows():
        fname = str(r.get("factor_name", ""))
        if fname not in FEEDBACK_FACTOR_NAMES:
            continue
        item = {
            "factor_name": fname,
            "direction_tag_recent": str(r.get("direction_tag_recent", "") or ""),
            "confidence_tag": str(r.get("confidence_tag", "") or ""),
            "corr_3d": _round_val(r.get("corr_3d")),
            "spread_ret_3d": _round_val(r.get("spread_ret_3d")),
        }
        if "factor_bucket_spread_zscore" in r.index:
            item["factor_bucket_spread_zscore"] = _round_val(r.get("factor_bucket_spread_zscore"))
        rows.append(item)
    return rows


def load_stock_factor_profile_snippets(current_top10: list[dict]) -> list[dict]:
    """当前 Top10 中部分股票的因子方向画像（控制长度）。"""
    df = _read_csv(STOCK_PROFILE_CSV)
    if df.empty or not current_top10:
        return []

    codes_order: list[str] = []
    for r in sorted(
        current_top10,
        key=lambda x: (
            x.get("rank_today_v2") if x.get("rank_today_v2") is not None else 999,
            -(x.get("score_v2") or 0),
        ),
    ):
        c = str(r.get("ts_code", ""))
        if c and c not in codes_order:
            codes_order.append(c)
    codes_order = codes_order[:PROFILE_STOCK_MAX]

    if "corr_3d" in df.columns:
        df["corr_3d"] = pd.to_numeric(df["corr_3d"], errors="coerce")
    if "sample_count" in df.columns:
        df["sample_count"] = pd.to_numeric(df["sample_count"], errors="coerce")
    if "spread_ret_3d" in df.columns:
        df["spread_ret_3d"] = pd.to_numeric(df["spread_ret_3d"], errors="coerce")

    snippets: list[dict] = []
    name_by_code = {str(r.get("ts_code")): str(r.get("name", "")) for r in current_top10}

    for code in codes_order:
        sub = df[df["ts_code"].astype(str) == code]
        if sub.empty:
            continue
        sub = sub.copy()
        sub["_abs_corr"] = sub["corr_3d"].abs() if "corr_3d" in sub.columns else 0
        sub = sub.sort_values(["sample_count", "_abs_corr"], ascending=[False, False])
        factors: list[dict] = []
        for _, fr in sub.head(PROFILE_FACTOR_PER_STOCK).iterrows():
            fname = str(fr.get("factor_name", ""))
            if fname not in FEEDBACK_FACTOR_NAMES:
                continue
            factors.append(
                {
                    "factor_name": fname,
                    "direction_tag": str(fr.get("direction_tag", "") or ""),
                    "corr_3d": _round_val(fr.get("corr_3d")),
                    "spread_ret_3d": _round_val(fr.get("spread_ret_3d")),
                    "sample_count": int(fr["sample_count"]) if pd.notna(fr.get("sample_count")) else 0,
                }
            )
        if factors:
            snippets.append(
                {
                    "ts_code": code,
                    "name": name_by_code.get(code, str(sub.iloc[0].get("name", ""))),
                    "factors": factors,
                }
            )
    return snippets


def build_feedback_context(current_top10: list[dict]) -> dict:
    weekly = load_weekly_factor_feedback()
    pool_mean_ret_3d_all = None
    wf_df = _read_csv(WEEKLY_FEEDBACK_CSV)
    if not wf_df.empty and "mean_ret_3d_all" in wf_df.columns:
        m = pd.to_numeric(wf_df["mean_ret_3d_all"], errors="coerce").dropna()
        if len(m):
            pool_mean_ret_3d_all = _round_val(float(m.iloc[-1]))

    return {
        "yesterday_reco_summary": load_reco_performance_log(),
        "weekly_factor_feedback": weekly,
        "pool_mean_ret_3d_all": pool_mean_ret_3d_all,
        "stock_factor_profiles": load_stock_factor_profile_snippets(current_top10),
    }


def format_feedback_markdown(ctx: dict) -> str:
    lines = ["### 反馈上下文（研究层 · 不改 score_v2）", ""]

    ys = ctx.get("yesterday_reco_summary")
    if ys:
        lines.append("#### 最近推荐表现摘要")
        lines.append(
            f"- 推荐日：{ys.get('reco_date')}，样本：{ys.get('sample_size')}；"
            f"均 1 日收益：{_pct_line(ys.get('avg_ret_1d'))}，"
            f"中位数：{_pct_line(ys.get('median_ret_1d'))}，"
            f"命中率：{_pct_line(ys.get('hit_rate_1d'), pct=False)}"
        )
        for ex in ys.get("examples") or []:
            lines.append(
                f"  - {ex.get('ts_code')} {ex.get('name')}：ret_1d={_pct_line(ex.get('ret_1d'))}，"
                f"score_v2={ex.get('score_v2')}，{ex.get('score_group')}/{ex.get('pos_stage')}"
            )
        lines.append("")
    else:
        lines.append("#### 最近推荐表现摘要\n- （无已回填 ret_1d 的推荐日）\n")

    pool_m = ctx.get("pool_mean_ret_3d_all")
    if pool_m is not None:
        lines.append(f"- 窗口内推荐池均 3 日收益（mean_ret_3d_all）：{_pct_line(pool_m)}")
        lines.append("")

    wf = ctx.get("weekly_factor_feedback") or []
    lines.append("#### 最近一周因子方向")
    if wf:
        for row in wf:
            spread = row.get("spread_ret_3d")
            spread_s = _pct_line(spread) if spread is not None else "—"
            z = row.get("factor_bucket_spread_zscore")
            z_s = f", spread_z={z:+.2f}" if z is not None else ""
            lines.append(
                f"- {row.get('factor_name')}：{row.get('direction_tag_recent')}，"
                f"置信度 {row.get('confidence_tag')}（corr_3d={row.get('corr_3d')}，spread={spread_s}{z_s}）"
            )
    else:
        lines.append("- （无 factor_weekly_feedback 数据）")
    lines.append("")

    profiles = ctx.get("stock_factor_profiles") or []
    lines.append("#### 个股因子画像（节选）")
    if profiles:
        for p in profiles:
            lines.append(f"- **{p.get('name')}**（{p.get('ts_code')}）")
            for f in p.get("factors") or []:
                lines.append(
                    f"  - {f.get('factor_name')}：{f.get('direction_tag')} "
                    f"(corr_3d={f.get('corr_3d')}, spread={_pct_line(f.get('spread_ret_3d'))}, n={f.get('sample_count')})"
                )
    else:
        lines.append("- （无 stock_factor_profile 或未匹配 Top10）")
    lines.append("")
    return "\n".join(lines)


def _pct_line(val, pct: bool = True) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return "—"
    try:
        v = float(val)
    except (TypeError, ValueError):
        return str(val)
    if pct:
        return f"{v * 100:+.2f}%"
    return f"{v:.0%}" if 0 <= v <= 1 else f"{v:.2f}"


def build_auto_feedback_notes(ctx: dict) -> list[str]:
    notes: list[str] = []
    ys = ctx.get("yesterday_reco_summary")
    if ys and ys.get("avg_ret_1d") is not None:
        notes.append(
            f"推荐日 {ys.get('reco_date')}：样本 {ys.get('sample_size')} 只，"
            f"平均 1 日收益 {_pct_line(ys.get('avg_ret_1d'))}。"
        )
    for row in ctx.get("weekly_factor_feedback") or []:
        tag = row.get("direction_tag_recent")
        if tag in ("positive", "negative"):
            notes.append(
                f"近一周 {row.get('factor_name')} 因子偏{tag}（置信度 {row.get('confidence_tag')}）。"
            )
    return notes[:4]


def load_top10_payload() -> tuple[str, list[dict]]:
    """读取 Top10，必要时从全量文件补齐因子字段。"""
    if not INPUT_TOP10.exists():
        raise FileNotFoundError(
            f"未找到 {INPUT_TOP10}，请先运行: python signal_demo.py"
        )

    top = pd.read_csv(INPUT_TOP10)
    if top.empty:
        raise ValueError(f"{INPUT_TOP10} 为空")

    trade_date = str(top["trade_date"].iloc[0])[:10]

    enrich_cols = ["ret_60d", "bias_ma20", "vol_20d", "vol_60d", "score_eligible_new"]
    missing = [c for c in enrich_cols if c not in top.columns]
    if missing and INPUT_ALL.exists():
        all_df = pd.read_csv(INPUT_ALL)
        merge_cols = ["ts_code"] + [c for c in enrich_cols if c in all_df.columns]
        top = top.merge(all_df[merge_cols].drop_duplicates("ts_code"), on="ts_code", how="left")

    rows: list[dict] = []
    for _, r in top.head(TOP_N).iterrows():
        item = {}
        for col in KEY_FIELDS:
            if col in top.columns:
                item[col] = _round_val(r[col])
            else:
                item[col] = None
        rows.append(item)
    return trade_date, rows


def _strip_think_blocks(text: str) -> str:
    """去掉 qwen3 等模型可能输出的思考块，避免写入报告。"""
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


def build_user_prompt(
    trade_date: str,
    rows: list[dict],
    feedback_context: dict | None = None,
) -> str:
    payload_json = json.dumps(rows, ensure_ascii=False, indent=2)
    ctx = feedback_context or build_feedback_context(rows)
    ctx_json = json.dumps(ctx, ensure_ascii=False, indent=2)
    feedback_section = (
        f"{FEEDBACK_JSON_START}\n{ctx_json}\n{FEEDBACK_JSON_END}\n\n"
        + format_feedback_markdown(ctx)
    )
    return USER_PROMPT_TEMPLATE.format(
        top_n=len(rows),
        trade_date=trade_date,
        payload_json=payload_json,
        feedback_section=feedback_section,
    )


def call_ollama(system: str, prompt: str) -> str:
    body = {
        "model": MODEL_NAME,
        "system": system,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": 0.35,
            "num_predict": 1800,
        },
    }
    resp = requests.post(OLLAMA_URL, json=body, timeout=REQUEST_TIMEOUT_SEC)
    resp.raise_for_status()
    data = resp.json()
    text = (data.get("response") or "").strip()
    # qwen3 可能带思考块，去掉以免污染报告
    text = _strip_think_blocks(text)
    if not text:
        raise RuntimeError(f"Ollama 返回空内容: {data}")
    return text


def markdown_summary_table(rows: list[dict]) -> str:
    display_cols = [
        "rank_today_v2",
        "ts_code",
        "name",
        "score_v2",
        "ret_60d",
        "bias_ma20",
        "vol_20d",
        "vol_60d",
        "score_pullback_20",
        "score_trend_60",
        "vol_factor",
    ]
    lines = [
        "| " + " | ".join(display_cols) + " |",
        "| " + " | ".join(["---"] * len(display_cols)) + " |",
    ]
    for row in rows:
        cells = []
        for c in display_cols:
            v = row.get(c)
            if v is None:
                cells.append("")
            elif isinstance(v, float):
                cells.append(f"{v:.4g}")
            else:
                cells.append(str(v))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)



def split_markdown_and_json(text: str) -> tuple[str, str | None]:
    """从模型回复中分离 Markdown 正文与 JSON 区块。"""
    if JSON_START not in text:
        return text.strip(), None
    before, rest = text.split(JSON_START, 1)
    markdown = before.strip()
    if JSON_END not in rest:
        return markdown, None
    json_part = rest.split(JSON_END, 1)[0].strip()
    return markdown, json_part or None


def _valid_ts_codes(rows: list[dict]) -> set[str]:
    return {str(r["ts_code"]) for r in rows if r.get("ts_code")}


def _as_str_list(value) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(x).strip() for x in value if x is not None and str(x).strip()]


def _filter_ts_codes(codes: list[str], valid: set[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for c in codes:
        if c in valid and c not in seen:
            seen.add(c)
            out.append(c)
    return out


def build_structured_record(
    parsed: dict,
    trade_date: str,
    rows: list[dict],
    generated_at: str,
    feedback_context: dict | None = None,
) -> dict:
    valid = _valid_ts_codes(rows)
    top1 = rows[0] if rows else {}
    summary = parsed.get("overall_summary", "")
    if summary is None:
        summary = ""
    summary = str(summary).strip()
    ctx = feedback_context or {}
    fb_notes = _as_str_list(parsed.get("feedback_notes"))
    if not fb_notes:
        fb_notes = build_auto_feedback_notes(ctx)
    return {
        "trade_date": trade_date,
        "model": MODEL_NAME,
        "top10_count": len(rows),
        "overall_summary": summary,
        "watch_list": _filter_ts_codes(_as_str_list(parsed.get("watch_list")), valid),
        "aggressive_list": _filter_ts_codes(_as_str_list(parsed.get("aggressive_list")), valid),
        "risk_flags": _as_str_list(parsed.get("risk_flags")),
        "tomorrow_focus": _as_str_list(parsed.get("tomorrow_focus")),
        "feedback_notes": fb_notes,
        "top1_ts_code": str(top1.get("ts_code", "") or ""),
        "top1_name": str(top1.get("name", "") or ""),
        "generated_at": generated_at,
    }


def build_fallback_json(
    trade_date: str,
    rows: list[dict],
    generated_at: str,
    feedback_context: dict | None = None,
) -> dict:
    top1 = rows[0] if rows else {}
    ctx = feedback_context or {}
    return {
        "trade_date": trade_date,
        "model": MODEL_NAME,
        "top10_count": len(rows),
        "overall_summary": "",
        "watch_list": [],
        "aggressive_list": [],
        "risk_flags": [],
        "tomorrow_focus": [],
        "feedback_notes": build_auto_feedback_notes(ctx),
        "top1_ts_code": str(top1.get("ts_code", "") or ""),
        "top1_name": str(top1.get("name", "") or ""),
        "generated_at": generated_at,
    }


def parse_structured_json(
    json_raw: str | None,
    trade_date: str,
    rows: list[dict],
    generated_at: str,
    feedback_context: dict | None = None,
) -> dict:
    if not json_raw:
        print("warning: 未找到 ===JSON_START=== / ===JSON_END=== 区块，写入 fallback JSON")
        return build_fallback_json(trade_date, rows, generated_at, feedback_context)
    try:
        parsed = json.loads(json_raw)
        if not isinstance(parsed, dict):
            raise ValueError("JSON 根节点须为 object")
        return build_structured_record(parsed, trade_date, rows, generated_at, feedback_context)
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        print(f"warning: JSON 区块解析失败 ({exc})，写入 fallback JSON")
        return build_fallback_json(trade_date, rows, generated_at, feedback_context)


def write_structured_json(record: dict) -> None:
    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_JSON.write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def build_report(trade_date: str, model_body: str, rows: list[dict], sources: list[str]) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    parts = [
        "# v2 信号解读（Ollama）",
        "",
        f"- **交易日**: {trade_date}",
        f"- **生成时间**: {now}",
        f"- **模型**: {MODEL_NAME}",
        f"- **数据来源**: {', '.join(sources)}",
        "",
        "> 旁路解读层，不构成交易建议；未接入交易 API。",
        "",
        model_body.strip(),
        "",
        "## 原始Top10摘要",
        "",
        markdown_summary_table(rows),
        "",
    ]
    return "\n".join(parts)


def _print_feedback_diagnostics(ctx: dict) -> None:
    print("\n--- Feedback 上下文 ---")
    for label, path in (
        ("reco_performance_log", RECO_LOG_CSV),
        ("factor_weekly_feedback", WEEKLY_FEEDBACK_CSV),
        ("stock_factor_profile", STOCK_PROFILE_CSV),
    ):
        status = "✓" if path.exists() else "✗ 缺失"
        print(f"  {status} {path.name}")

    ys = ctx.get("yesterday_reco_summary")
    print(f"  yesterday_reco_summary: {'有' if ys else '无（待 ret_1d 回填）'}")
    print(f"  weekly_factor_feedback: {len(ctx.get('weekly_factor_feedback') or [])} 条因子")
    print(f"  stock_factor_profiles: {len(ctx.get('stock_factor_profiles') or [])} 只股票")
    sample = json.dumps(ctx, ensure_ascii=False, indent=2)
    if len(sample) > 1200:
        sample = sample[:1200] + "\n  ... (truncated)"
    print(f"  feedback_context 示例:\n{sample}")
    print("  prompt 含 FEEDBACK_CONTEXT_JSON + Markdown 小节\n")


def main() -> None:
    print("ollama_signal_interpreter_v2.py")
    trade_date, rows = load_top10_payload()
    print(f"交易日: {trade_date} | Top{len(rows)} 已整理")

    feedback_context = build_feedback_context(rows)
    _print_feedback_diagnostics(feedback_context)

    sources = [str(INPUT_TOP10)]
    if INPUT_ALL.exists():
        sources.append(str(INPUT_ALL))
    for p in (RECO_LOG_CSV, WEEKLY_FEEDBACK_CSV, STOCK_PROFILE_CSV):
        if p.exists():
            sources.append(str(p.name))

    user_prompt = build_user_prompt(trade_date, rows, feedback_context)
    print(f"调用 Ollama: {OLLAMA_URL} model={MODEL_NAME}")
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    raw_response = call_ollama(SYSTEM_PROMPT, user_prompt)
    markdown_body, json_raw = split_markdown_and_json(raw_response)
    record = parse_structured_json(json_raw, trade_date, rows, generated_at, feedback_context)

    report = build_report(trade_date, markdown_body, rows, sources)
    OUTPUT_REPORT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_REPORT.write_text(report, encoding="utf-8")
    print(f"已写入: {OUTPUT_REPORT}")

    write_structured_json(record)
    print(f"已写入: {OUTPUT_JSON}")


if __name__ == "__main__":
    main()
