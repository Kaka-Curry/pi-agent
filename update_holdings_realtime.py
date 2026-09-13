"""【已停用 · 2026-09-03】用 westock 真实报价刷新 data/holdings.json 的 last_price。

⚠️ 本脚本已被 `refresh_prices.py` 取代，**执行会立即退出（退出码 2），不再改任何文件**。

停用原因 —— 它是一个「写回过期数据」的地雷：
  1. PRICES 是 **2026-08-14 的冻结快照**，12 只全是 2026-08 前的老持仓；
     脚本名却叫 realtime，是干这活最像样的入口，谁顺手跑谁中招。
  2. 它会 `json.dump(... open("data/holdings.json","w"))` **无备份直接覆盖权威账本**。
  3. 实测若现在误跑：当前 11 只持仓中有 2 只命中（长飞 393.46→355.18，**−9.7%**；
     东威 56.49→57.82，+2.4%），**其余 9 只保持新价** ——
     新旧混用比整体滞后更隐蔽：C1 价格新鲜度只会抓到那 2 只，另外 9 只照绿，
     于是报告看起来大体正常，实际账本已污染。
  4. 它打印 `refreshed N holdings last_price @ {today}`，
     **用运行日标注 8/14 的价格** —— 与 pm_decision_engine / portfolio_real_pnl
     同款的「as_of 造假」。

正确做法：
    ./.venv/bin/python refresh_prices.py [--sync-guardian]
它从 output/technicals/technicals_YYYYMMDD.csv 取最新收盘价、写前自动备份、
并在缺价时退出码 1。

下方的 PRICES 字典作为 2026-08-14 的历史记录保留，供回溯核对，不再执行。
"""
import json
import datetime
import sys

print("=" * 72)
print("⛔ update_holdings_realtime.py 已停用（2026-09-03）—— 拒绝执行。")
print("=" * 72)
print("  它内含的是 2026-08-14 的冻结价格，会无备份覆盖 data/holdings.json。")
print("  现在误跑会把长飞光纤写成 355.18（真实 393.46，−9.7%），")
print("  且只有 2/11 只命中 → 账本新旧混用，比整体滞后更难发现。")
print("")
print("  ✅ 请改用：  ./.venv/bin/python refresh_prices.py --sync-guardian")
print("")
sys.exit(2)

PRICES = {
    "688012.SH": 374.85,  # 中微公司
    "688146.SH": 300.96,  # 中船特气
    "688025.SH": 404.31,  # 杰普特
    "688700.SH": 57.82,   # 东威科技
    "300474.SZ": 52.00,   # 景嘉微
    "300657.SZ": 36.31,   # 弘信电子
    "601869.SH": 355.18,  # 长飞光纤
    "300548.SZ": 194.67,  # 长芯博创
    "300666.SZ": 255.90,  # 江丰电子
    "300394.SZ": 267.71,  # 天孚通信
    "301319.SZ": 115.12,  # 唯特偶
    "002957.SZ": 41.28,   # 科瑞技术
}

h = json.load(open("data/holdings.json"))
n = 0
for x in h:
    p = PRICES.get(x["ts_code"])
    if p:
        x["last_price"] = p
        x["pnl_pct"] = round((p - x["cost_price"]) / x["cost_price"] * 100, 2)
        n += 1
json.dump(h, open("data/holdings.json", "w"), ensure_ascii=False, indent=2)
total_mv = sum(x["shares"] * x["last_price"] for x in h)
print(f"refreshed {n} holdings last_price @ {datetime.date.today()}")
print(f"total market value = {total_mv:,.0f}")
for x in h:
    print(f"  {x['ts_code']} {x['name']:<6} {x['last_price']:>9.2f} "
          f"pnl={x['pnl_pct']:+.1f}%  mv={x['shares']*x['last_price']:,.0f}")
