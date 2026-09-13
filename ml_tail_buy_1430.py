"""尾盘买入·隔日开盘卖出 模型 —— 14:30 实时快照推断版

业务定位(2026-08-22, 用户纠正):
  原 ml_tail_buy.py 的 predict 读面板最新"收盘日"(=昨日收盘) 特征,
  但标签是 open_{t+1}/close_t —— 即它预测的是「今日开盘跳空」, 而到了今日
  14:30 今日开盘跳空早已兑现. 这造成"追已发生行情"的时点错配(1日滞后且信号已失效).

  本脚本改为: 在 t 日 14:30 用 realtime_quote 抓全市场盘中快照, 当场构造特征,
  预测 open_{t+1}(明日开盘跳转空), 并立刻 14:30 买入. 零滞后、赌未来事件.

标签与训练(复用 ml_tail_buy 模型, 无重训):
  tail_ret = open_{t+1} / close_t - 1       # 训练时用收盘≈14:30 代理(close 与14:30价差小)
  label    = (tail_ret >= 0.003)
  模型文件: output/models/shap_lgbm_tail_buy.joblib (与 ml_tail_buy 同模型)

特征构造(与训练严格同序 FEATS, 28 个):
  当日 intraday/量能类(来自 14:30 快照):
    ret_5d, ret_20d      -> price_1430 / close_5ago / close_20ago (close_ago 来自日线面板 shift)
    ret_1d               -> price_1430 / pre_close - 1
    log_amount, amount_ratio -> 用快照累计额(元)换算千元并放大至全日估计
    intraday, day_range, pos_in_range, gap_open, dist_to_limit, gap_reversal -> 快照 OHLC
  多日 carry-over 类(来自日线面板最后一行, t-1 及之前已 realization):
    ret_1d_ma5, close_pos_ma5, gap_open_ma3/ma5/ma10/std5,
    limit_up_5d, limit_up_cnt_20d, n_up_ma5, industry_limit_count, n_up, broken_rate,
    log_circ_mv, log_total_mv, pe, pb, turnover_rate

用法:
  .venv/bin/python ml_tail_buy_1430.py predict          # 14:30 实时快照 -> 出池
  .venv/bin/python ml_tail_buy_1430.py predict --mock   # 用日线近似测管线(闭市/无接口时)
"""
import os, sys, json, time, argparse, warnings
import pandas as pd, numpy as np, joblib
warnings.filterwarnings("ignore")

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data", "all_a")
MODEL_OUT = os.path.join(ROOT, "output", "models", "shap_lgbm_tail_buy.joblib")
MODEL_OUT_REG = os.path.join(ROOT, "output", "models", "shap_lgbm_tail_buy_reg.joblib")
MODEL_OUT2 = os.path.join(ROOT, "output", "models", "shap_hgbm_tail_buy.joblib")
MODEL_OUT_REG2 = os.path.join(ROOT, "output", "models", "shap_hgbm_tail_buy_reg.joblib")
BASIC = os.path.join(ROOT, "data", "stock_basic_L.csv")
# 往返交易成本(买+卖+滑点). 回测盈亏平衡点≈0.27%: 高于此策略亏, 低于此才赚.
# 现状0.3%略亏; 实盘须用限价单/集合竞价把成本压到0.2%以下(0.15%时日频净+0.052%).
COST = 0.003

# 择时闸门(选股层): 沪深300 20日动量 <= 阈值 视为空头, 当日空仓/防御.
# 目的: 抑制年份漂移(熊市年份模型 AUC 不低但仍亏), 不重训模型只改选股.
GATE = True
GATE_MOM_THR = 0.01

# 复用 ml_tail_buy 的 FEATS(顺序必须一致) + 面板/情绪构造
from ml_tail_buy import (FEATS, FEATS_REG, load_panel, add_features,
                         add_industry_sentiment, add_market_regime,
                         add_macro_news)

# 14:30 距收盘约 87.5% 交易时间(9:30-11:30 + 13:00-14:30 = 3.5h / 4h)
DAY_FRACTION = 0.875

def market_regime(asof):
    """按决策日从沪深300指数序列直接计算 20日/5日动量(避免 carry 按股票尾部日期错取)."""
    idx = pd.read_csv(os.path.join(ROOT, "data", "index_000300_daily_full.csv"))
    idx["date"] = idx["trade_date"].astype("int64")
    idx = idx.sort_values("date")
    idx["m20"] = idx["close"] / idx["close"].shift(20) - 1
    idx["m5"] = idx["close"] / idx["close"].shift(5) - 1
    row = idx[idx["date"] <= asof].tail(1)
    if row.empty:
        return 0.0, 0.0
    return float(row["m20"].iloc[0]), float(row["m5"].iloc[0])

def load_pool(path):
    """读取观察池文件: 每行一码(ts_code 格式 XXXXXX.SH/.SZ, 可带#注释或名称)."""
    codes = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            codes.append(line.split()[0])
    return codes

def _limit_up_price(pre_close, ts_code):
    r = 0.10
    if ts_code.startswith("688") or ts_code.startswith("300") or ts_code.startswith("8"):
        r = 0.20
    return round(pre_close * (1 + r), 2)

def load_carry():
    """日线面板 -> 每只票 t-1 及之前的 carry-over 特征(多日统计) + 构造 close_s5/s20/amount_ma20."""
    p = load_panel()
    p = add_features(p)
    p = add_industry_sentiment(p)
    p = add_market_regime(p)
    p = add_macro_news(p)
    g = p.groupby("ts_code", sort=False)
    p["close_s5"]  = g["close"].transform(lambda s: s.shift(5))
    p["close_s20"] = g["close"].transform(lambda s: s.shift(20))
    p["amount_ma20"] = g["amount"].transform(lambda s: s.rolling(20, min_periods=5).mean())
    carry = p.sort_values("date").groupby("ts_code", sort=False).tail(1).set_index("ts_code")
    return carry

def fetch_snapshot_live(codes):
    """14:30 实时快照. 返回 DataFrame: ts_code, price, open, high, low, pre_close, amount_k, volume."""
    import tushare as ts
    tok = open(os.path.join(ROOT, "tushare_token.txt")).read().strip()
    ts.set_token(tok)
    codes = list(codes)
    chunks, sz = [], 300
    for i in range(0, len(codes), sz):
        chunks.append(codes[i:i + sz])
    rows = []
    for ch in chunks:
        try:
            # tushare realtime_quote 要求 ts_code 为逗号分隔字符串, 传 list 会抛
            # "'list' object has no attribute 'split'" -> 全市场快照返回 0 只.
            df = ts.realtime_quote(ts_code=",".join(ch))
        except Exception as e:
            print(f"  [warn] realtime_quote 批次失败: {e}")
            time.sleep(1)
            continue
        if df is None or df.empty:
            continue
        df = df.rename(columns={c: c.upper() for c in df.columns})
        need = {"TS_CODE", "PRICE", "OPEN", "HIGH", "LOW", "PRE_CLOSE", "AMOUNT", "VOLUME"}
        if not need.issubset(set(df.columns)):
            print(f"  [warn] 快照字段不全: {set(df.columns)}")
            continue
        sub = df[["TS_CODE", "PRICE", "OPEN", "HIGH", "LOW", "PRE_CLOSE", "AMOUNT", "VOLUME"]].copy()
        rows.append(sub)
        time.sleep(0.35)
    if not rows:
        return pd.DataFrame(columns=["ts_code", "price", "open", "high",
                                     "low", "pre_close", "amount_k", "volume"])
    snap = pd.concat(rows, ignore_index=True)
    snap["ts_code"] = snap["TS_CODE"].astype(str)
    out = pd.DataFrame({
        "ts_code": snap["ts_code"],
        "price": pd.to_numeric(snap["PRICE"], errors="coerce"),
        "open": pd.to_numeric(snap["OPEN"], errors="coerce"),
        "high": pd.to_numeric(snap["HIGH"], errors="coerce"),
        "low": pd.to_numeric(snap["LOW"], errors="coerce"),
        "pre_close": pd.to_numeric(snap["PRE_CLOSE"], errors="coerce"),
        "amount_raw": pd.to_numeric(snap["AMOUNT"], errors="coerce"),
        "volume": pd.to_numeric(snap["VOLUME"], errors="coerce"),
    })
    # 单位归一: realtime AMOUNT 通常为元; 面板 amount 为千元. 启发式换算.
    med = out["amount_raw"].median()
    out["amount_k"] = out["amount_raw"] / 1000.0 if med > 1e7 else out["amount_raw"]
    return out.dropna(subset=["price", "pre_close"]).reset_index(drop=True)

def fetch_snapshot_mock(carry):
    """闭市/无接口时, 用日线 t-1 行近似 14:30 快照(price=close, OHLC=当日, amount=当日)."""
    out = pd.DataFrame({
        "ts_code": carry.index.astype(str),
        "price": carry["close"].values,
        "open": carry["open"].values,
        "high": carry["high"].values,
        "low": carry["low"].values,
        "pre_close": carry["pre_close"].values,
        "amount_k": carry["amount"].values,
        "volume": carry["vol"].values if "vol" in carry else carry["amount"].values,
    })
    return out.reset_index(drop=True)

def build_1430_features(carry, snap, ev=None):
    """用快照(当日) + carry(多日) + ev(T-1事件, 可选) 构造与训练同序的 FEATS."""
    c = carry.reindex(snap["ts_code"].values).reset_index(drop=True)
    s = snap.reset_index(drop=True)
    price = s["price"].values
    opn = s["open"].values
    high = s["high"].values
    low = s["low"].values
    pre = s["pre_close"].values
    # 全日成交额估计(千元)
    full_amt_k = s["amount_k"].values / DAY_FRACTION

    f = pd.DataFrame(index=range(len(s)))
    f["ret_5d"]  = price / c["close_s5"].values - 1
    f["ret_20d"] = price / c["close_s20"].values - 1
    f["ret_1d"]  = price / pre - 1
    f["ret_1d_ma5"] = c["ret_1d_ma5"].values
    f["log_amount"] = np.log(np.maximum(full_amt_k, 1e4))
    f["amount_ratio"] = full_amt_k / c["amount_ma20"].values
    f["turnover_rate"] = c["turnover_rate"].values
    f["log_circ_mv"] = c["log_circ_mv"].values
    f["log_total_mv"] = c["log_total_mv"].values
    f["pe"] = c["pe"].values
    f["pb"] = c["pb"].values
    f["industry_limit_count"] = c["industry_limit_count"].values
    f["n_up"] = c["n_up"].values
    f["broken_rate"] = c["broken_rate"].values
    f["n_up_ma5"] = c["n_up_ma5"].values
    f["intraday"] = (price - opn) / opn
    f["day_range"] = (high - low) / price
    hl = np.maximum(high - low, 1e-6)
    f["pos_in_range"] = (price - low) / hl
    f["gap_open"] = (opn - pre) / pre
    f["close_pos_ma5"] = c["close_pos_ma5"].values
    f["gap_open_ma3"] = c["gap_open_ma3"].values
    f["gap_open_ma5"] = c["gap_open_ma5"].values
    f["gap_open_ma10"] = c["gap_open_ma10"].values
    f["gap_open_std5"] = c["gap_open_std5"].values
    f["limit_up_5d"] = c["limit_up_5d"].values
    f["limit_up_cnt_20d"] = c["limit_up_cnt_20d"].values
    # 距涨停价(用快照价 vs 涨停价)
    lim = np.array([_limit_up_price(pre[i], s["ts_code"].values[i]) for i in range(len(s))])
    f["dist_to_limit"] = (lim - price) / price
    f["dist_to_limit"] = f["dist_to_limit"].clip(0, 0.25)
    f["gap_reversal"] = (-f["gap_open"] * f["intraday"]).clip(-0.04, 0.04)
    # 方向3(降级): 尾盘量价结构(用快照 OHLC 同式构造, 与训练侧日线同构)
    f["tail_pull"] = (f["pos_in_range"] - 0.5) * 2
    rng = np.maximum(high - low, 1e-6)
    hi_ref = np.maximum(opn, price)
    lo_ref = np.minimum(opn, price)
    f["upper_shadow"] = np.clip((high - hi_ref) / rng, 0, 1)
    f["lower_shadow"] = np.clip((lo_ref - low) / rng, 0, 1)
    # 方向5: 专攻隔夜跳空(与训练侧同式, 全部用快照/carry 可算, 无未来函数)
    f["tail_bid"] = (f["tail_pull"] / (1 + (f["amount_ratio"] - 1).clip(0, 3))).clip(-0.3, 0.3)
    f["overnight_anomaly"] = (f["gap_open"] - f["gap_open_ma5"]).clip(-0.1, 0.1)
    f["amp_squeeze"] = (f["tail_pull"] * (0.08 / (f["day_range"] + 0.02))).clip(-0.3, 0.3)
    f["close_strg_mom"] = (f["close_pos_ma5"] - f["pos_in_range"]).clip(-0.5, 0.5)
    f["limit_pull"] = ((1 - f["dist_to_limit"] / 0.25).clip(0, 1) * f["tail_pull"]).clip(-0.3, 0.3)
    # 方向2: 事件类(T-1盘后可得, 实时侧用 T-1 事件; 训练侧已 shift(1))
    if ev is not None:
        ev = ev.reindex(snap["ts_code"].values).reset_index(drop=True)
        f["lhb_net"]    = ev["lhb_net"].values if "lhb_net" in ev else 0.0
        f["lhb_flag"]   = ev["lhb_flag"].values if "lhb_flag" in ev else 0.0
        f["margin_chg"] = ev["margin_chg"].values if "margin_chg" in ev else 0.0
        f["block_amt"]  = ev["block_amt"].values if "block_amt" in ev else 0.0
        f["north_net"]  = ev["north_net"].values if "north_net" in ev else 0.0
    else:
        f["lhb_net"] = f["lhb_flag"] = f["margin_chg"] = f["block_amt"] = f["north_net"] = 0.0
    # 方向4: 市场regime + 个股波动 + 截面动量(均来自 carry, t-1 可得)
    f["idx_ret"]       = c["idx_ret"].values
    f["idx_mom5"]      = c["idx_mom5"].values
    f["idx_mom20"]     = c["idx_mom20"].values
    f["idx_ret_std20"] = c["idx_ret_std20"].values
    f["mkt_amt_ratio"] = c["mkt_amt_ratio"].values
    f["margin_net"]    = c["margin_net"].values
    f["vol_5d"]        = c["vol_5d"].values
    f["vol_20d"]       = c["vol_20d"].values
    f["cs_rank_ret20"] = c["cs_rank_ret20"].values
    # 第1步(论文Yang2022 condition): 无重大宏观新闻日 flag(来自 carry, 日历属性, 无前视)
    f["no_news_day"] = c["no_news_day"].values
    # 裁剪/填充(与训练一致)
    for col in ["ret_5d", "ret_20d", "ret_1d", "ret_1d_ma5", "intraday", "day_range",
                "pos_in_range", "gap_open", "gap_open_ma3", "gap_open_ma5",
                "gap_open_ma10", "gap_open_std5", "close_pos_ma5", "dist_to_limit",
                "gap_reversal", "tail_pull", "upper_shadow", "lower_shadow",
                "tail_bid", "overnight_anomaly", "amp_squeeze", "close_strg_mom", "limit_pull"]:
        f[col] = f[col].clip(-0.3, 0.3).fillna(0)
    for col in ["lhb_net", "margin_chg", "block_amt"]:
        f[col] = f[col].clip(-5e5, 5e5).fillna(0)
    f["north_net"] = f["north_net"].clip(-2e6, 2e6).fillna(0)
    f["lhb_flag"] = f["lhb_flag"].fillna(0)
    f["amount_ratio"] = f["amount_ratio"].clip(0, 50).fillna(1)
    f["pe"] = f["pe"].clip(-100, 1000).fillna(0)
    f["pb"] = f["pb"].clip(-20, 200).fillna(0)
    f["industry_limit_count"] = f["industry_limit_count"].fillna(0)
    f["n_up"] = f["n_up"].fillna(0)
    f["broken_rate"] = f["broken_rate"].fillna(0)
    f["n_up_ma5"] = f["n_up_ma5"].fillna(0)
    f["limit_up_5d"] = f["limit_up_5d"].fillna(0)
    f["limit_up_cnt_20d"] = f["limit_up_cnt_20d"].fillna(0)
    f["log_circ_mv"] = f["log_circ_mv"].fillna(f["log_circ_mv"].median())
    f["log_total_mv"] = f["log_total_mv"].fillna(f["log_total_mv"].median())
    f["turnover_rate"] = f["turnover_rate"].fillna(f["turnover_rate"].median())
    # 方向4 裁剪/填充
    f["idx_ret"]       = f["idx_ret"].clip(-0.1, 0.1).fillna(0)
    f["idx_mom5"]      = f["idx_mom5"].clip(-0.3, 0.3).fillna(0)
    f["idx_mom20"]     = f["idx_mom20"].clip(-0.5, 0.5).fillna(0)
    f["idx_ret_std20"] = f["idx_ret_std20"].clip(0, 0.05).fillna(0)
    f["mkt_amt_ratio"] = f["mkt_amt_ratio"].clip(0, 5).fillna(1)
    f["margin_net"]    = f["margin_net"].clip(-500, 500).fillna(0)
    f["vol_5d"]        = f["vol_5d"].clip(-0.3, 0.3).fillna(0)
    f["vol_20d"]       = f["vol_20d"].clip(-0.3, 0.3).fillna(0)
    f["cs_rank_ret20"] = f["cs_rank_ret20"].fillna(0.5)
    # 第1步 condition 填充: no_news_day 缺失默认视为无新闻(中性偏多)
    f["no_news_day"] = f["no_news_day"].fillna(1)
    return f[FEATS]

def fetch_event_Tminus1(carry):
    """拉 T-1 事件特征(龙虎榜/融资/大宗/北向), 返回按 ts_code 索引的 DataFrame.
    逻辑同 ml_tail_buy.add_event_features, 但只取决策日(T)的前一天, 适配14:30实时."""
    try:
        from ml_tail_buy import _tushare_pro
        pro = _tushare_pro()
        t = int(carry["date"].max())
        ev_date = str(t - 1)
        rows = []
        try:
            df = pro.top_list(trade_date=ev_date)
            if df is not None and not df.empty:
                df = df[["ts_code", "net_amount", "amount"]].copy()
                df["ts_code"] = df["ts_code"].astype(str)
                df["lhb_net"] = pd.to_numeric(df["net_amount"], errors="coerce").fillna(0)/1000.0
                df["lhb_flag"] = 1.0
                df = df.groupby("ts_code", as_index=False)["lhb_net"].sum()
                df["lhb_flag"] = 1.0
                rows.append(df[["ts_code", "lhb_net", "lhb_flag"]])
        except Exception as e:
            print(f"  [warn] 龙虎榜(T-1)失败: {e}")
        try:
            df = pro.margin_detail(trade_date=ev_date)
            if df is not None and not df.empty:
                df = df[["ts_code", "rzye"]].copy()
                df["ts_code"] = df["ts_code"].astype(str)
                df["margin_chg"] = pd.to_numeric(df["rzye"], errors="coerce").fillna(0)/1000.0
                df = df.groupby("ts_code", as_index=False)["margin_chg"].sum()
                rows.append(df[["ts_code", "margin_chg"]])
        except Exception as e:
            print(f"  [warn] 融资(T-1)失败: {e}")
        try:
            df = pro.block_trade(trade_date=ev_date)
            if df is not None and not df.empty:
                df = df[["ts_code", "amount"]].copy()
                df["ts_code"] = df["ts_code"].astype(str)
                df["block_amt"] = pd.to_numeric(df["amount"], errors="coerce").fillna(0)/1000.0
                df = df.groupby("ts_code", as_index=False)["block_amt"].sum()
                rows.append(df[["ts_code", "block_amt"]])
        except Exception as e:
            print(f"  [warn] 大宗(T-1)失败: {e}")
        try:
            nd = pro.moneyflow_hsgt(start_date=ev_date, end_date=ev_date)
            north = pd.to_numeric(nd["north_money"].iloc[0], errors="coerce")/1000.0 if (nd is not None and not nd.empty) else 0.0
        except Exception as e:
            print(f"  [warn] 北向(T-1)失败: {e}")
            north = 0.0
        if rows:
            ev = pd.concat(rows, ignore_index=True)
            ev = ev.groupby("ts_code", as_index=False)[
                [c for c in ev.columns if c != "ts_code"]].sum()
            ev = ev.set_index("ts_code")
            ev["north_net"] = north
            return ev
    except Exception as e:
        print(f"  [warn] 事件拉取整体失败, 事件特征置0: {e}")
    return None

def predict(model, model_reg=None, mock=False, top_n=20, model_h=None, model_reg_h=None, gate=True, cost=COST, pool=None):
    print("加载日线 carry-over 特征...")
    carry = load_carry()
    print(f"  carry 股票数: {len(carry)}")
    if mock:
        print("[mock] 用日线 t-1 近似 14:30 快照(闭市/无接口)...")
        snap = fetch_snapshot_mock(carry)
        snap_date = int(carry["date"].max()) if "date" in carry else 0
        ev = None
    else:
        print("14:30 实时抓取全市场快照(可能需 20~60s)...")
        snap = fetch_snapshot_live(carry.index.astype(str).tolist())
        print(f"  快照返回: {len(snap)} 只")
        snap_date = int(pd.Timestamp.now().strftime("%Y%m%d"))
        print("拉取 T-1 事件特征(方向2)...")
        ev = fetch_event_Tminus1(carry)
    if snap.empty:
        raise SystemExit("[!] 快照为空, 无法出池(接口/网络问题?)")

    # 观察池模式: 限定推断范围为指定候选, 全榜输出(不截断 top_n)
    if pool is not None:
        snap = snap[snap["ts_code"].isin(pool)].reset_index(drop=True)
        print(f"  观察池命中快照: {len(snap)}/{len(pool)}")
        if snap.empty:
            raise SystemExit("[!] 观察池无一只在快照中")

    feat = build_1430_features(carry, snap, ev=ev)
    valid = feat[FEATS].notna().all(axis=1).values
    feat = feat[valid].reset_index(drop=True)
    snap = snap[valid].reset_index(drop=True)
    X = feat[FEATS].values
    # 分类: LGBM + HistGBM 概率平均(集成)
    proba_l = model.predict_proba(X)[:, 1]
    proba_h = model_h.predict_proba(X)[:, 1] if model_h is not None else proba_l
    proba = 0.5 * proba_l + 0.5 * proba_h
    # 回归: 用其专属36维特征集(FEATS_REG) —— 只用 LGBM-only.
    # 实测集成(HistGBM平均)会拉低排序质量: 回归IC 0.1513->0.1482, Top10净均 5.78%->5.34%.
    # 故实时排序固定用 LGBM-only 最佳模型; 分类 proba 才用集成(仅展示, 无害).
    if model_reg is not None:
        X_reg = feat[FEATS_REG].values
        pred_ret = model_reg.predict(X_reg)
    else:
        pred_ret = np.full(len(X), np.nan)

    res = snap.copy()
    res["proba"] = proba
    res["pred_ret"] = pred_ret
    res["amount_ratio"] = feat["amount_ratio"].values
    res["industry"] = carry.reindex(res["ts_code"])["industry"].values
    res["close_s5"] = carry.reindex(res["ts_code"])["close_s5"].values
    nm = pd.read_csv(BASIC, usecols=["ts_code", "name"], encoding="utf-8-sig")
    nm = nm.dropna().drop_duplicates("ts_code")
    res = res.merge(nm, on="ts_code", how="left")
    res["name"] = res["name"].fillna("")
    res["limit_up_price"] = [_limit_up_price(p, c) for p, c in zip(res["pre_close"] if False else res["pre_close"], res["ts_code"])]
    res = res[res["price"] < res["limit_up_price"] * 0.995]
    res = res[res["amount_k"] >= 5e4]
    res = res[~res["name"].str.contains("ST", case=False, na=False)]
    res = res[~res["ts_code"].str.endswith(".BJ")]
    res = res[res["name"].str.strip() != ""]
    # 择时闸门(选股层): 沪深300 20日动量转负 -> 防御空仓, 不重训只改选股
    mkt_mom20, mkt_mom5 = market_regime(snap_date)
    regime = "多头" if mkt_mom20 > GATE_MOM_THR else "空头(防御)"
    print(f"  [择时] 沪深300 20日动量={mkt_mom20*100:.1f}% / 5日={mkt_mom5*100:.1f}% -> {regime}")
    if gate and mkt_mom20 <= GATE_MOM_THR:
        if pool is None:
            print(f"  [!] 大盘空头, 触发防御: 今日不出池(空仓). 加 --no-gate 可忽略")
            empty = pd.DataFrame(columns=["ts_code","name","industry","尾盘信号%",
                "预测次日开盘跳空%","现价","当日%","日内%","距涨停%","成交额(千元)","量能比"])
            fn = f"tail_buy_pool_live_{snap_date}.csv"
            empty.to_csv(os.path.join(ROOT,"output",fn), index=False, encoding="utf-8-sig")
            print(f"已存 output/{fn} (空仓)")
            return empty
        else:
            print(f"  [!] 大盘空头, 观察池信号置信度下降, 仍出榜供参考(加 --no-gate 可忽略闸门)")
    sort_key = "pred_ret" if model_reg is not None else "proba"
    # 观察池模式输出全榜, 不截断
    top_n = max(top_n, len(res)) if pool is not None else top_n
    res = res.sort_values(sort_key, ascending=False).head(top_n)

    out = pd.DataFrame({
        "ts_code": res["ts_code"], "name": res["name"], "industry": res["industry"],
        "尾盘信号%": (res["proba"] * 100).round(1),
        "预测次日开盘跳空%": (res["pred_ret"] * 100).round(2) if model_reg is not None else np.nan,
        "净收益%(扣成本)": ((res["pred_ret"] - cost) * 100).round(2) if model_reg is not None else np.nan,
        "现价": res["price"].round(2),
        "当日%": ((res["price"] / res["pre_close"] - 1) * 100).round(1),
        "日内%": (((res["price"] - res["open"]) / res["open"]) * 100).round(1),
        "距涨停%": (((res["limit_up_price"] - res["price"]) / res["price"]) * 100).round(1),
        "成交额(千元)": res["amount_k"].round(0),
        "量能比": res["amount_ratio"].round(2),
    })
    print(f"\n=== 尾盘观察池评分 {len(res)} 只 (14:30 实时信号, 次日开盘卖) ===" if pool is not None
          else f"\n=== 尾盘买入候选 Top{top_n} (14:30 实时信号, 次日开盘卖) ===")
    pd.set_option("display.width", 300, "display.max_colwidth", 12)
    print(out.to_string(index=False))
    # 成本敏感性小结: 提示不同执行成本下的盈利门槛
    if model_reg is not None:
        gross = res["pred_ret"].mean()
        net = gross - cost
        print(f"\n  [成本小结] 假设往返成本 {cost*100:.2f}%: 池均毛收益 {gross*100:+.2f}% / 净 {net*100:+.2f}%")
        print(f"  [!] 盈亏平衡成本≈0.27%; 当前成本{'盈利' if net>0 else '亏损'} —— 实盘建议限价单压到0.2%以下")
    fn = f"tail_buy_pool_live_{snap_date}{'_watch' if pool is not None else ''}.csv"
    out.to_csv(os.path.join(ROOT, "output", fn), index=False, encoding="utf-8-sig")
    print(f"已存 output/{fn}")
    return out

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", nargs="?", default="predict")
    ap.add_argument("--mock", action="store_true", help="用日线近似测管线(闭市)")
    ap.add_argument("--no-gate", action="store_true", help="忽略择时闸门(强制全持仓)")
    ap.add_argument("--cost", type=float, default=COST, help="往返交易成本(默认0.003=0.3%%)")
    ap.add_argument("--pool", type=str, default=None, help="观察池文件(每行一码 XXXXXX.SH/.SZ, 可#注释), 限定推断范围并全榜输出")
    args = ap.parse_args()
    model = joblib.load(MODEL_OUT)
    try:
        model_h = joblib.load(MODEL_OUT2) if os.path.exists(MODEL_OUT2) else None
    except Exception as e:
        print(f"  [warn] HistGBM 分类模型加载失败(版本不兼容), 降级为 LGBM-only: {e}")
        model_h = None
    try:
        model_reg = joblib.load(MODEL_OUT_REG) if os.path.exists(MODEL_OUT_REG) else None
    except Exception as e:
        print(f"  [warn] LGBM 回归模型加载失败, 跳过回归排序: {e}")
        model_reg = None
    try:
        model_reg_h = joblib.load(MODEL_OUT_REG2) if os.path.exists(MODEL_OUT_REG2) else None
    except Exception as e:
        print(f"  [warn] HistGBM 回归模型加载失败(版本不兼容), 降级为 LGBM-only: {e}")
        model_reg_h = None
    pool_codes = load_pool(args.pool) if args.pool else None
    predict(model, model_reg=model_reg, mock=args.mock,
            model_h=model_h, model_reg_h=model_reg_h,
            gate=not args.no_gate, cost=args.cost, pool=pool_codes)
