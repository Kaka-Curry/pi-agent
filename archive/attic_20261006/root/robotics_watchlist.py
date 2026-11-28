# -*- coding: utf-8 -*-
"""机器人/具身智能跟踪池 v1 —— 扫描全A，建立 ROBOTICS_NEW 战略观察池。

背景（§23 strategic_framework）：黄仁勋 GTC2026 Isaac GROOT(31自由度人形) + 马斯克
Optimus(弗里蒙特100万·得州1000万台) 共振 = 2026 最强战略共识；当前组合无持仓，先建池观察。

方法（诚实）：
  - 主：对 data/all_a/stock_list.csv 的 name 字段做「人形机器人供应链」关键词扫描 → 数据派生候选。
  - 辅：一份显式标注的「概念映射」种子池（分析师观点，非数据派生，单独标记 seed_concept=1，待验证）。
  - 输出 data/robotics_watchlist.json + output/recap/robotics_watchlist_{date}.md。
  - 本脚本只产出候选池，不评级、不下注（与战略 WATCH 定位一致）。
"""
from __future__ import annotations
import json
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STOCK_LIST = ROOT / "data" / "all_a" / "stock_list.csv"
OUT_JSON = ROOT / "data" / "robotics_watchlist.json"

# 人形机器人供应链关键词（出现于 A股 证券简称，即视为相关候选）
KEYWORDS = ["机器人", "减速器", "伺服", "电机", "执行器", "丝杠", "轴承",
            "传感", "机器视觉", "灵巧手", "空心杯", "力矩", "控制器", "谐波"]

# 概念映射种子池（分析师观点，需后续用财务/业务验证；seed_concept=1）
SEED_CONCEPT = {
    "688017.SH": "绿的谐波", "002472.SZ": "双环传动", "002896.SZ": "中大力德",
    "000837.SZ": "秦川机床", "300503.SZ": "昊志机电", "300124.SZ": "汇川技术",
    "688320.SH": "禾川科技", "603728.SH": "鸣志电器", "300660.SZ": "江苏雷利",
    "002979.SZ": "雷赛智能", "002892.SZ": "科力尔", "002747.SZ": "埃斯顿",
    "002527.SZ": "新时达", "688686.SH": "奥普特", "688400.SH": "凌云光",
    "601100.SH": "恒立液压", "603667.SH": "五洲新春", "603009.SH": "北特科技",
    "603662.SH": "柯力传感", "300007.SZ": "汉威科技", "002050.SZ": "三花智控",
    "601689.SH": "拓普集团", "300607.SZ": "拓斯达", "300024.SZ": "机器人",
}


def main() -> None:
    rows = []
    for line in STOCK_LIST.read_text(encoding="utf-8-sig").splitlines()[1:]:
        if not line.strip():
            continue
        code, name = line.split(",", 1)
        code = code.strip()
        name = name.strip()
        hits = [k for k in KEYWORDS if k in name]
        if hits:
            rows.append({"ts_code": code, "name": name,
                         "match_keywords": hits, "seed_concept": 0})

    # 合并种子池（去重）
    seen = {r["ts_code"] for r in rows}
    for code, name in SEED_CONCEPT.items():
        if code not in seen:
            rows.append({"ts_code": code, "name": name,
                         "match_keywords": ["seed_concept"], "seed_concept": 1})

    # 仅 name 命中且无 seed 的 = 纯数据派生；seed 的 = 概念映射
    n_kw = sum(1 for r in rows if not r["seed_concept"])
    n_seed = sum(1 for r in rows if r["seed_concept"])

    res = {
        "as_of": date.today().isoformat(),
        "note": "ROBOTICS_NEW 战略观察池(§23)。name关键词=数据派生；seed_concept=分析师概念映射待验证。仅候选，不评级不下注。",
        "n_total": len(rows), "n_keyword_match": n_kw, "n_seed_concept": n_seed,
        "candidates": sorted(rows, key=lambda x: (x["seed_concept"], x["ts_code"])),
    }
    OUT_JSON.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"=== 机器人/具身智能跟踪池 · {res['as_of']} ===")
    print(f"候选 {len(rows)} 只（name关键词命中 {n_kw} + 概念映射 {n_seed}）")
    print(f"→ 已写 {OUT_JSON.name}")

    lines = [
        f"# 机器人/具身智能跟踪池 · {res['as_of']}",
        "",
        f"> {res['note']}",
        f"> 候选 **{len(rows)}** 只：name关键词派生 {n_kw} + 概念映射 {n_seed}（待业务验证）",
        "",
        "## 候选清单",
        "",
        "| 代码 | 名称 | 来源 | 命中关键词 |",
        "|---|---|---|---|",
    ]
    for r in res["candidates"]:
        src = "概念映射" if r["seed_concept"] else "name关键词"
        kw = ",".join(r["match_keywords"])
        lines.append(f"| {r['ts_code']} | {r['name']} | {src} | {kw} |")
    lines += ["", "> 战略定位：ROBOTICS_NEW=WATCH（conviction LOW-MED）。当前无持仓，先观察；触发条件（GROOT量产/Optimus周产/Terafab动工）满足后，由 PM 引擎在 30% 单主题上限与 65% gross 纪律内评估建仓。"]
    (ROOT / "output" / "recap").mkdir(parents=True, exist_ok=True)
    md = ROOT / "output" / "recap" / f"robotics_watchlist_{res['as_of']}.md"
    md.write_text("\n".join(lines), encoding="utf-8")
    print(f"→ 已写 {md.name}")


if __name__ == "__main__":
    main()
