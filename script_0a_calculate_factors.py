# -*- coding: utf-8 -*-
import pandas as pd
import numpy as np
import os

from volume_factors import compute_volume_rhythm_panel

from enrichment_data import (
    calculate_obv_and_microstructure,
    merge_enrichment_into_factors,
    merge_minute_into_factors,
)

# --- 1. 文件路径设置 ---
INPUT_PATH = './data/input_data.csv'
OUTPUT_PATH = './data/input_data_with_factors.csv'

def calculate_factors(df):
    """为单个股票的 DataFrame 计算因子"""
    # 确保数据按日期升序排列
    df = df.sort_values(by='trade_date').reset_index(drop=True)
    
    # --- 动量类因子 ---
    df['ret_1d'] = df['close'].pct_change(1)
    df['ret_5d'] = df['close'].pct_change(5)
    df['ret_10d'] = df['close'].pct_change(10)
    df['ret_20d'] = df['close'].pct_change(20)
    df['ret_60d'] = df['close'].pct_change(60)

    # --- 均线偏离类因子 ---
    df['ma5'] = df['close'].rolling(5).mean()
    df['ma20'] = df['close'].rolling(20).mean()
    df['ma60'] = df['close'].rolling(60).mean()
    
    df['bias_ma5'] = df['close'] / df['ma5'] - 1
    df['bias_ma20'] = df['close'] / df['ma20'] - 1
    df['bias_ma60'] = df['close'] / df['ma60'] - 1
    
    # --- 波动类因子 ---
    # 先计算日收益率
    daily_ret = df['close'].pct_change()
    df['vol_20d'] = daily_ret.rolling(20).std()
    df['vol_60d'] = daily_ret.rolling(60).std()

    # --- 成交量类因子 ---
    df['vol_ma5'] = df['vol'].rolling(5).mean()
    df['vol_ma20'] = df['vol'].rolling(20).mean()
    # 增加一个极小值避免除以0
    df['vol_ratio_5_20'] = df['vol_ma5'] / (df['vol_ma20'] + 1e-8)

    # --- OBV / 盘口代理（日频）---
    df = calculate_obv_and_microstructure(df)
    
    return df

def main():
    """主函数"""
    # --- 2. 读取数据 ---
    print(f"开始读取基础数据: {INPUT_PATH}")
    try:
        base_df = pd.read_csv(INPUT_PATH)
    except FileNotFoundError:
        print(f"错误: 输入文件 {INPUT_PATH} 未找到。")
        print("请先运行 script_0_download_daily.py 下载数据。")
        return

    print(f"数据读取完成，共 {len(base_df)} 行。")

    # --- 3. 按股票分组计算因子 ---
    print("开始按股票分组计算因子...")
    # 手动循环 groupby，避免 groupby().apply() 因 pandas 行为丢弃 ts_code 列
    parts = []
    for ts_code, group in base_df.groupby('ts_code'):
        parts.append(calculate_factors(group))
    df_with_factors = pd.concat(parts, ignore_index=True)
    df_with_factors["trade_date"] = pd.to_datetime(df_with_factors["trade_date"])

    print("合并扩面列（enrichment_daily + 分钟线）...")
    df_with_factors = merge_enrichment_into_factors(df_with_factors)
    df_with_factors = merge_minute_into_factors(df_with_factors)
    print("计算量能节奏因子 (vol_day_ratio / volume_rhythm_score) ...")
    df_with_factors = compute_volume_rhythm_panel(df_with_factors)
    print("计算板块动量 (sector_ret_5d / sector_ret_20d) ...")
    from l2_sector_rotation import attach_sector_momentum

    df_with_factors = attach_sector_momentum(df_with_factors)

    print("所有因子计算完成。")

    # --- 4. 保存到新文件 ---
    df_with_factors.to_csv(OUTPUT_PATH, index=False)
    
    print(f"\n成功生成带因子的新文件: {OUTPUT_PATH}")
    print(f" - 新文件总行数: {len(df_with_factors)}")
    print(f" - 新文件总列数: {len(df_with_factors.columns)}")
    # 契约列近乎全空时打出来（CPO 会静默跳过该加权项）。
    asof = pd.to_datetime(df_with_factors["trade_date"]).max()
    day = df_with_factors[pd.to_datetime(df_with_factors["trade_date"]) == asof]
    for col in ("sector_ret_5d", "sector_ret_20d", "ret_5d", "net_mf_amount", "obv_slope_5d"):
        if col not in day.columns:
            print(f"⚠️ 契约列缺失: {col}")
            continue
        na = pd.to_numeric(day[col], errors="coerce").isna().mean()
        if na >= 0.9:
            print(f"⚠️ 契约列近乎全空: {col} na={na:.0%} asof={asof.date()}")
    
    # 列出新增的因子列
    base_cols = base_df.columns
    new_factor_cols = [col for col in df_with_factors.columns if col not in base_cols]
    print("\n新增的因子列:")
    for col in new_factor_cols:
        print(f" - {col}")

if __name__ == "__main__":
    main()
