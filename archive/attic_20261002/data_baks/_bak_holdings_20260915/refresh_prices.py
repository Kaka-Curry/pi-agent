#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
refresh_prices.py — 用最新收盘价刷新持仓账本，消除「手工同步」类缺陷。

为什么需要它
------------
2026-09-03 复盘发现，以下三个问题其实是同一个根因：data/holdings.json 的
last_price 只在人工改动持仓时才顺带更新，收盘价无人负责刷新。

  · PM 决策引擎（pm_decision_engine.py）用 8/14 的价算 9/2 的盈亏 → 滞后 13 个交易日
  · guardian_targets.json asof 滞后 5 天 → 8 条减仓建议指向已清仓的票
  · 日报 P&L 与实际偏离（报 −0.83% vs 真实 −1.32%）

把刷新动作脚本化后，收盘后跑一次即可，不再依赖人记得同步。

用法
----
    python3 refresh_prices.py                 # 刷到最新收盘价（默认）
    python3 refresh_prices.py --asof 20260903 # 指定日期
    python3 refresh_prices.py --sync-guardian # 同时重建 guardian_targets.json
    python3 refresh_prices.py --dry-run       # 只看不改

退出码
------
    0 = 全部持仓都拿到价格；1 = 有持仓缺价（仍会写入已拿到的部分）

注意
----
本脚本只刷新 last_price / pnl_pct，绝不改动 shares / cost_price / account。
持仓与成本是用户权威数据，任何变更必须由用户显式提供。
"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOLDINGS = ROOT / "data" / "holdings.json"
GUARDIAN = ROOT / "data" / "guardian_targets.json"
DUAL = ROOT / "data" / "dual_account_holdings.json"
QUOTES_CACHE = ROOT / "data" / "quotes_cache.json"
TECH_DIR = ROOT / "output" / "technicals"

# 账户资本：guardian 权重与 gross 的分母。权威源 dual_account_holdings.json。
DEFAULT_CAPITAL = {"aggressive": 366280.54, "stable": 62096.20}
# 2026-09-14：Kaka 回写新持仓后按持仓成本重算（旧值 350000/80000 已不匹配）。
# 权威源仍是 data/dual_account_holdings.json 的 capital 字段；此处仅兜底。


def latest_technicals(asof: str | None = None) -> Path:
    """定位 technicals_YYYYMMDD.csv。给 asof 时用指定日，否则取最新。"""
    if asof:
        p = TECH_DIR / f"technicals_{asof}.csv"
        if not p.exists():
            sys.exit(f"[FATAL] 找不到 {p}")
        return p
    cands = sorted(TECH_DIR.glob("technicals_2*.csv"))
    if not cands:
        sys.exit(f"[FATAL] {TECH_DIR} 下没有 technicals_*.csv")
    return cands[-1]


def load_prices(path: Path) -> tuple[dict[str, float], str]:
    """读 technicals CSV → {ts_code: close}，并抽取日期。"""
    with open(path, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        sys.exit(f"[FATAL] {path} 为空")
    px: dict[str, float] = {}
    bad: list[str] = []
    for r in rows:
        code = (r.get("ts_code") or r.get("code") or "").strip()
        try:
            px[code] = float(r["close"])
        except (KeyError, TypeError, ValueError):
            bad.append(code or "<无代码>")
            continue
    # 2026-09-03 修正（第 6 波静默失效治理）：原实现逐行 `continue` 静默。
    # 若 CSV 列名变更（如 close → close_price）会**所有行全部跳过** → px 全空，
    # 而 sync_guardian 拿到空价格照样往下跑。现在按失败率分级告警。
    if bad:
        rate = len(bad) / len(rows)
        print(f"[refresh_prices] ⚠️ {len(bad)}/{len(rows)} 行收盘价解析失败"
              f"（{rate:.0%}）：{', '.join(bad[:8])}{' …' if len(bad) > 8 else ''}")
        if not px:
            print(f"[refresh_prices] ⚠️ 全部行都解析失败 → 价格表**为空**，"
                  f"极可能是 {path.name} 列名变更或编码问题，"
                  f"本次 Guardian/仓位计算不可信")
    # 从文件名抽日期，回退到数据里的日期列
    stem = path.stem.replace("technicals_", "")
    date = stem if stem.isdigit() and len(stem) == 8 else ""
    if not date:
        for k in ("trade_date", "date", "asof"):
            if k in rows[0]:
                date = str(rows[0][k]).replace("-", "")
                break
    return px, date


def price_freshness(holdings: list[dict], asof: str | None = None) -> dict:
    """核算「账本价格到底是哪一天的」——报告 as_of / 价源的唯一事实源。

    2026-09-03 建立。背景：`pm_decision_engine.py` 与 `portfolio_real_pnl.py`
    都用 `date.today()` 当 as_of、并用**硬编码**「8/14 收盘」当价源，
    于是 9/3 生成的报告顶着 9/3 的日期、脚注却声明价格是 8/14 的，
    而实际价格早被 refresh_prices 刷到了最新 ——
    **声明与数据双向失真**，且格式完全正常，跑了多天无人察觉。

    教训：as_of 必须是**数据日**，不是运行日；价源必须是**动态取到的文件名**，
    不能是写死的字符串。

    返回 dict：
      data_date    'YYYY-MM-DD'，最新技术面文件的数据日（不是运行日）
      price_source 价源文件名
      n_stale      last_price ≠ 最新收盘价的持仓数
      stale_names  前若干个滞后持仓（含 账本值≠收盘值 对照）
      fresh        n_stale == 0

    注：价源里没有的票（停牌/未覆盖）**不算滞后**，无从判定就不妄判。
    """
    path = latest_technicals(asof)
    px, _ = load_prices(path)
    stem = path.stem.replace("technicals_", "")
    data_date = (f"{stem[:4]}-{stem[4:6]}-{stem[6:]}"
                 if (stem.isdigit() and len(stem) == 8) else "")
    stale: list[str] = []
    for h in holdings:
        code = str(h.get("ts_code", ""))
        c = px.get(code)
        if c is None:
            continue
        try:
            last = float(h.get("last_price") or 0)
        except (TypeError, ValueError):
            stale.append(f"{h.get('name', code)}(last_price 不可解析)")
            continue
        if abs(last - c) > 1e-6:
            stale.append(f"{h.get('name', code)}(账本 {last:.2f}≠收盘 {c:.2f})")
    if not data_date:
        print(f"[refresh_prices] ⚠️ 无法从 {path.name} 解析数据日"
              f"→ as_of 回退到运行日，报告上的日期**不代表数据日期**")
    return {
        "data_date": data_date or datetime.now().strftime("%Y-%m-%d"),
        "price_source": path.name,
        "n_stale": len(stale),
        "stale_names": stale[:5],
        "fresh": not stale,
    }


def load_capital() -> dict[str, float]:
    """账户资本。dual_account_holdings.json 优先，缺失则用内置默认。

    2026-09-03 修正（第 6 波静默失效治理）：原实现两条回退路径都静默
    （① 缺字段 → 落到 return；② 异常 → `except: pass`），调用方拿到
    DEFAULT_CAPITAL 却**无从知晓**，报告照样写「依据 dual_account_holdings.json」。
    现在两条路径都显式告警，并提示所有仓位百分比按默认口径打折看。
    """
    try:
        d = json.load(open(DUAL, encoding="utf-8"))
        cap = {}
        for acc in DEFAULT_CAPITAL:
            v = d.get(acc)
            if isinstance(v, dict) and v.get("capital"):
                cap[acc] = float(v["capital"])
        if set(cap) == set(DEFAULT_CAPITAL):
            return cap
        print(f"[refresh_prices] ⚠️ {DUAL} 缺少账户 capital 字段"
              f"（取到 {sorted(cap)}，需要 {sorted(DEFAULT_CAPITAL)}）"
              f"→ 回退内置默认 {DEFAULT_CAPITAL}，本轮仓位百分比非真实账户口径")
    except Exception as exc:
        print(f"[refresh_prices] ⚠️ 资本读取/解析失败（{type(exc).__name__}: {exc}）"
              f"→ {DUAL} 不可用，回退内置默认 {DEFAULT_CAPITAL}；"
              f"本轮仓位百分比非真实账户口径")
    return dict(DEFAULT_CAPITAL)


def sync_guardian(holdings: list[dict], capital: dict[str, float], asof: str,
                  dry_run: bool) -> None:
    """按当前账本重建 guardian_targets.json。

    背景：holdings_guardian.py 只读不重建，持仓变更后 guardian 会持续指向
    已清仓的旧票（2026-09-01 出现过：8 条减仓建议全部指向不存在的持仓）。
    """
    out = {
        "asof": asof,
        "cash_target": None,
        "names": {},
        "stable": {"asof": asof, "capital": capital.get("stable"),
                   "cash_target": None, "names": {}},
        "note": "",
    }
    for acc in ("aggressive", "stable"):
        tgt = out if acc == "aggressive" else out["stable"]
        cap = float(capital.get(acc) or 0) or 1.0
        total_mv = 0.0
        for h in holdings:
            if h.get("account") != acc:
                continue
            mv = float(h["last_price"]) * int(h["shares"])
            total_mv += mv
            tgt["names"][h["ts_code"]] = {
                "name": h["name"],
                "shares": int(h["shares"]),
                "cost_price": float(h["cost_price"]),
                "last_price": float(h["last_price"]),
                "pnl_pct": h.get("pnl_pct"),
                "weight": round(mv / cap, 4),
                "role": h.get("role", "elastic"),
            }
        tgt["capital"] = cap
        tgt["cash_target"] = round(max(0.0, 1 - total_mv / cap), 4)
    out["note"] = (
        f"{asof} 由 refresh_prices.py 自动重建：以 data/holdings.json + 当日收盘价为准。"
        f"weight = 市值/账户资本，仅作 Guardian 基准，不等于建议配置；"
        f"DEFCON 下的总仓上限由危机规则另行覆盖。"
    )
    if dry_run:
        print(f"  [dry-run] 将重建 guardian_targets.json："
              f"进取 {len(out['names'])} 只/现金 {out['cash_target']:.1%}，"
              f"稳健 {len(out['stable']['names'])} 只/现金 {out['stable']['cash_target']:.1%}")
        return
    if GUARDIAN.exists():
        shutil.copy(GUARDIAN, GUARDIAN.with_suffix(f".json.bak_{asof}"))
    GUARDIAN.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  ✓ guardian_targets.json 已重建（备份 .bak_{asof}）")
    over = [(v["name"], v["weight"]) for v in out["names"].values()
            if (v["weight"] or 0) > 0.25]
    over += [(v["name"], v["weight"]) for v in out["stable"]["names"].values()
             if (v["weight"] or 0) > 0.25]
    if over:
        print("  ⚠ 单票 >25% 上限（veto_single_name_overweight）：")
        for n, w in sorted(over, key=lambda x: -x[1]):
            print(f"     - {n} {w:.1%}")


def write_quotes_cache(holdings: list[dict], asof: str, dry_run: bool) -> None:
    """给 decision_journal / post_mortem 写当日建仓价。格式 as_of + prices。"""
    asof_iso = asof if "-" in asof else f"{asof[:4]}-{asof[4:6]}-{asof[6:8]}"
    payload = {
        "as_of": asof_iso,
        "source": "refresh_prices (holdings last_price)",
        "prices": {h["ts_code"]: float(h["last_price"]) for h in holdings},
    }
    if dry_run:
        print(f"  [dry-run] 将写 quotes_cache.json {asof_iso} n={len(payload['prices'])}")
        return
    QUOTES_CACHE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  ✓ quotes_cache.json {asof_iso}（{len(payload['prices'])} 只）")


def sync_dual_prices(holdings: list[dict], capital: dict[str, float], asof: str,
                     dry_run: bool) -> None:
    """只刷新 dual 的 last_price / 市值 / 权重，不改 shares/cost，也不改成交 asof。"""
    if not DUAL.exists():
        print("  ⚠️ dual_account_holdings.json 不存在，跳过价格同步")
        return
    try:
        dual = json.loads(DUAL.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"  ⚠️ dual 解析失败（{type(exc).__name__}: {exc}），跳过价格同步")
        return
    by_code = {h["ts_code"]: h for h in holdings}
    asof_digits = asof.replace("-", "")[:8]
    for acct in ("aggressive", "stable"):
        block = dual.get(acct) or {}
        cap = float(block.get("capital") or capital.get(acct) or 0) or 1.0
        invested = 0.0
        for h in block.get("holdings") or []:
            src = by_code.get(h.get("ts_code"))
            if not src:
                continue
            h["last_price"] = float(src["last_price"])
            h["pnl_pct"] = src.get("pnl_pct")
            mv = round(float(h["last_price"]) * int(h["shares"]), 2)
            h["market_value"] = mv
            h["weight_pct"] = round(mv / cap * 100, 2)
            invested += mv
        block["invested"] = round(invested, 2)
        block["invested_pct"] = round(invested / cap * 100, 2)
        block["cash"] = round(cap - invested, 2)
        block["cash_pct"] = round(block["cash"] / cap * 100, 2)
        dual[acct] = block
    dual["price_asof"] = asof_digits
    dual["price_note"] = (
        f"{asof_digits} 由 refresh_prices 刷新 last_price/市值；"
        f"asof 仍是成交回写日，不是行情日。"
    )
    if dry_run:
        print(f"  [dry-run] 将同步 dual last_price → {asof_digits}")
        return
    DUAL.write_text(json.dumps(dual, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"  ✓ dual_account_holdings.json 价格已刷到 {asof_digits}（成交 asof 未改）")


def main() -> int:
    ap = argparse.ArgumentParser(description="用最新收盘价刷新持仓账本")
    ap.add_argument("--asof", help="指定交易日 YYYYMMDD，默认最新")
    ap.add_argument("--sync-guardian", action="store_true",
                    help="同时重建 guardian_targets.json")
    ap.add_argument("--dry-run", action="store_true", help="只看不改")
    args = ap.parse_args()

    path = latest_technicals(args.asof)
    px, date = load_prices(path)
    holdings = json.load(open(HOLDINGS, encoding="utf-8"))
    capital = load_capital()

    print(f"=== refresh_prices · 价源 {path.name} · 数据日 {date or '?'} ===")
    print(f"资本口径: " + " / ".join(f"{k} {v:,.0f}" for k, v in capital.items()))
    if args.dry_run:
        print("（dry-run：不写文件）\n")

    missing: list[str] = []
    changed: list[str] = []
    for h in holdings:
        code = h["ts_code"]
        new = px.get(code)
        if new is None:
            missing.append(f"{code} {h['name']}")
            continue
        old = float(h.get("last_price") or 0)
        h["last_price"] = round(new, 3)
        h["pnl_pct"] = round((new / float(h["cost_price"]) - 1) * 100, 2)
        if abs(old - new) > 1e-9:
            changed.append(f"{h['name']:<10}{old:>9.2f} → {new:>9.2f}  ({h['pnl_pct']:+.2f}%)")

    if changed:
        print("刷新：")
        for c in changed:
            print("  " + c)
    else:
        print("价格无变化（账本已是该日收盘价）")

    if missing:
        print("\n⚠️ 未找到收盘价（保留原值，不覆盖）：")
        for m in missing:
            print("  - " + m)
        print("  → 该票可能当日停牌、或不在主链技术面文件覆盖范围内。")

    # 汇总
    total_mv = sum(float(h["last_price"]) * int(h["shares"]) for h in holdings)
    total_cap = sum(capital.values())
    total_cost = sum(float(h["cost_price"]) * int(h["shares"]) for h in holdings)
    print(f"\n总市值 {total_mv:,.0f} / 资本 {total_cap:,.0f} "
          f"→ gross {total_mv/total_cap:.1%}（现金 {1-total_mv/total_cap:.1%}）")
    print(f"总成本 {total_cost:,.0f} → 账面浮盈亏 {total_mv-total_cost:+,.0f} "
          f"({(total_mv/total_cost-1)*100:+.2f}%)")
    print("  ⚠ 该盈亏为混合口径（成本含不同批次成交价，已实现盈亏未计入），不可作业绩引用"
          if abs(total_mv - total_cost) > 1 else "")

    if not args.dry_run:
        shutil.copy(HOLDINGS, HOLDINGS.with_suffix(f".json.bak_{date or 'manual'}"))
        json.dump(holdings, open(HOLDINGS, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        print(f"\n✓ 已写 holdings.json（备份 .bak_{date or 'manual'}）")
    asof_for_cache = date or datetime.now().strftime("%Y%m%d")
    write_quotes_cache(holdings, asof_for_cache, args.dry_run)
    sync_dual_prices(holdings, capital, asof_for_cache, args.dry_run)
    if args.sync_guardian:
        sync_guardian(holdings, capital, asof_for_cache, args.dry_run)

    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
