# -*- coding: utf-8 -*-
import os
import pandas as pd
import tushare as ts
import time
from datetime import datetime

from scoring import MIN_TRADING_DAYS

from universe import CANDIDATE_TS_CODES
from tushare_secrets import get_tushare_token
from universe_sync import analyze_pool_membership, format_pool_sync_summary, save_pool_sync


# --- 1. 参数设置 ---

# 数据下载时间区间
START_DATE = '20220101'
END_DATE = datetime.now().strftime('%Y%m%d')

# 输出文件路径
OUTPUT_DIR = './data'
OUTPUT_PATH = os.path.join(OUTPUT_DIR, 'input_data.csv')

def main():
    """主函数，用于下载和处理数据"""
    # --- 2. 初始化 Tushare ---
    _token = get_tushare_token()
    if not _token:
        print("Tushare Pro 初始化失败：未检测到 Token。请配置 TUSHARE_TOKEN 环境变量或 tushare_token.txt")
        return
    try:
        pro = ts.pro_api(_token)
        print("Tushare Pro 初始化成功。")
    except Exception as e:
        print(f"Tushare Pro 初始化失败，请检查您的 Token 设置: {e}")
        return

    if not CANDIDATE_TS_CODES:
        print("错误：候选股票池 `CANDIDATE_TS_CODES` 为空。")
        print("请编辑本脚本，在列表中填入您想分析的 ts_code。")
        return

    existing_df = None
    if os.path.exists(OUTPUT_PATH):
        print(f"检测到已存在的历史数据文件: {OUTPUT_PATH}")
        existing_df = pd.read_csv(OUTPUT_PATH, parse_dates=['trade_date'])

    pool_info_pre = analyze_pool_membership(existing_df)
    print("\n--- 股票池同步检查（下载前）---")
    print(format_pool_sync_summary(pool_info_pre))
    force_backfill = set(pool_info_pre.get("need_backfill") or [])

    print(f"准备为 {len(CANDIDATE_TS_CODES)} 只股票同步 {START_DATE} 到 {END_DATE} 的日线数据...")
    new_data_list = []
    backfill_count = 0
    incremental_count = 0
    attempted_codes: list[str] = []
    failed_codes: list[str] = []

    # --- 3. 按股票决定全量回补或增量更新 ---
    for i, ts_code in enumerate(CANDIDATE_TS_CODES):
        stock_start = START_DATE
        if existing_df is not None:
            stock_hist = existing_df[existing_df['ts_code'] == ts_code]
            if ts_code in force_backfill:
                stock_start = START_DATE
                mode = 'backfill'
                backfill_count += 1
            elif len(stock_hist) >= MIN_TRADING_DAYS:
                latest_stock_date = pd.to_datetime(stock_hist['trade_date'].max())
                stock_start = (latest_stock_date + pd.Timedelta(days=1)).strftime('%Y%m%d')
                mode = 'incremental'
            else:
                stock_start = START_DATE
                mode = 'backfill'
                backfill_count += 1
        else:
            mode = 'backfill'
            backfill_count += 1

        if stock_start > END_DATE:
            print(f"  [ {i+1} / {len(CANDIDATE_TS_CODES)} ] {ts_code} 已是最新，跳过")
            continue

        incremental_count += 1 if mode == 'incremental' else 0
        attempted_codes.append(ts_code)
        print(f"  [ {i+1} / {len(CANDIDATE_TS_CODES)} ] {ts_code} ({mode}) {stock_start} -> {END_DATE}")
        try:
            df = pro.daily(ts_code=ts_code, start_date=stock_start, end_date=END_DATE)
            if df is not None and not df.empty:
                new_data_list.append(df)
            time.sleep(0.3)
        except Exception as e:
            failed_codes.append(ts_code)
            print(f"  下载 {ts_code} 时发生错误: {e}")

    # --- 硬失败保护：避免接口异常时静默沿用旧行情（对交易系统是致命的）---
    if attempted_codes and not new_data_list and len(failed_codes) == len(attempted_codes):
        print("\n" + "!" * 60)
        print(f"严重错误：{len(attempted_codes)} 只股票全部下载失败，未获取到任何新行情。")
        print("拒绝写入（否则会静默沿用旧数据）。请排查：")
        print("  1) 是否被系统代理污染：Tushare 走明文 HTTP http://api.tushare.pro，")
        print("     若报 'Expecting value: line 1 column 1 (char 0)'，说明代理转发明文 HTTP 异常。")
        print("     已由 tushare_secrets.ensure_tushare_no_proxy() 自动绕过；也可在 shell 中：")
        print("       export no_proxy=\"api.tushare.pro,api.waditu.com\"")
        print("  2) Token 是否失效 / 积分是否不足（单独跑一次 pro.daily 验证）。")
        print("!" * 60)
        raise SystemExit(2)

    pool_info = analyze_pool_membership(existing_df)
    print("\n--- 股票池同步检查 ---")
    print(format_pool_sync_summary(pool_info))

    if new_data_list:
        print(f"\n下载完成：回补 {backfill_count} 只，增量 {incremental_count} 只。开始合并处理...")
        new_df = pd.concat(new_data_list, ignore_index=True)
        new_df['trade_date'] = pd.to_datetime(new_df['trade_date'], format='%Y%m%d')
        if existing_df is not None:
            final_df = pd.concat([existing_df, new_df], ignore_index=True)
        else:
            final_df = new_df
    elif existing_df is not None:
        print("无新行情下载，仅同步股票池成员。")
        final_df = existing_df.copy()
        if final_df['trade_date'].dtype == object:
            final_df['trade_date'] = pd.to_datetime(final_df['trade_date'])
    else:
        print("无本地数据且未下载到任何数据，脚本结束。")
        save_pool_sync(pool_info, {"backfill_count": backfill_count, "incremental_count": incremental_count})
        return

    before_n = final_df['ts_code'].nunique()
    final_df = final_df[final_df['ts_code'].isin(CANDIDATE_TS_CODES)]
    after_n = final_df['ts_code'].nunique()

    final_df = final_df.drop_duplicates(subset=['ts_code', 'trade_date'])
    final_df = final_df.sort_values(by=['ts_code', 'trade_date']).reset_index(drop=True)

    required_cols = ['trade_date', 'ts_code', 'open', 'high', 'low', 'close', 'vol', 'amount']
    final_df = final_df[required_cols]

    if not os.path.exists(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)

    final_df['trade_date'] = pd.to_datetime(final_df['trade_date']).dt.strftime('%Y-%m-%d')
    final_df.to_csv(OUTPUT_PATH, index=False)

    pool_info_post = analyze_pool_membership(
        pd.read_csv(OUTPUT_PATH, parse_dates=['trade_date'])
    )
    print("\n--- 股票池同步检查（写入后）---")
    print(format_pool_sync_summary(pool_info_post))

    save_pool_sync(
        pool_info_post,
        {
            "backfill_count": backfill_count,
            "incremental_count": incremental_count,
            "pruned_from_file": before_n - after_n,
        },
    )

    print("\n数据处理完毕！")
    print(f"  - 总行数: {len(final_df)}")
    print(f"  - 股票数量: {after_n}（与股票池一致）")
    print(f"  - 数据已保存到: {OUTPUT_PATH}")
    print(f"  - 股票池同步记录: ./output/pool_sync.json")


if __name__ == "__main__":
    main()
