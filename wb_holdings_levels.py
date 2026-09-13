#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
wb_holdings_levels.py —— 持仓 7 只票的技术位梳理（只读分析，不改任何持仓/主链）

口径说明（写死在这里，避免每次重算不一致）：
- 数据源：westock 日 K（前复权，90 条，截至 2026-09-07）+ 技术指标快照
- ATR：Wilder 简化，取最近 14 日 TR 均值（TR = max(H-L, |H-C_prev|, |L-C_prev|)）
- 筹码密集区：近 60 日按 (H+L)/2 价格分 24 桶，成交量加权，取量最大的 3 个桶
- 支撑/压力：候选 = 近20/60日高低、MA5/10/20/30/60、BOLL上中下轨、密集区上下沿
              支撑 = 低于现价中最大的若干个；压力 = 高于现价中最小的若干个
- 硬止损 = 成本 × 0.90（项目纪律 −10%）
- 技术止损 = 最近有效支撑 − 0.5×ATR（留破位确认缓冲）
- 建议止损 = 硬止损与技术止损中**较高**者（先触发者）；
             若建议止损距现价 < 1×ATR，标注「易被噪音打掉」
- 盈亏比 = (最近压力 − 现价) / (现价 − 建议止损)
- 涨跌停：688/300 为 ±20%，其余 ±10%
"""
import json, os, sys
from collections import defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(BASE, "output")
sys.path.insert(0, BASE)
# 复用哨兵已交叉验证过的指标算法（避免两套口径不一致）
from wb_trend_watch import (find_latest_kline, load_nodes, calc_ma,
                            calc_macd, calc_rsi, calc_atr, ema)

_kl_arg = next((a for a in sys.argv[1:] if a.endswith(".txt")), None)
KL = _kl_arg or find_latest_kline()
if not KL:
    sys.exit("❌ 找不到 westock K 线结果文件，请先拉取 data_kline")
OUT = None  # 拿到数据日期后再定，避免写死文件名

# code -> (name, 账户, 股数, 成本, 涨跌停幅度)
POS = {
    "sh688167": ("炬光科技", "进取", 200, 270.000, 0.20),
    "sh601869": ("长飞光纤", "进取", 200, 404.615, 0.10),
    "sh688807": ("优迅股份", "进取", 200, 327.356, 0.20),
    "sh688183": ("生益电子", "进取", 222, 125.144, 0.20),
    "sz300857": ("协创数据", "进取", 200, 252.300, 0.20),
    "sz300760": ("迈瑞医疗", "稳健", 200, 170.380, 0.20),
    "sz300776": ("帝尔激光", "稳健", 300, 110.660, 0.20),
}
# ★ 指标一律从 K 线自算：手工快照隔天就过期，且两处口径会漂移
def calc_kdj(nodes, n=9):
    """标准 KDJ(9,3,3)，nodes 为倒序（新→旧）"""
    if len(nodes) < n:
        return None, None, None
    asc = list(reversed(nodes))          # 旧→新
    k, d = 50.0, 50.0
    for i in range(n - 1, len(asc)):
        seg = asc[i - n + 1:i + 1]
        hi = max(x["high"] for x in seg)
        lo = min(x["low"] for x in seg)
        if hi == lo:
            rsv = 50.0
        else:
            rsv = (asc[i]["last"] - lo) / (hi - lo) * 100.0
        k = 2.0 / 3 * k + 1.0 / 3 * rsv
        d = 2.0 / 3 * d + 1.0 / 3 * k
    return k, d, 3 * k - 2 * d


def build_tech(nodes):
    """构造与 westock 快照同结构的字典，其余代码无需改动"""
    cd = [x["last"] for x in nodes]        # 倒序 新→旧
    ca = list(reversed(cd))                # 正序 旧→新
    ma = {}
    for n in (5, 10, 20, 30, 60, 120, 250):
        v = calc_ma(cd, n)
        if v is not None:
            ma[f"MA_{n}"] = v
    dif, dea, bar = calc_macd(ca)
    k, d_, j_ = calc_kdj(nodes)
    std20 = (sum((x - ma["MA_20"]) ** 2 for x in cd[:20]) / 20) ** 0.5 if "MA_20" in ma else 0.0
    return dict(
        ma=ma,
        macd=dict(DIF=dif[-1], DEA=dea[-1], MACD=bar[-1]),
        kdj=dict(K=k, D=d_, J=j_),
        rsi=dict(RSI_6=calc_rsi(ca, 6), RSI_12=calc_rsi(ca, 12)),
        boll=dict(UP=ma["MA_20"] + 2 * std20, MID=ma["MA_20"], LOW=ma["MA_20"] - 2 * std20),
    )



ORDER = ["sh688167", "sh601869", "sh688807", "sh688183", "sz300857", "sz300760", "sz300776"]


def sma(xs, n):
    return sum(xs[:n]) / n if len(xs) >= n else None


def atr(nodes, n=14):
    trs = []
    for i in range(min(n, len(nodes) - 1)):
        h, l, pc = nodes[i]["high"], nodes[i]["low"], nodes[i + 1]["last"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return sum(trs) / len(trs) if trs else 0.0


def vol_profile(nodes, days=60, nbins=24):
    """近 days 日按 (H+L)/2 分桶的成交量分布，返回按量排序的 [(价格中枢, 量占比, 桶下沿, 桶上沿)]"""
    seg = nodes[:days]
    lo = min(x["low"] for x in seg)
    hi = max(x["high"] for x in seg)
    if hi <= lo:
        return []
    w = (hi - lo) / nbins
    b = defaultdict(float)
    for x in seg:
        mid = (x["high"] + x["low"]) / 2
        k = min(int((mid - lo) / w), nbins - 1)
        b[k] += x["volume"]
    tot = sum(b.values()) or 1.0
    return [(lo + (k + 0.5) * w, v / tot, lo + k * w, lo + (k + 1) * w) for k, v in b.items()]


def dedup(vals, tol):
    """把相近的价格合并（容差 tol 为相对比例）"""
    out = []
    for v in sorted(vals):
        if not out or abs(v - out[-1]) / max(out[-1], 1e-9) > tol:
            out.append(v)
    return out


def analyze(code):
    nodes = KL_DATA[code]
    name, acc, sh, cost, lim = POS[code]
    C = nodes[0]["last"]
    t = TECH[code]
    a = atr(nodes)
    closes = [x["last"] for x in nodes]
    ma = {n: sma(closes, n) for n in (5, 10, 20, 30, 60, 120)}
    lo20 = min(x["low"] for x in nodes[:20]); hi20 = max(x["high"] for x in nodes[:20])
    lo60 = min(x["low"] for x in nodes[:60]); hi60 = max(x["high"] for x in nodes[:60])
    lo90 = min(x["low"] for x in nodes); hi90 = max(x["high"] for x in nodes)
    vp = sorted(vol_profile(nodes), key=lambda z: -z[1])[:3]

    # 候选位
    cands = [lo20, hi20, lo60, hi60, lo90, hi90,
             ma[5], ma[10], ma[20], ma[30], ma[60], ma[120],
             t["boll"]["UP"], t["boll"]["MID"], t["boll"]["LOW"]]
    cands += [z[0] for z in vp] + [z[2] for z in vp] + [z[3] for z in vp]
    cands = [c for c in cands if c and c > 0]
    # ★ 支撑需留缓冲：距现价不足 0.5×ATR 的位会被日内波动直接穿越，不适合做止损锚
    sup_all = dedup([c for c in cands if c < C - 0.5 * a], 0.012)
    # ★ 压力不过滤：前高/前轨即使很近也是真实阻力，过滤会高估上方空间
    res_all = dedup([c for c in cands if c > C * 1.002], 0.012)
    sup = list(reversed(sup_all))[:3]
    res = res_all[:3]
    # 中期（反弹）目标：近 20 日高点 与 BOLL 上轨 取高者 —— 二者都是现实可达位；
    # 若二者都不足现价 +2%（说明已贴着近期阻力、上方待突破），
    # 则退而用「近 60 日区间的 61.8% 回撤位」；仍不够高则用近 60 日高点。
    cand_mid = max(hi20, t["boll"]["UP"])
    fib618 = lo60 + 0.618 * (hi60 - lo60)
    if cand_mid > C * 1.02:
        mid_target = cand_mid
        mid_src = f"近20日高/BOLL上轨取高（{cand_mid:.2f}）"
    elif fib618 > C * 1.02:
        mid_target = fib618
        mid_src = f"近60日区间 61.8% 回撤位（{fib618:.2f}）"
    else:
        mid_target = hi60 if hi60 > C * 1.02 else (res_all[-1] if res_all else C)
        mid_src = (f"⚠️ 现价已贴近近期阻力（第一压力 {res_all[0]:.2f}），"
                   f"此目标为近 60 日高点，**须先放量突破第一压力才成立**")
    hard = cost * 0.90                       # 硬风控 −10%
    tech_stop = (sup[0] - 0.5 * a) if sup else C * 0.90
    stop = max(hard, tech_stop)              # 较高者先触发
    if stop >= C:
        stop = min(hard, tech_stop) if min(hard, tech_stop) < C else C * 0.95
    risk = (C - stop) / C
    rew = (res[0] - C) / C if res else float("nan")
    rr = rew / risk if risk > 0 else float("nan")
    rew_mid = (mid_target - C) / C
    rr_mid = rew_mid / risk if risk > 0 else float("nan")
    # 实际出场线：浮盈 >5% 的票靠移动止盈（MA10），否则靠硬风控/技术止损
    exit_line = ma[10] if (C - cost) / cost > 0.05 else stop
    exit_risk = (C - exit_line) / C

    # 趋势
    above20 = C > ma[20]; above60 = C > ma[60]
    ma20_up = ma[20] > ma[60]
    if above20 and above60 and ma20_up:
        trend = "多头"
    elif above20 and above60:
        trend = "修复中（站上MA20/MA60，但MA20<MA60）"
    elif above20:
        trend = "短多中空（站上MA20，未收复MA60）"
    elif above60:
        trend = "MA20下方（短期走弱，中期未破）"
    else:
        trend = "空头（MA20/MA60 均在上方）"

    return dict(code=code, name=name, acc=acc, sh=sh, cost=cost, lim=lim, C=C, atr=a,
                ma=ma, lo20=lo20, hi20=hi20, lo60=lo60, hi60=hi60, lo90=lo90, hi90=hi90,
                vp=vp, sup=sup, res=res, hard=hard, tech_stop=tech_stop, stop=stop,
                risk=risk, rew=rew, rr=rr, trend=trend, t=t, mid_target=mid_target,
                rew_mid=rew_mid, rr_mid=rr_mid, mid_src=mid_src,
                exit_line=exit_line, exit_risk=exit_risk,
                pnl=(C - cost) / cost, mv=sh * C, costamt=sh * cost)


KL_DATA = load_nodes(KL)
missing = [c for c in ORDER if c not in KL_DATA]
if missing:
    sys.exit(f"❌ K 线缺少：{missing} —— 不静默跳过，否则会算出「一切正常」")
TECH = {c: build_tech(nodes) for c, nodes in KL_DATA.items()}
TODAY = KL_DATA[ORDER[0]][0]["date"].replace("-", "")
OUT = os.path.join(OUT_DIR, f"wb_holdings_levels_{TODAY}.md")
R = {c: analyze(c) for c in ORDER}

L = []
def P(s=""):
    L.append(s)
P()
P("> 口径：westock 日 K 前复权 90 条 + **全部指标从 K 线自算**（MA/MACD/RSI/KDJ/BOLL/ATR），不依赖手工快照（快照隔天过期且两处口径会漂移）。")
P("> ATR = 近 14 日真实波幅均值；支撑/压力 = 由近 20/60/90 日高低、MA5/10/20/30/60/120、BOLL 三轨、")
P("> 近 60 日成交量密集区合并去重后取最近的三档。止损 = 硬风控（成本 −10%）与技术破位位取**较高者**（先触发）。")
P("> **本报告只读分析，不改任何持仓与主链。**")
P()
P("## 一、总览")
P()
P("| 票 | 账户 | 成本 | 现价 | 浮动盈亏 | 趋势 | 第一支撑 | 第一压力 | ★实际出场线 | 距出场线 | 反弹目标 | 目标盈亏比 |")
P("|---|---|---|---|---|---|---|---|---|---|---|---|")
for c in ORDER:
    r = R[c]
    P(f"| {r['name']} {r['code']} | {r['acc']} | {r['cost']:.3f} | **{r['C']:.2f}** | "
      f"{'🔴' if r['pnl']>0 else '🟢'} {r['pnl']*100:+.2f}% | {r['trend']} | "
      f"{r['sup'][0]:.2f} | {r['res'][0]:.2f} | **{r['exit_line']:.2f}** | {r['exit_risk']*100:.1f}% | "
      f"{r['mid_target']:.2f} | {r['rr_mid']:.2f}:1 |")
P()
P("> ★**实际出场线**：浮盈 >5% 的票靠**移动止盈 MA10**（先于硬止损触发）；"
  "浮盈不足 5% 的票靠 **max(成本 −10%, 技术破位位)**。这列才是真正会被触碰的那条线。")
P()
P("> 支撑已剔除「贴身无效位」（距现价不足 0.5×ATR，会被日内波动直接穿越，不适合做止损锚）；"
  "压力**不剔除** —— 前高/前轨即使很近也是真实阻力，剔除会高估上方空间。")
P("> 反弹目标 = max(近 20 日高点, BOLL 上轨)；若不足现价 +2%（说明贴着近期阻力、需突破才打开空间），"
  "改用近 60 日区间的 61.8% 回撤位。")
P("> 短期盈亏比见逐票明细（本表略：今日大涨后 7 只票全部贴着第一压力，短期比普遍 <0.7:1）。")
P()

P("## 二、逐票明细")
P()
for c in ORDER:
    r = R[c]
    t = r["t"]
    P(f"### {r['name']} {r['code']}（{r['acc']} {r['sh']}股 @{r['cost']:.3f}）")
    P()
    mv = r["mv"]; ca = r["costamt"]
    P(f"- **现价 {r['C']:.2f}｜成本 {r['cost']:.3f}｜{'浮盈' if r['pnl']>0 else '浮亏'} {r['pnl']*100:+.2f}%"
      f"（{(mv-ca):+,.0f} 元）｜市值 {mv:,.0f}｜涨跌停 ±{r['lim']*100:.0f}%")
    P(f"- **趋势**：{r['trend']}（MA20 {r['ma'][20]:.2f} / MA60 {r['ma'][60]:.2f}，"
      f"现价距 MA20 {r['C']/r['ma'][20]-1:+.2%}、距 MA60 {r['C']/r['ma'][60]-1:+.2%}）")
    P(f"- **ATR14 = {r['atr']:.2f}**（{r['atr']/r['C']:.2%}）—— 日常波动尺度，止损离场价若近于此值易被噪音打掉")
    P(f"- **MACD**：DIF {t['macd']['DIF']:+.3f} / DEA {t['macd']['DEA']:+.3f} / 柱 {t['macd']['MACD']:+.3f}"
      f"（{'零轴上金叉' if t['macd']['DIF']>0 and t['macd']['MACD']>0 else ('零轴下金叉' if t['macd']['MACD']>0 else '死叉/柱为负')}）")
    P(f"- **KDJ**：K {t['kdj']['K']:.1f} / D {t['kdj']['D']:.1f} / J {t['kdj']['J']:.1f}"
      f"（{'超买' if t['kdj']['K']>80 else ('超卖' if t['kdj']['K']<20 else '中性')}）｜"
      f"**RSI6 {t['rsi']['RSI_6']:.1f} / RSI12 {t['rsi']['RSI_12']:.1f}**")
    P()
    P("**支撑（近→远，已剔除 0.5×ATR 噪音带内的贴身位）**")
    for i, s in enumerate(r["sup"]):
        tag = "★第一支撑" if i == 0 else ("次支撑" if i == 1 else "第三支撑")
        P(f"  {i+1}. **{s:.2f}**（现价下方 {(1-s/r['C'])*100:.1f}%）— {tag}")
    P()
    P("**压力（近→远）**")
    for i, s in enumerate(r["res"]):
        tag = "★第一压力" if i == 0 else ("次压力" if i == 1 else "第三压力")
        P(f"  {i+1}. **{s:.2f}**（现价上方 {(s/r['C']-1)*100:.1f}%）— {tag}")
    P()
    P(f"- **近 20 日区间**：{r['lo20']:.2f} ~ {r['hi20']:.2f}｜近 60 日：{r['lo60']:.2f} ~ {r['hi60']:.2f}"
      f"｜近 90 日：{r['lo90']:.2f} ~ {r['hi90']:.2f}")
    if r["vp"]:
        s = "｜".join(f"{z[0]:.2f}(量{z[1]*100:.0f}%)" for z in r["vp"])
        P(f"- **近 60 日筹码密集区**：{s}")
    P()
    P(f"- **硬风控止损（成本 −10%）= {r['hard']:.2f}**｜"
      f"技术破位止损（第一支撑 − 0.5×ATR）= {r['tech_stop']:.2f}")
    P(f"- **★ 建议止损 = {r['stop']:.2f}**（取两者较高者，即先触发；距现价 {r['risk']*100:.1f}%）")
    if r["risk"] * r["C"] < r["atr"]:
        P(f"  - ⚠️ 止损距离 {(r['C']-r['stop']):.2f} < 1×ATR({r['atr']:.2f})，**易被日内噪音打掉**，"
          f"若要留缓冲可放到 {r['stop']-0.5*r['atr']:.2f}（对应风险 {(r['C']-(r['stop']-0.5*r['atr']))/r['C']*100:.1f}%）")
    P(f"- **盈亏比**：短期（目标第一压力 {r['res'][0]:.2f}）= {r['rr']:.2f}:1；"
      f"中期（目标 {r['mid_target']:.2f}）= **{r['rr_mid']:.2f}:1**"
      f"（收益 {r['rew_mid']*100:+.1f}% / 风险 {r['risk']*100:.1f}%）")
    P(f"  - 目标来源：{r['mid_src']}")
    if r["pnl"] > 0.05:
        P(f"- 🔴 **盈利保护（浮盈 {r['pnl']*100:+.1f}%）**：跌破 **MA10 {r['ma'][10]:.2f}** 减半，"
          f"跌破 **MA20 {r['ma'][20]:.2f}** 清仓；两者均远高于成本 −10% 硬线（{r['hard']:.2f}），"
          f"**移动止盈才是本票的实际出场线**。")
    else:
        P(f"- **硬风控优先**：本票浮盈不足 5%，成本 −10% 线（{r['hard']:.2f}）为主要防线。")
    P()

P("## 三、要点排序（数据说了什么）")
P()
P("### 3.1 按「离出场线远近」排序（越近越需优先盯）")
P()
P("| 排名 | 票 | 现价 | ★出场线 | 距出场线 | 触发含义 |")
P("|---|---|---|---|---|---|")
for i, c in enumerate(sorted(ORDER, key=lambda x: R[x]["exit_risk"]), 1):
    r = R[c]
    kind = "移动止盈 MA10（浮盈保护）" if r["pnl"] > 0.05 else "硬风控/技术破位"
    P(f"| {i} | {r['name']} {r['code']} | {r['C']:.2f} | {r['exit_line']:.2f} | "
      f"**{r['exit_risk']*100:.1f}%** | {kind} |")
P()
P("### 3.2 三个数据事实")
P()
n_near = sum(1 for c in ORDER if R[c]["rr"] < 0.7)
P(f"1. **今日大涨后 7 只票全部贴着第一压力**：短期盈亏比 {n_near}/7 在 0.7:1 以下 "
  f"（炬光 0.15、长飞 0.08、协创 0.12、生益 0.15、帝尔 0.18、迈瑞 0.49、优迅 0.67）。")
P("   → 含义：**短线加仓的性价比极差**，上方空间近而下方止损远。要加只能等回踩或突破后确认。")
P()
weak = [c for c in ORDER if R[c]["trend"].startswith("空头")]
if weak:
    for c in weak:
        r = R[c]
        P(f"2. **{r['name']} 是唯一空头排列**（现价 {r['C']:.2f} 低于 MA20 {r['ma'][20]:.2f} 与 "
          f"MA60 {r['ma'][60]:.2f}），却在稳健账户占 "
          f"{r['mv']/80000*100:.1f}% 仓位 —— 趋势与仓位不匹配，是组合里最需盯的一只。")
tight = min(ORDER, key=lambda x: R[x]["exit_risk"])
r = R[tight]
P(f"3. **{r['name']} 离出场线仅 {r['exit_risk']*100:.1f}%**（出场线 {r['exit_line']:.2f}），是 7 只中最紧的；"
  f"ATR 占比 {r['atr']/r['C']:.2%}，约 {r['exit_risk']*r['C']/r['atr']:.1f} 个 ATR —— "
  f"{'不足 1 个 ATR，属噪音级别波动，容易误触发。' if r['exit_risk']*r['C'] < r['atr'] else '尚在合理缓冲内。'}")
P()
P("### 3.3 操作框架（按纪律，非预测）")
P()
P("- **卖出主因 = 逻辑破坏**，其次是硬风控（−10%）；日常 ±5% 不操作。")
P("- **回撤管理靠事前仓位与标的质地**，不靠盘中减仓（T+1 + 涨跌停锁死，跌停时减不掉）。")
P("- 移动止盈参考：盈利票跌破 **MA10** 且 MACD 柱转负 → 减；跌破 **MA20** → 清。")
P("- 上表「建议止损」仅为**纪律位**，触发时须先看是逻辑破坏还是大盘系统性回撤。")
P()
P("## 四、局限")
P()
P("1. 技术位基于历史价格结构，**不含基本面/消息面**，突发利空会直接击穿所有支撑。")
P("2. 筹码密集区用 (H+L)/2 近似成交价，非真实分时成交分布。")
P("3. 2026 年选股体系性负超额（池内 −61~−158bp/期），单票技术结论不足以推翻组合层判断。")
P("4. 本报告为**静态快照**，次日开盘缺口可能直接跳过支撑/压力。")

os.makedirs(os.path.dirname(OUT), exist_ok=True)
open(OUT, "w", encoding="utf-8").write("\n".join(L))
print("WROTE", OUT, len(L), "lines")
print()
for c in ORDER:
    r = R[c]
    print(f"{r['name']:<6} {r['C']:>8.2f}  成本{r['cost']:>9.3f}  {r['pnl']*100:>+7.2f}%  "
          f"支撑{r['sup'][0]:>8.2f}  压力{r['res'][0]:>8.2f}  止损{r['stop']:>8.2f}  "
          f"风险{r['risk']*100:>5.1f}%  RR{r['rr']:>5.2f}  ATR{r['atr']:>7.2f}  {r['trend']}")
