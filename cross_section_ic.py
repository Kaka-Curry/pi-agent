"""
cross_section_ic.py — §160: 全A无偏宇宙重测 mainline(板块动量)跨截面预测力, 剥离成长beta。
核心问题: 原 §17 在187成长宇宙里板块动量"无选股预测力(RankIC=-0.01)"，到底是"信号无效"还是"窄宇宙所有股都是成长beta被吸收"？
全A含非成长股, 若板块动量在全A多空组合显著>0 -> 信号本身有效, 187宇宙结论是窄宇宙假象; 若仍≈0 -> 确认信号无选股预测力。
输入: data/all_a/ret_matrix.parquet + data/all_a/industry_map.csv (build_all_a_panel.py 产出)
输出: data/all_a/cross_section_ic.json
"""
import json
import numpy as np
import pandas as pd
from scipy.stats import spearmanr

ROOT = "/Users/kaka/stock 0518/adaptive_factor_search"
RET = f"{ROOT}/data/all_a/ret_matrix.parquet"
IND = f"{ROOT}/data/all_a/industry_map.csv"
OUT = f"{ROOT}/data/all_a/cross_section_ic.json"


def main():
    ret = pd.read_parquet(RET)
    ret = ret.sort_index()
    ind = pd.read_csv(IND)
    ind["ts_code"] = ind["ts_code"].astype(str).str.strip()
    ind_idx = ind.set_index("ts_code")["industry"].reindex(ret.columns)

    # 信号: 行业动量(行业过去20日等权收益)
    mom = (1 + ret).rolling(20).apply(np.prod, raw=True) - 1
    # 行业动量矩阵 (date x ts_code): 每只股票信号=其行业动量
    ind_mom = pd.DataFrame(index=mom.index, columns=mom.columns, dtype=float)
    uniq = [u for u in pd.unique(ind_idx.values) if isinstance(u, str)]
    ind_mean = {u: mom.T.groupby(ind_idx).mean().T[u] for u in uniq}
    for u in uniq:
        mask = (ind_idx.values == u)
        ind_mom.iloc[:, mask] = ind_mean[u].values.reshape(-1, 1)
    # 未来20日收益
    fwd = (1 + ret).rolling(20).apply(np.prod, raw=True).shift(-20) - 1

    # 截面 RankIC(行业动量, 未来20日)
    ics = []
    yr = {}
    for d in mom.index:
        s = ind_mom.loc[d].values
        f = fwd.loc[d].values
        m = ~(np.isnan(s) | np.isnan(f))
        if m.sum() < 50:
            continue
        ic, _ = spearmanr(s[m], f[m])
        if not np.isnan(ic):
            ics.append(ic)
            yr.setdefault(d[:4], []).append(ic)
    ics = np.array(ics)
    res = {
        "n_periods": int(len(ics)),
        "full_rankIC_mean": round(float(ics.mean()), 4),
        "full_rankIC_std": round(float(ics.std()), 4),
        "ICIR": round(float(ics.mean() / ics.std()), 3),
        "rankIC_t": round(float(ics.mean() / (ics.std() / np.sqrt(len(ics)))), 2),
        "rankIC_win_rate": round(float((ics > 0).mean()), 4),
        "by_year": {y: round(float(np.array(v).mean()), 4) for y, v in sorted(yr.items())},
        "interpretation": "",
    }
    # 分环境(粗略): 用全A等权收益符号分牛/熊不可靠, 用年份+已知regime备注
    print(json.dumps(res, ensure_ascii=False, indent=2))
    with open(OUT, "w") as fp:
        json.dump(res, fp, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
