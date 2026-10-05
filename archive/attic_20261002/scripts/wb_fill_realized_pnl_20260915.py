#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""wb_fill_realized_pnl_20260915.py —— 用「收盘价」补齐全部卖出成交价

Kaka 2026-09-15 指示：**成交价就以收盘价算**。

本脚本做两件事：
  A. 模板里 10 笔（8/31 清 8 只 + 9/1 清中微；含生益减 600 股）⇒ `sell_price = ref_close`
  B. 补录 12 只「已清仓但从未登记」的票（C7 的 ghosts）⇒ 从 `bak` 快照取成本/股数，
     卖出日由上一步证据链确定（见 SELL_EVIDENCE），收盘价取 `panel_long.parquet`

★ 口径诚实性（不因「填上了」就声称精确）：
  每一笔都带 `sell_price_basis`：
    · `close_proxy` —— 收盘价代理成交（Kaka 指示口径，**非券商成交回报**）
  带 `cost_confidence`：`confirmed` / `placeholder`（腾景科技成本是 9/1 收盘占位，非真实成交价）

★ 绝不把「未确认」的东西写成「已确认」：
  `capital` 块不再写死快照数字，改为指向权威源 `data/dual_account_holdings.json`。
"""
import json
import pathlib
import shutil
import sys
from datetime import datetime

ROOT = pathlib.Path(__file__).resolve().parent
INP = ROOT / "data" / "realized_pnl_input.json"
PANEL = ROOT / "data" / "all_a" / "panel_long.parquet"
TODAY = "20260915"

# ---- 12 只已清仓未登记：卖出日 + 依据（全部可追溯，无猜测）----
SELL_EVIDENCE = {
    # 9/7 清仓 8 笔（进取 5 + 稳健 3）—— 来源：output/holdings_snapshot_20260907.md 第五节
    # 「清仓（Kaka 20:10 确认）」。其中生益科技 600183 已在模板里，东威科技/中国巨石
    # 已于后续买回（当前持有 ⇒ 不算 ghost）。
    "001309.SZ": ("2026-09-07", "snapshot_20260907 §五 清仓名单（Kaka 当日 20:10 确认）"),
    "601208.SH": ("2026-09-07", "snapshot_20260907 §五 清仓名单（Kaka 当日 20:10 确认）"),
    "688195.SH": ("2026-09-07", "snapshot_20260907 §五 清仓名单（Kaka 当日 20:10 确认）"),
    "603256.SH": ("2026-09-07", "snapshot_20260907 §五 清仓名单（Kaka 当日 20:10 确认）"),
    "600206.SH": ("2026-09-07", "snapshot_20260907 §五 清仓名单（Kaka 当日 20:10 确认）"),
    # 9/11 卖出 —— 来源：账本快照时间线。bak_YYYYMMDD = 该日收盘状态
    # （用广立微 9/15 卖出做校验：bak_20260915 已无广立微 ✓）
    "300857.SZ": ("2026-09-11", "账本快照 bak_20260910 有 / bak_20260911 无"),
    "300776.SZ": ("2026-09-11", "账本快照 bak_20260910 有 / bak_20260911 无"),
    "688183.SH": ("2026-09-11", "账本快照 bak_20260910 有 / bak_20260911 无"),
    # 9/15 卖出 —— Kaka 本人口头确认
    "301095.SZ": ("2026-09-15", "Kaka 2026-09-15 确认「已卖出」（换成 300408 三环集团）"),
    "301486.SZ": ("2026-09-15", "Kaka 2026-09-15 确认「已卖出」"),
    "688820.SH": ("2026-09-15", "Kaka 2026-09-15 确认「已卖出」"),
    "688167.SH": ("2026-09-15", "Kaka 2026-09-15 确认「已卖出」"),
}

# 成本为占位值、非真实成交价 —— 必须显式标注，否则会让「已实现盈亏」看起来精确
PLACEHOLDER_COST = {
    "688195.SH": "成本 188.35 = 9/1 收盘价占位（原模板 open_unknowns 已标注，"
                 "待券商成交回报）⇒ 该笔已实现盈亏**不可作业绩引用**",
}


def load_closes(codes: set[str], dates: set[str]) -> dict:
    import pandas as pd
    if not PANEL.exists():
        sys.exit(f"❌ 价格面板不存在：{PANEL}（拒绝用猜测价补成交价）")
    d = pd.read_parquet(PANEL, columns=["ts_code", "date", "close"])
    sub = d[d.ts_code.isin(codes) & d.date.isin(dates)]
    out = {(r.ts_code, r.date): float(r.close) for r in sub.itertuples()}
    missing = {(c, dt) for c in codes for dt in dates} - set(out)
    if missing:
        # 缺价必须出声：静默跳过会让某些票的盈亏凭空消失
        print(f"⚠️ [缺价] {len(missing)} 个 (代码,日期) 在面板中找不到收盘价："
              f"{sorted(missing)[:6]} → 相应笔不会入库")
    return out


def last_bak_records() -> dict:
    """每个代码在「最后一个含它的 bak 快照」里的 (快照日, 名称, 股数, 成本, 账户)。"""
    rec: dict = {}
    for p in sorted((ROOT / "data").glob("holdings.json.bak_*")):
        d8 = p.name.split("_")[-1]
        for h in json.loads(p.read_text(encoding="utf-8")):
            rec[h["ts_code"]] = (d8, h.get("name"), h.get("shares"),
                                 h.get("cost_price"), h.get("account"))
    return rec


def main() -> int:
    dry = "--dry-run" in sys.argv
    cfg = json.loads(INP.read_text(encoding="utf-8"))
    events = cfg["events"]

    # ---------- A. 补齐模板里的 10 笔 ----------
    n_filled = 0
    for e in events:
        if e.get("sell_price") is None and e.get("ref_close") is not None:
            e["sell_price"] = float(e["ref_close"])
            e["sell_price_basis"] = "close_proxy"
            e["sell_price_source"] = "Kaka 2026-09-15 指示：成交价以当日收盘价计"
            e["cost_confidence"] = "confirmed"
            n_filled += 1
    print(f"[A] 模板补齐 {n_filled} 笔（sell_price := ref_close，basis=close_proxy）")

    # ---------- B. 补录 12 只已清仓未登记 ----------
    held = {h["ts_code"] for h in json.loads(
        (ROOT / "data" / "holdings.json").read_text(encoding="utf-8"))}
    covered = {e["ts_code"] for e in events}
    all_bak = set()
    for p in (ROOT / "data").glob("holdings.json.bak_*"):
        all_bak |= {h["ts_code"] for h in json.loads(p.read_text(encoding="utf-8"))}
    ghosts = sorted(all_bak - held - covered)
    print(f"[B] 待补录已清仓未登记：{len(ghosts)} 只")

    # 证据没覆盖到的 ghost 必须显式失败，不能悄悄跳过
    no_evidence = [c for c in ghosts if c not in SELL_EVIDENCE]
    if no_evidence:
        sys.exit(f"❌ 下列已清仓票没有卖出日证据，拒绝猜测：{no_evidence}")

    recs = last_bak_records()
    dates = {v[0].replace("-", "") for v in SELL_EVIDENCE.values()}
    closes = load_closes(set(ghosts), dates)

    added, skipped = 0, []
    for c in ghosts:
        sd, why = SELL_EVIDENCE[c]
        d8, nm, sh, cp, ac = recs[c]
        px = closes.get((c, sd.replace("-", "")))
        if px is None:
            skipped.append(c)
            continue
        ev = {
            "id": f"{sd.replace('-', '')}_{c[:6]}",
            "ts_code": c, "name": nm, "account": ac or "aggressive",
            "sell_date": sd, "date_confidence": "confirmed",
            "date_evidence": why,
            "shares": int(sh), "cost_price": float(cp),
            "sell_price": px, "sell_price_basis": "close_proxy",
            "sell_price_source": "Kaka 2026-09-15 指示：成交价以收盘价计",
            "ref_close": px, "ref_note": f"{sd} 收盘",
            "cost_confidence": ("placeholder" if c in PLACEHOLDER_COST else "confirmed"),
            "note": f"2026-09-15 补录：此前从未登记，C7 长期点名。成本/股数取自账本快照 {d8}。",
        }
        if c in PLACEHOLDER_COST:
            ev["cost_caveat"] = PLACEHOLDER_COST[c]
        events.append(ev)
        added += 1
    print(f"[B] 新增 {added} 笔；因缺价跳过 {len(skipped)} 笔 {skipped}")

    # ---------- C. capital 块不再写死快照 ----------
    cfg["capital"] = {
        "confirmed": False,
        "authoritative_source": "data/dual_account_holdings.json 的 .aggressive.capital / .stable.capital",
        "asof_20260915": {"aggressive": 373744.55, "stable": 66214.00, "total": 439958.55},
        "note": "★ 2026-09-15 起本块**不再作为权威值**。历史曾写死 350,000/80,000（合计 43 万）"
                "与 373,744.55/66,214.00 两版，换仓后静默失真。任何占比类分母必须现读"
                "dual_account_holdings.json。此处的 asof 数字仅供人工核对。",
    }
    cfg["_meta"]["n_events"] = len(events)
    cfg["_meta"]["revised_at"] = f"{TODAY}（Kaka 指示：成交价以收盘价计）"
    cfg["_meta"]["sell_price_basis"] = (
        "close_proxy = 当日收盘价代理成交（非券商成交回报）。"
        "据此算出的净额为**收盘价口径的估算**；与真实成交的偏差取决于尾盘滑点，"
        "**不可当作与券商对账一致的已实现盈亏**。")
    cfg["_meta"]["ghost_backfill"] = (
        f"2026-09-15 补录 {added} 只此前从未登记的已清仓票，卖出日证据见各笔 date_evidence")

    if dry:
        print("[dry-run] 未写盘")
        return 0

    bak = INP.with_suffix(f".json.bak_{TODAY}")
    shutil.copy2(INP, bak)
    INP.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"✅ 已写入 {INP}（备份 {bak.name}）｜events {len(events)} 笔")
    return 0


if __name__ == "__main__":
    sys.exit(main())
