# -*- coding: utf-8 -*-
"""组合风险监控（持仓相关性 / 集中度 / 主题暴露 / β / 纪律闸门校验）。

数据源：
  - data/holdings.json（Web 编辑的真实持仓；无则用 holdings_config 种子）
  - data/input_data_enriched.csv（日线+因子，算个股日收益用于相关性/β）
  - data/index_000300_daily_full.csv（沪深300，算组合β）
  - lifecycle_overlay.py（主题/生命周期档位 + 佩雷斯纪律闸门）

输出：
  - data/portfolio_risk.json（结构化，供 daily_core / Web 消费）
  - 控制台 + output/recap/portfolio_risk_{date}.md（人类可读）

设计原则（沿用本周复盘诚实边界）：
  - 这是「风险/纪律」层，不是收益层；只报警、不给买卖指令。
  - 相关性/β 基于历史样本，转折点会突变，仅作当前快照。
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from refresh_prices import price_freshness  # 数据日/价源唯一事实源

ROOT = Path(__file__).resolve().parent
ENRICHED = ROOT / "data" / "input_data_enriched.csv"
IDX300 = ROOT / "data" / "index_000300_daily_full.csv"
OUT_JSON = ROOT / "data" / "portfolio_risk.json"

try:
    import holdings_loader as HL
except Exception:  # pragma: no cover
    HL = None

try:
    import lifecycle_overlay as life
except Exception:  # pragma: no cover
    life = None


def load_holdings() -> list[dict]:
    if HL is not None:
        try:
            return HL.load_holdings()
        except Exception:
            pass
    return []


def load_returns() -> pd.DataFrame:
    """每只股票日收益率表（截面索引 ts_code，列 trade_date）。"""
    d = pd.read_csv(ENRICHED, usecols=["trade_date", "ts_code", "close"])
    d["trade_date"] = pd.to_datetime(d["trade_date"])
    d = d.drop_duplicates(subset=["trade_date", "ts_code"], keep="last")
    d = d.sort_values(["ts_code", "trade_date"])
    d["ret"] = d.groupby("ts_code")["close"].pct_change()
    piv = d.pivot(index="trade_date", columns="ts_code", values="ret")
    return piv


def load_mkt_returns() -> pd.Series:
    idx = pd.read_csv(IDX300, usecols=["trade_date", "close"])
    idx["trade_date"] = pd.to_datetime(idx["trade_date"], format="%Y%m%d")
    idx = idx.sort_values("trade_date")
    idx["ret"] = idx["close"].pct_change()
    return idx.set_index("trade_date")["ret"]


def _theme_of(code: str) -> str:
    if life is None:
        return "UNKNOWN"
    return life.STOCK_THEME.get(code, "UNKNOWN")


def _tier_of(theme: str) -> str:
    if life is None:
        return "UNKNOWN"
    return life.THEME_TIER.get(theme, "UNKNOWN")


def compute(holdings: list[dict], rets: pd.DataFrame, mkt: pd.Series) -> dict:
    # as_of 必须是**数据日**，不是运行日（2026-09-03 全项目统一）。
    # 本脚本读的是手工维护的 holdings.json + 日频 enriched，用 date.today()
    # 会让 8/14 的持仓快照顶着 9/3 的日期出报告 —— 声明与数据双向失真。
    fr = price_freshness(holdings)
    as_of = fr["data_date"]

    # last_price 缺失时原实现静默回退到「成本价×股数」当市值。这两者量纲不同
    # （市值 vs 成本），混进同一个权重分母会让权重**不可比**：一只没刷到价的票
    # 被按成本计价，与按市价计价的票并列排序。不修算法（成本是唯一可得的替代），
    # 但必须**报出来**，让权重表的使用者知道哪几只是成本口径。
    cost_basis_rows: list[str] = []
    rows = []
    for h in holdings:
        code = h.get("ts_code")
        cost = float(h.get("cost_price") or 0)
        sh = int(h.get("shares") or 0)
        mv = cost * sh  # 成本市值权重（last_price 为空时）
        last = h.get("last_price")
        if last:
            mv = float(last) * sh
        else:
            cost_basis_rows.append(h.get("name") or code)
        theme = _theme_of(code)
        rows.append({
            "code": code, "name": h.get("name") or code, "role": h.get("role", "unknown"),
            "shares": sh, "cost": cost, "mv": mv,
            "theme": theme, "tier": _tier_of(theme),
        })
    total = sum(r["mv"] for r in rows) or 1.0
    for r in rows:
        r["weight"] = round(r["mv"] / total, 4)

    weights = {r["code"]: r["weight"] for r in rows}

    # 集中度 HHI（0-1，越高越集中）
    hhi = float(np.sum([w * w for w in weights.values()]))

    # 主题暴露
    theme_exp: dict[str, float] = {}
    for r in rows:
        theme_exp[r["theme"]] = theme_exp.get(r["theme"], 0.0) + r["weight"]
    theme_exp = {k: round(v, 4) for k, v in sorted(theme_exp.items(), key=lambda x: -x[1])}

    # 相关性矩阵（仅面板覆盖的标的）
    cov_codes = [c for c in weights if c in rets.columns]
    missing = [c for c in weights if c not in rets.columns]
    corr = None
    if len(cov_codes) >= 2:
        sub = rets[cov_codes].dropna(how="any")
        if sub.shape[0] > 30:
            corr = sub.corr()
    avg_corr = None
    if corr is not None:
        n = len(cov_codes)
        off = [corr.iloc[i, j] for i in range(n) for j in range(i + 1, n)]
        avg_corr = float(np.nanmean(off)) if off else None

    # 组合 β（日收益对沪深300回归斜率）
    beta = None
    if cov_codes and len(cov_codes) >= 2:
        aligned = rets[cov_codes].join(mkt.rename("mkt"), how="inner").dropna(how="any")
        if aligned.shape[0] > 30:
            w = np.array([weights[c] for c in cov_codes])
            w = w / w.sum()
            port = aligned[cov_codes].mul(w, axis=1).sum(axis=1)
            x = aligned["mkt"].values
            y = port.values
            if x.std() > 0:
                beta = float(np.cov(x, y)[0, 1] / np.var(x))

    # 纪律闸门校验（佩雷斯 overlay）
    breaches = []
    rules = life.PERIOD_OVERLAY["rules"] if life else {}
    cap = rules.get("single_theme_cap", 0.30)
    early_cap = rules.get("early_tier_single_cap", 0.08)
    for th, exp in theme_exp.items():
        if exp > cap:
            breaches.append({
                "rule": "single_theme_cap", "theme": th,
                "value": exp, "limit": cap,
                "msg": f"主题 {th} 暴露 {exp:.0%} 超过单主题上限 {cap:.0%}",
            })
    for r in rows:
        if r["tier"] == "EARLY" and r["weight"] > early_cap:
            breaches.append({
                "rule": "early_tier_single_cap", "code": r["code"], "name": r["name"],
                "value": r["weight"], "limit": early_cap,
                "msg": f"{r['name']}(EARLY档) 单票 {r['weight']:.0%} 超过 EARLY 上限 {early_cap:.0%}",
            })
    # 单票硬上限 25%（稳健户口径沿用）
    for r in rows:
        if r["weight"] > 0.25:
            breaches.append({
                "rule": "single_stock_cap", "code": r["code"], "name": r["name"],
                "value": r["weight"], "limit": 0.25,
                "msg": f"{r['name']} 单票 {r['weight']:.0%} 超过 25% 硬上限",
            })

    return {
        "as_of": as_of,
        "price_source": fr["price_source"],
        "price_fresh": fr["fresh"],
        "price_n_stale": fr["n_stale"],
        "price_stale_names": fr["stale_names"],
        "cost_basis_rows": cost_basis_rows,
        "n_holdings": len(rows),
        "total_cost_basis": round(total, 0),
        "holdings": rows,
        "weights": {k: round(v, 4) for k, v in weights.items()},
        "hhi": round(hhi, 4),
        "hhi_label": ("高度集中" if hhi > 0.20 else "偏集中" if hhi > 0.10 else "分散"),
        "theme_exposure": theme_exp,
        "avg_pairwise_corr": round(avg_corr, 3) if avg_corr is not None else None,
        "corr_coverage": f"{len(cov_codes)}/{len(rows)}",
        "missing_in_panel": missing,
        "portfolio_beta": round(beta, 3) if beta is not None else None,
        "discipline_breaches": breaches,
        "discipline_ok": len(breaches) == 0,
    }


def main() -> None:
    holdings = load_holdings()
    if not holdings:
        print("[portfolio_risk] 无持仓数据，退出")
        return
    rets = load_returns()
    mkt = load_mkt_returns()
    res = compute(holdings, rets, mkt)

    # 口径不可信就先喊出来，再写文件（文件要留痕，但退出码非 0 让调用方知道）
    if not res["price_fresh"]:
        print(f"⚠️ [portfolio_risk] 账本价格滞后：{res['price_n_stale']} 只 ≠ "
              f"{res['price_source']} 收盘价（{', '.join(res['price_stale_names'])}）"
              f"→ 权重/β 按滞后价算，先跑 refresh_prices.py")
    if res["cost_basis_rows"]:
        print(f"⚠️ [portfolio_risk] {len(res['cost_basis_rows'])} 只无 last_price，"
              f"市值按**成本价**计（{', '.join(res['cost_basis_rows'][:3])}）"
              f"→ 权重表里这几只与市价口径不可比")

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")

    # 报告
    lines = [
        f"# 组合风险快照 · {res['as_of']}",
        "",
        f"> 持仓 {res['n_holdings']} 只 ｜ 成本市值 {res['total_cost_basis']:,.0f} ｜ "
        f"集中度 HHI {res['hhi']}（{res['hhi_label']}）",
        f"> 平均两两相关性 {res['avg_pairwise_corr']}（面板覆盖 {res['corr_coverage']}）｜ "
        f"组合β {res['portfolio_beta']}",
        "",
        "## 主题暴露（佩雷斯卖铲人定位）",
    ]
    for th, exp in res["theme_exposure"].items():
        tier = life.THEME_TIER.get(th, "") if life else ""
        lines.append(f"- {th}（{tier}）：{exp:.0%}")
    lines.append("")
    lines.append("## 单票权重")
    for r in sorted(res["holdings"], key=lambda x: -x["weight"]):
        tag = f"{r['tier']}" if r["tier"] != "UNKNOWN" else "?"
        lines.append(f"- {r['code']} {r['name']}：{r['weight']:.1%} ｜ {r['theme']}({tag}) ｜ role={r['role']}")
    lines.append("")
    lines.append("## 纪律闸门校验（佩雷斯安装期）")
    if res["discipline_ok"]:
        lines.append("- ✅ 全部通过：单主题≤30% ｜ EARLY单票≤8% ｜ 单票≤25%")
    else:
        for b in res["discipline_breaches"]:
            lines.append(f"- 🔴 {b['msg']}")
    if res["missing_in_panel"]:
        lines.append("")
        lines.append(f"> 注：{res['missing_in_panel']} 不在因子面板（187宇宙）内，"
                     "相关性/β未纳入；如需精确请用外部行情补全。")
    lines.append("")
    if res["price_fresh"] and not res["cost_basis_rows"]:
        lines.append(f"> 价源：{res['price_source']}（数据日 {res['as_of']}）"
                     f"｜ 全部按市价计权重")
    else:
        if not res["price_fresh"]:
            lines.append(f"> ⚠️ **价源滞后**：{res['price_n_stale']} 只 ≠ {res['price_source']} "
                         f"收盘价（{', '.join(res['price_stale_names'])}）→ 权重/β 不可信")
        if res["cost_basis_rows"]:
            lines.append(f"> ⚠️ **混合口径**：{', '.join(res['cost_basis_rows'])} 无 last_price，"
                         f"市值按成本价计 → 与市价计价的票**权重不可比**")
    lines.append("")
    lines.append("> 风险层只报警不指令；转折点会突变，快照非预测。")

    (ROOT / "output" / "recap").mkdir(parents=True, exist_ok=True)
    out_md = ROOT / "output" / "recap" / f"portfolio_risk_{res['as_of']}.md"
    out_md.write_text("\n".join(lines), encoding="utf-8")
    print(f"[portfolio_risk] 已写 {OUT_JSON.name} + {out_md.name}")
    if not res["price_fresh"] or res["cost_basis_rows"]:
        raise SystemExit(1)
    # 控制台摘要
    print(f"  持仓{res['n_holdings']} HHI={res['hhi']}({res['hhi_label']}) "
          f"β={res['portfolio_beta']} 平均相关={res['avg_pairwise_corr']} "
          f"纪律={'OK' if res['discipline_ok'] else f'{len(res['discipline_breaches'])}处 breach'}")


if __name__ == "__main__":
    main()
