# -*- coding: utf-8 -*-
"""
公告风控 / 风险事件因子（risk_event_score）。

数据来源：
  - 巨潮资讯公告标题（akshare stock_zh_a_disclosure_report_cninfo）
  - 股东/高管减持（Tushare stk_holdertrade）

运行缓存：output/risk_events_panel.csv
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from scoring_config import (
    RISK_EVENT_API_SLEEP_SEC,
    RISK_EVENT_CACHE,
    RISK_EVENT_ENABLED,
    RISK_EVENT_EXCLUDE_THRESHOLD,
    RISK_EVENT_LOOKBACK_DAYS,
    RISK_EVENT_RECENT_DAYS,
    RISK_EVENT_SCORES_CACHE,
    RISK_EVENT_WATCH_THRESHOLD,
    RISK_EVENT_WATCH_WEIGHT,
)
from universe import CANDIDATE_STOCKS

ROOT = Path(__file__).resolve().parent
CACHE_PATH = ROOT / RISK_EVENT_CACHE
SCORES_CACHE_PATH = ROOT / RISK_EVENT_SCORES_CACHE

RISK_SCORE_COLS = [
    "ts_code",
    "risk_event_score",
    "risk_tier",
    "risk_event_tags",
    "risk_event_summary",
    "midterm_position_cap",
    "midterm_weight_mult",
]

EVENT_WEIGHTS: dict[str, int] = {
    "severe_abnormal_vol": 30,
    "abnormal_vol": 14,
    "risk_warning": 24,
    "debt_guarantee_risk": 18,
    "holder_reduction": 20,
    "rumor_clarify": 14,
    "pledge": 6,
}

TITLE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("severe_abnormal_vol", re.compile(r"严重异常波动")),
    ("abnormal_vol", re.compile(r"异常波动")),
    ("risk_warning", re.compile(r"风险提示")),
    ("debt_guarantee_risk", re.compile(r"资产负债率|对外担保|担保风险|业绩.{0,6}不确定|盈利.{0,6}不确定|亏损扩大|商誉减值")),
    ("rumor_clarify", re.compile(r"澄清公告|不实信息|传闻|否认")),
    ("holder_reduction", re.compile(r"减持计划|减持股份|减持结果|减持进展")),
    ("pledge", re.compile(r"股份质押|质押公告|质押风险")),
]


def _ts_code_to_symbol(ts_code: str) -> str:
    return str(ts_code).split(".")[0]


def _parse_date(s) -> pd.Timestamp:
    if pd.isna(s):
        return pd.NaT
    txt = str(s).split(".")[0].replace("-", "")[:8]
    if len(txt) == 8 and txt.isdigit():
        return pd.to_datetime(txt, format="%Y%m%d", errors="coerce")
    return pd.to_datetime(s, errors="coerce")


def classify_title(title: str) -> list[str]:
    if not title or pd.isna(title):
        return []
    text = str(title)
    hits: list[str] = []
    for key, pat in TITLE_PATTERNS:
        if pat.search(text):
            hits.append(key)
    if "severe_abnormal_vol" in hits and "abnormal_vol" in hits:
        hits = [h for h in hits if h != "abnormal_vol"]
    return hits


def _decay_factor(days_ago: int) -> float:
    if days_ago < 0:
        return 0.0
    if days_ago <= RISK_EVENT_RECENT_DAYS:
        return 1.0
    if days_ago <= RISK_EVENT_LOOKBACK_DAYS:
        return 0.5
    return 0.0


def _init_pro():
    from analyze_fund_v3_fusion_winrate import init_pro

    return init_pro()


def _fetch_cninfo_announcements(symbol: str, start_date: str, end_date: str) -> pd.DataFrame:
    import akshare as ak

    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            raw = ak.stock_zh_a_disclosure_report_cninfo(
                symbol=symbol,
                market="沪深京",
                start_date=start_date,
                end_date=end_date,
            )
            last_exc = None
            break
        except Exception as exc:
            last_exc = exc
            time.sleep(0.8 * (attempt + 1))
    if last_exc is not None:
        raise last_exc
    if raw is None or raw.empty:
        return pd.DataFrame(columns=["ann_date", "title", "source"])
    out = pd.DataFrame(
        {
            "ann_date": raw["公告时间"].map(_parse_date),
            "title": raw["公告标题"].astype(str),
            "source": "cninfo",
        }
    )
    return out.dropna(subset=["ann_date"])


def _fetch_holder_reductions(ts_codes: list[str], start_date: str, end_date: str) -> pd.DataFrame:
    pro = _init_pro()
    rows: list[dict] = []
    for code in ts_codes:
        try:
            raw = pro.stk_holdertrade(ts_code=code, start_date=start_date, end_date=end_date)
        except Exception:
            raw = pd.DataFrame()
        time.sleep(RISK_EVENT_API_SLEEP_SEC)
        if raw is None or raw.empty:
            continue
        sub = raw.copy()
        sub["ann_date"] = sub["ann_date"].map(_parse_date)
        sub = sub[sub["in_de"].astype(str).str.upper() == "DE"]
        for _, r in sub.iterrows():
            ratio = pd.to_numeric(r.get("change_ratio"), errors="coerce")
            if pd.notna(ratio) and ratio < 0.3:
                continue
            rows.append(
                {
                    "ts_code": code,
                    "ann_date": r["ann_date"],
                    "title": f"{r.get('holder_name', '股东')}减持 {ratio:.2f}%",
                    "source": "holdertrade",
                    "event_type": "holder_reduction",
                }
            )
    return pd.DataFrame(rows)


def _expand_title_events(ts_code: str, ann_date: pd.Timestamp, title: str, source: str) -> list[dict]:
    types = classify_title(title)
    if not types:
        return []
    return [
        {
            "ts_code": ts_code,
            "ann_date": ann_date,
            "title": title,
            "source": source,
            "event_type": t,
        }
        for t in types
    ]


def _read_panel_cache() -> pd.DataFrame:
    empty = pd.DataFrame(
        columns=["as_of_date", "ts_code", "ann_date", "title", "source", "event_type"]
    )
    if not CACHE_PATH.exists():
        return empty
    df = pd.read_csv(CACHE_PATH, encoding="utf-8-sig")
    if df.empty:
        return empty
    if "as_of_date" in df.columns:
        df["as_of_date"] = pd.to_datetime(df["as_of_date"])
    df["ann_date"] = pd.to_datetime(df["ann_date"])
    return df


def save_risk_event_scores_snapshot(scores: pd.DataFrame, as_of: pd.Timestamp) -> Path:
    cols = [c for c in RISK_SCORE_COLS if c in scores.columns]
    out = scores[cols].copy()
    out.insert(0, "as_of_date", pd.Timestamp(as_of).normalize().strftime("%Y-%m-%d"))
    SCORES_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(SCORES_CACHE_PATH, index=False, encoding="utf-8-sig")
    return SCORES_CACHE_PATH


def load_risk_event_scores_snapshot(as_of: pd.Timestamp) -> pd.DataFrame | None:
    if not SCORES_CACHE_PATH.exists():
        return None
    df = pd.read_csv(SCORES_CACHE_PATH, encoding="utf-8-sig")
    if df.empty or "as_of_date" not in df.columns:
        return None
    snap_as_of = pd.Timestamp(df["as_of_date"].iloc[0]).normalize()
    if snap_as_of != pd.Timestamp(as_of).normalize():
        return None
    return df.drop(columns=["as_of_date"])


def get_risk_event_scores_for_recap(as_of: str | pd.Timestamp) -> pd.DataFrame:
    """Recap 专用：优先读 scores 快照，否则仅从 risk_events_panel.csv 计分，不联网。"""
    as_of_ts = pd.Timestamp(as_of)
    snap = load_risk_event_scores_snapshot(as_of_ts)
    if snap is not None:
        return snap
    return compute_risk_event_scores(
        default_candidate_codes(),
        as_of_ts,
        force_refresh=False,
        cache_only=True,
    )


def fetch_risk_events_panel(
    ts_codes: list[str],
    as_of: pd.Timestamp,
    *,
    force: bool = False,
    cache_only: bool = False,
) -> pd.DataFrame:
    if cache_only:
        return _read_panel_cache()

    as_of = pd.Timestamp(as_of).normalize()
    start = (as_of - pd.Timedelta(days=RISK_EVENT_LOOKBACK_DAYS)).strftime("%Y%m%d")
    end = as_of.strftime("%Y%m%d")

    prev_cache: pd.DataFrame | None = None
    if CACHE_PATH.exists():
        prev_cache = pd.read_csv(CACHE_PATH, encoding="utf-8-sig")
        if not force and prev_cache is not None and not prev_cache.empty and "as_of_date" in prev_cache.columns:
            prev_cache["as_of_date"] = pd.to_datetime(prev_cache["as_of_date"])
            prev_cache["ann_date"] = pd.to_datetime(prev_cache["ann_date"])
            cached_codes = prev_cache["ts_code"].nunique()
            need_codes = max(10, int(len(ts_codes) * 0.9))
            if (
                prev_cache["as_of_date"].max().normalize() >= as_of
                and cached_codes >= need_codes
            ):
                return prev_cache

    print(f"刷新风险事件缓存：{len(ts_codes)} 只，窗口 {start}–{end} …")
    event_rows: list[dict] = []
    for i, code in enumerate(ts_codes, 1):
        symbol = _ts_code_to_symbol(code)
        try:
            anns = _fetch_cninfo_announcements(symbol, start, end)
        except Exception as exc:
            print(f"  warning {code} cninfo: {exc}")
            anns = pd.DataFrame()
        for _, row in anns.iterrows():
            event_rows.extend(
                _expand_title_events(code, row["ann_date"], row["title"], row["source"])
            )
        if i % 20 == 0:
            print(f"  公告进度 {i}/{len(ts_codes)}")
        time.sleep(RISK_EVENT_API_SLEEP_SEC)

    holder_df = _fetch_holder_reductions(ts_codes, start, end)
    for _, row in holder_df.iterrows():
        event_rows.append(dict(row))

    if not event_rows:
        if prev_cache is not None and not prev_cache.empty:
            print(f"warning: 公告拉取为空，沿用旧缓存 ({len(prev_cache)} 条)")
            return prev_cache
        out = pd.DataFrame(
            columns=["as_of_date", "ts_code", "ann_date", "title", "source", "event_type"]
        )
    else:
        out = pd.DataFrame(event_rows)
        out["as_of_date"] = as_of
        out["ann_date"] = pd.to_datetime(out["ann_date"])
        out = out.sort_values(["ts_code", "ann_date", "event_type"]).drop_duplicates(
            subset=["ts_code", "ann_date", "event_type", "title"]
        )

    if not out.empty:
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        out.to_csv(CACHE_PATH, index=False, encoding="utf-8-sig")
        print(f"风险事件缓存: {CACHE_PATH} ({len(out)} 条)")
    else:
        print("warning: 风险事件缓存为空，未覆盖磁盘文件")
    return out


@dataclass(frozen=True)
class RiskEventSummary:
    risk_event_score: float
    risk_tier: str
    risk_event_tags: str
    risk_event_summary: str
    midterm_position_cap: str
    midterm_weight_mult: float


def _summarize_events(events: pd.DataFrame, as_of: pd.Timestamp) -> RiskEventSummary:
    if events.empty:
        return RiskEventSummary(0.0, "core", "", "", "full", 1.0)

    score = 0.0
    tag_weights: dict[str, float] = {}
    titles: list[str] = []
    as_of = pd.Timestamp(as_of).normalize()

    for _, row in events.iterrows():
        et = str(row["event_type"])
        base = float(EVENT_WEIGHTS.get(et, 0))
        if base <= 0:
            continue
        days_ago = int((as_of - pd.Timestamp(row["ann_date"]).normalize()).days)
        w = base * _decay_factor(days_ago)
        if w <= 0:
            continue
        score += w
        tag_weights[et] = tag_weights.get(et, 0.0) + w
        titles.append(f"{row['ann_date'].date()} {str(row['title'])[:40]}")

    score = float(min(100.0, score))
    tags = ",".join(k for k, _ in sorted(tag_weights.items(), key=lambda x: -x[1]))

    if score >= RISK_EVENT_EXCLUDE_THRESHOLD:
        tier, cap, mult = "exclude", "blocked", 0.0
    elif score >= RISK_EVENT_WATCH_THRESHOLD:
        tier, cap, mult = "watch", "half", RISK_EVENT_WATCH_WEIGHT
    else:
        tier, cap, mult = "core", "full", 1.0

    summary = "；".join(titles[:3])
    return RiskEventSummary(score, tier, tags, summary, cap, mult)


def compute_risk_event_scores(
    ts_codes: list[str],
    as_of: pd.Timestamp,
    *,
    force_refresh: bool = False,
    cache_only: bool = False,
) -> pd.DataFrame:
    if not RISK_EVENT_ENABLED:
        return pd.DataFrame(
            {
                "ts_code": ts_codes,
                "risk_event_score": 0.0,
                "risk_tier": "core",
                "risk_event_tags": "",
                "risk_event_summary": "",
                "midterm_position_cap": "full",
                "midterm_weight_mult": 1.0,
            }
        )

    panel = fetch_risk_events_panel(
        ts_codes, as_of, force=force_refresh, cache_only=cache_only
    )
    as_of = pd.Timestamp(as_of).normalize()
    window_start = as_of - pd.Timedelta(days=RISK_EVENT_LOOKBACK_DAYS)

    rows: list[dict] = []
    for code in ts_codes:
        sub = panel[(panel["ts_code"] == code) & (panel["ann_date"] >= window_start)]
        s = _summarize_events(sub, as_of)
        rows.append(
            {
                "ts_code": code,
                "risk_event_score": round(s.risk_event_score, 1),
                "risk_tier": s.risk_tier,
                "risk_event_tags": s.risk_event_tags,
                "risk_event_summary": s.risk_event_summary,
                "midterm_position_cap": s.midterm_position_cap,
                "midterm_weight_mult": s.midterm_weight_mult,
            }
        )
    return pd.DataFrame(rows)


def attach_risk_event_scores(
    df: pd.DataFrame,
    as_of: pd.Timestamp,
    *,
    force_refresh: bool = False,
) -> pd.DataFrame:
    out = df.copy()
    codes = out["ts_code"].dropna().unique().tolist()
    scores = compute_risk_event_scores(codes, as_of, force_refresh=force_refresh)
    drop_cols = [c for c in scores.columns if c != "ts_code" and c in out.columns]
    return out.drop(columns=drop_cols).merge(scores, on="ts_code", how="left")


def default_candidate_codes() -> list[str]:
    return [c for c, _ in CANDIDATE_STOCKS]


def _risk_tier_label(tier: str) -> str:
    return {"exclude": "剔除", "watch": "观察", "core": "正常"}.get(tier, tier)


def format_risk_event_recap_section(
    as_of: str | pd.Timestamp,
    *,
    name_map: dict[str, str] | None = None,
    scores: pd.DataFrame | None = None,
) -> str:
    """生成 daily recap 用的公告风控段落（只读磁盘缓存，不联网）。"""
    if not RISK_EVENT_ENABLED:
        return ""

    try:
        if scores is None:
            scores = get_risk_event_scores_for_recap(as_of)
    except Exception as exc:
        return f"## 中期公告风控（fund_v3）\n\n> 风险事件分加载失败: {exc}\n"

    if scores.empty:
        return "## 中期公告风控（fund_v3）\n\n（无风险事件数据）\n"

    if name_map:
        scores = scores.copy()
        scores["name"] = scores["ts_code"].map(name_map).fillna("")

    excl = scores[scores["risk_tier"] == "exclude"].sort_values(
        "risk_event_score", ascending=False
    )
    watch = scores[scores["risk_tier"] == "watch"].sort_values(
        "risk_event_score", ascending=False
    )

    lines = [
        "## 中期公告风控（fund_v3）",
        "",
        f"> 窗口近 **{RISK_EVENT_LOOKBACK_DAYS}** 日 | 剔除 ≥ **{RISK_EVENT_EXCLUDE_THRESHOLD}** | "
        f"观察 ≥ **{RISK_EVENT_WATCH_THRESHOLD}**（观察仓权重 ×{RISK_EVENT_WATCH_WEIGHT:.0%}）",
        "",
        f"- 全池：**{len(scores)}** 只 | 剔除 **{len(excl)}** | 观察 **{len(watch)}**",
        "",
    ]

    def _rows(df: pd.DataFrame, limit: int = 12) -> list[str]:
        out: list[str] = []
        for _, r in df.head(limit).iterrows():
            nm = r.get("name") or ""
            tag = str(r.get("risk_event_tags") or "—")
            summ = str(r.get("risk_event_summary") or "")[:60]
            if summ:
                summ = f" — {summ}"
            out.append(
                f"- **{r['ts_code']}** {nm} | 分 **{r['risk_event_score']:.0f}** | {tag}{summ}"
            )
        return out

    lines.append("### 剔除名单（不进中期 Top20%）")
    lines.append("")
    if excl.empty:
        lines.append("- （无）")
    else:
        lines.extend(_rows(excl))
        if len(excl) > 12:
            lines.append(f"- … 另有 {len(excl) - 12} 只，见 `output/risk_events_panel.csv`")
    lines.append("")
    lines.append("### 观察名单（可入选但半仓）")
    lines.append("")
    if watch.empty:
        lines.append("- （无）")
    else:
        lines.extend(_rows(watch))
    lines.append("")
    lines.append(
        "> 明细缓存：`output/risk_events_panel.csv` | 组合：`output/midterm_fund_v3_monthly.csv`"
    )
    lines.append("")
    return "\n".join(lines)
