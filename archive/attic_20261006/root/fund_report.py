"""主力资金追踪报告 v2.0 — 从已存档CSV生成（tushare pro 口径）
单位约定: main_net_wan 等 *_wan 字段 = 万元, ÷1e4 = 亿元
（v1.0 新浪口径 netamount=元/1e8, 已被 tushare 万元口径取代）
"""
import pandas as pd, os

BASE = "/Users/kaka/stock 0518/adaptive_factor_search"
df = pd.read_csv(os.path.join(BASE, 'output/fund_flow_daily.csv'))
df['main_net_wan'] = pd.to_numeric(df['main_net_wan'], errors='coerce')
df['main_net_5d_wan'] = pd.to_numeric(df['main_net_5d_wan'], errors='coerce')
df['main_ratio_pct'] = pd.to_numeric(df['main_ratio_pct'], errors='coerce')
df['chg_pct'] = pd.to_numeric(df['chg_pct'], errors='coerce')
df['super_big_wan'] = pd.to_numeric(df['super_big_wan'], errors='coerce')
df['rank_v3'] = pd.to_numeric(df['rank_v3'], errors='coerce')

today = df[df['date'] == df['date'].max()]
dmax = df['date'].max()
print(f"📅 数据日: {dmax} | 覆盖 {len(today)} 只 | 存档 {len(df)} 行 | 口径: tushare pro\n")

# 1. 池内主力净流入 Top15
print("=" * 84)
print(f"📊 池内主力净流入 TOP15 ({dmax})   [单位: 亿元]")
print("=" * 84)
top = today.nlargest(15, 'main_net_wan')
for _, r in top.iterrows():
    print(f"  🟢 {r['name']:<8} rank#{int(r['rank_v3']):>3} 净流入{r['main_net_wan']/1e4:+.2f}亿 "
          f"占比{r['main_ratio_pct']:+.1f}% 涨跌{r['chg_pct']:+.1f}% 5日{r['main_net_5d_wan']/1e4:+.2f}亿")

# 2. 池内主力净流出 Top10
print("\n" + "=" * 84)
print(f"🔻 池内主力净流出 TOP10 ({dmax})")
print("=" * 84)
bot = today.nsmallest(10, 'main_net_wan')
for _, r in bot.iterrows():
    print(f"  🔴 {r['name']:<8} rank#{int(r['rank_v3']):>3} 净流出{r['main_net_wan']/1e4:+.2f}亿 "
          f"占比{r['main_ratio_pct']:+.1f}% 涨跌{r['chg_pct']:+.1f}% 5日{r['main_net_5d_wan']/1e4:+.2f}亿")

# 3. 持仓6只
hold = {'300054.SZ': '鼎龙', '300604.SZ': '长川', '301205.SZ': '联特',
        '688012.SH': '中微', '688019.SH': '安集', '688120.SH': '华海'}
print("\n" + "=" * 84)
print(f"💼 持仓6只主力资金 ({dmax})")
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

# 4. V3 Top20 交叉验证
print("\n" + "=" * 84)
print(f"🔗 交叉验证: V3 Top20 vs 主力资金 ({dmax})")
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

# 5. 最优选择
print("\n" + "=" * 84)
print("🏆 最优选择: V3排名≤30 ∩ 主力净流入>0 (双重确认)")
print("=" * 84)
best = today[(today['rank_v3'] <= 30) & (today['main_net_wan'] > 0)].sort_values('main_net_wan', ascending=False)
for _, r in best.head(12).iterrows():
    print(f"  ⭐ {r['name']:<8} rank#{int(r['rank_v3']):>2} v3={r['score_v3']:.3f} "
          f"净流入{r['main_net_wan']/1e4:+.2f}亿 5日{r['main_net_5d_wan']/1e4:+.2f}亿 涨跌{r['chg_pct']:+.1f}%")
