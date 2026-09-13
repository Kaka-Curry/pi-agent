#!/usr/bin/env python3
"""拉取大盘指数近10日数据 + 全市场成交额/涨跌家数 (tushare)"""
import os, re, subprocess
import tushare as ts

# 从 zshrc 读 token
tok = ''
for src in [os.environ.get('TUSHARE_TOKEN',''), '~/.zshrc']:
    if src.startswith('~'):
        try:
            with open(os.path.expanduser(src)) as f:
                m = re.search(r'TUSHARE_TOKEN="([^"]+)"', f.read())
                if m: tok = m.group(1)
        except Exception: pass
    elif src:
        tok = src
    if tok: break

pro = ts.pro_api(tok)
codes = {'000001.SH':'上证指数','399001.SZ':'深证成指','399006.SZ':'创业板指',
         '000688.SH':'科创50','000300.SH':'沪深300','000852.SH':'中证1000'}
print("=== 大盘指数 近10个交易日 ===")
for code,name in codes.items():
    try:
        df = pro.index_daily(ts_code=code, start_date='20260720', end_date='20260731')
        df = df.sort_values('trade_date')
        rows = [f"{r.trade_date[4:6]}/{r.trade_date[6:8]} {r.close:.0f}({r.pct_chg:+.2f}%)" for _,r in df.iterrows()]
        print(f"{name}: " + " ".join(rows))
    except Exception as e:
        print(f"{name}: ERR {e}")

print("\n=== 全市场每日统计 (涨跌家数/成交额) ===")
try:
    df = pro.daily(trade_date='20260731')
    up = (df['pct_chg']>0).sum(); down=(df['pct_chg']<0).sum(); flat=(df['pct_chg']==0).sum()
    amt = df['amount'].sum()/1e6  # 千元->亿
    print(f"7/31: 上涨{up} 下跌{down} 平盘{flat} | 全市场成交额≈{amt:.0f}亿")
except Exception as e:
    print(f"ERR {e}")
