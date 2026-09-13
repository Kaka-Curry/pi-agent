"""
补全 data/stock_basic_L.csv 的中文名。

根因：行情面板 universe(5739) 比旧名字表(5525) 多 ~214 只，
左连接后这些代码 name 变空。其中大部分是已退市旧代码(akshare 也无)，
少部分是北交所/新近上市(akshare 有)。本脚本用 akshare 全量代码名补齐活跃标的。

用法:
    python3 refresh_stock_basic.py          # 合并 akshare 增补缺名
    python3 refresh_stock_basic.py --check  # 仅统计覆盖差，不写盘
"""
import os
import argparse
import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
BASIC = os.path.join(ROOT, "data", "stock_basic_L.csv")


def code_to_ts(code: str) -> str:
    """6 位代码 -> ts_code(带交易所后缀)。"""
    c = str(code).strip()
    if len(c) >= 6:
        c = c[:6]
    if c.startswith(("4", "8", "920")):
        return f"{c}.BJ"
    if c.startswith("6") or (c.startswith("9") and c[1] in "05"):
        return f"{c}.SH"
    # 0/2/3 开头 -> 深市
    return f"{c}.SZ"


def fetch_akshare_map():
    import akshare as ak
    df = ak.stock_info_a_code_name()
    df = df.rename(columns={"code": "code", "name": "name"})
    df["ts_code"] = df["code"].map(code_to_ts)
    df["name"] = df["name"].astype(str).str.strip()
    return df[["ts_code", "name"]].drop_duplicates("ts_code")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只统计，不写盘")
    args = ap.parse_args()

    old = pd.read_csv(BASIC, encoding="utf-8-sig", dtype=str)
    old["ts_code"] = old["ts_code"].str.strip()
    old["name"] = old["name"].astype(str).str.strip()
    old_cnt = len(old)
    old_missing = (old["name"] == "").sum()
    print(f"原表: {old_cnt} 行, 空名 {old_missing}")

    ak_map = fetch_akshare_map()
    print(f"akshare 全量: {len(ak_map)} 行")

    # 仅在旧表没有该 ts_code 时，用 akshare 增补
    old_set = set(old["ts_code"])
    add = ak_map[~ak_map["ts_code"].isin(old_set)].copy()
    print(f"akshare 新增(旧表无): {len(add)} 只")

    if args.check:
        merged = old
    else:
        merged = pd.concat([old, add], ignore_index=True)
        merged = merged.drop_duplicates("ts_code", keep="first").sort_values(
            "ts_code"
        ).reset_index(drop=True)
        merged.to_csv(BASIC, index=False, encoding="utf-8-sig")
        print(f"写回: {len(merged)} 行")

    # 对照面板 universe
    pp = os.path.join(ROOT, "data", "all_a", "panel_long.parquet")
    if os.path.exists(pp):
        pan = pd.read_parquet(pp, columns=["ts_code"])
        uni = set(pan["ts_code"].astype(str).str.strip().unique())
    else:
        print("未找到 panel_long.parquet，跳过 universe 对比")
        return
    new_set = set(merged["ts_code"])
    still = sorted(uni - new_set)
    print(f"面板 universe: {len(uni)} | 名字表: {len(new_set)} | 仍缺名: {len(still)}")
    if still:
        from collections import Counter
        suf = Counter(s.split(".")[-1] for s in still)
        print("  仍缺名后缀分布:", dict(suf))
        print("  样例:", still[:10])


if __name__ == "__main__":
    main()
