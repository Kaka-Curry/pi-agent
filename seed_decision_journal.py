# -*- coding: utf-8 -*-
"""首批决策日志种子 —— 预建可复盘素材（8/19 post_mortem 用真实行情复盘）。

对齐 decision_journal.py 的 _e schema：
  {id, date, type, ts_code, name, thesis, expected_edge, entry_price, status, outcome}
- 12 只现有持仓 → type="hold"（entry_price=建仓成本，status=open）
- §19.3 调仓储备 4 条 → type="planned_rebalance"（8/18 禁新开解除后执行）
仅追加写 data/decision_journal.jsonl（不覆盖既有）。
"""
import json
import uuid
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOLDINGS = ROOT / "data" / "holdings.json"
JNL = ROOT / "data" / "decision_journal.jsonl"

# 各票 thesis（板块轮动 beta 框架下的持有逻辑）
THESIS = {
    "688012.SH": "刻蚀设备龙头；半导体板块轮动 beta 载体，但板块已转弱(zdf60=-1.48%)→评级降级",
    "688146.SH": "电子特气；半导体材料 beta，板块转弱→减配候选",
    "688025.SH": "激光/半导体检测设备；设备 beta，个股 alpha 不增(§17)→等权持有",
    "688700.SH": "电镀设备(PCB+半导体)；设备 beta",
    "300474.SZ": "军工GPU；AI算力 beta，late-cycle 相对韧性",
    "300657.SZ": "FPC/AI服务器；AI算力 beta",
    "601869.SH": "光纤；光通信 beta，60日转负→持有+移动止盈",
    "300548.SZ": "光模块；板块轮动 beta 强势载体，持有+移动止盈不追",
    "300666.SZ": "靶材；半导体材料 beta，板块转弱→减配候选",
    "300394.SZ": "CPO；板块轮动 beta 最强主线，持有+移动止盈",
    "301319.SZ": "焊料/封装材料；半导体材料 beta",
    "002957.SZ": "设备；通用设备 beta",
}
EDGE = "板块轮动 beta（mainline=行业暴露，非选股 alpha；§17 R²=0.949）+ 环境择时(L1)"


def main() -> None:
    h = json.load(open(HOLDINGS, encoding="utf-8"))
    today = date.today().isoformat()
    entries = []

    # 1) 现有持仓 → hold
    for x in h:
        code = x["ts_code"]
        entries.append({
            "id": uuid.uuid4().hex[:8], "date": today, "type": "hold",
            "ts_code": code, "name": x["name"],
            "thesis": THESIS.get(code, "板块轮动 beta 载体"),
            "expected_edge": EDGE,
            "entry_price": float(x["cost_price"]),
            "status": "open", "outcome": None,
        })

    # 2) §19.3 调仓储备 → planned_rebalance（8/18 后执行）
    plans = [
        ("SEMI", "半导体(设备/材料)", "67%→18%", "板块转弱+极度透支(zdf60=-1.48%)；纪律上限30%已 breach"),
        ("DEFENSE", "防御(医疗/CRO/贵金属/稀土)", "0%→10%", "医疗CRO zdf60=+33% 全市场最强主升且未透支，轮入防御"),
        ("AI_SERVER", "AI算力(GPU/FPC/服务器)", "4%→13%", "late-cycle 相对韧性，提配"),
        ("OPTICAL", "光通信/光模块", "22%→17%", "60日转负，持有+移动止盈不追"),
    ]
    for code_sector, name, move, note in plans:
        entries.append({
            "id": uuid.uuid4().hex[:8], "date": today, "type": "planned_rebalance",
            "ts_code": code_sector, "name": name,
            "thesis": f"调仓储备 {move}：{note}",
            "expected_edge": "降低 late-cycle 错配、提防御性板块轮动 beta",
            "entry_price": None,
            "status": "planned", "outcome": None,
        })

    n0 = sum(1 for _ in JNL.open()) if JNL.exists() else 0
    with JNL.open("a", encoding="utf-8") as f:
        for e in entries:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    print(f"[{today}] 追加 {len(entries)} 条（hold={len(h)}，planned_rebalance={len(plans)}）；累计 {n0 + len(entries)} 条")
    print("  → 8/19 起 post_mortem.py 用 westock 真实行情复盘 hold 条目，证伪实盘 alpha")


if __name__ == "__main__":
    main()
