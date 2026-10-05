# -*- coding: utf-8 -*-
"""backtest_recommendations.py — 推荐→收益的样本外回测（选股系统的成绩单）。

2026-09-03 建立。为什么需要它：

  系统每天都出 Top10 推荐，但在此之前**没有任何账本记录这些推荐后来涨没涨**。
  我们有的只是「模型 IC +0.021」「主线 beta 年化 +52.8%」这类**因子层面**的统计，
  而用户真正关心的是另一件事：**照着 Top10 买，到底赚不赚钱？**

  这两者不等价。IC 是横截面相关性，可能由少数极端样本贡献；
  「买入后收益」才是账户层面能落袋的东西，且包含入选即高位、次日跳空、流动性
  这些 IC 完全看不见的成本。

口径（两个，主口径是 realistic）：
  - realistic：**T+1 开盘买入 → T+N 收盘卖出**。Top10 是盘后生成的，
    最早只能次日买，这是唯一能真实执行的口径。
  - naive：T 收盘 → T+N 收盘。仅供对照，不用于下结论。

基准：同日**全 A 中位数**（同口径）。没有基准的收益数字没有意义——
大盘涨 3% 的环境里，推荐涨 2% 是**跑输**。

数据：data/all_a/panel_long.parquet（5741 只，20220104~最新）
      历史推荐：output/_archive/dated/signal_demo_top10_{YYYYMMDD}.csv

⚠️ 样本量纪律：截至 2026-09-03 只有 14 个可验证交易日（8/10~8/28），
   统计力有限，结论必须标注样本量与置信区间，不得当成定论。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
ARCHIVE = ROOT / "output" / "_archive" / "dated"
PANEL = ROOT / "data" / "all_a" / "panel_long.parquet"
OUT_JSON = ROOT / "data" / "rec_backtest.json"
OUT_MD = ROOT / "output" / "recap" / "rec_backtest.md"

HORIZONS = [1, 3, 5, 10]  # 持有 N 个交易日


# ---------------------------------------------------------------- 数据装载
def load_price_panel() -> pd.DataFrame:
    """读全 A 面板，返回 (date, ts_code) 索引的 close/open 宽表。"""
    df = pd.read_parquet(PANEL, columns=["ts_code", "date", "open", "close"])
    df["date"] = df["date"].astype(str)
    return df.sort_values(["ts_code", "date"]).reset_index(drop=True)


def load_recommendations() -> pd.DataFrame:
    """读所有归档的 Top10，合并成一张 (trade_date, ts_code, rank) 表。"""
    files = sorted(ARCHIVE.glob("signal_demo_top10_*.csv"))
    if not files:
        return pd.DataFrame()
    frames = []
    for f in files:
        d = pd.read_csv(f, dtype={"ts_code": str})
        # 2026-09-04 修正：归档里的 adjusted_rank / final_rank 是 **0~1 分位数**
        # （越小越好），rank_today_v3 是全池名次（1~168）。三者都不是 1..10，
        # 直接拿去做 (1<=rk<=3) 分组会只落进 2 个样本、另一组落进 0 个，
        # 输出一串 0.00% 而格式完全正常 —— 典型的静默失效。
        # 统一重排成「当日 Top10 内的 1..10 名次」。
        _sort_col, _asc = None, True
        for c in ("rank_today_v3", "adjusted_rank", "final_rank"):
            if c in d.columns and d[c].notna().any():
                _sort_col = c
                break
        if _sort_col:
            d["_rk"] = d[_sort_col].rank(method="first", ascending=_asc).astype(int)
        else:
            d["_rk"] = range(1, len(d) + 1)
        d["trade_date"] = d["trade_date"].astype(str).str.replace("-", "", regex=False)
        keep = ["trade_date", "ts_code", "_rk"]
        if "name" in d.columns:
            keep.append("name")
        if "close" in d.columns:
            keep.append("close")
        frames.append(d[keep])
    out = pd.concat(frames, ignore_index=True)
    return out


# ---------------------------------------------------------------- 收益计算
def forward_returns(panel: pd.DataFrame, codes: pd.DataFrame) -> pd.DataFrame:
    """给每个 (trade_date, ts_code) 算两个口径的前向收益。

    realistic: T+1 开盘买 → T+N 收盘卖
    naive:     T 收盘  买 → T+N 收盘卖
    同时给出同日全 A 的中位数作基准。
    """
    # 每只票的日期序列 → 未来第 N 个交易日的 open/close
    px = panel.set_index(["ts_code", "date"])[["open", "close"]]
    wide_open = px["open"].unstack("date")
    wide_close = px["close"].unstack("date")
    dates = sorted(wide_close.columns)

    # 预先算好「某日买入后第 k 个交易日的收盘价」，用整数位置取，避开停牌对齐陷阱
    pos = {d: i for i, d in enumerate(dates)}

    # 全 A 每日 → 未来 N 日收益（基准），同样用整数位置
    # 先算每只票自己的 fwd_ret，再按买入日取横截面中位数
    fwd_close = {}
    for n in HORIZONS:
        # 未来第 n 个交易日的收盘价（按整数位置移位，处理停牌：停牌票该值会缺失）
        shifted = {}
        for i, d in enumerate(dates):
            j = i + n
            if j < len(dates):
                shifted[d] = wide_close[dates[j]]
        fwd_close[n] = pd.DataFrame(shifted) if shifted else pd.DataFrame()

    recs = []
    for _, r in codes.iterrows():
        code, td = r["ts_code"], r["trade_date"]
        if td not in pos or code not in wide_close.index:
            continue
        i = pos[td]
        row = {"trade_date": td, "ts_code": code,
               "name": r.get("name"), "_rk": r["_rk"]}
        # T 日收盘（naive 口径的买入价）
        buy_close = wide_close.at[code, td] if td in wide_close.columns else np.nan
        # T+1 开盘（realistic 口径的买入价）
        buy_open = np.nan
        if i + 1 < len(dates):
            nd = dates[i + 1]
            buy_open = wide_open.at[code, nd] if nd in wide_open.columns else np.nan
        row["buy_open_t1"] = buy_open
        row["buy_close_t0"] = buy_close
        for n in HORIZONS:
            fc = fwd_close[n]
            sell_close = fc.at[code, td] if (td in fc.columns and code in fc.index) else np.nan
            row[f"sell_c{n}"] = sell_close
            row[f"r_real_{n}"] = (sell_close / buy_open - 1) if (buy_open and buy_open > 0
                                                                 and pd.notna(sell_close)) else np.nan
            row[f"r_naive_{n}"] = (sell_close / buy_close - 1) if (buy_close and buy_close > 0
                                                                   and pd.notna(sell_close)) else np.nan
        recs.append(row)
    return pd.DataFrame(recs)


def load_pool_all() -> pd.DataFrame:
    """读每日全池评分（signal_demo_all_*.csv），用于**池内对照**。

    为什么必须做这一步：Top10 是从一个 168 只的成长股精选池里选出来的。
    如果整个池这段时间都在涨，那么「跑赢全 A」只是**池的 beta**（选对赛道），
    不是**选股 alpha**（在赛道里选对票）。用户要的是后者。
    所以基准必须有两层：全 A（看赛道）+ 池内其余（看选股）。
    """
    files = sorted(ARCHIVE.glob("signal_demo_all_*.csv"))
    if not files:
        return pd.DataFrame()
    frames = []
    for f in files:
        d = pd.read_csv(f, dtype={"ts_code": str})
        d["trade_date"] = d["trade_date"].astype(str).str.replace("-", "", regex=False)
        frames.append(d[["trade_date", "ts_code"]])
    return pd.concat(frames, ignore_index=True).drop_duplicates()


def benchmark_returns(panel: pd.DataFrame, trade_dates: list[str],
                      pool: pd.DataFrame | None = None,
                      top_codes: pd.DataFrame | None = None,
                      stat: str = "median") -> pd.DataFrame:
    """三个基准，同口径：

    bm_real_n     全 A 中位数      —— 检验「选对赛道」
    bm_pool_n     池内全部中位数    —— 检验「池整体表现」
    bm_rest_n     池内除 Top10 外   —— **决定性**：检验「在池里选对票」

    ★ stat 参数（2026-09-14 新增）：默认 "median" = **原行为，未改任何现有输出**。
      背景（铁律 51）：选票侧收益取的是**均值**，而基准取的是**中位数** —— 统计量错配。
      精选池 5 日收益右偏（池内 mean +1.66% vs median +0.44%，差 122bp），
      压低基准 = 系统性抬高 alpha（实测全样本 +204bp → 同口径 +83bp）。
      同口径对照应传 stat="mean"。**是否切换属决策级变更，开关权在 Kaka**，
      故此处只提供入口、不改默认值。
    """
    if stat not in ("median", "mean"):
        raise ValueError(f"stat 只能为 'median' 或 'mean'，收到 {stat!r}")

    wide_open = panel.set_index(["ts_code", "date"])["open"].unstack("date")
    wide_close = panel.set_index(["ts_code", "date"])["close"].unstack("date")
    dates = sorted(wide_close.columns)
    pos = {d: i for i, d in enumerate(dates)}

    def med_for(codes, i: int, n: int) -> float:
        """T+1 开盘买 → T+n 收盘卖，给定代码集合的收益统计量（median/mean 由 stat 定）。"""
        if i + 1 >= len(dates) or i + n >= len(dates):
            return np.nan
        buy = wide_open[dates[i + 1]].reindex(codes)
        sell = wide_close[dates[i + n]].reindex(codes)
        r = (sell / buy - 1).replace([np.inf, -np.inf], np.nan).dropna()
        if len(r) < 5:
            return np.nan
        return float(r.median() if stat == "median" else r.mean())

    pool_by_day: dict[str, list[str]] = {}
    rest_by_day: dict[str, list[str]] = {}
    if pool is not None and not pool.empty:
        for td, g in pool.groupby("trade_date"):
            pool_by_day[td] = list(g["ts_code"].unique())
    if top_codes is not None and not top_codes.empty:
        for td, g in top_codes.groupby("trade_date"):
            ts = set(g["ts_code"])
            base = pool_by_day.get(td, [])
            rest = [c for c in base if c not in ts]
            rest_by_day[td] = rest if len(rest) >= 5 else base

    rows = []
    for td in trade_dates:
        if td not in pos:
            continue
        i = pos[td]
        row = {"trade_date": td}
        for n in HORIZONS:
            row[f"bm_real_{n}"] = med_for(wide_close.index, i, n)
            if td in pool_by_day:
                row[f"bm_pool_{n}"] = med_for(pool_by_day[td], i, n)
            if td in rest_by_day and rest_by_day[td]:
                row[f"bm_rest_{n}"] = med_for(rest_by_day[td], i, n)
        rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- 统计
def summarize(rec: pd.DataFrame, bm: pd.DataFrame) -> dict:
    """按持有期汇总：胜率、均值、中位、超额、是否显著。"""
    df = rec.merge(bm, on="trade_date", how="left")
    out = {}
    for n in HORIZONS:
        col = f"r_real_{n}"
        if col not in df.columns:
            continue
        # 主基准 = 池内除 Top10 外（决定性检验选股 alpha）；
        # 没有池数据时才退回全 A
        bcol = f"bm_rest_{n}" if f"bm_rest_{n}" in df.columns else f"bm_real_{n}"
        # 保留 trade_date：聚类稳健检验要按推荐日聚合
        sub = df[["trade_date", col, bcol]].replace([np.inf, -np.inf], np.nan).dropna()
        if len(sub) < 5:
            out[n] = {"n": len(sub), "note": "样本不足，不下结论"}
            continue
        x = sub[col].values
        excess = (sub[col] - sub[bcol]).values
        if len(excess) > 3 and excess.std(ddof=1) > 0:
            t_naive = excess.mean() / (excess.std(ddof=1) / np.sqrt(len(excess)))
        else:
            t_naive = float("nan")
        # ★ 按推荐日聚类后再检验（这才是可信的显著性）
        #   同一天推荐的 10 只高度相关（同涨同跌，共享同一天的市场状态），
        #   把它们当 N 个独立样本会把 t 值严重高估 —— 横截面相关使有效样本量
        #   远小于名义样本量。
        #   正确做法：先聚合成「日度平均超额」，再对日度值做 t 检验，
        #   自由度 = 天数 − 1，而不是推荐条数 − 1。
        daily = sub.assign(_ex=sub[col] - sub[bcol]).groupby("trade_date")["_ex"] \
                   .mean().dropna().values
        n_days_eff = int(len(daily))
        if n_days_eff > 3 and daily.std(ddof=1) > 0:
            t_cl = daily.mean() / (daily.std(ddof=1) / np.sqrt(n_days_eff))
        else:
            t_cl = float("nan")
        d = {
            "n": int(len(sub)),
            "n_days": n_days_eff,
            "t_excess_naive": float(t_naive),
            "t_excess": float(t_cl),          # ← 报告里用这个
            "daily_excess_std": float(daily.std(ddof=1)) if n_days_eff > 1 else float("nan"),
            "days_positive": int((daily > 0).sum()),
            "bench_kind": "池内其余" if bcol.endswith(f"rest_{n}") else "全A",
            "win_rate": float((x > 0).mean()),
            "mean_ret": float(x.mean()),
            "median_ret": float(np.median(x)),
            "mean_bench": float(sub[bcol].mean()),
            "mean_excess": float(excess.mean()),
            "median_excess": float(np.median(excess)),
            "t_excess": float(t_cl),
            "best": float(x.max()),
            "worst": float(x.min()),
            "pct_lt_m5": float((x < -0.05).mean()),
            "pct_lt_m10": float((x < -0.10).mean()),
        }
        # 全 A 基准也一并保留，用于区分「赛道 beta」与「选股 alpha」
        if f"bm_real_{n}" in df.columns:
            s2 = df[[col, f"bm_real_{n}"]].replace([np.inf, -np.inf], np.nan).dropna()
            if len(s2) >= 5:
                d["mean_excess_vs_alla"] = float((s2[col] - s2[f"bm_real_{n}"]).mean())
        out[n] = d
    return out


def _bcol(df: pd.DataFrame, n: int) -> str:
    """主基准列名：优先池内其余（选股 alpha），退回全 A。"""
    return f"bm_rest_{n}" if f"bm_rest_{n}" in df.columns else f"bm_real_{n}"


def by_rank(rec: pd.DataFrame, bm: pd.DataFrame) -> dict:
    """Top1-3 vs Top4-10：排序到底有没有信息。"""
    df = rec.merge(bm, on="trade_date", how="left")
    res = {}
    for label, lo, hi in [("Top1-3", 1, 3), ("Top4-10", 4, 10)]:
        sub = df[(df["_rk"] >= lo) & (df["_rk"] <= hi)]
        d = {}
        for n in HORIZONS:
            col, bcol = f"r_real_{n}", _bcol(df, n)
            s = sub[[col, bcol]].replace([np.inf, -np.inf], np.nan).dropna()
            if len(s) < 5:
                d[n] = {"n": len(s), "note": "样本不足"}
                continue
            ex = (s[col] - s[bcol]).values
            d[n] = {"n": int(len(s)),
                    "win_rate": float((s[col] > 0).mean()),
                    "mean_excess": float(ex.mean()),
                    "median_excess": float(np.median(ex))}
        res[label] = d
    return res


def by_day(rec: pd.DataFrame, bm: pd.DataFrame, n: int = 5) -> list[dict]:
    """逐日 breakdown：哪天的推荐有效、哪天拖累。"""
    df = rec.merge(bm, on="trade_date", how="left")
    rows = []
    for td, g in df.groupby("trade_date"):
        col, bcol = f"r_real_{n}", _bcol(df, n)
        s = g[[col, bcol]].replace([np.inf, -np.inf], np.nan).dropna()
        if s.empty:
            continue
        ex = (s[col] - s[bcol]).values
        rows.append({"trade_date": td, "n": int(len(s)),
                     "win_rate": float((s[col] > 0).mean()),
                     "mean_ret": float(s[col].mean()),
                     "worst": float(s[col].min()),
                     "mean_excess": float(ex.mean()),
                     "bench": float(s[bcol].mean())})
    return sorted(rows, key=lambda r: r["trade_date"])


# ---------------------------------------------------------------- 报告
def permutation_test(panel: pd.DataFrame, rec: pd.DataFrame,
                     pool: pd.DataFrame, n: int = 5,
                     B: int = 2000, seed: int = 7) -> dict:
    """置换检验：Top10 的超额，能不能被「同日从池里随机抽 10 只」复现？

    为什么需要它：t 检验依赖正态假设，而股票收益厚尾、且同一天推荐的 10 只票
    高度相关（同涨同跌）——样本量看着是 91，独立信息其实只有 10 天。
    置换检验不假设任何分布：反复做「同一天、从池内其余随机抽 10 只」，
    看真实 Top10 落在随机分布的什么位置。

    返回 dict：real / rand_mean / rand_p95 / p_value / n_days / B
    p_value 小 = 随机抽很难做到这么好 = 真选股能力。
    """
    rng = np.random.default_rng(seed)
    wide_open = panel.set_index(["ts_code", "date"])["open"].unstack("date")
    wide_close = panel.set_index(["ts_code", "date"])["close"].unstack("date")
    dates = sorted(wide_close.columns)
    pos = {d: i for i, d in enumerate(dates)}

    # 每日：真实 Top10 均值 + 「池内其余」的可用收益向量
    top_by_day: dict[str, list[str]] = {}
    for td, g in rec.groupby("trade_date"):
        top_by_day[td] = list(g["ts_code"].unique())
    rest_by_day: dict[str, list[str]] = {}
    if pool is not None and not pool.empty:
        for td, g in pool.groupby("trade_date"):
            rest = [c for c in g["ts_code"].unique() if c not in set(top_by_day.get(td, ()))]
            rest_by_day[td] = rest

    day_real: dict[str, float] = {}
    day_pool_ret: dict[str, np.ndarray] = {}
    col = f"r_real_{n}"
    for td, codes in top_by_day.items():
        s = rec[(rec["trade_date"] == td)][col].dropna()
        if len(s) < 5 or td not in pos:
            continue
        i = pos[td]
        if i + 1 >= len(dates) or i + n >= len(dates):
            continue
        day_real[td] = float(s.mean())
        rest = rest_by_day.get(td, [])
        if len(rest) < 15:      # 池太小就没法构造有意义的随机组合
            continue
        buy = wide_open[dates[i + 1]].reindex(rest)
        sell = wide_close[dates[i + n]].reindex(rest)
        r = (sell / buy - 1).replace([np.inf, -np.inf], np.nan).dropna()
        if len(r) < 15:
            continue
        day_pool_ret[td] = r.values

    tds = sorted(set(day_real) & set(day_pool_ret))
    if len(tds) < 3:
        return {"ok": False, "reason": f"可用于置换检验的推荐日只有 {len(tds)} 天，不足以下结论"}

    real_stat = float(np.mean([day_real[td] for td in tds]))
    # B 次置换：每次对每一天随机抽 10 只，取总体均值
    stats = np.empty(B)
    for b in range(B):
        vals = []
        for td in tds:
            v = day_pool_ret[td]
            pick = rng.choice(v, size=10, replace=False)
            vals.append(pick.mean())
        stats[b] = np.mean(vals)
    ge = int((stats >= real_stat).sum())
    return {
        "ok": True, "n_days": len(tds), "B": B, "horizon": n,
        "real_mean": real_stat,
        "rand_mean": float(stats.mean()),
        "rand_p05": float(np.percentile(stats, 5)),
        "rand_p95": float(np.percentile(stats, 95)),
        "p_value": (1 + ge) / (1 + B),
        "excess_vs_rand": real_stat - float(stats.mean()),
    }


def render_md(res: dict, rank: dict, days: list[dict], n_days_total: int,
              verdict: str) -> str:
    L = []
    L.append("# 推荐→收益 样本外回测（选股系统成绩单）\n")
    L.append("> 口径：**T+1 开盘买入 → T+N 收盘卖出**（Top10 盘后生成，最早次日买，唯一可执行口径）\n")
    L.append("> 基准：同日**全 A 中位数**收益（同口径）。超额 = 推荐收益 − 全 A 中位数。\n")
    L.append(f"> 样本：{n_days_total} 个交易日的 Top10 推荐，来自 `output/_archive/dated/`。\n")
    L.append("\n## 一、总览\n")
    L.append("| 持有 | 样本 | 胜率 | 平均收益 | 中位收益 | 基准 | **超额** | t值 | 跌超5% | 跌超10% |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    for n in HORIZONS:
        d = res.get(n, {})
        if "note" in d:
            L.append(f"| T+{n} | {d.get('n', 0)} | — | — | — | — | 样本不足 | — | — | — |")
            continue
        L.append(f"| T+{n} | {d['n']} | {d['win_rate']:.1%} | {d['mean_ret']:+.2%} | "
                 f"{d['median_ret']:+.2%} | {d['mean_bench']:+.2%} | **{d['mean_excess']:+.2%}** | "
                 f"{d['t_excess']:+.2f} | {d['pct_lt_m5']:.1%} | {d['pct_lt_m10']:.1%} |")
    L.append("\n## 二、排序有没有信息（Top1-3 vs Top4-10）\n")
    L.append("| 分组 | 持有 | 样本 | 胜率 | 平均超额 | 中位超额 |")
    L.append("|---|---|---|---|---|---|")
    for label, d in rank.items():
        for n in HORIZONS:
            x = d.get(n, {})
            if "note" in x:
                L.append(f"| {label} | T+{n} | {x.get('n',0)} | — | 样本不足 | — |")
                continue
            L.append(f"| {label} | T+{n} | {x['n']} | {x['win_rate']:.1%} | "
                     f"{x['mean_excess']:+.2%} | {x['median_excess']:+.2%} |")
    L.append("\n## 三、逐日 breakdown（T+5 超额）\n")
    L.append("| 推荐日 | 样本 | 胜率 | 全A基准 | 超额 |")
    L.append("|---|---|---|---|---|")
    for r in days:
        L.append(f"| {r['trade_date']} | {r['n']} | {r['win_rate']:.1%} | "
                 f"{r['bench']:+.2%} | {r['mean_excess']:+.2%} |")
    L.append("\n## 四、结论\n")
    L.append(verdict)
    L.append("\n> ⚠️ 样本量有限（<20 个交易日），统计力弱。此表是**持续累积的成绩单**，\n")
    L.append("> 不是一次性结论。每多一个交易日，可信度上升一档。\n")
    return "\n".join(L)


def main() -> int:
    print("=" * 72)
    print("推荐→收益 样本外回测")
    print("=" * 72)

    codes = load_recommendations()
    if codes.empty:
        print("❌ 没有找到任何 Top10 归档（output/_archive/dated/）")
        return 1
    panel = load_price_panel()
    max_date = panel["date"].max()

    # 只有「推荐日 + 最长持有期」仍在面板覆盖内的才可验证
    print(f"归档推荐：{codes['trade_date'].nunique()} 天 × {len(codes)} 条")
    print(f"行情面板最新日期：{max_date}")
    print(f"最长持有期：T+{max(HORIZONS)} → 可验证至推荐日 "
          f"{_shift_date(panel, max_date, -max(HORIZONS))}")

    rec = forward_returns(panel, codes)
    valid = rec.dropna(subset=[f"r_real_{HORIZONS[0]}"])
    if valid.empty:
        print("❌ 没有任何推荐能算出前向收益（行情面板未覆盖）")
        return 1

    bm = benchmark_returns(panel, sorted(rec["trade_date"].unique()),
                           pool=load_pool_all(), top_codes=codes)
    res = summarize(rec, bm)
    rank = by_rank(rec, bm)
    days = by_day(rec, bm, n=5)
    perm = permutation_test(panel, rec, load_pool_all(), n=5)

    n_days = valid["trade_date"].nunique()
    verdict = _verdict(res, rank, n_days, perm)

    print()
    for n in HORIZONS:
        d = res.get(n, {})
        if "note" in d:
            print(f"  T+{n}: {d['note']}")
            continue
        print(f"  T+{n}: n={d['n']:>3}  胜率 {d['win_rate']:.1%}  "
              f"收益 {d['mean_ret']:+.2%}  基准 {d['mean_bench']:+.2%}  "
              f"超额 {d['mean_excess']:+.2%}  t={d['t_excess']:+.2f}")
    print()

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(
        {"as_of": _today(), "panel_max_date": max_date, "n_rec_days": int(n_days),
         "by_horizon": {str(k): v for k, v in res.items()},
         "by_rank": rank, "by_day": days, "permutation": perm,
         "verdict": verdict},
        ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text(render_md(res, rank, days, n_days, verdict), encoding="utf-8")
    print(f"→ 已写 {OUT_JSON.name}  {OUT_MD.name}")
    return 0


def _shift_date(panel: pd.DataFrame, d: str, k: int) -> str:
    dates = sorted(panel["date"].unique())
    i = dates.index(d) if d in dates else len(dates) - 1
    j = max(0, min(len(dates) - 1, i + k))
    return dates[j]


def _today() -> str:
    from datetime import date
    return date.today().isoformat()


def _verdict(res: dict, rank: dict, n_days: int, perm: dict | None = None) -> str:
    d5 = res.get(5, {})
    if "note" in d5:
        return f"样本不足（{n_days} 天），暂不下结论。"
    ex, t, wr = d5["mean_excess"], d5["t_excess"], d5["win_rate"]
    lines = []
    if t > 1.0 and ex > 0:
        lines.append(f"**T+5 超额 {ex:+.2%}（t={t:+.2f}，胜率 {wr:.1%}）** —— "
                     "方向为正，但样本量下 t 值不足以确认为真 edge，需继续累积。")
    elif ex > 0:
        lines.append(f"**T+5 超额 {ex:+.2%}（t={t:+.2f}，胜率 {wr:.1%}）** —— "
                     "平均为正但**统计上不可区分于随机**（|t|<1）。"
                     "目前不能说选股系统有正 alpha。")
    else:
        lines.append(f"**T+5 超额 {ex:+.2%}（t={t:+.2f}，胜率 {wr:.1%}）** —— "
                     "**为负**，照 Top10 买入在当前样本里跑输全 A 中位数。")
    # 置换检验优先于 t 检验 —— 它不假设分布，且已按推荐日配对
    if perm and perm.get("ok"):
        p = perm["p_value"]
        if p < 0.05:
            lines.append(f"\n**置换检验（B={perm['B']}，不依赖分布假设）**："
                         f"真实 Top10 均值 {perm['real_mean']:+.2%} vs "
                         f"随机抽 10 只 {perm['rand_mean']:+.2%}，"
                         f"**p={p:.4f}** → 随机抽几乎做不到这么好，**选股能力为真**。")
        elif p < 0.15:
            lines.append(f"\n**置换检验（B={perm['B']}）**：真实 {perm['real_mean']:+.2%} vs "
                         f"随机 {perm['rand_mean']:+.2%}，p={p:.4f} → "
                         "方向为正但**尚未达显著**，继续累积样本。")
        else:
            lines.append(f"\n**置换检验（B={perm['B']}）**：真实 {perm['real_mean']:+.2%} vs "
                         f"随机 {perm['rand_mean']:+.2%}，p={p:.4f} → "
                         "与随机抽签**无法区分**，当前样本不支持存在选股 alpha。")
    t13 = rank.get("Top1-3", {}).get(5, {})
    t410 = rank.get("Top4-10", {}).get(5, {})
    if "mean_excess" in t13 and "mean_excess" in t410:
        gap = t13["mean_excess"] - t410["mean_excess"]
        lines.append(f"\n排序信息：Top1-3 超额 {t13['mean_excess']:+.2%} vs "
                     f"Top4-10 {t410['mean_excess']:+.2%}，差 {gap:+.2%}。"
                     + ("排序**有效**（靠前确实更好）。" if gap > 0.005
                        else "排序在当前样本里**没有区分度**——第 1 名不比第 10 名强。"))
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
