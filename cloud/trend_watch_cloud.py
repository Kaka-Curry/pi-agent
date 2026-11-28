#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
trend_watch_cloud.py —— 持仓哨兵【云端自包含版】

与本地版 wb_trend_watch.py 的判据**逐字一致**（A1–A5 / W1–W6 / 出场线规则），
但数据源改为直连行情接口，不读本地 K 线文件，且**零第三方依赖**
（仅用标准库 urllib / json / math / datetime），因此可跑在任意云环境：
    GitHub Actions / 腾讯云 SCF / 阿里云 FC / 任意 VPS

为什么单独一份而不是改造本地版：
  本地版依赖 westock 落在 /Users/kaka/... 的 tool-results 文件（铁律 34：硬编码路径），
  云上没有。两份判据必须保持一字不差 —— 改判据要同步改两处。

数据源：
  主：腾讯 ifzq.gtimg.cn（前复权，2026-09-08 实测与 tushare OHLC 偏差 0.00000%）
  备：新浪 quotes.sina.cn（不复权，仅主源失败时启用，报告会标注）

★ 三条已踩过的静默失败坑（对应铁律 36/37/38）：
  1. 腾讯 K 线字段顺序是 [date, open, CLOSE, high, low, vol] —— 非常规顺序。
     按常规 OHLC 解析不报错，但收盘价会被当成最高价。已加硬断言。
  2. 科创板 688 的 vol 单位是「股」，其余是「手」，比值精确 100.0000。
     已按代码段归一化，否则 A3 / W6 的量能判据会放大 100 倍。
  3. 云 runner 的 datetime.now() 是 UTC，直接用来判断「数据是否过期」会在
     北京时间上午 8 点前算错一整天 → 已统一使用北京时间。

用法：
  python3 cloud/trend_watch_cloud.py             # 正常跑 + 微信推送（有异动才推）
  python3 cloud/trend_watch_cloud.py --dry-run   # 只打印不推送、不写状态
  PUSH_ALWAYS=1 python3 cloud/trend_watch_cloud.py  # 强制每天推送

环境变量：
  PUSHPLUS_TOKEN  PushPlus token（pushplus.plus 微信扫码免费获取）
                  未设置 → 只打印不推送，**不视为失败**
  PUSH_ALWAYS     设为 1 → 无论有无异动都推送（默认只有异动才推）
  STATE_FILE      状态文件路径（默认 cloud/state/wb_trend_watch_state.json）
"""
import json
import os
import sys
import math
import urllib.request
import urllib.parse
from datetime import datetime, timedelta, timezone

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
BJ = timezone(timedelta(hours=8))          # ★ 云 runner 是 UTC，必须显式转北京时间

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_DEFAULT = os.path.join(HERE, "state", "wb_trend_watch_state.json")

# code -> (name, 账户, 股数, 成本, 涨跌停幅度)
#
# ★★ 2026-09-15 修 —— 本表曾长期是「第三份持仓副本」且**静默失效**：
#    它停留在 2026-09-07 的 7 只（生益电子/协创数据/迈瑞医疗/帝尔激光 早已不持有、
#    炬光科技已清仓），却天天正常输出「7 只票趋势正常」。本地版 `wb_trend_watch.py`
#    与 `wb_fetch_kline.py` 同期都有同款副本，三处各漂各的。
#
#    现在的策略：**优先读仓库里的权威源 data/holdings.json**（本地/CI 检出仓库时可用）；
#    读不到才退回下面的内置快照，并**大声打印警告 + 内置快照日期**。
#    云上没有仓库文件时（如独立 SCF 部署）请用 `--holdings <path>` 显式喂入，
#    或跑部署脚本时把该 JSON 一起打包；**不要靠改这张表硬撑**。
POS_EMBEDDED_ASOF = "2026-09-15"

POS = {
    "sh603259": ("药明康德", "进取", 200, 156.720, 0.10),
    "sh603650": ("彤程新材", "进取", 200, 68.310, 0.10),
    "sh688530": ("欧莱新材", "进取", 447, 62.000, 0.20),
    "sh688362": ("甬矽电子", "进取", 200, 57.805, 0.20),
    "sh688001": ("华兴源创", "进取", 920, 64.434, 0.20),
    "sh600176": ("中国巨石", "进取", 300, 44.087, 0.10),
    "sh688807": ("优迅股份", "进取", 231, 327.356, 0.20),
    "sz002008": ("大族激光", "进取", 200, 98.752, 0.10),
    "sh688700": ("东威科技", "进取", 843, 65.503, 0.20),
    "sh601869": ("长飞光纤", "进取", 100, 369.182, 0.10),
    "sz300620": ("光库科技", "进取", 100, 294.513, 0.20),
    "sz002428": ("云南锗业", "稳健", 200, 87.680, 0.10),
    "sz301312": ("智立方", "稳健", 300, 78.000, 0.20),
    "sz300408": ("三环集团", "稳健", 200, 126.390, 0.20),
}


def _holdings_candidates(explicit: str | None = None) -> list:
    """权威源候选路径（按优先级）。

    ★ 2026-09-15 修（铁律 77 推论）：原实现 `os.path.dirname(HERE) + ".."` **多上跳一级**，
      HERE 已是 `cloud/`，`dirname(HERE)` 就落到仓库根 `adaptive_factor_search/`，再 `..`
      即 `/Users/kaka/stock 0518/` ⇒ 永远探不到 `adaptive_factor_search/data/holdings.json`，
      于是**每次静默退回内置快照**（虽是出声告警，但本地也命不中＝形同虚设）。
    """
    cands = []
    if explicit:
        cands.append(explicit)
    env = os.environ.get("WB_HOLDINGS")
    if env:
        cands.append(env)
    # ① cloud/ → 上一级 data/（仓库内标准布局）
    cands.append(os.path.join(HERE, "..", "data", "holdings.json"))
    # ② 部署时 cloud/ 已被下移一层的情况
    cands.append(os.path.join(HERE, "..", "..", "data", "holdings.json"))
    # ③ 与 cloud/ 同级直接放 data/
    cands.append(os.path.join(HERE, "data", "holdings.json"))
    out, seen = [], set()
    for c in cands:
        c = os.path.normpath(c)
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


def load_pos(holdings_path: str | None = None) -> dict:
    """优先从权威源 data/holdings.json 派生 POS；读不到则退回内置快照并告警。"""
    cand = next((c for c in _holdings_candidates(holdings_path)
                 if os.path.exists(c)), None)
    if cand:
        try:
            with open(cand, encoding="utf-8") as f:
                rows = json.load(f)
            if not isinstance(rows, list) or not rows:
                raise ValueError("holdings.json 为空或非 list")
            out = {}
            for r in rows:
                num, mkt = r["ts_code"].split(".")
                key = ("sh" if mkt == "SH" else "sz") + num
                if num.startswith(("688", "689")) or num.startswith(("300", "301", "302")):
                    lim = 0.20
                elif num.startswith(("4", "8", "920")):
                    lim = 0.30
                else:
                    lim = 0.10
                out[key] = (r["name"], "稳健" if r.get("account") == "stable" else "进取",
                            int(r["shares"]), float(r["cost_price"]), lim)
            if len(out) != len(rows):
                raise ValueError("holdings.json 存在重复代码")
            print(f"[holdings] 从权威源派生 {len(out)} 只：{cand}")
            return out
        except Exception as e:  # noqa: BLE001 —— 但要出声，不能静默退回旧表
            print(f"[SILENT-FAIL] 读权威源失败（{cand}）：{e} → "
                  f"退回内置快照（asof {POS_EMBEDDED_ASOF}），**该快照可能已过期**")
    else:
        tried = " | ".join(_holdings_candidates(holdings_path))
        print(f"[SILENT-FAIL] 未找到权威源（已探：{tried}）→ 退回内置快照"
              f"（asof {POS_EMBEDDED_ASOF}，{len(POS)} 只），**必须核对是否仍为当前持仓**")
    return dict(POS)


def _die(msg: str) -> None:
    """打印并 exit 2。

    ★ 2026-09-15 踩坑：`sys.exit("字符串")` 的退出码**恒为 1**，与未捕获异常同码，
      消费方无法区分「配置错了」和「代码炸了」⇒ 必须 print + 显式码。
    """
    print(f"❌ {msg}")
    sys.exit(2)


def _argv_holdings() -> str | None:
    """支持 `--holdings <path>` / `--holdings=<path>`（云部署无仓库文件时显式喂入）。

    ★ 2026-09-15 补：上面的注释一直承诺有 `--holdings`，但代码里**从未实现**——
      属于「注释宣称的能力不存在」。既已写进注释，就必须真的能跑。
    """
    a = sys.argv
    for i, t in enumerate(a):
        if t == "--holdings":
            if i + 1 >= len(a):
                _die("--holdings 缺参数（应为 --holdings <path>）")
            return a[i + 1]
        if t.startswith("--holdings="):
            v = t.split("=", 1)[1]
            if not v:
                _die("--holdings= 后为空路径")
            return v
    return None


_explicit = _argv_holdings()
if _explicit and not os.path.exists(_explicit):
    _die(f"--holdings 指定的文件不存在：{_explicit}"
         "（显式指定即拒绝静默退回内置快照）")
POS = load_pos(_explicit)
ORDER = list(POS.keys())


class FetchError(Exception):
    pass


# ---------------- 数据获取 ----------------
def _http(url, timeout=15, retries=3):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "ignore")
        except Exception as e:          # 网络抖动很常见，必须重试
            last = e
    raise FetchError(f"{url} 失败 {retries} 次: {type(last).__name__}: {last}")


def _vol_divisor(code):
    """腾讯对科创板(688)返回的 vol 单位是「股」，其余是「手」→ 归一化到「手」"""
    return 100.0 if code[2:5] == "688" else 1.0


def fetch_tx(sym, n=250):
    """腾讯前复权日K。字段顺序 [date, open, CLOSE, high, low, vol]"""
    url = (f"https://ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},day,,,{n},qfq")
    j = json.loads(_http(url))
    d = (j.get("data") or {}).get(sym) or {}
    rows = d.get("qfqday") or d.get("day") or []
    if not rows:
        raise FetchError(f"{sym} 腾讯日K为空: {str(j)[:120]}")
    div = _vol_divisor(sym)
    nodes = []
    for r in rows:
        o, c, h, l, v = float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])
        # ★ 顺序断言：按常规解析这里会静默错位，必须拦住
        if not (h >= max(o, c) - 1e-6 and l <= min(o, c) + 1e-6):
            raise FetchError(f"{sym} {r[0]} OHLC 顺序异常 o={o} c={c} h={h} l={l}")
        nodes.append({"date": r[0], "open": o, "last": c, "high": h, "low": l,
                      "volume": v / div})
    nodes.reverse()                      # 统一为倒序（新→旧）
    return nodes, "腾讯(前复权)"


def fetch_sina(sym, n=250):
    """新浪日K（不复权）。字段为标准 open/high/low/close"""
    url = ("https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData?"
           f"symbol={sym}&scale=240&ma=no&datalen={n}")
    txt = _http(url).strip()
    if not txt or txt[0] not in "[{":
        raise FetchError(f"{sym} 新浪返回异常: {txt[:80]}")
    rows = json.loads(txt)
    if not rows:
        raise FetchError(f"{sym} 新浪日K为空")
    nodes = []
    for r in rows:
        o, h, l, c = float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"])
        nodes.append({"date": r["day"][:10], "open": o, "last": c, "high": h, "low": l,
                      "volume": float(r["volume"]) / 100.0})   # 新浪 vol 单位是股
    nodes.reverse()
    return nodes, "新浪(不复权)"


def fetch_nodes(sym):
    try:
        return fetch_tx(sym)
    except FetchError:
        return fetch_sina(sym)           # 备用源


# ---------------- 指标（与本地版逐字一致）----------------
def ema(xs, n):
    k = 2.0 / (n + 1)
    out, prev = [], None
    for x in xs:
        prev = x if prev is None else x * k + prev * (1 - k)
        out.append(prev)
    return out


def calc_ma(closes_desc, n):
    return sum(closes_desc[:n]) / n if len(closes_desc) >= n else None


def calc_macd(closes_asc, f=12, s=26, sig=9):
    ef, es = ema(closes_asc, f), ema(closes_asc, s)
    dif = [a - b for a, b in zip(ef, es)]
    dea = ema(dif, sig)
    bar = [2 * (a - b) for a, b in zip(dif, dea)]      # 国内口径
    return dif, dea, bar


def calc_rsi(closes_asc, n=6):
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
    return 100 - 100 / (1 + ag / al)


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


# ---------------- 推送 ----------------
def push(title, content_md):
    token = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    if not token:
        print("  （未设置 PUSHPLUS_TOKEN → 跳过微信推送，不视为失败）")
        return False
    body = json.dumps({"token": token, "title": title, "content": content_md,
                       "template": "markdown"}).encode("utf-8")
    req = urllib.request.Request("http://www.pushplus.plus/send", data=body,
                                 headers={**UA, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            res = json.loads(r.read().decode("utf-8", "ignore"))
        ok = res.get("code") == 200
        print(f"  微信推送: {'成功' if ok else '失败 ' + str(res)[:120]}")
        return ok
    except Exception as e:
        print(f"  微信推送异常: {type(e).__name__}: {e}")
        return False


# ---------------- 主流程 ----------------
def main():
    dry = "--dry-run" in sys.argv or "--no-push" in sys.argv
    now_bj = datetime.now(BJ)
    today_bj = now_bj.strftime("%Y-%m-%d")

    N, src_used = {}, {}
    failed = []
    for code in ORDER:
        try:
            nodes, src = fetch_nodes(code)
            if len(nodes) < 70:
                failed.append(f"{code} 仅 {len(nodes)} 根(<70，MA60/ATR 不可信)")
                continue
            N[code] = nodes
            src_used[code] = src
        except FetchError as e:
            failed.append(f"{code}: {e}")

    if failed:
        # ★ 缺票不能静默跳过——少算一只票会得出「一切正常」
        msg = "❌ 云端哨兵取数失败：\n" + "\n".join(f"  - {f}" for f in failed)
        print(msg)
        push(f"🔴 哨兵取数失败 {today_bj}",
             f"## 云端哨兵取数失败（{today_bj}）\n\n" +
             "\n".join(f"- {f}" for f in failed) +
             "\n\n> 主源腾讯失败会自动切新浪；两者都失败通常意味着云环境网络受限。")
        sys.exit(2)

    missing = [c for c in ORDER if c not in N]
    if missing:
        print(f"❌ 缺少：{missing}")
        sys.exit(2)

    kdate = N[ORDER[0]][0]["date"]
    lag = (now_bj - datetime.strptime(kdate, "%Y-%m-%d").replace(tzinfo=BJ)).days
    stale = lag > 5

    state_file = os.environ.get("STATE_FILE", STATE_DEFAULT)
    prev_state = {}
    if os.path.exists(state_file):
        try:
            prev_state = json.load(open(state_file, encoding="utf-8"))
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
        dif0, dif1 = dif[-1], dif[-2]
        dea0, dea1 = dea[-1], dea[-2]
        bar0, bar1 = bar[-1], bar[-2]
        rsi6 = calc_rsi(closes_asc, 6)
        rsi6_prev = calc_rsi(closes_asc[:-1], 6)
        a = calc_atr(nodes, 14)

        pnl = (C - cost) / cost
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
                         level=level, mark=mark, hits_a=hits_a, hits_w=hits_w, mv=sh * C))

    newred = [c for c, _, _, n in red if n]
    keepred = [c for c, _, _, n in red if not n]
    newamber = [c for c, _, _ in amber if c not in prev_state.get("amber", [])]

    P(f"# 持仓趋势哨兵 {kdate}")
    P()
    P(f"> 云端自动运行 · 数据源 {src_used.get(ORDER[0], '?')} · 生成于北京时间 "
      f"{now_bj.strftime('%Y-%m-%d %H:%M')}")
    P()
    if stale:
        P(f"> ⚠️ **数据可能过期**：最新 K 线 {kdate}，距今 {lag} 天（>5 天）。"
          f"结论不可信，不要把「无警报」当成安全。")
        P()
    if kdate != today_bj:
        P(f"> ℹ️ 最新 K 线日期 {kdate} ≠ 今日 {today_bj}"
          f"（非交易日，或盘中尚未更新当日 K）。以下基于 {kdate} 收盘。")
        P()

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
            P(f"- 出场线 **{r['exit_line']:.2f}**，现价距其 {r['dist_exit']*100:+.1f}%")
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

    if amber:
        P(f"## 🟡 警戒（{len(amber)} 只）")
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
    P("| 票 | 账户 | 现价 | 今日 | 浮盈 | 状态 | MA10 | MA20 | MA60 | MACD柱 | 出场线 | 距 |")
    P("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        P(f"| {r['name']} | {r['acc']} | **{r['C']:.2f}** | {r['chg']*100:+.2f}% | "
          f"{r['pnl']*100:+.2f}% | {r['level']} | {r['ma10']:.2f} | {r['ma20']:.2f} | "
          f"{r['ma60']:.2f} | {r['bar']:.3f} | **{r['exit_line']:.2f}** | "
          f"{r['dist_exit']*100:.1f}% |")
    P()
    P("> 出场线：浮盈>5% → MA10 移动止盈；否则 max(成本−10%, 技术破位位)。")
    P("> A 股约束：**T+1**（当日买不可当日卖，减仓不受限）；涨跌停 688/300 ±20%、"
      "其余 ±10%，**跌停封死时止损不可执行**。")

    report = "\n".join(L)

    # 落盘便于云端存档（GitHub Actions artifact / 云函数日志）
    try:
        os.makedirs(os.path.dirname(state_file), exist_ok=True)
        open(os.path.join(os.path.dirname(state_file), "last_report.md"),
             "w", encoding="utf-8").write(report)
    except Exception:
        pass

    if not dry:
        os.makedirs(os.path.dirname(state_file), exist_ok=True)
        json.dump({"date": kdate, "red": [c for c, _, _, _ in red],
                   "amber": [c for c, _, _ in amber],
                   "rows": [{k: v for k, v in r.items() if k not in ("hits_a", "hits_w")}
                            for r in rows]},
                  open(state_file, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    print(f"[cloud trend-watch {kdate}] 🔴新增 {len(newred)} / 🔴持续 {len(keepred)} / "
          f"🟡 {len(amber)} / 共 {len(ORDER)}")
    for code, name, hs, _n in red:
        print(f"  {'🔴新增' if _n else '🔴持续'} {name} {code}: " + "; ".join(hs))
    for code, name, hs in amber:
        print(f"  🟡 {name} {code}: " + "; ".join(hs))

    if dry:
        print("  （--dry-run：未推送、未写状态）")
        print()
        print(report)
        return 0

    # 只有异动才打扰（铁律 32：防告警疲劳），PUSH_ALWAYS=1 可强制
    should_push = bool(newred or newamber) or os.environ.get("PUSH_ALWAYS") == "1" or stale
    if should_push:
        if newred:
            title = f"🔴 {len(newred)} 只走坏 {kdate}"
        elif newamber:
            title = f"🟡 {len(newamber)} 只警戒 {kdate}"
        elif stale:
            title = f"⚠️ 哨兵数据过期 {kdate}"
        else:
            title = f"持仓哨兵 {kdate}（无异动）"
        push(title, report)
    else:
        print("  （无新增异动 → 不推送微信）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
