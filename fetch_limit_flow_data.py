"""涨停潜质模型 · 数据采集脚本（阶段0）
拉取涨停池/龙虎榜/资金流历史，产出训练标签与特征输入。
数据源: tushare pro (limit_list_d / top_list / moneyflow)
输出: data/all_a/limit_pool.parquet / lhb.parquet / moneyflow.parquet
用法: ./.venv/bin/python fetch_limit_flow_data.py [起始日期] [结束日期]
"""
import sys, os
import pandas as pd
import tushare as ts

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "data", "all_a")

def get_pro():
    token = open(os.path.join(ROOT, "tushare_token.txt")).read().strip()
    ts.set_token(token)
    return ts.pro_api()

def fetch_limits(pro, start, end):
    """逐日拉涨停池(limit_list_d, U=涨停)。返回含 涨停/跌停/炸板 全类型更佳，此处拉U。"""
    cal = pro.trade_cal(exchange="SSE", start_date=start, end_date=end)
    days = [d for d in cal[cal["is_open"] == 1]["cal_date"].tolist()]
    frames = []
    for d in days:
        try:
            df = pro.limit_list_d(trade_date=d, limit_type="U")
            if df is not None and len(df):
                frames.append(df)
        except Exception as e:
            print(f"  limit {d} FAIL: {e}")
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True)
    out["fd_mv_ratio"] = out["fd_amount"] / out["float_mv"]          # 封单额/流通市值
    ft = pd.to_numeric(out["first_time"], errors="coerce")
    out["first_time_min"] = ft // 10000 * 60 + (ft % 10000) // 100   # 首次封板时刻(分钟, 0930=570)
    return out

def fetch_lhb(pro, start, end):
    cal = pro.trade_cal(exchange="SSE", start_date=start, end_date=end)
    days = [d for d in cal[cal["is_open"] == 1]["cal_date"].tolist()]
    frames = []
    for d in days:
        try:
            df = pro.top_list(trade_date=d)
            if df is not None and len(df):
                frames.append(df)
        except Exception as e:
            print(f"  lhb {d} FAIL: {e}")
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

def fetch_moneyflow(pro, start, end, pool):
    """按日拉全市场资金流(单日1次调用)，过滤候选池后返回。"""
    cal = pro.trade_cal(exchange="SSE", start_date=start, end_date=end)
    days = [d for d in cal[cal["is_open"] == 1]["cal_date"].tolist()]
    frames = []
    for d in days:
        try:
            df = pro.moneyflow(trade_date=d)   # 单日全市场
            if df is not None and len(df):
                df = df[df["ts_code"].isin(pool)]
                frames.append(df)
        except Exception as e:
            print(f"  mf {d} FAIL: {e}")
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

def _append_save(name, df, keys):
    """追加式保存：读旧->合并新->按 keys 去重->写回。避免覆盖导致历史截断。"""
    path = os.path.join(OUT, name)
    if df is None or not len(df):
        print(f"[{name}] 无新数据，跳过")
        return
    if os.path.exists(path):
        try:
            old = pd.read_parquet(path)
            df = pd.concat([old, df], ignore_index=True)
        except Exception:
            pass
    if os.path.exists(path) and len(df):
        before = len(df)
        df = df.drop_duplicates(subset=keys, keep="last")
        print(f"[{name}] 合并后 {before}->去重 {len(df)} rows (追加式)")
    df.to_parquet(path)
    print(f"[{name}] -> {path}")

if __name__ == "__main__":
    start = sys.argv[1] if len(sys.argv) > 1 else "20260801"
    end = sys.argv[2] if len(sys.argv) > 2 else "20260814"
    os.makedirs(OUT, exist_ok=True)
    pro = get_pro()

    print(f"=== 拉取 {start}~{end} (追加式) ===")
    lim = fetch_limits(pro, start, end)
    _append_save("limit_pool.parquet", lim, ["trade_date", "ts_code"])
    print("  涨停日期分布:", lim.groupby("trade_date")["ts_code"].count().to_dict() if len(lim) else "无")

    lhb = fetch_lhb(pro, start, end)
    _append_save("lhb.parquet", lhb, ["trade_date", "ts_code"])

    # 候选池: 187精选池 + 涨停池内票
    pool = set()
    en = pd.read_csv(os.path.join(ROOT, "data", "input_data_enriched.csv"))
    pool |= set(en["ts_code"].astype(str).unique())
    if len(lim): pool |= set(lim["ts_code"].astype(str).unique())
    pool = sorted(pool)
    print(f"[moneyflow] 候选池 {len(pool)} 只")
    mf = fetch_moneyflow(pro, start, end, pool)
    _append_save("moneyflow.parquet", mf, ["trade_date", "ts_code"])
    print("DONE")
