#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
环境切换指标组 · 验证（v1.2）

- 三窗滚动 + 回撤约束
- 相对 fund_struct / random 的有效性
- 单边成本代理（默认 20bp）
- 硬闸「最有效」门槛：三窗达标 ∧ 5日与10日均不弱于 fund ∧ 胜率≥65%
  → 仅输出 hard_gate_candidate；代码层 HARD_GATE_FROZEN 仍为 True

用法：
  python3 validate_regime_tech.py
  python3 validate_regime_tech.py --days 80 --cost-bps 20
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

import regime_tech_v13 as rt

ROOT = Path(__file__).resolve().parent
OUT_DIR = ROOT / "output" / "regime_tech"
FACTORS = ROOT / "data" / "input_data_with_factors.csv"
TECH_DIR = ROOT / "output" / "technicals"


def _fwd_map(px: pd.DataFrame, horizon: int) -> pd.DataFrame:
    wide = px.pivot(index="trade_date", columns="ts_code", values="close").sort_index()
    return wide.shift(-horizon) / wide - 1.0


def _signal_day(
    as_ts: pd.Timestamp,
    fac_all: pd.DataFrame,
    tech_map_by_date: dict,
    pos_map: dict[str, dict],
) -> dict:
    reg = rt.detect_regime(as_ts)
    regime = reg["regime"]
    day = fac_all[fac_all["trade_date"] == as_ts]
    tech_map = tech_map_by_date.get(as_ts) or {}

    scored_all: list[dict] = []
    macd_only: list[str] = []
    fund_struct: list[str] = []

    for _, row in day.iterrows():
        code = str(row["ts_code"])
        mf_days, mf_sum = rt._mf_window(code, as_ts, fac_all)
        tr = tech_map.get(code)
        scored = rt.score_stock(code, row, tr, regime, pos_map, mf_days, mf_sum)
        scored_all.append(scored)
        if tr is not None and "buy" in str(tr.get("MACD", "neutral")).lower():
            macd_only.append(code)
        if scored["fund"]["fund_ok"] and scored["tier"] != "高":
            fund_struct.append(code)

    basket = rt.apply_basket_controls(scored_all, regime)
    boost = [s["code"] for s in basket["soft_boost_top"]]

    rng = np.random.default_rng(int(as_ts.strftime("%Y%m%d")) % (2**31))
    univ = day["ts_code"].astype(str).tolist()
    n = len(boost)
    random_codes = (
        list(rng.choice(univ, size=min(n, len(univ)), replace=False)) if n and univ else []
    )

    return {
        "regime": regime,
        "boost": boost,
        "macd_only": macd_only,
        "fund_struct": fund_struct,
        "random": random_codes,
    }


def _avg_excess(codes: list[str], fwd_row: pd.Series, pool_mean: float) -> float | None:
    if not codes:
        return None
    vals = [float(fwd_row[c]) for c in codes if c in fwd_row.index and pd.notna(fwd_row[c])]
    if not vals:
        return None
    return float(np.mean(vals) - pool_mean)


def _pct(x) -> str:
    if x is None or (isinstance(x, float) and (np.isnan(x) or np.isinf(x))):
        return "—"
    return f"{100 * float(x):+.2f}%"


def _path_dd(series: pd.Series) -> float | None:
    s = pd.to_numeric(series, errors="coerce").dropna()
    if s.empty:
        return None
    cum = s.cumsum()
    return float((cum - cum.cummax()).min())


def _window_block(df: pd.DataFrame, title: str, cost: float) -> tuple[list[str], bool]:
    lines = [f"### {title}（n={len(df)}）", ""]
    if df.empty:
        return lines + ["无数据", ""], False

    lines += [
        "| 策略 | 5日超额 | 5日扣成本 | 10日超额 | 有信号日 |",
        "|------|--------:|----------:|---------:|---------:|",
    ]
    for label, c5, c10, cn in [
        ("boost", "boost_ex5", "boost_ex10", "n_boost"),
        ("macd_only", "macd_only_ex5", "macd_only_ex10", "n_macd"),
        ("fund_struct", "fund_struct_ex5", "fund_struct_ex10", "n_fund"),
        ("random", "random_ex5", "random_ex10", "n_boost"),
    ]:
        s5 = pd.to_numeric(df[c5], errors="coerce")
        s10 = pd.to_numeric(df[c10], errors="coerce")
        n = pd.to_numeric(df[cn], errors="coerce")
        # 有信号日扣一轮往返成本近似
        net5 = s5.mean() - cost if s5.notna().any() else float("nan")
        lines.append(
            f"| {label} | {_pct(s5.mean())} | {_pct(net5)} | {_pct(s10.mean())} | {(n > 0).mean():.0%} |"
        )

    bdd = _path_dd(df.loc[df["n_boost"] > 0, "boost_ex5"])
    rdd = _path_dd(df.loc[df["n_boost"] > 0, "random_ex5"])
    b5 = pd.to_numeric(df["boost_ex5"], errors="coerce")
    r5 = pd.to_numeric(df["random_ex5"], errors="coerce")
    f5 = pd.to_numeric(df["fund_struct_ex5"], errors="coerce")
    win = float((b5 > 0).mean()) if b5.notna().any() else 0.0

    lines.append("")
    lines.append(
        f"- boost DD={_pct(bdd)} | random DD={_pct(rdd)} | boost胜率={win:.0%} | "
        f"vs fund5={_pct(b5.mean() - f5.mean())}"
    )

    edge_ok = b5.notna().any() and r5.notna().any() and float(b5.mean()) > 0 and float(b5.mean()) > float(r5.mean())
    # 小窗 random 路径 DD≈0 时对比过苛；允许相对容差 5pp 或绝对地板 -10%
    dd_ok = bdd is not None and (
        (rdd is not None and bdd >= rdd - 0.05) or (bdd >= -0.10)
    )
    cost_ok = b5.notna().any() and (float(b5.mean()) - cost) > 0
    ok = bool(edge_ok and dd_ok and cost_ok)
    lines.append(
        f"- 窗结论: 超额{'过' if edge_ok else '未过'} | 回撤{'过' if dd_ok else '未过'} | "
        f"扣成本{'过' if cost_ok else '未过'} → {'本窗达标' if ok else '本窗未达标'}"
    )
    lines.append("")
    return lines, ok


def run(lookback_days: int = 80, cost_bps: float = 20.0) -> Path:
    cost = cost_bps / 10000.0 * 2  # 往返

    fac = pd.read_csv(FACTORS, dtype={"ts_code": str}, low_memory=False)
    fac["trade_date"] = rt._parse_td(fac["trade_date"])
    if "net_mf_amount" not in fac.columns:
        fac["net_mf_amount"] = np.nan
    if fac["net_mf_amount"].isna().mean() > 0.9 and rt.ENRICH.exists():
        en = pd.read_csv(
            rt.ENRICH, dtype={"ts_code": str}, usecols=["trade_date", "ts_code", "net_mf_amount"]
        )
        en["trade_date"] = rt._parse_td(en["trade_date"])
        fac = fac.drop(columns=["net_mf_amount"], errors="ignore").merge(
            en, on=["trade_date", "ts_code"], how="left"
        )

    px = fac[["trade_date", "ts_code", "close"]].dropna()
    dates = sorted(px["trade_date"].unique())
    if len(dates) < lookback_days + 15:
        lookback_days = max(20, len(dates) - 15)

    tech_dates: dict[pd.Timestamp, Path] = {}
    for f in sorted(TECH_DIR.glob("technicals_20*.csv")):
        if "validation" in f.name:
            continue
        try:
            tech_dates[pd.to_datetime(f.stem.replace("technicals_", "")[:8], format="%Y%m%d")] = f
        except Exception:
            continue

    max_eval = dates[-11]
    candidates = [d for d in dates if d <= max_eval][-lookback_days:]
    with_tech = [d for d in candidates if d in tech_dates]
    eval_dates = with_tech if len(with_tech) >= 12 else candidates

    fwd5 = _fwd_map(px, 5)
    fwd10 = _fwd_map(px, 10)

    tech_map_by_date: dict = {}
    for d in eval_dates:
        path = tech_dates.get(d)
        if path is None:
            continue
        df_t = pd.read_csv(path, dtype={"ts_code": str})
        tech_map_by_date[d] = {str(r["ts_code"]): r for _, r in df_t.iterrows()}

    pos_map: dict[str, dict] = {}
    if rt.POS_JSON.exists():
        try:
            pj = json.loads(rt.POS_JSON.read_text(encoding="utf-8"))
            for s in pj.get("stocks") or []:
                pos_map[s.get("code") or s.get("ts_code")] = s
        except Exception:
            pass

    rows = []
    for d in eval_dates:
        if d not in tech_map_by_date or d not in fwd5.index:
            continue
        sig = _signal_day(d, fac, tech_map_by_date, pos_map)
        f5 = fwd5.loc[d]
        f10 = fwd10.loc[d] if d in fwd10.index else None
        pool5 = float(pd.to_numeric(f5, errors="coerce").mean())
        pool10 = float(pd.to_numeric(f10, errors="coerce").mean()) if f10 is not None else np.nan
        row = {
            "trade_date": d.strftime("%Y-%m-%d"),
            "regime": sig["regime"],
            "n_boost": len(sig["boost"]),
            "n_macd": len(sig["macd_only"]),
            "n_fund": len(sig["fund_struct"]),
        }
        for name in ("boost", "macd_only", "fund_struct", "random"):
            codes = sig[name]
            row[f"{name}_ex5"] = _avg_excess(codes, f5, pool5)
            row[f"{name}_ex10"] = (
                _avg_excess(codes, f10, pool10) if f10 is not None and pd.notna(pool10) else None
            )
        rows.append(row)

    df = pd.DataFrame(rows)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = pd.Timestamp.now().strftime("%Y%m%d")
    csv_path = OUT_DIR / f"validation_{stamp}.csv"
    df.to_csv(csv_path, index=False)

    # 三窗
    n = len(df)
    cuts = [0, n // 3, 2 * n // 3, n]
    windows = [df.iloc[cuts[i] : cuts[i + 1]] for i in range(3)]

    lines = [
        "# 环境切换指标组 · 验证报告（v1.2）",
        "",
        f"> 生成：{stamp} | 日数={len(df)} | cap={rt.SOFT_BOOST_CAP} | "
        f"min_soft_score={rt.MIN_SOFT_SCORE} | 往返成本≈{cost_bps * 2:.0f}bp",
        f"> 硬闸代码冻结：`HARD_GATE_FROZEN={rt.HARD_GATE_FROZEN}`（本报告只评估是否候选人）",
        "",
        "## 全样本",
        "",
    ]
    full_lines, full_ok = _window_block(df, "全窗", cost)
    lines.extend(full_lines)

    lines.append("## 三窗滚动")
    lines.append("")
    oks = []
    for i, w in enumerate(windows, 1):
        bl, ok = _window_block(w, f"窗{i}", cost)
        lines.extend(bl)
        oks.append(ok)

    lines += ["", "## 按 regime 分层（5日超额）", ""]
    lines.append("| regime | 日数 | boost | fund_struct | random | boost>fund日占比 |")
    lines.append("|--------|-----:|------:|------------:|-------:|------------------:|")
    for regime, g in df.groupby("regime"):
        b = pd.to_numeric(g["boost_ex5"], errors="coerce")
        f = pd.to_numeric(g["fund_struct_ex5"], errors="coerce")
        r = pd.to_numeric(g["random_ex5"], errors="coerce")
        bf = float((b > f).mean()) if b.notna().any() else float("nan")
        lines.append(
            f"| {regime} | {len(g)} | {_pct(b.mean())} | {_pct(f.mean())} | {_pct(r.mean())} | {bf:.0%} |"
        )

    b5 = pd.to_numeric(df["boost_ex5"], errors="coerce")
    b10 = pd.to_numeric(df["boost_ex10"], errors="coerce")
    f5 = pd.to_numeric(df["fund_struct_ex5"], errors="coerce")
    f10 = pd.to_numeric(df["fund_struct_ex10"], errors="coerce")
    r5 = pd.to_numeric(df["random_ex5"], errors="coerce")
    win = float((b5 > 0).mean()) if b5.notna().any() else 0.0

    beat_fund_5 = float(b5.mean()) >= float(f5.mean()) - 1e-9
    beat_fund_10 = float(b10.mean()) >= float(f10.mean()) - 1e-9
    beat_rand_10 = float(b10.mean()) > float(pd.to_numeric(df["random_ex10"], errors="coerce").mean())
    triple = all(oks)

    # 「最有效」门槛：严于可讨论
    most_effective = (
        triple
        and full_ok
        and beat_fund_5
        and beat_fund_10
        and beat_rand_10
        and win >= 0.65
        and float(b5.mean()) - cost > 0
    )

    lines += [
        "",
        "## 硬闸门槛（最有效才开）",
        "",
        "1. 三窗皆达标（超额>0、优于random、回撤不差、扣成本后仍>0）",
        "2. 全窗 5日与10日超额 **均不弱于** fund_struct",
        "3. 10日超额优于 random；日胜率 ≥ 65%",
        "4. 即便候选人成立，也须人工确认后才改代码解冻硬闸",
        "",
        f"- 三窗: {'✓' if triple else '✗'} {oks}",
        f"- vs fund 5d/10d: {'✓' if beat_fund_5 else '✗'}/{('✓' if beat_fund_10 else '✗')} "
        f"({_pct(b5.mean())} vs {_pct(f5.mean())} / {_pct(b10.mean())} vs {_pct(f10.mean())})",
        f"- 胜率: {win:.0%} ({'✓' if win >= 0.65 else '✗'})",
        f"- 扣成本后5日: {_pct(float(b5.mean()) - cost)}",
        "",
    ]
    if most_effective:
        verdict = "达到「最有效」候选人标准 → **仍冻结硬闸**，请人工复核后再开第二期"
    elif triple and full_ok:
        verdict = "双/三窗可用但未达「最有效」（多半输给纯资金腿或10日偏弱）→ 继续软审计"
    else:
        verdict = "未达标 → 保持软审计，不开硬闸"

    lines.append(f"**结论**：{verdict}")
    lines.append("")
    lines.append(f"`hard_gate_candidate={most_effective}` | `HARD_GATE_FROZEN={rt.HARD_GATE_FROZEN}`")
    lines.append("")
    lines.append(f"明细：`{csv_path.name}`")

    meta = {
        "stamp": stamp,
        "phase": rt.PHASE,
        "hard_gate_frozen": rt.HARD_GATE_FROZEN,
        "hard_gate_candidate": most_effective,
        "triple_ok": triple,
        "window_oks": oks,
        "boost_ex5": float(b5.mean()) if b5.notna().any() else None,
        "boost_ex10": float(b10.mean()) if b10.notna().any() else None,
        "fund_ex5": float(f5.mean()) if f5.notna().any() else None,
        "fund_ex10": float(f10.mean()) if f10.notna().any() else None,
        "win_rate_5": win,
        "min_soft_score": rt.MIN_SOFT_SCORE,
        "soft_boost_cap": rt.SOFT_BOOST_CAP,
        "cost_roundtrip": cost,
    }
    (OUT_DIR / f"validation_{stamp}_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    md_path = OUT_DIR / f"validation_{stamp}.md"
    md_path.write_text("\n".join(lines), encoding="utf-8")
    print(md_path.read_text(encoding="utf-8"))
    print(f"\nwrote {csv_path} and {md_path}")
    return md_path


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=80)
    ap.add_argument("--cost-bps", type=float, default=20.0, help="单边成本bp，往返=2x")
    args = ap.parse_args()
    run(lookback_days=args.days, cost_bps=args.cost_bps)
