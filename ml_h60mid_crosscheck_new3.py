"""③ 交叉验证：把净新增 3 因子并入 H60 overlay 特征集，看 IC 是否同样提升。

⚠️ 背景（不可部署，audit-only）：
   H60+MID overlay 已于 2026-08-23 C+D 决策**退役**（IC 为负、语义倒置）。
   本脚本只做**跨模型交叉校验**：验证 3 因子增益是否独立于 nextday_limitup 成立，
   不作为任何部署依据。

⚠️ 重叠诚实标注：
   H60 base 的 ALL_FEATURES **已含 ret_1d / ret_10d**（源自 input_data_enriched.csv）。
   故真正"净新增"的只有 amount_chg10；ret_1d_pd / ret_10d_pd 与现有特征近重复。
   因此设三配置：base / +amount_chg10(唯一净新) / +3。
"""
import os, sys, warnings
import numpy as np, pandas as pd
warnings.filterwarnings("ignore")

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
import ml_model_retrain as M
import ml_midterm_feature_test as MT

PANEL = os.path.join(ROOT, "data", "all_a", "panel_long.parquet")
HORIZON = 60
NEW3 = ["ret_10d_pd", "ret_1d_pd", "amount_chg10"]


def build_new3():
    df = pd.read_parquet(PANEL, columns=["ts_code", "date", "close", "amount", "ret_1d"])
    df["ts_code"] = df["ts_code"].astype(str)
    df = df.sort_values(["ts_code", "date"]).reset_index(drop=True)
    g = df.groupby("ts_code", sort=False)
    df["ret_10d_pd"] = g["close"].transform(lambda s: s / s.shift(10) - 1)
    df["ret_1d_pd"] = df["ret_1d"]
    df["amount_chg10"] = g["amount"].transform(lambda s: s / s.shift(10) - 1)
    df["dt"] = df["date"].astype(int)          # yyyymmdd
    out = df[["ts_code", "dt"] + NEW3].copy()
    return out.replace([np.inf, -np.inf], np.nan)


def walk_forward_ic(panel, features):
    dates = sorted(panel["trade_date"].unique())
    embargo = HORIZON + 2
    test_days = 63
    folds = []
    i = M.TRAIN_DAYS
    while i + embargo + test_days <= len(dates):
        tr_end = i - 1
        te_s = i + embargo
        te_e = min(te_s + test_days - 1, len(dates) - 1)
        tr_dates = dates[max(0, tr_end - M.TRAIN_DAYS + 1): tr_end + 1]
        te_dates = dates[te_s: te_e + 1]
        tr = panel[panel["trade_date"].isin(tr_dates)]
        te = panel[panel["trade_date"].isin(te_dates)]
        if len(tr) < 5000 or te.empty:
            i += test_days
            continue
        import lightgbm as lgb
        model = lgb.LGBMRegressor(**M.LGBM_PARAMS)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.fit(tr[features].to_numpy(dtype=float), tr["y_rank"].to_numpy(dtype=float))
        pred = model.predict(te[features].to_numpy(dtype=float))
        ic = float(pd.Series(pred).corr(te["y_rank"], method="spearman"))
        folds.append(dict(test_start=str(pd.Timestamp(te_dates[0]).date()),
                          test_end=str(pd.Timestamp(te_dates[-1]).date()),
                          n_train=len(tr), n_test=len(te), ic=ic))
        i += test_days
    avg = float(np.nanmean([f["ic"] for f in folds])) if folds else 0.0
    return avg, folds


def main():
    print("[H60 交叉验证] 加载精选池面板 (H60 前瞻标签) …")
    M.LABEL_HORIZON = HORIZON
    panel, all_feats = M.load_and_prepare_panel()
    print(f"  base feats={len(all_feats)} | rows={len(panel)} | "
          f"{panel['ts_code'].nunique()} 只 | {panel['trade_date'].nunique()} 天")

    n3 = build_new3()
    panel = panel.copy()
    panel["dt"] = panel["trade_date"].dt.strftime("%Y%m%d").astype(int)
    panel = panel.merge(n3, left_on=["ts_code", "dt"], right_on=["ts_code", "dt"], how="left")
    for c in NEW3:
        panel[c] = pd.to_numeric(panel[c], errors="coerce")
        panel[c] = panel.groupby("trade_date")[c].transform(M._cs_rank).fillna(0.5)
    print(f"  并入 3 因子后覆盖: {panel[NEW3].notna().mean().round(3).to_dict()}")

    configs = {
        "base": all_feats,
        "+amount_chg10": all_feats + ["amount_chg10"],
        "+3": all_feats + NEW3,
    }
    res = {}
    for name, feats in configs.items():
        p = panel.dropna(subset=feats + ["y_rank"]).reset_index(drop=True)
        avg, folds = walk_forward_ic(p, feats)
        res[name] = dict(n_feats=len(feats), rows=len(p), avg_ic=avg,
                         n_folds=len(folds), folds=folds)
        print(f"\n[{name}] feats={len(feats)} rows={len(p)} "
              f"avg_IC={avg:+.4f} ({len(folds)} folds)")

    print("\n=== H60 交叉验证汇总（avg Spearman IC）===")
    b = res["base"]["avg_ic"]
    for k in configs:
        d = res[k]["avg_ic"] - b
        print(f"  {k:<16} IC={res[k]['avg_ic']:+.4f}  Δvs base={d:+.4f}")

    import json
    OUT = os.path.join(ROOT, "output", "ml_h60mid_crosscheck_new3.json")
    json.dump(res, open(OUT, "w"), ensure_ascii=False, indent=2)
    print(f"\n[saved] {OUT}")


if __name__ == "__main__":
    main()
