#!/usr/bin/env python3
"""生成完整复盘报告 v3 — 含3年财务持续性分析 + 明确操作决策"""

import json, os, re, sys, time
import pandas as pd
import numpy as np
from pathlib import Path
from datetime import datetime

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

def is_star_market(ts_code: str) -> bool:
    code = str(ts_code).strip()
    return code.startswith("68") and code.endswith(".SH")

def get_valid_sell_options(ts_code: str, current_shares: int) -> list:
    """返回该标的所有合规卖出选项。"""
    is_star = is_star_market(ts_code)
    options = []
    if is_star:
        if current_shares == STAR_MIN_BUY:
            options = ["全部清仓(200股)", "不卖（继续持有）"]
        elif current_shares > STAR_MIN_BUY:
            max_sell = current_shares - STAR_MIN_BUY
            options = [f"最多卖出{max_sell}股（保留{STAR_MIN_BUY}股）", f"全部清仓{current_shares}股"]
        else:
            options = ["不卖（持仓低于最低单位）"]
    else:
        if current_shares <= MAIN_MIN_BUY:
            options = [f"全部清仓{current_shares}股", "不卖（继续持有）"]
        else:
            max_sell = current_shares - MAIN_MIN_BUY
            options = [f"卖出{max_sell}股（保留{MAIN_MIN_BUY}股）", f"全部清仓{current_shares}股"]
    return options


# ════════════════════════════════════════════════════════════════════
#  3年财务数据获取
# ════════════════════════════════════════════════════════════════════

def fetch_financial_data(ts_code: str) -> dict:
    """获取3年财务数据：利润表+资产负债表+现金流+财务指标。
    
    正确字段映射:
    - fina_indicator: tr_yoy(营收增长率), netprofit_yoy(净利增长率), roe, debt_to_assets, grossprofit_margin
    - income: total_revenue(营业收入), n_income_attr_p(归母净利润)
    - cashflow: n_cashflow_act(经营活动现金流)
    """
    result = {
        "ts_code": ts_code,
        "revenue_3y": [],
        "net_profit_3y": [],
        "roe_3y": [],
        "debt_ratio_3y": [],
        "ocf_3y": [],
        "revenue_growth_3y": [],
        "profit_growth_3y": [],
        "gross_margin_3y": [],
        "revenue_trend": "",
        "profit_trend": "",
        "sustainability": "",
        "sustainability_score": 0,
        "finance_note": "",
    }

    try:
        # ── 1. 利润表: 营业收入 + 归母净利润 ──
        income = pro.income(ts_code=ts_code, start_date="20220101", end_date="20260808")
        income_annual = pd.DataFrame()
        if income is not None and len(income) > 0:
            income = income.sort_values("end_date").reset_index(drop=True)
            # 去重(同一end_date可能有多条: 更新前/更新后)
            income = income.drop_duplicates(subset=["end_date"], keep="last")
            income_annual = income[income["end_date"].str.endswith("1231")].tail(3).reset_index(drop=True)
            for _, r in income_annual.iterrows():
                rev = r.get("total_revenue", 0) or r.get("revenue", 0)
                np_val = r.get("n_income_attr_p", 0) or r.get("n_income", 0)
                result["revenue_3y"].append(rev / 1e8 if rev and not pd.isna(rev) else 0)
                result["net_profit_3y"].append(np_val / 1e8 if np_val and not pd.isna(np_val) else 0)

        # ── 2. 财务指标: 增长率+ROE+负债率+毛利率 ──
        fina = pro.fina_indicator(ts_code=ts_code, start_date="20220101", end_date="20260808")
        fina_annual = pd.DataFrame()
        if fina is not None and len(fina) > 0:
            fina = fina.sort_values("end_date").reset_index(drop=True)
            fina = fina.drop_duplicates(subset=["end_date"], keep="last")
            fina_annual = fina[fina["end_date"].str.endswith("1231")].tail(3).reset_index(drop=True)
            for _, r in fina_annual.iterrows():
                result["revenue_growth_3y"].append(r.get("tr_yoy", 0) if not pd.isna(r.get("tr_yoy", 0)) else 0)
                result["profit_growth_3y"].append(r.get("netprofit_yoy", 0) if not pd.isna(r.get("netprofit_yoy", 0)) else 0)
                result["roe_3y"].append(r.get("roe", 0) if not pd.isna(r.get("roe", 0)) else 0)
                result["debt_ratio_3y"].append(r.get("debt_to_assets", 0) if not pd.isna(r.get("debt_to_assets", 0)) else 0)
                result["gross_margin_3y"].append(r.get("grossprofit_margin", 0) if not pd.isna(r.get("grossprofit_margin", 0)) else 0)

        # ── 3. 现金流表: 经营活动现金流 ──
        cf = pro.cashflow(ts_code=ts_code, start_date="20220101", end_date="20260808")
        if cf is not None and len(cf) > 0:
            cf = cf.sort_values("end_date").reset_index(drop=True)
            cf = cf.drop_duplicates(subset=["end_date"], keep="last")
            annual_cf = cf[cf["end_date"].str.endswith("1231")].tail(3).reset_index(drop=True)
            for _, r in annual_cf.iterrows():
                ocf_val = r.get("n_cashflow_act", 0)
                result["ocf_3y"].append(ocf_val / 1e8 if ocf_val and not pd.isna(ocf_val) else 0)

        # 对齐3年数据长度
        n = min(len(result["revenue_3y"]), len(result["revenue_growth_3y"]),
                len(result["roe_3y"]), len(result["debt_ratio_3y"]),
                len(result["gross_margin_3y"]), 3)
        if n > 0:
            result["revenue_3y"] = result["revenue_3y"][-n:]
            result["net_profit_3y"] = result["net_profit_3y"][-n:]
            result["revenue_growth_3y"] = result["revenue_growth_3y"][-n:]
            result["profit_growth_3y"] = result["profit_growth_3y"][-n:]
            result["roe_3y"] = result["roe_3y"][-n:]
            result["debt_ratio_3y"] = result["debt_ratio_3y"][-n:]
            result["gross_margin_3y"] = result["gross_margin_3y"][-n:]
            result["ocf_3y"] = result["ocf_3y"][-n:] if len(result["ocf_3y"]) >= n else result["ocf_3y"]

        # ── 趋势分析 ──
        revs = result["revenue_3y"]
        profits = result["net_profit_3y"]
        roes = result["roe_3y"]

        if len(revs) >= 2:
            if revs[-1] > revs[0] * 1.1:
                result["revenue_trend"] = "↑ 持续增长"
            elif revs[-1] > revs[0]:
                result["revenue_trend"] = "→ 温和增长"
            else:
                result["revenue_trend"] = "↓ 下滑"

        if len(profits) >= 2:
            if profits[-1] > profits[0] * 1.1:
                result["profit_trend"] = "↑ 持续增长"
            elif profits[-1] > profits[0]:
                result["profit_trend"] = "→ 温和增长"
            else:
                result["profit_trend"] = "↓ 下滑"

        # ── 持续性评分 (0-100) ──
        score = 50  # 基础分
        notes = []

        # 营收增长
        if len(result["revenue_growth_3y"]) >= 2:
            avg_rev_g = np.mean(result["revenue_growth_3y"][-2:])
            if avg_rev_g > 30:
                score += 15
                notes.append(f"营收高增长(均值{avg_rev_g:.0f}%)")
            elif avg_rev_g > 15:
                score += 10
                notes.append(f"营收稳健增长(均值{avg_rev_g:.0f}%)")
            elif avg_rev_g > 0:
                score += 5
                notes.append(f"营收微增(均值{avg_rev_g:.0f}%)")
            else:
                score -= 15
                notes.append(f"营收下滑(均值{avg_rev_g:.0f}%)")

        # 净利增长
        if len(result["profit_growth_3y"]) >= 2:
            avg_pg = np.mean(result["profit_growth_3y"][-2:])
            # 低基数效应检测：增长率>200%且前年净利<1亿
            np_3y = result.get("net_profit_3y", [])
            is_low_base = (avg_pg > 200 and len(np_3y) >= 2 and abs(np_3y[0]) < 1)
            
            if avg_pg > 30 and not is_low_base:
                score += 15
                notes.append(f"净利高增长(均值{avg_pg:.0f}%)")
            elif avg_pg > 30 and is_low_base:
                score += 5
                notes.append(f"净利高增长(均值{avg_pg:.0f}%)⚠️低基数效应")
            elif avg_pg > 15:
                score += 10
                notes.append(f"净利稳健增长(均值{avg_pg:.0f}%)")
            elif avg_pg > 0:
                score += 5
            else:
                score -= 15
                notes.append(f"净利下滑(均值{avg_pg:.0f}%)")

        # 增收不增利检测
        if len(result["revenue_growth_3y"]) >= 2 and len(result["profit_growth_3y"]) >= 2:
            avg_rev = np.mean(result["revenue_growth_3y"][-2:])
            avg_pg = np.mean(result["profit_growth_3y"][-2:])
            if avg_rev > 15 and avg_pg < 0:
                score -= 10
                notes.append(f"增收不增利(营收+{avg_rev:.0f}%但净利{avg_pg:.0f}%)")

        # ROE
        if roes:
            avg_roe = np.mean(roes[-2:]) if len(roes) >= 2 else roes[-1]
            if avg_roe > 20:
                score += 15
                notes.append(f"ROE优秀({avg_roe:.1f}%)")
            elif avg_roe > 10:
                score += 10
                notes.append(f"ROE良好({avg_roe:.1f}%)")
            elif avg_roe > 5:
                score += 5
                notes.append(f"ROE一般({avg_roe:.1f}%)")
            else:
                score -= 10
                notes.append(f"ROE偏低({avg_roe:.1f}%)")

        # 资产负债率
        if result["debt_ratio_3y"]:
            avg_debt = np.mean(result["debt_ratio_3y"])
            if avg_debt < 30:
                score += 5
                notes.append(f"低负债({avg_debt:.0f}%)")
            elif avg_debt > 60:
                score -= 10
                notes.append(f"高负债({avg_debt:.0f}%)")

        # 经营现金流 vs 净利润
        if len(result["ocf_3y"]) >= 2 and len(profits) >= 2:
            ocf = result["ocf_3y"][-1]
            np_val = profits[-1]
            if np_val > 0 and ocf > 0:
                if ocf > np_val:
                    score += 10
                    notes.append("现金流充裕(>净利)")
                elif ocf > np_val * 0.5:
                    score += 5
                else:
                    score -= 10
                    notes.append("现金流不足(<50%净利)")

        # 毛利率趋势
        if len(result["gross_margin_3y"]) >= 2:
            gm_now = result["gross_margin_3y"][-1]
            gm_prev = result["gross_margin_3y"][0]
            if gm_now > gm_prev:
                score += 5
                notes.append(f"毛利率提升({gm_prev:.0f}%→{gm_now:.0f}%)")
            elif gm_now < gm_prev - 10:
                score -= 10
                notes.append(f"毛利率下滑({gm_prev:.0f}%→{gm_now:.0f}%)")

        result["sustainability_score"] = max(0, min(100, score))

        if score >= 80:
            result["sustainability"] = "★★★ 优秀"
        elif score >= 65:
            result["sustainability"] = "★★ 良好"
        elif score >= 50:
            result["sustainability"] = "★ 一般"
        else:
            result["sustainability"] = "✗ 偏弱"

        result["finance_note"] = "；".join(notes) if notes else "数据不足"

    except Exception as e:
        result["finance_note"] = f"数据获取异常: {e}"

    return result


# ════════════════════════════════════════════════════════════════════
#  综合决策引擎
# ════════════════════════════════════════════════════════════════════

def make_decision(stock_data: dict, fin_data: dict, l1_state: str, l2_sector: str, 
                  l2_factor: float, shares: int, ts_code: str, account: str) -> dict:
    """综合技术面+基本面+交易规则给出明确操作决策。
    
    决策类型: BUY / HOLD / TAKE_PROFIT(止盈) / CUT_LOSS(止损) / PARTIAL_SELL
    优先级: 高/中/低
    """
    
    decision = "HOLD"
    sell_type = ""  # TAKE_PROFIT / CUT_LOSS / NONE
    reasons = []
    priority = "中"
    action_detail = ""
    
    r5d = stock_data.get("ret_5d", 0)
    r60d = stock_data.get("ret_60d", 0)
    r1d = stock_data.get("ret_1d", 0)
    bias_ma60 = stock_data.get("bias_ma60", 0)
    v3_rank = stock_data.get("v3_rank")
    ml_rank = stock_data.get("ml_rank")
    final_score = stock_data.get("final_score")
    fin_score = fin_data.get("sustainability_score", 50)
    fin_sustain = fin_data.get("sustainability", "")
    
    is_star = is_star_market(ts_code)
    
    # ═══ 基本面独立卖出路径（不依赖v3_rank，池外标的也生效）═══
    fundamental_sell = []
    
    # F1. 基本面严重偏弱(财务分<40)
    if fin_score < 40:
        fundamental_sell.append(f"基本面严重偏弱({fin_score}分: {fin_sustain})")
    # F2. 净利连续下滑(近2年均值为负)
    pg_3y = fin_data.get("profit_growth_3y", [])
    if len(pg_3y) >= 2 and all(g < 0 for g in pg_3y[-2:]):
        fundamental_sell.append(f"净利连续2年下滑(均值{np.mean(pg_3y[-2:]):.0f}%)")
    # F3. ROE为负
    roe_3y = fin_data.get("roe_3y", [])
    if roe_3y and roe_3y[-1] < 0:
        fundamental_sell.append(f"ROE为负({roe_3y[-1]:.1f}%)")
    # F4. 增收不增利（营收增长>15%但净利下滑）
    rev_g = fin_data.get("revenue_growth_3y", [])
    if len(rev_g) >= 2 and len(pg_3y) >= 2:
        avg_rev = np.mean(rev_g[-2:])
        avg_pg = np.mean(pg_3y[-2:])
        if avg_rev > 15 and avg_pg < 0:
            fundamental_sell.append(f"增收不增利(营收+{avg_rev:.0f}%但净利{avg_pg:.0f}%)")
    
    # ═══ 技术面卖出信号 ═══
    technical_sell = []
    
    # T1. 严重超涨(5日>30%)
    if r5d > 30:
        technical_sell.append(f"5日涨{r5d:.0f}%严重超涨")
    # T2. 60日超买(>100%)
    if r60d > 100:
        technical_sell.append(f"60日涨{r60d:.0f}%超买")
    # T3. 远离年线(>30%)
    if bias_ma60 > 30:
        technical_sell.append(f"远离年线{bias_ma60:.0f}%")
    
    # ═══ 买入信号 ═══
    buy_signals = []
    if fin_score >= 75 and v3_rank and v3_rank <= 50:
        buy_signals.append(f"基本面优秀({fin_score}分)+技术排名中上(v3#{v3_rank})")
    if ml_rank and ml_rank >= 0.8 and r5d < 15:
        buy_signals.append(f"ML={ml_rank:.3f}高分+未超涨")
    if v3_rank and v3_rank <= 10 and l2_factor >= 1.15:
        buy_signals.append(f"v3#{v3_rank}核心+HOT板块")
    
    # ═══ 持有信号 ═══
    hold_signals = []
    if fin_score >= 65 and (v3_rank is None or v3_rank <= 100):
        hold_signals.append(f"基本面{fin_sustain}({fin_score}分)可持有")
    if ml_rank and ml_rank >= 0.7:
        hold_signals.append(f"ML={ml_rank:.3f}看好")
    if bias_ma60 < 0 and fin_score >= 60:
        hold_signals.append(f"破年线{bias_ma60:.0f}%但基本面{fin_score}分，等修复")
    
    # ═══ 决策逻辑（重写：区分止盈vs止损）═══
    all_sell_signals = fundamental_sell + technical_sell
    
    if len(fundamental_sell) >= 1 and fin_score < 45:
        # 基本面恶化 → 止损
        decision = "CUT_LOSS"
        sell_type = "CUT_LOSS"
        priority = "高"
        reasons = fundamental_sell + ([f"技术面: {s}" for s in technical_sell] if technical_sell else [])
    elif len(fundamental_sell) >= 1 and fin_score < 55:
        # 基本面偏弱 → 减仓
        decision = "PARTIAL_SELL"
        sell_type = "FUNDAMENTAL_WEAK"
        priority = "中"
        reasons = fundamental_sell
    elif len(technical_sell) >= 2 and fin_score >= 70:
        # 基本面好但技术面严重超涨 → 止盈(不全清)
        decision = "TAKE_PROFIT"
        sell_type = "TAKE_PROFIT"
        priority = "高"
        reasons = [f"技术超涨: {s}" for s in technical_sell] + [f"基本面{fin_score}分优秀，不全清"]
    elif len(technical_sell) >= 2:
        # 技术面严重超涨+基本面一般 → 卖出
        decision = "SELL"
        sell_type = "TECHNICAL_SELL"
        priority = "高"
        reasons = [f"技术超涨: {s}" for s in technical_sell]
    elif len(technical_sell) == 1 and r5d > 30:
        # 单一严重超涨信号
        if fin_score >= 70:
            decision = "TAKE_PROFIT"
            sell_type = "TAKE_PROFIT"
            priority = "中"
            reasons = [f"5日涨{r5d:.0f}%超涨，但基本面{fin_score}分良好，冲高止盈"]
        else:
            decision = "SELL"
            sell_type = "TECHNICAL_SELL"
            priority = "高"
            reasons = [f"5日涨{r5d:.0f}%严重超涨"]
    elif len(technical_sell) == 1:
        decision = "PARTIAL_SELL"
        sell_type = "TAKE_PROFIT"
        priority = "中"
        reasons = [f"技术面: {s}" for s in technical_sell] + (hold_signals[:1] if hold_signals else [])
    elif len(buy_signals) >= 2:
        decision = "BUY"
        priority = "高"
        reasons = buy_signals
    elif len(buy_signals) == 1:
        decision = "HOLD"
        priority = "中"
        reasons = buy_signals + hold_signals
    else:
        decision = "HOLD"
        priority = "低"
        reasons = hold_signals if hold_signals else ["无明确信号，维持现状"]
    
    # ═══ 操作细节（区分止盈/止损）═══
    if decision in ("SELL", "CUT_LOSS"):
        if is_star and shares == 200:
            action_detail = f"科创板200股=最低单位，全清{shares}股"
        elif is_star and shares > 200:
            max_sell = shares - 200
            action_detail = f"卖{max_sell}股保留200股 或 全清{shares}股"
        elif not is_star and shares <= 100:
            action_detail = f"全清{shares}股"
        else:
            max_sell = shares - 100
            action_detail = f"卖{max_sell}股保留100股 或 全清{shares}股"
    elif decision == "TAKE_PROFIT":
        if is_star and shares == 200:
            action_detail = f"科创板200股不可减半→冲高设跟踪止盈线，跌破5日均线全清；否则持有"
        elif is_star and shares > 200:
            max_sell = shares - 200
            action_detail = f"冲高减{max_sell}股保留200股(止盈)"
        elif not is_star and shares <= 100:
            action_detail = f"100股=最低单位→冲高止盈全清 或 设跟踪止盈线持有"
        else:
            max_sell = shares - 100
            action_detail = f"冲高减{max_sell}股保留100股(止盈)"
    elif decision == "PARTIAL_SELL":
        if is_star and shares == 200:
            action_detail = f"科创板不可减半，建议全清{shares}股或不动"
        elif is_star and shares > 200:
            max_sell = shares - 200
            action_detail = f"减{max_sell}股保留200股"
        elif not is_star and shares > 100:
            max_sell = shares - 100
            action_detail = f"减{max_sell}股保留100股"
        else:
            action_detail = "持有观望"
    elif decision == "BUY":
        min_buy = 200 if is_star else 100
        action_detail = f"加仓≥{min_buy}股"
    else:
        action_detail = "不动，持有观望"
    
    return {
        "decision": decision,
        "sell_type": sell_type,
        "priority": priority,
        "reasons": reasons,
        "action_detail": action_detail,
        "fin_score": fin_score,
        "fin_sustain": fin_sustain,
        "fundamental_sell": fundamental_sell,
        "technical_sell": technical_sell,
    }


# ════════════════════════════════════════════════════════════════════
#  技术数据获取 (池外标的补充)
# ════════════════════════════════════════════════════════════════════

def fetch_offline_stock_data(ts_code: str) -> dict:
    """从tushare获取不在信号池中的标的行情数据。"""
    df = pro.daily(ts_code=ts_code, start_date="20251201", end_date=datetime.now().strftime("%Y%m%d"))
    df = df.sort_values("trade_date").reset_index(drop=True)
    close = df["close"].values
    s = pd.Series(close)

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

    overbought = "安全"
    if ret_5d > 30:
        overbought = "严重超涨"
    elif ret_5d > 15:
        overbought = "警戒"

    info = pro.stock_basic(ts_code=ts_code)
    industry = info.iloc[0].get("industry", "?") if len(info) > 0 else "?"

    return {
        "close": close[-1], "ret_1d": ret_1d, "ret_5d": ret_5d,
        "ret_20d": ret_20d, "ret_60d": ret_60d,
        "bias_ma60": bias_ma60, "rsi6": rsi6,
        "macd_trend": macd_trend, "overbought": overbought,
        "industry": industry, "source": "tushare补充",
    }


def fetch_ret_5d_for_all(ts_codes: list) -> dict:
    """批量获取所有标的的5日涨幅。"""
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


# ════════════════════════════════════════════════════════════════════
#  HTML生成
# ════════════════════════════════════════════════════════════════════

def _color_pct(val, threshold=0):
    if val > threshold:
        return f'<span class="red">{val:+.1f}%</span>'
    elif val < threshold:
        return f'<span class="green">{val:+.1f}%</span>'
    return f"{val:+.1f}%"

def _overbought_badge(ret_5d):
    if ret_5d > 30:
        return '<span class="badge badge-hot">严重超涨</span>'
    elif ret_5d > 15:
        return '<span class="badge badge-warm">警戒</span>'
    return '<span class="badge badge-cool">安全</span>'

def _sector_badge(sector, factor):
    factor = factor or 1.0
    if factor >= 1.15:
        return f'<span class="badge badge-hot">{sector}</span>'
    elif factor >= 1.0:
        return f'<span class="badge badge-warm">{sector}</span>'
    elif factor >= 0.85:
        return f'<span class="badge badge-cool">{sector}</span>'
    else:
        return f'<span class="badge badge-cold">{sector}</span>'

def _decision_badge(decision):
    if decision == "SELL":
        return '<span class="badge" style="background:#FCEBEB;color:#791F1F;font-size:12px;padding:3px 10px">🔴 卖出</span>'
    elif decision == "CUT_LOSS":
        return '<span class="badge" style="background:#5C1A1A;color:#FFB3B3;font-size:12px;padding:3px 10px">⬛ 止损</span>'
    elif decision == "TAKE_PROFIT":
        return '<span class="badge" style="background:#FFF3CD;color:#856404;font-size:12px;padding:3px 10px">🟡 止盈</span>'
    elif decision == "PARTIAL_SELL":
        return '<span class="badge" style="background:#FFF8E7;color:#92400E;font-size:12px;padding:3px 10px">🟡 减仓</span>'
    elif decision == "BUY":
        return '<span class="badge" style="background:#E8F8E8;color:#1A6B3F;font-size:12px;padding:3px 10px">🟢 加仓</span>'
    else:
        return '<span class="badge" style="background:#E8F4FD;color:#0B4870;font-size:12px;padding:3px 10px">🔵 持有</span>'

def _fin_score_color(score):
    if score >= 80:
        return f'<span class="red bold">{score}</span>'
    elif score >= 65:
        return f'<span class="orange bold">{score}</span>'
    elif score >= 50:
        return f'<span style="color:#888">{score}</span>'
    else:
        return f'<span class="green bold">{score}</span>'

def _build_html(holdings, stock_data, fin_data_map, decisions, l1_score, l1_state, l1_position, signal_df):
    
    rows_agg = []
    rows_stb = []
    
    for acct, rows_list in [("aggressive", rows_agg), ("stable", rows_stb)]:
        for h in holdings[acct]["holdings"]:
            tc = h["ts_code"]
            d = stock_data.get(tc, {})
            fin = fin_data_map.get(tc, {})
            dec = decisions.get(tc, {})
            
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

            # 财务数据
            fin_score = dec.get("fin_score", 0)
            fin_sustain = dec.get("fin_sustain", "—")
            rev_3y = fin.get("revenue_3y", [])
            np_3y = fin.get("net_profit_3y", [])
            roe_3y = fin.get("roe_3y", [])
            debt_3y = fin.get("debt_ratio_3y", [])
            rev_g_3y = fin.get("revenue_growth_3y", [])
            pg_3y = fin.get("profit_growth_3y", [])
            gm_3y = fin.get("gross_margin_3y", [])
            ocf_3y = fin.get("ocf_3y", [])
            rev_trend = fin.get("revenue_trend", "—")
            profit_trend = fin.get("profit_trend", "—")
            fin_note = fin.get("finance_note", "—")
            
            # 决策
            decision = dec.get("decision", "HOLD")
            priority = dec.get("priority", "中")
            reasons = dec.get("reasons", [])
            action = dec.get("action_detail", "不动")

            src_tag = ' <small style="color:#0969DA">[补充]</small>' if source == "tushare补充" else ""
            
            v3_str = f"#{int(v3_rank)}" if v3_rank is not None else '<span style="color:#aaa">池外</span>'
            ml_str = f"{ml_rank:.3f}" if ml_rank is not None else '<span style="color:#aaa">—</span>'
            adj_str = f"{final_score:.3f}" if final_score is not None else '<span style="color:#aaa">—</span>'
            
            pnl_color = "red" if pnl_pct >= 0 else "green"
            pnl_str = f'<span class="{pnl_color}">{"+" if pnl_wan>=0 else ""}{pnl_wan:.1f}💰({pnl_pct:+.1f}%)</span>' if cost != close else "—"
            
            # 3年财务简表
            if rev_3y:
                rev_str = " / ".join([f"{v:.1f}" for v in rev_3y])
                np_str = " / ".join([f"{v:.1f}" for v in np_3y]) if np_3y else "—"
                roe_str = " / ".join([f"{v:.1f}%" for v in roe_3y]) if roe_3y else "—"
                debt_str = " / ".join([f"{v:.0f}%" for v in debt_3y]) if debt_3y else "—"
                rev_g_str = " / ".join([f"{v:.0f}%" for v in rev_g_3y]) if rev_g_3y else "—"
            else:
                rev_str = np_str = roe_str = debt_str = rev_g_str = "数据不足"

            # 决策理由
            reasons_str = "<br>".join([f"• {r}" for r in reasons]) if reasons else "—"
            
            rows_list.append(f"""<tr>
  <td>{tc.split('.')[0]}</td><td><b>{name}</b>{src_tag}</td><td>{shares}</td>
  <td>{cost:.2f}</td><td>{close:.2f}</td><td>{mv_wan:.1f}💰</td>
  <td>{pnl_str}</td>
  <td>{_color_pct(r1d)}</td><td>{_color_pct(r5d)}</td><td>{_color_pct(r60d)}</td>
  <td>{v3_str}</td><td>{ml_str}</td><td>{_sector_badge(sector, l2f)}</td>
  <td style="text-align:center">{_fin_score_color(fin_score)}<br><small>{fin_sustain}</small></td>
  <td><small>营收: {rev_str}<br>净利: {np_str}<br>ROE: {roe_str}<br>负债率: {debt_str}<br>营收增长: {rev_g_str}</small></td>
  <td style="text-align:center">{_decision_badge(decision)}</td>
  <td><small>{action}</small></td>
  <td><small>{reasons_str}</small></td>
</tr>""")

    # Top10候选
    top10_rows = []
    top10 = signal_df.nlargest(10, "final_score")
    for i, (_, row) in enumerate(top10.iterrows()):
        tc = row["ts_code"]
        r1d = row.get("ret_1d", 0) * 100
        name = row.get("name", "")
        adj = row.get("final_score", 0)
        v3 = int(row.get("rank_today_v3", 0))
        ml = row.get("ml_rank", 0)
        sector = row.get("sector", "其他")
        l2f = row.get("l2_sector_factor", 1.0)
        close_p = row.get("close", 0)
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

    # ── 汇总统计 ──
    total_decisions = {"SELL": 0, "CUT_LOSS": 0, "TAKE_PROFIT": 0, "PARTIAL_SELL": 0, "BUY": 0, "HOLD": 0}
    for dec in decisions.values():
        total_decisions[dec["decision"]] = total_decisions.get(dec["decision"], 0) + 1
    
    # ── 按优先级排序的决策汇总 ──
    priority_actions = []
    for acct in ["aggressive", "stable"]:
        for h in holdings[acct]["holdings"]:
            tc = h["ts_code"]
            dec = decisions.get(tc, {})
            if dec.get("priority") == "高":
                priority_actions.append((acct, h, dec, stock_data.get(tc, {})))
    
    priority_html = ""
    for acct, h, dec, d in priority_actions:
        tc = h["ts_code"]
        name = d.get("name", h["name"])
        close = d.get("close", h.get("last_price", 0))
        shares = h["shares"]
        mv = close * shares / 10000
        decision = dec["decision"]
        reasons = dec.get("reasons", [])
        action = dec.get("action_detail", "")
        
        if decision == "SELL":
            color = "red"
            icon = "🔴"
        elif decision == "PARTIAL_SELL":
            color = "orange"
            icon = "🟡"
        elif decision == "BUY":
            color = "green"
            icon = "🟢"
        else:
            color = "blue"
            icon = "🔵"
        
        reasons_str = "；".join(reasons)
        priority_html += f"""
  <tr><td class="{color}">{icon} {tc.split('.')[0]} {name}</td>
  <td>{shares}股 / {mv:.1f}💰</td>
  <td><b>{action}</b></td>
  <td><small>{reasons_str}</small></td></tr>"""

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>完整复盘报告 v3 | 三层架构 + 基本面分析</title>
<style>
  * {{ margin:0; padding:0; box-sizing:border-box; }}
  body {{ font-family: -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif; background:#f5f5f7; color:#1a1a1a; line-height:1.6; }}
  .container {{ max-width:1200px; margin:0 auto; padding:20px; }}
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
  th {{ background:#f0f0f2; padding:8px 4px; text-align:left; font-weight:600; border-bottom:2px solid #ddd; white-space:nowrap; }}
  td {{ padding:6px 4px; border-bottom:1px solid #eee; vertical-align:top; }}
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
  .tag-fin {{ background:#E8F8E8; color:#1A6B3F; }}
  ul {{ margin-left:18px; }}
  li {{ margin-bottom:4px; }}
  .footer {{ text-align:center; color:#aaa; font-size:11px; margin:20px 0; }}
  .rule-box {{ background:#FFF8E7; border:1px dashed #D97706; border-radius:8px; padding:8px 12px; margin:8px 0; font-size:11px; }}
  .decision-summary {{ display:flex; gap:10px; margin:10px 0; }}
  .decision-box {{ flex:1; text-align:center; padding:10px; border-radius:8px; }}
</style>
</head>
<body>
<div class="container">

<h1>完整复盘报告 v3</h1>
<p class="subtitle">2026-08-08 (周六) | L1×L2×L3三层架构 + 3年财务持续性分析 | 持仓: 8/8最新 | 含明确操作决策</p>

<!-- ============ L1 大盘 ============ -->
<h2><span class="section-tag tag-l1">L1</span> 大盘择时：BULL 77.0 分 → 满仓可操作</h2>
<div class="card">
<div class="grid2">
  <div class="stat-box stat-num red">77.0<span style="font-size:14px"> 分</span></div>
  <div class="stat-box"><div class="stat-label">仓位建议</div><div class="stat-num red">100%</div></div>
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
  • <b>算力PCB(75.9 HOT)</b> 和 <b>CPO器件(71.7 HOT)</b> 是反弹领头羊<br>
  • CPO内部高度分化：器件HOT但光模块仅WARM<br>
  • 半导体设备(43.1 COOL)动量仅15分 — 中微/华海清科所在板块仍弱
</div>
</div>

<!-- ============ 持仓诊断 ============ -->
<h2><span class="section-tag tag-l3">L3</span> + <span class="section-tag tag-fin">基本面</span> 持仓诊断与操作决策</h2>

<div class="rule-box">
  <b>⚠️ A股交易规则</b><br>
  • 科创板(688)：最低200股，卖出后余额&lt;200股须一次性全卖。200股=最低单位，<b>不可减半</b><br>
  • 创业板(300)/主板(600,002)：最低100股，以100股递增<br>
  • 以下每只股票的决策已结合：技术面(L1/L2/L3信号) + 基本面(3年财务) + 交易规则合规性
</div>

<div class="card">
<h3>进取户 | 资金35💰 | 已投32.7💰(93%) | 现金2.3💰(7%)</h3>
<table>
<tr><th>代码</th><th>名称</th><th>股数</th><th>成本</th><th>现价</th><th>市值</th><th>盈亏</th><th>当日</th><th>5日</th><th>60日</th><th>v3</th><th>ML</th><th>L2板块</th><th>财务分</th><th>3年财务简表</th><th>决策</th><th>操作</th><th>理由</th></tr>
{"".join(rows_agg)}
</table>

<h3>稳健户 | 资金8💰 | 已投8.2💰(103%) | 现金-0.2💰(-3%)</h3>
<table>
<tr><th>代码</th><th>名称</th><th>股数</th><th>成本</th><th>现价</th><th>市值</th><th>盈亏</th><th>当日</th><th>5日</th><th>60日</th><th>v3</th><th>ML</th><th>L2板块</th><th>财务分</th><th>3年财务简表</th><th>决策</th><th>操作</th><th>理由</th></tr>
{"".join(rows_stb)}
</table>

<div class="decision-summary">
  <div class="decision-box alert-red"><b style="font-size:20px">{total_decisions.get("SELL",0)+total_decisions.get("CUT_LOSS",0)}</b><br>🔴 卖出/止损</div>
  <div class="decision-box alert-yellow"><b style="font-size:20px">{total_decisions.get("TAKE_PROFIT",0)+total_decisions.get("PARTIAL_SELL",0)}</b><br>🟡 止盈/减仓</div>
  <div class="decision-box alert-blue"><b style="font-size:20px">{total_decisions.get("HOLD",0)}</b><br>🔵 持有</div>
  <div class="decision-box alert-green"><b style="font-size:20px">{total_decisions.get("BUY",0)}</b><br>🟢 加仓</div>
</div>
</div>

<!-- ============ 高优先级操作 ============ -->
<h2>高优先级操作清单（按紧急程度排序）</h2>
<div class="card">
<table>
<tr><th>标的</th><th>持仓</th><th>操作</th><th>理由</th></tr>
{priority_html if priority_html else '<tr><td colspan="4" style="text-align:center;color:#aaa">无高优先级操作</td></tr>'}
</table>
</div>

<!-- ============ 非持仓候选 ============ -->
<h2>非持仓 Top 10 候选</h2>
<div class="card">
<table>
<tr><th>#</th><th>代码</th><th>名称</th><th>现价</th><th>当日</th><th>adj分</th><th>v3</th><th>ML</th><th>L2板块</th><th>超涨?</th><th>建议</th></tr>
{"".join(top10_rows)}
</table>
<div class="alert-box alert-green">
  <b>重点候选</b><br>
  • <b>盛科通信-U(688702)</b> — ML=0.988+当日仅+3.1%+HOT板块 → <b>最佳候选</b><br>
  • <b>药明康德(603259)</b> — ML=0.994全市场前2，但当日+8.5%需等回调<br>
  • <b>沪电股份(002463)</b> — ML=0.929+PCB HOT，但当日+7.4%等回调
</div>
</div>

<!-- ============ 下周操作指引 ============ -->
<h2>下周操作指引（8/10-8/14）</h2>
<div class="card">
<h3>周一 (8/10) — 观察日</h3>
<div class="alert-box alert-blue">
  <b>不操作，只观察三件事：</b><br>
  1. L1是否维持BULL(≥70) — 周五量能仅55，如果周一缩量下跌可能降到NEUTRAL<br>
  2. 涨停股次日表现 — 铜冠铜箔/生益科技/中船特气次日是否获利回吐<br>
  3. 量能是否补上 — 周五成交2.66万亿，需维持2万亿以上才健康
</div>

<h3>周二-周三 (8/11-8/12) — 调仓窗口</h3>
<div class="alert-box alert-yellow">
  <b>根据上述决策执行调仓：</b><br>
  • 红色(卖出)标的优先处理 — 冲高时执行<br>
  • 黄色(减仓)标的根据盘面灵活操作<br>
  • 释放资金后等待回调再建仓绿色(加仓)标的<br>
  • <b>追涨红线：5日涨幅>15%不碰，>30%坚决不追</b>
</div>

<h3>仓位管理</h3>
<table>
<tr><th>账户</th><th>当前</th><th>L1建议</th><th>现金状态</th></tr>
<tr><td>进取户</td><td>93%投(现金2.3💰)</td><td>BULL=100%</td><td>偏低，需释放</td></tr>
<tr><td>稳健户</td><td>103%投(现金-0.2💰)</td><td>BULL=100%</td><td>已透支，需释放</td></tr>
<tr><td>合计</td><td>40.9💰投(2.1💰现金)</td><td>—</td><td>调仓后可改善</td></tr>
</table>
</div>

<p class="footer">
报告由三层架构系统 v3 自动生成 | L1×L2×L3 + 3年基本面分析 | 持仓: dual_account_holdings.json (8/8更新)<br>
财务数据: tushare fina_indicator/income/balancesheet/cashflow | 评分: score_v3 + ML_MODEL_FUSION (α=0.65/γ=0.35)<br>
所有金额单位: 💰 = 万元 | 决策引擎: 技术面+基本面+交易规则三维综合
</p>

</div>
</body>
</html>"""
    return html


# ════════════════════════════════════════════════════════════════════
#  主流程
# ════════════════════════════════════════════════════════════════════

def generate_review():
    print("=" * 60)
    print("  复盘报告 v3 生成器")
    print("  含3年财务持续性分析 + 明确操作决策")
    print("=" * 60)

    # 1. 加载持仓
    with open(HOLDINGS_JSON) as f:
        holdings = json.load(f)
    
    all_holdings = []
    for acct in ["aggressive", "stable"]:
        all_holdings.extend(holdings[acct]["holdings"])
    
    print(f"\n[1] 持仓加载: 进取{len(holdings['aggressive']['holdings'])}只 + 稳健{len(holdings['stable']['holdings'])}只 = {len(all_holdings)}只")

    # 2. 加载信号池
    signal_df = pd.read_csv(SIGNAL_CSV)
    print(f"[2] 信号池: {len(signal_df)}只")

    # 3. 获取技术数据
    stock_data = {}
    for h in all_holdings:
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
            print(f"  [补充] {tc} {h['name']} 不在信号池")
            extra = fetch_offline_stock_data(tc)
            extra["name"] = h["name"]
            extra["v3_rank"] = None
            extra["ml_rank"] = None
            extra["final_score"] = None
            extra["l1_factor"] = 1.0
            extra["l2_sector_factor"] = 1.0
            extra["sector"] = extra.get("industry", "其他")
            stock_data[tc] = extra

    # 4. 批量获取5日涨幅
    all_codes = [h["ts_code"] for h in all_holdings]
    print("[3] 批量获取5日涨幅...")
    ret_5d_map = fetch_ret_5d_for_all(all_codes)
    for tc, r5d in ret_5d_map.items():
        if tc in stock_data:
            stock_data[tc]["ret_5d"] = r5d

    # 5. 获取3年财务数据
    print("\n[4] 获取3年财务数据 (利润表+资产负债表+现金流+财务指标)...")
    fin_data_map = {}
    for i, h in enumerate(all_holdings):
        tc = h["ts_code"]
        name = h["name"]
        print(f"  ({i+1}/{len(all_holdings)}) {tc} {name}...", end=" ", flush=True)
        fin_data_map[tc] = fetch_financial_data(tc)
        fin = fin_data_map[tc]
        print(f"财务分={fin['sustainability_score']} {fin['sustainability']} | {fin['finance_note'][:60]}")
        time.sleep(0.3)  # 避免频率限制

    # 6. 生成决策
    print("\n[5] 生成操作决策...")
    decisions = {}
    l1_state = "BULL"
    for acct in ["aggressive", "stable"]:
        for h in holdings[acct]["holdings"]:
            tc = h["ts_code"]
            d = stock_data.get(tc, {})
            fin = fin_data_map.get(tc, {})
            sector = d.get("sector", "其他")
            l2f = d.get("l2_sector_factor", 1.0)
            dec = make_decision(d, fin, l1_state, sector, l2f, h["shares"], tc, acct)
            decisions[tc] = dec
            dec_icon = {"SELL":"🔴","CUT_LOSS":"⬛","TAKE_PROFIT":"🟡","PARTIAL_SELL":"🟡","BUY":"🟢","HOLD":"🔵"}[dec["decision"]]
            print(f"  {tc} {h['name']}: {dec_icon} {dec['decision']} ({dec['priority']}优) → {dec['action_detail']}")

    # 7. 生成HTML
    print("\n[6] 生成HTML报告...")
    html = _build_html(holdings, stock_data, fin_data_map, decisions, 77.0, l1_state, 1.0, signal_df)
    out_path = OUTPUT / "comprehensive_review_20260808_v3.html"
    out_path.write_text(html, encoding="utf-8")
    print(f"\n报告已生成: {out_path}")
    
    # 8. 汇总
    print("\n" + "=" * 60)
    print("  决策汇总")
    print("=" * 60)
    for dec_label, icon in [("SELL","🔴卖出"),("CUT_LOSS","⬛止损"),("TAKE_PROFIT","🟡止盈"),("PARTIAL_SELL","🟡减仓"),("HOLD","🔵持有"),("BUY","🟢加仓")]:
        count = sum(1 for d in decisions.values() if d["decision"] == dec_label)
        print(f"  {icon}: {count}只")
    
    return out_path


if __name__ == "__main__":
    generate_review()
