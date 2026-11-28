"""
fetch_all_a_universe.py — 用 akshare 拉全 A 研究宇宙（数据驱动扩大研究宇宙，与可投宇宙187分离）。
数据源：akshare（eastmoney 免费接口，无需 token）。
落盘位置：
  data/all_a/stock_list.csv          全 A 代码+名称
  data/all_a/industry_map.csv        code -> 东方财富行业(真实行业，非自造80组)
  data/all_a/raw/{code}.csv          单只日线(qfq, 长表: ts_code,date,open,close,high,low,vol,amount,turnover)
  data/all_a/raw/_done.txt           已完成 code 清单(断点续传)
用法：
  python fetch_all_a_universe.py list            # 拉全 A 列表
  python fetch_all_a_universe.py industry        # 拉行业映射
  python fetch_all_a_universe.py sample 5        # 拉前5只测速度/字段/成功率
  python fetch_all_a_universe.py full            # 全量(建议后台跑, 带限流退避)
"""
import sys, time, os, json, glob
import pandas as pd
import akshare as ak

ROOT = "/Users/kaka/stock 0518/adaptive_factor_search"
RAW = os.path.join(ROOT, "data", "all_a", "raw")
os.makedirs(RAW, exist_ok=True)
START = "20220101"
END = "20261231"


def fetch_list():
    df = ak.stock_info_a_code_name()
    df.columns = ["ts_code", "name"]
    out = os.path.join(ROOT, "data", "all_a", "stock_list.csv")
    df.to_csv(out, index=False, encoding="utf-8-sig")
    print(f"[list] 全 A 共 {len(df)} 只 -> {out}")
    return df


def fetch_industry():
    # tushare 行业映射(中信/自定义分类, 真实行业, 覆盖全 A)
    import tushare as ts
    pro = ts.pro_api()
    df = pro.stock_basic(exchange="", list_status="L",
                         fields="ts_code,symbol,name,industry,market")
    df = df.rename(columns={"ts_code": "ts_code", "industry": "industry", "market": "market"})
    out = os.path.join(ROOT, "data", "all_a", "industry_map.csv")
    df.to_csv(out, index=False, encoding="utf-8-sig")
    print(f"[industry] 共 {df['industry'].nunique()} 个行业, {len(df)} 条映射 -> {out}")
    return df


def fetch_one(code6):
    # 新浪源(本环境 eastmoney 代理不可用, 新浪网关可达)
    prefix = "sh" if code6[0] == "6" else ("bj" if code6[0] in ("8", "4") else "sz")
    df = ak.stock_zh_a_daily(symbol=f"{prefix}{code6}", adjust="qfq")
    if df is None or len(df) == 0:
        return None
    df["date"] = df["date"].astype(str)
    df = df[df["date"] >= "2022-01-01"].copy()
    if len(df) == 0:
        return None
    df = df[["date", "open", "high", "low", "close", "volume", "amount", "turnover"]].copy()
    df = df.rename(columns={"volume": "vol"})
    suf = ".SH" if code6[0] == "6" else (".BJ" if code6[0] in ("8", "4") else ".SZ")
    df.insert(0, "ts_code", code6 + suf)
    return df


def done_set():
    p = os.path.join(RAW, "_done.txt")
    if not os.path.exists(p):
        return set()
    with open(p, encoding="utf-8") as f:
        return set(l.strip() for l in f if l.strip())


def mark_done(code6):
    with open(os.path.join(RAW, "_done.txt"), "a", encoding="utf-8") as f:
        f.write(code6 + "\n")


def run_sample(n):
    df = pd.read_csv(os.path.join(ROOT, "data", "all_a", "stock_list.csv"))
    df["ts_code"] = df["ts_code"].astype(str).str.zfill(6)
    for i, code6 in enumerate(df["ts_code"].tolist()[:n]):
        t0 = time.time(); dt = 0.0
        try:
            d = fetch_one(code6)
            dt = time.time() - t0
            if d is not None:
                d.to_csv(os.path.join(RAW, f"{code6}.csv"), index=False)
                print(f"  [{i+1}/{n}] {code6} 行={len(d)} 耗时={dt:.2f}s OK")
            else:
                print(f"  [{i+1}/{n}] {code6} 空返回 耗时={dt:.2f}s")
        except Exception as e:
            print(f"  [{i+1}/{n}] {code6} 异常 {e} 耗时={dt:.2f}s")
        time.sleep(0.2)


def mark_fail(code6):
    with open(os.path.join(RAW, "_failed.txt"), "a", encoding="utf-8") as f:
        f.write(code6 + "\n")


def run_full(max_retry=3):
    df = pd.read_csv(os.path.join(ROOT, "data", "all_a", "stock_list.csv"))
    df["ts_code"] = df["ts_code"].astype(str).str.zfill(6)
    codes = df["ts_code"].tolist()
    done = done_set()
    todo = [c for c in codes if c not in done]
    print(f"[full] 总={len(codes)} 已完成={len(done)} 待拉={len(todo)}")
    ok = err = 0
    for i, code6 in enumerate(todo):
        d = None
        last_e = None
        for attempt in range(max_retry):
            try:
                d = fetch_one(code6)
                if d is not None and len(d) > 0:
                    break
            except Exception as e:
                last_e = e
                time.sleep(0.5 * (attempt + 1))
        if d is not None and len(d) > 0:
            d.to_csv(os.path.join(RAW, f"{code6}.csv"), index=False)
            ok += 1
            mark_done(code6)
        else:
            err += 1
            mark_fail(code6)
            if err <= 10:
                print(f"  失败 {code6}: {last_e}")
        time.sleep(0.2)
        if (i + 1) % 100 == 0:
            print(f"  [进度] {i+1}/{len(todo)} ok={ok} err={err}")
    print(f"[full] 完成 ok={ok} err={err}")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "list"
    if mode == "list":
        fetch_list()
    elif mode == "industry":
        fetch_industry()
    elif mode == "sample":
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 5
        run_sample(n)
    elif mode == "full":
        run_full()
    else:
        print("mode: list|industry|sample N|full")
