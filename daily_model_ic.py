# -*- coding: utf-8 -*-
"""193 池日线 · 最简方向/涨停模型框架 -> IC / 回测评估.

读取 data/minute_db/pool_daily.sqlite (bars_daily)，在日频面板做：
  1) 简单因子（动量/量能）的 日频横截面 Rank-IC / ICIR
  2) 零成本多空回测（按因子打分，次日前 1 日持有）
  3) 次日涨停预测精度（rank 法 precision/recall）

用途：判断"日线方向/涨停模型"是否值得深入——看 IC 量级，不是成品策略。
局限（显式标注）：零成本、未按 regime 切分、193 主题池非全市场、因子极简。

用法:
  python daily_model_ic.py                 # 用库内全部数据评估
  python daily_model_ic.py --min-history 60
"""
from __future__ import annotations
import argparse, json, sqlite3
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "minute_db" / "pool_daily.sqlite"
PANEL = ROOT / "data" / "all_a" / "panel_long.parquet"
OUT = ROOT / "output" / "daily_model_ic.json"

FEATURES = ["mom5", "mom10", "mom20", "vol_ratio", "amt_chg10", "ret1"]


# ---------- 载入 / 面板 ----------
def _limit_thr(market: str) -> float:
    # 主板/北交所 10%，创业板/科创板 20%，北交所 30%
    if market == "创业板" or market == "科创板":
        return 0.20
    if market == "北交所":
        return 0.30
    return 0.10


def load_panel_pool(min_history: int):
    """193 池：pool_daily.sqlite (bars_daily). 含 vol 列。"""
    con = sqlite3.connect(str(DB))
    df = pd.read_sql_query(
        "SELECT ts_code,trade_date,open,high,low,close,vol,amount FROM bars_daily", con)
    con.close()
    df["trade_date"] = df["trade_date"].astype(str)
    df = df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)

    rows = []
    for code, g in df.groupby("ts_code"):
        g = g.sort_values("trade_date").reset_index(drop=True)
        if len(g) < min_history:
            continue
        g["mom5"] = g["close"].pct_change(5)
        g["mom10"] = g["close"].pct_change(10)
        g["mom20"] = g["close"].pct_change(20)
        g["vol_ma20"] = g["vol"].rolling(20).mean()
        g["vol_ratio"] = g["vol"] / g["vol_ma20"]
        g["amt_chg10"] = g["amount"].pct_change(10)
        g["ret1"] = g["close"].pct_change(1)
        g["fwd_ret1"] = g["close"].shift(-1) / g["close"] - 1
        is20 = code[:1] in ("3", "8", "9") or code.startswith("92")
        thr = 0.195 if is20 else 0.095
        nc = g["close"].shift(-1); nh = g["high"].shift(-1)
        g["limit_up_next"] = (
            (nc >= g["close"] * (1 + thr * 0.98)) &
            (nh >= g["close"] * (1 + thr * 0.98))
        ).astype(int)
        g["ts_code"] = code
        rows.append(g)
    panel = pd.concat(rows, ignore_index=True)
    panel["td"] = pd.to_datetime(panel["trade_date"])
    panel = panel.sort_values(["ts_code", "td"])
    panel["gap"] = panel.groupby("ts_code")["td"].diff().dt.days
    panel = panel[panel["gap"].isna() | (panel["gap"] <= 7)]
    panel = panel.dropna(subset=FEATURES + ["fwd_ret1"]).reset_index(drop=True)
    return panel


def load_panel_fulla(min_history: int):
    """全 A 面板：data/all_a/panel_long.parquet（5752 只, 2022-01-04~2026-09-11, 多 regime）。
    无 vol 列 -> vol 代理 = amount/close（比值量纲约掉）。涨停用 pre_close + market 判定。
    """
    cols = ["ts_code", "date", "open", "high", "low", "close", "pre_close",
            "amount", "turnover_rate", "industry", "market"]
    df = pd.read_parquet(PANEL, columns=cols)
    df["trade_date"] = df["date"].astype(str)
    df = df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)

    rows = []
    for (code, mkt), g in df.groupby(["ts_code", "market"]):
        g = g.sort_values("trade_date").reset_index(drop=True)
        if len(g) < min_history:
            continue
        g["mom5"] = g["close"].pct_change(5)
        g["mom10"] = g["close"].pct_change(10)
        g["mom20"] = g["close"].pct_change(20)
        vol_proxy = (g["amount"] / g["close"].replace(0, np.nan)).fillna(0)
        g["vol_ratio"] = vol_proxy / vol_proxy.rolling(20).mean()
        g["amt_chg10"] = g["amount"].pct_change(10)
        g["ret1"] = g["close"].pct_change(1)
        g["fwd_ret1"] = g["close"].shift(-1) / g["close"] - 1
        thr = _limit_thr(mkt)
        nc = g["close"].shift(-1); nh = g["high"].shift(-1)
        # 次日涨停：以今日收盘为次日 pre_close 基准（忽略除权）
        base = g["close"] * (1 + thr * 0.995)
        g["limit_up_next"] = ((nc >= base) & (nh >= base)).astype(int)
        g["ts_code"] = code
        rows.append(g)
    panel = pd.concat(rows, ignore_index=True)
    panel["td"] = pd.to_datetime(panel["trade_date"])
    panel = panel.sort_values(["ts_code", "td"])
    panel["gap"] = panel.groupby("ts_code")["td"].diff().dt.days
    panel = panel[panel["gap"].isna() | (panel["gap"] <= 7)]
    panel = panel.dropna(subset=FEATURES + ["fwd_ret1", "limit_up_next"]).reset_index(drop=True)
    return panel


def load_panel(min_history: int, source: str = "full_a"):
    if source == "pool":
        return load_panel_pool(min_history)
    return load_panel_fulla(min_history)


# ---------- IC ----------
def _spearman():
    try:
        from scipy.stats import spearmanr
        def f(x, y):
            if len(x) < 5 or x.std() == 0 or y.std() == 0:
                return np.nan
            return spearmanr(x, y).correlation
        return f
    except Exception:
        def f(x, y):
            if len(x) < 5:
                return np.nan
            rx = pd.Series(x).rank(); ry = pd.Series(y).rank()
            return np.corrcoef(rx, ry)[0, 1]
        return f


def rank_ic_table(panel, features, label="fwd_ret1"):
    sic = _spearman()
    out = {}
    for feat in features:
        daily = []
        for _, g in panel.groupby("trade_date"):
            if len(g) < 10:
                continue
            ic = sic(g[feat].values, g[label].values)
            if not np.isnan(ic):
                daily.append(ic)
        daily = np.array(daily)
        if len(daily) == 0:
            out[feat] = dict(ic_mean=np.nan, ic_std=np.nan, icir=np.nan, pct_pos=np.nan, n_days=0)
            continue
        out[feat] = dict(
            ic_mean=float(np.mean(daily)),
            ic_std=float(np.std(daily)),
            icir=float(np.mean(daily) / np.std(daily)) if np.std(daily) > 0 else np.nan,
            pct_pos=float((daily > 0).mean()),
            n_days=int(len(daily)),
        )
    return out


# ---------- 多空回测（零成本）----------
def backtest(panel, score_cols, flip=False):
    # 仅在 IC>0 的因子上做 z-score 合成；全<=0 则用全部因子并 flip（反转）
    pos = [c for c in score_cols if c in FEATURES]
    if not pos:
        pos = FEATURES[:]
    long_ret, short_ret, uni_ret = [], [], []
    for _, g in panel.groupby("trade_date"):
        if len(g) < 20:
            continue
        z = pd.DataFrame({c: g[c] for c in pos}).rank(pct=True).mean(axis=1)
        if flip:
            z = -z  # IC 为负 -> 多头取低因子值（反转方向）
        g = g.assign(_z=z)
        g = g.dropna(subset=["_z", "fwd_ret1"])
        if len(g) < 20:
            continue
        g = g.sort_values("_z")
        k = max(1, int(len(g) * 0.1))
        long_ret.append(g["fwd_ret1"].iloc[-k:].mean())
        short_ret.append(g["fwd_ret1"].iloc[:k].mean())
        uni_ret.append(g["fwd_ret1"].mean())
    long_ret = np.array(long_ret); short_ret = np.array(short_ret); uni_ret = np.array(uni_ret)
    ls = long_ret - short_ret
    return dict(
        n_days=int(len(long_ret)),
        long_mean=float(long_ret.mean()),
        short_mean=float(short_ret.mean()),
        ls_mean=float(ls.mean()),
        hit_rate=float((long_ret > uni_ret).mean()),
        ls_cum=float(np.prod(1 + ls) - 1),
        long_cum=float(np.prod(1 + long_ret) - 1),
    )


# ---------- 涨停预测（rank 法）----------
def limitup_eval(panel):
    score_cols = ["mom5", "mom10", "mom20", "vol_ratio"]
    prec, rec, base = [], [], []
    total_pos = 0
    for _, g in panel.groupby("trade_date"):
        if len(g) < 20:
            continue
        z = pd.DataFrame({c: g[c] for c in score_cols}).rank(pct=True).mean(axis=1)
        g = g.assign(_z=z).dropna(subset=["_z", "limit_up_next"])
        if len(g) < 20:
            continue
        k = max(1, int(len(g) * 0.1))
        top = g.sort_values("_z").iloc[-k:]
        base.append(g["limit_up_next"].mean())
        prec.append(top["limit_up_next"].mean())
        total_pos += int(g["limit_up_next"].sum())
    base = np.array(base); prec = np.array(prec)
    return dict(
        n_days=int(len(prec)),
        base_rate=float(base.mean()),
        precision_top10=float(prec.mean()),
        lift=float(prec.mean() / base.mean()) if base.mean() > 0 else np.nan,
        total_limitup_events=int(total_pos),
    )


# ---------- main ----------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-history", type=int, default=60)
    ap.add_argument("--source", choices=["full_a", "pool"], default="full_a",
                    help="full_a=全A面板(无偏,默认) / pool=193主题池(对照)")
    args = ap.parse_args()

    panel = load_panel(args.min_history, args.source)
    if len(panel) == 0:
        print("[skip] 数据为空或不足 min-history，等后台拉取完成后再跑。")
        return
    print(f"[panel] 数据源={args.source}  样本: {panel['ts_code'].nunique()} 只, "
          f"{len(panel):,} 行, 交易日 {panel['trade_date'].min()}~{panel['trade_date'].max()}")

    ic = rank_ic_table(panel, FEATURES)
    composite = np.mean([v["ic_mean"] for v in ic.values()])
    bt = backtest(panel, [f for f, v in ic.items() if v["ic_mean"] > 0],
                  flip=(composite <= 0))
    lu = limitup_eval(panel)

    print("\n=== 因子 Rank-IC（日频横截面, 跨日均值）===")
    print(f"{'因子':<10}{'IC均值':>9}{'ICIR':>8}{'%正值日':>9}{'天数':>7}")
    for f, v in ic.items():
        print(f"{f:<10}{v['ic_mean']:>9.4f}{v['icir']:>8.3f}{v['pct_pos']:>9.2f}{v['n_days']:>7}")

    print("\n=== 多空回测（零成本, 前1日持有, 前/后10%分位）===")
    print(f"  天数={bt['n_days']}  多头均收益={bt['long_mean']*100:.3f}%  "
          f"空头={bt['short_mean']*100:.3f}%  多空={bt['ls_mean']*100:.3f}%")
    print(f"  多头跑赢全样本比例={bt['hit_rate']*100:.1f}%  "
          f"多空累计={bt['ls_cum']*100:.1f}%  多头累计={bt['long_cum']*100:.1f}%")

    print("\n=== 次日涨停预测（rank 打分, top10% 精度）===")
    print(f"  基数命中率={lu['base_rate']*100:.2f}%  top10%精度={lu['precision_top10']*100:.2f}%  "
          f"提升倍数={lu['lift']:.1f}x  涨停事件数={lu['total_limitup_events']}")

    OUT.write_text(json.dumps(
        {"source": args.source,
         "panel": {"n_stocks": int(panel['ts_code'].nunique()),
                   "n_rows": int(len(panel)),
                   "date_min": panel['trade_date'].min(),
                   "date_max": panel['trade_date'].max()},
         "ic": ic, "backtest": bt, "limitup": lu},
        ensure_ascii=False, indent=2))
    print(f"\n[saved] {OUT}")


if __name__ == "__main__":
    main()
