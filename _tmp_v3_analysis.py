import csv
from collections import defaultdict

# ===== 1. 读取7/21（昨日）的 scores_all =====
yesterday_rows = []
with open('/Users/kaka/stock 0518/adaptive_factor_search/output/_archive/recap/20260721/scores_all_20260721.csv', 'r', encoding='utf-8-sig') as f:
    reader = csv.DictReader(f)
    for row in reader:
        if row.get('name'):
            yesterday_rows.append({
                'name': row['name'],
                'ts_code': row.get('ts_code', ''),
                'rank_v3': int(float(row.get('rank_today_v3', '999'))) if row.get('rank_today_v3', '').strip() else 999,
                'score_v3': float(row.get('score_v3', 0)) if row.get('score_v3', '').strip() else 0,
                'ret_1d_yesterday': float(row.get('ret_1d', 0)) if row.get('ret_1d', '').strip() else 0,
                'bias_ma20': float(row.get('bias_ma20', 0)) if row.get('bias_ma20', '').strip() else 0,
                'launch': float(row.get('score_v3_launch', 0)) if row.get('score_v3_launch', '').strip() else 0,
                'reversal': float(row.get('score_v3_reversal', 0)) if row.get('score_v3_reversal', '').strip() else 0,
                'rhythm': float(row.get('score_v3_rhythm', 0)) if row.get('score_v3_rhythm', '').strip() else 0,
                'macd_trend': float(row.get('score_macd_trend', 0)) if row.get('score_macd_trend', '').strip() else 0,
                'vol_ratio': float(row.get('vol_day_ratio', 0)) if row.get('vol_day_ratio', '').strip() else 0,
            })

# 昨天 V3 Top20
yesterday_top20 = sorted([r for r in yesterday_rows if r['rank_v3'] <= 20], key=lambda x: x['rank_v3'])
print("昨日(7/21) V3 Top20:")
print(f"{'排名':>4} {'名称':<10} {'V3评分':<8} {'7/21涨幅':<10} {'乖离MA20':<10}")
print("-" * 60)
for r in yesterday_top20[:20]:
    print(f"{r['rank_v3']:>4} {r['name']:<10} {r['score_v3']:.4f} {r['ret_1d_yesterday']*100:>+6.2f}% {r['bias_ma20']*100:>+6.2f}%")

# ===== 2. 读取7/22（今日）的 scores_all =====
today_rows = {}
with open('/Users/kaka/stock 0518/adaptive_factor_search/output/recap/scores_all_20260722.csv', 'r', encoding='utf-8-sig') as f:
    reader = csv.DictReader(f)
    for row in reader:
        if row.get('name'):
            today_rows[row['name'].strip()] = {
                'name': row['name'].strip(),
                'ts_code': row.get('ts_code', ''),
                'rank_v3': int(float(row.get('rank_today_v3', '999'))) if row.get('rank_today_v3', '').strip() else 999,
                'score_v3': float(row.get('score_v3', 0)) if row.get('score_v3', '').strip() else 0,
                'ret_1d_today': float(row.get('ret_1d', 0)) if row.get('ret_1d', '').strip() else 0,
                'bias_ma20': float(row.get('bias_ma20', 0)) if row.get('bias_ma20', '').strip() else 0,
                'vol_ratio': float(row.get('vol_day_ratio', 0)) if row.get('vol_day_ratio', '').strip() else 0,
                'launch': float(row.get('score_v3_launch', 0)) if row.get('score_v3_launch', '').strip() else 0,
                'rhythm': float(row.get('score_v3_rhythm', 0)) if row.get('score_v3_rhythm', '').strip() else 0,
            }

# ===== 3. 昨天V3 Top20 → 今天实际表现 =====
print("\n\n===== 🎯 真实预测力检验：昨日(7/21) V3 Top20 → 今日(7/22)涨幅 =====")
print(f"{'排名':>4} {'名称':<10} {'昨日V3':<8} {'7/21涨':<10} {'7/22涨':<10} {'今日排名':<8} {'累计2日':<10} {'状态'}")
print("-" * 85)

hits = 0
total_2d_ret = 0
ret_today_list = []
for r in yesterday_top20[:20]:
    name = r['name']
    today = today_rows.get(name, {})
    ret_today_val = today.get('ret_1d_today', 0) if today else 0
    cum_2d = r['ret_1d_yesterday'] + ret_today_val
    total_2d_ret += cum_2d
    ret_today_list.append(ret_today_val)
    
    if ret_today_val * 100 >= 2:
        status = "🟢继续涨"
    elif ret_today_val * 100 >= 0:
        status = "🟡持平"
    elif ret_today_val * 100 >= -2:
        status = "🟠小回"
    else:
        status = "🔴回调"
    
    today_rank = today.get('rank_v3', '-') if today else '-'
    if isinstance(today_rank, int):
        rn_str = f"#{today_rank}"
        if today_rank <= 20:
            hits += 1
    else:
        rn_str = "-"
    
    print(f"{r['rank_v3']:>4} {name:<10} {r['score_v3']:.4f} {r['ret_1d_yesterday']*100:>+6.2f}% {ret_today_val*100:>+6.2f}% {rn_str:>6} {cum_2d*100:>+6.2f}% {status}")

avg_today_ret = sum(ret_today_list) / len(ret_today_list) * 100
print(f"\n📊 昨日Top20今日平均涨幅: {avg_today_ret:+.2f}%")
print(f"📊 2日累计平均涨幅: {total_2d_ret/20*100:+.2f}%")
print(f"📊 今日仍留在V3 Top20的: {hits}/20")

# 继续涨的数量
up_continue = sum(1 for r, t in zip(yesterday_top20[:20], ret_today_list) if t > 0)
print(f"📊 今日继续上涨: {up_continue}/20")
print(f"📊 今日回调(>-2%): {sum(1 for t in ret_today_list if -0.02 <= t < 0)}/20")
print(f"📊 今日深回调(<-2%): {sum(1 for t in ret_today_list if t < -0.02)}/20")

# ===== 4. 今日(7/22) V3 Top20 =====
today_top20_list = sorted(today_rows.values(), key=lambda x: x['rank_v3'])
print(f"\n\n===== 📋 今日(7/22) V3 Top20（系统最新排名） =====")
print(f"{'排名':>4} {'名称':<10} {'V3评分':<8} {'今日涨幅':<10} {'乖离MA20':<10} {'量比':<8}")
print("-" * 70)
for r in today_top20_list[:20]:
    print(f"{r['rank_v3']:>4} {r['name']:<10} {r['score_v3']:.4f} {r['ret_1d_today']*100:>+6.2f}% {r['bias_ma20']*100:>+6.2f}% {r['vol_ratio']:.2f}")

# ===== 5. 全市场概况 =====
all_today = list(today_rows.values())
avg_ret = sum(r['ret_1d_today'] for r in all_today) / len(all_today)
up = sum(1 for r in all_today if r['ret_1d_today'] > 0)
down = sum(1 for r in all_today if r['ret_1d_today'] < 0)
flat = len(all_today) - up - down
print(f"\n\n===== 📊 全池概况（7/22） =====")
print(f"全池样本: {len(all_today)} 只")
print(f"上涨: {up} / 下跌: {down} / 平盘: {flat}")
print(f"池均涨幅: {avg_ret*100:+.2f}%")

print(f"\n今日涨幅Top5:")
for r in sorted(all_today, key=lambda x: x['ret_1d_today'], reverse=True)[:5]:
    print(f"  {r['name']:<10} {r['ret_1d_today']*100:>+6.2f}% V3#{r['rank_v3']}")
print(f"\n今日跌幅Top5:")
for r in sorted(all_today, key=lambda x: x['ret_1d_today'])[:5]:
    print(f"  {r['name']:<10} {r['ret_1d_today']*100:>+6.2f}% V3#{r['rank_v3']}")

# ===== 6. 板块集中度分析 =====
print(f"\n\n===== 🏭 板块集中度分析 =====")
# 粗略按名称关键字分板块
sector_map = {}
for r in all_today:
    name = r['name']
    if any(kw in name for kw in ['长川', '北方华创', '华海清科', '中微公司', '拓荆科技', '芯源微', '华兴源创', '精智达', '盛美上海', '至纯科技']):
        sector = '半导体设备'
    elif any(kw in name for kw in ['中际', '新易盛', '天孚', '联特', '光迅', '德科立', '博创', '剑桥']):
        sector = '光模块/CPO'
    elif any(kw in name for kw in ['佰维', '江波龙', '朗科', '德明利']):
        sector = '存储'
    elif any(kw in name for kw in ['寒武纪', '海光', '景嘉微', '龙芯']):
        sector = 'AI芯片'
    elif any(kw in name for kw in ['沪电', '深南', '鹏鼎', '东山精密']):
        sector = 'PCB'
    elif any(kw in name for kw in ['紫光', '长电', '通富', '华天', '甬矽']):
        sector = '封测'
    elif any(kw in name for kw in ['澜起', '韦尔', '卓胜微', '圣邦']):
        sector = '芯片设计'
    elif any(kw in name for kw in ['金山', '用友', '恒生', '广联达', '中科曙光']):
        sector = '软件/算力'
    elif any(kw in name for kw in ['中芯', '华虹']):
        sector = '晶圆代工'
    elif any(kw in name for kw in ['TCL', '京东方', '彩虹']):
        sector = '面板'
    elif any(kw in name for kw in ['兆易', '北京君正', '普冉', '东芯', '恒烁']):
        sector = '存储芯片'
    elif any(kw in name for kw in ['宁德', '亿纬', '阳光电源', '德业']):
        sector = '新能源'
    else:
        sector = '其他'
    
    if r['rank_v3'] <= 20:
        sector_map[sector] = sector_map.get(sector, 0) + 1

print(f"今日V3 Top20板块分布:")
total_in_20 = sum(sector_map.values())
for s, c in sorted(sector_map.items(), key=lambda x: -x[1]):
    print(f"  {s}: {c}只 ({c/total_in_20*100:.0f}%)")
