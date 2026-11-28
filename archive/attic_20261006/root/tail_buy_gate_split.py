#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
尾盘法 · 闸门空仓日 vs 放行日 拆分分析。

问题: 正收益日是否只出现在「闸门空仓日」(沪深300 20日动量 <= +1%)?
      若空仓日反而更优 -> 闸门对观察池可能过严。

口径与 ml_tail_buy_1430.market_regime 一致:
  data/index_000300_daily_full.csv, m20 = close/close.shift(20)-1, date <= signal_date。
  放行 = m20 > +1%; 否则 空仓(防御)。

输入: output/tail_buy_ledger.csv
输出: output/tail_buy_gate_split.md
用法: ./.venv/bin/python tail_buy_gate_split.py
"""
import os
import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "output")
IDX = os.path.join(ROOT, "data", "index_000300_daily_full.csv")
LEDGER = os.path.join(OUT, "tail_buy_ledger.csv")
THR = 0.01


def gate_map():
    idx = pd.read_csv(IDX)
    idx["date"] = idx["trade_date"].astype("int64")
    idx = idx.sort_values("date")
    idx["m20"] = idx["close"] / idx["close"].shift(20) - 1
    idx["m5"] = idx["close"] / idx["close"].shift(5) - 1
    return idx[["date", "m20", "m5"]]


def stats(d, label):
    dd = d[d["status"] == "已复盘"]
    n = len(dd)
    if n == 0:
        return dict(组=label, n=0, 胜率="-", 均毛="-", 均净="-", 中位净="-", 累计净="-", 日胜率="-")
    daily = dd.groupby("signal_date")["realized_net"].mean()
    cum = (1 + daily).prod() - 1
    return dict(
        组=label, n=n,
        胜率=f"{dd['win'].mean()*100:.1f}%",
        均毛=f"{dd['realized_ret'].mean()*100:+.2f}%",
        均净=f"{dd['realized_net'].mean()*100:+.2f}%",
        中位净=f"{dd['realized_net'].median()*100:+.2f}%",
        累计净=f"{cum*100:+.2f}%",
        日胜率=f"{daily.gt(0).mean()*100:.0f}%",
    )


def main():
    led = pd.read_csv(LEDGER, encoding="utf-8-sig")
    if "m20" not in led.columns:
        gm = gate_map()
        led = led.merge(gm, left_on="signal_date", right_on="date", how="left")
    if "gate_state" not in led.columns:
        led["gate_state"] = led["m20"].apply(
            lambda x: "放行(多头)" if pd.notna(x) and x > THR else "空仓(防御)"
        )
    else:
        led["gate_state"] = led["gate_state"].replace({"放行": "放行(多头)", "防御": "空仓(防御)"})

    lines = ["# 尾盘法 · 闸门空仓日 vs 放行日 拆分\n"]
    lines.append("闸门: 沪深300 20日动量 > +1% 放行, 否则空仓(防御)。数据源同生产脚本。\n")

    # 每日闸门状态
    lines.append("## 各信号日闸门状态 + 观察池实测\n")
    lines.append("| 信号日 | 闸门 | 沪深300 20日动量 | 观察池均净% | 观察池胜率 |")
    lines.append("|---|---|---|---|---|")
    w = led[led["source"] == "watch"]
    for sd in sorted(w["signal_date"].unique()):
        d = w[w["signal_date"] == sd]
        dd = d[d["status"] == "已复盘"]
        st = d["gate_state"].iloc[0]
        m20 = d["m20"].iloc[0]
        if len(dd):
            lines.append(
                f"| {sd} | {st} | {m20*100:+.1f}% | {dd['realized_net'].mean()*100:+.2f} | {dd['win'].mean()*100:.0f}% |"
            )
        else:
            lines.append(f"| {sd} | {st} | {m20*100:+.1f}% | - | 待复盘 |")
    lines.append("")

    # 分组统计
    lines.append("## 分组胜率/收益 (观察池)\n")
    rows = [
        stats(w, "观察池·全部"),
        stats(w[w["gate_state"] == "放行(多头)"], "观察池·闸门放行日"),
        stats(w[w["gate_state"] == "空仓(防御)"], "观察池·闸门空仓日"),
    ]
    for N in [5, 10]:
        wn = w[w["rank"] <= N]
        rows.append(stats(wn, f"观察池·Top{N}"))
        rows.append(stats(wn[wn["gate_state"] == "空仓(防御)"], f"观察池·Top{N}·空仓日"))
    lines.append(pd.DataFrame(rows).to_markdown(index=False))
    lines.append("")

    # ---- 结论 ----
    n_pass = (w["gate_state"] == "放行(多头)").sum()
    lines.append("## 结论\n")
    lines.append(
        f"1. **样本内闸门放行日 = {n_pass} 天**：沪深300 20日动量在 08-21~09-14 从未 >+1%"
        f"（区间 {w['m20'].min()*100:+.1f}% ~ {w['m20'].max()*100:+.1f}%），闸门全程「防御」。"
    )
    lines.append(
        "2. 因此「A 全市场榜」按生产规则**从未真正触发过**；观察池虽每日出榜，但整段样本是"
        "**熊市/防御 regime** 的结果，不能外推为策略的常态表现。"
    )
    lines.append(
        "3. 「正收益日全在闸门空仓日」**不是**闸门过严的证据——因为样本里根本没有放行日可对比。"
        "要判闸门松紧，需等出现 m20>+1% 的放行窗口。"
    )
    lines.append(
        "4. 注：`tail_buy_pool_live_20260821.csv` / `..._20260911.csv` 为非生产时段旁路闸门(--no-gate)"
        "补跑的审计榜（文件 mtime 分别为 08-23、09-13 周末），**不代表闸门放行**，勿计入合规战绩。"
    )

    md = os.path.join(OUT, "tail_buy_gate_split.md")
    with open(md, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"已存 {md}\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
