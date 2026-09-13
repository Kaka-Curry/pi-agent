#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
factor_lab.py — §165 多因子截面实证实验室（真·全A 5733只 / 1118交易日）
========================================================================
缘起（可溯源）：
  deepseek-harness(qwen3:14b) 系统诊断指出「动量因子失效(ICIR负)，建议引入估值因子(PE/PB)
  或行业景气度因子替代部分动量」。按 §21 数据铁律，模型建议只是"待验证假设"，
  必须在真实全A数据上检验才能采纳。本脚本即该检验。

前置修复（否则一切结论无效，详见 §24）：
  - panel_long/ret_matrix 曾是旧sina残留(仅264只老经济股、无pe/pb) → 已用 tushare byday 重建为 5733只。
  - ret_matrix 含 +2004.0 等极值(北交所新股首日) → 统一走 data_hygiene 清洗。
  - 回测曾有前视偏差(选股日收益计入持仓) → 本脚本持仓一律 T+1 起算。

检验内容：
  1. 截面 RankIC：每月末用因子值排序 vs 未来1个月收益排序，算 Spearman IC。
     报告 IC均值 / ICIR / t值 / 胜率 / 分年，判断因子方向与稳定性。
  2. 十分位多空价差：把因子分10档等权持有到下月末，看 D10-D1 单调性与年化价差。
     这是"可交易"证据（RankIC 只说相关性，价差说赚不赚钱）。

因子池（含诊断建议的估值因子）：
  动量族: mom_20d / mom_60d / mom_120d
  反转族: rev_5d(负5日收益) / rev_20d(负20日收益)
  估值族: ep(=1/PE, 盈利收益率) / bp(=1/PB, 账面市值比)  ← 诊断建议项
  规模族: size(-log总市值, 即小市值为正)
  流动性: turn_20d(20日均换手) / illiq(非流动性)
  波动族: lowvol(-20日已实现波动)

输出：
  data/all_a/factor_lab.json  机器可读结果
  output/recap/factor_lab_{date}.md  人读报告
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from data_hygiene import clean_ret_matrix, hygiene_report, perf_stats

ROOT = Path(__file__).resolve().parent
RET = ROOT / "data" / "all_a" / "ret_matrix.parquet"
PANEL = ROOT / "data" / "all_a" / "panel_long.parquet"
OUT_JSON = ROOT / "data" / "all_a" / "factor_lab.json"
OUT_MD_DIR = ROOT / "output" / "recap"

MIN_STOCKS = 300      # 单期最少可用股票数，低于则跳过该期
N_DECILES = 10


# ------------------------------------------------------------------ 数据装载
def month_end_dates(ret: pd.DataFrame) -> list[str]:
    """每个自然月的最后一个交易日（index 为 YYYYMMDD 字符串）。"""
    s = pd.Series(ret.index, index=ret.index)
    return [v.iloc[-1] for _, v in s.groupby(s.str[:6])]


def load_returns() -> pd.DataFrame:
    raw = pd.read_parquet(RET).sort_index()
    print("  清洗前:", hygiene_report(raw, "raw"))
    ret = clean_ret_matrix(raw)
    print("  清洗后:", hygiene_report(ret, "cleaned"))
    return ret


def load_fundamentals(dates: list[str]) -> dict[str, pd.DataFrame]:
    """只取月末截面的基本面字段，避免把 586万行全展开。"""
    cols = ["ts_code", "date", "pe", "pb", "total_mv", "circ_mv", "turnover_rate", "amount"]
    df = pd.read_parquet(PANEL, columns=cols)
    df = df[df["date"].isin(set(dates))]
    out = {}
    for c in ["pe", "pb", "total_mv", "circ_mv", "turnover_rate", "amount"]:
        out[c] = df.pivot_table(index="date", columns="ts_code", values=c).sort_index()
    print(f"  月末基本面截面: {len(out['pe'])} 期 x {out['pe'].shape[1]} 股")
    return out


# ------------------------------------------------------------------ 因子构造
def build_factors(ret: pd.DataFrame, fund: dict[str, pd.DataFrame],
                  dates: list[str]) -> dict[str, pd.DataFrame]:
    """
    返回 {因子名: DataFrame(index=月末日, columns=ts_code)}。
    约定：因子值越大 = 预期未来收益越高（方向已统一，便于横向比较）。
    """
    r = ret.fillna(0.0)
    logret = np.log1p(ret)  # 用对数收益算累计动量，缺失自然跳过

    def cum(n):
        return np.expm1(logret.rolling(n, min_periods=max(5, n // 2)).sum())

    mom20, mom60, mom120 = cum(20), cum(60), cum(120)
    rev5 = -cum(5)
    rev20 = -mom20
    vol20 = ret.rolling(20, min_periods=10).std()
    turn = fund["turnover_rate"]

    F: dict[str, pd.DataFrame] = {}

    def take(df, name):
        F[name] = df.reindex(dates)

    take(mom20, "mom_20d")
    take(mom60, "mom_60d")
    take(mom120, "mom_120d")
    take(rev5, "rev_5d")
    take(rev20, "rev_20d")
    take(-vol20, "lowvol_20d")

    # 估值族（诊断建议项）：用倒数避免 PE 负值/极大值的非线性
    pe = fund["pe"].replace([np.inf, -np.inf], np.nan)
    pb = fund["pb"].replace([np.inf, -np.inf], np.nan)
    ep = 1.0 / pe.where(pe > 0)     # 只保留盈利股，亏损股 PE 无经济含义
    bp = 1.0 / pb.where(pb > 0)
    F["ep_1_over_pe"] = ep.reindex(dates)
    F["bp_1_over_pb"] = bp.reindex(dates)

    # 规模：小市值为正（A股历史上小市值效应显著，需实证确认）
    mv = fund["total_mv"].where(fund["total_mv"] > 0)
    F["size_small"] = (-np.log(mv)).reindex(dates)

    # 换手/流动性
    F["turn_20d"] = turn.rolling(20, min_periods=10).mean().reindex(dates) if turn is not None else None
    amt = fund["amount"].where(fund["amount"] > 0)
    F["illiq"] = (-np.log(amt)).reindex(dates)  # 成交额小=非流动性高

    return {k: v for k, v in F.items() if v is not None}


def forward_returns(ret: pd.DataFrame, dates: list[str]) -> pd.DataFrame:
    """
    未来1个月收益（T+1 起算，避免前视）：从月末 d 的下一交易日复利到下一月末。
    index = 月末日 d（信号日），values = 该期持有收益。
    """
    idx = list(ret.index)
    pos = {dt: i for i, dt in enumerate(idx)}
    rows, keys = [], []
    for i, d in enumerate(dates[:-1]):
        nxt = dates[i + 1]
        p = pos.get(d)
        if p is None or p + 1 >= len(idx):
            continue
        seg = ret.loc[idx[p + 1]:nxt]
        if seg.empty:
            continue
        fwd = np.expm1(np.log1p(seg).sum(min_count=1))  # 全期缺失→NaN
        rows.append(fwd)
        keys.append(d)
    return pd.DataFrame(rows, index=keys)


# ------------------------------------------------------------------ 检验
def eval_factor(fac: pd.DataFrame, fwd: pd.DataFrame) -> dict:
    """截面 RankIC + 十分位多空。"""
    common = [d for d in fac.index if d in set(fwd.index)]
    ics, by_year, ls_rets, d1_rets, d10_rets = [], {}, [], [], []
    dec_means = np.zeros(N_DECILES)
    dec_cnt = 0

    for d in common:
        f = fac.loc[d]
        y = fwd.loc[d]
        m = f.notna() & y.notna()
        if m.sum() < MIN_STOCKS:
            continue
        f2, y2 = f[m], y[m]
        ic = f2.rank().corr(y2.rank())  # Spearman
        if pd.isna(ic):
            continue
        ics.append(ic)
        by_year.setdefault(d[:4], []).append(ic)

        # 十分位
        q = pd.qcut(f2.rank(method="first"), N_DECILES, labels=False, duplicates="drop")
        if q.nunique() == N_DECILES:
            grp = y2.groupby(q).mean()
            dec_means += grp.reindex(range(N_DECILES)).values
            dec_cnt += 1
            d1_rets.append(grp.iloc[0])
            d10_rets.append(grp.iloc[-1])
            ls_rets.append(grp.iloc[-1] - grp.iloc[0])

    if len(ics) < 12:
        return {"n_periods": len(ics), "insufficient": True}

    a = np.array(ics)
    icir = a.mean() / a.std() if a.std() > 0 else np.nan
    t = a.mean() / (a.std() / np.sqrt(len(a))) if a.std() > 0 else np.nan

    res = {
        "n_periods": len(ics),
        "rankIC_mean": round(float(a.mean()), 4),
        "rankIC_std": round(float(a.std()), 4),
        "ICIR": round(float(icir), 3),
        "t_stat": round(float(t), 2),
        "win_rate": round(float((a > 0).mean()), 3),
        "by_year": {k: round(float(np.mean(v)), 4) for k, v in sorted(by_year.items())},
    }
    if dec_cnt >= 12:
        dm = dec_means / dec_cnt
        res["decile_mean_fwd_ret"] = [round(float(x), 4) for x in dm]
        # 单调性：因子分档收益与档位序号的秩相关，1.0=完美单调
        res["monotonicity"] = round(float(pd.Series(dm).rank().corr(
            pd.Series(range(N_DECILES)).rank())), 3)
        ls = pd.Series(ls_rets)
        res["longshort"] = perf_stats(ls, periods_per_year=12)
        res["longshort"]["mean_monthly"] = round(float(ls.mean()), 4)
        res["longshort"]["t_stat"] = round(float(ls.mean() / (ls.std() / np.sqrt(len(ls)))), 2) \
            if ls.std() > 0 else None
        res["long_only_D10"] = perf_stats(pd.Series(d10_rets), periods_per_year=12)
        res["long_only_D1"] = perf_stats(pd.Series(d1_rets), periods_per_year=12)
    return res


def main():
    print("=== §165 多因子截面实证（真·全A）===")
    ret = load_returns()
    dates = month_end_dates(ret)
    print(f"  月末期数: {len(dates)}  {dates[0]} -> {dates[-1]}")
    fund = load_fundamentals(dates)
    F = build_factors(ret, fund, dates)
    fwd = forward_returns(ret, dates)
    print(f"  未来1月收益矩阵: {fwd.shape}")

    results = {}
    for name, fac in F.items():
        r = eval_factor(fac, fwd)
        results[name] = r
        if r.get("insufficient"):
            print(f"  {name:16s} 样本不足({r['n_periods']})")
            continue
        ls = r.get("longshort", {})
        print(f"  {name:16s} IC={r['rankIC_mean']:+.4f} ICIR={r['ICIR']:+.3f} "
              f"t={r['t_stat']:+.2f} 胜率={r['win_rate']:.1%} "
              f"单调={r.get('monotonicity','-')} "
              f"多空年化={ls.get('ann_ret','-')}")

    # 排序：按 |t值| 显著性 + 单调性挑出可用因子
    ranked = sorted(
        [(k, v) for k, v in results.items() if not v.get("insufficient")],
        key=lambda kv: abs(kv[1].get("t_stat") or 0), reverse=True)

    payload = {
        "as_of": date.today().isoformat(),
        "universe": f"真·全A {ret.shape[1]}只 / {ret.shape[0]}交易日",
        "n_month_ends": len(dates),
        "hygiene": "data_hygiene: IPO前20日剔除 + |ret|>50%剔除",
        "lookahead_guard": "因子取月末收盘, 持仓 T+1 起算",
        "provenance": "源于 deepseek-harness(qwen3:14b) 诊断建议'引入估值因子替代动量'的数据检验",
        "factors": results,
        "ranked_by_significance": [k for k, _ in ranked],
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    json.dump(payload, open(OUT_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"\n→ 已写 {OUT_JSON}")

    # ---- 人读报告 ----
    OUT_MD_DIR.mkdir(parents=True, exist_ok=True)
    md = OUT_MD_DIR / f"factor_lab_{date.today().isoformat()}.md"
    L = [f"# §165 多因子截面实证（真·全A）— {date.today().isoformat()}", "",
         f"- 宇宙：{payload['universe']}，月末 {len(dates)} 期",
         f"- 清洗：{payload['hygiene']}",
         f"- 防前视：{payload['lookahead_guard']}",
         f"- 来源：{payload['provenance']}", "",
         "## 因子横向对比（按 |t| 显著性降序）", "",
         "| 因子 | RankIC | ICIR | t值 | 胜率 | 单调性 | 多空年化 | 多空t | D10多头年化 |",
         "|---|---|---|---|---|---|---|---|---|"]
    for k, v in ranked:
        ls = v.get("longshort", {})
        lo = v.get("long_only_D10", {})
        L.append(f"| {k} | {v['rankIC_mean']:+.4f} | {v['ICIR']:+.3f} | {v['t_stat']:+.2f} | "
                 f"{v['win_rate']:.1%} | {v.get('monotonicity','-')} | "
                 f"{ls.get('ann_ret','-')} | {ls.get('t_stat','-')} | {lo.get('ann_ret','-')} |")
    L += ["", "> 说明：因子方向已统一为『值越大=预期收益越高』。",
          "> RankIC 反映相关性，多空年化反映可交易性；两者需同向才算可用因子。",
          "> 单调性=分档收益与档位的秩相关，接近 1 表示因子分层干净。"]
    md.write_text("\n".join(L), encoding="utf-8")
    print(f"→ 已写 {md}")


if __name__ == "__main__":
    main()
