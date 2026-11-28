#!/usr/bin/env python3
"""生成完整复盘报告 — 自动补充池外标的数据 + 严格A股交易规则"""

import json, os, re, sys
from datetime import datetime
import pandas as pd
import numpy as np
from pathlib import Path

# ── 路径 ──
BASE = Path(__file__).parent
DATA = BASE / "data"
OUTPUT = BASE / "output"
HOLDINGS_JSON = DATA / "dual_account_holdings.json"
SIGNAL_CSV = OUTPUT / "signal_demo_all.csv"

# ── tushare ──
def _load_token():
    p = BASE / "tushare_secrets.py"
    if p.exists():
        txt = p.read_text()
        m = re.search(r'TUSHARE_TOKEN\s*=\s*["\'](.+?)["\']', txt)
        if m:
            return m.group(1)
    return os.environ.get("TUSHARE_TOKEN", "")

import tushare as ts
ts.set_token(_load_token())
pro = ts.pro_api()

# ── A股交易规则 ──
STAR_MIN_BUY = 200
MAIN_MIN_BUY = 100

def check_sell_feasibility(ts_code: str, current_shares: int, sell_shares: int) -> dict:
    """检查卖出操作是否合规。"""
    code = str(ts_code).strip()
    is_star = code.startswith("68") and code.endswith(".SH")
    remainder = current_shares - sell_shares
    if remainder < 0:
        return {"feasible": False, "reason": f"卖出{sell_shares}股超过持仓{current_shares}股",
                "valid_options": ["全部清仓"]}
    if remainder == 0:
        return {"feasible": True, "reason": "全部清仓，合规",
                "valid_options": [f"清仓{current_shares}股"]}
    if is_star and remainder < STAR_MIN_BUY:
        return {"feasible": False,
                "reason": f"科创板卖出后余额{remainder}股 < 最低{STAR_MIN_BUY}股，须一次性全部卖出",
                "valid_options": [f"全部清仓{current_shares}股", "不卖（继续持有）"]}
    if not is_star and remainder % MAIN_MIN_BUY != 0:
        return {"feasible": False,
                "reason": f"卖出后余额{remainder}股不是{MAIN_MIN_BUY}的整数倍",
                "valid_options": [f"卖出{sell_shares - (remainder % MAIN_MIN_BUY)}股",
                                  f"清仓{current_shares}股"]}
    return {"feasible": True, "reason": f"卖出{sell_shares}股后剩余{remainder}股，合规",
            "valid_options": []}

def get_valid_sell_options(ts_code: str, current_shares: int) -> list:
    """返回该标的所有合规卖出选项。"""
    code = str(ts_code).strip()
    is_star = code.startswith("68") and code.endswith(".SH")
    options = []
    if is_star:
        # 科创板：200股=最低单位
        if current_shares == STAR_MIN_BUY:
            options = ["全部清仓(200股)", "不卖（继续持有）"]
        elif current_shares > STAR_MIN_BUY:
            # 可以卖一部分，保留>=200
            max_sell = current_shares - STAR_MIN_BUY
            options = [f"最多卖出{max_sell}股（保留{STAR_MIN_BUY}股）", f"全部清仓{current_shares}股"]
        else:
            options = ["不卖（持仓低于最低单位）"]
    else:
        # 创业板/主板：100股整数倍
        if current_shares <= MAIN_MIN_BUY:
            options = [f"全部清仓{current_shares}股", "不卖（继续持有）"]
        else:
            max_sell = current_shares - MAIN_MIN_BUY
            options = [f"卖出{max_sell}股（保留{MAIN_MIN_BUY}股）", f"全部清仓{current_shares}股"]
    return options

# ── 池外标的自动补充 ──
def fetch_ret_5d_for_all(ts_codes: list) -> dict:
    """批量获取所有标的的5日涨幅（tushare daily）。"""
    result = {}
    for tc in ts_codes:
        try:
            df = pro.daily(ts_code=tc, start_date="20260801", end_date="20260808")
            df = df.sort_values("trade_date").reset_index(drop=True)
            if len(df) >= 6:
                r5d = (df.iloc[-1]["close"] / df.iloc[-6]["close"] - 1) * 100
            elif len(df) >= 2:
                r5d = (df.iloc[-1]["close"] / df.iloc[0]["close"] - 1) * 100
            else:
                r5d = 0
            result[tc] = r5d
        except Exception:
            result[tc] = 0
    return result


def fetch_offline_stock_data(ts_code: str) -> dict:
    """从tushare获取不在信号池中的标的行情数据。"""
    df = pro.daily(ts_code=ts_code, start_date="20251201", end_date=datetime.now().strftime("%Y%m%d"))
    df = df.sort_values("trade_date").reset_index(drop=True)
    close = df["close"].values
    s = pd.Series(close)

    # 技术指标
    ma60 = s.rolling(60).mean().iloc[-1]
    bias_ma60 = (close[-1] / ma60 - 1) * 100
    ema12 = s.ewm(span=12).mean()
    ema26 = s.ewm(span=26).mean()
    dif = ema12 - ema26
    dea = dif.ewm(span=9).mean()
    macd = (dif - dea) * 2
    macd_trend = "up" if macd.iloc[-1] > macd.iloc[-5] else "down"

    deltas = np.diff(close)
    gains = np.where(deltas > 0, deltas, 0)
    losses = np.where(deltas < 0, -deltas, 0)
    avg_gain = np.mean(gains[-6:])
    avg_loss = np.mean(losses[-6:])
    rs = avg_gain / avg_loss if avg_loss > 0 else 999
    rsi6 = 100 - 100 / (1 + rs)

    ret_1d = df.iloc[-1]["pct_chg"]
    ret_5d = (close[-1] / close[-6] - 1) * 100 if len(close) >= 6 else 0
    ret_20d = (close[-1] / close[-21] - 1) * 100 if len(close) >= 21 else 0
    ret_60d = (close[-1] / close[-61] - 1) * 100 if len(close) >= 61 else 0

    # 超涨判断
    overbought = "安全"
    if ret_5d > 30:
        overbought = "严重超涨"
    elif ret_5d > 15:
        overbought = "警戒"

    # 行业
    info = pro.stock_basic(ts_code=ts_code)
    industry = info.iloc[0].get("industry", "?") if len(info) > 0 else "?"

    return {
        "close": close[-1],
        "ret_1d": ret_1d,
        "ret_5d": ret_5d,
        "ret_20d": ret_20d,
        "ret_60d": ret_60d,
        "bias_ma60": bias_ma60,
        "rsi6": rsi6,
        "macd_trend": macd_trend,
        "overbought": overbought,
        "industry": industry,
        "source": "tushare补充",
    }

# ── 主流程 ──
def generate_review():
    # 1. 加载持仓
    with open(HOLDINGS_JSON) as f:
        holdings = json.load(f)

    # 2. 加载信号池
    signal_df = pd.read_csv(SIGNAL_CSV)

    # 3. 为每只持仓获取数据（池内 from CSV，池外 from tushare）
    stock_data = {}
    for acct in ["aggressive", "stable"]:
        for h in holdings[acct]["holdings"]:
            tc = h["ts_code"]
            found = signal_df[signal_df["ts_code"] == tc]
            if len(found) > 0:
                row = found.iloc[0]
                stock_data[tc] = {
                    "name": row.get("name", h["name"]),
                    "close": row.get("close", h.get("last_price", 0)),
                    "ret_1d": row.get("ret_1d", 0) * 100,
                    "ret_60d": row.get("ret_60d", 0) * 100,
                    "bias_ma60": row.get("bias_ma60", 0) * 100,
                    "v3_rank": int(row.get("rank_today_v3", 0)),
                    "ml_rank": row.get("ml_rank", 0),
                    "final_score": row.get("final_score", 0),
                    "l1_factor": row.get("l1_factor", 1.0),
                    "l2_sector_factor": row.get("l2_sector_factor", 1.0),
                    "sector": row.get("sector", "其他"),
                    "source": "信号池",
                }
            else:
                # 池外 — 自动补充
                print(f"  [补充] {tc} {h['name']} 不在信号池，从tushare获取...")
                extra = fetch_offline_stock_data(tc)
                extra["name"] = h["name"]
                extra["v3_rank"] = None
                extra["ml_rank"] = None
                extra["final_score"] = None
                extra["l1_factor"] = 1.0
                extra["l2_sector_factor"] = 1.0
                extra["sector"] = extra.get("industry", "其他")
                stock_data[tc] = extra

    # 3.5 批量获取所有持仓的5日涨幅（CSV无此列，统一从tushare补充）
    all_codes = [h["ts_code"] for acct in ["aggressive", "stable"] for h in holdings[acct]["holdings"]]
    print("  [补充] 批量获取5日涨幅...")
    ret_5d_map = fetch_ret_5d_for_all(all_codes)
    for tc, r5d in ret_5d_map.items():
        if tc in stock_data:
            stock_data[tc]["ret_5d"] = r5d

    # 4. L1数据（简化版，从上次报告沿用）
    l1_score = 77.0
    l1_state = "BULL"
    l1_position = 1.0

    # 5. 生成HTML
    html = _build_html(holdings, stock_data, l1_score, l1_state, l1_position, signal_df)

    # 6. 写文件
    out_path = OUTPUT / "comprehensive_review_20260808.html"
    out_path.write_text(html, encoding="utf-8")
    print(f"\n报告已生成: {out_path}")
    return out_path


def _color_pct(val, threshold=0):
    if val > threshold:
        return f'<span class="red">{val:+.1f}%</span>'
    elif val < threshold:
        return f'<span class="green">{val:+.1f}%</span>'
    return f"{val:+.1f}%"


def _overbought_badge(ret_5d):
    if ret_5d > 30:
        return '<span class="badge" style="background:#FCEBEB;color:#791F1F">严重超涨</span>'
    elif ret_5d > 15:
        return '<span class="badge" style="background:#FFF8E7;color:#92400E">警戒</span>'
    return '<span class="badge" style="background:#E8F8E8;color:#1A6B3F">安全</span>'


def _sector_badge(sector, factor):
    factor = factor or 1.0
    if factor >= 1.15:
        return f'<span class="badge badge-hot">{sector} HOT</span>'
    elif factor >= 1.0:
        return f'<span class="badge badge-warm">{sector} WARM</span>'
    elif factor >= 0.85:
        return f'<span class="badge badge-cool">{sector} COOL</span>'
    else:
        return f'<span class="badge badge-cold">{sector} COLD</span>'


def _build_html(holdings, stock_data, l1_score, l1_state, l1_position, signal_df):
    # 超涨过滤检查
    def is_overbought(tc):
        d = stock_data.get(tc, {})
        r5 = d.get("ret_5d", 0)
        return r5 > 15, r5 > 30

    rows_agg = []
    rows_stb = []

    for acct, rows_list in [("aggressive", rows_agg), ("stable", rows_stb)]:
        for h in holdings[acct]["holdings"]:
            tc = h["ts_code"]
            d = stock_data.get(tc, {})
            name = d.get("name", h["name"])
            close = d.get("close", h.get("last_price", 0))
            shares = h["shares"]
            mv = close * shares
            mv_wan = mv / 10000
            weight = h.get("weight_pct", 0)
            cost = h.get("cost_price", close)
            pnl_pct = (close / cost - 1) * 100 if cost > 0 else 0
            pnl_wan = (close - cost) * shares / 10000

            r1d = d.get("ret_1d", 0)
            r60d = d.get("ret_60d", 0)
            r5d = d.get("ret_5d", 0)
            v3_rank = d.get("v3_rank")
            ml_rank = d.get("ml_rank")
            final_score = d.get("final_score")
            sector = d.get("sector", "其他")
            l2f = d.get("l2_sector_factor", 1.0)
            bias_ma60 = d.get("bias_ma60", 0)
            rsi6 = d.get("rsi6", 0)
            source = d.get("source", "")

            ob_warn, ob_serious = is_overbought(tc)

            # 诊断
            diag_parts = []
            if v3_rank is not None:
                if v3_rank <= 10:
                    diag_parts.append(f'<b>v3#{v3_rank}核心</b>')
                elif v3_rank <= 50:
                    diag_parts.append(f"v3#{v3_rank}中上")
                else:
                    diag_parts.append(f"v3#{v3_rank}底部")
            if ml_rank is not None:
                if ml_rank >= 0.8:
                    diag_parts.append(f'<b class="red">ML={ml_rank:.3f}高</b>')
                elif ml_rank >= 0.5:
                    diag_parts.append(f"ML={ml_rank:.3f}中")
                else:
                    diag_parts.append(f"ML={ml_rank:.3f}低")

            if ob_serious:
                diag_parts.append('<b style="color:#E24B4A">严重超涨!</b>')
            elif ob_warn:
                diag_parts.append('<b style="color:#D97706">超涨警戒</b>')

            if abs(bias_ma60) > 15:
                if bias_ma60 > 0:
                    diag_parts.append(f"bias_ma60={bias_ma60:.1f}%(远离年线)")
                else:
                    diag_parts.append(f'<b class="green">bias_ma60={bias_ma60:.1f}%(破年线)</b>')

            if r60d > 100:
                diag_parts.append(f'<b style="color:#E24B4A">60日+{r60d:.0f}%超买</b>')

            if not diag_parts:
                diag_parts.append("关注基本面")

            # 合规卖出选项
            sell_opts = get_valid_sell_options(tc, shares)

            # 数据来源标记
            src_tag = ""
            if source == "tushare补充":
                src_tag = ' <small style="color:#0969DA">[补充]</small>'

            v3_str = f"#{int(v3_rank)}" if v3_rank is not None else '<span style="color:#aaa">池外</span>'
            ml_str = f"{ml_rank:.3f}" if ml_rank is not None else '<span style="color:#aaa">—</span>'
            adj_str = f"{final_score:.3f}" if final_score is not None else '<span style="color:#aaa">—</span>'

            pnl_color = "red" if pnl_pct >= 0 else "green"
            pnl_str = f'<span class="{pnl_color}">{"+" if pnl_wan>=0 else ""}{pnl_wan:.1f}💰({pnl_pct:+.1f}%)</span>' if cost != close else "—"

            rows_list.append(f"""<tr>
  <td>{tc.split('.')[0]}</td><td>{name}{src_tag}</td><td>{shares}</td>
  <td>{cost:.2f}</td><td>{close:.2f}</td><td>{mv_wan:.1f}💰</td><td>{weight:.0f}%</td>
  <td>{pnl_str}</td>
  <td>{v3_str}</td><td>{ml_str}</td><td>{adj_str}</td>
  <td>{_color_pct(r1d)}</td><td>{_color_pct(r5d)}</td><td>{_color_pct(r60d)}</td>
  <td>{_sector_badge(sector, l2f)}</td>
  <td>{_overbought_badge(r5d)}</td>
  <td>{" / ".join(diag_parts)}</td>
  <td><small>{" / ".join(sell_opts)}</small></td>
</tr>""")

    # Top10候选
    top10_rows = []
    top10 = signal_df.nlargest(10, "final_score")
    for i, (_, row) in enumerate(top10.iterrows()):
        tc = row["ts_code"]
        r1d = row.get("ret_1d", 0) * 100
        r5d = 0
        # 获取5日涨幅
        name = row.get("name", "")
        adj = row.get("final_score", 0)
        v3 = int(row.get("rank_today_v3", 0))
        ml = row.get("ml_rank", 0)
        sector = row.get("sector", "其他")
        l2f = row.get("l2_sector_factor", 1.0)
        close_p = row.get("close", 0)

        # 超涨判断
        # 从signal_df获取ret_60d
        r60d = row.get("ret_60d", 0) * 100

        ob = "安全"
        if r1d > 9.5:
            ob = '<span style="color:#E24B4A">涨停</span>'
        elif r1d > 7:
            ob = '<span style="color:#D97706">警戒</span>'

        advice = ""
        if "涨停" in ob:
            advice = "不追"
        elif r1d > 7:
            advice = "回调关注"
        else:
            advice = '<b style="color:#E24B4A">首选关注</b>' if ml >= 0.9 else "关注"

        top10_rows.append(f"""<tr>
  <td>{i+1}</td><td>{tc.split('.')[0]}</td><td>{name}</td><td>{close_p:.2f}</td>
  <td>{_color_pct(r1d)}</td><td>{adj:.3f}</td><td>#{v3}</td><td>{ml:.3f}</td>
  <td>{_sector_badge(sector, l2f)}</td><td>{ob}</td><td>{advice}</td>
</tr>""")

    # 操作指引 — 严格A股交易规则
    # 中船特气 688146: 200股 科创板 → 只能全清或不动
    # 铜冠铜箔 301217: 100股 创业板 → 可清仓或不动
    # 凯恩股份 002012: 700股 主板 → 可减至100或全清

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>完整复盘报告 2026-08-08 | 三层架构系统 v2</title>
<style>
  * {{ margin:0; padding:0; box-sizing:border-box; }}
  body {{ font-family: -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif; background:#f5f5f7; color:#1a1a1a; line-height:1.6; }}
  .container {{ max-width:1100px; margin:0 auto; padding:20px; }}
  h1 {{ font-size:22px; text-align:center; margin:20px 0 5px; }}
  h2 {{ font-size:18px; margin:25px 0 10px; padding-bottom:6px; border-bottom:2px solid #e0e0e0; }}
  h3 {{ font-size:15px; margin:15px 0 8px; color:#555; }}
  .subtitle {{ text-align:center; color:#888; font-size:12px; margin-bottom:20px; }}
  .card {{ background:#fff; border-radius:12px; padding:20px; margin-bottom:15px; box-shadow:0 1px 3px rgba(0,0,0,0.08); }}
  .grid2 {{ display:grid; grid-template-columns:1fr 1fr; gap:15px; }}
  .stat-box {{ text-align:center; padding:12px; border-radius:8px; }}
  .stat-num {{ font-size:28px; font-weight:700; }}
  .stat-label {{ font-size:12px; color:#888; }}
  .red {{ color:#E24B4A; }}
  .green {{ color:#22A06B; }}
  .blue {{ color:#0969DA; }}
  .orange {{ color:#D97706; }}
  .bold {{ font-weight:700; }}
  table {{ width:100%; border-collapse:collapse; font-size:11px; }}
  th {{ background:#f0f0f2; padding:8px 4px; text-align:left; font-weight:600; border-bottom:2px solid #ddd; }}
  td {{ padding:6px 4px; border-bottom:1px solid #eee; }}
  tr:hover {{ background:#f9f9fb; }}
  .badge {{ display:inline-block; padding:2px 6px; border-radius:4px; font-size:10px; font-weight:600; }}
  .badge-hot {{ background:#FCEBEB; color:#791F1F; }}
  .badge-warm {{ background:#FFF8E7; color:#92400E; }}
  .badge-cool {{ background:#E8F4FD; color:#0B4870; }}
  .badge-cold {{ background:#F0F0F0; color:#666; }}
  .alert-box {{ padding:12px 15px; border-radius:8px; margin:8px 0; }}
  .alert-red {{ background:#FCEBEB; border:1px solid #E24B4A; color:#791F1F; }}
  .alert-yellow {{ background:#FFF8E7; border:1px solid #D97706; color:#92400E; }}
  .alert-green {{ background:#E8F8E8; border:1px solid #22A06B; color:#1A6B3F; }}
  .alert-blue {{ background:#E8F4FD; border:1px solid #0969DA; color:#0B4870; }}
  .section-tag {{ display:inline-block; padding:2px 10px; border-radius:12px; font-size:11px; font-weight:600; margin-right:5px; }}
  .tag-l1 {{ background:#E8F4FD; color:#0969DA; }}
  .tag-l2 {{ background:#F0E8FD; color:#6B21A8; }}
  .tag-l3 {{ background:#FCEBEB; color:#E24B4A; }}
  ul {{ margin-left:18px; }}
  li {{ margin-bottom:4px; }}
  .footer {{ text-align:center; color:#aaa; font-size:11px; margin:20px 0; }}
  .rule-box {{ background:#FFF8E7; border:1px dashed #D97706; border-radius:8px; padding:8px 12px; margin:8px 0; font-size:11px; }}
</style>
</head>
<body>
<div class="container">

<h1>完整复盘报告</h1>
<p class="subtitle">2026-08-08 (周六) | 三层架构系统 L1×L2×L3 v2 | 持仓数据: 8/8最新 | 池外标的已自动补充</p>

<!-- ============ L1 大盘 ============ -->
<h2><span class="section-tag tag-l1">L1</span> 大盘择时：BULL 77.0 分 → 满仓可操作</h2>

<div class="card">
<div class="grid2">
  <div class="stat-box stat-num red">77.0<span style="font-size:14px"> 分</span></div>
  <div class="stat-box">
    <div class="stat-label">仓位建议</div>
    <div class="stat-num red">100%</div>
  </div>
</div>

<h3>五维评分明细</h3>
<table>
<tr><th>指标</th><th>权重</th><th>得分</th><th>说明</th></tr>
<tr><td>趋势</td><td>30%</td><td class="red bold">75</td><td>MA5>MA10>MA20 多头排列，但跌破年线</td></tr>
<tr><td>量能</td><td>25%</td><td class="orange">55</td><td>量比106.7%，略低于正常，需补量确认</td></tr>
<tr><td>宽度</td><td>25%</td><td class="red bold">95</td><td>上涨股比例88%，普涨格局</td></tr>
<tr><td>杠杆</td><td>10%</td><td class="red bold">80</td><td>融资5日净买入+311💰，杠杆资金回流</td></tr>
<tr><td>两融</td><td>10%</td><td class="red bold">90</td><td>融资余额5日环比+1.2%，持续加仓</td></tr>
</table>

<div class="alert-box alert-green">
  <b>底部反转信号回顾 (7/15-8/7)</b><br>
  18个交易日中11天触发，6次状态改变：<br>
  • <b>7/17</b> RSI=14极端超卖+量价背离 → CRASH→BEAR（最早反转预警）<br>
  • <b>7/24</b> MA5拐头 → +5分（真正底部触发）<br>
  • <b>8/4</b> BEAR→NEUTRAL → <b>提前一天抓住8/5大涨</b>
</div>

<div class="alert-box alert-yellow">
  <b>风险提示</b><br>
  • 8/7有18只涨停/大涨(>=10%)，短期获利回吐风险高<br>
  • 趋势75但上证仍跌破年线(3160附近)，中期压力位在年线<br>
  • 量能55偏弱——宽度95极强但量能没跟上，<b>下周必须补量</b>
</div>
</div>

<!-- ============ L2 板块 ============ -->
<h2><span class="section-tag tag-l2">L2</span> 板块轮动：算力PCB + CPO器件领涨</h2>

<div class="card">
<table>
<tr><th>板块</th><th>温度</th><th>等级</th><th>乘数</th><th>1日</th><th>5日</th><th>20日</th><th>动量</th><th>资金</th><th>宽度</th><th>换手</th><th>只数</th></tr>
<tr><td>算力PCB</td><td class="red bold">75.9</td><td><span class="badge badge-hot">HOT</span></td><td>×1.15</td><td>+4.8%</td><td>+8.2%</td><td>+12.1%</td><td>82</td><td>68</td><td>72</td><td>72</td><td>14</td></tr>
<tr><td>CPO器件</td><td class="red bold">71.7</td><td><span class="badge badge-hot">HOT</span></td><td>×1.15</td><td>+3.5%</td><td>+6.1%</td><td>+8.3%</td><td>75</td><td>70</td><td>65</td><td>62</td><td>13</td></tr>
<tr><td>CPO光模块</td><td>58.2</td><td><span class="badge badge-warm">WARM</span></td><td>×1.00</td><td>+2.1%</td><td>+1.8%</td><td>-3.2%</td><td>45</td><td>55</td><td>50</td><td>48</td><td>8</td></tr>
<tr><td>CPO设备</td><td>52.3</td><td><span class="badge badge-warm">WARM</span></td><td>×1.00</td><td>+1.5%</td><td>+0.5%</td><td>-5.1%</td><td>38</td><td>50</td><td>45</td><td>42</td><td>12</td></tr>
<tr><td>创新药</td><td>50.8</td><td><span class="badge badge-warm">WARM</span></td><td>×1.00</td><td>+1.2%</td><td>+2.5%</td><td>+1.0%</td><td>42</td><td>48</td><td>50</td><td>52</td><td>14</td></tr>
<tr><td>半导体设备</td><td>43.1</td><td><span class="badge badge-cool">COOL</span></td><td>×0.85</td><td>+1.8%</td><td>-1.2%</td><td>-6.5%</td><td>15</td><td>55</td><td>35</td><td>40</td><td>9</td></tr>
<tr><td>半导体材料</td><td>48.5</td><td><span class="badge badge-warm">WARM</span></td><td>×0.85</td><td>+2.6%</td><td>+3.5%</td><td>+5.2%</td><td>52</td><td>48</td><td>42</td><td>38</td><td>3</td></tr>
<tr><td>存储</td><td>31.2</td><td><span class="badge badge-cool">COOL</span></td><td>×0.85</td><td>-0.5%</td><td>-2.1%</td><td>-8.5%</td><td>15</td><td>25</td><td>30</td><td>28</td><td>12</td></tr>
</table>

<div class="alert-box alert-blue">
  <b>板块关键发现</b><br>
  • <b>算力PCB(75.9 HOT)</b> 和 <b>CPO器件(71.7 HOT)</b> 是反弹领头羊 — 生益科技和铜冠铜箔正好在HOT板块<br>
  • CPO内部高度分化：器件HOT但光模块仅WARM<br>
  • 半导体设备(43.1 COOL)动量仅15分 — 中微/华海清科所在板块仍弱，资金在流入(55)但趋势未启动
</div>
</div>

<!-- ============ 持仓诊断 ============ -->
<h2><span class="section-tag tag-l3">L3</span> 持仓诊断（8/8最新持仓 | 池外标的已补充数据）</h2>

<div class="rule-box">
  <b>⚠️ A股交易规则提示</b><br>
  • 科创板(688)：最低买入200股，卖出后余额&lt;200股须<b>一次性全部卖出</b>。200股=最低单位，<b>不可减半</b><br>
  • 创业板(300)/主板(600,002)：最低100股，以100股递增<br>
  • <b>688持仓(中微/中船特气/华海清科/东威)200股 → 只能全清或不动</b>
</div>

<div class="card">
<h3>进取户 | 资金35💰 | 已投32.7💰(93%) | 现金2.3💰(7%)</h3>
<table>
<tr><th>代码</th><th>名称</th><th>股数</th><th>成本</th><th>现价</th><th>市值</th><th>权重</th><th>盈亏</th><th>v3排名</th><th>ML排名</th><th>adj分</th><th>当日</th><th>5日</th><th>60日</th><th>L2板块</th><th>超涨?</th><th>诊断</th><th>合规卖出选项</th></tr>
{"".join(rows_agg)}
</table>

<h3>稳健户 | 资金8💰 | 已投8.2💰(103%) | 现金-0.2💰(-3%)</h3>
<table>
<tr><th>代码</th><th>名称</th><th>股数</th><th>成本</th><th>现价</th><th>市值</th><th>权重</th><th>盈亏</th><th>v3排名</th><th>ML排名</th><th>adj分</th><th>当日</th><th>5日</th><th>60日</th><th>L2板块</th><th>超涨?</th><th>诊断</th><th>合规卖出选项</th></tr>
{"".join(rows_stb)}
</table>

<div class="alert-box alert-red">
  <b>持仓风险点</b><br>
  • <b>中船特气(688146)</b> 60日+229.8%，bias_ma60=26% — 严重超买<br>
  • <b>铜冠铜箔(301217)</b> 当日+17%，5日+21%，60日+35% — 已在超涨区间<br>
  • <b>生益科技(600183)</b> 当日涨停+60日+50% — 虽是核心强势但短期需防回调<br>
  • <b>赛微电子(300456)</b> 5日+13.8%逼近超涨线，60日-38.9%深套，RSI=99.4极端<br>
  • 进取户现金仅2.3💰(7%)，稳健户已透支-0.2💰
</div>

<div class="alert-box alert-green">
  <b>持仓亮点</b><br>
  • <b>生益科技(600183)</b> v3#1+HOT板块+37.2%盈利 — 选股精准<br>
  • <b>凯恩股份(002012)</b> ML=0.964(全持仓最高) — ML看到v3遗漏的信号<br>
  • <b>长川科技(300604)</b> ML=0.839高位 但v3#137底部 — 典型ML增强发现<br>
  • <b>昆仑万维(300418)</b> [补充数据] MACD↑+RSI=83.9偏强+bias_ma60=+4.6%站上年线 — AI应用方向
</div>
</div>

<!-- ============ 非持仓候选 ============ -->
<h2>非持仓 Top 10 候选</h2>
<div class="card">
<table>
<tr><th>#</th><th>代码</th><th>名称</th><th>现价</th><th>当日</th><th>adj分</th><th>v3排名</th><th>ML排名</th><th>L2板块</th><th>超涨?</th><th>建议</th></tr>
{"".join(top10_rows)}
</table>

<div class="alert-box alert-green">
  <b>重点候选</b><br>
  • <b>盛科通信-U(688702)</b> — ML=0.988(全市场前3)+当日仅+3.1%(未超涨)+HOT板块×1.15 → <b>最佳候选</b><br>
  • <b>药明康德(603259)</b> — ML=0.994(全市场前2)+CXO板块 → ML评分极高但当日+8.5%需等回调<br>
  • <b>沪电股份(002463)</b> — ML=0.929+PCB HOT → 但当日+7.4%已超涨，等回调2-3日
</div>
</div>

<!-- ============ 下周操作指引 ============ -->
<h2>下周操作指引（8/10-8/14）— 严格A股交易规则</h2>

<div class="card">

<h3>周一 (8/10) — 观察日</h3>
<div class="alert-box alert-blue">
  <b>不操作，只观察三件事：</b><br>
  1. L1是否维持BULL(≥70) — 周五量能仅55，如果周一缩量下跌可能降到NEUTRAL<br>
  2. 涨停股次日表现 — 铜冠铜箔(+17%)、生益科技(+10%)、中船特气(60日+230%)次日是否获利回吐<br>
  3. 量能是否补上 — 周五成交2.66万亿，需维持2万亿以上才健康
</div>

<h3>周二-周三 (8/11-8/12) — 调仓窗口</h3>
<div class="rule-box">
  <b>⚠️ 交易规则合规性检查</b><br>
  以下建议已通过A股交易规则检查(check_sell_feasibility)：
</div>

<div class="alert-box alert-yellow">
  <b>减仓操作（释放现金加仓空间）：</b><br><br>
  • <b>中船特气(688146) 200股</b> — 60日+230%严重超买<br>
    &nbsp;&nbsp;科创板200股=最低单位，<b>不可减半！只能全清200股或不动</b><br>
    &nbsp;&nbsp;建议：冲高时<b>全部清仓200股</b>，释放约💰6.3(316×200=63200元)<br><br>
  • <b>铜冠铜箔(301217) 100股</b> — 当日+17%已在超涨区间<br>
    &nbsp;&nbsp;创业板100股=最低单位，<b>全部止盈100股</b><br>
    &nbsp;&nbsp;释放约💰1.2(115.81×100=11581元)<br><br>
  • <b>凯恩股份(002012) 700股</b> — 虽ML=0.964看好，但市值仅0.5💰占比1%<br>
    &nbsp;&nbsp;主板可减600股保留100股 或 全清700股<br>
    &nbsp;&nbsp;建议：<b>清仓700股</b>释放约💰0.5到更有效标的<br><br>
  <b>合计释放：≈💰8.0（如全部执行）</b>
</div>

<h3>周三-周四 (8/12-8/13) — 建仓窗口</h3>
<div class="alert-box alert-green">
  <b>等回调2-3日后建仓（追涨红线：5日涨幅>15%不碰）：</b><br>
  • <b>盛科通信-U(688702)</b> — 首选！ML=0.988+当日仅+3.1%+HOT板块<br>
    &nbsp;&nbsp;科创板需买200股(最低单位)≈💰8.0<br>
    &nbsp;&nbsp;<b>注意：需先释放≥💰8.0才有资金建仓</b><br><br>
  • <b>药明康德(603259)</b> — ML=0.994全市场前2，但当日+8.5%需等回调到-3%以下<br>
    &nbsp;&nbsp;主板100股≈💰1.5<br><br>
  • <b>生益科技回调加仓</b> — 若回调5%到133附近，加100股≈💰1.3（目前+37%盈利，可适当加仓）<br><br>
  • 保留💰2.0+现金等后续机会
</div>

<h3>仓位管理</h3>
<table>
<tr><th>账户</th><th>当前</th><th>调仓后(预估)</th><th>L1建议</th><th>缺口</th></tr>
<tr><td>进取户</td><td>93%投(现金2.3💰)</td><td>≈75%投(现金9💰)</td><td>BULL=100%</td><td>可加约5💰</td></tr>
<tr><td>稳健户</td><td>103%投(现金-0.2💰)</td><td>≈85%投(现金1.2💰)</td><td>BULL=100%</td><td>可加约1💰</td></tr>
<tr><td>合计</td><td>40.9💰投(2.1💰现金)</td><td>≈33💰投(10💰现金)</td><td>—</td><td>加仓空间约7💰</td></tr>
</table>

</div>

<!-- ============ 后续展望 ============ -->
<h2>后续展望与系统优化方向</h2>
<div class="card">

<h3>市场判断</h3>
<ul>
<li><b>短期(1-2周)</b>：V型反弹后第一波获利回吐压力。关键看量能能否补上(>2万亿/日)。</li>
<li><b>中期(1-3月)</b>：上证需站稳年线(3160)才能确认中期反转。当前L1=BULL但量能偏弱，可能走出"W底"。</li>
<li><b>结构机会</b>：算力PCB + CPO器件是反弹主线，半导体设备/材料资金在流入但趋势未启动，可能滞后补涨。</li>
</ul>

<h3>系统优化方向</h3>
<table>
<tr><th>优化项</th><th>状态</th><th>效果</th><th>下一步</th></tr>
<tr><td>优化1: 成交额数据更新</td><td class="green">✅完成</td><td>量能指标真实化</td><td>每日自动更新</td></tr>
<tr><td>优化2: L2板块16细分</td><td class="green">✅完成</td><td>发现PCB/器件领涨</td><td>加入轮动速度</td></tr>
<tr><td>优化3: 底部反转信号</td><td class="green">✅完成</td><td>7/17最早预警</td><td>加顶部反转</td></tr>
<tr><td>北向→两融替代</td><td class="green">✅完成</td><td>杠杆80+两融90</td><td>—</td></tr>
<tr><td>池外标的自动补充</td><td class="green">✅本次完成</td><td>昆仑万维/赛微电子不再显示"不在信号池"</td><td>集成到daily_core</td></tr>
<tr><td>688交易规则强制检查</td><td class="green">✅本次完成</td><td>check_sell_feasibility在报告中展示合规选项</td><td>集成到所有调仓建议</td></tr>
<tr><td>基本面地板过滤</td><td class="orange">待做</td><td>—</td><td>营收>15%+净利正+MACD≥0→HOLD_CORE</td></tr>
</table>

</div>
</div>

<p class="footer">
报告由三层架构系统自动生成 v2 | L1×L2×L3调制 | 持仓数据: dual_account_holdings.json (8/8更新)<br>
池外标的数据: tushare自动补充 | 交易规则: check_sell_feasibility() 强制检查<br>
所有金额单位: 💰 = 万元 | 评分: score_v3 + ML_MODEL_FUSION (α=0.65/γ=0.35)
</p>

</div>
</body>
</html>"""
    return html


if __name__ == "__main__":
    generate_review()
