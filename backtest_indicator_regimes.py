# -*- coding: utf-8 -*-
"""分环境指标有效性回测器（regime-aware indicator backtester）

为什么存在
----------
`indicator_scoreboard.py` 的 signal_ledger 起初只有 6 条手动/估计种子，样本极小，
仪表盘永远显示「样本不足」。本脚本用**真实历史因子数据**给每个 playbook 指标
做前向收益回测，并按市场环境(BULL/NEUTRAL/BEAR)分层，产出「该指标在此环境到底
管不管用」的统计证据，直接把 scoreboard 的命中率从个位数样本提升到成百上千。

数据
----
- 输入：data/input_data_with_factors.csv（187 只 / 2022-01-04→2026-08-13，含 OHLCV、
  ma5/20/60、bias、OBV、资金流、融资、港股通、板块动量、分钟数据共 45 列）
- 市场 regime：由 data/index_000300_daily_full.csv（沪深300）的 ma20/ma60 与斜率判定
- 基准：沪深300 当日 forward-5d 收益；个股 excess = 个股 fwd - 基准 fwd

指标定义（均取「方向」与 playbook 一致）
-----------------------------------------
- ma_support      做多：close>ma60 且 price 回踩至 ma20 附近(-5%~+3%)，趋势支撑有效
- rps             做多：ret_60d 位于当日横截面前 20%（相对强度/动量）
- fund_flow       做多：主力净流入 net_mf_amount>0
- mainline        做多：板块 20 日收益位于当日前 30%（主线热度）
- breakout        做多：vol_ratio_5_20>=2 且 ret_5d>0（放量起爆）
- volume_rhythm   做多：volume_rhythm_score 位于当日前 30%（量价节奏健康）
- divergence      做多：obv_slope_5d>0 但 ret_5d<0（价弱 OBV 强 = 底背离）
- overheat_filter 做空过滤：ret_5d>=25% 视为超涨，验证「之后是否跑输基准」（命中=跑输）

输出
----
- data/indicator_backtest.json（机器可读，供 indicator_scoreboard 加载）
- output/recap/indicator_backtest_report.md（人读）

设计原则
--------
- audit-only：只产出统计，绝不写回 score_v3 / OQS / 主评分链；
- 环境是第一维度：同指标在 BULL vs BEAR 的命中率/α 分别统计；
- 综合看：每个指标给「连续强度」用于算 IC（排序相关），不只二元命中。
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
FACTOR_CSV = ROOT / "data" / "input_data_with_factors.csv"
IDX_300 = ROOT / "data" / "index_000300_daily_full.csv"
OUT_JSON = ROOT / "data" / "indicator_backtest.json"
OUT_MD = ROOT / "output" / "recap" / "indicator_backtest_report.md"

FWD = 5  # 主观察窗口：前向 5 日
FWD2 = 10  # 次窗口

INDICATOR_LABELS = {
    "ma_support": "均线支撑/回踩(ma20)",
    "rps": "RPS相对强度(60日)",
    "fund_flow": "主力资金流(净流入)",
    "mainline": "板块主线(20日热度)",
    "breakout": "放量起爆(vol_ratio)",
    "volume_rhythm": "量价节奏(score)",
    "divergence": "底背离(OBV vs 价)",
    "combo": "多指标共振(≥2同向)",
    "overheat_filter": "超涨过滤(5日涨幅)",
    "rebound_setup": "超跌深坑反转(ret60≤-25%)",
}


# ───────────────────────────── 数据准备 ─────────────────────────────
def load_factor() -> pd.DataFrame:
    cols = [
        "trade_date", "ts_code", "close", "ma5", "ma20", "ma60", "bias_ma20",
        "ret_5d", "ret_60d", "net_mf_amount", "sector_ret_20d",
        "vol_ratio_5_20", "volume_rhythm_score", "obv_slope_5d",
    ]
    df = pd.read_csv(FACTOR_CSV, usecols=cols)
    df["trade_date"] = df["trade_date"].astype(str)
    df = df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)
    # 前向收益（个股）
    df["fwd5"] = df.groupby("ts_code")["close"].transform(
        lambda s: s.shift(-FWD) / s - 1
    )
    df["fwd10"] = df.groupby("ts_code")["close"].transform(
        lambda s: s.shift(-FWD2) / s - 1
    )
    return df


def build_regime() -> pd.Series:
    """每日市场 regime：基于沪深300 的 ma20/ma60 与 ma20 斜率。"""
    idx = pd.read_csv(IDX_300, usecols=["trade_date", "close"])
    idx["trade_date"] = pd.to_datetime(idx["trade_date"], format="%Y%m%d").dt.strftime("%Y-%m-%d")
    idx = idx.sort_values("trade_date").reset_index(drop=True)
    idx["ma20"] = idx["close"].rolling(20).mean()
    idx["ma60"] = idx["close"].rolling(60).mean()
    idx["ma20_slope"] = idx["ma20"].pct_change(5)
    cond_bull = (idx["ma20"] > idx["ma60"]) & (idx["ma20_slope"] > 0)
    cond_bear = (idx["ma20"] < idx["ma60"]) & (idx["ma20_slope"] < 0)
    idx["regime"] = np.where(cond_bull, "BULL", np.where(cond_bear, "BEAR", "NEUTRAL"))
    idx = idx.drop_duplicates("trade_date")
    return idx.set_index("trade_date")["regime"]


def load_mkt_fwd() -> pd.Series:
    """沪深300 每日 forward-5d 收益（基准）。"""
    idx = pd.read_csv(IDX_300, usecols=["trade_date", "close"])
    idx["trade_date"] = pd.to_datetime(idx["trade_date"], format="%Y%m%d").dt.strftime("%Y-%m-%d")
    idx = idx.sort_values("trade_date").reset_index(drop=True)
    idx["mkt_fwd5"] = idx["close"].shift(-FWD) / idx["close"] - 1
    idx = idx.drop_duplicates("trade_date")
    return idx.set_index("trade_date")["mkt_fwd5"]


# ───────────────────────────── 信号构造 ─────────────────────────────
def add_signals(df: pd.DataFrame) -> pd.DataFrame:
    """为每个指标添加布尔信号 long_signal 与连续强度 strength。"""
    d = df.copy()
    # 横截面分位（按交易日）
    d["rps_pct"] = d.groupby("trade_date")["ret_60d"].rank(pct=True)
    d["mainline_pct"] = d.groupby("trade_date")["sector_ret_20d"].rank(pct=True)
    d["rhythm_pct"] = d.groupby("trade_date")["volume_rhythm_score"].rank(pct=True)

    # ma_support：回踩 ma20 附近且站在 ma60 之上
    d["sig_ma_support"] = (
        (d["close"] > d["ma60"])
        & (d["bias_ma20"] >= -0.05)
        & (d["bias_ma20"] <= 0.03)
    )
    d["str_ma_support"] = -d["bias_ma20"]  # 越贴近支撑越强

    # rps：相对强度前 20%
    d["sig_rps"] = d["rps_pct"] >= 0.80
    d["str_rps"] = d["ret_60d"]

    # fund_flow：主力净流入
    d["sig_fund_flow"] = d["net_mf_amount"] > 0
    d["str_fund_flow"] = d["net_mf_amount"]

    # mainline：板块热度前 30%
    d["sig_mainline"] = d["mainline_pct"] >= 0.70
    d["str_mainline"] = d["sector_ret_20d"]

    # breakout：放量起爆
    d["sig_breakout"] = (d["vol_ratio_5_20"] >= 2.0) & (d["ret_5d"] > 0)
    d["str_breakout"] = d["vol_ratio_5_20"]

    # volume_rhythm：量价节奏前 30%
    d["sig_volume_rhythm"] = d["rhythm_pct"] >= 0.70
    d["str_volume_rhythm"] = d["volume_rhythm_score"]

    # divergence：底背离（价弱 OBV 强）
    d["sig_divergence"] = (d["obv_slope_5d"] > 0) & (d["ret_5d"] < 0)
    d["str_divergence"] = d["obv_slope_5d"] - d["ret_5d"]

    # rebound_setup：超跌深坑反转（实证 lift>1 特征：深坑+极负乖离+均线空头+中期深跌）
    # 与顺势主线互补，专抓"跌透后反转"类标的（体系原盲区）
    d["sig_rebound_setup"] = (
        (d["ret_60d"] <= -0.25)
        & (d["bias_ma20"] <= -0.08)
        & (d["ma5"] < d["ma20"])
        & (d["ma20"] < d["ma60"])
    )
    d["str_rebound_setup"] = d["ret_60d"]  # 越深坑越强

    # overheat_filter：超涨（做空过滤，方向 bearish）
    d["sig_overheat_filter"] = d["ret_5d"] >= 0.25
    d["str_overheat_filter"] = d["ret_5d"]

    # 多指标共振(combo)：≥2 个 bullish 信号同向，且未触发超涨过滤 → 验证「综合看」优于单指标
    bull_cols = ["sig_ma_support", "sig_rps", "sig_fund_flow", "sig_mainline",
                 "sig_breakout", "sig_volume_rhythm", "sig_divergence",
                 "sig_rebound_setup"]
    d["sig_count"] = d[[c for c in bull_cols]].sum(axis=1)
    d["sig_combo"] = (d["sig_count"] >= 2) & (~d["sig_overheat_filter"])
    d["str_combo"] = d["sig_count"]

    return d


# ───────────────────────────── 统计 ─────────────────────────────
def _ic(strength: pd.Series, excess: pd.Series) -> float | None:
    m = strength.notna() & excess.notna()
    if m.sum() < 30:
        return None
    try:
        return round(float(strength[m].corr(excess[m], method="spearman")), 3)
    except Exception:
        return None


def backtest() -> dict:
    df = load_factor()
    regime = build_regime()
    mkt_fwd = load_mkt_fwd()
    df["regime"] = df["trade_date"].map(regime)
    df["mkt_fwd5"] = df["trade_date"].map(mkt_fwd)
    df["excess5"] = df["fwd5"] - df["mkt_fwd5"]
    df = add_signals(df)

    # 仅用有完整信号的窗口
    df = df.dropna(subset=["fwd5", "excess5", "regime"])

    specs = [
        ("ma_support", "bullish"),
        ("rps", "bullish"),
        ("fund_flow", "bullish"),
        ("mainline", "bullish"),
        ("breakout", "bullish"),
        ("volume_rhythm", "bullish"),
        ("divergence", "bullish"),
        ("combo", "bullish"),
        ("rebound_setup", "bullish"),
        ("overheat_filter", "bearish"),
    ]

    result: dict[str, Any] = {
        "as_of": date.today().strftime("%Y-%m-%d"),
        "method": (
            f"个股前向{FWD}日收益 vs 沪深300基准；regime 由沪深300 ma20/ma60+斜率判定；"
            "bullish 指标 hit=excess>0，bearish(overheat) hit=excess<0"
        ),
        "indicators": {},
    }

    for ind, direction in specs:
        sig = df[df[f"sig_{ind}"]].copy()
        by_reg: dict[str, Any] = {}
        for rg in ("BULL", "NEUTRAL", "BEAR"):
            sub = sig[sig["regime"] == rg]
            n = len(sub)
            if n < 10:
                by_reg[rg] = {"n": n, "hit_rate": None, "avg_alpha": None,
                              "avg_ret": None, "ic": None}
                continue
            # bullish: 超额>0 为命中；bearish(overheat): 超额<0 为命中（过滤正确）
            if direction == "bullish":
                hit = (sub["excess5"] > 0).mean()
            else:
                hit = (sub["excess5"] < 0).mean()
            by_reg[rg] = {
                "n": int(n),
                "hit_rate": round(float(hit), 3),
                "avg_alpha": round(float(sub["excess5"].mean() * 100), 2),  # 百分点
                "avg_ret": round(float(sub["fwd5"].mean() * 100), 2),
                "ic": _ic(sub[f"str_{ind}"], sub["excess5"]),
            }
        # 全环境
        n_all = len(sig)
        if direction == "bullish":
            hit_all = (sig["excess5"] > 0).mean()
        else:
            hit_all = (sig["excess5"] < 0).mean()
        by_reg["ALL"] = {
            "n": int(n_all),
            "hit_rate": round(float(hit_all), 3),
            "avg_alpha": round(float(sig["excess5"].mean() * 100), 2),
            "avg_ret": round(float(sig["fwd5"].mean() * 100), 2),
            "ic": _ic(sig[f"str_{ind}"], sig["excess5"]),
        }
        result["indicators"][ind] = {
            "label": INDICATOR_LABELS[ind],
            "direction": direction,
            "by_regime": by_reg,
        }
    return result


def regime_weights(backtest: dict) -> dict:
    """由各环境 bullish 指标的 avg_alpha 推出相对权重（softmax 风格）。

    仅用 bullish 指标做「做多该信谁」的权重；overheat 作为独立过滤强度。
    """
    regimes = ("BULL", "NEUTRAL", "BEAR")
    out: dict[str, Any] = {}
    for rg in regimes:
        rows = []
        for ind, spec in backtest["indicators"].items():
            if spec["direction"] != "bullish":
                continue
            cell = spec["by_regime"].get(rg, {})
            if cell.get("n", 0) >= 30 and cell.get("hit_rate") is not None:
                rows.append((ind, spec["label"], cell["hit_rate"], cell["avg_alpha"]))
        if not rows:
            out[rg] = []
            continue
        # 权重 = softmax(avg_alpha)，仅取正向 α；命中率作门槛
        alphas = np.array([max(0.0, a) for _, _, _, a in rows], dtype=float)
        if alphas.sum() <= 0:
            w = np.ones(len(rows)) / len(rows)
        else:
            z = np.exp(alphas / (alphas.std() + 1e-9))
            w = z / z.sum()
        out[rg] = [
            {"indicator": ind, "label": lab, "hit_rate": hr,
             "avg_alpha": a, "weight": round(float(wt), 3)}
            for (ind, lab, hr, a), wt in zip(rows, w)
        ]
    return out


def main() -> None:
    bt = backtest()
    weights = regime_weights(bt)
    bt["regime_weights"] = weights

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(bt, ensure_ascii=False, indent=2), encoding="utf-8")

    # 报告
    lines = ["# 分环境指标有效性回测报告\n",
             f"> 生成日期：{bt['as_of']}  ·  方法：{bt['method']}\n"]
    lines.append("## 一、环境 × 指标 命中率与超额 α（%）")
    lines.append("")
    lines.append("| 指标 | 方向 | BULL 命中/α/n | NEUTRAL 命中/α/n | BEAR 命中/α/n | 全环境 命中/α/n |")
    lines.append("|------|------|------|------|------|------|")
    for ind, spec in bt["indicators"].items():
        br = spec["by_regime"]
        def fmt(cell):
            if cell.get("hit_rate") is None:
                return f"样本{cell.get('n',0)}"
            return f"{cell['hit_rate']:.0%}/{cell['avg_alpha']:+.1f}/{cell['n']}"
        lines.append(
            f"| {spec['label']} | {spec['direction']} | "
            f"{fmt(br.get('BULL',{}))} | {fmt(br.get('NEUTRAL',{}))} | "
            f"{fmt(br.get('BEAR',{}))} | {fmt(br.get('ALL',{}))} |"
        )
    lines.append("")
    lines.append("*命中：bullish 指标=跑赢基准；overheat=跑输基准(过滤正确)。α=个股减沪深300的百分点。*")
    lines.append("")

    lines.append("## 二、分环境「做多该信谁」权重（仅 bullish 指标）")
    lines.append("")
    for rg in ("BULL", "NEUTRAL", "BEAR"):
        rows = weights.get(rg, [])
        lines.append(f"### {rg} 环境")
        lines.append("")
        if not rows:
            lines.append("- 样本不足或全环境 α 非正，暂无权重。")
            continue
        for r in rows:
            lines.append(f"- {r['label']}：权重 **{r['weight']:.0%}**（命中{r['hit_rate']:.0%}，α{r['avg_alpha']:+.1f}pp，n 大）")
    lines.append("")
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")

    print(f"回测完成 → {OUT_JSON}")
    print(f"报告 → {OUT_MD}")
    # 控制台速览
    for ind, spec in bt["indicators"].items():
        br = spec["by_regime"]
        a = br.get("ALL", {})
        print(f"  {spec['label']:<18} ALL 命中{a.get('hit_rate')} α{a.get('avg_alpha')} n={a.get('n')}")


if __name__ == "__main__":
    main()
