"""净新增 3 因子 SHAP 方向校验（针对已落盘的 15 特征涨停模型）。

目的：确认 ret_10d / ret_1d / amount_chg10 三净新增因子的 SHAP 方向
      是否符合"动量/反转"经济逻辑，排除符号异常或纯噪声。

方法：LightGBM 原生 pred_contrib（= SHAP 值，无需 shap 包）
      - importance = mean|SHAP|
      - direction  = 因子值与其 SHAP 值的 Spearman 相关（>0 动量, <0 反转）
      - 分位对比   = 因子 Top20% vs Bottom20% 的平均 SHAP
样本：模型训练域 = 面板最近 63 个交易日（与该 last-fold 模型的训练窗一致）。
"""
import os, sys, json, warnings
import numpy as np, pandas as pd, joblib
warnings.filterwarnings("ignore")

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
import ml_nextday_limitup as M

OUT = os.path.join(ROOT, "output", "ml_nextday_limitup_shap_check.json")
NET_NEW = ["ret_10d", "ret_1d", "amount_chg10"]


def main():
    model = joblib.load(M.MODEL_OUT)
    print(f"model: {type(model).__name__}, n_features={model.n_features_in_}")

    df = M.build_dataset()
    dates = sorted(df["date"].unique())
    win = dates[-63:]
    sub = df[df["date"].isin(win)].reset_index(drop=True)
    print(f"样本窗口: 最近 {len(win)} 交易日 ({win[0]}~{win[-1]}), {len(sub):,} 行")

    X = sub[M.FEATS].to_numpy(dtype=float)
    contrib = model.booster_.predict(X, pred_contrib=True)   # (n, f+1)
    sv = contrib[:, :len(M.FEATS)]                            # 去掉 bias 列
    base_val = float(contrib[0, -1])

    recs = []
    for j, f in enumerate(M.FEATS):
        x = X[:, j]
        s = sv[:, j]
        imp = float(np.mean(np.abs(s)))
        # Spearman（秩相关）：方向
        dir_r = float(pd.Series(x).corr(pd.Series(s), method="spearman"))
        # 分位对比
        q_hi = float(np.mean(s[x >= np.nanquantile(x, 0.8)]))
        q_lo = float(np.mean(s[x <= np.nanquantile(x, 0.2)]))
        recs.append(dict(feature=f, mean_abs_shap=imp,
                         direction_spearman=dir_r,
                         shap_top20=q_hi, shap_bot20=q_lo,
                         shap_hi_minus_lo=q_hi - q_lo,
                         net_new=f in NET_NEW))
    res = pd.DataFrame(recs).sort_values("mean_abs_shap", ascending=False).reset_index(drop=True)
    res["rank"] = range(1, len(res) + 1)

    print(f"\n=== 15 特征 SHAP 重要性 & 方向（base_value={base_val:.4f}）===")
    print(f"{'#':>2} {'feature':<18}{'mean|SHAP|':>11}{'方向ρ':>8}{'Top20-':>9}{'Bot20':>9}{'Δ':>9}  净新")
    for _, r in res.iterrows():
        flag = "★新增" if r["net_new"] else ""
        print(f"{int(r['rank']):>2} {r['feature']:<18}{r['mean_abs_shap']:>11.4f}"
              f"{r['direction_spearman']:>+8.3f}{r['shap_top20']:>+9.4f}"
              f"{r['shap_bot20']:>+9.4f}{r['shap_hi_minus_lo']:>+9.4f}  {flag}")

    print("\n=== 净新增 3 因子专项 ===")
    for f in NET_NEW:
        r = res[res.feature == f].iloc[0]
        direc = "动量(高值→高概率)" if r["direction_spearman"] > 0 else "反转(高值→低概率)"
        print(f"  {f:<14} |SHAP|={r['mean_abs_shap']:.4f} (rank {int(r['rank'])}/{len(res)}) "
              f"方向ρ={r['direction_spearman']:+.3f} → {direc}")

    out = dict(base_value=base_val, window=[int(win[0]), int(win[-1])],
               n_rows=len(sub), features=res.to_dict(orient="records"))
    json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=2)
    print(f"\n[saved] {OUT}")


if __name__ == "__main__":
    main()
