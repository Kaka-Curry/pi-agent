# -*- coding: utf-8 -*-
"""
实盘信号生成脚本

该脚本用于在真实世界中，获取截止到当日的最新数据，
并根据我们已验证的策略，生成对下一个交易日的操作指引。
"""

import os
from datetime import datetime, timedelta

import pandas as pd
import tushare as ts

from scoring import score_cross_section, top_n_eligible
from scoring_config import PRIMARY_ELIGIBLE_COL, PRIMARY_RANK_COL, PRIMARY_SCORE_COL
from universe import CANDIDATE_TS_CODES, attach_stock_names

# --- 1. 策略核心参数 (基于敏感性分析的最优解) ---
TOP_N = 10
REBALANCE_FREQ = 10 # 在实盘信号生成中，此参数仅用于逻辑一致性，实际每日都可评估

# --- 2. 择时参数 ---
MARKET_INDEX_CODE = '000300.SH'
TIMING_MA_WINDOW = 250

def get_tushare_pro_api():
    """获取 Tushare Pro API 实例"""
    token = os.environ.get('TUSHARE_TOKEN')
    if not token:
        try:
            with open('tushare_token.txt', 'r') as f:
                token = f.read().strip()
        except FileNotFoundError:
            raise ValueError("无法找到Tushare Token。请设置环境变量 TUSHARE_TOKEN 或创建 tushare_token.txt 文件。")
    return ts.pro_api(token)

def get_latest_data(pro, end_date_str):
    """获取股票池和指数的最新数据"""
    print("开始从本地加载历史数据...")
    
    # 1. 直接从我们维护好的数据文件中读取大部分历史数据
    try:
        df_stocks = pd.read_csv('./data/input_data.csv', parse_dates=['trade_date'])
        # 将CSV中的日期字符串转为datetime对象以便比较
        df_stocks['trade_date'] = pd.to_datetime(df_stocks['trade_date'])
    except FileNotFoundError:
        print("错误：未找到 ./data/input_data.csv 文件。请先运行 script_0_download_daily.py 生成基础数据。")
        return None, None

    # 2. 确定需要增量下载的日期
    latest_date_in_file = df_stocks['trade_date'].max()
    start_date_str = (latest_date_in_file + timedelta(days=1)).strftime('%Y%m%d')

    # 3. 仅下载增量股票数据（如果有）
    if start_date_str <= end_date_str:
        print(f"检测到新数据，正在下载从 {start_date_str} 到 {end_date_str} 的股票数据...")
        new_stock_data = []
        for code in CANDIDATE_TS_CODES:
            df = pro.daily(ts_code=code, start_date=start_date_str, end_date=end_date_str)
            new_stock_data.append(df)
        if new_stock_data:
            df_new = pd.concat(new_stock_data)
            df_new['trade_date'] = pd.to_datetime(df_new['trade_date'], format='%Y%m%d')
            # 合并并去重
            df_stocks = pd.concat([df_stocks, df_new], ignore_index=True).drop_duplicates(subset=['ts_code', 'trade_date'])
    
    # 4. 下载指数数据 (指数数据量小，可以适当多下载一些保证均线计算准确)
    print("正在下载最新的沪深300指数数据...")
    index_start_date = (datetime.strptime(end_date_str, '%Y%m%d') - timedelta(days=400)).strftime('%Y%m%d')
    df_index = pro.index_daily(ts_code=MARKET_INDEX_CODE, start_date=index_start_date, end_date=end_date_str)
    
    return df_stocks, df_index

def calculate_factors(df):
    """为单个股票的 DataFrame 计算因子 (与 script_0a 一致)"""
    df = df.sort_values(by='trade_date').reset_index(drop=True)
    df['ret_5d'] = df['close'].pct_change(5)
    df['ret_20d'] = df['close'].pct_change(20)
    df['ret_60d'] = df['close'].pct_change(60)
    df['ma5'] = df['close'].rolling(5).mean()
    df['ma20'] = df['close'].rolling(20).mean()
    df['ma60'] = df['close'].rolling(60).mean()
    df['bias_ma5'] = df['close'] / df['ma5'] - 1
    df['bias_ma20'] = df['close'] / df['ma20'] - 1
    df['bias_ma60'] = df['close'] / df['ma60'] - 1
    daily_ret = df['close'].pct_change()
    df['vol_20d'] = daily_ret.rolling(20).std()
    df['vol_60d'] = daily_ret.rolling(60).std()
    df['vol_ma5'] = df['vol'].rolling(5).mean()
    df['vol_ma20'] = df['vol'].rolling(20).mean()
    df['vol_ratio_5_20'] = df['vol_ma5'] / (df['vol_ma20'] + 1e-8)
    return df

def main():
    """主函数"""
    try:
        # 1. 初始化 & 获取真实日期
        pro = get_tushare_pro_api()
        today_str = datetime.now().strftime('%Y%m%d')
        print(f"--- 正在为真实世界日期: {today_str} 生成操作指引 ---")

        # 2. 获取最新数据
        df_stocks, df_index = get_latest_data(pro, today_str)
        
        # 3. 检查大盘择时信号
        df_index = df_index.sort_values(by='trade_date')
        df_index[f'ma{TIMING_MA_WINDOW}'] = df_index['close'].rolling(TIMING_MA_WINDOW).mean()
        latest_index_data = df_index.iloc[-1]
        close_price = latest_index_data['close']
        ma_price = latest_index_data[f'ma{TIMING_MA_WINDOW}']
        latest_trade_date_str = pd.to_datetime(latest_index_data['trade_date']).strftime('%Y-%m-%d')
        
        print(f"\n--- 步骤1: 大盘择时分析 (基于 {latest_trade_date_str}) ---")
        print(f"  - 沪深300 收盘价: {close_price:.2f}")
        print(f"  - 沪深300 年线价: {ma_price:.2f}")

        if close_price <= ma_price:
            print("\n结论: [看空] 大盘处于年线下方，市场系统性风险较高。")
            print("明日操作指引: [空仓] 规避风险，不进行任何买入操作。")
            return

        print("--- 步骤2: 个股评分筛选 ---")

        # 4. 计算因子（CSV 可能已是 datetime，统一为 datetime 避免重复按 %Y%m%d 解析失败）
        df_stocks['trade_date'] = pd.to_datetime(df_stocks['trade_date'])
        print("正在计算所有日期的因子...")
        factor_parts = []
        for _, grp in df_stocks.groupby("ts_code", sort=False):
            factor_parts.append(calculate_factors(grp.copy()))
        df_with_factors = pd.concat(factor_parts, ignore_index=True)
        print("因子计算完毕。")

        all_trade_dates = sorted(df_with_factors["trade_date"].unique(), reverse=True)
        latest_date = all_trade_dates[0]
        prev_date = all_trade_dates[1] if len(all_trade_dates) > 1 else None

        df_latest = df_with_factors[df_with_factors["trade_date"] == latest_date].copy()
        df_latest_scored = score_cross_section(df_latest)
        n_eligible = int(df_latest_scored[PRIMARY_ELIGIBLE_COL].sum())
        print(f"可评分标的: {n_eligible} / {len(df_latest_scored)}")

        if n_eligible < TOP_N:
            print(f"警告：可评分标的不足 {TOP_N} 只，请检查历史回补是否完成。")

        if prev_date:
            df_prev = df_with_factors[df_with_factors["trade_date"] == prev_date].copy()
            df_prev_scored = score_cross_section(df_prev)
            rank_prev = df_prev_scored[df_prev_scored["score_eligible_new"]][
                ["ts_code", PRIMARY_RANK_COL]
            ].rename(columns={PRIMARY_RANK_COL: "rank_prev"})
            df_latest_scored = pd.merge(df_latest_scored, rank_prev, on="ts_code", how="left")
            df_latest_scored["rank_change"] = (
                df_latest_scored["rank_prev"].fillna(99) - df_latest_scored[PRIMARY_RANK_COL]
            )
        else:
            df_latest_scored["rank_change"] = 0

        df_top_n = attach_stock_names(top_n_eligible(df_latest_scored, TOP_N))
        score_col = PRIMARY_SCORE_COL

        print(
            f"\n明日操作指引: [买入/持有] 以下 Top {TOP_N} 股票组合 "
            f"(基于 {pd.to_datetime(latest_date).strftime('%Y-%m-%d')}，仅可评分池)"
        )
        print("-------------------------------------------------------------")

        output_cols = [
            "ts_code",
            "name",
            "close",
            score_col,
            PRIMARY_RANK_COL,
            "rank_change",
            "factors_valid_count_new",
            "score_pullback_20",
            "vol_factor",
        ]
        output_df = df_top_n[output_cols].copy()
        output_df[PRIMARY_RANK_COL] = output_df[PRIMARY_RANK_COL].astype(int)
        output_df["rank_change"] = output_df["rank_change"].astype(int)

        print(output_df.to_string(index=False))
        print("-------------------------------------------------------------")
        print("注: rank_change 为正表示排名上升；不可评分标的（历史<61日或因子缺失）不参与排名。")

    except Exception as e:
        print(f"\n执行过程中出现错误: {e}")

if __name__ == "__main__":
    main()
