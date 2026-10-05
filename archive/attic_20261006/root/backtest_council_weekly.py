#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""理事会终选回测 + 候选池最优组合搜索 + 每周调仓分析。

用法:
  python backtest_council_weekly.py
  python backtest_council_weekly.py --asof 20260724 --windows 30,60,90,120

读写:
  - 读 data/input_data_with_factors.csv
  - 读 output/technicals/technicals_*.csv（若有）
  - 读 output/pool_fundamentals_latest.csv / recap/scores_all_*.csv
  - 写 output/graph_loop_select/council_backtest_{asof}.{json,md}
  - 写 output/graph_loop_select/weekly_rebalance_{asof}.md
"""

from __future__ import annotations

import argparse
import itertools
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
OUT_DIR = ROOT / "output" / "graph_loop_select"
PRICE_PATH = ROOT / "data" / "input_data_with_factors.csv"
FUND_PATH = ROOT / "output" / "pool_fundamentals_latest.csv"

SLEEVE_OF: dict[str, str] = {
    "002371.SZ": "equip_platform",
    "688012.SH": "equip_etch",
    "688072.SH": "equip_cvd",
    "688120.SH": "equip_cmp",
    "688082.SH": "equip_clean",
    "300604.SZ": "equip_test",
    "688627.SH": "equip_inspect",
    "301200.SZ": "equip_pcb_laser",
    "688700.SH": "equip_plate",
    "300776.SZ": "equip_pv_laser",
    "688008.SH": "storage_interface",
    "603986.SH": "storage_design",
    "300223.SZ": "storage_design",
    "688766.SH": "storage_design",
    "300502.SZ": "optical_module",
    "301205.SZ": "optical_module",
    "300054.SZ": "mat_cmp_pad",
    "688019.SH": "mat_cmp_slurry",
    "300666.SZ": "mat_target",
    "002428.SZ": "mat_inp",
    "600206.SH": "mat_inp",
    "002384.SZ": "pcb_ems",
    "301377.SZ": "pcb_drill",
    "688041.SH": "ai_cpu",
    "688347.SH": "foundry",
}
NAME_OF = {
    "002371.SZ": "北方华创",
    "688012.SH": "中微公司",
    "688072.SH": "拓荆科技",
    "688120.SH": "华海清科",
    "688082.SH": "盛美上海",
    "300604.SZ": "长川科技",
    "688627.SH": "精智达",
    "301200.SZ": "大族数控",
    "688700.SH": "东威科技",
    "300776.SZ": "帝尔激光",
    "688008.SH": "澜起科技",
    "603986.SH": "兆易创新",
    "300223.SZ": "北京君正",
    "688766.SH": "普冉股份",
    "300502.SZ": "新易盛",
    "301205.SZ": "联特科技",
    "300054.SZ": "鼎龙股份",
    "688019.SH": "安集科技",
    "300666.SZ": "江丰电子",
    "002428.SZ": "云南锗业",
    "600206.SH": "有研新材",
    "002384.SZ": "东山精密",
    "301377.SZ": "鼎泰高科",
    "688041.SH": "海光信息",
    "688347.SH": "华虹公司",
}
SEED_UNIVERSE = [
    "002371.SZ", "688012.SH", "688008.SH", "300502.SZ", "300054.SZ", "688019.SH",
    "603986.SH", "002384.SZ", "002428.SZ", "688120.SH", "300223.SZ", "688766.SH",
    "301200.SZ", "300604.SZ", "301377.SZ", "688627.SH", "300666.SZ", "600206.SH",
    "688072.SH", "688082.SH", "688700.SH", "300776.SZ", "301205.SZ", "688041.SH",
    "688347.SH",
]
BANLIST = {"301205.SZ", "688347.SH", "300776.SZ"}
EQUIP = {s for s in SLEEVE_OF.values() if s.startswith("equip_")}

COUNCIL: dict[str, float] = {
    "002371.SZ": 0.17,
    "688008.SH": 0.12,
    "300502.SZ": 0.12,
    "300054.SZ": 0.10,
    "688012.SH": 0.095,
    "688041.SH": 0.065,
    "688766.SH": 0.055,
    "603986.SH": 0.055,
    "301377.SZ": 0.05,
    "600206.SH": 0.05,
}
COUNCIL_CASH = 0.12
COUNCIL_LONG = {
    "002371.SZ", "688008.SH", "300502.SZ", "300054.SZ", "688012.SH", "688041.SH"
}
COUNCIL_ELAST = {"688766.SH", "603986.SH", "301377.SZ", "600206.SH"}

LONG_BUDGET = 0.67
ELAST_BUDGET = 0.21
CASH = 0.12
STAR_CAP = 0.35


@dataclass
class ComboResult:
    long: tuple[str, ...]
    elastic: tuple[str, ...]
    weights: dict[str, float]
    rets: dict[int, float]
    score: float


def _norm_asof(s: str) -> str:
    return str(s).replace("-", "")[:8]


def is_star(code: str) -> bool:
    return code.startswith("688")


def load_prices(codes: list[str]) -> pd.DataFrame:
    cols = [
        "trade_date", "ts_code", "close", "ret_1d", "ret_5d", "ret_20d", "ret_60d",
        "bias_ma20", "vol_ratio_5_20", "net_mf_amount", "hk_ratio_chg", "amount",
    ]
    raw = pd.read_csv(PRICE_PATH, low_memory=False)
    use = [c for c in cols if c in raw.columns]
    df = raw[use].copy()
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = df[df["ts_code"].isin(codes)].sort_values(["ts_code", "trade_date"])
    return df


def trading_dates(df: pd.DataFrame, asof: pd.Timestamp) -> list[pd.Timestamp]:
    return list(sorted(df.loc[df["trade_date"] <= asof, "trade_date"].unique()))


def window_returns(
    close_wide: pd.DataFrame, dates: list[pd.Timestamp], n: int
) -> pd.Series:
    if len(dates) <= n:
        return pd.Series(dtype=float)
    t1, t0 = dates[-1], dates[-(n + 1)]
    return close_wide.loc[t1] / close_wide.loc[t0] - 1.0


def portfolio_return(weights: dict[str, float], stock_rets: pd.Series, cash: float) -> float:
    del cash  # 现金收益记 0
    r = 0.0
    for c, w in weights.items():
        if c in stock_rets.index and pd.notna(stock_rets[c]):
            r += w * float(stock_rets[c])
    return r


def equal_role_weights(long: tuple[str, ...], elastic: tuple[str, ...]) -> dict[str, float]:
    w: dict[str, float] = {}
    lw = LONG_BUDGET / len(long)
    ew = ELAST_BUDGET / len(elastic)
    for c in long:
        w[c] = lw
    for c in elastic:
        w[c] = ew
    return w


def star_weight(weights: dict[str, float]) -> float:
    return sum(w for c, w in weights.items() if is_star(c))


def long_ok(long: tuple[str, ...]) -> bool:
    sleeves = [SLEEVE_OF[c] for c in long]
    if sum(1 for s in sleeves if s in EQUIP) > 2:
        return False
    if sum(1 for s in sleeves if s == "optical_module") > 1:
        return False
    return True


def elast_ok(elastic: tuple[str, ...]) -> bool:
    sleeves = [SLEEVE_OF[c] for c in elastic]
    return sum(1 for s in sleeves if s == "storage_design") <= 2


def search_best(
    pool: list[str],
    rets_by_n: dict[int, pd.Series],
    windows: list[int],
    top_long: int = 80,
) -> list[ComboResult]:
    valid_long: list[tuple[tuple[str, ...], float]] = []
    for long in itertools.combinations(pool, 6):
        if not long_ok(long):
            continue
        scores = []
        for n in windows:
            sr = rets_by_n[n]
            vals = [float(sr[c]) for c in long if c in sr.index and pd.notna(sr[c])]
            if len(vals) < 5:
                scores.append(float("nan"))
            else:
                scores.append(float(np.mean(vals)))
        if any(np.isnan(scores)):
            continue
        valid_long.append((long, float(np.mean(scores))))
    valid_long.sort(key=lambda x: x[1], reverse=True)
    valid_long = valid_long[:top_long]

    results: list[ComboResult] = []
    for long, _ in valid_long:
        remain = [c for c in pool if c not in long]
        best_local: ComboResult | None = None
        for elastic in itertools.combinations(remain, 4):
            if not elast_ok(elastic):
                continue
            weights = equal_role_weights(long, elastic)
            if star_weight(weights) > STAR_CAP + 1e-9:
                continue
            rets: dict[int, float] = {}
            ok = True
            for n in windows:
                sr = rets_by_n[n]
                miss = sum(1 for c in weights if c not in sr.index or pd.isna(sr[c]))
                if miss > 1:
                    ok = False
                    break
                rets[n] = portfolio_return(weights, sr, CASH)
            if not ok:
                continue
            score = float(np.mean([rets[n] for n in windows]))
            cand = ComboResult(long, elastic, weights, rets, score)
            if best_local is None or cand.score > best_local.score:
                best_local = cand
        if best_local is not None:
            results.append(best_local)

    results.sort(key=lambda x: x.score, reverse=True)
    return results


def load_fund_map() -> dict[str, dict[str, Any]]:
    if not FUND_PATH.exists():
        return {}
    df = pd.read_csv(FUND_PATH)
    out: dict[str, dict[str, Any]] = {}
    for r in df.itertuples():
        out[str(r.ts_code)] = {
            "roe": getattr(r, "roe", None),
            "netprofit_yoy": getattr(r, "netprofit_yoy", None),
            "revenue_yoy": getattr(r, "revenue_yoy", None),
        }
    return out


def load_scores(asof: str) -> pd.DataFrame | None:
    p = ROOT / "output" / "recap" / f"scores_all_{asof}.csv"
    return pd.read_csv(p) if p.exists() else None


def load_technicals(asof: str) -> pd.DataFrame | None:
    p = ROOT / "output" / "technicals" / f"technicals_{asof}.csv"
    if not p.exists():
        files = sorted((ROOT / "output" / "technicals").glob("technicals_20*.csv"))
        if not files:
            return None
        p = files[-1]
    return pd.read_csv(p)


def weekly_analysis(
    asof: str,
    weights: dict[str, float],
    px: pd.DataFrame,
    dates: list[pd.Timestamp],
) -> dict[str, Any]:
    fund = load_fund_map()
    scores = load_scores(asof)
    tech = load_technicals(asof)
    asof_ts = dates[-1]
    week_ago = dates[-6] if len(dates) >= 6 else dates[0]

    rows = []
    reduce_flags = 0
    add_flags = 0

    for code, w in sorted(weights.items(), key=lambda x: -x[1]):
        sub = px[px["ts_code"] == code].set_index("trade_date").sort_index()
        if asof_ts not in sub.index or week_ago not in sub.index:
            continue
        c0 = float(sub.loc[week_ago, "close"])
        c1 = float(sub.loc[asof_ts, "close"])
        week_ret = c1 / c0 - 1.0
        bias = None
        if "bias_ma20" in sub.columns and pd.notna(sub.loc[asof_ts, "bias_ma20"]):
            bias = float(sub.loc[asof_ts, "bias_ma20"])
        mf = None
        if "net_mf_amount" in sub.columns:
            tail = sub.loc[week_ago:asof_ts, "net_mf_amount"].dropna()
            mf = float(tail.mean()) if len(tail) else None
        hk = None
        if "hk_ratio_chg" in sub.columns and pd.notna(
            sub.loc[asof_ts].get("hk_ratio_chg", np.nan)
        ):
            hk = float(sub.loc[asof_ts, "hk_ratio_chg"])

        fund_note = ""
        yoy = fund.get(code, {}).get("netprofit_yoy")
        if yoy is not None and pd.notna(yoy) and float(yoy) < -20:
            fund_note = f"利润同比{float(yoy):.0f}%"
            reduce_flags += 1

        tech_note = ""
        rsi = None
        overall = None
        if tech is not None and "ts_code" in tech.columns:
            tr = tech[tech["ts_code"] == code]
            if not tr.empty:
                overall = tr.iloc[0].get("overall_rating")
                raw = tr.iloc[0].get("raw_values_json")
                if isinstance(raw, str) and raw.startswith("{"):
                    try:
                        rsi = json.loads(raw).get("rsi")
                    except Exception:
                        pass
        if rsi is not None and rsi > 75:
            tech_note = f"RSI{rsi:.0f}过热"
            reduce_flags += 1
        elif rsi is not None and rsi < 30:
            tech_note = f"RSI{rsi:.0f}超卖"
            add_flags += 1

        sent_note = ""
        if week_ret > 0.15:
            sent_note = "周涨>15%拥挤"
            reduce_flags += 1
        elif week_ret < -0.12:
            sent_note = "周跌>12%恐慌"
            add_flags += 1
        if mf is not None and mf < 0 and week_ret < -0.05:
            sent_note = (sent_note + "+资金净流出").strip("+")

        rank = None
        if scores is not None and "ts_code" in scores.columns:
            sc = scores[scores["ts_code"] == code]
            if not sc.empty and "rank_today_v3" in sc.columns:
                rank = float(sc.iloc[0]["rank_today_v3"])

        role = "长期" if code in COUNCIL_LONG else "弹性"
        note_parts = [x for x in [fund_note, tech_note, sent_note] if x]
        rows.append({
            "code": code,
            "name": NAME_OF.get(code, code),
            "role": role,
            "weight": w,
            "week_ret": week_ret,
            "bias": bias,
            "rsi": rsi,
            "overall": overall,
            "mf_5d": mf,
            "hk_chg": hk,
            "v3_rank": rank,
            "notes": "; ".join(note_parts) if note_parts else "—",
        })

    decision = "持有观察"
    detail = []
    if reduce_flags >= 3:
        decision = "建议轻减拥挤/过热仓（≤2 只，单票≤3pct）"
        detail.append(f"减仓信号计数={reduce_flags}")
    elif add_flags >= 3 and reduce_flags == 0:
        decision = "弹性仓可小幅加仓超卖票（总弹性≤24%）"
        detail.append(f"加仓信号计数={add_flags}")
    else:
        detail.append(f"信号温和（减{reduce_flags}/加{add_flags}），维持目标权重")
    detail.append("无实盘市值输入时不做漂移强平；有持仓请叠加 weekly_long_portfolio_check.py")

    return {
        "asof": asof,
        "decision": decision,
        "detail": detail,
        "rows": rows,
        "reduce_flags": reduce_flags,
        "add_flags": add_flags,
    }


def fmt_pct(x: float | None) -> str:
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "—"
    return f"{x * 100:+.2f}%"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--asof", default="20260724")
    ap.add_argument("--windows", default="30,60,90,120")
    ap.add_argument("--top-long", type=int, default=100)
    args = ap.parse_args()
    asof = _norm_asof(args.asof)
    windows = [int(x) for x in args.windows.split(",")]
    asof_ts = pd.Timestamp(f"{asof[:4]}-{asof[4:6]}-{asof[6:8]}")

    pool = [c for c in SEED_UNIVERSE if c not in BANLIST]
    all_codes = sorted(set(pool) | set(COUNCIL))
    px = load_prices(all_codes)
    dates = trading_dates(px, asof_ts)
    if len(dates) < max(windows) + 2:
        raise SystemExit(f"交易日不足：有 {len(dates)}，需要 ≥{max(windows)+2}")

    close_wide = px.pivot_table(index="trade_date", columns="ts_code", values="close")
    rets_by_n = {n: window_returns(close_wide, dates, n) for n in windows}

    council_rets = {
        n: portfolio_return(COUNCIL, rets_by_n[n], COUNCIL_CASH) for n in windows
    }
    per_name = {
        c: {
            n: (
                float(rets_by_n[n][c])
                if c in rets_by_n[n].index and pd.notna(rets_by_n[n][c])
                else None
            )
            for n in windows
        }
        for c in COUNCIL
    }
    eq_w = equal_role_weights(tuple(sorted(COUNCIL_LONG)), tuple(sorted(COUNCIL_ELAST)))
    council_eq_rets = {n: portfolio_return(eq_w, rets_by_n[n], CASH) for n in windows}

    print(f"搜索候选池 {len(pool)} 只，top_long={args.top_long} …")
    best_list = search_best(pool, rets_by_n, windows, top_long=args.top_long)
    best = best_list[0] if best_list else None
    top5 = best_list[:5]

    weekly = weekly_analysis(asof, COUNCIL, px, dates)

    pool_rets = {}
    for n in windows:
        sr = rets_by_n[n]
        vals = [float(sr[c]) for c in pool if c in sr.index and pd.notna(sr[c])]
        pool_rets[n] = float(np.mean(vals)) if vals else float("nan")

    payload = {
        "asof": asof,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "windows": windows,
        "method": "buy_hold_fixed_weight_cash0",
        "council": {
            "weights": COUNCIL,
            "cash": COUNCIL_CASH,
            "returns": {str(k): v for k, v in council_rets.items()},
            "equal_role_returns": {str(k): v for k, v in council_eq_rets.items()},
            "per_name": {
                c: {str(k): v for k, v in d.items()} for c, d in per_name.items()
            },
        },
        "pool_equal_weight_bench": {str(k): v for k, v in pool_rets.items()},
        "best": None
        if best is None
        else {
            "long": list(best.long),
            "elastic": list(best.elastic),
            "weights": best.weights,
            "returns": {str(k): v for k, v in best.rets.items()},
            "score_mean": best.score,
            "names_long": [NAME_OF.get(c, c) for c in best.long],
            "names_elastic": [NAME_OF.get(c, c) for c in best.elastic],
        },
        "top5": [
            {
                "long": [NAME_OF.get(c, c) for c in r.long],
                "elastic": [NAME_OF.get(c, c) for c in r.elastic],
                "codes_long": list(r.long),
                "codes_elastic": list(r.elastic),
                "returns": {str(k): v for k, v in r.rets.items()},
                "score_mean": r.score,
                "star_w": star_weight(r.weights),
            }
            for r in top5
        ],
        "weekly": weekly,
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    json_path = OUT_DIR / f"council_backtest_{asof}.json"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        f"# 理事会组合回测 + 候选池最优 + 每周调仓 · {asof}",
        "",
        f"> 生成 {payload['generated_at']} · 买持固定权重 · 现金收益记 0 · 交易日窗口",
        "",
        "## 1. 理事会终选收益",
        "",
        "| 窗口 | 理事会（权威权重） | 理事会等权角色 | 候选池等权基准 |",
        "|------|------------------:|---------------:|---------------:|",
    ]
    for n in windows:
        lines.append(
            f"| {n}日 | {fmt_pct(council_rets[n])} | {fmt_pct(council_eq_rets[n])} | {fmt_pct(pool_rets[n])} |"
        )
    lines += [
        "",
        "### 分票贡献（买持）",
        "",
        "| 代码 | 名称 | 权重 | " + " | ".join(f"{n}日" for n in windows) + " |",
        "|------|------|-----:|" + "|".join(["---:"] * len(windows)) + "|",
    ]
    for c, w in sorted(COUNCIL.items(), key=lambda x: -x[1]):
        cells = " | ".join(fmt_pct(per_name[c][n]) for n in windows)
        lines.append(f"| {c} | {NAME_OF.get(c, c)} | {w*100:.1f}% | {cells} |")

    lines += ["", "## 2. 候选池约束下的历史最优组合", ""]
    if best is None:
        lines.append("未找到合法组合。")
    else:
        lines += [
            f"**目标函数**：{windows} 日收益算术均值最大化（长期等权分 67%、弹性等权分 21%、现金 12%）。",
            "",
            f"**最优长期**：{', '.join(NAME_OF.get(c, c) for c in best.long)}",
            f"**最优弹性**：{', '.join(NAME_OF.get(c, c) for c in best.elastic)}",
            f"**科创权重**：{star_weight(best.weights)*100:.1f}%",
            "",
            "| 窗口 | 最优组合 | 理事会权威 | 差额 |",
            "|------|--------:|----------:|-----:|",
        ]
        for n in windows:
            diff = best.rets[n] - council_rets[n]
            lines.append(
                f"| {n}日 | {fmt_pct(best.rets[n])} | {fmt_pct(council_rets[n])} | {fmt_pct(diff)} |"
            )
        lines += ["", "### Top5（按四窗口均值）", ""]
        for i, r in enumerate(top5, 1):
            lines.append(
                f"{i}. L[{', '.join(NAME_OF.get(c, c) for c in r.long)}] + "
                f"E[{', '.join(NAME_OF.get(c, c) for c in r.elastic)}] · "
                f"均值 {fmt_pct(r.score)} · "
                + " / ".join(f"{n}d {fmt_pct(r.rets[n])}" for n in windows)
            )

    lines += [
        "",
        "## 3. 本周调仓分析（资金 / 技术 / 舆情代理）",
        "",
        f"**决议：{weekly['decision']}**",
        "",
    ]
    for d in weekly["detail"]:
        lines.append(f"- {d}")
    lines += [
        "",
        "| 代码 | 名称 | 角色 | 权重 | 周收益 | bias20 | RSI | V3排名 | 资金5日均 | 备注 |",
        "|------|------|------|-----:|-------:|-------:|----:|-------:|----------:|------|",
    ]
    for r in weekly["rows"]:
        bias_s = "—" if r["bias"] is None else f"{r['bias']*100:.1f}%"
        rsi_s = "—" if r["rsi"] is None else f"{r['rsi']:.0f}"
        rank_s = "—" if r["v3_rank"] is None else f"{r['v3_rank']:.0f}"
        mf_s = "—" if r["mf_5d"] is None else f"{r['mf_5d']:.0f}"
        lines.append(
            f"| {r['code']} | {r['name']} | {r['role']} | {r['weight']*100:.1f}% | "
            f"{fmt_pct(r['week_ret'])} | {bias_s} | {rsi_s} | {rank_s} | {mf_s} | {r['notes']} |"
        )
    lines += [
        "",
        "### 舆情说明",
        "",
        "本库无独立舆情 API；本周用 **周涨跌极端值 + 主力净流入 + 北向变化** 作拥挤/恐慌代理，"
        "不编造新闻。重大事件需人工补录。",
        "",
        "### 每周例行命令",
        "",
        "```bash",
        f"python backtest_council_weekly.py --asof {asof}",
        f"python weekly_long_portfolio_check.py --asof {asof}",
        "```",
        "",
    ]

    md_path = OUT_DIR / f"council_backtest_{asof}.md"
    md_path.write_text("\n".join(lines), encoding="utf-8")
    weekly_path = OUT_DIR / f"weekly_rebalance_{asof}.md"
    weekly_path.write_text(
        "\n".join(
            [
                f"# 每周调仓建议 · {asof}",
                "",
                f"**决议：{weekly['decision']}**",
                "",
                *[f"- {d}" for d in weekly["detail"]],
                "",
                f"详见 `council_backtest_{asof}.md` §3。",
            ]
        ),
        encoding="utf-8",
    )

    print(f"wrote {json_path}")
    print(f"wrote {md_path}")
    print("council:", {n: fmt_pct(council_rets[n]) for n in windows})
    if best:
        print(
            "best mean:",
            fmt_pct(best.score),
            [NAME_OF.get(c, c) for c in best.long],
            [NAME_OF.get(c, c) for c in best.elastic],
        )
    print("weekly:", weekly["decision"])


if __name__ == "__main__":
    main()
