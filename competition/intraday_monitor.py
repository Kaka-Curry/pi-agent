#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
小7 · A股竞赛盘中机会监控
- 读取 competition_state.json 的 orders
- 用腾讯行情接口拉实时价(盘中)
- 状态机: pending → triggered(通知买入) / failed(失效) / skipped(高开过热放弃)
- 非空 stdout 才会被 no_agent cron 投递到微信; 无变化则静默
运行: python3 intraday_monitor.py
"""
import json, os, sys, subprocess, datetime, re

BASE = "/Users/kaka/stock 0518/adaptive_factor_search/competition"
STATE = os.path.join(BASE, "competition_state.json")
MEM = os.path.join(BASE, "intraday_state.json")

def get_quotes(codes):
    """codes: ['sh688195', ...] -> {code: {price,prev,open,high,low,ts}} 腾讯接口"""
    if not codes:
        return {}
    url = "http://qt.gtimg.cn/q=" + ",".join(codes)
    try:
        r = subprocess.run(["curl", "-s", "--max-time", "10", url],
                           capture_output=True, text=True)
        raw = r.stdout.encode('latin1', errors='ignore').decode('gbk', errors='ignore')
    except Exception as e:
        return {}
    out = {}
    for line in raw.split(';'):
        m = re.match(r'v_(\w+)="(.*)"', line.strip())
        if not m:
            continue
        code, data = m.group(1), m.group(2)
        f = data.split('~')
        if len(f) < 35:
            continue
        try:
            out[code] = {
                'name': f[1], 'price': float(f[3]), 'prev': float(f[4]),
                'open': float(f[5]), 'high': float(f[33]), 'low': float(f[34]),
                'ts': f[30],
            }
        except (ValueError, IndexError):
            continue
    return out

def to_tx_code(ts_code):
    """688195.SH -> sh688195; 600183.SH -> sh600183; 000300.SH -> sh000300"""
    code, market = ts_code.split('.')
    return ('sh' if market == 'SH' else 'sz') + code

def main():
    now = datetime.datetime.now()
    today = now.strftime('%Y-%m-%d')
    if not os.path.exists(STATE):
        print(f"【小7·监控异常】找不到竞赛状态文件 {STATE}")
        return
    data = json.load(open(STATE, encoding='utf-8'))
    orders = data.get('orders', [])
    # 只监控今天的订单
    orders = [o for o in orders if o.get('date') == today]
    if not orders:
        return  # 今天无订单 → 静默

    mem = {}
    if os.path.exists(MEM):
        mem = json.load(open(MEM, encoding='utf-8'))

    # 额外监控大盘(沪深300)用于尾盘翻绿判断
    tx_codes = [to_tx_code(o['code']) for o in orders] + ['sh000300']
    quotes = get_quotes(tx_codes)

    msgs = []
    for o in orders:
        code = o['code']
        tx = to_tx_code(code)
        q = quotes.get(tx)
        if not q:
            continue
        key = code
        prev_status = mem.get(key, {}).get('status', 'pending')
        status = prev_status
        price = q['price']
        prev_close = q['prev']
        if prev_close <= 0:
            continue
        chg_pct = (price / prev_close - 1) * 100
        hi_open = (q['open'] / prev_close - 1) * 100 if q['open'] > 0 else 0
        t = now.strftime('%H:%M')

        # 已终结的状态不再重复通知
        if prev_status in ('triggered', 'failed', 'skipped'):
            continue

        # 规则1: 高开过热 → 放弃 (开盘后1小时内判断)
        if now.hour == 9 or (now.hour == 10 and now.minute < 15):
            if hi_open > o.get('high_open_ban_pct', 2.5):
                status = 'skipped'
                msgs.append(f"⏭️ 【放弃】{o['name']}({code}) 高开{hi_open:+.1f}% > {o.get('high_open_ban_pct',2.5)}% 过热, 不追。现价{price:.2f}。")

        # 规则2: 回踩低吸区间
        lo, hi = o.get('trigger_lo'), o.get('trigger_hi')
        if status == 'pending' and lo and hi:
            if lo <= q['low'] <= hi and price >= lo:
                status = 'triggered'
                msgs.append(f"🎯 【买入信号】{o['name']}({code}) 回踩至{lo}~{hi}区间企稳, 现价{price:.2f}({chg_pct:+.1f}%)。动作: {o.get('action','买入')}。仓位{o.get('position_pct')}%。止损{o.get('stop')}。退出: {o.get('exit')}。")

        # 规则3: 尾盘确认 (14:30后站稳确认价)
        confirm = o.get('confirm_price')
        if status == 'pending' and confirm and now.hour >= 14 and now.minute >= 30:
            if price >= confirm:
                status = 'triggered'
                msgs.append(f"🎯 【尾盘确认】{o['name']}({code}) 14:30后站稳{confirm}, 现价{price:.2f}({chg_pct:+.1f}%)。动作: {o.get('action','买入')}。仓位{o.get('position_pct')}%。止损{o.get('stop')}。")

        # 规则4: 失效(跌破失效价)
        invalid = o.get('invalidate_price')
        if status == 'pending' and invalid and price < invalid:
            status = 'failed'
            msgs.append(f"❌ 【失效】{o['name']}({code}) 跌破失效价{invalid}, 现价{price:.2f}。今日放弃, 等下一交易日。")

        # 规则5: 大盘尾盘翻绿 → 全部放弃
        if status == 'pending' and now.hour >= 14 and now.minute >= 30:
            idx = quotes.get('sh000300')
            if idx and idx['price'] < idx['prev']:
                status = 'skipped'
                msgs.append(f"⏭️ 【放弃】{o['name']}({code}) 沪深300尾盘翻绿({idx['price']:.1f} vs 昨收{idx['prev']:.1f}), 纪律空仓。")

        mem[key] = {'status': status, 'price': price, 'time': t,
                    'name': o['name'], 'updated': now.isoformat()}

    json.dump(mem, open(MEM, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    if msgs:
        print("\n".join(msgs))

if __name__ == '__main__':
    main()
