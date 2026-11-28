#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
尾盘买入法 (ml_tail_buy_1430.py) 信号台账 + 胜率/收益率复盘。

口径 (与生产脚本一致):
  - T 日 14:30 抓快照, 现价 = 买入价; T+1 开盘卖出.
  - 实际收益 = open_{T+1} / buy_price_1430 - 1  (毛).
  - 预测值 = CSV 的「预测次日开盘跳空%」; 净收益 = 预测 - 往返成本.
  - 成本 = 预测跳空% - 净收益% (从 CSV 反推, 观察池 0.15%, 全市场默认 0.30%).

数据源:
  - 信号: output/tail_buy_pool_live_<YYYYMMDD>.csv (全市场) / _watch.csv (观察池)
  - 价格: data/all_a/panel_long.parquet  (open/close, date 为 YYYYMMDD 字符串)

输出:
  - output/tail_buy_ledger.csv      逐条台账 (含次日开盘与实现收益)
  - output/tail_buy_scoreboard.md   胜率/收益率汇总 (供人读)

用法: ./.venv/bin/python tail_buy_ledger.py
"""
import os
import re
import glob
import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
PANEL = os.path.join(ROOT, "data", "all_a", "panel_long.parquet")
OUT = os.path.join(ROOT, "output")

COLS_RENAME = {
    "尾盘信号%": "signal_pct",
    "预测次日开盘跳空%": "pred_gap_pct",
    "净收益%(扣成本)": "pred_net_pct",
    "现价": "buy_price",
    "当日%": "day_chg_pct",
    "日内%": "intraday_pct",
    "距涨停%": "dist_limit_pct",
    "成交额(千元)": "amount_k",
    "量能比": "vol_ratio",
}


def load_panel():
    p = pd.read_parquet(PANEL, columns=["ts_code", "date", "open", "close"])
    p["date"] = p["date"].astype(str)
    return p


def load_signals():
    """扫描所有信号 CSV, 返回逐条 DataFrame (含 source / signal_date / rank)。"""
    rows = []
    pat = os.path.join(OUT, "tail_buy_pool_live_*.csv")
    for fp in sorted(glob.glob(pat)):
        base = os.path.basename(fp)
        m = re.match(r"tail_buy_pool_live_(\d{8})(?:_watch)?\.csv$", base)
        if not m:
            continue  # 跳过 NOGATE_AUDIT 等
        sig_date = m.group(1)
        source = "watch" if base.endswith("_watch.csv") else "market"
        try:
            df = pd.read_csv(fp, encoding="utf-8-sig")
        except Exception as e:
            print(f"  [warn] 读取失败 {base}: {e}")
            continue
        if df.empty:
            continue
        df = df.rename(columns=COLS_RENAME)
        df["source"] = source
        df["signal_date"] = sig_date
        df["rank"] = range(1, len(df) + 1)
        rows.append(df)
    if not rows:
        return pd.DataFrame()
    return pd.concat(rows, ignore_index=True)


def gate_map():
    """沪深300 20日动量 (同 ml_tail_buy_1430.market_regime 口径)。"""
    fp = os.path.join(ROOT, "data", "index_000300_daily_full.csv")
    idx = pd.read_csv(fp)
    idx["date"] = idx["trade_date"].astype("int64")
    idx = idx.sort_values("date")
    idx["m20"] = idx["close"] / idx["close"].shift(20) - 1
    return idx[["date", "m20"]]


def build_ledger(sig, panel):
    if sig.empty:
        return sig

    # 交易日序列 -> 每个信号日的下一交易日
    dates = sorted(panel["date"].unique())
    nxt = {d: dates[i + 1] for i, d in enumerate(dates[:-1])}

    open_map = panel.set_index(["ts_code", "date"])["open"].to_dict()

    # 闸门状态 (放行 = m20>+1%)
    gm = gate_map()
    gm["signal_date"] = gm["date"].astype(str)
    gm = gm[["signal_date", "m20"]]
    sig = sig.merge(gm, on="signal_date", how="left")
    sig["gate_state"] = sig["m20"].apply(
        lambda x: "放行" if pd.notna(x) and x > 0.01 else "防御"
    )

    recs = []
    for _, r in sig.iterrows():
        nxt_date = nxt.get(r["signal_date"])
        nxt_open = open_map.get((r["ts_code"], nxt_date)) if nxt_date else None
        buy = r.get("buy_price")
        rec = dict(r)
        rec["next_date"] = nxt_date
        rec["next_open"] = nxt_open
        if nxt_open is not None and buy and buy > 0:
            gross = nxt_open / buy - 1
            rec["realized_ret"] = gross  # 小数
            # 成本: 从预测跳空 - 预测净 反推 (小数)
            cost = None
            if pd.notna(r.get("pred_gap_pct")) and pd.notna(r.get("pred_net_pct")):
                cost = (r["pred_gap_pct"] - r["pred_net_pct"]) / 100.0
            rec["cost"] = cost
            rec["realized_net"] = gross - cost if cost is not None else None
            rec["win"] = int(gross > 0)
            rec["win_net"] = int(rec["realized_net"] > 0) if rec["realized_net"] is not None else None
            rec["dir_hit"] = int(
                (r.get("pred_gap_pct", 0) > 0) == (gross > 0)
            )
            rec["status"] = "已复盘"
        else:
            rec["realized_ret"] = None
            rec["realized_net"] = None
            rec["cost"] = None
            rec["win"] = None
            rec["win_net"] = None
            rec["dir_hit"] = None
            rec["status"] = "待复盘"
        recs.append(rec)

    led = pd.DataFrame(recs)
    cols = [
        "signal_date", "source", "gate_state", "m20", "rank", "ts_code", "name", "industry",
        "signal_pct", "pred_gap_pct", "pred_net_pct", "buy_price", "day_chg_pct",
        "next_date", "next_open", "realized_ret", "realized_net", "cost",
        "win", "win_net", "dir_hit", "status",
    ]
    cols = [c for c in cols if c in led.columns]
    led = led[cols]
    # 百分比展示列 (另存, 保留原始小数列)
    return led


def summarize(df, label, mask=None):
    d = df if mask is None else df[mask]
    d = d[d["status"] == "已复盘"]
    n = len(d)
    if n == 0:
        return dict(组=label, n=0)
    return dict(
        组=label,
        n=n,
        胜率=f"{d['win'].mean()*100:.1f}%",
        净胜率=f"{d['win_net'].mean()*100:.1f}%",
        方向命中=f"{d['dir_hit'].mean()*100:.1f}%",
        均毛=f"{d['realized_ret'].mean()*100:+.2f}%",
        中位毛=f"{d['realized_ret'].median()*100:+.2f}%",
        均净=f"{d['realized_net'].mean()*100:+.2f}%",
        中位净=f"{d['realized_net'].median()*100:+.2f}%",
        日胜率_等权=f"{d.groupby('signal_date')['realized_ret'].mean().gt(0).mean()*100:.0f}%",
    )


def main():
    print("加载面板...")
    panel = load_panel()
    print(f"  面板日期: {panel['date'].min()} ~ {panel['date'].max()}")
    print("扫描信号 CSV...")
    sig = load_signals()
    print(f"  信号条数: {len(sig)}")
    led = build_ledger(sig, panel)

    led_fp = os.path.join(OUT, "tail_buy_ledger.csv")
    led.to_csv(led_fp, index=False, encoding="utf-8-sig")
    print(f"已存 {led_fp}")

    # ---- 汇总 ----
    lines = []
    lines.append("# 尾盘买入法 14:30 信号 · 胜率/收益率台账\n")
    lines.append(f"数据区间: {led['signal_date'].min()} ~ {led['signal_date'].max()}")
    lines.append(f"生成时间: {pd.Timestamp.now():%Y-%m-%d %H:%M}\n")
    lines.append("口径: T日14:30买入(现价) → T+1开盘卖出(持仓仅一晚); 净收益=毛-往返成本(从CSV反推).\n")

    rows = []
    for src, name in [("market", "全市场榜"), ("watch", "观察池榜")]:
        d = led[led["source"] == src]
        rows.append(summarize(d, f"{name}·全部"))
        rows.append(summarize(d, f"{name}·Top5", d["rank"] <= 5))
        rows.append(summarize(d, f"{name}·Top10", d["rank"] <= 10))
        rows.append(summarize(d, f"{name}·Top20", d["rank"] <= 20))
    summ = pd.DataFrame(rows)
    lines.append("## 分组胜率/收益\n")
    lines.append(summ.to_markdown(index=False))
    lines.append("")
    lines.append(
        "> 注1: 样本期(08-21~09-14)沪深300 20日动量从未 >+1%, 闸门全程「防御」——"
        "「全市场榜」的 40 条均为**旁路闸门(--no-gate)审计榜**(08-21/09-11, 文件 mtime 为周末), "
        "非生产放行输出; 「观察池榜」为防御态下仍出榜的参考信号。均非闸门放行期战绩。\n")
    lines.append("")

    # 逐日
    lines.append("## 逐日明细 (已复盘)\n")
    lines.append("| 信号日 | 榜 | 已复盘/总数 | 均毛% | 均净% | 胜率 | Top10均净% |")
    lines.append("|---|---|---|---|---|---|---|")
    for (sd, src) in sorted(set(zip(led["signal_date"], led["source"]))):
        d = led[(led["signal_date"] == sd) & (led["source"] == src)]
        dd = d[d["status"] == "已复盘"]
        if len(dd) == 0:
            lines.append(f"| {sd} | {'观察池' if src=='watch' else '全市场'} | 0/{len(d)} | - | - | 待复盘 | - |")
            continue
        t10 = dd[dd["rank"] <= 10]
        lines.append(
            f"| {sd} | {'观察池' if src=='watch' else '全市场'} | {len(dd)}/{len(d)} | "
            f"{dd['realized_ret'].mean()*100:+.2f} | {dd['realized_net'].mean()*100:+.2f} | "
            f"{dd['win'].mean()*100:.0f}% | "
            f"{(t10['realized_net'].mean()*100 if len(t10) else float('nan')):+.2f} |"
        )
    lines.append("")

    # 累计: 假设每日等权买 TopN, 隔日开盘卖
    lines.append("## 累计模拟 (每日等权买入 TopN, 次日开盘卖)\n")
    lines.append("| 榜 | TopN | 交易日数 | 累计毛% | 累计净% | 单日胜率 |")
    lines.append("|---|---|---|---|---|---|")
    for src, name in [("market", "全市场"), ("watch", "观察池")]:
        d = led[(led["source"] == src) & (led["status"] == "已复盘")]
        for N in [5, 10, 20]:
            sub = d[d["rank"] <= N]
            if sub.empty:
                continue
            daily = sub.groupby("signal_date")["realized_ret"].mean()
            daily_net = sub.groupby("signal_date")["realized_net"].mean()
            cum = (1 + daily).prod() - 1
            cum_net = (1 + daily_net).prod() - 1
            lines.append(
                f"| {name} | {N} | {len(daily)} | {cum*100:+.2f} | {cum_net*100:+.2f} | "
                f"{daily.gt(0).mean()*100:.0f}% |"
            )
    lines.append("")

    md_fp = os.path.join(OUT, "tail_buy_scoreboard.md")
    with open(md_fp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"已存 {md_fp}")

    print("\n=== 分组胜率/收益 ===")
    print(summ.to_string(index=False))


if __name__ == "__main__":
    main()
