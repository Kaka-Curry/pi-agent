# -*- coding: utf-8 -*-
"""
Walk-Forward Analysis (滚动样本外) 回测脚本
"""

import pandas as pd
import numpy as np
import os
from datetime import datetime

# --- 1. 回测参数设置 ---
INPUT_PATH = './data/input_data_with_factors.csv'
OUTPUT_DIR = './output'
OUTPUT_NAV_PATH = os.path.join(OUTPUT_DIR, 'walk_forward_nav.csv')
OUTPUT_METRICS_PATH = os.path.join(OUTPUT_DIR, 'walk_forward_metrics.csv')

# --- Walk-Forward 参数 ---
TRAINING_WINDOW = pd.DateOffset(years=2)
TESTING_WINDOW = pd.DateOffset(years=1)

# --- 策略参数 ---
REBALANCE_FREQ = 5  # 调仓频率 (天)
TOP_N = 5           # Top N 股票数量

from scoring import score_panel_by_date
from scoring_config import PRIMARY_ELIGIBLE_COL, PRIMARY_SCORE_COL


def run_single_backtest_period(df_period):
    """在一个给定的数据片段上运行一次完整的 TopN 回测"""
    # 1. 计算每日收益和评分
    df_period['daily_ret'] = df_period.groupby('ts_code')['close'].pct_change()
    df_scored = score_panel_by_date(df_period)
    
    # 2. 确定交易日和调仓日
    all_dates = sorted(df_scored['trade_date'].unique())
    rebalance_dates = all_dates[::REBALANCE_FREQ]
    
    # 3. 回测循环
    current_holdings = []
    portfolio_history = []

    for date in all_dates:
        if date in rebalance_dates:
            mask = (df_scored['trade_date'] == date) & df_scored[PRIMARY_ELIGIBLE_COL].astype(bool)
            today_scores = df_scored.loc[mask].dropna(subset=[PRIMARY_SCORE_COL])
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
        
    df_nav = pd.DataFrame(portfolio_history).fillna(0)
    return df_nav

def calculate_metrics(df_nav, period_name="Overall"):
    """计算回测绩效指标并返回字典"""
    if df_nav.empty:
        return {}
    
    days = len(df_nav)
    
    # 总收益
    total_return_strategy = (1 + df_nav['strategy_daily_ret']).prod() - 1
    total_return_benchmark = (1 + df_nav['benchmark_daily_ret']).prod() - 1
    
    # 年化收益
    annual_return_strategy = (1 + total_return_strategy) ** (252 / days) - 1 if days > 0 else 0
    annual_return_benchmark = (1 + total_return_benchmark) ** (252 / days) - 1 if days > 0 else 0

    # 最大回撤
    nav_strategy = (1 + df_nav['strategy_daily_ret']).cumprod()
    drawdown_strategy = 1 - nav_strategy / nav_strategy.cummax()
    max_drawdown_strategy = drawdown_strategy.max()
    
    # 胜率
    win_rate_strategy = (df_nav['strategy_daily_ret'] > 0).sum() / days if days > 0 else 0
    
    metrics = {
        "Period": period_name,
        "Total Return": f"{total_return_strategy:.2%}",
        "Annual Return": f"{annual_return_strategy:.2%}",
        "Max Drawdown": f"{max_drawdown_strategy:.2%}",
        "Win Rate": f"{win_rate_strategy:.2%}",
        "Benchmark Total Return": f"{total_return_benchmark:.2%}"
    }
    return metrics

def main():
    """主函数"""
    print("开始执行 Walk-Forward Analysis（主评分: {PRIMARY_SCORE_COL}）...")

    # --- 1. 读取和预处理数据 ---
    base_df = pd.read_csv(INPUT_PATH, parse_dates=['trade_date'])
    base_df = base_df.sort_values(by=['trade_date', 'ts_code']).reset_index(drop=True)
    
    start_date = base_df['trade_date'].min()
    end_date = base_df['trade_date'].max()
    print(f"完整数据区间: {start_date.date()} to {end_date.date()}")

    # --- 2. Walk-Forward 主循环 ---
    all_oos_navs = []
    all_metrics = []
    
    current_date = start_date
    period_num = 1

    while current_date + TRAINING_WINDOW + TESTING_WINDOW <= end_date:
        train_start = current_date
        train_end = current_date + TRAINING_WINDOW
        test_start = train_end
        test_end = test_start + TESTING_WINDOW
        
        print(f"\n--- Period {period_num} ---")
        print(f"  Training: {train_start.date()} to {train_end.date()}")
        print(f"  Testing:  {test_start.date()} to {test_end.date()}")
        
        # 在此版本中，我们不使用训练集来优化因子或参数，
        # 而是直接将固定的策略应用到测试集上。
        # 这是一个简化，但核心是验证策略在样本外的表现。
        
        # 1. 切分测试集数据
        test_df = base_df[(base_df['trade_date'] >= test_start) & (base_df['trade_date'] < test_end)].copy()
        
        # 2. 在测试集上运行回测
        if not test_df.empty:
            oos_nav = run_single_backtest_period(test_df)
            all_oos_navs.append(oos_nav)
            
            # 3. 计算该周期的指标
            period_metrics = calculate_metrics(oos_nav, period_name=f"Period {period_num}")
            all_metrics.append(period_metrics)
            print(f"  - Period {period_num} Annual Return: {period_metrics.get('Annual Return', 'N/A')}")
        else:
            print("  - 测试集为空，跳过此周期。")

        # 4. 滚动到下一个周期
        current_date += TESTING_WINDOW
        period_num += 1
        
    # --- 3. 结果汇总与保存 ---
    if not all_oos_navs:
        print("\n错误：未能生成任何样本外回测结果，请检查数据区间和窗口设置。")
        return

    # 拼接所有 OOS 周期的净值
    final_nav_df = pd.concat(all_oos_navs, ignore_index=True)
    final_nav_df['strategy_nav'] = (1 + final_nav_df['strategy_daily_ret']).cumprod()
    final_nav_df['benchmark_nav'] = (1 + final_nav_df['benchmark_daily_ret']).cumprod()
    
    # 计算总的 OOS 指标
    overall_metrics = calculate_metrics(final_nav_df, period_name="Overall OOS")
    all_metrics.append(overall_metrics)
    
    # 保存
    final_nav_df.to_csv(OUTPUT_NAV_PATH, index=False)
    metrics_df = pd.DataFrame(all_metrics)
    metrics_df.to_csv(OUTPUT_METRICS_PATH, index=False)

    print(f"\nWalk-Forward 分析完成！")
    print(f"- 每日样本外净值已保存到: {OUTPUT_NAV_PATH}")
    print(f"- 各周期及总绩效指标已保存到: {OUTPUT_METRICS_PATH}")
    
    print("\n--- Overall Out-of-Sample Performance ---")
    print(metrics_df[metrics_df['Period'] == 'Overall OOS'].to_string(index=False))
    print("-------------------------------------------")

if __name__ == "__main__":
    main()
