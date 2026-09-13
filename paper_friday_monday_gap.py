# -*- coding: utf-8 -*-
"""纸面缝：周五生产发出 → 下周一收盘（14:30 代理）。不写回 score_v3。"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from pkg.data import loader

ROOT = Path(__file__).resolve().parent
ARCHIVE = ROOT / "output" / "_archive"
OUT_CSV = ROOT / "output" / "paper_friday_monday_gap.csv"
OUT_MD = ROOT / "output" / "paper_friday_monday_gap.md"


def run(limit_fridays: int = 12) -> pd.DataFrame:
    files = sorted(ARCHIVE.glob("**/signal_demo_top10_*.csv"))
    if not files:
        files = sorted((ROOT / "output").glob("signal_demo_top10_*.csv"))
    px = loader.load_factor_panel(usecols=["ts_code", "trade_date", "close"])
    px["ts_code"] = px["ts_code"].astype(str)
    px["trade_date"] = px["trade_date"].astype(str).str.replace("-", "", regex=False)
    cal = sorted(px["trade_date"].unique())
    rows = []
    seen_days: set[str] = set()
    for path in reversed(files):
        stem = path.stem.replace("signal_demo_top10_", "")[:8]
        if not stem.isdigit() or stem in seen_days:
            continue
        day = pd.Timestamp(stem)
        if int(day.weekday()) != 4:
            continue
        seen_days.add(stem)
        if stem not in cal:
            continue
        i = cal.index(stem)
        if i + 1 >= len(cal):
            continue
        nxt = cal[i + 1]
        if int(pd.Timestamp(nxt).weekday()) != 0:
            continue
        picks = pd.read_csv(path)
        if picks.empty or "ts_code" not in picks.columns:
            continue
        codes = [str(c) for c in picks["ts_code"].tolist()]
        rets = []
        for code in codes:
            a = px[(px["ts_code"] == code) & (px["trade_date"] == stem)]
            b = px[(px["ts_code"] == code) & (px["trade_date"] == nxt)]
            if a.empty or b.empty:
                continue
            rets.append(float(b["close"].iloc[0]) / float(a["close"].iloc[0]) - 1.0)
        if not rets:
            continue
        s = pd.Series(rets)
        rows.append({
            "friday": stem,
            "monday": nxt,
            "n": int(len(rets)),
            "mean": float(s.mean()),
            "hit": float((s > 0).mean()),
        })
        if len(rows) >= limit_fridays:
            break
    out = pd.DataFrame(rows)
    if not out.empty:
        out = out.sort_values("friday")
        OUT_CSV.write_text(out.to_csv(index=False), encoding="utf-8")
        lines = [
            "# 周五发出 → 下周一收盘",
            "",
            "> 代理周一 14:30（无分钟则用周一收）。不写回 score_v3。只汇报已到期窗口。",
            "",
            f"- 样本 {len(out)} 个周五 · 等权均 {out['mean'].mean():+.2%} · 上涨周 {out['hit'].mean():.1%}",
            "",
            "| 周五 | 周一 | 只数 | 均收益 | 上涨占比 |",
            "|---|---|---:|---:|---:|",
        ]
        for _, r in out.iterrows():
            lines.append(
                f"| {r['friday']} | {r['monday']} | {int(r['n'])} | "
                f"{r['mean']:+.2%} | {r['hit']:.0%} |"
            )
        OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


if __name__ == "__main__":
    df = run()
    print(df.to_string(index=False) if not df.empty else "no friday-monday windows")
