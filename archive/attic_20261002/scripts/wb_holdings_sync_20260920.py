# -*- coding: utf-8 -*-
r"""持仓账本单源化：把 data/holdings.json 对齐到外部推送的最新持仓。

背景（2026-09-20 Kaka 裁决）：
  账本以**最新持仓**为准（由 pi agent / stock-selector 侧推送）。
  当时 data/holdings.json 仍停在 2026-09-16 的 15 只旧 book，
  而 data/dual_account_holdings.json 已是 2026-09-18 推送的 13 只（进取 11 + 稳健 2）。
  两份并存 ⇒ C10「双账本一致」连续 2 个交易日 FAIL ⇒ 明日计划 / Guardian /
  趋势哨兵 / 动量闸门全部对着已清仓的票出建议。

账户资本口径（Kaka 2026-09-16 拍板，本次沿用）：
  **资本 = 该账户持仓成本合计**（不是账户权益）。故换仓后 capital 会随成本合计变。
  本次：$\sum$进取成本 = 387,512.76 ｜ $\sum$稳健成本 = 71,914.00。

本脚本只读 dual、只写 holdings.json（写前自动备份），不改 dual。
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
HOLDINGS = DATA / "holdings.json"
DUAL = DATA / "dual_account_holdings.json"
PANEL = DATA / "all_a" / "panel_long.parquet"
PIT_DATE = "20260918"          # dual 的 asof（成交回写日）
PRICE_DATE = "20260918"        # 行情日


def load_closes(codes: list[str]) -> dict[str, float]:
    """取 PIT 日收盘价（前复权面板），用于补 dual 缺 last_price 的票。"""
    try:
        import pandas as pd
    except Exception as exc:                                   # noqa: BLE001
        print(f"[warn] pandas 不可用（{exc}），将只用 dual 自带 last_price")
        return {}
    import pandas as pd
    df = pd.read_parquet(PANEL, columns=["ts_code", "date", "close"])
    df = df[(df["date"].astype(str) == PRICE_DATE) & (df["ts_code"].isin(codes))]
    return {str(r.ts_code): float(r.close) for r in df.itertuples()}


def main() -> int:
    dual = json.loads(DUAL.read_text(encoding="utf-8"))
    asof = str(dual.get("asof") or PIT_DATE)

    raw = []
    for acct in ("aggressive", "stable"):
        block = dual.get(acct) or {}
        cap = float(block.get("capital") or 0)
        for h in block.get("holdings") or []:
            raw.append({
                "ts_code": str(h["ts_code"]).strip(),
                "name": h.get("name") or "",
                "cost_price": float(h.get("cost_price") or 0),
                "shares": float(h.get("shares") or 0),
                "role": h.get("role") or "unknown",
                "account": acct,
                "_capital": cap,
                "_last_from_dual": float(h.get("last_price") or 0),
            })

    # capital 自检：口径 = 该账户持仓成本合计
    for acct in ("aggressive", "stable"):
        rows = [r for r in raw if r["account"] == acct]
        cost_sum = sum(r["cost_price"] * r["shares"] for r in rows)
        cap = rows[0]["_capital"] if rows else 0.0
        flag = "OK" if abs(cost_sum - cap) < 0.05 else "**不符**"
        print(f"[capital] {acct}: 成本合计={cost_sum:,.2f}  capital字段={cap:,.2f}  {flag}  ({len(rows)} 只)")

    closes = load_closes([r["ts_code"] for r in raw])

    out = []
    for r in raw:
        last = r["_last_from_dual"] or closes.get(r["ts_code"]) or 0.0
        src = "dual" if r["_last_from_dual"] else ("panel_%s" % PRICE_DATE if closes.get(r["ts_code"]) else "MISSING")
        cap = r["_capital"]
        out.append({
            "ts_code": r["ts_code"],
            "name": r["name"],
            "cost_price": round(r["cost_price"], 4),
            "shares": int(r["shares"]) if float(r["shares"]).is_integer() else r["shares"],
            "position_pct": round(last * r["shares"] / cap * 100, 2) if cap else 0.0,
            "last_price": round(last, 3),
            "pnl_pct": round((last / r["cost_price"] - 1) * 100, 2) if r["cost_price"] else None,
            "role": r["role"],
            "account": r["account"],
            "_price_source": src,
        })

    # 备份
    stamp = datetime.now().strftime("%Y%m%d")
    bak = DATA / f"holdings.json.bak_{stamp}_presync"
    if not bak.exists():
        shutil.copy2(HOLDINGS, bak)
        print(f"[backup] {HOLDINGS.name} -> {bak.name}")
    else:
        print(f"[backup] 已存在 {bak.name}，跳过")

    # 剥离内部调试字段后落盘
    clean = [{k: v for k, v in o.items() if not k.startswith("_")} for o in out]
    HOLDINGS.write_text(json.dumps(clean, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"\n[write] {HOLDINGS}  n={len(clean)}  asof={asof}  price_date={PRICE_DATE}")
    print(f"{'代码':<12}{'名称':<10}{'账户':<11}{'股数':>7}{'成本':>10}{'现价':>10}{'占比%':>8}{'浮盈%':>8}  价源")
    for o in out:
        print(f"{o['ts_code']:<12}{o['name']:<10}{o['account']:<11}{o['shares']:>7}"
              f"{o['cost_price']:>10.3f}{o['last_price']:>10.2f}{o['position_pct']:>8.2f}"
              f"{(o['pnl_pct'] if o['pnl_pct'] is not None else float('nan')):>8.2f}  {o['_price_source']}")
    tot_mv = sum(o["last_price"] * o["shares"] for o in out)
    tot_cap = sum(float((dual.get(a) or {}).get("capital") or 0) for a in ("aggressive", "stable"))
    for acct, label in (("aggressive", "进取"), ("stable", "稳健")):
        mv = sum(o["last_price"] * o["shares"] for o in out if o["account"] == acct)
        cp = float((dual.get(acct) or {}).get("capital") or 0)
        print(f"[汇总-{label}] 市值 {mv:,.2f} / 资本 {cp:,.2f} = gross {mv/cp*100:.2f}%")
    print(f"[汇总-合计] 市值 {tot_mv:,.2f} / 资本 {tot_cap:,.2f} = gross {tot_mv/tot_cap*100:.2f}%"
          f"（口径：资本=持仓成本合计，浮盈会让 gross>100%）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
