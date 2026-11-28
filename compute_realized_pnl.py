#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""compute_realized_pnl.py — 已实现盈亏核算（真实成交价 vs 收盘价估算分开记）。

为什么单独一个脚本
------------------
在这之前系统里**没有已实现盈亏**这个概念：`refresh_prices.py` 只刷浮盈，
`portfolio_real_pnl.py` 算的其实是「真实账户的浮动盈亏」（名字里的 real 是
「真实账户」不是「已实现」），它自己在输出里写着「已实现盈亏未计入」。
结果：8/31 清仓 8 只 + 生益减 600 股 + 9/1 清中微，这 10 笔卖出的盈亏
**从未进过任何账本**，业绩口径是残缺的。

数据从哪来
----------
data/realized_pnl_input.json：代码/名称/股数/成本价/卖出日/账户已由
dual_account_holdings.json + holdings.json.bak_20260831 + PORTFOLIO.md 确认，
只剩 sell_price 需要用户补。该文件是本脚本的唯一输入。

口径纪律（重要）
--------------
1. **真实成交价与收盘价估算必须分开**：用 ref_close 算的是估算，不是已实现。
   两者在输出里永不相加，分开统计、分别标注。
2. **未填的 sell_price 绝不静默当 0 或当收盘价**：未填笔数列在
   `n_unfilled`，并在控制台与 JSON 里同时告警。
3. **费率未与券商对账 → 净额不可作业绩引用**：`fees.confirmed=false` 时
   净额打估算标记。

用法
----
    ./.venv/bin/python compute_realized_pnl.py            # 核算 + 写 data/realized_pnl.json
    ./.venv/bin/python compute_realized_pnl.py --dry-run  # 只看不写
    ./.venv/bin/python compute_realized_pnl.py --strict   # 有未填成交价 → 退出码 1（自检闸门用）

退出码
------
    0 = 正常；1 = --strict 下有未填成交价；2 = 输入文件不可用
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
IN = ROOT / "data" / "realized_pnl_input.json"
OUT = ROOT / "data" / "realized_pnl.json"


def load_input() -> dict:
    if not IN.exists():
        print(f"[FATAL] 输入文件不存在：{IN.relative_to(ROOT)}")
        print("        该模板由 2026-09-03 的 P&L 闭环工作生成，用于补录 8/31–9/1 的 10 笔卖出成交价。")
        sys.exit(2)
    try:
        return json.loads(IN.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"[FATAL] 输入文件解析失败（{type(exc).__name__}: {exc}）→ {IN.name} 可能不是合法 JSON")
        sys.exit(2)


def fee_of(sell: float, cost: float, shares: int, fees: dict) -> dict:
    """A 股卖出费用。返回三项明细。

    口径：佣金双边、印花税卖出单边（0.05%，2023-08-28 起减半）、过户费双边。
    **未模拟佣金 5 元最低收费** —— 单笔成交额 < 2 万元时实际费用会更高，
    本表小单（如 1.3 万）净额会略偏乐观。
    """
    turnover = (sell + cost) * shares
    sell_amt = sell * shares
    return {
        "commission": turnover * float(fees.get("commission_rate") or 0),
        "stamp_tax": sell_amt * float(fees.get("stamp_tax_rate") or 0),
        "transfer_fee": turnover * float(fees.get("transfer_fee_rate") or 0),
    }


def price_of(ev: dict) -> tuple[float | None, str]:
    """返回 (使用的价格, 口径)。

    口径三档（★ 2026-09-15 新增第三档，此前只有 real / unfilled 两档）：
      · `real`        —— 券商成交回报价（`sell_price_basis` 缺失或为其它值）
      · `close_proxy` —— **当日收盘价代理成交**（Kaka 2026-09-15 指示口径）
      · `unfilled`    —— 未填（下方会退到 ref_close，标 `est_close`）
    前两者都「有价」，但**不可混为一谈**：收盘价代理与真实成交的差 = 尾盘滑点。
    """
    sp = ev.get("sell_price")
    if sp is not None:
        try:
            v = float(sp)
        except (TypeError, ValueError):
            print(f"[WARN] {ev.get('ts_code')} {ev.get('name')} 的 sell_price={sp!r} 不是数字 → 视作未填")
            return None, "unfilled"
        if ev.get("sell_price_basis") == "close_proxy":
            return v, "close_proxy"
        return v, "real"
    return None, "unfilled"


def main() -> int:
    ap = argparse.ArgumentParser(description="已实现盈亏核算")
    ap.add_argument("--dry-run", action="store_true", help="只看不写 JSON")
    ap.add_argument("--strict", action="store_true",
                    help="有未填成交价则返回退出码 1（供 daily_sanity_check 闸门用）")
    args = ap.parse_args()

    cfg = load_input()
    fees = cfg.get("fees") or {}
    events = cfg.get("events") or []
    if not events:
        print("[FATAL] 输入文件 events 为空 → 无从核算")
        sys.exit(2)

    rows: list[dict] = []
    unfilled: list[str] = []

    for ev in events:
        shares = int(ev["shares"])
        cost = float(ev["cost_price"])
        px, basis = price_of(ev)   # ★ basis 必须原样承接 price_of 的口径
        if basis == "unfilled":
            unfilled.append(f"{ev['name']}({ev['sell_date']})")
            px_f = ev.get("ref_close")
            basis = "est_close"
            if px_f is None:
                print(f"[WARN] {ev.get('name')} 既无成交价也无 ref_close → **跳过**，未计入任何口径")
                continue
            px = float(px_f)
        fee = fee_of(px, cost, shares, fees)
        gross = (px - cost) * shares
        net = gross - sum(fee.values())
        rows.append({
            "id": ev.get("id"),
            "ts_code": ev.get("ts_code"),
            "name": ev.get("name"),
            "account": ev.get("account"),
            "sell_date": ev.get("sell_date"),
            "shares": shares,
            "cost_price": cost,
            "sell_price": px,
            "basis": basis,
            "cost_confidence": ev.get("cost_confidence") or "unknown",
            "gross_pnl": round(gross, 2),
            "fees": {k: round(v, 2) for k, v in fee.items()},
            "net_pnl": round(net, 2),
            "pnl_pct": round((px / cost - 1) * 100, 2) if cost else None,
        })

    real_rows = [r for r in rows if r["basis"] == "real"]
    close_rows = [r for r in rows if r["basis"] == "close_proxy"]
    est_rows = [r for r in rows if r["basis"] == "est_close"]

    def agg(rs: list[dict]) -> dict:
        return {
            "n": len(rs),
            "gross": round(sum(r["gross_pnl"] for r in rs), 2),
            "fees": round(sum(sum(r["fees"].values()) for r in rs), 2),
            "net": round(sum(r["net_pnl"] for r in rs), 2),
        }

    by_acct: dict[str, dict] = {}
    for r in rows:
        a = by_acct.setdefault(r["account"] or "?", {"real": [], "close": [], "est": []})
        a["real" if r["basis"] == "real"
          else "close" if r["basis"] == "close_proxy" else "est"].append(r)

    print("=" * 78)
    print("已实现盈亏核算 · 2026-08-31 ~ 2026-09-15")
    print("=" * 78)
    print(f"{'日期':<12}{'名称':<10}{'账户':<7}{'股数':>6}{'成本':>10}{'卖出价':>10}"
          f"{'毛盈亏':>11}{'净盈亏':>11}  口径")
    print("-" * 78)
    for r in sorted(rows, key=lambda x: (x["sell_date"], x["ts_code"])):
        tag = {"real": "✅成交回报",
               "close_proxy": "🟡收盘代理",
               "est_close": "🔵收盘估算"}[r["basis"]]
        if r["cost_confidence"] == "placeholder":
            tag += "⚠️成本占位"
        print(f"{r['sell_date']:<12}{r['name']:<10}{(r['account'] or '')[:5]:<7}"
              f"{r['shares']:>6}{r['cost_price']:>10.2f}{r['sell_price']:>10.2f}"
              f"{r['gross_pnl']:>+11,.0f}{r['net_pnl']:>+11,.0f}  {tag}")
    print("-" * 78)

    real_t, close_t, est_t = agg(real_rows), agg(close_rows), agg(est_rows)
    print(f"✅ 券商成交回报口径：{real_t['n']} 笔  毛 {real_t['gross']:+,.0f}  "
          f"费 {real_t['fees']:,.0f}  净 {real_t['net']:+,.0f}")
    print(f"🟡 收盘价代理口径：{close_t['n']} 笔  毛 {close_t['gross']:+,.0f}  "
          f"费 {close_t['fees']:,.0f}  净 {close_t['net']:+,.0f}  ← 含滑点误差")
    if est_t["n"]:
        print(f"🔵 收盘价估算口径：{est_t['n']} 笔  毛 {est_t['gross']:+,.0f}  "
              f"费 {est_t['fees']:,.0f}  净 {est_t['net']:+,.0f}")
    print()

    for acc, d in sorted(by_acct.items()):
        ra, ca, ea = agg(d["real"]), agg(d["close"]), agg(d["est"])
        print(f"  【{acc}】成交回报 {ra['n']} 笔净 {ra['net']:+,.0f} ｜"
              f" 收盘代理 {ca['n']} 笔净 {ca['net']:+,.0f} ｜ 估算 {ea['n']} 笔净 {ea['net']:+,.0f}")

    # ---- 告警区：任何一处未确认都必须喊出来，不能让它看起来是完整数字 ----
    print()
    warns: list[str] = []
    if close_rows:
        warns.append(
            f"⚠️ {len(close_rows)}/{len(rows)} 笔用的是**收盘价代理成交**（Kaka 2026-09-15 指示口径），"
            f"不是券商成交回报 ⇒ 上表净额含**尾盘滑点误差**，"
            f"可作方向/量级的参考，**不可当作与券商对账一致的已实现盈亏**。"
        )
    ph = [r for r in rows if r["cost_confidence"] == "placeholder"]
    if ph:
        warns.append(
            "⚠️ 成本占位：" + "、".join(f"{r['name']}（{r['cost_price']:.2f} 为收盘价占位）" for r in ph) +
            " ⇒ 这几笔的**成本侧本身是估的**，盈亏双侧都不精确，不可作业绩引用。"
        )
    if unfilled:
        warns.append(
            f"⚠️ {len(unfilled)}/{len(events)} 笔缺**真实成交价**（{', '.join(unfilled)}）"
            f"→ 上表 🔵 行用的是当日收盘价代理，**不是已实现盈亏**，不可作业绩引用。"
            f"填入 data/realized_pnl_input.json 的 sell_price 后重跑本脚本。"
        )
    if not fees.get("confirmed"):
        warns.append(
            "⚠️ 费率未与券商对账（commission 万2.5 / 印花税 0.05% / 过户费 0.001%），"
            "且**未模拟佣金 5 元最低收费** → 净额为估算，小单偏乐观。"
        )
    cap = cfg.get("capital") or {}
    if not cap.get("confirmed"):
        warns.append(
            "⚠️ 账户资本**未经券商对账** —— 权威值请现读 `data/dual_account_holdings.json` "
            "的 `capital` 字段（2026-09-15 为 进取 373,744.55 / 稳健 66,214.00；"
            "此处**不再硬编码快照**，历史曾写死 350,000/80,000 与 366,280.54/62,096.20 两版，"
            "换仓后静默失真）。cash 口径亦偏旧 → 任何「占总资金 X%」的分母都不可信。"
        )
    for u in cfg.get("open_unknowns") or []:
        warns.append(
            f"⚠️ 悬空项：{u.get('name')}（{u.get('ts_code')}）{u.get('issue')}"
        )
    for w in warns:
        print(w)

    result = {
        "as_of_input": (cfg.get("_meta") or {}).get("generated_at"),
        "computed_at": __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "n_events": len(events),
        "n_unfilled": len(unfilled),
        "unfilled": unfilled,
        "total_real": real_t,
        "total_est_close": est_t,
        "by_account": {
            a: {"real": agg(d["real"]), "est_close": agg(d["est"])}
            for a, d in sorted(by_acct.items())
        },
        "fees_confirmed": bool(fees.get("confirmed")),
        "capital_confirmed": bool(cap.get("confirmed")),
        "warnings": warns,
        "rows": rows,
        "caveat": (
            "本表**不含**当前 11 只持仓的浮动盈亏，两者不可直接相加当作总业绩："
            "浮盈用 refresh_prices.py，已实现用本脚本。"
        ),
    }

    if not args.dry_run:
        OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n✓ 已写 {OUT.relative_to(ROOT)}")
    else:
        print("\n（dry-run：未写文件）")

    if args.strict and unfilled:
        print(f"\n❌ --strict：仍有 {len(unfilled)} 笔未填成交价 → 退出码 1")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
