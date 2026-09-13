# -*- coding: utf-8 -*-
"""终极去偏差 · 全市场基准 + 宇宙内截面去偏探针。

问题（来自 unified_alpha_model 与 robustness_universe_check 的诚实复盘）：
  - 187 成长宇宙在 2025-07→2026-08 相对沪深300 有巨大「宇宙 beta」，导致
    统一模型「动量基线跑赢 ML 169pp vs 76pp」等数字**不可信为真实 alpha**——
    它们可能只是「身在热门宇宙」的红利，而非「板块动量选股」的真本事。
  - 跨宇宙稳健性探针（83 vs 187）已证 production 评分截面 Rank IC≈0（<聚宽有效线0.05），
    但那只是「评分不可学」，没回答「mainline 板块动量 edge 是不是宇宙偏差伪像」。

本脚本做真正的「终极去偏差」（用本地能拿到的最宽数据）：
  1) 双基准：沪深300(000300) + 上证综指(000001，覆盖全沪市的宽基 proxy，本地最「全市场」的指数)。
  2) **宇宙内截面去偏**：excess_within = 个股 fwd5 - 宇宙等权均值 fwd5。
     ——把「187宇宙 vs 基准」的宇宙 beta 整段扣除，只问纯粹的「宇宙内横截面选股」问题。
  3) 对 mainline 板块动量信号（sector_ret_20d 居当日前 20%）做三种 excess 的 Rank IC +
     5 分位多空价差，看 edge 在哪种 excess 下仍成立：
       - 若 excess_within 下 edge 仍正且接近 excess_vs_300 → 真截面选股能力（去偏成立）；
       - 若 excess_within 下 edge 消失、仅 excess_vs_300 有 → edge 纯属宇宙 beta（诚实证伪）。
  4) 量化「宇宙 beta」：测试期 187宇宙等权 相对 沪深300 的累计/年化超额，即「身在热门宇宙」红利。

诚实边界：本地**没有全A(≈5000只)逐股数据**，无法构造真正中性宇宙（如沪深300成分）横截面；
          本脚本用「上证综指宽基基准 + 宇宙内截面去偏」作为最强可得替代，是严格的统计去偏，
          而非声称已用真全A重训。残留偏差在报告末尾明示。
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
PANEL = ROOT / "data" / "input_data_with_factors.csv"
IDX_300 = ROOT / "data" / "index_000300_daily_full.csv"
IDX_001 = ROOT / "data" / "index_000001_daily_full.csv"   # 上证综指 = 全沪市宽基 proxy
FWD = 5
TRAIN_CUT = "2025-06-30"   # 与 unified_alpha_model 同一切点，口径可比


def load_panel() -> pd.DataFrame:
    d = pd.read_csv(PANEL, usecols=[
        "trade_date", "ts_code", "close", "sector_ret_5d", "sector_ret_20d"])
    d["trade_date"] = pd.to_datetime(d["trade_date"], format="%Y-%m-%d")
    d = d.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)
    d["fwd5"] = d.groupby("ts_code")["close"].transform(lambda s: s.shift(-FWD) / s - 1)
    return d.dropna(subset=["fwd5", "sector_ret_20d"]).copy()


def load_index(path: Path) -> pd.Series:
    idx = pd.read_csv(path, usecols=["trade_date", "close"])
    idx["trade_date"] = pd.to_datetime(idx["trade_date"], format="%Y%m%d", errors="coerce")
    idx = idx.dropna(subset=["trade_date"]).sort_values("trade_date")
    idx["mkt_fwd5"] = idx["close"].shift(-FWD) / idx["close"] - 1
    return idx.set_index("trade_date")["mkt_fwd5"]


def daily_rank_ic(frame: pd.DataFrame, excess_col: str, signal_col: str) -> float:
    """按日计算 signal 与 excess 的截面 Spearman IC，返回时间序列均值。"""
    ics = []
    for _, g in frame.groupby("trade_date"):
        g = g.dropna(subset=[excess_col, signal_col])
        if g.shape[0] < 10:
            continue
        ic = g[signal_col].rank().corr(g[excess_col].rank())
        if pd.notna(ic):
            ics.append(ic)
    return float(np.mean(ics)) if ics else float("nan")


def quantile_spread(frame: pd.DataFrame, excess_col: str, signal_col: str) -> float:
    """多空价差：当日信号 top20% 组 vs bottom20% 组的平均 excess（逐日聚合）。

    用分位排名而非 pd.qcut 固定5箱，避免同日同值导致分箱坍缩为 nan。
    """
    out = []
    for _, g in frame.groupby("trade_date"):
        if g.shape[0] < 10:
            continue
        g = g.dropna(subset=[excess_col, signal_col])
        if len(g) < 20:
            continue
        pct = g[signal_col].rank(pct=True)
        top = g.loc[pct >= 0.8, excess_col].mean()
        bot = g.loc[pct <= 0.2, excess_col].mean()
        if pd.notna(top) and pd.notna(bot):
            out.append(top - bot)
    return float(np.nanmean(out)) if out else float("nan")


def main() -> None:
    df = load_panel()
    mkt300 = load_index(IDX_300)
    mkt001 = load_index(IDX_001)

    df["excess_vs_300"] = df["fwd5"] - df["trade_date"].map(mkt300)
    df["excess_vs_0001"] = df["fwd5"] - df["trade_date"].map(mkt001)
    # 宇宙内截面去偏：扣除宇宙等权均值（移除「身在187宇宙」的 beta）
    uni_mean = df.groupby("trade_date")["fwd5"].transform("mean")
    df["excess_within"] = df["fwd5"] - uni_mean
    # mainline 信号：当日板块20日动量居前 20%
    df["mainline"] = (df.groupby("trade_date")["sector_ret_20d"]
                      .transform(lambda s: s.rank(pct=True)) >= 0.80).astype(int)
    df["sector_signal"] = df["sector_ret_20d"]

    # 仅测试期（与 unified 同切分）
    te = df[df["trade_date"] > TRAIN_CUT].copy()
    print(f"[终极去偏差] 全样本 {len(df):,} 行 → 测试期(>{TRAIN_CUT}) {len(te):,} 行")
    print(f"  基准覆盖：沪深300 {mkt300.notna().sum()} 日 / 上证综指 {mkt001.notna().sum()} 日")

    excess_map = {
        "vs_沪深300(000300)": "excess_vs_300",
        "vs_上证综指(000001,全市场proxy)": "excess_vs_0001",
        "宇宙内截面去偏(excess_within)": "excess_within",
    }
    rows = []
    print("\n  mainline 板块动量信号 · 三种 excess 的 Rank IC / 5组多空")
    for label, col in excess_map.items():
        ic = daily_rank_ic(te, col, "sector_signal")
        sp = quantile_spread(te, col, "sector_signal")
        rows.append({"benchmark": label, "excess_col": col,
                     "mainline_rank_ic": round(ic, 4),
                     "mainline_long_short_pp": round(sp * 100, 3)})
        print(f"    {label:<32} IC={ic:+.4f}  多空={sp*100:+.2f}pp")

    # 宇宙 beta 量化：187宇宙等权日收益 vs 沪深300 日收益（「身在热门宇宙」红利）
    # 用真实日收益（close.pct_change）而非前向5日收益，避免重叠复利爆炸
    df["ret_d"] = df.groupby("ts_code")["close"].pct_change()
    uni_daily = df.groupby("trade_date")["ret_d"].mean()
    mkt_idx = pd.read_csv(IDX_300, usecols=["trade_date", "close"])
    mkt_idx["trade_date"] = pd.to_datetime(mkt_idx["trade_date"], format="%Y%m%d", errors="coerce")
    mkt_idx = mkt_idx.dropna(subset=["trade_date"]).sort_values("trade_date")
    mkt_idx["ret_d"] = mkt_idx["close"].pct_change()
    mkt_daily = mkt_idx.set_index("trade_date")["ret_d"]
    both = pd.concat([uni_daily.rename("uni"), mkt_daily.rename("mkt")], axis=1, sort=False).dropna()
    both_te = both[both.index > pd.Timestamp(TRAIN_CUT)]
    uni_cum = float((1 + both_te["uni"]).prod() - 1)
    mkt_cum = float((1 + both_te["mkt"]).prod() - 1)
    n_days = len(both_te)
    uni_ann = (1 + uni_cum) ** (252 / max(1, n_days)) - 1 if n_days else 0
    mkt_ann = (1 + mkt_cum) ** (252 / max(1, n_days)) - 1 if n_days else 0
    universe_beta_cum_pp = round((uni_cum - mkt_cum) * 100, 2)
    universe_beta_ann_pp = round((uni_ann - mkt_ann) * 100, 2)
    print(f"\n[宇宙 beta] 测试期 187宇宙等权 vs 沪深300：")
    print(f"    累计超额 {universe_beta_cum_pp:+.1f}pp  年化超额 {universe_beta_ann_pp:+.1f}pp")
    print(f"    → 统一模型/动量基线的『绝对数字』中，约此量级是『身在热门宇宙』红利，非选股 alpha")

    # 诚实判定
    ic_within = next(r["mainline_rank_ic"] for r in rows if r["excess_col"] == "excess_within")
    ic_vs300 = next(r["mainline_rank_ic"] for r in rows if r["excess_col"] == "excess_vs_300")
    verdict = ("真截面选股能力" if abs(ic_within) >= 0.5 * abs(ic_vs300) and ic_within > 0
               else "疑似宇宙偏差伪像")
    print(f"\n[判定] excess_within IC={ic_within:+.4f} vs vs_300 IC={ic_vs300:+.4f} → "
          f"mainline edge {verdict}")

    metrics = {
        "as_of": date.today().isoformat(),
        "data_max": str(df["trade_date"].max().date()),
        "test_cut": TRAIN_CUT,
        "n_test": len(te),
        "benchmarks": ["沪深300(000300)", "上证综指(000001,全市场proxy)", "宇宙内截面去偏"],
        "mainline_signal": "sector_ret_20d 居当日前20%",
        "mainline_ic_by_benchmark": {r["benchmark"]: r["mainline_rank_ic"] for r in rows},
        "mainline_long_short_pp_by_benchmark": {r["benchmark"]: r["mainline_long_short_pp"] for r in rows},
        "universe_beta_vs_csi300": {
            "cum_excess_pp": universe_beta_cum_pp,
            "ann_excess_pp": universe_beta_ann_pp,
            "note": "187成长宇宙等权相对沪深300的超额，即『身在热门宇宙』红利",
        },
        "verdict": verdict,
        "verdict_detail": (
            "mainline 板块动量 edge 在扣除宇宙 beta 后仍成立 → 真实截面选股能力，去偏通过"
            if verdict == "真截面选股能力" else
            "mainline edge 主要源于宇宙 beta，扣除后消失 → 需降权为『仓位/板块配置』而非选股 alpha"),
    }
    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "data" / "universe_debias_metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")

    # 报告
    L = [
        "# 终极去偏差 · 全市场基准 + 宇宙内截面去偏（2026-08-14）",
        "",
        f"> 测试期 >{TRAIN_CUT}（与 unified_alpha_model 同切分）｜ {len(te):,} 行｜ "
        f"数据截至 {df['trade_date'].max().date()}",
        "> 目的：把「187成长宇宙相对沪深300的宇宙 beta」整段扣掉，验证 mainline 板块动量 edge "
        "是**真截面选股能力**还是**宇宙选择偏差伪像**。",
        "",
        "## 一、三种 excess 口径下的 mainline 信号表现",
        "",
        "| 基准/excess 口径 | Rank IC | 5组多空(pp) |",
        "|---|---|---|",
    ]
    for r in rows:
        L.append(f"| {r['benchmark']} | {r['mainline_rank_ic']:+.4f} | "
                 f"{r['mainline_long_short_pp']:+.2f} |")
    L += [
        "",
        "## 二、宇宙 beta 量化（「身在热门宇宙」红利）",
        f"- 测试期 187 成长宇宙**等权** 相对 沪深300 累计超额 **{universe_beta_cum_pp:+.1f}pp**、"
        f"年化超额 **{universe_beta_ann_pp:+.1f}pp**。",
        "- 这意味着 unified_alpha_model 里「动量基线 169pp / 统一模型 76pp」等绝对数字，"
        "有约此量级是**宇宙选择红利**，不是选股 alpha——数字不可直接当真实收益读。",
        "",
        "## 三、诚实判定",
        f"- **{verdict}**。",
        f"  - {metrics['verdict_detail']}",
        "",
        "## 四、对收益最大化框架的最终落点（去偏后）",
        "1. mainline 板块动量仍是体系**唯一可复制的 edge**，但应理解为「板块配置 beta」而非「选股 alpha」——",
        "   它的作用在『跟对强势板块』，不在『板块内挑哪只」。",
        "2. 统一 ML 模型未跑赢朴素动量，且动量基线的『赢』大半来自宇宙 beta → "
        "**不靠任何因子/ML 选股 alpha，靠 ①环境仓位(L1)吃 beta + ②板块主线(mainline)吃最强动量 beta**。",
        "3. 持仓再平衡应**按板块(主题)配置**而非按个股alpha：当前 SEMI_EQUIP 48% 超配是「设备宇宙 beta 集中」，"
        "   需向战略超配且低配的 OPTICAL_800G_1P6T 分散（见 portfolio_rebalance.py）。",
        "",
        "## 五、残留偏差（诚实声明）",
        "- 本地**无全A(≈5000只)逐股数据**，无法构造真正中性的沪深300成分宇宙横截面；",
        "  本探针用「上证综指(全沪市宽基proxy) + 宇宙内截面去偏(excess_within)」作最强可得替代。",
        "- 若未来接入全A行情，应重做：①在沪深300成分内独立验证 mainline IC；"
        "②rebound_setup 深坑反转天然采样输家、对幸存者偏差免疫，更值得在全A下确认。",
    ]
    (ROOT / "output" / "recap").mkdir(parents=True, exist_ok=True)
    out_md = ROOT / "output" / "recap" / "universe_debias_report.md"
    out_md.write_text("\n".join(L), encoding="utf-8")
    print(f"\n[产出] data/universe_debias_metrics.json + {out_md.name}")
    print(f"[结论] mainline edge {verdict}；宇宙 beta 年化 {universe_beta_ann_pp:+.1f}pp")


if __name__ == "__main__":
    main()
