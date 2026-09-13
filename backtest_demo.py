# -*- coding: utf-8 -*-
"""
轻量级 Top N 组合回测脚本
"""

import os

import pandas as pd

from backtest_engine import prepare_scored_panel, run_topn_equal_weight_backtest
from scoring_config import PRIMARY_ELIGIBLE_COL, PRIMARY_SCORE_COL

# --- 1. 回测参数设置 ---
INPUT_PATH = './data/input_data_with_factors.csv'
OUTPUT_DIR = './output'
OUTPUT_NAV_PATH = os.path.join(OUTPUT_DIR, 'backtest_demo_nav.csv')
OUTPUT_HOLDING_PATH = os.path.join(OUTPUT_DIR, 'backtest_demo_holding.csv')

REBALANCE_FREQ = 5  # 调仓频率 (天)
TOP_N = 5           # Top N 股票数量

def run_backtest(df, score_col=None, eligible_col=None):
    """执行回测主循环（委托 backtest_engine，支持显式 score_col）。"""
    score_col = score_col or PRIMARY_SCORE_COL
    eligible_col = eligible_col or PRIMARY_ELIGIBLE_COL
    print("开始执行回测主循环...")
    print(f"  主评分: {score_col} | 可评分池: {eligible_col}")

    df_scored = prepare_scored_panel(df)
    print("所有交易日的因子得分计算完成。")
    return run_topn_equal_weight_backtest(
        df_scored,
        score_col=score_col,
        eligible_col=eligible_col,
        top_n=TOP_N,
        rebalance_freq=REBALANCE_FREQ,
    )

def calculate_metrics(df_nav):
    """计算回测绩效指标"""
    print("\n--- 回测绩效指标 ---")
    
    # 1. 总收益
    total_return_strategy = df_nav['strategy_nav'].iloc[-1] - 1
    total_return_benchmark = df_nav['benchmark_nav'].iloc[-1] - 1
    print(f"总收益 (策略): {total_return_strategy:.2%}")
    print(f"总收益 (基准): {total_return_benchmark:.2%}")
    
    # 2. 年化收益
    days = len(df_nav)
    annual_return_strategy = (1 + total_return_strategy) ** (252 / days) - 1 if days > 0 else 0
    annual_return_benchmark = (1 + total_return_benchmark) ** (252 / days) - 1 if days > 0 else 0
    print(f"年化收益 (策略): {annual_return_strategy:.2%}")
    print(f"年化收益 (基准): {annual_return_benchmark:.2%}")

    # 3. 最大回撤
    df_nav['strategy_drawdown'] = 1 - df_nav['strategy_nav'] / df_nav['strategy_nav'].cummax()
    max_drawdown_strategy = df_nav['strategy_drawdown'].max()
    df_nav['benchmark_drawdown'] = 1 - df_nav['benchmark_nav'] / df_nav['benchmark_nav'].cummax()
    max_drawdown_benchmark = df_nav['benchmark_drawdown'].max()
    print(f"最大回撤 (策略): {max_drawdown_strategy:.2%}")
    print(f"最大回撤 (基准): {max_drawdown_benchmark:.2%}")

    # 4. 胜率
    win_rate_strategy = (df_nav['strategy_daily_ret'] > 0).sum() / days if days > 0 else 0
    print(f"胜率 (策略): {win_rate_strategy:.2%}")
    
    # 5. 超额收益
    excess_return = total_return_strategy - total_return_benchmark
    print(f"相对基准的超额收益: {excess_return:.2%}")
    print("----------------------\n")
    
    return {
        'total_return_strategy': total_return_strategy,
        'total_return_benchmark': total_return_benchmark,
        'annual_return_strategy': annual_return_strategy,
        'max_drawdown_strategy': max_drawdown_strategy,
    }

def main():
    """主函数"""
    print("开始执行 backtest_demo.py ...")

    # --- 1. 读取数据 ---
    if not os.path.exists(INPUT_PATH):
        print(f"错误：输入文件 {INPUT_PATH} 不存在。")
        return
    base_df = pd.read_csv(INPUT_PATH, parse_dates=['trade_date'])
    # 将 trade_date 从 Timestamp 转为 YYYYMMDD 格式的整数，以便于后续处理
    base_df['trade_date'] = base_df['trade_date'].dt.strftime('%Y%m%d').astype(int)
    base_df = base_df.sort_values(by=['trade_date', 'ts_code']).reset_index(drop=True)
    print(f"数据读取完成，共 {len(base_df)} 行。")
    
    # --- 2. 执行回测 ---
    df_nav, df_holdings = run_backtest(base_df)
    
    # --- 3. 保存结果文件 ---
    if not os.path.exists(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)
    df_nav.to_csv(OUTPUT_NAV_PATH, index=False)
    df_holdings.to_csv(OUTPUT_HOLDING_PATH, index=False)
    print(f"已生成每日净值文件: {OUTPUT_NAV_PATH}")
    print(f"已生成调仓记录文件: {OUTPUT_HOLDING_PATH}")
    
    # --- 4. 计算并打印绩效指标 ---
    metrics = calculate_metrics(df_nav)
    
    # --- 5. 打印回测基本信息 ---
    start_date = df_nav['trade_date'].min()
    end_date = df_nav['trade_date'].max()
    print(f"回测区间: {start_date} - {end_date}")
    print(f"最终策略净值: {df_nav['strategy_nav'].iloc[-1]:.4f}")
    print(f"最终基准净值: {df_nav['benchmark_nav'].iloc[-1]:.4f}")
    
    # --- 6. 检查异常 ---
    if df_nav['strategy_daily_ret'].isnull().any():
        print("\n警告：策略日收益存在 NaN 值，可能存在数据问题。")
    if len(df_holdings['rebalance_date'].unique()) < len(sorted(base_df['trade_date'].unique())[::REBALANCE_FREQ]):
         print("\n警告：某些调仓日可能未能成功生成持仓，请检查数据。")

    print("\nbacktest_demo.py 执行完毕！")

if __name__ == "__main__":
    main()
