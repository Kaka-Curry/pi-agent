# -*- coding: utf-8 -*-
"""
带大盘择时功能的 Top N 组合回测脚本
"""

import os
import time

import numpy as np
import pandas as pd
import tushare as ts

from scoring import score_panel_by_date
from scoring_config import PRIMARY_ELIGIBLE_COL, PRIMARY_SCORE_COL

# --- 1. 回测参数设置 ---
INPUT_PATH = './data/input_data_with_factors.csv'
OUTPUT_DIR = './output'
OUTPUT_NAV_PATH = os.path.join(OUTPUT_DIR, 'backtest_market_timing_nav.csv')

REBALANCE_FREQ = 10  # 调仓频率 (天)
TOP_N = 10           # Top N 股票数量

# --- 2. 择时参数 ---
MARKET_INDEX_CODE = '000300.SH' # 使用沪深300作为大盘基准
TIMING_MA_WINDOW = 250         # 使用年线 (250日) 作为择时均线

def get_market_timing_signal(start_date, end_date):
    """获取大盘择时信号"""
    print(f"开始获取大盘 {MARKET_INDEX_CODE} 数据用于择时...")
    try:
        # 从环境变量或本地文件读取Tushare Token
        token = os.environ.get('TUSHARE_TOKEN')
        if not token:
            try:
                with open('tushare_token.txt', 'r') as f:
                    token = f.read().strip()
            except FileNotFoundError:
                print("错误：无法找到Tushare Token。请设置环境变量 TUSHARE_TOKEN 或创建 tushare_token.txt 文件。")
                return None
        
        pro = ts.pro_api(token)
        df_index = pro.index_daily(ts_code=MARKET_INDEX_CODE, start_date=start_date, end_date=end_date)
        df_index['trade_date'] = pd.to_datetime(df_index['trade_date'], format='%Y%m%d')
        df_index = df_index.sort_values(by='trade_date').reset_index(drop=True)
        
        # 计算移动均线
        df_index[f'ma{TIMING_MA_WINDOW}'] = df_index['close'].rolling(TIMING_MA_WINDOW).mean()
        
        # 生成择时信号: 1 表示持仓, 0 表示空仓
        df_index['timing_signal'] = np.where(df_index['close'] > df_index[f'ma{TIMING_MA_WINDOW}'], 1, 0)
        
        print("大盘择时信号生成完毕。")
        return df_index[['trade_date', 'timing_signal']]
        
    except Exception as e:
        print(f"获取大盘数据或生成择时信号时出错: {e}")
        return None

def run_backtest_with_timing(df, df_timing_signal):
    """执行带择时的回测主循环"""
    print("开始执行带择时的回测主循环...")
    
    # --- 准备工作 ---
    df['daily_ret'] = df.groupby('ts_code')['close'].pct_change()
    print("开始逐日计算因子得分（仅可评分池参与排名）...")
    df_scored = score_panel_by_date(df)
    print("所有交易日的因子得分计算完成。")
    
    # 将择时信号合并到主数据框
    df_scored = pd.merge(df_scored, df_timing_signal, on='trade_date', how='left')
    df_scored['timing_signal'] = df_scored['timing_signal'].fillna(0) # 未匹配到信号的日期默认为空仓
    
    all_dates = sorted(df_scored['trade_date'].unique())
    rebalance_dates = all_dates[::REBALANCE_FREQ]
    
    # --- 回测循环 ---
    current_holdings = []
    portfolio_history = []

    for date in all_dates:
        signal_today = df_scored[df_scored['trade_date'] == date]['timing_signal'].iloc[0]
        
        # 检查择时信号
        if signal_today == 0:
            current_holdings = [] # 空仓
        elif date in rebalance_dates:
            today_scores = df_scored[
                (df_scored['trade_date'] == date) & df_scored[PRIMARY_ELIGIBLE_COL]
            ]
            current_holdings = today_scores.nlargest(TOP_N, PRIMARY_SCORE_COL)['ts_code'].tolist()

        if not current_holdings:
            strategy_daily_ret = 0
        else:
            today_returns = df_scored[(df_scored['trade_date'] == date) & (df_scored['ts_code'].isin(current_holdings))]
            strategy_daily_ret = today_returns['daily_ret'].mean()

        benchmark_daily_ret = df_scored[df_scored['trade_date'] == date]['daily_ret'].mean()
        
        portfolio_history.append({
            'trade_date': date,
            'strategy_daily_ret': strategy_daily_ret,
            'benchmark_daily_ret': benchmark_daily_ret,
        })

    print("回测循环结束。")
    df_nav = pd.DataFrame(portfolio_history).fillna(0)
    df_nav['strategy_nav'] = (1 + df_nav['strategy_daily_ret']).cumprod()
    df_nav['benchmark_nav'] = (1 + df_nav['benchmark_daily_ret']).cumprod()
    
    return df_nav

def calculate_and_print_metrics(df_nav, name):
    """计算并打印回测绩效指标"""
    print(f"\n--- 回测绩效指标 ({name}) ---")
    
    days = len(df_nav)
    total_return_strategy = df_nav['strategy_nav'].iloc[-1] - 1
    annual_return_strategy = (1 + total_return_strategy) ** (252 / days) - 1 if days > 0 else 0
    
    df_nav['strategy_drawdown'] = 1 - df_nav['strategy_nav'] / df_nav['strategy_nav'].cummax()
    max_drawdown_strategy = df_nav['strategy_drawdown'].max()
    win_rate_strategy = (df_nav['strategy_daily_ret'] > 0).sum() / days if days > 0 else 0
    
    print(f"总收益: {total_return_strategy:.2%}")
    print(f"年化收益: {annual_return_strategy:.2%}")
    print(f"最大回撤: {max_drawdown_strategy:.2%}")
    print(f"胜率: {win_rate_strategy:.2%}")
    print("----------------------\n")
    return {
        'name': name,
        'total_return': total_return_strategy,
        'annual_return': annual_return_strategy,
        'max_drawdown': max_drawdown_strategy
    }

def main():
    """主函数"""
    print("开始执行带大盘择时的回测 ...")

    base_df = pd.read_csv(INPUT_PATH, parse_dates=['trade_date'])
    base_df = base_df.sort_values(by=['trade_date', 'ts_code']).reset_index(drop=True)
    
    start_date_str = base_df['trade_date'].min().strftime('%Y%m%d')
    end_date_str = base_df['trade_date'].max().strftime('%Y%m%d')

    # 获取择时信号
    df_timing_signal = get_market_timing_signal(start_date_str, end_date_str)
    if df_timing_signal is None:
        return

    # 执行回测
    df_nav = run_backtest_with_timing(base_df, df_timing_signal)
    
    if not os.path.exists(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)
    df_nav.to_csv(OUTPUT_NAV_PATH, index=False)
    print(f"已生成带择时的每日净值文件: {OUTPUT_NAV_PATH}")
    
    # 计算并打印指标
    calculate_and_print_metrics(df_nav, "With Market Timing")
    
    print("backtest_market_timing.py 执行完毕！")

if __name__ == "__main__":
    main()
