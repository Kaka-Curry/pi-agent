"""板块资金月度走势分析 v1.1 (8/2) — 断点续跑版
以史为鉴：过去一个月(7/1-7/31)全市场资金流 → 申万L1/L2行业聚合 → 板块资金轮动全景
数据源: tushare moneyflow (全市场批量, 万元) + index_classify/index_member_all (申万)
主力口径: 大单+特大单净额 = (buy_lg-sell_lg)+(buy_elg-sell_elg)
缓存: output/_cache/sector_members.csv + output/_cache/mf_{date}.csv (断点续跑)
输出:
  output/sector_fund_flow_20260701_20260731.csv  (L1行业×日期矩阵, 亿元)
  output/sector_fund_flow_l2_20260701_20260731.csv (L2细分×日期矩阵)
  output/sector_fund_flow_report_20260731.md     (分析报告数据底座)
"""
import tushare as ts
import pandas as pd
import time
import os

from tushare_secrets import get_tushare_token

TOKEN = get_tushare_token()
if not TOKEN:
    raise RuntimeError("未检测到 Tushare Token，请配置 TUSHARE_TOKEN 或 tushare_token.txt")
pro = ts.pro_api(TOKEN)

CACHE = "output/_cache"
os.makedirs(CACHE, exist_ok=True)
MEMBERS_CSV = f"{CACHE}/sector_members.csv"

OUT_CSV = "output/sector_fund_flow_20260701_20260731.csv"
OUT_CSV_L2 = "output/sector_fund_flow_l2_20260701_20260731.csv"
OUT_MD = "output/sector_fund_flow_report_20260731.md"

def fetch(fn, name, retries=4):
    """带指数退避重试的拉取"""
    for i in range(retries):
        try:
            return fn()
        except Exception as e:
            wait = 3 * (2 ** i)
            print(f"  ⚠️ {name} 第{i+1}次失败: {str(e)[:60]} → {wait}s后重试")
            time.sleep(wait)
    raise RuntimeError(f"{name} 重试{retries}次仍失败")

# ---------- 1. 交易日清单 ----------
cal = fetch(lambda: pro.trade_cal(exchange="SSE", start_date="20260625",
                                  end_date="20260731", is_open="1"), "trade_cal")
trade_dates = sorted(d for d in cal["cal_date"].tolist() if d >= "20260701")
print(f"交易日({len(trade_dates)}): {trade_dates}")

# ---------- 2. 申万 L1/L2 行业 + 成分股 (带缓存) ----------
if os.path.exists(MEMBERS_CSV):
    members = pd.read_csv(MEMBERS_CSV)
    l1_map = dict(zip(members["l1_code"].unique(), members.groupby("l1_code")["l1_name"].first()))
    l2_map = dict(zip(members["l2_code"].unique(), members.groupby("l2_code")["l2_name"].first()))
    print(f"成分股缓存命中: {len(members)}行, L1={len(l1_map)}")
else:
    print("拉取申万行业分类...")
    cls1 = fetch(lambda: pro.index_classify(level="L1", src="SW2021"), "index_classify L1")
    cls2 = fetch(lambda: pro.index_classify(level="L2", src="SW2021"), "index_classify L2")
    l1_map = dict(zip(cls1["index_code"], cls1["industry_name"]))
    l2_map = dict(zip(cls2["index_code"], cls2["industry_name"]))
    print("拉取申万L1成分股 (31次调用)...")
    member_rows = []
    for i, code in enumerate(l1_map.keys()):
        m = fetch(lambda c=code: pro.index_member_all(l1_code=c), f"member {l1_map[code]}")
        member_rows.append(m[["l1_code", "l1_name", "l2_code", "l2_name", "ts_code", "name"]])
        print(f"  [{i+1}/31] {l1_map[code]}: {len(m)}只")
        time.sleep(0.3)
    members = pd.concat(member_rows, ignore_index=True)
    members = members.drop_duplicates(subset=["ts_code", "l1_code", "l2_code"])
    members.to_csv(MEMBERS_CSV, index=False, encoding="utf-8-sig")
    print(f"成分股已缓存: {len(members)}行")

# ---------- 3. 逐日 moneyflow (带缓存+断点续跑) ----------
print("逐日拉取 moneyflow...")
daily_rows = []
for d in trade_dates:
    cpath = f"{CACHE}/mf_{d}.csv"
    if os.path.exists(cpath):
        mf = pd.read_csv(cpath)
        print(f"  {d}: 缓存命中 ({len(mf)}行)")
    else:
        mf = fetch(lambda dd=d: pro.moneyflow(trade_date=dd), f"moneyflow {d}")
        mf.to_csv(cpath, index=False, encoding="utf-8-sig")
        print(f"  {d}: 拉取 {len(mf)}行 ✅")
        time.sleep(0.3)
    mf["main_net"] = (mf["buy_lg_amount"] - mf["sell_lg_amount"]) + \
                     (mf["buy_elg_amount"] - mf["sell_elg_amount"])  # 万元
    mf["date"] = d
    daily_rows.append(mf[["ts_code", "date", "main_net"]])

all_mf = pd.concat(daily_rows, ignore_index=True)

# ---------- 4. 聚合：L1/L2 × 日期 ----------
m1 = members.drop_duplicates(subset="ts_code")[["ts_code", "l1_code", "l1_name"]]
m2 = members.drop_duplicates(subset="ts_code")[["ts_code", "l2_code", "l2_name"]]
merged = all_mf.merge(m1, on="ts_code", how="left").merge(m2, on="ts_code", how="left")

l1_pivot = merged.groupby(["l1_name", "date"])["main_net"].sum().unstack(fill_value=0) / 1e4
l2_pivot = merged.groupby(["l2_name", "date"])["main_net"].sum().unstack(fill_value=0) / 1e4

l1_pivot.columns = [f"{c[:4]}-{c[4:6]}-{c[6:]}" for c in l1_pivot.columns]
l2_pivot.columns = [f"{c[:4]}-{c[4:6]}-{c[6:]}" for c in l2_pivot.columns]

l1_out = l1_pivot.copy()
l1_out["month_cum"] = l1_pivot.sum(axis=1)
post_idx = [c for c in l1_pivot.columns if c >= "2026-07-29"]
l1_out["pre_adjust_cum"] = l1_pivot[[c for c in l1_pivot.columns if c < "2026-07-28"]].sum(axis=1)
l1_out["post_adjust_cum"] = l1_pivot[post_idx].sum(axis=1)
l1_out["adj_day_728"] = l1_pivot.get("2026-07-28", 0)

l2_out = l2_pivot.copy()
l2_out["month_cum"] = l2_pivot.sum(axis=1)
l2_out["post_adjust_cum"] = l2_pivot[post_idx].sum(axis=1)
l2_out["adj_day_728"] = l2_pivot.get("2026-07-28", 0)

l1_out.to_csv(OUT_CSV, encoding="utf-8-sig")
l2_out.to_csv(OUT_CSV_L2, encoding="utf-8-sig")

# ---------- 5. 报告底座 ----------
lines = []
lines.append("# 板块资金月度分析底座 (2026-07-01 ~ 07-31)")
lines.append(f"- 数据源: tushare moneyflow 全市场 {len(trade_dates)} 个交易日, 主力=大单+特大单净额, 单位=亿元")
lines.append(f"- 成分: 申万2021 L1={len(l1_map)}行业, L2={len(l2_map)}细分")
lines.append("")
lines.append("## L1 行业月度主力净流入 (亿元, 按月度累计排序)")
hdr = f"| {'行业':<6} | {'月累计':>7} | {'调整前':>7} | {'调整后':>7} | {'7/28':>6} | " + " | ".join(f"{c[5:]}" for c in l1_pivot.columns) + " |"
sep = "|" + "-"*8 + "|" + "-"*9 + "|" + "-"*9 + "|" + "-"*9 + "|" + "-"*8 + "|" + "|".join(["-"*5]*len(l1_pivot.columns)) + "|"
lines.append(hdr)
lines.append(sep)
for name, r in l1_out.sort_values("month_cum", ascending=False).iterrows():
    daily = " ".join(f"{r[c]:+5.0f}" for c in l1_pivot.columns)
    lines.append(f"| {name:<6} | {r['month_cum']:+7.1f} | {r['pre_adjust_cum']:+7.1f} | {r['post_adjust_cum']:+7.1f} | {r['adj_day_728']:+6.0f} | {daily} |")

lines.append("")
lines.append("## L2 细分行业 调整后(7/29-31)净流入 Top30 (亿元)")
l2_sorted = l2_out.sort_values("post_adjust_cum", ascending=False).head(30)
for name, r in l2_sorted.iterrows():
    lines.append(f"| {name:<16} | 月累计{r['month_cum']:+8.1f} | 调整后{r['post_adjust_cum']:+8.1f} | 7/28{r['adj_day_728']:+7.0f} |")

with open(OUT_MD, "w", encoding="utf-8") as f:
    f.write("\n".join(lines))
print(f"\n✅ {OUT_CSV}")
print(f"✅ {OUT_CSV_L2}")
print(f"✅ {OUT_MD}")

print("\n=== L1 月度累计 Top15 ===")
for name, r in l1_out.sort_values("month_cum", ascending=False).head(15).iterrows():
    print(f"{name:<8} 月{r['month_cum']:+8.1f}亿 | 调整前{r['pre_adjust_cum']:+8.1f} | 调整后{r['post_adjust_cum']:+8.1f} | 7/28{r['adj_day_728']:+7.0f}")
print("\n=== L1 调整后(7/29-31) Top10 ===")
for name, r in l1_out.sort_values("post_adjust_cum", ascending=False).head(10).iterrows():
    print(f"{name:<8} 调整后{r['post_adjust_cum']:+8.1f}亿 | 月累计{r['month_cum']:+8.1f} | 7/28{r['adj_day_728']:+7.0f}")
