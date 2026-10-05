# -*- coding: utf-8 -*-
"""
日内分化（6/3 式）：关注池 + 主线 6 的每日自动表。

默认用日线 OHLC 代理（上影占比、收盘位置、涨跌）。
若已用 script_fetch_focus_minute.py 拉取分钟线，则叠加「上午/下午」收益拆分。

分钟线数据源（本项目脚本）：
  Tushare Pro `stk_mins`（freq=1min，需积分，与日线同一 token）
  文档：https://tushare.pro/document/2?doc_id=109

其它常见来源：
  - AKShare 新浪：stock_zh_a_minute（symbol=sh688498 / sz002980）— `script_fetch_focus_minute.py --akshare`
  - AKShare 东财：stock_zh_a_hist_min_em（易 Connection reset，不推荐）
  - 券商/QMT、掘金、VeighNa 本地库（若已接实盘）
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from universe import STOCK_NAME_MAP, STOCK_THEME_TAGS, theme_tags_for
import logging

ROOT = Path(__file__).resolve().parent
INPUT_DATA = ROOT / "data" / "input_data.csv"
MINUTE_DIR = ROOT / "data" / "minute_bars"
OUTPUT_RECAP_DIR = ROOT / "output" / "recap"

MAINLINE_CODES = [
    "300308.SZ",
    "300502.SZ",
    "300394.SZ",
    "002281.SZ",
    "300570.SZ",
    "300548.SZ",
]

FOCUS_CODES = sorted(STOCK_THEME_TAGS.keys())

# 主线 6 + 6/3 强势收高三只：两日午后承接对比
COMPARE_WATCH_CODES = sorted(
    set(MAINLINE_CODES) | {"688498.SH", "601869.SH", "002980.SZ"}
)

USH_STRONG = 0.25
USH_PULLBACK = 0.35


def segment_for(ts_code: str) -> str:
    tags = "、".join(theme_tags_for(ts_code))
    if ts_code in MAINLINE_CODES:
        return "主线6"
    if "光芯片" in tags:
        return "光芯片"
    if any(k in tags for k in ("耦合", "贴片", "CPO设备", "测试设备")):
        return "设备"
    if any(k in tags for k in ("隔离", "光学", "光纤")):
        return "材料器件"
    if "算力" in tags or "AI芯片" in tags:
        return "算力"
    return "其它CPO"


def classify_row(ret_pct: float, ush: float) -> str:
    if pd.isna(ret_pct) or pd.isna(ush):
        return "—"
    if ret_pct <= 0:
        return "收跌"
    if ush > USH_PULLBACK:
        return "冲高回落"
    if ush <= USH_STRONG:
        return "强势收高"
    return "震荡分化"


def _load_ohlc(path: Path | None = None) -> pd.DataFrame:
    p = path or INPUT_DATA
    if not p.exists():
        raise FileNotFoundError(f"缺少 {p}，请先运行 script_0_download_daily.py")
    return pd.read_csv(p, parse_dates=["trade_date"])


def _minute_path(ts_code: str, trade_date: pd.Timestamp) -> Path:
    d = trade_date.strftime("%Y%m%d")
    return MINUTE_DIR / d / f"{ts_code.replace('.', '_')}.csv"


def _session_returns_from_minute(ts_code: str, trade_date: pd.Timestamp) -> dict | None:
    path = _minute_path(ts_code, trade_date)
    if not path.exists():
        return None
    m = pd.read_csv(path)
    if m.empty or "trade_time" not in m.columns:
        return None
    m["trade_time"] = pd.to_datetime(m["trade_time"])
    m = m.sort_values("trade_time")
    day = m["trade_time"].dt.date.iloc[0]
    m = m[m["trade_time"].dt.date == day]

    def _last_before(h: int, mi: int) -> float | None:
        sub = m[
            m["trade_time"]
            <= pd.Timestamp(year=day.year, month=day.month, day=day.day, hour=h, minute=mi)
        ]
        if sub.empty:
            return None
        return float(sub.iloc[-1]["close"])

    def _first_after(h: int, mi: int) -> float | None:
        sub = m[
            m["trade_time"]
            >= pd.Timestamp(year=day.year, month=day.month, day=day.day, hour=h, minute=mi)
        ]
        if sub.empty:
            return None
        return float(sub.iloc[0]["close"])

    open_p = float(m.iloc[0]["open"]) if "open" in m.columns else float(m.iloc[0]["close"])
    close_p = float(m.iloc[-1]["close"])
    am_end = _last_before(11, 30)
    pm_start = _first_after(13, 0)
    if am_end is None or pm_start is None or open_p <= 0 or pm_start <= 0:
        return None
    am_ret = (am_end / open_p - 1) * 100
    pm_ret = (close_p / pm_start - 1) * 100
    return {
        "am_ret_pct": am_ret,
        "pm_ret_pct": pm_ret,
        "pm_vs_am": pm_ret - am_ret,
        "minute_label": (
            "午后走弱"
            if am_ret > 1.0 and pm_ret < 0
            else "午后承压"
            if am_ret > 0 and pm_ret < am_ret * 0.3
            else "午后偏强"
            if pm_ret >= am_ret
            else "均衡"
        ),
    }


def build_divergence_table(
    as_of: pd.Timestamp | str | None = None,
    *,
    ohlc_path: Path | None = None,
    include_prev_day: bool = True,
) -> pd.DataFrame:
    df = _load_ohlc(ohlc_path)
    df = df[df["ts_code"].isin(FOCUS_CODES)].copy()
    dates = sorted(df["trade_date"].unique())
    if not dates:
        raise ValueError("关注池无行情")
    if as_of is None:
        as_of = dates[-1]
    else:
        as_of = pd.Timestamp(as_of)
    if as_of not in dates:
        as_of = dates[-1]

    prev_dates = [d for d in dates if d < as_of]
    prev = prev_dates[-1] if prev_dates else None

    day = df[df["trade_date"] == as_of].set_index("ts_code")
    prev_close = (
        df[df["trade_date"] == prev].set_index("ts_code")["close"] if prev is not None else None
    )

    rows = []
    for code in FOCUS_CODES:
        if code not in day.index:
            continue
        r = day.loc[code]
        hl = float(r["high"] - r["low"])
        ush = (float(r["high"] - r["close"]) / hl) if hl > 0 else np.nan
        cp = (float(r["close"] - r["low"]) / hl) if hl > 0 else np.nan
        if prev_close is not None and code in prev_close.index and prev_close[code] > 0:
            ret = (float(r["close"]) / float(prev_close[code]) - 1) * 100
        else:
            ret = np.nan

        ush_prev = np.nan
        if include_prev_day and prev is not None:
            pr = df[(df["trade_date"] == prev) & (df["ts_code"] == code)]
            if not pr.empty:
                pr0 = pr.iloc[0]
                phl = float(pr0["high"] - pr0["low"])
                if phl > 0:
                    ush_prev = (float(pr0["high"] - pr0["close"]) / phl)

        row = {
            "trade_date": as_of.strftime("%Y-%m-%d"),
            "ts_code": code,
            "name": STOCK_NAME_MAP.get(code, ""),
            "segment": segment_for(code),
            "is_mainline": code in MAINLINE_CODES,
            "ret_pct": ret,
            "upper_shadow": ush,
            "close_pos": cp,
            "divergence": classify_row(ret, ush),
            "ush_prev": ush_prev,
            "ush_delta": (ush - ush_prev) if pd.notna(ush_prev) else np.nan,
        }
        minute = _session_returns_from_minute(code, as_of)
        if minute:
            row.update(minute)
        rows.append(row)

    out = pd.DataFrame(rows)
    return out.sort_values(
        by=["is_mainline", "segment", "divergence", "ret_pct"],
        ascending=[False, True, True, False],
        na_position="last",
    ).reset_index(drop=True)


def _table_md(sub: pd.DataFrame, title: str) -> str:
    if sub.empty:
        return f"### {title}\n\n> （无数据）\n"
    view = sub.copy()
    cols = [
        c
        for c in [
            "name",
            "segment",
            "ret_pct",
            "upper_shadow",
            "close_pos",
            "divergence",
            "ush_delta",
            "am_ret_pct",
            "pm_ret_pct",
            "minute_label",
        ]
        if c in view.columns
    ]
    view = view[cols]
    if "ret_pct" in view.columns:
        view["ret_pct"] = view["ret_pct"].map(lambda x: f"{x:+.2f}%" if pd.notna(x) else "—")
    if "upper_shadow" in view.columns:
        view["upper_shadow"] = view["upper_shadow"].map(
            lambda x: f"{x:.0%}" if pd.notna(x) else "—"
        )
    if "close_pos" in view.columns:
        view["close_pos"] = view["close_pos"].map(lambda x: f"{x:.0%}" if pd.notna(x) else "—")
    if "ush_delta" in view.columns:
        view["ush_delta"] = view["ush_delta"].map(
            lambda x: f"{x:+.0%}" if pd.notna(x) else "—"
        )
    for c in ("am_ret_pct", "pm_ret_pct"):
        if c in view.columns:
            view[c] = view[c].map(lambda x: f"{x:+.2f}%" if pd.notna(x) else "—")
    labels = {
        "name": "名称",
        "segment": "分段",
        "ret_pct": "涨跌",
        "upper_shadow": "上影",
        "close_pos": "收位",
        "divergence": "分化",
        "ush_delta": "上影Δ",
        "am_ret_pct": "上午",
        "pm_ret_pct": "下午",
        "minute_label": "分钟",
    }
    header = "| " + " | ".join(labels.get(c, c) for c in cols) + " |"
    sep = "| " + " | ".join(["---"] * len(cols)) + " |"
    body = ["| " + " | ".join(str(v) for v in row) + " |" for row in view.values]
    return f"### {title}\n\n" + "\n".join([header, sep, *body]) + "\n"


def format_divergence_recap_section(
    as_of: str | None = None,
    *,
    ohlc_path: Path | None = None,
) -> tuple[str, Path | None]:
    try:
        tbl = build_divergence_table(as_of, ohlc_path=ohlc_path)
    except Exception as exc:
        logging.warning("[SILENT-FAIL] 日内分化表生成失败: %s", exc)
        return f"> 日内分化表生成失败: {exc}\n", None

    d = tbl["trade_date"].iloc[0]
    counts = tbl["divergence"].value_counts()
    summary = "、".join(f"{k} {v}只" for k, v in counts.items())
    has_minute = "minute_label" in tbl.columns and tbl["minute_label"].notna().any()
    src = (
        "日线 OHLC + **分钟线**（`data/minute_bars/`）"
        if has_minute
        else "日线 OHLC（上影≈午后回落；补分钟线请运行 `script_fetch_focus_minute.py`）"
    )

    lines = [
        "## 日内分化（6/3 式 · 关注池 + 主线 6）",
        "",
        f"> 数据日：**{d}** | 来源：{src}",
        f"> 池内均涨 **{tbl['ret_pct'].mean():+.2f}%**，均上影 **{tbl['upper_shadow'].mean():.0%}** | {summary}",
        "",
        "| 分化类型 | 含义 |",
        "|---|---|",
        "| **强势收高** | 收涨且上影≤25% |",
        "| **冲高回落** | 收涨且上影>35% |",
        "| **震荡分化** | 收涨，上影居中 |",
        "| **收跌** | 当日收阴 |",
        "",
        _table_md(tbl[tbl["is_mainline"]], "主线 6"),
        _table_md(tbl[~tbl["is_mainline"]], f"关注池其余（{int((~tbl['is_mainline']).sum())} 只）"),
        "",
        minute_data_doc(),
    ]

    file_date = datetime.now().strftime("%Y%m%d")
    OUTPUT_RECAP_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = OUTPUT_RECAP_DIR / f"divergence_focus_{file_date}.csv"
    tbl.to_csv(csv_path, index=False, encoding="utf-8-sig")
    lines.append(f"> CSV：`output/recap/{csv_path.name}`\n")
    compare_md = format_two_day_compare_section(as_of, ohlc_path=ohlc_path)
    if compare_md:
        lines.extend(["", compare_md])

    return "\n".join(lines), csv_path


def _day_metrics(ts_code: str, trade_date: pd.Timestamp, ohlc: pd.DataFrame) -> dict | None:
    row = ohlc[(ohlc["trade_date"] == trade_date) & (ohlc["ts_code"] == ts_code)]
    if row.empty:
        return None
    r = row.iloc[0]
    prev = ohlc[
        (ohlc["ts_code"] == ts_code) & (ohlc["trade_date"] < trade_date)
    ].sort_values("trade_date")
    if prev.empty or float(prev.iloc[-1]["close"]) <= 0:
        ret = np.nan
    else:
        ret = (float(r["close"]) / float(prev.iloc[-1]["close"]) - 1) * 100
    hl = float(r["high"] - r["low"])
    ush = (float(r["high"] - r["close"]) / hl) if hl > 0 else np.nan
    cp = (float(r["close"] - r["low"]) / hl) if hl > 0 else np.nan
    out = {
        "ret_pct": ret,
        "divergence": classify_row(ret, ush),
        "upper_shadow": ush,
        "close_pos": cp,
    }
    minute = _session_returns_from_minute(ts_code, trade_date)
    if minute:
        am, pm = minute["am_ret_pct"], minute["pm_ret_pct"]
        out["am_ret_pct"] = am
        out["pm_ret_pct"] = pm
        out["minute_label"] = minute["minute_label"]
        if am > 0.5 and pm < 0:
            out["pm_giveback_pct"] = -pm / am * 100
    return out


def build_two_day_compare_table(
    curr: pd.Timestamp | str,
    prev: pd.Timestamp | str | None = None,
    *,
    ohlc_path: Path | None = None,
) -> pd.DataFrame:
    ohlc = _load_ohlc(ohlc_path)
    dates = sorted(ohlc["trade_date"].unique())
    curr = pd.Timestamp(curr)
    if curr not in dates:
        curr = dates[-1]
    if prev is None:
        older = [d for d in dates if d < curr]
        if not older:
            return pd.DataFrame()
        prev = older[-1]
    else:
        prev = pd.Timestamp(prev)
        if prev not in dates:
            older = [d for d in dates if d < curr]
            prev = older[-1] if older else prev

    rows = []
    for code in COMPARE_WATCH_CODES:
        m_curr = _day_metrics(code, curr, ohlc)
        m_prev = _day_metrics(code, prev, ohlc)
        if m_curr is None and m_prev is None:
            continue
        row = {
            "ts_code": code,
            "name": STOCK_NAME_MAP.get(code, ""),
            "is_mainline": code in MAINLINE_CODES,
            "curr_date": curr.strftime("%Y-%m-%d"),
            "prev_date": prev.strftime("%Y-%m-%d"),
        }
        for prefix, m in (("curr", m_curr), ("prev", m_prev)):
            if m is None:
                continue
            for k, v in m.items():
                row[f"{prefix}_{k}"] = v
        if m_curr and m_prev:
            if pd.notna(m_curr.get("pm_ret_pct")) and pd.notna(m_prev.get("pm_ret_pct")):
                row["delta_pm"] = m_curr["pm_ret_pct"] - m_prev["pm_ret_pct"]
            if pd.notna(m_curr.get("ret_pct")) and pd.notna(m_prev.get("ret_pct")):
                row["delta_ret"] = m_curr["ret_pct"] - m_prev["ret_pct"]
            if m_curr.get("divergence") != m_prev.get("divergence"):
                row["div_shift"] = f"{m_prev['divergence']}→{m_curr['divergence']}"
            else:
                row["div_shift"] = str(m_curr.get("divergence", "—"))
        rows.append(row)

    out = pd.DataFrame(rows)
    if out.empty:
        return out
    sort_pm = "curr_pm_ret_pct" if "curr_pm_ret_pct" in out.columns else "curr_ret_pct"
    return out.sort_values(
        by=["is_mainline", sort_pm],
        ascending=[False, False],
        na_position="last",
    ).reset_index(drop=True)


def format_two_day_compare_section(
    as_of: str | None = None,
    *,
    ohlc_path: Path | None = None,
) -> str:
    ohlc = _load_ohlc(ohlc_path)
    dates = sorted(ohlc["trade_date"].unique())
    if len(dates) < 2:
        return ""
    curr = pd.Timestamp(as_of) if as_of else dates[-1]
    if curr not in dates:
        curr = dates[-1]
    prev = [d for d in dates if d < curr][-1]
    tbl = build_two_day_compare_table(curr, prev, ohlc_path=ohlc_path)
    if tbl.empty:
        return ""

    has_minute = tbl["curr_pm_ret_pct"].notna().any() if "curr_pm_ret_pct" in tbl.columns else False
    curr_s = curr.strftime("%Y-%m-%d")
    prev_s = prev.strftime("%Y-%m-%d")

    main = tbl[tbl["is_mainline"]]
    strong = tbl[~tbl["is_mainline"]]

    def _fmt_row(r: pd.Series) -> list[str]:
        def g(col: str, pct: bool = False) -> str:
            if col not in r or pd.isna(r[col]):
                return "—"
            v = r[col]
            if pct:
                return f"{v:+.2f}%"
            return str(v)

        return [
            str(r.get("name", "")),
            g("prev_ret_pct", True),
            g("prev_pm_ret_pct", True),
            g("prev_divergence"),
            g("curr_ret_pct", True),
            g("curr_pm_ret_pct", True),
            g("curr_divergence"),
            g("delta_pm", True) if "delta_pm" in r else "—",
            r.get("div_shift", "—") if pd.notna(r.get("div_shift")) else "—",
        ]

    header = (
        "| 名称 | "
        f"{prev_s}涨跌 | {prev_s}下午 | {prev_s}分化 | "
        f"{curr_s}涨跌 | {curr_s}下午 | {curr_s}分化 | "
        "Δ下午 | 分化变化 |"
    )
    sep = "|" + "---|" * 9

    def _block(sub: pd.DataFrame, title: str) -> list[str]:
        if sub.empty:
            return []
        lines = [f"### {title}", "", header, sep]
        for _, r in sub.iterrows():
            cells = _fmt_row(r)
            lines.append("| " + " | ".join(cells) + " |")
        return lines + [""]

    today_cal = datetime.now().strftime("%Y-%m-%d")
    lines = [
        f"## 两日对比（午后承接 · {curr_s} vs {prev_s}）",
        "",
    ]
    if today_cal != curr_s:
        today_tag = datetime.now().strftime("%Y%m%d")
        lines.append(
            f"> 复盘生成日 **{today_cal}**；行情最新 **{curr_s}**。"
            f"若 **{today_cal}** 已收盘，请运行 `script_0_download_daily.py` 与 "
            f"`script_fetch_focus_minute.py --akshare --date {today_tag}` 后重新生成复盘，"
            f"本表将自动变为 **{today_cal} vs {curr_s}**。\n"
        )
    lines.append(
        f"> **{curr_s}** 相对 **{prev_s}**："
        + (
            "含分钟线时 **Δ下午>0** 表示今日午后比昨日跌得少（承接改善）。"
            if has_minute
            else "补分钟线后可看下午列；当前仅日线。"
        )
    )
    lines.append("")

    if "div_shift" in tbl.columns:
        main_flip = tbl[
            tbl["is_mainline"] & tbl["div_shift"].astype(str).str.contains("→")
        ]
        if not main_flip.empty:
            lines.append(
                f"> **主线**：{len(main_flip)} 只分化类型较 {prev_s} 发生变化（典型 **6/3 式** 由强势转冲高回落）。\n"
            )
    lines.append("")

    if not has_minute:
        lines.append(
            f"> 提示：`{curr_s}` 分钟线未就绪或交易日未收盘；"
            f"`python script_fetch_focus_minute.py --akshare --date {curr.strftime('%Y%m%d')}`\n"
        )

    lines.extend(_block(main, "主线 6"))
    lines.extend(_block(strong, "强势观察（源杰 / 长飞 / 华盛昌）"))

    if has_minute and "delta_pm" in tbl.columns:
        best = tbl.dropna(subset=["curr_pm_ret_pct"]).sort_values("curr_pm_ret_pct", ascending=False)
        if not best.empty:
            b = best.iloc[0]
            lines.append(
                f"> 今日午后相对最好：**{b['name']}**（下午 {b['curr_pm_ret_pct']:+.2f}%，"
                f"较昨日 Δ{b.get('delta_pm', float('nan')):+.2f}%）\n"
            )
    return "\n".join(lines)


def minute_data_doc() -> str:
    return """\
#### 分钟线从哪里抓？

| 方式 | 说明 |
|------|------|
| **本项目** | `python script_fetch_focus_minute.py --akshare --date YYYYMMDD` → `data/minute_bars/` |
| **Tushare Pro** | `stk_mins`（无 `--akshare`）；需积分 |
| **AKShare 新浪** | `stock_zh_a_minute`（`sh688498`/`sz002980`）；东财 `hist_min_em` 易断连 |
| **本地终端** | QMT / VeighNa 导出 CSV 放到上述目录，列名含 `trade_time, open, high, low, close` |
"""
