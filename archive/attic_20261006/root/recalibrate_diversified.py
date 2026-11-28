"""
recalibrate_diversified.py — §161: 在全A真分散宇宙重测"单主题上限≤30%是否真的降低回撤"。
§25校准曾在187(全科技)宇宙发现压单主题上限反而略增回撤(因SEMI/OPT/AI高度同向,未真分散)。
全A含低相关行业(贵金属/医疗/公用事业), 此处重测: 若单行业上限在真分散宇宙里显著降低回撤 -> 纪律成立(此前是窄宇宙假象)。
输入: data/all_a/ret_matrix.parquet + industry_map.csv (build_all_a_panel.py 产出)
输出: data/all_a/recalibrate_diversified.json
"""
import json
import numpy as np
import pandas as pd

from data_hygiene import clean_ret_matrix, hygiene_report, perf_stats

ROOT = "/Users/kaka/stock 0518/adaptive_factor_search"
RET = f"{ROOT}/data/all_a/ret_matrix.parquet"
IND = f"{ROOT}/data/all_a/industry_map.csv"
OUT = f"{ROOT}/data/all_a/recalibrate_diversified.json"

# 2026-08-15 修复三处致命 bug（详见 playbook §24）：
#   B1 极值污染：原始 ret_matrix 含 +2004.0(北交所新股首日) 等 338 个 >100% 观测，
#      收益型回测被单点极值绑架 → 现统一走 data_hygiene.clean_ret_matrix。
#   B2 MDD 算错：原 ((cum+1).cummax()-(cum+1)).max() 是绝对跌幅，净值增长后可 >1
#      （曾输出 6.98=698%，多头组合不可能）→ 现用 perf_stats 的相对回撤。
#   B3 前视偏差：以 d 日收盘动量选股，却把 d 日收益计入持仓（d 日收益本身是信号成分）
#      → 现持仓收益从 d 的下一交易日起算。


def load():
    raw = pd.read_parquet(RET).sort_index()
    print("清洗前:", hygiene_report(raw, "raw"))
    ret = clean_ret_matrix(raw)
    print("清洗后:", hygiene_report(ret, "cleaned"))
    ind = pd.read_csv(IND)
    ind["ts_code"] = ind["ts_code"].astype(str).str.strip()
    ind_idx = ind.set_index("ts_code")["industry"].reindex(ret.columns)
    return ret, ind_idx


def month_ends(ret):
    g = ret.groupby(ret.index.str[:7])
    return [v.index[-1] for _, v in g]


def build(ret, ind_idx, K, cap):
    mom = (1 + ret).rolling(20).apply(np.prod, raw=True) - 1
    mes = month_ends(ret)
    port = []
    for i, d in enumerate(mes[:-1]):
        score = mom.loc[d].dropna()
        if len(score) < K:
            continue
        sel = score.sort_values(ascending=False).head(K).index.tolist()
        guard = 0
        while guard < 30:
            guard += 1
            iw = pd.Series(1.0 / len(sel), index=sel).groupby(
                [ind_idx[s] for s in sel]).sum()
            over = [k for k in iw.index if iw[k] > cap + 1e-9]
            if not over:
                break
            to_rm = []
            target = max(1, int(round(cap * K)))
            for k in over:
                mem = sorted([s for s in sel if ind_idx[s] == k], key=lambda s: score[s])
                to_rm += mem[:max(0, len(mem) - target)]
            sel = [s for s in sel if s not in set(to_rm)]
        w = pd.Series(1.0 / len(sel), index=sel)
        nxt = mes[i + 1]
        # B3 修复：从 d 的下一交易日开始持有（d 日收益是选股信号的一部分，不可计入）
        pos = ret.index.get_loc(d)
        if pos + 1 >= len(ret.index):
            continue
        start = ret.index[pos + 1]
        sub = ret.loc[start:nxt, sel]
        if sub.empty:
            continue
        # 个股缺失日按 0 处理（等价于当日停牌不贡献收益），避免整段被 NaN 吞掉
        port.append((sub.fillna(0.0) * w).sum(axis=1))
    if not port:
        return None
    pr = pd.concat(port).sort_index()
    stats = perf_stats(pr, periods_per_year=252)  # B2 修复：相对回撤 + 几何年化
    return stats


def main():
    ret, ind_idx = load()
    rows = []
    for cap in [1.0, 0.3, 0.2]:
        r = build(ret, ind_idx, 50, cap)
        if r:
            r["cap"] = cap
            rows.append(r)
    res = {"by_cap": rows,
           "note": ("K=50, 月频调仓, 信号=个股mom_20d, 施加单行业权重上限后等权; "
                    "已修复三处bug: 极值清洗(data_hygiene)/相对MDD/去前视(T+1起持有)"),
           "universe": "真·全A 5733只 (1118交易日, tushare byday)",
           "fixed_bugs": ["extreme_outliers", "absolute_mdd", "lookahead_same_day"]}
    print(json.dumps(res, ensure_ascii=False, indent=2))
    with open(OUT, "w") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
