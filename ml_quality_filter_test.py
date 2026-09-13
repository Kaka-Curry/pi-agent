"""
#2 实验：基本面 → 入选过滤器(OQS式质地闸门)
------------------------------------------------
目标：验证「先按基本面质地筛掉 🔴 标的，再让 ML 排 5 日动量」是否提升
      可实现的选股收益(不破坏现有 IC)。

方法：复用 load_and_prepare_panel 的 curated 面板(187只,含 fwd_5d 真实前瞻收益)。
      - baseline : 全 curated 训练+测试，取模型 top10% 的 mean(fwd_5d)
      - filtered : 仅基本面通过(有盈利/估值不过度/非微盘)的训练+测试，
                   取 top10% 的 mean(fwd_5d)
      同款 63天 walk-forward 协议，逐折对比 + 统计模型原本 top10% 里被过滤掉的占比。

用法: ./.venv/bin/python ml_quality_filter_test.py
"""
import warnings, sys
import numpy as np
import pandas as pd
import lightgbm as lgb

warnings.simplefilter("ignore")
sys.path.insert(0, ".")
from ml_model_retrain import load_and_prepare_panel, LGBM_PARAMS, TRAIN_DAYS, LABEL_HORIZON

PANEL_PARQUET = "data/all_a/panel_long.parquet"


def quality_gate(df: pd.DataFrame) -> pd.Series:
    """OQS式轻量质地闸门：True=通过(可入选)。
    依赖 panel_long 中可靠的 pe/pb 字段(已验证 total_mv 稀疏不可靠,故不用)。
    规则：
      - pe 有效且 0 < pe <= 200  (剔除亏损股与极端泡沫)
      - pb 有效且 pb <= 30       (剔除市净率极端)
    """
    pe = pd.to_numeric(df["pe"], errors="coerce")
    pb = pd.to_numeric(df["pb"], errors="coerce")
    ok = pe.notna() & (pe > 0) & (pe <= 200) & pb.notna() & (pb <= 30)
    return ok.fillna(False)


def top_decile_fwd(pred, fwd, n=None):
    """返回预测值 top 10% 对应的真实 fwd_5d 均值。"""
    if len(pred) == 0:
        return np.nan
    k = max(1, int(len(pred) * 0.10))
    idx = np.argsort(-pred)[:k]
    return float(np.nanmean(fwd[idx]))


def run():
    panel, features = load_and_prepare_panel()

    # 并入基本面
    pan = pd.read_parquet(PANEL_PARQUET)
    pan["date"] = pd.to_datetime(pan["date"])
    fund = pan[["ts_code", "date", "pe", "pb", "total_mv", "turnover_rate"]].copy()
    fund["ts_code"] = fund["ts_code"].astype(str)
    panel = panel.merge(
        fund, left_on=["ts_code", "trade_date"], right_on=["ts_code", "date"], how="left"
    ).drop(columns=["date"])
    panel["quality_ok"] = quality_gate(panel)

    dates = sorted(panel["trade_date"].unique())
    embargo = LABEL_HORIZON + 2
    test_days = 63
    top_n_full = []        # baseline top10% fwd
    top_n_filt = []        # filtered top10% fwd
    ic_full, ic_filt = [], []
    poison_rate = []       # baseline top10% 里被质地闸门剔除的占比

    i = TRAIN_DAYS
    while i + embargo + test_days <= len(dates):
        te_idx = i - 1
        train_dates = dates[max(0, te_idx - TRAIN_DAYS + 1): te_idx + 1]
        test_start = i + embargo
        test_end = min(test_start + test_days - 1, len(dates) - 1)
        td = dates[test_start: test_end + 1]
        train = panel[panel["trade_date"].isin(train_dates)]
        test = panel[panel["trade_date"].isin(td)]
        if len(train) < 5000 or test.empty:
            i += test_days
            continue

        # ---- baseline ----
        m1 = lgb.LGBMRegressor(**LGBM_PARAMS)
        m1.fit(train[features].to_numpy(float), train["y_rank"].to_numpy(float))
        p1 = m1.predict(test[features].to_numpy(float))
        ic_full.append(float(pd.Series(p1).corr(test["y_rank"], method="spearman")))
        top_n_full.append(top_decile_fwd(p1, test[f"fwd_{LABEL_HORIZON}d"].to_numpy(float)))
        # baseline top10% 里被过滤的比例
        k = max(1, int(len(p1) * 0.10))
        top_idx = np.argsort(-p1)[:k]
        poison_rate.append(float((~test.iloc[top_idx]["quality_ok"].values).mean()))

        # ---- filtered ----
        tr_f = train[train["quality_ok"]]
        te_f = test[test["quality_ok"]]
        if len(tr_f) < 3000 or te_f.empty:
            top_n_filt.append(np.nan)
            ic_filt.append(np.nan)
        else:
            m2 = lgb.LGBMRegressor(**LGBM_PARAMS)
            m2.fit(tr_f[features].to_numpy(float), tr_f["y_rank"].to_numpy(float))
            p2 = m2.predict(te_f[features].to_numpy(float))
            ic_filt.append(float(pd.Series(p2).corr(te_f["y_rank"], method="spearman")))
            top_n_filt.append(top_decile_fwd(p2, te_f[f"fwd_{LABEL_HORIZON}d"].to_numpy(float)))

        i += test_days

    bf = np.nanmean(top_n_full) * 100
    ff = np.nanmean(top_n_filt) * 100
    print("=" * 64)
    print(" #2 基本面入选过滤器 vs 基线 (63d walk-forward, top10% fwd_5d)")
    print("=" * 64)
    print(f" 基线  top10% 真实5日均值收益 : {bf:+.2f}%")
    print(f" 过滤  top10% 真实5日均值收益 : {ff:+.2f}%")
    print(f" 差值                    : {ff-bf:+.2f} pct (filtered-baseline)")
    print(f" 基线  IC(spearman)      : {np.nanmean(ic_full):+.4f}")
    print(f" 过滤  IC(spearman)      : {np.nanmean(ic_filt):+.4f}")
    print(f" 基线top10%中被质地剔除占比 : {np.nanmean(poison_rate)*100:.1f}%")
    print("=" * 64)
    verdict = "✅ 过滤器提升可实选收益" if ff > bf else "⚠️ 过滤器未提升(top10%收益持平/略降)"
    print(" 结论:", verdict)


if __name__ == "__main__":
    run()
