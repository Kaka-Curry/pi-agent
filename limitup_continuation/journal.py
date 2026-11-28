"""
板后雷达日更日志。Called by banhou_radar_daily.
Writes journal/predictions_YYYYMMDD.csv, settlements.csv, weaknesses.md
Fields: predict_date, kind, ts_code, hit_limit_next, smart_money_tags
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from .config import EVENTS_CSV, OUT

JOURNAL = OUT / "journal"


def _norm_date(s) -> pd.Timestamp:
    return pd.to_datetime(str(s).replace("-", "")[:8], format="%Y%m%d")


def append_predictions(asof: pd.Timestamp, preds: pd.DataFrame, kind: str) -> Path:
    JOURNAL.mkdir(parents=True, exist_ok=True)
    stamp = asof.strftime("%Y%m%d")
    path = JOURNAL / f"predictions_{stamp}.csv"
    rows = preds.copy()
    rows.insert(0, "predict_date", stamp)
    rows.insert(1, "kind", kind)
    rows.insert(2, "logged_at", datetime.now().isoformat(timespec="seconds"))
    if path.exists():
        old = pd.read_csv(path, dtype={"ts_code": str})
        old = old[old["kind"] != kind]
        rows = pd.concat([old, rows], ignore_index=True)
    rows.to_csv(path, index=False)
    return path


def settle_previous(asof: pd.Timestamp) -> pd.DataFrame:
    JOURNAL.mkdir(parents=True, exist_ok=True)
    if not EVENTS_CSV.exists():
        return pd.DataFrame()

    ev = pd.read_csv(EVENTS_CSV, dtype={"ts_code": str})
    ev["trade_date"] = ev["trade_date"].map(_norm_date)
    days = sorted(ev["trade_date"].unique())
    prev_days = [d for d in days if d <= asof]
    if len(prev_days) < 2:
        return pd.DataFrame()
    settle_day = prev_days[-1]
    pred_day = prev_days[-2]
    pred_path = JOURNAL / f"predictions_{pred_day.strftime('%Y%m%d')}.csv"
    if not pred_path.exists():
        return pd.DataFrame()

    preds = pd.read_csv(pred_path, dtype={"ts_code": str})
    hit_set = set(ev.loc[ev["trade_date"] == settle_day, "ts_code"].astype(str))
    rows = []
    for _, r in preds.iterrows():
        code = str(r["ts_code"])
        rows.append(
            {
                "predict_date": pred_day.strftime("%Y%m%d"),
                "settle_date": settle_day.strftime("%Y%m%d"),
                "kind": r.get("kind"),
                "ts_code": code,
                "name": r.get("name"),
                "industry": r.get("industry"),
                "score_total": r.get("score_total") or r.get("prelimit_score"),
                "smart_money_tags": r.get("smart_money_tags"),
                "harvest_risk": r.get("harvest_risk"),
                "hit_limit_next": int(code in hit_set),
                "settled_at": datetime.now().isoformat(timespec="seconds"),
            }
        )
    settle = pd.DataFrame(rows)
    out = JOURNAL / "settlements.csv"
    if settle.empty:
        return settle
    if out.exists():
        old = pd.read_csv(out, dtype={"ts_code": str})
        merged = pd.concat([old, settle], ignore_index=True)
        merged = merged.drop_duplicates(["predict_date", "kind", "ts_code"], keep="last")
        merged.to_csv(out, index=False)
    else:
        settle.to_csv(out, index=False)
    return settle


def write_weaknesses() -> Path:
    JOURNAL.mkdir(parents=True, exist_ok=True)
    path = JOURNAL / "settlements.csv"
    md = JOURNAL / "weaknesses.md"
    if not path.exists():
        md.write_text("# 板后雷达 · 弱点滚动\n\n> 尚无结算记录。\n", encoding="utf-8")
        return md
    df = pd.read_csv(path, dtype={"ts_code": str})
    lines = [
        "# 板后雷达 · 弱点滚动",
        "",
        f"> 更新：{datetime.now().isoformat(timespec='seconds')} ｜ n={len(df)}",
        "",
        "## 总体命中",
        "",
    ]
    for kind, g in df.groupby("kind"):
        rate = float(g["hit_limit_next"].mean())
        lines.append(f"- `{kind}`：命中率 **{rate:.1%}**（{int(g['hit_limit_next'].sum())}/{len(g)}）")
    lines += ["", "## 主力标签 vs 次日涨停", ""]
    if "smart_money_tags" in df.columns:
        exploded = df.copy()
        exploded["tag0"] = exploded["smart_money_tags"].astype(str).str.split("|").str[0]
        for tag, g in exploded.groupby("tag0"):
            if len(g) < 5:
                continue
            lines.append(f"- `{tag}` n={len(g)} 次日涨停率 {float(g['hit_limit_next'].mean()):.1%}")
    overall = float(df["hit_limit_next"].mean())
    lines += ["", "## 改善方向（自动）", ""]
    if overall < 0.15:
        lines.append("- 命中率偏低：收紧过线分数，或仅保留良性主升/主线共振。")
    if "harvest_risk" in df.columns:
        hr = df[df["harvest_risk"] == 1]
        if len(hr) >= 10 and float(hr["hit_limit_next"].mean()) < overall:
            lines.append("- 高收割风险标签更差：盘前默认剔除 harvest_risk=1。")
    bait = df[df["smart_money_tags"].astype(str).str.contains("distribution_bait", na=False)]
    if len(bait) >= 8 and float(bait["hit_limit_next"].mean()) < 0.12:
        lines.append("- 诱多出货板兑现差：禁止追高连板+高换手。")
    lines.append("- 只做审计记录，不写入 score_v3。")
    lines.append("- 规则收紧见 `evolve_rules` → `output/audit_rules.json`（仅过滤展示）。")
    lines.append("")
    md.write_text("\n".join(lines), encoding="utf-8")
    return md
