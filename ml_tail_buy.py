"""尾盘买入·隔日开盘卖出 模型（T 日收盘决策·T+1 开盘了结）

业务定位(2026-08-22):
  本模型服务于「14:30 尾盘买入, 次日开盘卖出」隔日战法。
  与 ml_nextday_limitup(盘前涨停观察池) 是独立模型, 目标收益不同:
    - 涨停观察池: 预测 T+1 是否涨停(标签=ret_1d.shift(-1)>=9.9%) -> 作盘前雷达
    - 本模型:     预测尾盘买/隔日开盘卖的真实收益(标签=tail_ret>=阈值) -> 作可交易信号

标签定义(无前视):
  tail_ret = open_{t+1} / close_t - 1      # t 收盘买, t+1 开盘卖的已实现收益
  label    = (tail_ret >= 0.003)           # 覆盖 ~0.3% 往返成本的"盈利交易"
  注: open_{t+1} 相对 t 收盘为未来量, 仅作标签; 所有特征 <= t 收盘可得, 无泄漏。

特征(全部 t 收盘可得):
  动量: ret_5d, ret_20d, ret_1d(当日涨幅), ret_1d_ma5(近期日收益均值)
  量能: log_amount, amount_ratio, turnover_rate
  市值: log_circ_mv, log_total_mv
  估值: pe, pb
  行业/情绪: industry_limit_count(当日行业涨停数), n_up(全市场涨停数),
            broken_rate(炸板率), n_up_ma5(市场情绪趋势)
  日内: intraday=(close-open)/open, day_range=(high-low)/close,
        pos_in_range=(close-low)/(high-low), gap_open=(open-pre_close)/pre_close,
        close_pos_ma5(收盘位置5日均值)
  隔夜跳空历史规律(关键新增, 服务于隔夜跳空预测):
    gap_open_ma3/ma5/ma10 = 近3/5/10日开盘跳空的均值(隔夜跳空自相关/动量)
    gap_open_std5         = 近5日跳空波动(跳空稳定性)
    limit_up_5d           = 近5日是否出现过涨停(强势延续)
    limit_up_cnt_20d      = 近20日涨停次数(连板/强动量)
    dist_to_limit         = (pre_close*1.1 - close)/close (收盘距涨停价, 越小越强)
    gap_reversal          = -gap_open * intraday (低开且日内收回->次日易补跳空)

选股/训练池: 剔除 t 已涨停(is_limit_D>=1, 封板不可买) + 低流动性(amount<5e4 千元)。

关键验证: 不只用 AUC, 必须报告 TopN 实际实现收益(扣0.3%成本)与胜率, 否则无法证伪。
"""
import os, sys, joblib, warnings, time
import pandas as pd, numpy as np
import lightgbm as lgb
from sklearn.metrics import roc_auc_score
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
warnings.filterwarnings("ignore")

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data", "all_a")
MODEL_OUT = os.path.join(ROOT, "output", "models", "shap_lgbm_tail_buy.joblib")
MODEL_OUT_REG = os.path.join(ROOT, "output", "models", "shap_lgbm_tail_buy_reg.joblib")
# 集成第二模型(HistGradientBoosting, 与 LightGBM 异质, 概率/预测平均)
MODEL_OUT2 = os.path.join(ROOT, "output", "models", "shap_hgbm_tail_buy.joblib")
MODEL_OUT_REG2 = os.path.join(ROOT, "output", "models", "shap_hgbm_tail_buy_reg.joblib")
COST = 0.003          # 往返成本(买0.1%+卖0.1%+滑点) ~0.3%
THR = 0.003           # 标签阈值: 隔夜收益 >=0.3% 视为盈利交易

FEATS = [
    "ret_5d", "ret_20d", "ret_1d", "ret_1d_ma5", "log_amount", "amount_ratio", "turnover_rate",
    "log_circ_mv", "log_total_mv", "pe", "pb",
    "industry_limit_count", "n_up", "broken_rate", "n_up_ma5",
    "intraday", "day_range", "pos_in_range", "gap_open", "close_pos_ma5",
    "gap_open_ma3", "gap_open_ma5", "gap_open_ma10", "gap_open_std5",
    "limit_up_5d", "limit_up_cnt_20d", "dist_to_limit", "gap_reversal",
    # 方向2: 事件类(T-1盘后可得, 滞后一天)
    "lhb_net", "lhb_flag", "margin_chg", "block_amt", "north_net",
    # 方向3(降级): 尾盘量价结构(日线OHLC同构, 实时快照同式可得)
    "tail_pull", "upper_shadow", "lower_shadow",
    # 方向4(消融版): 只保留"校准型"regime特征(波动/流动性/杠杆/当日风险偏好),
    # 剔除动量类(idx_mom5/idx_mom20/cs_rank_ret20)——实测它们让模型追高、隔夜均值回归吃瘪, 损害同日选股质量
    "idx_ret", "idx_ret_std20",
    "mkt_amt_ratio", "margin_net", "vol_5d", "vol_20d",
    # 第1步(论文Yang2022 condition): 无重大宏观新闻日 flag
    #   day_range(=波动代理) 与 amount_ratio(=量能突增代理) 已在上文存在, 论文3条件中此2项已覆盖;
    #   真正新增的是 no_news_day(宏观发布窗口条件, 论文: 无新闻日 last-hour momentum 显著更强)
    "no_news_day",
    # 方向5: 专攻隔夜跳空(open_{t+1}/close_t)的特征组
    "tail_bid", "overnight_anomaly", "amp_squeeze", "close_strg_mom", "limit_pull",
]
# 回归模型用"无regime"特征集: 实测regime特征略稀释回归Top排序, 故回归回退到36维基线特征(效果更好)
REGIME_FEATS = ["idx_ret", "idx_ret_std20", "mkt_amt_ratio", "margin_net", "vol_5d", "vol_20d"]
FEATS_REG = [f for f in FEATS if f not in REGIME_FEATS]

def load_panel():
    p = pd.read_parquet(os.path.join(DATA, "panel_long.parquet"))
    p = p.sort_values(["ts_code", "date"]).reset_index(drop=True)
    return p

def add_features(p):
    """全部特征在 t 收盘可获取; 标签=次日开盘相对 t 收盘的收益."""
    g = p.groupby("ts_code", sort=False)
    p["ret_5d"]  = g["close"].transform(lambda s: s / s.shift(5) - 1)
    p["ret_20d"] = g["close"].transform(lambda s: s / s.shift(20) - 1)
    p["ret_1d"]  = p["ret_1d"]   # 已在 panel: 当日涨幅 close/pre_close-1
    p["log_amount"] = np.log(p["amount"].clip(lower=1e4))
    amt20 = g["amount"].transform(lambda s: s.rolling(20, min_periods=5).mean())
    p["amount_ratio"] = p["amount"] / amt20
    p["log_circ_mv"] = np.log(p["circ_mv"].clip(lower=1e6))
    p["log_total_mv"] = np.log(p["total_mv"].clip(lower=1e6))
    p["pe"] = p["pe"].clip(-100, 1000).fillna(0)
    p["pb"] = p["pb"].clip(-20, 200).fillna(0)
    # 日内特征(t 收盘可得)
    p["intraday"] = (p["close"] - p["open"]) / p["open"].replace(0, np.nan)
    p["day_range"] = (p["high"] - p["low"]) / p["close"].replace(0, np.nan)
    hl = (p["high"] - p["low"]).replace(0, np.nan)
    p["pos_in_range"] = ((p["close"] - p["low"]) / hl).fillna(0.5)
    p["gap_open"] = (p["open"] - p["pre_close"]) / p["pre_close"].replace(0, np.nan)
    # 隔夜跳空历史规律(t 收盘可得: gap_open 用 open_t/pre_close_t, 历史用已 realization 值)
    p["gap_open_ma3"]  = g["gap_open"].transform(lambda s: s.rolling(3, min_periods=1).mean())
    p["gap_open_ma5"]  = g["gap_open"].transform(lambda s: s.rolling(5, min_periods=1).mean())
    p["gap_open_ma10"] = g["gap_open"].transform(lambda s: s.rolling(10, min_periods=3).mean())
    p["gap_open_std5"] = g["gap_open"].transform(lambda s: s.rolling(5, min_periods=3).std())
    # 近期涨停行为(强势延续) -> 先建布尔列再滚动, 规避 Rolling 不支持比较
    p["_lu"] = (p["ret_1d"] >= 0.099).astype(float)
    p["limit_up_5d"]     = g["_lu"].transform(lambda s: s.shift(1).rolling(5, min_periods=1).max()).fillna(0)
    p["limit_up_cnt_20d"]= g["_lu"].transform(lambda s: s.rolling(20, min_periods=1).sum())
    # 收盘距涨停价(越小=收盘越强, 次日易跳空延续)
    p["dist_to_limit"] = (p["pre_close"] * 1.1 - p["close"]) / p["close"].replace(0, np.nan)
    p["dist_to_limit"] = p["dist_to_limit"].clip(0, 0.25).fillna(0.25)
    # 隔夜跳空均值回复: 大幅低开但日内收回 -> 次日易补跳空
    p["gap_reversal"] = (-p["gap_open"] * p["intraday"]).clip(-0.04, 0.04)
    # 方向3(降级): 尾盘量价结构. 用日线 OHLC 同构构造(实时快照 price/high/low 同式可得, 无需分钟接口)
    #   尾盘偏强程度: 收盘在当日高低区间的位置中心化 (>-0.5=尾盘偏强)
    p["tail_pull"] = (p["pos_in_range"] - 0.5) * 2
    #   上影线占比: 尾盘冲高回落信号(高-最高收开, 相对振幅)
    rng = (p["high"] - p["low"]).replace(0, np.nan)
    hi_ref = p[["open", "close"]].max(axis=1)
    lo_ref = p[["open", "close"]].min(axis=1)
    p["upper_shadow"] = ((p["high"] - hi_ref) / rng).clip(0, 1).fillna(0)
    p["lower_shadow"] = ((lo_ref - p["low"]) / rng).clip(0, 1).fillna(0)
    # 近期日收益均值(动量/均值回复)
    p["ret_1d_ma5"] = g["ret_1d"].transform(lambda s: s.rolling(5, min_periods=1).mean())
    # 收盘位置5日趋势
    p["close_pos_ma5"] = g["pos_in_range"].transform(lambda s: s.rolling(5, min_periods=1).mean())
    # 方向4: 个股自身波动率(收益波动regime) -> 影响隔夜跳空幅度与稳定性
    p["vol_5d"]  = g["ret_1d"].transform(lambda s: s.rolling(5, min_periods=2).std())
    p["vol_20d"] = g["ret_1d"].transform(lambda s: s.rolling(20, min_periods=5).std())
    # 方向5: 专攻隔夜跳空(open_{t+1}/close_t)—— alpha 集中在收盘->次早开盘的微观异常
    #   tail_bid: 尾盘偏强且低量(轻仓抢筹), 次早易跳空延续
    p["tail_bid"] = (p["tail_pull"] / (1 + (p["amount_ratio"] - 1).clip(0, 3))).clip(-0.3, 0.3)
    #   overnight_anomaly: 个股今日跳空相对自身历史惯性的异常(正=近期持续异常高开, 买盘惯性)
    p["overnight_anomaly"] = (p["gap_open"] - p["gap_open_ma5"]).clip(-0.1, 0.1)
    #   amp_squeeze: 低波动 + 尾盘偏强(缩波收盘走高), 次早跳空概率高
    p["amp_squeeze"] = (p["tail_pull"] * (0.08 / (p["day_range"] + 0.02))).clip(-0.3, 0.3)
    #   close_strg_mom: 收盘强度相对5日均值的加速(正=近期持续走强)
    p["close_strg_mom"] = (p["close_pos_ma5"] - p["pos_in_range"]).clip(-0.5, 0.5)
    #   limit_pull: 收盘既接近涨停又尾盘偏强(强中强)
    p["limit_pull"] = ((1 - p["dist_to_limit"] / 0.25).clip(0, 1) * p["tail_pull"]).clip(-0.3, 0.3)
    for c in ["intraday", "day_range", "pos_in_range", "gap_open",
              "gap_open_ma3", "gap_open_ma5", "gap_open_ma10", "gap_open_std5",
              "ret_1d_ma5", "close_pos_ma5", "vol_5d", "vol_20d",
              "tail_bid", "overnight_anomaly", "amp_squeeze", "close_strg_mom", "limit_pull"]:
        p[c] = p[c].clip(-0.3, 0.3).fillna(0)
    # 标签: t 收盘买 -> t+1 开盘卖 的真实收益
    p["open_next"] = g["open"].shift(-1)
    p["tail_ret"] = p["open_next"] / p["close"] - 1
    p["label"] = (p["tail_ret"] >= THR).astype("float")
    # t 当日是否已涨停(封板不可买, 训练/选股均剔除)
    p["is_limit_D"] = (p["ret_1d"] >= 0.099).astype("float")
    return p

def add_industry_sentiment(p):
    p["date"] = p["date"].astype("int64")
    lim = pd.read_parquet(os.path.join(DATA, "limit_pool.parquet"))
    lim["date"] = lim["trade_date"].astype("int64")
    ind = (lim.groupby(["date", "industry"]).size()
             .rename("industry_limit_count").reset_index())
    p = p.merge(ind, on=["date", "industry"], how="left")
    p["industry_limit_count"] = p["industry_limit_count"].fillna(0)
    mkd = pd.read_csv(os.path.join(ROOT, "data", "market_limit_daily.csv"))
    mkd["date"] = mkd["trade_date"].astype("int64")
    mkd["broken_rate"] = mkd["n_broken"] / mkd["n_total"].replace(0, np.nan)
    mkd = mkd[["date", "n_up", "broken_rate"]]
    p = p.merge(mkd, on="date", how="left")
    p["n_up"] = p["n_up"].fillna(0)
    p["broken_rate"] = p["broken_rate"].fillna(0)
    # 市场情绪趋势(t 收盘可得: n_up 为当日已 realization 量, 日级常量)
    # 先取每日唯一 n_up, 再按日期排序做 5 日滚动均值, 映射回全样本
    dn = (p[["date", "n_up"]].drop_duplicates("date")
            .sort_values("date").set_index("date")["n_up"]
            .rolling(5, min_periods=1).mean())
    dn = dn.reset_index().rename(columns={"n_up": "n_up_ma5"})
    p = p.merge(dn, on="date", how="left")
    p["n_up_ma5"] = p["n_up_ma5"].fillna(0)
    return p

def add_market_regime(p):
    """方向4: 市场regime特征(指数动量/波动 + 全市场流动性 + 两融情绪) + 截面动量排名.
    全部 t 收盘可得, 按 date 合并, 无前视. 目的: 抑制年份漂移(2025熊/2026牛),
    让模型感知当前风险偏好与流动性环境, 而非把全局均值当基准.
    """
    p["date"] = p["date"].astype("int64")
    # --- 沪深300 指数(市场方向/波动regime) ---
    idx = pd.read_csv(os.path.join(ROOT, "data", "index_000300_daily_full.csv"))
    idx["date"] = idx["trade_date"].astype("int64")
    idx = idx.sort_values("date")
    idx["idx_ret"]      = idx["pct_chg"] / 100.0
    idx["idx_mom5"]     = idx["close"] / idx["close"].shift(5) - 1
    idx["idx_mom20"]    = idx["close"] / idx["close"].shift(20) - 1
    idx["idx_ret_std20"] = idx["idx_ret"].rolling(20, min_periods=5).std()
    idx = idx[["date", "idx_ret", "idx_mom5", "idx_mom20", "idx_ret_std20"]]
    p = p.merge(idx, on="date", how="left")
    # --- 全市场成交额(流动性regime) ---
    amt = pd.read_csv(os.path.join(ROOT, "data", "market_amount_daily.csv"))
    amt["date"] = amt["trade_date"].astype("int64")
    amt = amt.sort_values("date")
    amt["mkt_amt_ma20"] = amt["amount_yi"].rolling(20, min_periods=5).mean()
    amt["mkt_amt_ratio"] = amt["amount_yi"] / amt["mkt_amt_ma20"]
    p = p.merge(amt[["date", "mkt_amt_ratio"]], on="date", how="left")
    # --- 两融(杠杆情绪) ---
    mg = pd.read_csv(os.path.join(ROOT, "data", "margin_daily.csv"))
    mg["date"] = mg["trade_date"].astype("int64")
    mg = mg.sort_values("date")
    p = p.merge(mg[["date", "rz_net_yi"]], on="date", how="left")
    p = p.rename(columns={"rz_net_yi": "margin_net"})
    # --- 截面动量排名(个股20日动量在全市场的分位, t收盘可得) ---
    p["cs_rank_ret20"] = p.groupby("date")["ret_20d"].rank(pct=True).fillna(0.5)
    # 裁剪/填充
    for c in ["idx_ret", "idx_mom5", "idx_mom20", "idx_ret_std20",
              "mkt_amt_ratio", "margin_net"]:
        p[c] = p[c].fillna(0)
    p["idx_ret"]       = p["idx_ret"].clip(-0.1, 0.1)
    p["idx_mom5"]      = p["idx_mom5"].clip(-0.3, 0.3)
    p["idx_mom20"]     = p["idx_mom20"].clip(-0.5, 0.5)
    p["idx_ret_std20"] = p["idx_ret_std20"].clip(0, 0.05)
    p["mkt_amt_ratio"] = p["mkt_amt_ratio"].clip(0, 5).fillna(1)
    p["margin_net"]    = p["margin_net"].clip(-500, 500).fillna(0)
    p["cs_rank_ret20"] = p["cs_rank_ret20"].fillna(0.5)
    return p

def add_macro_news(p):
    """第1步(论文Yang2022 condition): 无重大宏观新闻日 flag.
    论文实证: 无重大宏观新闻发布日, last-hour momentum 效应显著更强(高波动/高成交日同理).
    确定性规则(无前视, 纯日历属性):
      - 每月宏观数据密集发布窗口 10~18 日(含 CPI/PPI/社融/信贷/房价/MLF/LPR 集中于此)
        视为 news 日 -> no_news_day=0; 其余 -> no_news_day=1.
      - 扩展点: 若存在 data/macro_event_days.csv(列 date, YYYYMMDD), 这些确切重大事件日也标 news.
    因日历公开, 实时决策日(14:30 当日/最新交易日)即可知, 无前视泄漏.
    """
    p["date"] = p["date"].astype("int64")
    dd = (p["date"] % 100).astype(int)          # 日(1-31)
    is_news = dd.between(10, 18)                 # 月度数据发布窗口
    fp = os.path.join(ROOT, "data", "macro_event_days.csv")
    if os.path.exists(fp):
        try:
            ev = pd.read_csv(fp)
            evd = set(pd.to_numeric(ev["date"], errors="coerce").dropna().astype("int64").tolist())
            is_news = is_news | p["date"].isin(evd)
        except Exception:
            pass
    p["no_news_day"] = (~is_news).astype(float)
    return p

def _tushare_pro():
    import tushare as ts
    tok = open(os.path.join(ROOT, "tushare_token.txt")).read().strip()
    ts.set_token(tok)
    return ts.pro_api()

def add_event_features(p):
    """方向2: 事件类特征(T-1 盘后可得, 滞后一天对齐, 无前视).
    14:30 实时决策时 T 日盘后事件未出, 故统一用 T-1 事件 -> 对应标签 open_{T+1}.
    训练侧: 事件按 trade_date 对齐, 在面板里 shift(1) 使其滞后一天.
    特征:
      lhb_net    个股龙虎榜净买入额(千元, 无则0)
      lhb_flag   是否上龙虎榜(1/0) -> 重大事件代理
      margin_chg 融资余额日变化(千元)
      block_amt  大宗交易成交额(千元, 折价信号)
      north_net  北向资金当日净额(千元, 全市场同值, 风险偏好代理)
    """
    p = p.copy()
    p["date"] = p["date"].astype("int64")
    pro = _tushare_pro()
    dates = sorted(p["date"].unique())
    # 仅拉最近约250个交易日事件(~1年, 训练窗足够), 更早置0 -> 加速
    if len(dates) > 250:
        dates = dates[-250:]
    d0, d1 = str(dates[0]), str(dates[-1])
    print(f"[event] 拉取事件数据 {d0}~{d1} ({len(dates)}天, 本地缓存断点续拉) ...")
    # 本地缓存(断点续拉: 只拉缺失日期, 之后秒级复用)
    CACHE = os.path.join(DATA, "event_cache")
    os.makedirs(CACHE, exist_ok=True)
    def _load_ev(name):
        fp = os.path.join(CACHE, f"{name}.parquet")
        return pd.read_parquet(fp) if os.path.exists(fp) else None
    def _save_ev(name, df):
        df.to_parquet(os.path.join(CACHE, f"{name}.parquet"))
    def _pull_daily(name, api_call, cols):
        cached = _load_ev(name)
        have = set(int(x) for x in cached["trade_date"].unique()) if cached is not None and not cached.empty else set()
        need = [d for d in dates if int(d) not in have]
        if need:
            rows = []
            for ymd in [str(d) for d in need]:
                try:
                    df = api_call(ymd)
                except Exception:
                    continue
                if df is not None and not df.empty:
                    rows.append(df[cols])
                time.sleep(0.12)
            if rows:
                new = pd.concat(rows, ignore_index=True)
                new["trade_date"] = new["trade_date"].astype("int64")
                new["ts_code"] = new["ts_code"].astype(str)
                num = [c for c in new.columns if c not in ("trade_date", "ts_code")]
                new = new.groupby(["trade_date", "ts_code"], as_index=False)[num].sum()
                out = pd.concat([cached, new]).drop_duplicates(["trade_date", "ts_code"], keep="last") \
                      if cached is not None and not cached.empty else new
                _save_ev(name, out)
                return out
        return cached
    # --- 龙虎榜 ---
    lhb = _pull_daily("lhb", lambda y: pro.top_list(trade_date=y),
                      ["trade_date", "ts_code", "net_amount", "amount"])
    if lhb is not None and not lhb.empty:
        lhb = lhb.copy()
        lhb["lhb_net"] = pd.to_numeric(lhb["net_amount"], errors="coerce").fillna(0) / 1000.0
        lhb["lhb_flag"] = 1.0
        lhb = lhb.groupby(["trade_date", "ts_code"], as_index=False)["lhb_net"].sum()
        lhb["lhb_flag"] = 1.0
    # --- 融资余额(个股融资日变化) ---
    margin = _pull_daily("margin", lambda y: pro.margin_detail(trade_date=y),
                         ["trade_date", "ts_code", "rzye"])
    if margin is not None and not margin.empty:
        margin = margin.copy()
        margin["rzye"] = pd.to_numeric(margin["rzye"], errors="coerce")
        margin = margin.sort_values(["ts_code", "trade_date"])
        margin["margin_chg"] = margin.groupby("ts_code")["rzye"].diff().fillna(0) / 1000.0
        margin = margin[["trade_date", "ts_code", "margin_chg"]]
    # --- 大宗交易 ---
    block = _pull_daily("block", lambda y: pro.block_trade(trade_date=y),
                        ["trade_date", "ts_code", "amount"])
    if block is not None and not block.empty:
        block = block.copy()
        block["block_amt"] = pd.to_numeric(block["amount"], errors="coerce").fillna(0) / 1000.0
        block = block.groupby(["trade_date", "ts_code"], as_index=False)["block_amt"].sum()
    # --- 北向资金(全市场日级, 区间一次拉) ---
    north = None
    try:
        nd = pro.moneyflow_hsgt(start_date=d0, end_date=d1)
        if nd is not None and not nd.empty:
            north = nd.copy()
            north["trade_date"] = north["trade_date"].astype("int64")
            north["north_net"] = pd.to_numeric(north["north_money"], errors="coerce").fillna(0) / 1000.0
            north = north[["trade_date", "north_net"]]
    except Exception as e:
        print(f"  [warn] 北向拉取失败: {e}")

    # 合并事件特征到面板(按 ts_code+date), 再对事件列 shift(1) 滞后一天
    # 注意: 不在 p 预置事件列, 由 merge 首次加入, 避免同名列冲突(_x/_y)
    for df_ev in [lhb, margin, block]:
        if df_ev is None or df_ev.empty:
            continue
        df_ev = df_ev.rename(columns={"trade_date": "date"})
        p = p.merge(df_ev, on=["date", "ts_code"], how="left")
    if north is not None and not north.empty:
        north = north.rename(columns={"trade_date": "date"})
        p = p.merge(north, on="date", how="left")
    for c in ["lhb_net", "lhb_flag", "margin_chg", "block_amt", "north_net"]:
        if c not in p.columns:
            p[c] = 0.0
        p[c] = p[c].fillna(0)
    # 滞后一天: 用 T-1 事件预测 T+1 开盘(与14:30实时一致)
    g = p.groupby("ts_code", sort=False)
    for c in ["lhb_net", "lhb_flag", "margin_chg", "block_amt", "north_net"]:
        if c in p.columns:
            p[c] = g[c].shift(1).fillna(0)
    # 裁剪(防极端值)
    p["lhb_net"] = p["lhb_net"].clip(-5e5, 5e5)
    p["margin_chg"] = p["margin_chg"].clip(-5e5, 5e5)
    p["block_amt"] = p["block_amt"].clip(0, 5e5)
    p["north_net"] = p["north_net"].clip(-2e6, 2e6)
    return p

def build_dataset(exit="open"):
    """exit: 退出窗口. 'open'=t收盘买/t+1开盘卖(原); 'close'=t+1收盘卖; 'high'=t+1最高价卖(上界)."""
    p = load_panel()
    p = add_features(p)
    p = add_industry_sentiment(p)
    p = add_market_regime(p)
    p = add_event_features(p)
    p = add_macro_news(p)
    p = p.sort_values(["ts_code", "date"]).reset_index(drop=True)
    # 退出窗口标签: t 收盘买 -> t+1 不同价位卖
    g = p.groupby("ts_code", sort=False)
    p["open_next"]  = g["open"].shift(-1)
    p["close_next"] = g["close"].shift(-1)
    p["high_next"]  = g["high"].shift(-1)
    if exit == "open":
        p["tail_ret"] = p["open_next"] / p["close"] - 1
    elif exit == "close":
        p["tail_ret"] = p["close_next"] / p["close"] - 1
    elif exit == "high":
        p["tail_ret"] = p["high_next"] / p["close"] - 1
    else:
        raise ValueError(f"unknown exit={exit}")
    p["label"] = (p["tail_ret"] >= THR).astype("float")
    # 训练/选股池: 可买(非 t 涨停) + 流动性地板
    p = p[(p["is_limit_D"] < 1) & (p["amount"] >= 5e4)]
    p = p.dropna(subset=["label"] + FEATS).reset_index(drop=True)
    return p

def walk_forward_train(df, train_days=63, test_days=21, use_ensemble=True):
    """分类 walk-forward. 若 use_ensemble: 每折训 LGBM+HistGBM 双模型, proba=平均."""
    dates = sorted(df["date"].unique())
    folds = []
    # FIX 2026-09-27: 原上界 `len(dates) - test_days + 1` 会静默丢弃末个不完整
    # fold，被丢的尾部长度 = (len(dates)-train_days) % test_days 恒定 → 最近
    # 若干交易日永不进评估（也永不进落盘模型的训练集），指标长期"看起来很稳"。
    # 改为 `len(dates)`，允许尾部不完整 fold（te_end 本已 min() 钳制，且
    # `len(te) < 200` 会滤掉过短的尾折）。与 2026-09-26 对 ml_limit_upside /
    # ml_nextday_limitup 的修法一致。
    for i in range(train_days, len(dates), test_days):
        tr_end = dates[i - 1]
        te_end = dates[min(i + test_days - 1, len(dates) - 1)]
        lo = dates[max(0, i - train_days)]
        tr = df[(df["date"] <= tr_end) & (df["date"] >= lo)]
        te = df[(df["date"] > tr_end) & (df["date"] <= te_end)]
        if len(tr) < 2000 or len(te) < 200:
            continue
        pos = (tr["label"] == 1).sum()
        neg = (tr["label"] == 0).sum()
        spw = neg / pos if pos > 0 else 1
        Xtr, ytr = tr[FEATS].values, tr["label"].values
        Xte = te[FEATS].values
        # 时间衰减加权: 越靠近预测日(tr_end)的样本权重越高 -> 模型更适配当下市场状态, 缓解年份漂移
        t_end = pd.Timestamp(str(tr_end))
        t_dt = pd.to_datetime(tr["date"].astype(str))
        age = (t_end - t_dt).dt.days.clip(lower=1)
        sw = (1.0 / age.values) ** 0.5
        sw = sw / sw.mean()
        m = lgb.LGBMClassifier(n_estimators=500, learning_rate=0.03,
                               num_leaves=63, max_depth=-1,
                               subsample=0.8, colsample_bytree=0.8,
                               reg_lambda=1.0, reg_alpha=0.1,
                               scale_pos_weight=spw, random_state=42, verbose=-1)
        print(f"  [分类] 折 {len(folds)+1} 开始 | tr_end={tr_end} | 样本={len(tr)} pos={pos/(pos+neg):.1%}", flush=True)
        m.fit(Xtr, ytr, sample_weight=sw)
        te = te.copy()
        te["proba_lgbm"] = m.predict_proba(Xte)[:, 1]
        if use_ensemble:
            m2 = HistGradientBoostingClassifier(max_iter=400, learning_rate=0.03,
                                                max_leaf_nodes=63, l2_regularization=1.0,
                                                early_stopping=True, validation_fraction=0.1,
                                                random_state=42)
            m2.fit(Xtr, ytr, sample_weight=sw)
            te["proba_hgbm"] = m2.predict_proba(Xte)[:, 1]
            te["proba"] = 0.5 * te["proba_lgbm"] + 0.5 * te["proba_hgbm"]
            folds.append((te, m, m2, spw))
        else:
            te["proba"] = te["proba_lgbm"]
            folds.append((te, m, None, spw))
        print(f"  [分类] 折 {len(folds)} 完成 ✓", flush=True)
    return folds

def walk_forward_train_reg(df, train_days=63, test_days=21, use_ensemble=True):
    """方向1: 回归版(预测 tail_ret 连续值). 若 use_ensemble: LGBM+HistGBM 双模型, pred_ret=平均."""
    df = df.dropna(subset=["tail_ret"]).reset_index(drop=True)
    dates = sorted(df["date"].unique())
    folds = []
    # FIX 2026-09-27: 原上界 `len(dates) - test_days + 1` 会静默丢弃末个不完整
    # fold，被丢的尾部长度 = (len(dates)-train_days) % test_days 恒定 → 最近
    # 若干交易日永不进评估（也永不进落盘模型的训练集），指标长期"看起来很稳"。
    # 改为 `len(dates)`，允许尾部不完整 fold（te_end 本已 min() 钳制，且
    # `len(te) < 200` 会滤掉过短的尾折）。与 2026-09-26 对 ml_limit_upside /
    # ml_nextday_limitup 的修法一致。
    for i in range(train_days, len(dates), test_days):
        tr_end = dates[i - 1]
        te_end = dates[min(i + test_days - 1, len(dates) - 1)]
        lo = dates[max(0, i - train_days)]
        tr = df[(df["date"] <= tr_end) & (df["date"] >= lo)]
        te = df[(df["date"] > tr_end) & (df["date"] <= te_end)]
        if len(tr) < 2000 or len(te) < 200:
            continue
        Xtr, ytr = tr[FEATS_REG].values, tr["tail_ret"].values
        Xte = te[FEATS_REG].values
        t_end = pd.Timestamp(str(tr_end))
        t_dt = pd.to_datetime(tr["date"].astype(str))
        age = (t_end - t_dt).dt.days.clip(lower=1)
        sw = (1.0 / age.values) ** 0.5
        sw = sw / sw.mean()
        m = lgb.LGBMRegressor(n_estimators=500, learning_rate=0.03,
                               num_leaves=63, max_depth=-1,
                               subsample=0.8, colsample_bytree=0.8,
                               reg_lambda=1.0, reg_alpha=0.1,
                               random_state=42, verbose=-1)
        print(f"  [回归] 折 {len(folds)+1} 开始 | tr_end={tr_end} | 样本={len(tr)}", flush=True)
        m.fit(Xtr, ytr, sample_weight=sw)
        te = te.copy()
        te["pred_lgbm"] = m.predict(Xte)
        if use_ensemble:
            m2 = HistGradientBoostingRegressor(max_iter=400, learning_rate=0.03,
                                               max_leaf_nodes=63, l2_regularization=1.0,
                                               early_stopping=True, validation_fraction=0.1,
                                               random_state=42)
            m2.fit(Xtr, ytr, sample_weight=sw)
            te["pred_hgbm"] = m2.predict(Xte)
            te["pred_ret"] = 0.5 * te["pred_lgbm"] + 0.5 * te["pred_hgbm"]
            folds.append((te, m, m2))
        else:
            te["pred_ret"] = te["pred_lgbm"]
            folds.append((te, m, None))
        print(f"  [回归] 折 {len(folds)} 完成 ✓", flush=True)
    return folds

def evaluate_reg(folds):
    """回归评估: 排序能力(IC) + TopN 实际收益(与分类同口径对比)."""
    from scipy.stats import spearmanr, pearsonr
    all_te = pd.concat([f[0] for f in folds], ignore_index=True)
    ic_sp = spearmanr(all_te["pred_ret"], all_te["tail_ret"]).correlation
    ic_pe = pearsonr(all_te["pred_ret"], all_te["tail_ret"])[0]
    ss_res = ((all_te["tail_ret"] - all_te["pred_ret"]) ** 2).sum()
    ss_tot = ((all_te["tail_ret"] - all_te["tail_ret"].mean()) ** 2).sum()
    r2 = 1 - ss_res / ss_tot
    print("=== 回归模型评估(方向1) ===")
    print(f"IC(spearman): {ic_sp:.4f} | IC(pearson): {ic_pe:.4f} | R2: {r2:.4f}")
    if "pred_lgbm" in all_te.columns:
        ic_l = spearmanr(all_te["pred_lgbm"], all_te["tail_ret"]).correlation
        print(f"  (对照) LightGBM-only IC: {ic_l:.4f}  | 集成提升: {ic_sp-ic_l:+.4f}")
    print(f"{'TopN':>5} | {'毛均收益':>9} | {'净均收益':>9} | {'胜率':>6} | {'覆盖成本%':>9}")
    for n in [10, 20, 30, 50, 100]:
        top = all_te.nlargest(n, "pred_ret")
        gr = top["tail_ret"].mean() * 100
        net = (top["tail_ret"].mean() - COST) * 100
        win = (top["tail_ret"] > 0).mean() * 100
        cov = (top["tail_ret"] > THR).mean() * 100
        print(f"{n:>5} | {gr:>8.3f}% | {net:>8.3f}% | {win:>5.1f}% | {cov:>8.1f}%")
    return all_te

def evaluate(folds):
    """关键: 既报排序指标(AUC/lift), 也报 TopN 实际实现收益(扣成本)."""
    all_te = pd.concat([f[0] for f in folds], ignore_index=True)
    base = all_te["label"].mean()
    base_ret = all_te["tail_ret"].mean()
    print("=== 尾盘买·隔日开盘卖 walk-forward 评估 ===")
    print(f"测试样本: {len(all_te)} | 盈利交易基线(label>= {THR*100:.1f}%): {base*100:.2f}%")
    print(f"全样本平均隔夜收益(毛): {base_ret*100:.3f}%  -> 扣成本净: {(base_ret-COST)*100:.3f}%")
    auc = roc_auc_score(all_te["label"].values, all_te["proba"].values)
    print(f"AUC: {auc:.3f}")
    if "proba_lgbm" in all_te.columns:
        auc_l = roc_auc_score(all_te["label"].values, all_te["proba_lgbm"].values)
        print(f"  (对照) LightGBM-only AUC: {auc_l:.3f}  | 集成提升: {auc-auc_l:+.3f}")
    print(f"{'TopN':>5} | {'命中率':>7} | {'lift':>5} | {'毛均收益':>9} | {'净均收益':>9} | {'胜率':>6} | {'覆盖成本%':>9}")
    for n in [10, 20, 30, 50, 100]:
        top = all_te.nlargest(n, "proba")
        prec = top["label"].mean() * 100
        gr = top["tail_ret"].mean() * 100
        net = (top["tail_ret"].mean() - COST) * 100
        win = (top["tail_ret"] > 0).mean() * 100
        cov = (top["tail_ret"] > THR).mean() * 100
        print(f"{n:>5} | {prec:>6.1f}% | {prec/base/100:>4.1f}x | {gr:>8.3f}% | {net:>8.3f}% | {win:>5.1f}% | {cov:>8.1f}%")
    # 分年份(逐年独立排序, 量化真实年份漂移)
    print("--- 分年份 Top30 净均收益(扣成本) / 胜率 / 该年AUC ---")
    all_te["yr"] = (all_te["date"] // 10000).astype(int)
    for yr, sub in all_te.groupby("yr"):
        top = sub.nlargest(30, "proba")
        net = (top["tail_ret"].mean() - COST) * 100
        win = (top["tail_ret"] > 0).mean() * 100
        try:
            auc_yr = roc_auc_score(sub["label"].values, sub["proba"].values)
        except Exception:
            auc_yr = float("nan")
        print(f"  {yr}: 样本{len(sub):>7} | Top30净均{net:>+6.2f}% | 胜率{win:>5.1f}% | AUC{auc_yr:.3f}")
    return all_te

def train_and_save():
    print("构建数据集(可买池: 非t涨停+流动性地板)...")
    df = build_dataset()
    print(f"样本: {len(df)} | 盈利交易(label): {int(df['label'].sum())} ({df['label'].mean()*100:.2f}%)")
    print("walk-forward 训练(分类)...")
    folds = walk_forward_train(df)
    print(f"folds: {len(folds)}")
    evaluate(folds)
    model = folds[-1][1]
    model2 = folds[-1][2]
    joblib.dump(model, MODEL_OUT)
    joblib.dump(model2, MODEL_OUT2)
    print(f"分类模型已存: {MODEL_OUT} (LGBM) + {MODEL_OUT2} (HistGBM)")
    imp = pd.Series(model.feature_importances_, index=FEATS).sort_values(ascending=False)
    print("=== 分类特征重要性 Top15 (LGBM) ===")
    for k, v in imp.head(15).items():
        print(f"  {k:>20}: {v}")
    # 方向1: 回归版(预测连续 tail_ret)
    print("\nwalk-forward 训练(回归, 方向1)...")
    folds_r = walk_forward_train_reg(df)
    print(f"folds: {len(folds_r)}")
    evaluate_reg(folds_r)
    model_r = folds_r[-1][1]
    model_r2 = folds_r[-1][2]
    joblib.dump(model_r, MODEL_OUT_REG)
    joblib.dump(model_r2, MODEL_OUT_REG2)
    print(f"回归模型已存: {MODEL_OUT_REG} (LGBM) + {MODEL_OUT_REG2} (HistGBM)")
    return (model, model2), (model_r, model_r2)

def train_reg_only():
    """只补跑回归模型(分类已落盘时, 避免整段串行超时在回归阶段被掐)."""
    print("构建数据集(回归专用, 复用事件缓存)...")
    df = build_dataset()
    print(f"样本: {len(df)}")
    print("\nwalk-forward 训练(回归, 方向1)...")
    folds_r = walk_forward_train_reg(df)
    print(f"folds: {len(folds_r)}")
    evaluate_reg(folds_r)
    model_r = folds_r[-1][1]
    model_r2 = folds_r[-1][2]
    joblib.dump(model_r, MODEL_OUT_REG)
    joblib.dump(model_r2, MODEL_OUT_REG2)
    print(f"回归模型已存: {MODEL_OUT_REG} (LGBM) + {MODEL_OUT_REG2} (HistGBM)")
    return model_r, model_r2

def dump_cls_preds(exit="open"):
    """只跑分类 walk-forward 并把每折测试预测落盘(parquet),
    供后续'择时闸门/阈值'实验秒级回测, 避免每次都重训.
    同时落盘最新折的分类模型(LGBM+HistGBM)供实时选股.
    exit 决定标签的退出窗口(见 build_dataset)."""
    df = build_dataset(exit=exit)
    folds = walk_forward_train(df)
    all_te = pd.concat([f[0] for f in folds], ignore_index=True)
    cols = ["date", "ts_code", "proba", "proba_lgbm", "label",
            "tail_ret", "idx_mom20", "idx_mom5"]
    fp = os.path.join(ROOT, "output", f"fold_preds_cls_{exit}.parquet")
    all_te[cols].to_parquet(fp, index=False)
    print(f"已存折叠预测({exit}): {fp} ({len(all_te)} 行, {all_te['date'].nunique()} 交易日)")
    # 落盘分类模型(实时选股用)
    if folds[-1][2] is not None:
        model, model2 = folds[-1][1], folds[-1][2]
        joblib.dump(model, MODEL_OUT)
        joblib.dump(model2, MODEL_OUT2)
        print(f"分类模型已存: {MODEL_OUT} (LGBM) + {MODEL_OUT2} (HistGBM)")
    else:
        model = folds[-1][1]
        joblib.dump(model, MODEL_OUT)
        print(f"分类模型已存: {MODEL_OUT} (LGBM-only)")
    return all_te

def evaluate_with_gate(mom_thr=0.0, top_n=30, parquet=None, cost=COST):
    """择时闸门回测: 每个交易日取 proba TopN; 若当日沪深300 20日动量<=mom_thr
    则视为空头, 当日空仓(收益记0). 与无闸门(全持仓)对比, 量化熊年保护效果."""
    if parquet is None:
        parquet = os.path.join(ROOT, "output", "fold_preds_cls.parquet")
    d = pd.read_parquet(parquet)
    rows = []
    for dt, sub in d.groupby("date"):
        m20 = float(sub["idx_mom20"].iloc[0])
        gate_on = m20 > mom_thr                       # 多头才持仓
        top = sub.nlargest(top_n, "proba")
        gross = top["tail_ret"].mean() if gate_on else 0.0
        net = (gross - cost) if gate_on else 0.0      # 空仓无成本
        rows.append((dt, m20, gate_on, net, len(top)))
    rd = pd.DataFrame(rows, columns=["date", "mom20", "gate_on", "net", "n"])
    rd["yr"] = rd["date"] // 10000
    print(f"=== 择时闸门回测 (idx_mom20 > {mom_thr}, 每日Top{top_n}) ===")
    print(f"持仓交易日占比: {rd['gate_on'].mean()*100:.1f}%")
    print(f"全样本日均净收益(含空仓日): {rd['net'].mean()*100:+.3f}%")
    print(f"{'年份':>6} | {'持仓日':>6} | {'日均净':>8} | {'持仓胜率':>7}")
    for yr, s in rd.groupby("yr"):
        held = s[s.gate_on]
        win = (held["net"] > 0).mean() * 100 if len(held) else float("nan")
        print(f"{yr:>6} | {len(held):>4}/{len(s):<2} | {s['net'].mean()*100:>+7.2f}% | {win:>6.1f}%")
    # 对照: 无闸门(全持仓)
    print("--- 对照: 无闸门(每日全持仓 Top{}) ---".format(top_n))
    for yr, s in rd.groupby("yr"):
        ng = (s["mom20"]*0 + s["net"])  # placeholder
    raw = d.groupby("date").apply(
        lambda sub: sub.nlargest(top_n, "proba")["tail_ret"].mean() - cost
    ).reset_index(name="net")
    raw["yr"] = raw["date"] // 10000
    for yr, s in raw.groupby("yr"):
        print(f"{yr:>6} |  全持仓  | {s['net'].mean()*100:>+7.2f}%")
    return rd

def predict_latest(model, asof=None, top_n=30):
    p = load_panel()
    p["date"] = p["date"].astype("int64")
    if asof:
        latest = int(asof)
        if latest not in set(p["date"].unique()):
            raise SystemExit(f"[!] 数据集中无该 T-1 日期: {latest}")
    else:
        latest = int(p["date"].max())
    p = add_features(p)
    p = add_industry_sentiment(p)
    p = add_market_regime(p)
    p = add_event_features(p)
    p = add_macro_news(p)
    cand = p[p["date"] == latest].dropna(subset=FEATS).copy()
    # FIX 2026-09-27: 原 `model.predict_proba(...)` 在默认全流程路径下必然崩溃——
    # `train_and_save()` 返回的是 `((lgbm, hgbm), (reg_lgbm, reg_hgbm))` 元组，
    # 而此处按单模型使用 → AttributeError: 'tuple' object has no attribute
    # 'predict_proba'（模型已落盘，只是最后一步候选池不生成）。
    # 现同时支持「单模型」与「(lgbm, hgbm) 元组」，元组时取概率平均，
    # 与生产侧 ml_tail_buy_1430.py 的 0.5*lgbm + 0.5*hgbm 口径保持一致。
    if isinstance(model, (tuple, list)):
        _ps = [m.predict_proba(cand[FEATS].values)[:, 1]
               for m in model if m is not None]
        cand["proba"] = np.mean(_ps, axis=0)
    else:
        cand["proba"] = model.predict_proba(cand[FEATS].values)[:, 1]
    cand = cand[cand["is_limit_D"] < 1]      # 剔除 t 已涨停(不可买)
    cand = cand[cand["amount"] >= 5e4]       # 流动性地板
    nm = pd.read_csv(os.path.join(ROOT, "data", "stock_basic_L.csv"),
                     usecols=["ts_code", "name"], encoding="utf-8-sig")
    nm = nm.dropna().drop_duplicates("ts_code")
    cand = cand.merge(nm, on="ts_code", how="left")
    cand["name"] = cand["name"].fillna("")
    cand = cand[~cand["name"].str.contains("ST", case=False, na=False)]
    cand = cand[~cand["ts_code"].str.endswith(".BJ")]   # 剔除北交所
    cand = cand[cand["name"].str.strip() != ""]          # 剔除无中文名(多为已退市)
    cand = cand.sort_values("proba", ascending=False).head(top_n)
    out = cand[["ts_code", "name", "industry", "proba", "ret_5d",
                "ret_20d", "ret_1d", "amount_ratio", "intraday",
                "gap_open_ma5", "dist_to_limit", "limit_up_5d",
                "industry_limit_count", "n_up", "close"]].copy()
    out["proba"] = (out["proba"] * 100).round(1)
    for c in ["ret_5d", "ret_20d", "ret_1d", "intraday"]:
        out[c] = (out[c] * 100).round(1)
    out["amount_ratio"] = out["amount_ratio"].round(2)
    out["dist_to_limit"] = (out["dist_to_limit"] * 100).round(1)
    out = out.rename(columns={"proba": "尾盘信号%", "ret_1d": "当日%",
                              "intraday": "日内%", "gap_open_ma5": "跳空动量5",
                              "dist_to_limit": "距涨停%", "limit_up_5d": "近5日涨停"})
    print(f"\n=== 尾盘买入候选 Top{top_n} (T={latest} 收盘决策, 次日开盘卖) ===")
    pd.set_option("display.width", 220, "display.max_colwidth", 12)
    print(out.to_string(index=False))
    out.to_csv(os.path.join(ROOT, "output",
                f"tail_buy_pool_{latest}.csv"),
               index=False, encoding="utf-8-sig")
    print(f"已存 output/tail_buy_pool_{latest}.csv")
    return out

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "predict":
        model = joblib.load(MODEL_OUT)
        asof = sys.argv[2] if len(sys.argv) > 2 else None
        predict_latest(model, asof=asof)
    elif len(sys.argv) > 1 and sys.argv[1] == "dump_preds":
        # 跑分类 walk-forward 并落盘折叠预测(供闸门/阈值秒级回测)
        # 用法: dump_preds [open|close|high]
        exit_arg = sys.argv[2] if len(sys.argv) > 2 else "open"
        dump_cls_preds(exit=exit_arg)
    elif len(sys.argv) > 1 and sys.argv[1] == "gate":
        # 闸门回测: python ml_tail_buy.py gate [mom_thr] [top_n] [parquet] [cost]
        thr = float(sys.argv[2]) if len(sys.argv) > 2 else 0.0
        tn = int(sys.argv[3]) if len(sys.argv) > 3 else 30
        pq = sys.argv[4] if len(sys.argv) > 4 else None
        cst = float(sys.argv[5]) if len(sys.argv) > 5 else COST
        evaluate_with_gate(mom_thr=thr, top_n=tn, parquet=pq, cost=cst)
    elif len(sys.argv) > 1 and sys.argv[1] == "reg_only":
        train_reg_only()
    else:
        # train_and_save() 返回 ((lgbm, hgbm), (reg_lgbm, reg_hgbm))；
        # predict_latest 需要分类模型（元组即可，内部取概率平均）。
        clf, _reg = train_and_save()
        predict_latest(clf)
