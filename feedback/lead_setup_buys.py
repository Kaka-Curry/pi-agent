# -*- coding: utf-8 -*-
"""当天缩量回踩旗 → B 候选。不是执行源。推荐只认 monday_e_plan.open。不写回 score_v3。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lot_guard import board_label, min_unit

ALL = ROOT / "output" / "signal_demo_all.csv"
HOLD = ROOT / "data" / "dual_account_holdings.json"
OUT = ROOT / "output" / "lead_setup_buys.md"


def _held() -> set[str]:
    if not HOLD.is_file():
        return set()
    raw = json.loads(HOLD.read_text(encoding="utf-8"))
    codes = set()
    for book in ("aggressive", "stable"):
        for row in (raw.get(book) or {}).get("holdings") or []:
            if row.get("ts_code") and int(row.get("shares") or 0) > 0:
                codes.add(str(row["ts_code"]))
    return codes


def main() -> None:
    df = pd.read_csv(ALL)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    d = df[df["trade_date"] == df["trade_date"].max()].copy()
    asof = pd.Timestamp(d["trade_date"].iloc[0]).date()
    held = _held()
    need = {"v3_lead_setup", "v3_lead_chase", "v3_washout_setup"}
    if not need.issubset(d.columns):
        raise SystemExit("signal_demo_all 缺上涨前列，先跑 signal_demo.py")

    lead = d[d["v3_lead_setup"].astype(bool)].sort_values("score_v3", ascending=False)
    lines = [
        f"# 缩量回踩候选 · {asof}",
        "",
        "> 缩量回踩旗（原「上涨前」6 条）。**不是买单。** 推荐只认 `monday_e_plan.open`。",
        "> 9/14 起未持有的旗由 `monday_e_plan` 自动写入 B（每本账最多 2）。追涨旗硬否决，不当候补。",
        "> 过 r7（高波）/ 手数 / 禁买回 / 稳健禁 688。不写 score_v3。",
        "",
        f"缩量回踩旗 {len(lead)} 只。洗盘旗太宽，不当计划源。升势放量见 accel_setup_buys（浪中，不自动进计划）。",
        "",
        "| 名称 | 代码 | 持仓 | 一手 | 板 | rank | 动作 |",
        "|---|---|---|---:|---|---:|---|",
    ]
    for _, r in lead.iterrows():
        code = str(r["ts_code"])
        lot = min_unit(code)
        px = float(r["close"])
        own = "已持有" if code in held else "未持有"
        if code in held:
            action = "已持有，不加"
        elif code.startswith("688"):
            action = "B 候选（进取；稳健禁 688）。写入 monday_e_plan.open 才推荐"
        else:
            action = "B 候选。写入 monday_e_plan.open 才推荐"
        lines.append(
            f"| {r['name']} | {code} | {own} | {px * lot:,.0f} | {board_label(code)} | "
            f"{int(r['rank_today_v3'])} | {action} |"
        )
    chase = d[d["v3_lead_chase"].astype(bool)]["name"].tolist()
    if chase:
        lines += ["", f"涨停次日追（硬否决，进 do_not_open）：{', '.join(chase)}", ""]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print("wrote", OUT)


if __name__ == "__main__":
    main()
