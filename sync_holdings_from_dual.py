#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""受控同步守卫：把派生副本 data/holdings.json 对齐权威源 data/dual_account_holdings.json。

依据（勿改判据，改的是流程不是事实源）：
  · AGENTS.md「持仓事实源」：上游权威 = PI Agent A 股投资 Agent 交易界面及其权威导出；
    `dual_account_holdings.json` 与 `holdings.json` 都是 Project B 的**派生同步副本**，
    改仓后必须同步两份，**禁止只改其中一份**。
  · stock-selector/SINGLE_AUTHORITY.md：dual_account_holdings 为唯一事实源
    （stock-selector/portfolio.json 是其镜像，pull/push 双向但以 dual 为准）。

由来（2026-09-29 实测）：
  09-28 / 09-29 两次改仓只回写了 dual，holdings.json 停在旧状态 →
  daily_sanity_check C10 FAIL → 主链被 `set -e` 在复盘段截断。
  原流程要求「人工跑一次受控同步」，但没有任何机制在**改仓后自动触发**，
  于是每笔交易都会把日链打断一次（09-29 当晚连续踩到 3 次）。
  本模块把「检测漂移 → 备份 → 重建」做成一个可被日链调用的守卫。

用法：
  python3 sync_holdings_from_dual.py --check    # 只检测，有漂移 exit 1
  python3 sync_holdings_from_dual.py --apply    # 检测并重建（写前备份）
  # 日链内调用（默认开）：daily_core 开头 ensure_holdings_in_sync()
  # 关掉自动同步：HOLDINGS_AUTOSYNC=0

安全约束：
  · dual 解析失败 / 结构不完整 / 解析出 0 只持仓 → **拒绝写入**（绝不因源坏而清空账本）。
  · 写前备份 data/holdings.json → .bak_<asof>_pre_dual_sync（重名加时间戳）。
  · 只搬 ts_code/name/cost_price/shares/role/account；last_price 取 dual 现值，
    缺失用成本价中性占位并打 _price_unavailable_technicals；价格由 refresh_prices 随后覆盖。
  · 不触碰 dual / 成交 asof / 评分模型 / 权重 / PIT。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOLDINGS = ROOT / "data" / "holdings.json"
DUAL = ROOT / "data" / "dual_account_holdings.json"
TECH_DIR = ROOT / "output" / "technicals"
ACCOUNTS = ("aggressive", "stable")


def _load_dual() -> dict:
    """读权威源。任何异常直接抛出 —— 源不可用时绝不进入写入路径。"""
    obj = json.loads(DUAL.read_text(encoding="utf-8"))
    if not isinstance(obj, dict):
        raise ValueError("dual 顶层不是 object")
    for acc in ACCOUNTS:
        block = obj.get(acc)
        if not isinstance(block, dict) or not isinstance(block.get("holdings"), list):
            raise ValueError(f"dual.{acc}.holdings 缺失或非 list")
    return obj


def _dual_rows(dual: dict) -> list[dict]:
    rows: list[dict] = []
    for acc in ACCOUNTS:
        for h in dual.get(acc, {}).get("holdings", []):
            code = str(h.get("ts_code") or "").strip()
            if not code:
                continue
            rows.append(
                {
                    "ts_code": code,
                    "name": h.get("name") or code,
                    "account": acc,
                    "shares": int(h.get("shares") or 0),
                    "cost_price": float(h.get("cost_price") or 0),
                    "role": h.get("role", "unknown"),
                    "_last_price": h.get("last_price"),
                }
            )
    return rows


def _holdings_rows() -> list[dict]:
    try:
        obj = json.loads(HOLDINGS.read_text(encoding="utf-8"))
        return obj if isinstance(obj, list) else []
    except Exception:
        return []


def find_drift() -> dict:
    """比对两份派生副本。返回 {drift, only_dual, only_holdings, share_cost, dual_asof}。"""
    dual = _load_dual()
    d = {r["ts_code"]: r for r in _dual_rows(dual)}
    h = {r["ts_code"]: r for r in _holdings_rows() if r.get("ts_code")}

    only_dual = sorted(set(d) - set(h))
    only_hold = sorted(set(h) - set(d))
    share_cost: list[str] = []
    for code in sorted(set(d) & set(h)):
        dd, hh = d[code], h[code]
        if dd["shares"] != int(hh.get("shares") or 0) or abs(
            dd["cost_price"] - float(hh.get("cost_price") or 0)
        ) > 1e-6:
            share_cost.append(
                f"{dd['name']} 股数 {int(hh.get('shares') or 0)}→{dd['shares']} / "
                f"成本 {hh.get('cost_price')}→{dd['cost_price']}"
            )
        elif dd["account"] != (hh.get("account") or ""):
            share_cost.append(f"{dd['name']} 账户 {hh.get('account')}→{dd['account']}")
    return {
        "drift": bool(only_dual or only_hold or share_cost),
        "only_dual": only_dual,
        "only_holdings": only_hold,
        "share_cost": share_cost,
        "dual_asof": dual.get("asof") or dual.get("as_of") or "?",
    }


def _covered_codes() -> set[str]:
    if not TECH_DIR.exists():
        return set()
    files = sorted(TECH_DIR.glob("technicals_*.csv"))
    if not files:
        return set()
    import csv

    with files[-1].open(encoding="utf-8-sig") as f:
        return {
            (row.get("ts_code") or row.get("code") or "").strip()
            for row in csv.DictReader(f)
        }


def sync(*, asof: str | None = None) -> list[dict]:
    """以 dual 为准重建 holdings.json。返回写入的行。"""
    dual = _load_dual()
    rows = _dual_rows(dual)
    if not rows:
        raise ValueError("dual 未解析出任何持仓 → 拒绝写入（避免清空账本）")

    covered = _covered_codes()
    out: list[dict] = []
    for r in rows:
        lp = r.pop("_last_price")
        if lp is None:
            lp = r["cost_price"]  # 中性占位，待 refresh_prices 覆盖
        entry = {
            "ts_code": r["ts_code"],
            "name": r["name"],
            "cost_price": r["cost_price"],
            "shares": r["shares"],
            "role": r["role"],
            "account": r["account"],
            "last_price": round(float(lp), 3),
        }
        if r["ts_code"] not in covered:
            entry["_price_unavailable_technicals"] = True
        out.append(entry)

    tag = asof or str(dual.get("asof") or datetime.now().strftime("%Y%m%d"))
    bak = HOLDINGS.with_name(f"holdings.json.bak_{tag}_pre_dual_sync")
    if bak.exists():
        bak = HOLDINGS.with_name(
            f"holdings.json.bak_{tag}_pre_dual_sync_{datetime.now():%H%M%S}"
        )
    shutil.copy2(HOLDINGS, bak)
    HOLDINGS.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"  [sync] holdings.json 已按 dual 重建（{len(out)} 只；备份 {bak.name}）")
    return out


def ensure_holdings_in_sync(*, quiet: bool = False) -> dict:
    """日链守卫：有漂移就重建（写前备份）。任何异常都不写出，交回调用方处理。"""
    dr = find_drift()
    if not dr["drift"]:
        return dr
    print("\n" + "!" * 64)
    print(f"⚠️ [双账本] holdings.json 与权威源 dual 不一致（dual asof={dr['dual_asof']}）")
    if dr["only_dual"]:
        print(f"    仅 dual（应补入持仓）: {', '.join(dr['only_dual'])}")
    if dr["only_holdings"]:
        print(f"    仅 holdings（应为已清仓）: {', '.join(dr['only_holdings'])}")
    for line in dr["share_cost"][:6]:
        print(f"    股数/成本: {line}")
    print("    ⇒ 按 AGENTS.md 受控同步：以 dual 为准重建 holdings（写前备份）")
    print("!" * 64)
    sync(asof=str(dr["dual_asof"]) if dr["dual_asof"] != "?" else None)
    if not quiet:
        print("[双账本] 同步完成；价格将由 refresh_prices 覆盖\n")
    return dr


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="holdings.json ← dual_account_holdings.json 受控同步")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--check", action="store_true", help="只检测漂移；有漂移 exit 1")
    g.add_argument("--apply", action="store_true", help="检测并按 dual 重建 holdings")
    args = ap.parse_args(argv)

    dr = find_drift()
    if args.check:
        if dr["drift"]:
            print(
                f"✗ 双账本漂移（dual asof={dr['dual_asof']}）"
                f"｜仅 dual {dr['only_dual']}｜仅 holdings {dr['only_holdings']}"
            )
            for line in dr["share_cost"][:6]:
                print(f"   股数/成本: {line}")
            print("  修复：python3 sync_holdings_from_dual.py --apply")
            return 1
        print(f"✓ 双账本一致（dual asof={dr['dual_asof']}）")
        return 0

    if not dr["drift"]:
        print(f"✓ 无漂移，无需同步（dual asof={dr['dual_asof']}）")
        return 0
    ensure_holdings_in_sync()
    return 0


if __name__ == "__main__":
    sys.exit(main())
