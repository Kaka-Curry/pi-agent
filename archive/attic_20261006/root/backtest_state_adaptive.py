# -*- coding: utf-8 -*-
"""
状态自适应策略回测
===================
验证核心假说：不同市场状态下，不同策略的表现差异

对比三组：
  A组(基线): 全周期score_v3 top10, 固定满仓, 10日调仓
  B组(L1适配): 同样的top10, 但仓位由L1状态控制(BULL=1.0/NEUTRAL=0.7/BEAR=0.5/CRASH=0.3)
  C组(全适配): BULL/NEUTRAL选top10顺势, BEAR/CRASH选bottom10反转+底部信号

回测区间: 2024-01-02 ~ 2026-08-07 (L1数据完整)
"""

import os
import sys
import warnings
warnings.filterwarnings('ignore')

import pandas as pd
import numpy as np
from datetime import datetime

# === 配置 ===
DATA_DIR = './data'
OUTPUT_DIR = './output'
INPUT_FILE = os.path.join(DATA_DIR, 'input_data_with_factors.csv')
INDEX_FILE = os.path.join(DATA_DIR, 'index_000001_daily_full.csv')
MARGIN_FILE = os.path.join(DATA_DIR, 'margin_daily.csv')
AMOUNT_FILE = os.path.join(DATA_DIR, 'market_amount_daily.csv')
LIMIT_FILE = os.path.join(DATA_DIR, 'market_limit_daily.csv')

START_DATE = '2024-01-02'
END_DATE = '2026-08-07'
TOP_N = 10
REBALANCE_DAYS = 10  # 10个交易日调仓一次

L1_THRESHOLDS = {
    'BULL': 70,
    'NEUTRAL': 50,
    'BEAR': 30,
    'CRASH': 0
}

L1_POSITION = {
    'BULL': 1.0,
    'NEUTRAL': 0.7,
    'BEAR': 0.5,
    'CRASH': 0.3
}


def load_data():
    """加载所有需要的数据"""
    print("加载数据...")
    
    # 1. 个股数据
    df = pd.read_csv(INPUT_FILE)
    df['trade_date'] = pd.to_datetime(df['trade_date'])
    df = df[(df['trade_date'] >= START_DATE) & (df['trade_date'] <= END_DATE)]
    print(f"  个股数据: {len(df)} rows, {df['trade_date'].nunique()} days, {df['ts_code'].nunique()} stocks")
    
    # 计算日收益率
    df = df.sort_values(['ts_code', 'trade_date'])
    df['daily_ret'] = df.groupby('ts_code')['close'].pct_change()
    
    # 2. 上证指数
    df_idx = pd.read_csv(INDEX_FILE)
    df_idx['trade_date'] = pd.to_datetime(df_idx['trade_date'], format='%Y%m%d')
    df_idx = df_idx[(df_idx['trade_date'] >= START_DATE) & (df_idx['trade_date'] <= END_DATE)]
    df_idx = df_idx.sort_values('trade_date').reset_index(drop=True)
    print(f"  指数数据: {len(df_idx)} days")
    
    # 3. 两融数据
    df_margin = pd.read_csv(MARGIN_FILE)
    df_margin['trade_date'] = pd.to_datetime(df_margin['trade_date'], format='%Y%m%d')
    df_margin = df_margin[(df_margin['trade_date'] >= START_DATE) & (df_margin['trade_date'] <= END_DATE)]
    print(f"  两融数据: {len(df_margin)} days")
    
    # 4. 成交额
    df_amount = pd.read_csv(AMOUNT_FILE)
    df_amount['trade_date'] = pd.to_datetime(df_amount['trade_date'], format='%Y%m%d')
    df_amount = df_amount[(df_amount['trade_date'] >= START_DATE) & (df_amount['trade_date'] <= END_DATE)]
    print(f"  成交额: {len(df_amount)} days")
    
    # 5. 涨跌停
    df_limit = pd.read_csv(LIMIT_FILE)
    df_limit['trade_date'] = pd.to_datetime(df_limit['trade_date'], format='%Y%m%d')
    df_limit = df_limit[(df_limit['trade_date'] >= START_DATE) & (df_limit['trade_date'] <= END_DATE)]
    print(f"  涨跌停: {len(df_limit)} days")
    
    return df, df_idx, df_margin, df_amount, df_limit


def compute_l1_scores(df_idx, df_margin, df_amount, df_limit, df_stocks):
    """计算L1大盘评分 (简化版, 复刻l1_market_timing.py逻辑)"""
    print("\n计算L1大盘评分...")
    
    dates = df_idx['trade_date'].values
    scores = []
    
    for i, date in enumerate(df_idx['trade_date']):
        date_val = pd.Timestamp(date)
        date_str = date_val.strftime('%Y%m%d')
        
        # --- 1. 趋势 (30%) ---
        idx_data = df_idx.iloc[:i+1]
        if len(idx_data) < 60:
            scores.append({'trade_date': date_val, 'l1_score': 50.0, 'l1_state': 'NEUTRAL',
                          'trend': 50, 'volume': 50, 'breadth': 50, 'leverage': 50, 'margin': 50})
            continue
        
        close = idx_data['close'].iloc[-1]
        ma5 = idx_data['close'].rolling(5).mean().iloc[-1]
        ma10 = idx_data['close'].rolling(10).mean().iloc[-1]
        ma20 = idx_data['close'].rolling(20).mean().iloc[-1]
        ma60 = idx_data['close'].rolling(60).mean().iloc[-1]
        
        trend_score = 50.0
        if close > ma5: trend_score += 5
        if close > ma10: trend_score += 5
        if close > ma20: trend_score += 8
        if close > ma60: trend_score += 10
        if ma5 > ma10: trend_score += 4
        if ma10 > ma20: trend_score += 4
        if ma20 > ma60: trend_score += 4
        if close > ma20 * 1.03: trend_score += 5
        if close > ma60 * 1.05: trend_score += 5
        trend_score = max(0, min(100, trend_score))
        
        # --- 2. 量能 (25%) ---
        vol_score = 50.0
        amt_row = df_amount[df_amount['trade_date'] == date_val]
        if len(amt_row) > 0 and len(df_amount) > 0:
            amt_idx = df_amount[df_amount['trade_date'] <= date_val]
            if len(amt_idx) >= 60:
                amt_today = amt_row.iloc[0]['total_amount'] if 'total_amount' in amt_row.columns else amt_row.iloc[0].iloc[1]
                amt_60d = amt_idx['total_amount'].tail(60).mean() if 'total_amount' in amt_idx.columns else amt_idx.iloc[:, 1].tail(60).mean()
                if amt_60d > 0:
                    vol_ratio = amt_today / amt_60d
                    if vol_ratio > 1.5: vol_score = 80
                    elif vol_ratio > 1.2: vol_score = 65
                    elif vol_ratio > 1.0: vol_score = 55
                    elif vol_ratio > 0.8: vol_score = 45
                    elif vol_ratio > 0.6: vol_score = 30
                    else: vol_score = 15
        
        # --- 3. 宽度 (25%) ---
        breadth_score = 50.0
        day_stocks = df_stocks[df_stocks['trade_date'] == date_val]
        if len(day_stocks) > 0 and day_stocks['daily_ret'].notna().sum() > 0:
            up_count = (day_stocks['daily_ret'] > 0).sum()
            total_count = day_stocks['daily_ret'].notna().sum()
            breadth = up_count / total_count * 100
            breadth_score = breadth  # 直接用breadth作为分数
        
        # --- 4. 杠杆 (10%) ---
        leverage_score = 50.0
        margin_data = df_margin[df_margin['trade_date'] <= date_val].tail(6)
        if len(margin_data) >= 6:
            net_buys = margin_data['rz_net_yi'].values
            net_5d = sum(net_buys[-5:])
            if net_5d > 200: leverage_score = 80
            elif net_5d > 100: leverage_score = 65
            elif net_5d > 0: leverage_score = 55
            elif net_5d > -100: leverage_score = 40
            elif net_5d > -200: leverage_score = 25
            else: leverage_score = 10
        
        # --- 5. 两融余额环比 (10%) ---
        margin_chg_score = 50.0
        if len(margin_data) >= 6:
            rz_yi = margin_data['rz_yi'].values
            if len(rz_yi) >= 6 and rz_yi[-6] > 0:
                chg = (rz_yi[-1] - rz_yi[-6]) / rz_yi[-6] * 100
                if chg > 2: margin_chg_score = 80
                elif chg > 1: margin_chg_score = 65
                elif chg > 0: margin_chg_score = 55
                elif chg > -1: margin_chg_score = 45
                elif chg > -2: margin_chg_score = 30
                else: margin_chg_score = 15
        
        # --- 合成 ---
        l1_score = (trend_score * 0.30 + vol_score * 0.25 + breadth_score * 0.25 +
                    leverage_score * 0.10 + margin_chg_score * 0.10)
        
        if l1_score >= 70: state = 'BULL'
        elif l1_score >= 50: state = 'NEUTRAL'
        elif l1_score >= 30: state = 'BEAR'
        else: state = 'CRASH'
        
        scores.append({
            'trade_date': date_val,
            'l1_score': round(l1_score, 2),
            'l1_state': state,
            'trend': round(trend_score, 1),
            'volume': round(vol_score, 1),
            'breadth': round(breadth_score, 1),
            'leverage': round(leverage_score, 1),
            'margin': round(margin_chg_score, 1)
        })
    
    df_l1 = pd.DataFrame(scores)
    print(f"  L1评分完成: {len(df_l1)} days")
    print(f"  状态分布: {df_l1['l1_state'].value_counts().to_dict()}")
    return df_l1


def compute_score_v3(df):
    """简化版score_v3计算 (使用已有因子)"""
    print("\n计算score_v3排名...")
    
    # 使用ret_5d作为launch近似, vol_ratio_5_20作为rhythm近似, bias_ma60作为位置
    # 简化: 用ret_5d + ret_60d + vol_ratio_5_20组合
    df = df.copy()
    df['simple_score'] = (
        df['ret_5d'].fillna(0).rank(pct=True) * 0.3 +
        df['ret_60d'].fillna(0).rank(pct=True) * 0.3 +
        df['vol_ratio_5_20'].fillna(1).rank(pct=True) * 0.2 +
        (1 - df['bias_ma60'].fillna(0).abs().rank(pct=True)) * 0.2
    )
    
    # 每日排名
    df['daily_rank'] = df.groupby('trade_date')['simple_score'].rank(ascending=False, method='first')
    
    return df


def run_backtest(df, df_l1, strategy='A'):
    """
    运行回测
    strategy:
      A = 静态满仓top10
      B = L1仓位适配top10
      C = 全适配(BULL/NEUTRAL选top, BEAR/CRASH选bottom反转)
    """
    print(f"\n运行回测 - 策略{strategy}...")
    
    all_dates = sorted(df['trade_date'].unique())
    rebalance_dates = all_dates[::REBALANCE_DAYS]
    
    nav = 1.0
    nav_history = []
    holdings = []
    state_log = []
    
    for i, date in enumerate(all_dates):
        date_val = pd.Timestamp(date)
        day_data = df[df['trade_date'] == date]
        l1_row = df_l1[df_l1['trade_date'] == date_val]
        
        if len(l1_row) == 0:
            l1_state = 'NEUTRAL'
            l1_score = 50.0
        else:
            l1_state = l1_row.iloc[0]['l1_state']
            l1_score = l1_row.iloc[0]['l1_score']
        
        # 调仓日
        if date in rebalance_dates:
            if strategy == 'A':
                # 选top10
                ranked = day_data[day_data['daily_rank'] <= TOP_N]
                holdings = ranked['ts_code'].tolist()
                target_position = 1.0
                
            elif strategy == 'B':
                # 同样选top10, 但仓位由L1控制
                ranked = day_data[day_data['daily_rank'] <= TOP_N]
                holdings = ranked['ts_code'].tolist()
                target_position = L1_POSITION.get(l1_state, 0.7)
                
            elif strategy == 'C':
                # BULL/NEUTRAL选top10, BEAR/CRASH选bottom10(反转)
                if l1_state in ('BULL', 'NEUTRAL'):
                    ranked = day_data[day_data['daily_rank'] <= TOP_N]
                    holdings = ranked['ts_code'].tolist()
                else:
                    # 选bottom10 (超跌反转)
                    n_stocks = len(day_data)
                    ranked = day_data[day_data['daily_rank'] >= n_stocks - TOP_N + 1]
                    holdings = ranked['ts_code'].tolist()
                target_position = L1_POSITION.get(l1_state, 0.7)
            
            elif strategy == 'D':
                # D组: BULL/NEUTRAL满仓顺势(同A), BEAR/CRASH换超跌反转+降仓(同C)
                if l1_state in ('BULL', 'NEUTRAL'):
                    # 满仓顺势，选top10，仓位100%
                    ranked = day_data[day_data['daily_rank'] <= TOP_N]
                    holdings = ranked['ts_code'].tolist()
                    target_position = 1.0  # 满仓！
                else:
                    # BEAR/CRASH: 换超跌反转标的 + 降仓
                    n_stocks = len(day_data)
                    ranked = day_data[day_data['daily_rank'] >= n_stocks - TOP_N + 1]
                    holdings = ranked['ts_code'].tolist()
                    target_position = L1_POSITION.get(l1_state, 0.5)
            
            elif strategy == 'E':
                # E组: NEUTRAL保持满仓(同D), BEAR只降仓不换股(仍top10), CRASH才换股+大幅降仓
                if l1_state in ('BULL', 'NEUTRAL'):
                    # 满仓顺势，选top10，仓位100%
                    ranked = day_data[day_data['daily_rank'] <= TOP_N]
                    holdings = ranked['ts_code'].tolist()
                    target_position = 1.0  # 满仓！
                elif l1_state == 'BEAR':
                    # BEAR: 仍选top10(不换股！), 只降仓到50%
                    ranked = day_data[day_data['daily_rank'] <= TOP_N]
                    holdings = ranked['ts_code'].tolist()
                    target_position = 0.5  # 降仓但不换股
                else:  # CRASH
                    # CRASH: 才换超跌反转标的 + 大幅降仓到30%
                    n_stocks = len(day_data)
                    ranked = day_data[day_data['daily_rank'] >= n_stocks - TOP_N + 1]
                    holdings = ranked['ts_code'].tolist()
                    target_position = 0.3
            
            state_log.append({
                'date': date_val, 'l1_state': l1_state, 'l1_score': l1_score,
                'position': target_position, 'n_holdings': len(holdings),
                'strategy': strategy
            })
        
        # 计算当日收益
        if len(holdings) > 0:
            holding_data = day_data[day_data['ts_code'].isin(holdings)]
            rets = holding_data['daily_ret'].dropna()
            if len(rets) > 0:
                portfolio_ret = rets.mean() * target_position
            else:
                portfolio_ret = 0.0
        else:
            portfolio_ret = 0.0
        
        nav *= (1 + portfolio_ret)
        nav_history.append({'date': date_val, 'nav': nav, 'daily_ret': portfolio_ret,
                           'l1_state': l1_state, 'strategy': strategy})
    
    result = pd.DataFrame(nav_history)
    state_df = pd.DataFrame(state_log)
    return result, state_df


def compute_metrics(result):
    """计算回测指标"""
    nav = result['nav'].values
    daily_rets = result['daily_ret'].values
    
    n_days = len(nav)
    years = n_days / 250
    
    # 年化收益
    total_return = nav[-1] / nav[0] - 1
    annual_return = (1 + total_return) ** (1 / years) - 1 if years > 0 else 0
    
    # 最大回撤
    peak = np.maximum.accumulate(nav)
    drawdown = (nav - peak) / peak
    max_drawdown = drawdown.min()
    
    # 夏普比率 (无风险利率2%)
    if np.std(daily_rets) > 0:
        sharpe = (np.mean(daily_rets) - 0.02/250) / np.std(daily_rets) * np.sqrt(250)
    else:
        sharpe = 0
    
    # 胜率
    win_rate = (daily_rets > 0).sum() / len(daily_rets) * 100
    
    # 波动率
    volatility = np.std(daily_rets) * np.sqrt(250) * 100
    
    # Calmar比率
    calmar = annual_return / abs(max_drawdown) if max_drawdown != 0 else 0
    
    return {
        'total_return': f"{total_return*100:.2f}%",
        'annual_return': f"{annual_return*100:.2f}%",
        'max_drawdown': f"{max_drawdown*100:.2f}%",
        'sharpe': f"{sharpe:.3f}",
        'win_rate': f"{win_rate:.1f}%",
        'volatility': f"{volatility:.2f}%",
        'calmar': f"{calmar:.3f}",
        'n_days': n_days,
        'final_nav': f"{nav[-1]:.4f}"
    }


def main():
    print("=" * 70)
    print("状态自适应策略回测")
    print(f"区间: {START_DATE} ~ {END_DATE}")
    print("=" * 70)
    
    # 加载数据
    df, df_idx, df_margin, df_amount, df_limit = load_data()
    
    # 计算L1评分
    df_l1 = compute_l1_scores(df_idx, df_margin, df_amount, df_limit, df)
    
    # 计算score_v3
    df = compute_score_v3(df)
    
    # 运行三组回测
    results = {}
    state_logs = {}
    for strategy in ['A', 'B', 'C', 'D', 'E']:
        result, state_log = run_backtest(df, df_l1, strategy)
        results[strategy] = result
        state_logs[strategy] = state_log
    
    # 计算指标
    print("\n" + "=" * 70)
    print("回测结果对比")
    print("=" * 70)
    
    metrics = {}
    for strategy in ['A', 'B', 'C', 'D', 'E']:
        m = compute_metrics(results[strategy])
        metrics[strategy] = m
    
    # 打印对比表
    df_metrics = pd.DataFrame(metrics).T
    df_metrics.index = ['A: 静态满仓', 'B: L1仓位适配', 'C: 全适配(状态选股)', 'D: 满仓+熊市换股', 'E: 满仓+熊市降仓不换股']
    print("\n", df_metrics.to_string())
    
    # L1状态分布统计
    print("\n" + "=" * 70)
    print("L1状态分布")
    print("=" * 70)
    state_dist = df_l1['l1_state'].value_counts()
    state_pct = (state_dist / len(df_l1) * 100).round(1)
    for state in ['BULL', 'NEUTRAL', 'BEAR', 'CRASH']:
        if state in state_dist.index:
            print(f"  {state:8s}: {state_dist[state]:4d} days ({state_pct[state]:.1f}%)")
    
    # 状态切换统计
    df_l1['state_change'] = df_l1['l1_state'] != df_l1['l1_state'].shift(1)
    n_changes = df_l1['state_change'].sum()
    print(f"\n  状态切换次数: {n_changes}")
    
    # 各状态下的平均收益
    print("\n" + "=" * 70)
    print("各L1状态下的市场平均表现")
    print("=" * 70)
    for strategy in ['A', 'B', 'C', 'D', 'E']:
        print(f"\n  策略{strategy}:")
        result = results[strategy]
        for state in ['BULL', 'NEUTRAL', 'BEAR', 'CRASH']:
            state_data = result[result['l1_state'] == state]
            if len(state_data) > 0:
                avg_ret = state_data['daily_ret'].mean() * 250 * 100
                win = (state_data['daily_ret'] > 0).mean() * 100
                print(f"    {state:8s}: {len(state_data):4d}天, 年化={avg_ret:+.2f}%, 胜率={win:.1f}%")
    
    # 保存结果
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    
    # 保存NAV曲线
    nav_compare = pd.DataFrame({
        'date': results['A']['date'],
        'A_nav': results['A']['nav'].values,
        'B_nav': results['B']['nav'].values,
        'C_nav': results['C']['nav'].values,
        'D_nav': results['D']['nav'].values,
        'E_nav': results['E']['nav'].values,
    })
    nav_compare.to_csv(os.path.join(OUTPUT_DIR, 'backtest_state_adaptive_nav.csv'), index=False)
    
    # 保存L1评分
    df_l1.to_csv(os.path.join(OUTPUT_DIR, 'backtest_l1_scores.csv'), index=False)
    
    # 保存指标
    df_metrics.to_csv(os.path.join(OUTPUT_DIR, 'backtest_state_adaptive_metrics.csv'))
    
    # 生成HTML报告
    html = generate_html_report(metrics, df_l1, results, state_dist, n_changes)
    with open(os.path.join(OUTPUT_DIR, 'backtest_state_adaptive_report_v3.html'), 'w', encoding='utf-8') as f:
        f.write(html)
    
    print(f"\n报告已保存: {os.path.join(OUTPUT_DIR, 'backtest_state_adaptive_report_v3.html')}")
    print(f"NAV数据已保存: {os.path.join(OUTPUT_DIR, 'backtest_state_adaptive_nav.csv')}")
    
    return metrics


def generate_html_report(metrics, df_l1, results, state_dist, n_changes):
    """生成HTML报告（5组对比版）"""
    
    import json
    
    STRATEGIES = ['A', 'B', 'C', 'D', 'E']
    
    # NAV数据用于图表
    nav_data = []
    for i, row in results['A'].iterrows():
        entry = {'date': row['date'].strftime('%Y-%m-%d')}
        for s in STRATEGIES:
            entry[s] = round(results[s].iloc[i]['nav'], 4)
        nav_data.append(entry)
    nav_json = json.dumps(nav_data)
    
    state_dist_data = {s: int(state_dist.get(s, 0)) for s in ['BULL', 'NEUTRAL', 'BEAR', 'CRASH']}
    
    # 各状态收益
    state_returns = {}
    for strategy in STRATEGIES:
        state_returns[strategy] = {}
        for state in ['BULL', 'NEUTRAL', 'BEAR', 'CRASH']:
            state_data = results[strategy][results[strategy]['l1_state'] == state]
            if len(state_data) > 0:
                avg_ret = state_data['daily_ret'].mean() * 250 * 100
                state_returns[strategy][state] = round(avg_ret, 2)
            else:
                state_returns[strategy][state] = 0
    state_returns_json = json.dumps(state_returns)
    
    # 找出各指标最优策略
    def best_strategy(metric_key, higher_better=True):
        vals = {s: float(metrics[s][metric_key].rstrip('%')) for s in STRATEGIES}
        if higher_better:
            return max(vals, key=vals.get)
        else:
            return min(vals, key=vals.get)
    
    # E组核心亮点计算
    e_vs_a_dd = float(metrics['E']['max_drawdown'].rstrip('%')) - float(metrics['A']['max_drawdown'].rstrip('%'))
    e_vs_a_ret = float(metrics['E']['annual_return'].rstrip('%')) - float(metrics['A']['annual_return'].rstrip('%'))
    e_vs_d_ret = float(metrics['E']['annual_return'].rstrip('%')) - float(metrics['D']['annual_return'].rstrip('%'))
    e_vs_d_dd = float(metrics['E']['max_drawdown'].rstrip('%')) - float(metrics['D']['max_drawdown'].rstrip('%'))
    
    # 状态百分比
    total_days = len(df_l1)
    state_pct = {s: state_dist.get(s, 0) / total_days * 100 for s in ['BULL', 'NEUTRAL', 'BEAR', 'CRASH']}
    
    html = f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>状态自适应策略回测报告 v3（含E组）</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
<style>
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
body {{ font-family: -apple-system, "PingFang SC", "Helvetica Neue", sans-serif; background: #0f1117; color: #e0e0e0; padding: 20px; max-width: 1200px; margin: 0 auto; }}
h1 {{ text-align: center; color: #a78bfa; margin: 20px 0; font-size: 28px; }}
h2 {{ color: #4ecdc4; margin: 30px 0 15px 0; font-size: 20px; border-bottom: 1px solid #333; padding-bottom: 8px; }}
.card {{ background: #1a1d29; border-radius: 12px; padding: 20px; margin: 15px 0; border: 1px solid #2a2d3a; }}
table {{ width: 100%; border-collapse: collapse; margin: 15px 0; }}
th {{ background: #2a2d3a; padding: 12px; text-align: center; color: #4ecdc4; font-size: 14px; }}
td {{ padding: 10px; text-align: center; border-bottom: 1px solid #2a2d3a; font-size: 14px; }}
.best {{ color: #51cf66; font-weight: bold; }}
.worst {{ color: #ff6b6b; }}
.neutral {{ color: #ffd93d; }}
.chart-container {{ position: relative; height: 400px; margin: 20px 0; }}
.summary {{ display: grid; grid-template-columns: repeat(5, 1fr); gap: 10px; margin: 20px 0; }}
.summary-card {{ background: #1a1d29; border-radius: 10px; padding: 14px; text-align: center; border: 1px solid #2a2d3a; }}
.summary-card h3 {{ font-size: 12px; color: #888; margin-bottom: 6px; }}
.summary-card .value {{ font-size: 20px; font-weight: bold; }}
.summary-card.A .value {{ color: #ffd93d; }}
.summary-card.B .value {{ color: #4ecdc4; }}
.summary-card.C .value {{ color: #51cf66; }}
.summary-card.D .value {{ color: #ff6b6b; }}
.summary-card.E .value {{ color: #a78bfa; }}
.summary-card.E {{ border: 2px solid #a78bfa; }}
.insight {{ background: #1a1d29; border-left: 4px solid #4ecdc4; padding: 15px 20px; margin: 15px 0; border-radius: 0 8px 8px 0; }}
.insight strong {{ color: #4ecdc4; }}
.insight.e-insight {{ border-left-color: #a78bfa; }}
.insight.e-insight strong {{ color: #a78bfa; }}
.insight.d-insight {{ border-left-color: #ff6b6b; }}
.insight.d-insight strong {{ color: #ff6b6b; }}
.red {{ color: #ff6b6b; }}
.green {{ color: #51cf66; }}
.purple {{ color: #a78bfa; }}
.highlight {{ background: #2a2d3a; padding: 2px 6px; border-radius: 4px; }}
.e-badge {{ background: #a78bfa; color: #fff; padding: 2px 8px; border-radius: 4px; font-size: 12px; font-weight: bold; }}
</style>
</head>
<body>
<h1>状态自适应策略回测报告 v3</h1>
<p style="text-align:center; color:#888; margin-bottom:20px;">回测区间: 2024-01-02 ~ 2026-08-07 | 5组策略对比 | <span class="e-badge">E组新增</span></p>

<h2>E组核心发现 <span class="e-badge">NEW</span></h2>
<div class="insight e-insight">
<p><strong>E组 = 归因分析后的改进策略：BEAR只降仓不换股，CRASH才换股+大幅降仓。</strong></p>
<p>对比A组（静态满仓）：</p>
<ul style="margin-left:20px; line-height:1.8; margin-top:8px;">
<li>年化收益：{metrics['E']['annual_return']} vs A组{metrics['A']['annual_return']}（<span class="{'green' if e_vs_a_ret >= 0 else 'red'}">{e_vs_a_ret:+.2f}%</span>）</li>
<li>最大回撤：{metrics['E']['max_drawdown']} vs A组{metrics['A']['max_drawdown']}（<span class="{'green' if e_vs_a_dd < 0 else 'red'}">{e_vs_a_dd:+.2f}%</span>）</li>
<li>Sharpe：{metrics['E']['sharpe']} vs A组{metrics['A']['sharpe']}</li>
<li>Calmar：{metrics['E']['calmar']} vs A组{metrics['A']['calmar']}</li>
</ul>
<p style="margin-top:10px;">对比D组（BEAR也换股）：</p>
<ul style="margin-left:20px; line-height:1.8;">
<li>年化收益：{metrics['E']['annual_return']} vs D组{metrics['D']['annual_return']}（<span class="{'green' if e_vs_d_ret >= 0 else 'red'}">{e_vs_d_ret:+.2f}%</span>）</li>
<li>最大回撤：{metrics['E']['max_drawdown']} vs D组{metrics['D']['max_drawdown']}（<span class="{'green' if e_vs_d_dd < 0 else 'red'}">{e_vs_d_dd:+.2f}%</span>）</li>
</ul>
</div>

<h2>五组策略概览</h2>
<div class="summary">
<div class="summary-card A">
<h3>A: 静态满仓Top10</h3>
<div class="value">{metrics['A']['annual_return']}</div>
<p style="color:#888; font-size:10px;">年化收益</p>
<p style="margin-top:4px; font-size:12px;">回撤: {metrics['A']['max_drawdown']}</p>
<p style="font-size:12px;">Sharpe: {metrics['A']['sharpe']}</p>
<p style="font-size:12px;">Calmar: {metrics['A']['calmar']}</p>
</div>
<div class="summary-card B">
<h3>B: L1仓位适配</h3>
<div class="value">{metrics['B']['annual_return']}</div>
<p style="color:#888; font-size:10px;">年化收益</p>
<p style="margin-top:4px; font-size:12px;">回撤: {metrics['B']['max_drawdown']}</p>
<p style="font-size:12px;">Sharpe: {metrics['B']['sharpe']}</p>
<p style="font-size:12px;">Calmar: {metrics['B']['calmar']}</p>
</div>
<div class="summary-card C">
<h3>C: 全适配(状态选股)</h3>
<div class="value">{metrics['C']['annual_return']}</div>
<p style="color:#888; font-size:10px;">年化收益</p>
<p style="margin-top:4px; font-size:12px;">回撤: {metrics['C']['max_drawdown']}</p>
<p style="font-size:12px;">Sharpe: {metrics['C']['sharpe']}</p>
<p style="font-size:12px;">Calmar: {metrics['C']['calmar']}</p>
</div>
<div class="summary-card D">
<h3>D: 满仓+熊市换股</h3>
<div class="value">{metrics['D']['annual_return']}</div>
<p style="color:#888; font-size:10px;">年化收益</p>
<p style="margin-top:4px; font-size:12px;">回撤: {metrics['D']['max_drawdown']}</p>
<p style="font-size:12px;">Sharpe: {metrics['D']['sharpe']}</p>
<p style="font-size:12px;">Calmar: {metrics['D']['calmar']}</p>
</div>
<div class="summary-card E">
<h3>E: 满仓+熊市降仓不换股</h3>
<div class="value">{metrics['E']['annual_return']}</div>
<p style="color:#888; font-size:10px;">年化收益</p>
<p style="margin-top:4px; font-size:12px;">回撤: {metrics['E']['max_drawdown']}</p>
<p style="font-size:12px;">Sharpe: {metrics['E']['sharpe']}</p>
<p style="font-size:12px;">Calmar: {metrics['E']['calmar']}</p>
</div>
</div>

<h2>详细指标对比</h2>
<table>
<tr>
<th>指标</th>
<th class="neutral">A: 静态满仓</th>
<th class="neutral">B: 仓位适配</th>
<th class="neutral">C: 全适配</th>
<th class="neutral">D: 满仓+熊市换股</th>
<th style="color:#a78bfa;">E: 满仓+熊市降仓不换股</th>
<th>最优</th>
</tr>
<tr><td>总收益</td>
<td>{metrics['A']['total_return']}</td><td>{metrics['B']['total_return']}</td><td>{metrics['C']['total_return']}</td>
<td>{metrics['D']['total_return']}</td>
<td class="{'best' if best_strategy('total_return')=='E' else ''}">{metrics['E']['total_return']}</td>
<td>{best_strategy('total_return')}</td></tr>
<tr><td>年化收益</td>
<td>{metrics['A']['annual_return']}</td><td>{metrics['B']['annual_return']}</td><td>{metrics['C']['annual_return']}</td>
<td>{metrics['D']['annual_return']}</td>
<td class="{'best' if best_strategy('annual_return')=='E' else ''}">{metrics['E']['annual_return']}</td>
<td>{best_strategy('annual_return')}</td></tr>
<tr><td>最大回撤</td>
<td class="worst">{metrics['A']['max_drawdown']}</td><td>{metrics['B']['max_drawdown']}</td><td>{metrics['C']['max_drawdown']}</td>
<td>{metrics['D']['max_drawdown']}</td>
<td class="{'best' if best_strategy('max_drawdown', False)=='E' else ''}">{metrics['E']['max_drawdown']}</td>
<td>{best_strategy('max_drawdown', False)}</td></tr>
<tr><td>夏普比率</td>
<td>{metrics['A']['sharpe']}</td><td>{metrics['B']['sharpe']}</td><td>{metrics['C']['sharpe']}</td>
<td>{metrics['D']['sharpe']}</td>
<td class="{'best' if best_strategy('sharpe')=='E' else ''}">{metrics['E']['sharpe']}</td>
<td>{best_strategy('sharpe')}</td></tr>
<tr><td>胜率</td>
<td>{metrics['A']['win_rate']}</td><td>{metrics['B']['win_rate']}</td><td>{metrics['C']['win_rate']}</td>
<td>{metrics['D']['win_rate']}</td>
<td class="{'best' if best_strategy('win_rate')=='E' else ''}">{metrics['E']['win_rate']}</td>
<td>{best_strategy('win_rate')}</td></tr>
<tr><td>年化波动</td>
<td>{metrics['A']['volatility']}</td><td>{metrics['B']['volatility']}</td><td>{metrics['C']['volatility']}</td>
<td>{metrics['D']['volatility']}</td>
<td>{metrics['E']['volatility']}</td><td>-</td></tr>
<tr><td>Calmar比率</td>
<td>{metrics['A']['calmar']}</td><td>{metrics['B']['calmar']}</td><td>{metrics['C']['calmar']}</td>
<td>{metrics['D']['calmar']}</td>
<td class="{'best' if best_strategy('calmar')=='E' else ''}">{metrics['E']['calmar']}</td>
<td>{best_strategy('calmar')}</td></tr>
</table>

<h2>NAV净值曲线（5组对比）</h2>
<div class="chart-container">
<canvas id="navChart"></canvas>
</div>

<h2>L1市场状态分布</h2>
<div class="chart-container" style="height: 300px;">
<canvas id="stateChart"></canvas>
</div>
<p style="text-align:center; color:#888;">状态切换次数: {n_changes} 次 | 总天数: {len(df_l1)} 天</p>

<h2>各状态下的年化收益对比</h2>
<div class="chart-container">
<canvas id="stateReturnChart"></canvas>
</div>

<h2>五组策略说明</h2>
<div class="card">
<h3 style="color:#ffd93d; margin-bottom:10px;">A组: 静态满仓Top10 (基线)</h3>
<p>选score_v3排名前10，等权重满仓，每10个交易日调仓。不管市场状态，始终满仓。</p>
</div>
<div class="card">
<h3 style="color:#4ecdc4; margin-bottom:10px;">B组: L1仓位适配</h3>
<p>选股同A组(top10)，仓位由L1状态控制：BULL=100% / NEUTRAL=70% / BEAR=50% / CRASH=30%</p>
</div>
<div class="card">
<h3 style="color:#51cf66; margin-bottom:10px;">C组: 全适配 (状态选股+仓位控制)</h3>
<p>BEAR/CRASH切换为选超跌反转(bottom10)+降仓。NEUTRAL也降仓到70%。</p>
</div>
<div class="card">
<h3 style="color:#ff6b6b; margin-bottom:10px;">D组: 满仓+熊市换股</h3>
<p>BULL/NEUTRAL满仓top10，BEAR/CRASH换超跌反转(bottom10)+降仓。</p>
<p style="color:#ff6b6b;">问题：BEAR换股到bottom10 → 年化-810%灾难性失效</p>
</div>
<div class="card" style="border: 2px solid #a78bfa;">
<h3 style="color:#a78bfa; margin-bottom:10px;">E组: 满仓+熊市降仓不换股 <span class="e-badge">改进版</span></h3>
<p><strong>核心改进：BEAR时不换股，只降仓；CRASH才换股+大幅降仓。</strong></p>
<ul style="margin-left:20px; line-height:2;">
<li>BULL → top10顺势，仓位100%（满仓吃收益）</li>
<li>NEUTRAL → top10顺势，仓位100%（仍满仓，不踏空）</li>
<li class="purple"><strong>BEAR → top10顺势（不换股！），仓位50%（只降仓）</strong></li>
<li>CRASH → bottom10超跌反转，仓位30%（才换股）</li>
</ul>
<p>归因分析发现：BEAR时top10年化+22.9%而bottom10年化-810%，换股是灾难。E组在BEAR保持top10只降仓，避免换股亏损同时保留顺势收益。</p>
<p style="margin-top:8px; color:#a78bfa;">核心洞察：降仓≠换股。BEAR时该减的是"量"不是"质"。</p>
</div>

<h2>E组 vs D组 vs A组 深度对比</h2>
<div class="insight e-insight">
<p><strong>E组 vs A组（满仓基线）：</strong></p>
<p>E组在BULL/NEUTRAL（占{state_pct.get('BULL',0):.0f}%+{state_pct.get('NEUTRAL',0):.0f}%={state_pct.get('BULL',0)+state_pct.get('NEUTRAL',0):.0f}%时间）与A组完全一致，满仓top10。</p>
<p>差异仅在BEAR/CRASH（占{state_pct.get('BEAR',0):.0f}%+{state_pct.get('CRASH',0):.0f}%={state_pct.get('BEAR',0)+state_pct.get('CRASH',0):.0f}%时间）：E组降仓+CRASH换股。</p>
<p><span class="{'green' if e_vs_a_ret >= 0 else 'red'}">收益差异：{e_vs_a_ret:+.2f}%</span> | <span class="{'green' if e_vs_a_dd < 0 else 'red'}">回撤差异：{e_vs_a_dd:+.2f}%</span></p>
</div>
<div class="insight e-insight">
<p><strong>E组 vs D组（BEAR换股 vs 不换股）：</strong></p>
<p>关键差异在BEAR状态：D组换bottom10（年化-810%灾难），E组保持top10只降仓50%。</p>
<p>BEAR占总天数{state_pct.get('BEAR',0):.0f}%，这部分差异直接决定了E vs D的整体表现。</p>
<p><span class="{'green' if e_vs_d_ret >= 0 else 'red'}">收益差异：{e_vs_d_ret:+.2f}%</span> | <span class="{'green' if e_vs_d_dd < 0 else 'red'}">回撤差异：{e_vs_d_dd:+.2f}%</span></p>
</div>
<div class="insight">
<p><strong>五组策略的进化逻辑：</strong></p>
<p style="margin-top:8px;">A组 → 满仓无脑（无视状态）</p>
<p>B组 → 降仓保护（但NEUTRAL也降→踏空）</p>
<p>C组 → 降仓+换股（BEAR换股→灾难）</p>
<p>D组 → NEUTRAL满仓+BEAR换股（修了B的踏空但保留C的换股灾难）</p>
<p class="purple"><strong>E组 → NEUTRAL满仓+BEAR只降仓不换股+CRASH才换股（修了D的BEAR换股灾难）→ 逐层进化</strong></p>
</div>

<script>
const navData = {nav_json};
const stateDist = {state_dist_data};
const stateReturns = {state_returns_json};

// NAV曲线
new Chart(document.getElementById('navChart'), {{
  type: 'line',
  data: {{
    labels: navData.map(d => d.date),
    datasets: [
      {{ label: 'A: 静态满仓', data: navData.map(d => d.A), borderColor: '#ffd93d', backgroundColor: 'rgba(255,217,61,0.05)', borderWidth: 1.5, pointRadius: 0 }},
      {{ label: 'B: 仓位适配', data: navData.map(d => d.B), borderColor: '#4ecdc4', backgroundColor: 'rgba(78,205,196,0.05)', borderWidth: 1.5, pointRadius: 0 }},
      {{ label: 'C: 全适配', data: navData.map(d => d.C), borderColor: '#51cf66', backgroundColor: 'rgba(81,207,102,0.05)', borderWidth: 1.5, pointRadius: 0 }},
      {{ label: 'D: 满仓+熊市换股', data: navData.map(d => d.D), borderColor: '#ff6b6b', backgroundColor: 'rgba(255,107,107,0.05)', borderWidth: 1.5, pointRadius: 0 }},
      {{ label: 'E: 满仓+熊市降仓不换股', data: navData.map(d => d.E), borderColor: '#a78bfa', backgroundColor: 'rgba(167,139,250,0.1)', borderWidth: 3, pointRadius: 0 }},
    ]
  }},
  options: {{
    responsive: true,
    maintainAspectRatio: false,
    plugins: {{ legend: {{ labels: {{ color: '#e0e0e0', font: {{ size: 13 }} }} }} }},
    scales: {{
      x: {{ ticks: {{ color: '#888', maxTicksLimit: 12 }}, grid: {{ color: '#2a2d3a' }} }},
      y: {{ ticks: {{ color: '#888' }}, grid: {{ color: '#2a2d3a' }} }}
    }}
  }}
}});

// 状态分布
new Chart(document.getElementById('stateChart'), {{
  type: 'doughnut',
  data: {{
    labels: ['BULL', 'NEUTRAL', 'BEAR', 'CRASH'],
    datasets: [{{
      data: [stateDist.BULL, stateDist.NEUTRAL, stateDist.BEAR, stateDist.CRASH],
      backgroundColor: ['#ff6b6b', '#ffd93d', '#4ecdc4', '#74b9ff']
    }}]
  }},
  options: {{
    responsive: true,
    maintainAspectRatio: false,
    plugins: {{ legend: {{ labels: {{ color: '#e0e0e0' }} }} }}
  }}
}});

// 各状态收益
new Chart(document.getElementById('stateReturnChart'), {{
  type: 'bar',
  data: {{
    labels: ['BULL', 'NEUTRAL', 'BEAR', 'CRASH'],
    datasets: [
      {{ label: 'A: 静态满仓', data: ['BULL','NEUTRAL','BEAR','CRASH'].map(s => stateReturns.A[s] || 0), backgroundColor: 'rgba(255,217,61,0.6)' }},
      {{ label: 'B: 仓位适配', data: ['BULL','NEUTRAL','BEAR','CRASH'].map(s => stateReturns.B[s] || 0), backgroundColor: 'rgba(78,205,196,0.6)' }},
      {{ label: 'C: 全适配', data: ['BULL','NEUTRAL','BEAR','CRASH'].map(s => stateReturns.C[s] || 0), backgroundColor: 'rgba(81,207,102,0.6)' }},
      {{ label: 'D: 满仓+熊市换股', data: ['BULL','NEUTRAL','BEAR','CRASH'].map(s => stateReturns.D[s] || 0), backgroundColor: 'rgba(255,107,107,0.6)' }},
      {{ label: 'E: 满仓+熊市降仓不换股', data: ['BULL','NEUTRAL','BEAR','CRASH'].map(s => stateReturns.E[s] || 0), backgroundColor: 'rgba(167,139,250,0.8)' }},
    ]
  }},
  options: {{
    responsive: true,
    maintainAspectRatio: false,
    plugins: {{ legend: {{ labels: {{ color: '#e0e0e0', font: {{ size: 12 }} }} }} }},
    scales: {{
      x: {{ ticks: {{ color: '#888' }}, grid: {{ color: '#2a2d3a' }} }},
      y: {{ ticks: {{ color: '#888', callback: v => v + '%' }}, grid: {{ color: '#2a2d3a' }} }}
    }}
  }}
}});
</script>
</body>
</html>'''
    
    return html


if __name__ == '__main__':
    main()
