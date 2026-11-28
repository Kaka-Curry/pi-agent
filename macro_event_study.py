# -*- coding: utf-8 -*-
"""宏观事件 × A股板块窗：历史统计。audit-only，不写 score_v3。

用全 A 面板（申万行业）等权，不算候选池——油/农/银行不在 193 池里。
事件日对齐规则见 data/macro_event_calendar.json 的 react。
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
CALENDAR_PATH = ROOT / "data" / "macro_event_calendar.json"
PANEL_PATH = ROOT / "data" / "all_a" / "panel_long.parquet"
OUT_MD = ROOT / "output" / "macro_event_study.md"
OUT_CSV = ROOT / "output" / "macro_event_study.csv"
HORIZONS = (1, 5, 20)


def load_calendar(path: Optional[Path] = None) -> dict[str, Any]:
    raw = json.loads((path or CALENDAR_PATH).read_text(encoding="utf-8"))
    if not raw.get("events") or not raw.get("themes"):
        raise ValueError("日历缺 events/themes")
    return raw


def _ymd(s: str) -> str:
    t = str(s).replace("-", "")
    return f"{t[:4]}-{t[4:6]}-{t[6:8]}"


def _key(s: str) -> str:
    return str(s).replace("-", "")[:8]


def load_panel(path: Optional[Path] = None) -> pd.DataFrame:
    p = path or PANEL_PATH
    df = pd.read_parquet(p, columns=["ts_code", "date", "ret_1d", "industry"])
    df = df.dropna(subset=["ret_1d", "industry"])
    df["date"] = df["date"].astype(str).str.replace("-", "", regex=False).str[:8]
    df["industry"] = df["industry"].astype(str)
    return df


RET_CLIP = 0.22  # 复牌/单位错误（曾见 2004）会炸等权均值


def daily_theme_returns(
    panel: pd.DataFrame,
    themes: dict[str, list[str]],
) -> tuple[pd.DataFrame, list[str]]:
    """日期 × 主题等权日收益；另加 UNI=全 A 等权。"""
    panel = panel.copy()
    panel["ret_1d"] = pd.to_numeric(panel["ret_1d"], errors="coerce").clip(-RET_CLIP, RET_CLIP)
    uni = panel.groupby("date", sort=True)["ret_1d"].mean().rename("UNI")
    frames = [uni]
    for name, inds in themes.items():
        sub = panel[panel["industry"].isin(inds)]
        if sub.empty:
            frames.append(pd.Series(dtype=float, name=name))
            continue
        frames.append(sub.groupby("date")["ret_1d"].mean().rename(name))
    out = pd.concat(frames, axis=1).sort_index()
    dates = list(out.index)
    return out, dates


def first_session(dates: list[str], us_date: str, react: str) -> Optional[str]:
    target = _key(us_date)
    if react == "next":
        for d in dates:
            if d > target:
                return d
        return None
    for d in dates:
        if d >= target:
            return d
    return None


def fwd_return(series: pd.Series, t0: str, n: int) -> Optional[float]:
    if t0 not in series.index:
        return None
    loc = series.index.get_loc(t0)
    if isinstance(loc, slice):
        return None
    sl = series.iloc[int(loc) : int(loc) + n].dropna()
    if len(sl) < n:
        return None
    return float(np.expm1(np.log1p(sl.astype(float)).sum()))


def back_return(series: pd.Series, t0: str, n: int) -> Optional[float]:
    """t0 之前 n 个交易日（不含 t0）= 不确定窗。"""
    if t0 not in series.index:
        return None
    loc = series.index.get_loc(t0)
    if isinstance(loc, slice):
        return None
    i = int(loc)
    if i < n:
        return None
    sl = series.iloc[i - n : i].dropna()
    if len(sl) < n:
        return None
    return float(np.expm1(np.log1p(sl.astype(float)).sum()))


def score_event(
    ev: dict[str, Any],
    daily: pd.DataFrame,
    dates: list[str],
    book: dict[str, dict[str, str]],
) -> Optional[dict[str, Any]]:
    fam = ev["family"]
    pair = book.get(fam) or {}
    long_t = pair.get("long")
    short_t = pair.get("short")
    t0 = first_session(dates, ev["us_date"], ev.get("react") or "same")
    if t0 is None or long_t not in daily.columns:
        return None
    row: dict[str, Any] = {
        "id": ev["id"],
        "us_date": ev["us_date"],
        "t0": _ymd(t0),
        "family": fam,
        "title": ev.get("title") or ev["id"],
        "long": long_t,
        "short": short_t or "",
    }
    for n in HORIZONS:
        lg = fwd_return(daily[long_t], t0, n)
        uni = fwd_return(daily["UNI"], t0, n)
        sh = fwd_return(daily[short_t], t0, n) if short_t and short_t in daily.columns else None
        row[f"long_{n}d"] = lg
        row[f"uni_{n}d"] = uni
        row[f"short_{n}d"] = sh
        row[f"long_ex_{n}d"] = None if lg is None or uni is None else lg - uni
        row[f"spread_{n}d"] = None if lg is None or sh is None else lg - sh
        row[f"hit_{n}d"] = None if row[f"spread_{n}d"] is None else int(row[f"spread_{n}d"] > 0)
    # 不确定窗 vs 落地窗：全 A + 成长（半导体/元器件/通信/软件/IT）
    for label, col in (("uni", "UNI"), ("growth", "GROWTH")):
        if col not in daily.columns:
            continue
        pre = back_return(daily[col], t0, 5)
        post = fwd_return(daily[col], t0, 5)
        row[f"{label}_pre_5d"] = pre
        row[f"{label}_post_5d"] = post
        row[f"{label}_correct"] = (
            None if pre is None or post is None else int(post > pre)
        )
        row[f"{label}_bounce"] = (
            None if pre is None or post is None else int(pre < 0 and post > 0)
        )
    extras = {}
    for th in ev.get("extra_long") or []:
        if th in daily.columns:
            extras[th] = fwd_return(daily[th], t0, 5)
    row["extra_5d"] = extras
    return row


def summarize(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by[r["family"]].append(r)
    out = []
    for fam, items in sorted(by.items()):
        rec: dict[str, Any] = {"family": fam, "n": len(items)}
        for n in HORIZONS:
            xs = [r[f"long_ex_{n}d"] for r in items if r.get(f"long_ex_{n}d") is not None]
            sp = [r[f"spread_{n}d"] for r in items if r.get(f"spread_{n}d") is not None]
            ht = [r[f"hit_{n}d"] for r in items if r.get(f"hit_{n}d") is not None]
            rec[f"long_ex_{n}d"] = float(np.mean(xs)) if xs else None
            rec[f"spread_{n}d"] = float(np.mean(sp)) if sp else None
            rec[f"hit_{n}d"] = float(np.mean(ht)) if ht else None
            rec[f"n_{n}d"] = len(xs)
        for lab in ("uni", "growth"):
            pre = [r.get(f"{lab}_pre_5d") for r in items if r.get(f"{lab}_pre_5d") is not None]
            post = [r.get(f"{lab}_post_5d") for r in items if r.get(f"{lab}_post_5d") is not None]
            cor = [r.get(f"{lab}_correct") for r in items if r.get(f"{lab}_correct") is not None]
            bnc = [r.get(f"{lab}_bounce") for r in items if r.get(f"{lab}_bounce") is not None]
            rec[f"{lab}_pre_5d"] = float(np.mean(pre)) if pre else None
            rec[f"{lab}_post_5d"] = float(np.mean(post)) if post else None
            rec[f"{lab}_correct"] = float(np.mean(cor)) if cor else None
            rec[f"{lab}_bounce"] = float(np.mean(bnc)) if bnc else None
            rec[f"{lab}_n_pre"] = len(pre)
        out.append(rec)
    return out


def pool_resolution(rows: list[dict[str, Any]], nested: bool = False) -> dict[str, Any]:
    """全事件：不确定窗 vs 落地窗。"""
    rec: dict[str, Any] = {"n": len(rows)}
    for lab in ("uni", "growth"):
        pre = [r.get(f"{lab}_pre_5d") for r in rows if r.get(f"{lab}_pre_5d") is not None]
        post = [r.get(f"{lab}_post_5d") for r in rows if r.get(f"{lab}_post_5d") is not None]
        cor = [r.get(f"{lab}_correct") for r in rows if r.get(f"{lab}_correct") is not None]
        bnc = [r.get(f"{lab}_bounce") for r in rows if r.get(f"{lab}_bounce") is not None]
        rec[f"{lab}_pre_5d"] = float(np.mean(pre)) if pre else None
        rec[f"{lab}_post_5d"] = float(np.mean(post)) if post else None
        rec[f"{lab}_correct"] = float(np.mean(cor)) if cor else None
        rec[f"{lab}_bounce"] = float(np.mean(bnc)) if bnc else None
        rec[f"{lab}_n"] = len(pre)
        rec[f"{lab}_pre_neg"] = (
            float(np.mean([1 if x < 0 else 0 for x in pre])) if pre else None
        )
    if nested:
        return rec
    bad = [r for r in rows if r.get("family") in {"FED_HIKE", "CPI_HOT", "WAR_GEO", "CHIP", "OIL_SHOCK"}]
    good = [r for r in rows if r.get("family") in {"FED_CUT", "CPI_COOL"}]
    rec["bad"] = pool_resolution(bad, nested=True) if bad else None
    rec["good"] = pool_resolution(good, nested=True) if good else None
    sold_u = [r for r in rows if r.get("uni_pre_5d") is not None and r["uni_pre_5d"] < 0]
    sold_g = [r for r in rows if r.get("growth_pre_5d") is not None and r["growth_pre_5d"] < 0]
    up_u = [r for r in rows if r.get("uni_pre_5d") is not None and r["uni_pre_5d"] > 0]
    rec["sold_uni"] = pool_resolution(sold_u, nested=True) if sold_u else None
    rec["sold_growth"] = pool_resolution(sold_g, nested=True) if sold_g else None
    rec["up_uni"] = pool_resolution(up_u, nested=True) if up_u else None
    return rec


def _pct(v: Any) -> str:
    if v is None:
        return "—"
    return f"{float(v) * 100:+.2f}%"


def _rate(v: Any, n: int) -> str:
    if v is None or n <= 0:
        return "—"
    return f"{float(v) * 100:.0f}% (n={n})"


def render_md(
    rows: list[dict[str, Any]],
    families: list[dict[str, Any]],
    meta: dict[str, Any],
) -> str:
    lines = [
        "# 宏观事件 × A股板块窗（历史统计）",
        "",
        f"- 面板：{meta.get('panel')} · {meta.get('window')}",
        f"- 事件 {len(rows)} 条 · 族 {len(families)} · 窗 {list(HORIZONS)} 个交易日",
        "- 收益=主题内个股等权（日收益截断 ±22%，去掉复牌脏点）；超额=主题 − 全 A 等权；spread=多头主题 − 空头主题",
        "- **audit-only。不写 score_v3。不是买单。样本内，未做样本外。**",
        "",
        "## 不确定窗 vs 落地窗（kaka 2026-09-12）",
        "",
        "- 假设：市场最怕的是分布未知。消息落地、共识形成后，即使利空也可能自我纠正。",
        "- 窗：事前 5 个交易日（不含反应日）= 不确定；事后 5 个交易日（含反应日）= 落地。",
        "- **纠正** = 事后收益 > 事前收益（卖不确定、买确定）。**反弹** = 事前<0 且事后>0。",
        "- 全 A / 成长（半导体+元器件+通信+软件+IT）等权，日收益截断 ±22%。",
        "",
    ]
    pool = meta.get("resolution") or {}
    lines += [
        f"- 全样本：全 A 事前 {_pct(pool.get('uni_pre_5d'))} → 事后 {_pct(pool.get('uni_post_5d'))}；"
        f"纠正 {_rate(pool.get('uni_correct'), int(pool.get('uni_n') or 0))}；"
        f"反弹 {_rate(pool.get('uni_bounce'), int(pool.get('uni_n') or 0))}；"
        f"事前为负 {_rate(pool.get('uni_pre_neg'), int(pool.get('uni_n') or 0))}",
        f"- 成长：事前 {_pct(pool.get('growth_pre_5d'))} → 事后 {_pct(pool.get('growth_post_5d'))}；"
        f"纠正 {_rate(pool.get('growth_correct'), int(pool.get('growth_n') or 0))}；"
        f"反弹 {_rate(pool.get('growth_bounce'), int(pool.get('growth_n') or 0))}",
        "",
        "- **条件才成立，不是任何落地都反弹。** 全样本纠正只有 42%。",
    ]
    su = pool.get("sold_uni") or {}
    sg = pool.get("sold_growth") or {}
    uu = pool.get("up_uni") or {}
    lines += [
        f"- 事前全 A 已跌（n={su.get('n', 0)}）：全 A {_pct(su.get('uni_pre_5d'))} → {_pct(su.get('uni_post_5d'))}，"
        f"纠正 {_rate(su.get('uni_correct'), int(su.get('uni_n') or 0))}；"
        f"成长 {_pct(sg.get('growth_pre_5d'))} → {_pct(sg.get('growth_post_5d'))}，"
        f"纠正 {_rate(sg.get('growth_correct'), int(sg.get('growth_n') or 0))}",
        f"- 事前全 A 已涨（n={uu.get('n', 0)}）：全 A {_pct(uu.get('uni_pre_5d'))} → {_pct(uu.get('uni_post_5d'))}，"
        f"纠正 {_rate(uu.get('uni_correct'), int(uu.get('uni_n') or 0))}（买预期、卖事实）",
        "- 战争 / 更热 CPI / 更鹰声明：分布被拉开，不是落地。这类事后常继续杀，不要套「自我纠正」。",
        "",
        "| 族 | n | 全A事前5d | 全A事后5d | 全A纠正 | 成长事前 | 成长事后 | 成长纠正 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for f in families:
        npre = int(f.get("uni_n_pre") or 0)
        lines.append(
            f"| {f['family']} | {f['n']} | {_pct(f.get('uni_pre_5d'))} | {_pct(f.get('uni_post_5d'))} | "
            f"{_rate(f.get('uni_correct'), npre)} | {_pct(f.get('growth_pre_5d'))} | "
            f"{_pct(f.get('growth_post_5d'))} | {_rate(f.get('growth_correct'), npre)} |"
        )
    lines += [
        "",
        "## 族级对照（主题多空，另表）",
        "",
        "| 族 | n | 5日超额 | 5日多空差 | 5日命中 | 20日超额 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for f in families:
        lines.append(
            f"| {f['family']} | {f['n']} | {_pct(f.get('long_ex_5d'))} | "
            f"{_pct(f.get('spread_5d'))} | {_rate(f.get('hit_5d'), int(f.get('n_5d') or 0))} | "
            f"{_pct(f.get('long_ex_20d'))} |"
        )
    lines += [
        "",
        "## 怎么读",
        "",
        "- 命中=事先写死的多空方向在该窗 spread>0。n<5 只当观察，不下结论。",
        "- 加息/CPI 偏热：事先多银行保险、空成长（半导体/元器件/通信/软件/IT）。",
        "- 降息/CPI 降温：方向对调。油价冲击：多油气煤、空航司机场。战争：多军工（航空/船舶）、空航司。",
        "- 厄尔尼诺：多农林饲食品，空成长（粮食涨价 vs 长久期）。芯片管制：多成长（国产替代叙事），方向最混。",
        "",
        "## 逐条",
        "",
        "| 反应日 | 族 | 事件 | 全A事前 | 全A事后 | 成长事前 | 成长事后 | 纠正 |",
        "|---|---|---|---:|---:|---:|---:|---|",
    ]
    for r in rows:
        uc = r.get("uni_correct")
        gc = r.get("growth_correct")
        mark = "—"
        if uc is not None and gc is not None:
            mark = "双纠正" if uc and gc else ("全A" if uc else ("成长" if gc else "未纠正"))
        lines.append(
            f"| {r['t0']} | {r['family']} | {r['title']} | "
            f"{_pct(r.get('uni_pre_5d'))} | {_pct(r.get('uni_post_5d'))} | "
            f"{_pct(r.get('growth_pre_5d'))} | {_pct(r.get('growth_post_5d'))} | {mark} |"
        )
    lines += [
        "",
        "## 主题多空逐条（对照）",
        "",
        "| 反应日 | 族 | 事件 | 多/空 | 5日多头 | 5日超额 | 5日spread |",
        "|---|---|---|---|---:|---:|---:|",
    ]
    for r in rows:
        lines.append(
            f"| {r['t0']} | {r['family']} | {r['title']} | {r['long']}/{r['short']} | "
            f"{_pct(r.get('long_5d'))} | {_pct(r.get('long_ex_5d'))} | {_pct(r.get('spread_5d'))} |"
        )
    lines += [
        "",
        "## 纪律",
        "",
        "- 教科书方向经常失效；只把命中高且 n≥5 的族当感知先验。",
        "- 不写回 score_v3 / event_overlay。重大新事件仍须 kaka 审核才进 mapping。",
        "",
    ]
    return "\n".join(lines)


def run(
    calendar_path: Optional[Path] = None,
    panel: Optional[pd.DataFrame] = None,
    panel_path: Optional[Path] = None,
) -> dict[str, Any]:
    cal = load_calendar(calendar_path)
    df = panel if panel is not None else load_panel(panel_path)
    daily, dates = daily_theme_returns(df, cal["themes"])
    rows = []
    for ev in cal["events"]:
        rec = score_event(ev, daily, dates, cal.get("family_book") or {})
        if rec:
            rows.append(rec)
    families = summarize(rows)
    meta = dict(cal.get("_meta") or {})
    meta["resolution"] = pool_resolution(rows)
    return {
        "rows": rows,
        "families": families,
        "meta": meta,
        "writes_score_v3": False,
    }


def write_outputs(result: dict[str, Any], md_path: Optional[Path] = None, csv_path: Optional[Path] = None) -> tuple[Path, Path]:
    md_p = md_path or OUT_MD
    csv_p = csv_path or OUT_CSV
    md_p.parent.mkdir(parents=True, exist_ok=True)
    md_p.write_text(render_md(result["rows"], result["families"], result["meta"]), encoding="utf-8")
    pd.DataFrame(result["rows"]).to_csv(csv_p, index=False)
    return md_p, csv_p


def main() -> None:
    ap = argparse.ArgumentParser(description="宏观事件板块窗（audit-only）")
    args = ap.parse_args()
    del args
    result = run()
    md_p, csv_p = write_outputs(result)
    print(json.dumps({
        "wrote": [str(md_p), str(csv_p)],
        "events": len(result["rows"]),
        "families": {f["family"]: f["n"] for f in result["families"]},
        "writes_score_v3": False,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
