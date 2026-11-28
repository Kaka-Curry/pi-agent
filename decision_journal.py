"""decision_journal.py — 决策日志（PM 成熟度核心缺口，此前为 0）。

为什么必须有它：投资人的定义是"持续靠决策赚到风险调整后超额收益"。
此前我只给建议、从不跟踪结果 → 无法证伪、无法学习。本脚本把**当前所有可落地建议**
快照入库，post_mortem.py 在 T+5/T+20 用真实行情复盘，闭环形成可证伪的业绩归因。

用法：
  python decision_journal.py            # 快照当前建议（需 data/quotes_cache.json 提供 entry 价）
  python post_mortem.py                 # 复盘已到期的 open 条目，更新命中/亏损

quotes_cache.json 格式：{"as_of":"YYYY-MM-DD","prices":{"ts_code": float}}
由 agent 用 westock data_quote 刷新后写入（plain python 不直接调 MCP）。

⚠️ 输入新鲜度（2026-09-03 加）：本脚本读的三份产出（portfolio_rebalance /
storage_scan / quotes_cache）当时**全部停在 2026-08-14**，落后 20 个数据日，
却照常生成带今天日期的日志条目 —— 格式完全正常，无人察觉。其中 quotes_cache
提供**建仓价**，用 20 天前的价写进日志会让 post_mortem 的 T+5/T+20 业绩归因
整体失真。故改为经 data_freshness.load_fresh_json 读取：
落后即告警，quotes_cache 用 strict（宁可不写，也不写脏账进永久日志）。
"""
import json
import uuid
from datetime import date, timedelta
from pathlib import Path

from data_freshness import load_fresh_json  # 产出陈旧守卫（唯一实现）

JNL = Path("data/decision_journal.jsonl")
CACHE = Path("data/quotes_cache.json")


def load_json(p, default=None):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else (default or {})


def price_of(code: str, cache: dict) -> float | None:
    return cache.get("prices", {}).get(code)


def snapshot():
    try:
        cache = load_fresh_json(CACHE, {}, strict=True)
    except RuntimeError as e:
        # 刷新失败就**不写**日志：用 20 天前的价当建仓价，会让 post_mortem
        # 的 T+5/T+20 归因永久失真，而这本账是要用来证伪策略的，不能脏。
        print(f"\n⛔ 拒绝写入决策日志：{e}")
        print("   修法：用 westock data_quote 拉当前 11 只持仓的报价，")
        print("   写回 data/quotes_cache.json（含 as_of 与 prices 两个字段）后重跑。")
        print("   日志未做任何改动。")
        return 1
    today = date.today().isoformat()
    entries = []

    # 1) 组合再平衡动作（减仓/加仓）
    rb = load_fresh_json(Path("data/portfolio_rebalance.json"), {})
    for a in rb.get("trim_actions", []):
        p = price_of(a["code"], cache)
        entries.append(_e(today, "rebalance_trim", a["code"], a["name"],
                          f"超配主题减仓：{a['action']}（{a.get('note','')}）",
                          "组合集中度纪律", p))
    for a in rb.get("redeploy_plan", []):
        p = price_of(a["code"], cache)
        entries.append(_e(today, "rebalance_add", a["code"], a["name"],
                          f"向主线再部署：+{a['add_shares']}股（{a.get('compliant_line','')}）",
                          "板块动量×生命周期主升", p))

    # 2) 存储 HBM 深坑候选（C 类，禁新开解除后可评估）
    ss = load_fresh_json(Path("data/storage_scan.json"), {})
    for c in (ss.get("deep_candidates") or []):
        code = c.get("ts_code")
        p = price_of(code, cache) if code else None
        entries.append(_e(today, "storage_deep", code, c.get("name"),
                          f"SCALE 主题深坑：ret60={c.get('ret_60d')}，禁新开解除后观察",
                          "rebound_setup(BEAR avg_ret+3.12%)", p))

    # 写出（仅追加 open 条目）
    n = 0
    with JNL.open("a", encoding="utf-8") as f:
        for e in entries:
            if e["entry_price"] is None:
                e["note"] = (e.get("note", "") + " [entry_price缺失,复盘时跳过]").strip()
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
            n += 1
    print(f"[{today}] 写入 {n} 条决策（共 {sum(1 for _ in JNL.open())} 条累计）")
    print("  提示：post_mortem.py 将在 T+5/T+20 用真实行情复盘。")


def _e(today, typ, code, name, thesis, edge, price):
    return {"id": uuid.uuid4().hex[:8], "date": today, "type": typ,
            "ts_code": code, "name": name, "thesis": thesis,
            "expected_edge": edge, "entry_price": price,
            "status": "open", "outcome": None}


if __name__ == "__main__":
    import sys

    # snapshot() 返回 0 = 写了；返回 1 = 拒绝写（输入过期）。
    # 退出码必须非 0，否则自动化会以为它跑成功了 —— 这正是「静默」的入口。
    sys.exit(1 if snapshot() == 1 else 0)
