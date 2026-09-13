# -*- coding: utf-8 -*-
import pandas as pd
import numpy as np

# --- 1. 参数设置 ---
INPUT_PATH = './data/input_data_with_factors.csv'
OUTPUT_PATH = './output/single_factor_report.csv'
BASE_COLS = ['trade_date', 'ts_code', 'open', 'high', 'low', 'close', 'vol', 'amount']
LABEL_COLS = ['future_ret_5d', 'future_ret_10d', 'future_ret_20d', 'future_max_ret_20d', 'future_drawdown_20d']

# --- 2. 数据读取和预处理 ---
print("开始读取和预处理数据...")
try:
    df = pd.read_csv(INPUT_PATH)
except FileNotFoundError:
    print(f"错误：输入文件未找到，请将数据文件放在 {INPUT_PATH}")
    # 创建一个空的示例 DataFrame 以避免后续代码出错
    df = pd.DataFrame(columns=BASE_COLS + ['factor_1'])
    # 您也可以在这里直接退出
    # exit()

print(f"数据读取完成，共 {len(df)} 行。")

# 确保数据按股票和日期排序
df = df.sort_values(by=['ts_code', 'trade_date']).reset_index(drop=True)
print("数据已按 ts_code, trade_date 排序。")

# --- 3. 计算未来收益率（标签） ---
print("开始计算未来收益标签...")
grouped = df.groupby('ts_code')

# 未来N日收益率
df['future_ret_5d'] = grouped['close'].transform(lambda x: x.shift(-5) / x - 1)
df['future_ret_10d'] = grouped['close'].transform(lambda x: x.shift(-10) / x - 1)
df['future_ret_20d'] = grouped['close'].transform(lambda x: x.shift(-20) / x - 1)

# 未来20日最大涨幅
df['future_max_ret_20d'] = grouped['close'].transform(lambda x: x.rolling(20).max().shift(-20) / x - 1)

# 未来20日最大回撤
df['future_drawdown_20d'] = grouped['close'].transform(lambda x: (x.rolling(20).max().shift(-20) - x.shift(-20)) / x.rolling(20).max().shift(-20))

print("未来收益标签计算完成。")


# --- 4. 识别候选因子 ---
factor_cols = [col for col in df.columns if col not in BASE_COLS + LABEL_COLS]
print(f"识别到 {len(factor_cols)} 个候选因子: {factor_cols}")

# --- 5. 单因子测试 ---
results = []

for factor in factor_cols:
    print(f"\n--- 正在测试因子: {factor} ---")
    
    # 准备当前因子和标签的数据，去除缺失值
    factor_data = df[['trade_date', 'ts_code', factor] + LABEL_COLS].dropna()
    
    # 5.1 计算 IC 和 ICIR
    # 按天计算因子与未来20日收益的Spearman相关系数
    ic_series = factor_data.groupby('trade_date').apply(
        lambda x: x[factor].corr(x['future_ret_20d'], method='spearman')
    ).dropna()

    if ic_series.empty:
        print("  无法计算 IC，可能数据不足。")
        ic_mean, icir = np.nan, np.nan
    else:
        ic_mean = ic_series.mean()
        ic_std = ic_series.std()
        # 增加一个极小值避免除以0
        icir = ic_mean / (ic_std + 1e-8)
    
    print(f"  IC_mean (vs 20d ret): {ic_mean:.4f}")
    print(f"  ICIR (vs 20d ret): {icir:.4f}")

    # 5.2 分层收益分析 (Top 10%)
    # 使用rank而不是qcut，更稳健
    factor_data['factor_rank'] = factor_data.groupby('trade_date')[factor].rank(pct=True)
    
    top_decile = factor_data[factor_data['factor_rank'] >= 0.9]

    if top_decile.empty:
        print("  Top 10% 数据为空，无法计算分层收益。")
        top_decile_avg_ret_5d = np.nan
        top_decile_avg_ret_10d = np.nan
        top_decile_avg_ret_20d = np.nan
        top_decile_win_rate_5d = np.nan
        top_decile_win_rate_10d = np.nan
        top_decile_win_rate_20d = np.nan
    else:
        # 计算不同持有期的平均收益
        top_decile_avg_ret_5d = top_decile['future_ret_5d'].mean()
        top_decile_avg_ret_10d = top_decile['future_ret_10d'].mean()
        top_decile_avg_ret_20d = top_decile['future_ret_20d'].mean()

        # 计算不同持有期的胜率
        top_decile_win_rate_5d = (top_decile['future_ret_5d'] > 0).mean()
        top_decile_win_rate_10d = (top_decile['future_ret_10d'] > 0).mean()
        top_decile_win_rate_20d = (top_decile['future_ret_20d'] > 0).mean()

    print(f"  Top 10% avg 5d ret: {top_decile_avg_ret_5d:.4%}")
    print(f"  Top 10% avg 10d ret: {top_decile_avg_ret_10d:.4%}")
    print(f"  Top 10% avg 20d ret: {top_decile_avg_ret_20d:.4%}")
    print(f"  Top 10% win rate 5d: {top_decile_win_rate_5d:.4%}")
    print(f"  Top 10% win rate 10d: {top_decile_win_rate_10d:.4%}")
    print(f"  Top 10% win rate 20d: {top_decile_win_rate_20d:.4%}")

    # 5.3 保存结果
    results.append({
        'factor_name': factor,
        'IC_mean': ic_mean,
        'ICIR': icir,
        'top_decile_avg_ret_5d': top_decile_avg_ret_5d,
        'top_decile_avg_ret_10d': top_decile_avg_ret_10d,
        'top_decile_avg_ret_20d': top_decile_avg_ret_20d,
        'top_decile_win_rate_5d': top_decile_win_rate_5d,
        'top_decile_win_rate_10d': top_decile_win_rate_10d,
        'top_decile_win_rate_20d': top_decile_win_rate_20d,
    })

# --- 6. 输出报告 ---
if results:
    report_df = pd.DataFrame(results)
    report_df = report_df.sort_values(by='ICIR', ascending=False).reset_index(drop=True)
    
    # 确保 output 目录存在
    import os
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    
    report_df.to_csv(OUTPUT_PATH, index=False, encoding='utf-8-sig')
    print(f"\n单因子测试报告已保存到: {OUTPUT_PATH}")
else:
    print("\n没有有效的因子进行测试，未生成报告。")

print("脚本执行完毕。")
