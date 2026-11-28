#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
wb_trend_watch.py —— 持仓「趋势走坏」哨兵（只读，不改任何持仓/主链）

★ 只数不再写进文档：持仓从 data/holdings.json 派生（2026-09-15 起），当前 14 只。

为什么自己算指标而不复用 westock 快照：
  快照是手工填的，隔天就过期；哨兵要每天自动跑，必须能从 K 线自算。
  首次运行会用 9/7 的 westock 快照做一次**交叉校验**，算错了会直接报出来。

=== 判据（写死，不得临时改）===
🔴 A 类 = 走坏，触发即提出（任一命中）
  A1 收盘跌破「出场线」：浮盈>5% → MA10；否则 max(成本×0.90, 技术破位位)
      （技术破位位 = 第一有效支撑 − 0.5×ATR；支撑剔除距现价 <0.5×ATR 的贴身位）
  A2 收盘跌破 MA20 **且** MA20 < MA60（中期均线空头确认）
  A3 单日跌幅 ≤ −7% **且** 成交量 ≥ 1.5×5日均量（放量长阴）
  A4 收盘跌破近 20 日最低收盘
  A5 MACD 死叉（DIF 下穿 DEA）

🟡 W 类 = 警戒，≥2 条同时命中才提醒（单条噪音太大）
  W1 收盘跌破 MA10
  W2 MACD 柱为负 **且** 比前一日更低（空头动能扩大）
  W3 距出场线 < 3%
  W4 RSI6 从 >75 回落（超买退潮）
  W5 连续 2 日收盘走低
  W6 收盘跌破 MA5 且 量能 ≥ 1.2×5日均量（放量破短期均线）

=== A 股执行约束（必须同报）===
  T+1：当日买入不可当日卖出（减仓不受限，减≠买）
  涨跌停：688/300 ±20%，其余 ±10% —— 跌停封死时「止损」不可执行

用法：
  ./.venv/bin/python wb_trend_watch.py              # 自动找最新 K 线文件
  ./.venv/bin/python wb_trend_watch.py --kl <路径>   # 指定 K 线文件
  ./.venv/bin/python wb_trend_watch.py --verify      # 额外跑指标交叉校验
"""
import json, os, sys, glob, math
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(BASE, "output")
STATE = os.path.join(BASE, "data", "wb_trend_watch_state.json")
TOOL_DIR = "/Users/kaka/.workbuddy/projects/Users-kaka-WorkBuddy-2026-08-08-11-29-31"

# code -> (name, 账户, 股数, 成本, 涨跌停幅度)
#
# ★★ 2026-09-15 改 —— 本表曾是「第 4 份持仓副本」（另三份：cloud/trend_watch_cloud.py、
#    wb_fetch_kline.py、wb_holdings_levels.py）。9/7 那版停留 7 只、与真实持仓只重叠 2 只，
#    却天天正常输出「趋势正常」—— 典型的静默失效：**表格自己不会报错，只会安静地算错票**。
#    现改为从权威源 data/holdings.json 派生；缺源 / 空表 / 重复代码一律显式失败。
def _derive_pos():
    _hp = os.path.join(BASE, "data", "holdings.json")
    if not os.path.exists(_hp):
        sys.exit(f"❌ 权威持仓源不存在：{_hp}（拒绝退化成空池静默跑完）")
    with open(_hp, encoding="utf-8") as f:
        _rows = json.load(f)
    if not isinstance(_rows, list) or not _rows:
        sys.exit(f"❌ {_hp} 为空或非 list")
    _codes = [r["ts_code"] for r in _rows]
    _dup = sorted({c for c in _codes if _codes.count(c) > 1})
    if _dup:
        sys.exit(f"❌ data/holdings.json 存在重复代码：{_dup}")
    _out = {}
    for _r in _rows:
        _num, _mkt = _r["ts_code"].split(".")
        _key = ("sh" if _mkt == "SH" else "sz") + _num
        # 涨跌停幅度：科创 688/689、创业 300/301/302 → ±20%；北交 4xx/8xx/920 → ±30%；其余 ±10%
        if _num.startswith(("688", "689")) or _num.startswith(("300", "301", "302")):
            _lim = 0.20
        elif _num.startswith(("4", "8", "920")):
            _lim = 0.30
        else:
            _lim = 0.10
        _out[_key] = (_r["name"],
                      "稳健" if _r.get("account") == "stable" else "进取",
                      int(_r["shares"]), float(_r["cost_price"]), _lim)
    print(f"[holdings] 从权威源派生 {len(_out)} 只：{_hp}")
    return _out


POS = _derive_pos()
ORDER = list(POS.keys())

# 9/7 westock 官方快照，仅用于 --verify 交叉校验。
# ⚠️ 2026-09-14 起 --verify 已失去基准；2026-09-15 换仓后进一步失效：
# 快照对应的 7 只（炬光/长飞/优迅/生益电子/协创/迈瑞/帝尔）在新持仓里只余长飞、优迅两只，
# 且成本口径已变。保留原快照仅作历史留痕；verify 段用 SNAP.get + continue，不会报错，但会全表跳过。
SNAP = {
    "sh601869": dict(ma=dict(MA_5=396.12, MA_10=403.087, MA_20=380.454, MA_30=353.101, MA_60=400.419),
                     macd=dict(DIF=10.927, DEA=8.905, MACD=4.044), rsi=dict(RSI_6=54.902)),
    "sh688167": dict(ma=dict(MA_5=292.772, MA_10=286.644, MA_20=276.317, MA_30=248.45, MA_60=274.263),
                     macd=dict(DIF=14.728, DEA=11.246, MACD=6.965), rsi=dict(RSI_6=76.789)),
    "sh688183": dict(ma=dict(MA_5=124.472, MA_10=121.358, MA_20=115.655, MA_30=110.573, MA_60=116.446),
                     macd=dict(DIF=4.481, DEA=2.694, MACD=3.575), rsi=dict(RSI_6=68.562)),
    "sh688807": dict(ma=dict(MA_5=318.1, MA_10=325.609, MA_20=310.26, MA_30=284.909, MA_60=318.511),
                     macd=dict(DIF=10.256, DEA=8.672, MACD=3.169), rsi=dict(RSI_6=62.65)),
    "sz300760": dict(ma=dict(MA_5=168.756, MA_10=165.863, MA_20=159.584, MA_30=157.993, MA_60=150.415),
                     macd=dict(DIF=4.788, DEA=3.887, MACD=1.801), rsi=dict(RSI_6=73.457)),
    "sz300776": dict(ma=dict(MA_5=109.422, MA_10=111.128, MA_20=115.221, MA_30=112.751, MA_60=134.98),
                     macd=dict(DIF=-3.8, DEA=-4.161, MACD=0.721), rsi=dict(RSI_6=53.541)),
    "sz300857": dict(ma=dict(MA_5=261.87, MA_10=256.038, MA_20=254.848, MA_30=245.735, MA_60=261.862),
                     macd=dict(DIF=3.952, DEA=1.86, MACD=4.183), rsi=dict(RSI_6=65.005)),
}


# ---------- 指标（序列约定：nodes[0] 为最新一日，均为前复权）----------
def ema(xs, n):
    """xs 为正序（旧→新），返回正序 EMA 列表"""
    k = 2.0 / (n + 1)
    out, prev = [], None
    for x in xs:
        prev = x if prev is None else x * k + prev * (1 - k)
        out.append(prev)
    return out


def calc_ma(closes_desc, n):
    """closes_desc 为倒序（新→旧）"""
    return sum(closes_desc[:n]) / n if len(closes_desc) >= n else None


def calc_macd(closes_asc, f=12, s=26, sig=9):
    ef, es = ema(closes_asc, f), ema(closes_asc, s)
    dif = [a - b for a, b in zip(ef, es)]
    dea = ema(dif, sig)
    # 国内口径：柱 = 2 × (DIF − DEA)
    bar = [2 * (a - b) for a, b in zip(dif, dea)]
    return dif, dea, bar


def calc_rsi(closes_asc, n=6):
    """Wilder 平滑"""
    if len(closes_asc) < n + 1:
        return None
    gains, losses = [], []
    for i in range(1, len(closes_asc)):
        d = closes_asc[i] - closes_asc[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    ag = sum(gains[:n]) / n
    al = sum(losses[:n]) / n
    for i in range(n, len(gains)):
        ag = (ag * (n - 1) + gains[i]) / n
        al = (al * (n - 1) + losses[i]) / n
    if al == 0:
        return 100.0
    rs = ag / al
    return 100 - 100 / (1 + rs)


def calc_atr(nodes, n=14):
    trs = []
    for i in range(min(n, len(nodes) - 1)):
        h, l, pc = nodes[i]["high"], nodes[i]["low"], nodes[i + 1]["last"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return sum(trs) / len(trs) if trs else 0.0


def dedup(sorted_xs, tol=0.012):
    out = []
    for x in sorted_xs:
        if not out or abs(x - out[-1]) / out[-1] > tol:
            out.append(x)
    return out


def first_support(nodes, C, a):
    """第一有效支撑：低于现价且距现价 ≥0.5×ATR 的最近位"""
    lo20 = min(n["low"] for n in nodes[:20])
    lo60 = min(n["low"] for n in nodes[:60]) if len(nodes) >= 60 else lo20
    cands = [lo20, lo60]
    for n in (5, 10, 20, 30, 60):
        m = calc_ma([x["last"] for x in nodes], n)
        if m:
            cands.append(m)
    band = 0.5 * a
    sup = dedup(sorted([c for c in cands if c and c > 0 and c < C - band], reverse=True), 0.012)
    return sup[0] if sup else None


# ---------- 加载 ----------
def find_latest_kline():
    # 2026-09-14：优先用 wb_fetch_kl.py 生成的 output/kl/wb_kl_*.json。
    # 原因：原实现只找 westock MCP 的 tool-results 缓存，那份缓存只在手动调 MCP 时
    # 生成，**持仓一变就与 POS 脱节**（9/14 换仓后实测「❌ K 线缺少 11 只」而退出，
    # 自动化 14:40 的哨兵会直接失败）。wb_kl 由 POS 现拉，永远同步。
    local = glob.glob(os.path.join(BASE, "output", "kl", "wb_kl_*.json"))
    if local:
        return max(local, key=os.path.getmtime)
    pat = os.path.join(TOOL_DIR, "**", "tool-results", "mcp-westock-mcp-data_kline-*.txt")
    fs = glob.glob(pat, recursive=True)
    if not fs:
        return None
    return max(fs, key=os.path.getmtime)


def load_nodes(kl):
    raw = json.load(open(kl, encoding="utf-8"))
    arr = raw["data"]["data"] if "data" in raw and isinstance(raw["data"], dict) else raw["data"]
    out = {}
    for x in arr:
        nodes = x["data"]["nodes"]
        # 统一为倒序（新→旧）
        if nodes and nodes[0].get("date", "") < nodes[-1].get("date", ""):
            nodes = list(reversed(nodes))
        out[x["symbol"]] = nodes
    return out


# ---------- 主流程 ----------
def main():
    args = sys.argv[1:]
    kl = None
    if "--kl" in args:
        kl = args[args.index("--kl") + 1]
    if kl is None:
        kl = find_latest_kline()
    if not kl or not os.path.exists(kl):
        print(f"❌ 未找到 K 线数据文件。请先用 westock 拉取 {len(ORDER)} 只票的日 K"
              "（前复权，≥90 条），再用 --kl 指定，或确认 tool-results 目录下有 data_kline 结果。")
        sys.exit(2)

    N = load_nodes(kl)
    missing = [c for c in ORDER if c not in N]
    if missing:
        print(f"❌ K 线缺少：{missing}")
        sys.exit(2)

    today = N[ORDER[0]][0].get("date", "")
    # ★ 数据新鲜度：拿不到新 K 线时脚本会照常用旧数据算，输出「一切正常」——
    #   这是最危险的静默失效。超过 5 天（覆盖周末/假期）必须显式告警。
    try:
        lag = (datetime.now() - datetime.strptime(today, "%Y-%m-%d")).days
    except Exception:
        lag = -1
    stale = lag > 5
    verify = "--verify" in args

    prev_state = {}
    if os.path.exists(STATE):
        try:
            prev_state = json.load(open(STATE, encoding="utf-8"))
        except Exception:
            prev_state = {}

    L = []
    def P(s=""):
        L.append(s)

    red, amber, rows = [], [], []

    for code in ORDER:
        name, acc, sh, cost, lim = POS[code]
        nodes = N[code]
        C = nodes[0]["last"]
        prevC = nodes[1]["last"]
        chg = C / prevC - 1
        vol0 = nodes[0].get("volume", 0) or 0
        vols = [n.get("volume", 0) or 0 for n in nodes[:5]]
        v5 = sum(vols) / len(vols) if vols and all(vols) else None

        closes_desc = [n["last"] for n in nodes]
        closes_asc = list(reversed(closes_desc))
        ma = {n: calc_ma(closes_desc, n) for n in (5, 10, 20, 30, 60)}
        dif, dea, bar = calc_macd(closes_asc)
        # bar/dif/dea 为正序，取末尾 = 最新
        dif0, dif1 = dif[-1], dif[-2]
        dea0, dea1 = dea[-1], dea[-2]
        bar0, bar1 = bar[-1], bar[-2]
        rsi6 = calc_rsi(closes_asc, 6)
        rsi6_prev = calc_rsi(closes_asc[:-1], 6)
        a = calc_atr(nodes, 14)

        pnl = (C - cost) / cost
        # 出场线
        if pnl > 0.05:
            exit_line, exit_basis = ma[10], "MA10(移动止盈)"
        else:
            fs_ = first_support(nodes, C, a)
            tech = (fs_ - 0.5 * a) if fs_ else C * 0.90
            hard = cost * 0.90
            cand = max(hard, tech)
            if cand >= C:
                cand = min(hard, tech) if min(hard, tech) < C else C * 0.95
            exit_line, exit_basis = cand, "max(成本−10%, 技术破位)"
        dist_exit = (C - exit_line) / C

        lo20c = min(n["last"] for n in nodes[:20])

        hits_a, hits_w = [], []
        if C < exit_line:
            hits_a.append(f"A1 跌破出场线 {exit_line:.2f}（{exit_basis}）")
        if ma[20] and ma[60] and C < ma[20] and ma[20] < ma[60]:
            hits_a.append(f"A2 破 MA20 {ma[20]:.2f} 且 MA20<MA60 {ma[60]:.2f}（中期空头）")
        if chg <= -0.07 and v5 and vol0 >= 1.5 * v5:
            hits_a.append(f"A3 放量长阴 {chg*100:.1f}%（量 {vol0/v5:.1f}×5日均）")
        if C < lo20c:
            hits_a.append(f"A4 跌破近20日最低收盘 {lo20c:.2f}")
        if dif1 >= dea1 and dif0 < dea0:
            hits_a.append(f"A5 MACD 死叉（DIF {dif0:.3f} 下穿 DEA {dea0:.3f}）")

        if ma[10] and C < ma[10]:
            hits_w.append(f"W1 破 MA10 {ma[10]:.2f}")
        if bar0 < 0 and bar0 < bar1:
            hits_w.append(f"W2 MACD 柱为负且扩大（{bar0:.3f}）")
        if dist_exit < 0.03:
            hits_w.append(f"W3 距出场线仅 {dist_exit*100:.1f}%")
        if rsi6_prev and rsi6_prev > 75 and rsi6 and rsi6 < rsi6_prev:
            hits_w.append(f"W4 RSI6 超买退潮（{rsi6_prev:.1f}→{rsi6:.1f}）")
        if C < prevC < nodes[2]["last"]:
            hits_w.append("W5 连续 2 日收盘走低")
        if ma[5] and C < ma[5] and v5 and vol0 >= 1.2 * v5:
            hits_w.append(f"W6 放量破 MA5 {ma[5]:.2f}（量 {vol0/v5:.1f}×）")

        if hits_a:
            # ★ 区分「新增」与「持续」：持续性的 🔴 每天重报会让人麻木，
            #   真出事那天反而看不见 → 只有新增才置顶打扰。
            _new = code not in prev_state.get("red", [])
            level = "🔴 新增走坏" if _new else "🔴 持续(已知)"
            mark = "RED_NEW" if _new else "RED_KEEP"
            red.append((code, name, hits_a, _new))
        elif len(hits_w) >= 2:
            level, mark = "🟡 警戒", "AMBER"
            amber.append((code, name, hits_w))
        else:
            level, mark = "🟢 正常", "GREEN"

        rows.append(dict(code=code, name=name, acc=acc, C=C, chg=chg, pnl=pnl, cost=cost,
                         ma5=ma[5], ma10=ma[10], ma20=ma[20], ma60=ma[60],
                         dif=dif0, dea=dea0, bar=bar0, rsi6=rsi6, atr=a,
                         exit_line=exit_line, exit_basis=exit_basis, dist_exit=dist_exit,
                         level=level, mark=mark, hits_a=hits_a, hits_w=hits_w,
                         mv=sh * C))

    # 交叉校验
    if verify:
        P("## 指标自算 vs westock 快照（9/7）")
        P()
        P("| 票 | MA5 自算/快照 | MA20 自算/快照 | MACD柱 自算/快照 | RSI6 自算/快照 | 偏差 |")
        P("|---|---|---|---|---|---|")
        maxdev = 0.0
        for r in rows:
            s = SNAP.get(r["code"])
            if not s:
                continue
            d1 = abs(r["ma5"] - s["ma"]["MA_5"]) / s["ma"]["MA_5"]
            d2 = abs(r["ma20"] - s["ma"]["MA_20"]) / s["ma"]["MA_20"]
            d3 = abs(r["bar"] - s["macd"]["MACD"]) / max(abs(s["macd"]["MACD"]), 1e-6)
            d4 = abs(r["rsi6"] - s["rsi"]["RSI_6"]) / s["rsi"]["RSI_6"]
            md = max(d1, d2, d3, d4)
            maxdev = max(maxdev, md)
            P(f"| {r['name']} | {r['ma5']:.2f} / {s['ma']['MA_5']:.2f} | "
              f"{r['ma20']:.2f} / {s['ma']['MA_20']:.2f} | {r['bar']:.3f} / {s['macd']['MACD']:.3f} | "
              f"{r['rsi6']:.1f} / {s['rsi']['RSI_6']:.1f} | {md*100:.2f}% |")
        P()
        P(f"最大相对偏差 **{maxdev*100:.2f}%** → "
          f"{'✅ 自算指标可信' if maxdev < 0.02 else '⚠️ 偏差偏大，判据可能失真，需人工核对'}")
        P()

    # 输出
    P(f"# 持仓趋势哨兵 {today}")
    P()
    if stale:
        P(f"> ⚠️ **数据可能过期**：最新 K 线日期 {today}，距今 {lag} 天（>5 天）。"
          f"本报告结论不可信，请先确认行情拉取是否失败，不要把「无警报」当成安全。")
        P()
    newred = [c for c, _, _, n in red if n]
    keepred = [c for c, _, _, n in red if not n]

    if newred:
        P(f"## 🔴 新增走坏（{len(newred)} 只）—— 需立即决策")
        P()
        for code, name, hs, _n in red:
            if not _n:
                continue
            r = next(x for x in rows if x["code"] == code)
            P(f"**{name} {code}**（{r['acc']}，现价 {r['C']:.2f}，{r['pnl']*100:+.2f}%）")
            for h in hs:
                P(f"- {h}")
            P(f"- 出场线 **{r['exit_line']:.2f}**（{r['exit_basis']}），现价距其 {r['dist_exit']*100:+.1f}%")
            P()
    else:
        P("## ✅ 无新增走坏")
        P()

    if keepred:
        P(f"## 🔴 持续走坏（{len(keepred)} 只，已知状态，不重复打扰）")
        P()
        for code, name, hs, _n in red:
            if _n:
                continue
            r = next(x for x in rows if x["code"] == code)
            P(f"- **{name} {code}**：{'; '.join(hs)}；出场线 {r['exit_line']:.2f}，"
              f"距 {r['dist_exit']*100:+.1f}%")
        P()
        P("> 这些票上次已在 🔴 名单里。**若其判据发生变化（如新增 A1 跌破出场线）会重新置顶。**")
        P()

    if amber:
        P(f"## 🟡 警戒（{len(amber)} 只，≥2 条警戒指标）")
        P()
        for code, name, hs in amber:
            r = next(x for x in rows if x["code"] == code)
            P(f"**{name} {code}**（现价 {r['C']:.2f}，{r['pnl']*100:+.2f}%）")
            for h in hs:
                P(f"- {h}")
            P()
    else:
        P("## 🟡 警戒：无")
        P()

    P("## 全量状态")
    P()
    P("| 票 | 账户 | 现价 | 今日 | 浮盈 | 状态 | MA10 | MA20 | MA60 | MACD柱 | RSI6 | 出场线 | 距出场线 |")
    P("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        P(f"| {r['name']} {r['code']} | {r['acc']} | **{r['C']:.2f}** | "
          f"{'🔴' if r['chg']>0 else '🟢'} {r['chg']*100:+.2f}% | "
          f"{'🔴' if r['pnl']>0 else '🟢'} {r['pnl']*100:+.2f}% | {r['level']} | "
          f"{r['ma10']:.2f} | {r['ma20']:.2f} | {r['ma60']:.2f} | {r['bar']:.3f} | "
          f"{r['rsi6']:.1f} | **{r['exit_line']:.2f}** | {r['dist_exit']*100:.1f}% |")
    P()
    P("> 出场线规则：浮盈 >5% → MA10 移动止盈；否则 max(成本−10%, 技术破位位)。")
    P("> A 股约束：**T+1**（当日买不可当日卖，减仓不受限）；涨跌停 688/300 ±20%、其余 ±10%，"
      "**跌停封死时止损不可执行**。")
    P()

    # 与上次对比（新增警报才值得打扰）
    newamber = [c for c, _, _ in amber if c not in prev_state.get("amber", [])]
    if prev_state:
        P("## 相对上次的变化")
        P()
        P(f"- 上次 🔴：{[c for c in prev_state.get('red', [])] or '无'}")
        P(f"- 本次 🔴：{[c for c, _, _, _ in red] or '无'}")
        if newred:
            P(f"- **新增走坏：{newred}** ← 这是需要第一时间提出的")
        if newamber:
            P(f"- 新增警戒：{newamber}")
        if not newred and not newamber:
            P("- 无新增（状态延续）")
        P()

    os.makedirs(OUT_DIR, exist_ok=True)
    out_md = os.path.join(OUT_DIR, f"wb_trend_watch_{today.replace('-','')}.md")
    open(out_md, "w", encoding="utf-8").write("\n".join(L))

    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump({"date": today, "red": [c for c, _, _, _ in red],
               "amber": [c for c, _, _ in amber],
               "rows": [{k: v for k, v in r.items() if k not in ("hits_a", "hits_w")} for r in rows]},
              open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    # stdout：让自动化 agent 一眼看到
    if stale:
        print(f"  ⚠️ 数据过期：最新 {today}，距今 {lag} 天 —— 结论不可信，本次哨兵失效")
    print(f"[trend-watch {today}] 🔴新增 {len(newred)} / 🔴持续 {len(keepred)} / 🟡 {len(amber)} / 共 7")
    for code, name, hs, _n in red:
        tag = "🔴新增" if _n else "🔴持续"
        print(f"  {tag} {name} {code}: " + "; ".join(hs))
    for code, name, hs in amber:
        print(f"  🟡 {name} {code}: " + "; ".join(hs))
    if newred:
        print(f"  ⚠️ 需要第一时间提出：{newred}")
    else:
        print("  （无新增走坏，持续项不重复打扰）")
    print(f"报告：{out_md}")


if __name__ == "__main__":
    main()
