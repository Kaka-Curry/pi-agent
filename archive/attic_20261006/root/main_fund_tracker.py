"""主力资金追踪 v2.0 — tushare pro 全批量模式（官方权威数据）
数据源: tushare pro (moneyflow 按 trade_date 批量 + daily 批量 + daily_basic 批量)
      ✅ 全市场一次调用, 秒级完成 (v1.0 新浪轮询165只需2-3分钟)
      ✅ 官方四档口径 (小/中/大/特大单), 主力 = 大单+特大单净额, 可追溯
输出:  1) 主力净流入榜(池内Top/Bottom) 2) 持仓6只明细 3) V3 Top20交叉验证 4) CSV存档
单位约定: 所有 *_wan 字段 = 万元 (÷1e4 = 亿元); 与新浪旧口径(元)不同, 报告层统一换算
用法:   python3 main_fund_tracker.py [YYYYMMDD]   # 可选指定交易日, 默认最新
"""
import os, sys, time, json
import pandas as pd

BASE = "/Users/kaka/stock 0518/adaptive_factor_search"
OUT_CSV = os.path.join(BASE, 'output/fund_flow_daily.csv')
SCORES = os.path.join(BASE, 'output/_archive/recap/20260729/scores_all_20260729_20260730_200855.csv')
INPUT_DATA = os.path.join(BASE, 'data/input_data.csv')

def get_pro():
    import tushare as ts
    from tushare_secrets import get_tushare_token
    tok = get_tushare_token()
    if not tok:
        raise RuntimeError("未检测到 Tushare Token，请配置 TUSHARE_TOKEN 或 tushare_token.txt")
    # ⚠️ 必须显式传token: ts.pro_api() 无参不读环境变量, 会误报"token不对"
    return ts.pro_api(tok)

def last_trade_dates(n=6):
    """从本地 input_data.csv 取最近n个交易日(升序), 返回 YYYYMMDD 列表(含最新)"""
    df = pd.read_csv(INPUT_DATA, usecols=['trade_date'])
    dates = sorted(set(df['trade_date'].str.replace('-', '', regex=False)))
    return dates[-n:]

def main():
    pro = get_pro()
    args = sys.argv[1:]
    target = args[0] if args else last_trade_dates(1)[-1]
    print(f"🎯 tushare pro 全池主力资金扫描 | 目标日: {target}\n")

    # 1. 加载池子 + V3评分
    scores = pd.read_csv(SCORES)
    pool = scores[['ts_code', 'name', 'rank_today_v3', 'score_v3', 'bias_ma20', 'ret_1d']].copy()
    pool = pool.rename(columns={'rank_today_v3': 'rank_v3'})
    print(f"📦 评分池: {len(pool)} 只 (V3数据日 {scores['trade_date'].max() if 'trade_date' in scores.columns else '?'})")

    # 2. 批量拉取: 当日 moneyflow + daily + daily_basic
    print("⏳ 批量拉取 tushare (moneyflow/daily/daily_basic) ...")
    mf = pro.moneyflow(trade_date=target)
    print(f"   ✅ moneyflow: 全市场 {len(mf)} 只")
    time.sleep(0.4)
    dy = pro.daily(trade_date=target)
    print(f"   ✅ daily: 全市场 {len(dy)} 只")
    time.sleep(0.4)
    db = pro.daily_basic(trade_date=target)
    print(f"   ✅ daily_basic: 全市场 {len(db)} 只")

    # 3. 5日累计: 前5个交易日批量拉 moneyflow
    dates5 = [d for d in last_trade_dates(6) if d <= target][-5:]
    mf5 = {}
    for d in dates5:
        try:
            mf5[d] = pro.moneyflow(trade_date=d)
            print(f"   ✅ moneyflow {d}: {len(mf5[d])} 只")
        except Exception as e:
            print(f"   ⚠️ moneyflow {d} 失败: {str(e)[:40]}")
        time.sleep(0.4)

    # 4. 合并当日数据
    m = mf.merge(dy[['ts_code', 'close', 'pct_chg', 'amount']], on='ts_code', how='left')
    m = m.merge(db[['ts_code', 'pe', 'pb', 'total_mv']], on='ts_code', how='left')
    # 主力净额(万元) = (买大单+买特大单 - 卖大单 - 卖特大单)
    m['main_net_wan'] = (m['buy_lg_amount'] + m['buy_elg_amount']
                         - m['sell_lg_amount'] - m['sell_elg_amount'])
    m['super_big_wan'] = m['buy_elg_amount'] - m['sell_elg_amount']      # 特大单
    m['big_wan'] = m['buy_lg_amount'] - m['sell_lg_amount']              # 大单
    m['mid_wan'] = m['buy_md_amount'] - m['sell_md_amount']              # 中单
    m['small_wan'] = m['buy_sm_amount'] - m['sell_sm_amount']            # 小单
    # 主力净占比% = 主力净额(元) / 成交额(元, daily.amount单位=千元)
    m['main_ratio_pct'] = m['main_net_wan'] * 1e4 / (m['amount'] * 1e3) * 100
    m = m.rename(columns={'pct_chg': 'chg_pct'})

    # 5日累计(万元)
    five = pd.concat(mf5.values(), ignore_index=True) if mf5 else pd.DataFrame()
    if len(five):
        five['net5'] = (five['buy_lg_amount'] + five['buy_elg_amount']
                        - five['sell_lg_amount'] - five['sell_elg_amount'])
        five = five.groupby('ts_code')['net5'].sum().reset_index()
        m = m.merge(five, on='ts_code', how='left')
        m['main_net_5d_wan'] = m['net5'].fillna(0)
        m = m.drop(columns=['net5'])
    else:
        m['main_net_5d_wan'] = 0.0

    # 5. 池内过滤 + 对齐V3
    today = m[m['ts_code'].isin(pool['ts_code'])].copy()
    today = today.merge(pool[['ts_code', 'name', 'rank_v3', 'score_v3']], on='ts_code', how='left')
    today['date'] = pd.to_datetime(target, format='%Y%m%d').strftime('%Y-%m-%d')
    print(f"🎯 池内覆盖: {len(today)}/{len(pool)}\n")

    # 6. 存档（追加, 同 ts_code+date 覆盖）
    keep = ['ts_code', 'name', 'rank_v3', 'score_v3', 'date', 'close', 'chg_pct',
            'main_net_wan', 'main_ratio_pct', 'super_big_wan', 'big_wan', 'mid_wan',
            'small_wan', 'main_net_5d_wan', 'pe', 'pb', 'total_mv']
    df = today[keep].copy()
    if os.path.exists(OUT_CSV):
        old = pd.read_csv(OUT_CSV)
        df = pd.concat([old, df]).drop_duplicates(subset=['ts_code', 'date'], keep='last')
    df.to_csv(OUT_CSV, index=False)
    print(f"💾 已存档: {OUT_CSV} ({len(df)} 行)\n")

    # ═══════════ 报告输出 ═══════════
    print("=" * 84)
    print(f"📊 池内主力净流入 TOP15 ({target})  [主力=大单+特大单净额]")
    print("=" * 84)
    for _, r in today.nlargest(15, 'main_net_wan').iterrows():
        print(f"  🟢 {r['name']:<8} rank#{int(r['rank_v3']):>3} 净流入{r['main_net_wan']/1e4:+.2f}亿 "
              f"占比{r['main_ratio_pct']:+.1f}% 涨跌{r['chg_pct']:+.1f}% 5日{r['main_net_5d_wan']/1e4:+.2f}亿")

    print("\n" + "=" * 84)
    print(f"🔻 池内主力净流出 TOP10 ({target})")
    print("=" * 84)
    for _, r in today.nsmallest(10, 'main_net_wan').iterrows():
        print(f"  🔴 {r['name']:<8} rank#{int(r['rank_v3']):>3} 净流出{r['main_net_wan']/1e4:+.2f}亿 "
              f"占比{r['main_ratio_pct']:+.1f}% 涨跌{r['chg_pct']:+.1f}% 5日{r['main_net_5d_wan']/1e4:+.2f}亿")

    hold = {'300054.SZ': '鼎龙', '300604.SZ': '长川', '301205.SZ': '联特',
            '688012.SH': '中微', '688019.SH': '安集', '688120.SH': '华海'}
    print("\n" + "=" * 84)
    print(f"💼 持仓6只主力资金 ({target})")
    print("=" * 84)
    for code, name in hold.items():
        r = today[today['ts_code'] == code]
        if r.empty:
            print(f"  ❌ {name} 无数据"); continue
        r = r.iloc[0]
        flag = '🟢' if r['main_net_wan'] > 0 else '🔴'
        print(f"  {flag} {r['name']:<8} rank#{int(r['rank_v3']):>3} 净流入{r['main_net_wan']/1e4:+.2f}亿 "
              f"占比{r['main_ratio_pct']:+.1f}% 涨跌{r['chg_pct']:+.1f}% | 特大单{r['super_big_wan']/1e4:+.2f}亿 "
              f"5日{r['main_net_5d_wan']/1e4:+.2f}亿")

    print("\n" + "=" * 84)
    print(f"🔗 交叉验证: V3 Top20 vs 主力资金 ({target})")
    print("=" * 84)
    t20 = today[today['rank_v3'] <= 20].copy()
    hit = (t20['main_net_wan'] > 0).sum()
    print(f"  V3 Top20 中主力净流入>0: {hit}/20 = {hit/20*100:.0f}%")
    pos = t20[t20['main_net_wan'] > 0].nlargest(8, 'main_net_wan')
    neg = t20[t20['main_net_wan'] <= 0].nsmallest(5, 'main_net_wan')
    print("\n  ✅ V3高排名+主力买入 (强共识):")
    for _, r in pos.iterrows():
        print(f"    {r['name']:<8} rank#{int(r['rank_v3']):>2} 净流入{r['main_net_wan']/1e4:+.2f}亿 涨跌{r['chg_pct']:+.1f}%")
    print("\n  ⚠️ V3高排名但主力流出 (背离警示):")
    for _, r in neg.iterrows():
        print(f"    {r['name']:<8} rank#{int(r['rank_v3']):>2} 净流出{r['main_net_wan']/1e4:+.2f}亿 涨跌{r['chg_pct']:+.1f}%")

    print("\n" + "=" * 84)
    print("🏆 最优选择建议: 高V3排名 ∩ 主力净流入 (双重确认)")
    print("=" * 84)
    best = today[(today['rank_v3'] <= 30) & (today['main_net_wan'] > 0)].sort_values('main_net_wan', ascending=False)
    for _, r in best.head(10).iterrows():
        print(f"  ⭐ {r['name']:<8} rank#{int(r['rank_v3']):>2} v3={r['score_v3']:.3f} "
              f"净流入{r['main_net_wan']/1e4:+.2f}亿 5日{r['main_net_5d_wan']/1e4:+.2f}亿 涨跌{r['chg_pct']:+.1f}%")

if __name__ == '__main__':
    main()
