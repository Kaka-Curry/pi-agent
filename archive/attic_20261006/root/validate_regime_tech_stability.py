#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
稳定性反复验证（v1.3 影子盘）

1. 滚动 6 日窗 / 扩展窗
2. Bootstrap 日样本（有放回）
3. 相对随机篮子的显著性
4. 参数邻域敏感度
5. 按 regime 分层（range 只提示，不单独判有效）
6. 留一法（逐日剔除）
7. 剔除 n=1 后的 CI；trend 子样本 win≥55%

禁止：事后删点、解冻硬闸、强资金旁路。

用法：
  python3 validate_regime_tech_stability.py
  python3 validate_regime_tech_stability.py --boots 500

Called by: agent / shell for stability battery (does not unfreeze hard gate).
Writes: output/regime_tech/stability_YYYYMMDD.md + .json + panel CSV
  panel cols: date(YYYY-MM-DD), regime, n, scale, b5, b10, f5, f10, r5, r10
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

import regime_tech_v13 as rt

OUT_DIR = Path(__file__).resolve().parent / "output" / "regime_tech"
TECH_DIR = Path(__file__).resolve().parent / "output" / "technicals"
FACTORS = Path(__file__).resolve().parent / "data" / "input_data_with_factors.csv"


def _pct(x) -> str:
    if x is None or (isinstance(x, float) and (np.isnan(x) or np.isinf(x))):
        return "—"
    return f"{100 * float(x):+.2f}%"


def _load():
    fac = pd.read_csv(FACTORS, dtype={"ts_code": str}, low_memory=False)
    fac["trade_date"] = rt._parse_td(fac["trade_date"])
    if fac["net_mf_amount"].isna().mean() > 0.9 and rt.ENRICH.exists():
        en = pd.read_csv(
            rt.ENRICH, dtype={"ts_code": str}, usecols=["trade_date", "ts_code", "net_mf_amount"]
        )
        en["trade_date"] = rt._parse_td(en["trade_date"])
        fac = fac.drop(columns=["net_mf_amount"], errors="ignore").merge(
            en, on=["trade_date", "ts_code"], how="left"
        )
    px = fac[["trade_date", "ts_code", "close"]].dropna()
    wide = px.pivot(index="trade_date", columns="ts_code", values="close").sort_index()
    fwd5 = wide.shift(-5) / wide - 1
    fwd10 = wide.shift(-10) / wide - 1

    tech_dates: dict[pd.Timestamp, Path] = {}
    for f in sorted(TECH_DIR.glob("technicals_20*.csv")):
        if "validation" in f.name:
            continue
        tech_dates[pd.to_datetime(f.stem.replace("technicals_", "")[:8], format="%Y%m%d")] = f

    pos: dict = {}
    if rt.POS_JSON.exists():
        for s in json.loads(rt.POS_JSON.read_text(encoding="utf-8")).get("stocks") or []:
            pos[s.get("code") or s.get("ts_code")] = s
    return fac, tech_dates, pos, fwd5, fwd10


def _ex(codes: list[str], fr: pd.Series | None, pm: float) -> float:
    if not codes or fr is None or (isinstance(pm, float) and np.isnan(pm)):
        return float("nan")
    vals = [float(fr[c]) for c in codes if c in fr.index and pd.notna(fr[c])]
    return float(np.mean(vals) - pm) if vals else float("nan")


def _score_day(d, fac, tech_dates, pos) -> tuple[str, list[dict]]:
    """一次性打分某日全市场，供多组阈值复用（避免敏感度网格反复读盘）。"""
    tmap = {
        str(r["ts_code"]): r
        for _, r in pd.read_csv(tech_dates[d], dtype={"ts_code": str}).iterrows()
    }
    regime = rt.normalize_regime(rt.detect_regime(d)["regime"])
    day = fac[fac["trade_date"] == d]
    rows: list[dict] = []
    for _, row in day.iterrows():
        code = str(row["ts_code"])
        md, ms = rt._mf_window(code, d, fac)
        sc = rt.score_stock(code, row, tmap.get(code), regime, pos, md, ms)
        rows.append(
            {
                "code": code,
                "tier": sc["tier"],
                "soft_score": int(sc.get("soft_score", 0) or 0),
                "fund_quality": int(sc["fund"]["fund_quality"]),
                "volume_stall": bool(sc["fund"]["volume_stall"]),
                "shrink_drop": bool(sc["fund"]["shrink_drop"]),
                "group_match": bool(sc.get("group_match")),
                "allow_soft_boost": bool(sc.get("allow_soft_boost")),
                "hint": int(sc.get("tech_regime_hint") or 0),
            }
        )
    return regime, rows


def _pick_from_scored(regime: str, scored: list[dict], min_fq: int, min_sc: int, cap: int):
    """v1.3：仅 trend 可 boost；n<MIN_BOOST_N 清空；返回 (boost, fund, scale)。"""
    regime = rt.normalize_regime(regime)
    fund = [
        s["code"]
        for s in scored
        if s["fund_quality"] >= 2 and not s["volume_stall"] and s["tier"] != "高"
    ]
    if regime != "trend":
        return [], fund, 0.0
    boost = [
        s
        for s in scored
        if s["tier"] != "高"
        and s["fund_quality"] >= min_fq
        and not s["volume_stall"]
        and not s["shrink_drop"]
        and s["group_match"]
        and s["soft_score"] >= min_sc
    ]
    boost.sort(key=lambda x: (-x["soft_score"], -x["fund_quality"], x["code"]))
    boost = boost[:cap]
    if len(boost) < rt.MIN_BOOST_N:
        return [], fund, 0.0
    scale = float(min(len(boost), cap) / cap)
    return [s["code"] for s in boost], fund, scale


def build_day_cache(fac, tech_dates, pos, fwd5) -> list[dict]:
    """缓存每日打分结果；后续 build_panel 只做阈值筛选。"""
    dates = sorted([d for d in tech_dates if d in fwd5.index])
    cache: list[dict] = []
    for i, d in enumerate(dates, 1):
        loc = fwd5.index.get_loc(d)
        if not isinstance(loc, (int, np.integer)) or loc > len(fwd5.index) - 6:
            continue
        regime, scored = _score_day(d, fac, tech_dates, pos)
        univ = [s["code"] for s in scored]
        cache.append({"date": d, "regime": regime, "scored": scored, "univ": univ})
        if i % 10 == 0 or i == len(dates):
            print(f"  scored {i}/{len(dates)} days…", flush=True)
    return cache


def build_panel_from_cache(cache: list[dict], fwd5, fwd10, min_fq, min_sc, cap) -> pd.DataFrame:
    rows = []
    for day in cache:
        d = day["date"]
        boost, fund, scale = _pick_from_scored(
            day["regime"], day["scored"], min_fq, min_sc, cap
        )
        f5 = fwd5.loc[d]
        f10 = fwd10.loc[d] if d in fwd10.index else None
        p5 = float(pd.to_numeric(f5, errors="coerce").mean())
        p10 = (
            float(pd.to_numeric(f10, errors="coerce").mean())
            if f10 is not None
            else float("nan")
        )
        univ = day["univ"]
        rng = np.random.default_rng(int(d.strftime("%Y%m%d")) % (2**31))
        rnd = (
            list(rng.choice(univ, size=min(len(boost), len(univ)), replace=False))
            if boost and univ
            else []
        )
        # 超额按 boost_scale 缩放（小篮子降权，而非补信号）
        b5 = _ex(boost, f5, p5)
        b10 = _ex(boost, f10, p10)
        if boost and scale < 1.0:
            if b5 == b5:
                b5 = float(b5) * scale
            if b10 == b10:
                b10 = float(b10) * scale
        rows.append(
            {
                "date": d,
                "regime": rt.normalize_regime(day["regime"]),
                "n": len(boost),
                "scale": scale,
                "b5": b5,
                "b10": b10,
                "f5": _ex(fund, f5, p5),
                "f10": _ex(fund, f10, p10),
                "r5": _ex(rnd, f5, p5),
                "r10": _ex(rnd, f10, p10),
            }
        )
    return pd.DataFrame(rows)


def build_panel(fac, tech_dates, pos, fwd5, fwd10, min_fq, min_sc, cap) -> pd.DataFrame:
    cache = build_day_cache(fac, tech_dates, pos, fwd5)
    return build_panel_from_cache(cache, fwd5, fwd10, min_fq, min_sc, cap)


def summarize(sub: pd.DataFrame) -> dict:
    b5 = pd.to_numeric(sub["b5"], errors="coerce").dropna()
    if b5.empty:
        return {}
    b10 = pd.to_numeric(sub["b10"], errors="coerce").dropna()
    f5 = pd.to_numeric(sub["f5"], errors="coerce")
    r5 = pd.to_numeric(sub["r5"], errors="coerce")
    cum = b5.cumsum()
    dd = float((cum - cum.cummax()).min())
    aligned_f = f5.reindex(b5.index)
    aligned_r = r5.reindex(b5.index)
    return {
        "n": int(len(b5)),
        "m5": float(b5.mean()),
        "m10": float(b10.mean()) if len(b10) else float("nan"),
        "win": float((b5 > 0).mean()),
        "vs_fund5": float(b5.mean() - aligned_f.mean()),
        "vs_rand5": float(b5.mean() - aligned_r.mean()),
        "dd": dd,
        "beat_fund_share": float((b5 > aligned_f).mean()),
        "beat_rand_share": float((b5 > aligned_r).mean()),
    }


def run(boots: int = 400) -> Path:
    fac, tech_dates, pos, fwd5, fwd10 = _load()
    print(f"scoring day cache over {len(tech_dates)} tech files…", flush=True)
    cache = build_day_cache(fac, tech_dates, pos, fwd5)
    df = build_panel_from_cache(
        cache,
        fwd5,
        fwd10,
        rt.MIN_FUND_QUALITY,
        rt.MIN_SOFT_SCORE_TREND,
        rt.SOFT_BOOST_CAP,
    )
    # 有效 boost 日（规则已强制 n≥MIN_BOOST_N）；另保留全缓存日数供对照
    df = df[df["b5"].notna()].reset_index(drop=True)
    print(f"panel boost days (n≥{rt.MIN_BOOST_N}): {len(df)}", flush=True)
    stamp = pd.Timestamp.now().strftime("%Y%m%d")

    # v1.2b 长窗对照（不得事后删点抬高结论）
    REF_V12B = {"m5": 0.0161, "win": 0.5443, "dd": -0.3241}

    lines = [
        "# 稳定性反复验证报告（v1.3 影子盘）",
        "",
        f"> 生成：{stamp} | boost有效日={len(df)} | "
        f"{df['date'].min().date() if len(df) else '—'} → "
        f"{df['date'].max().date() if len(df) else '—'}",
        f"> 参数：fund_q≥{rt.MIN_FUND_QUALITY}, trend_score≥{rt.MIN_SOFT_SCORE_TREND}, "
        f"range_hint≥{rt.MIN_SOFT_SCORE_RANGE_HINT}, cap={rt.SOFT_BOOST_CAP}, "
        f"min_n={rt.MIN_BOOST_N}, stage={rt.ACCESS_STAGE}",
        f"> range不进boost；risk_off禁止升权；硬闸冻结；禁止事后删点",
        "",
    ]

    base = summarize(df)
    lines += [
        "## 0. 全样本基线（仅 trend boost 日）",
        "",
        f"- 5日超额 **{_pct(base.get('m5'))}** | 10日 **{_pct(base.get('m10'))}** | "
        f"胜率 **{base.get('win', float('nan')):.0%}**",
        f"- vs fund5 **{_pct(base.get('vs_fund5'))}** | vs random5 **{_pct(base.get('vs_rand5'))}**",
        f"- 路径DD **{_pct(base.get('dd'))}** | 日级赢fund占比 **{base.get('beat_fund_share', float('nan')):.0%}**",
        f"- vs v1.2b长窗：Δm5={_pct((base.get('m5') or 0) - REF_V12B['m5'])} | "
        f"Δwin={(base.get('win') or 0) - REF_V12B['win']:+.0%} | "
        f"ΔDD={_pct((base.get('dd') or 0) - REF_V12B['dd'])}",
        "",
    ]

    # rolling
    lines.append("## 1. 滚动 6 日窗（反复）")
    lines.append("")
    roll_stats = []
    for i in range(0, max(0, len(df) - 5)):
        s = summarize(df.iloc[i : i + 6])
        if s:
            roll_stats.append(s)
    roll = pd.DataFrame(roll_stats)
    pos_share = beat_fund_w = beat_rand_w = float("nan")
    if len(roll):
        pos_share = float((roll["m5"] > 0).mean())
        beat_fund_w = float((roll["vs_fund5"] > 0).mean())
        beat_rand_w = float((roll["vs_rand5"] > 0).mean())
        lines.append(f"- 窗数={len(roll)}")
        lines.append(
            f"- 窗均5日超额：均值 {_pct(roll['m5'].mean())} | "
            f"中位 {_pct(roll['m5'].median())} | 最差 {_pct(roll['m5'].min())} | "
            f"最好 {_pct(roll['m5'].max())}"
        )
        lines.append(
            f"- 窗>0 占比 **{pos_share:.0%}** | 窗赢fund **{beat_fund_w:.0%}** | "
            f"窗赢random **{beat_rand_w:.0%}**"
        )
        lines.append(
            f"- 窗胜率：P25={roll['win'].quantile(0.25):.0%} / "
            f"P50={roll['win'].median():.0%} / P75={roll['win'].quantile(0.75):.0%}"
        )
    else:
        lines.append("- 样本不足")
    lines.append("")

    # expanding
    lines.append("## 2. 扩展窗")
    lines.append("")
    exp_rows = []
    for k in range(6, len(df) + 1):
        s = summarize(df.iloc[:k])
        if s:
            s["k"] = k
            exp_rows.append(s)
    exp = pd.DataFrame(exp_rows)
    if len(exp):
        lines.append(
            f"- 扩展终点5日超额：起 {_pct(exp['m5'].iloc[0])} → 终 {_pct(exp['m5'].iloc[-1])}"
        )
        lines.append(
            f"- 扩展过程 m5>0 占比 **{float((exp['m5']>0).mean()):.0%}** | "
            f"vs_fund5>0 占比 **{float((exp['vs_fund5']>0).mean()):.0%}**"
        )
        lines.append(f"- 扩展 m5 标准差: {exp['m5'].std():.2%}（越小越稳）")
    lines.append("")

    # bootstrap — 样本已强制 n≥MIN_BOOST_N（等价于剔除 n=1）
    lines.append(f"## 3. Bootstrap 日样本（B={boots}，已剔除 n=1）")
    lines.append("")
    rng = np.random.default_rng(42)
    boot_m5, boot_win, boot_vs_f, boot_vs_r = [], [], [], []
    df_n2 = df[df["n"] >= rt.MIN_BOOST_N].reset_index(drop=True)
    idx = np.arange(len(df_n2))
    bm = np.array([])
    ci_lo = float("nan")
    if len(df_n2) == 0:
        lines.append("- 无 n≥2 样本")
    else:
        for _ in range(boots):
            take = rng.choice(idx, size=len(df_n2), replace=True)
            s = summarize(df_n2.iloc[take])
            if not s:
                continue
            boot_m5.append(s["m5"])
            boot_win.append(s["win"])
            boot_vs_f.append(s["vs_fund5"])
            boot_vs_r.append(s["vs_rand5"])
        if boot_m5:
            bm = np.array(boot_m5)
            ci_lo = float(np.quantile(bm, 0.025))
            lines.append(
                f"- 样本日={len(df_n2)}（规则已排除 n<{rt.MIN_BOOST_N}）"
            )
            lines.append(
                f"- 5日超额：均值 {_pct(bm.mean())} | "
                f"95%CI [{_pct(ci_lo)}, {_pct(np.quantile(bm,0.975))}]"
            )
            lines.append(f"- CI下界>0? **{'是' if ci_lo > 0 else '否'}**")
            lines.append(
                f"- 胜率：均值 {np.mean(boot_win):.0%} | "
                f"95%CI [{np.quantile(boot_win,0.025):.0%}, {np.quantile(boot_win,0.975):.0%}]"
            )
            lines.append(
                f"- vs fund5>0 bootstrap占比 **{float((np.array(boot_vs_f)>0).mean()):.0%}**"
            )
            lines.append(
                f"- vs random5>0 bootstrap占比 **{float((np.array(boot_vs_r)>0).mean()):.0%}**"
            )
    lines.append("")
    p_val = 1.0

    # vs random significance
    lines.append("## 4. 相对随机篮子显著性")
    lines.append("")
    if len(df_n2) == 0:
        obs = float("nan")
        p_val = 1.0
        lines.append("- 样本不足")
    else:
        obs = float(pd.to_numeric(df_n2["b5"], errors="coerce").mean())
        null = []
        for _ in range(boots):
            take = rng.choice(idx, size=len(df_n2), replace=True)
            null.append(
                float(pd.to_numeric(df_n2.iloc[take]["r5"], errors="coerce").mean())
            )
        null = np.array(null)
        p_val = float((null >= obs).mean())
        lines.append(f"- 观测 boost 5日均值 {_pct(obs)}")
        lines.append(
            f"- 随机篮子 null 95%上界 {_pct(np.quantile(null, 0.95))} | "
            f"单侧 p≈ **{p_val:.3f}**"
        )
        lines.append(
            f"- 显著优于随机(α=0.05)? **{'是' if p_val < 0.05 else '否（或弱）'}**"
        )
    lines.append("")

    # sensitivity（trend-only 网格；cap 邻域 6/8）
    lines.append("## 5. 参数邻域敏感度（仅 trend boost）")
    lines.append("")
    lines.append("| fund_q | min_score | cap | m5 | m10 | win | vs_fund5 | 评定 |")
    lines.append("|-------:|----------:|----:|---:|----:|----:|---------:|:-----|")
    sens = []
    for fq in (2, 3, 4):
        for sc in (5, 6, 7):
            for cap in (6, 8):
                tag = (
                    "当前"
                    if (
                        fq == rt.MIN_FUND_QUALITY
                        and sc == rt.MIN_SOFT_SCORE_TREND
                        and cap == rt.SOFT_BOOST_CAP
                    )
                    else ""
                )
                panel = build_panel_from_cache(cache, fwd5, fwd10, fq, sc, cap)
                panel = panel[panel["b5"].notna()]
                s = summarize(panel)
                if not s:
                    continue
                ok = s["m5"] > 0 and s["vs_fund5"] > -0.005 and s["win"] >= 0.55
                sens.append({**s, "fq": fq, "sc": sc, "cap": cap, "tag": tag, "ok": ok})
                lines.append(
                    f"| {fq} | {sc} | {cap} | {_pct(s['m5'])} | {_pct(s['m10'])} | "
                    f"{s['win']:.0%} | {_pct(s['vs_fund5'])} | {tag or ('稳' if ok else '弱')} |"
                )
    sens_df = pd.DataFrame(sens)
    near_ok = float("nan")
    if len(sens_df):
        near = sens_df[
            (sens_df["fq"].between(rt.MIN_FUND_QUALITY - 1, rt.MIN_FUND_QUALITY + 1))
            & (sens_df["sc"].between(rt.MIN_SOFT_SCORE_TREND - 1, rt.MIN_SOFT_SCORE_TREND + 1))
        ]
        near_ok = float(near["ok"].mean()) if len(near) else float("nan")
        lines.append("")
        lines.append(
            f"- 邻域（fq±1, score±1）稳健占比：**{near_ok:.0%}** "
            f"({int(near['ok'].sum())}/{len(near)})"
        )
    lines.append("")

    # regime — trend 判定有效；range 只提示不判
    lines.append("## 6. Regime 分层（range 不单独判有效）")
    lines.append("")
    trend_df = df[df["regime"] == "trend"].reset_index(drop=True)
    trend_s = summarize(trend_df)
    if trend_s:
        lines.append(
            f"- **trend（判定）** n={trend_s['n']}: m5={_pct(trend_s['m5'])} "
            f"m10={_pct(trend_s['m10'])} win={trend_s['win']:.0%} "
            f"vs_fund={_pct(trend_s['vs_fund5'])} DD={_pct(trend_s['dd'])}"
        )
        lines.append(
            f"- trend win≥55%? **{'是' if trend_s['win'] >= 0.55 else '否'}** | "
            f"trend m5>0? **{'是' if trend_s['m5'] > 0 else '否'}**"
        )
    else:
        lines.append("- trend 无有效 boost 日")
    # range/risk_off 在 boost panel 中应为空；从 cache 统计 hint 日
    range_days = sum(1 for c in cache if rt.normalize_regime(c["regime"]) == "range")
    risk_days = sum(1 for c in cache if rt.normalize_regime(c["regime"]) == "risk_off")
    lines.append(
        f"- **range**：缓存日={range_days}（仅提示，不进boost，不单独判定有效）"
    )
    lines.append(
        f"- **risk_off**：缓存日={risk_days}（禁止升权，只观察/防守）"
    )
    lines.append("")

    # LOO
    lines.append("## 7. 留一法")
    lines.append("")
    loo = []
    for i in range(len(df)):
        s = summarize(df.drop(index=i))
        if s:
            loo.append(s["m5"])
    loo_arr = np.array(loo) if loo else np.array([])
    if len(loo_arr):
        lines.append(
            f"- 留一后 m5：均值 {_pct(loo_arr.mean())} | 最差 {_pct(loo_arr.min())} | "
            f"最好 {_pct(loo_arr.max())} | 全为正? **{'是' if (loo_arr > 0).all() else '否'}**"
        )
        deltas = []
        for i in range(len(df)):
            s = summarize(df.drop(index=i))
            if s:
                deltas.append(
                    (i, s["m5"] - base["m5"], df.loc[i, "date"], df.loc[i, "b5"])
                )
        deltas.sort(key=lambda x: x[1])
        worst = deltas[0]
        lines.append(
            f"- 影响最大日: {pd.Timestamp(worst[2]).date()} "
            f"当日b5={_pct(worst[3])}（剔除后Δm5={_pct(worst[1])}；仅观测，不作删点证明）"
        )
    lines.append("")

    lines.append("## 稳定性总评（v1.3 通过标准）")
    lines.append("")
    checks = []
    # 必检
    checks.append(
        (
            "trend子样本超额为正",
            bool(trend_s and trend_s.get("m5", 0) > 0),
        )
    )
    checks.append(
        (
            "trend子样本胜率≥55%",
            bool(trend_s and trend_s.get("win", 0) >= 0.55),
        )
    )
    checks.append(
        (
            "全样本胜率较v1.2b基线提升",
            bool(base and (base.get("win") or 0) > REF_V12B["win"]),
        )
    )
    checks.append(
        (
            "路径DD下降或不恶化(≤v1.2b)",
            bool(base and (base.get("dd") or -1) >= REF_V12B["dd"]),
        )
    )
    checks.append(
        (
            "剔除n=1后 Bootstrap CI下界>0",
            bool(len(bm) and ci_lo > 0),
        )
    )
    checks.append(("相对随机 p<0.05", bool(p_val < 0.05)))
    if len(roll):
        checks.append(("滚动6日窗 m5>0 占比≥70%", bool(pos_share >= 0.70)))
    if len(sens_df) and not np.isnan(near_ok):
        checks.append(("参数邻域稳健占比≥50%", bool(near_ok >= 0.50)))
    if len(loo_arr):
        checks.append(("留一法 m5 全为正", bool((loo_arr > 0).all())))
    checks.append(("硬闸仍冻结", bool(rt.HARD_GATE_FROZEN)))
    checks.append(
        (
            "不作买入令",
            (not rt.is_buy_order_allowed()) and rt.ACCESS_STAGE in ("shadow", "trial"),
        )
    )

    pass_n = sum(1 for _, ok in checks if ok)
    for name, ok in checks:
        lines.append(f"- {'✓' if ok else '✗'} {name}")
    lines.append("")
    ratio = pass_n / len(checks) if checks else 0.0
    if ratio >= 0.85:
        if rt.ACCESS_STAGE == "trial":
            verdict = "稳定性**强** — 维持 trial 小资金试跑，硬闸冻结，勿升 soft_ranker 除非人工确认"
        else:
            verdict = "稳定性**强** — 可考虑进入小资金试跑(trial)，硬闸仍冻结"
    elif ratio >= 0.65:
        verdict = "稳定性**中等** — 维持当前 stage，硬闸冻结，继续观察"
    else:
        verdict = "稳定性**偏弱** — 考虑回退 shadow，勿开硬闸、勿作买入令"
    lines.append(f"**结论**：通过 {pass_n}/{len(checks)} → {verdict}")
    lines.append("")
    lines.append(
        f"`HARD_GATE_FROZEN={rt.HARD_GATE_FROZEN}` | `ACCESS_STAGE={rt.ACCESS_STAGE}` "
        f"| `is_buy_order={rt.is_buy_order_allowed()}`"
        f"（本脚本不解冻硬闸/不升 soft_ranker）"
    )

    meta = {
        "stamp": stamp,
        "phase": rt.PHASE,
        "access_stage": rt.ACCESS_STAGE,
        "n_days": len(df),
        "trend": trend_s,
        "ref_v12b": REF_V12B,
        "baseline": base,
        "bootstrap": {
            "m5_mean": float(np.mean(boot_m5)) if boot_m5 else None,
            "m5_ci": [float(np.quantile(bm, 0.025)), float(np.quantile(bm, 0.975))]
            if len(bm)
            else None,
            "p_vs_random": p_val,
        },
        "checks": {k: bool(v) for k, v in checks},
        "pass_ratio": ratio,
        "verdict": verdict,
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    md_path = OUT_DIR / f"stability_{stamp}.md"
    md_path.write_text("\n".join(lines), encoding="utf-8")
    (OUT_DIR / f"stability_{stamp}.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    df.assign(date=df["date"].dt.strftime("%Y-%m-%d")).to_csv(
        OUT_DIR / f"stability_panel_{stamp}.csv", index=False
    )
    print(md_path.read_text(encoding="utf-8"))
    print(f"\nwrote {md_path}")
    return md_path


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--boots", type=int, default=400)
    args = ap.parse_args()
    run(boots=args.boots)
