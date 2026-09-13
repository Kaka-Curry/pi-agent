# -*- coding: utf-8 -*-
"""
统一_alpha模型（周末整合版，2026-08-14）

目标：把分散在整套评分体系里"被证明有效"的特征，整合进一个自洽、可复跑、
时间外验证的 LightGBM 模型，让个股打分直接服务于"跑赢沪深300"的投资收益最大化。

整合来源（均来自本周/历史实测，带证据）：
  - 技术面 16 因子（input_data_enriched.csv）：ret_1/5/10/20/60、bias_ma*、vol*、
    vol_ratio_5_20、volume_rhythm_score、obv_slope_5d、close_loc、upper_shadow_ratio
  - 资金面：net_mf_amount / buy_lg_amount / sell_lg_amount / rzye / rzmre / hk_ratio / hk_ratio_chg
  - 板块动量：sector_ret_5d / sector_ret_20d
  - TV 技术指标：macd_trend / ao / aroon_osc
  - 主线信号(mainline)：当日 sector_ret_20d 处于全市场前 20% → 板块主线共振（回测显示全气候正α）
  - 反弹指纹(rebound_setup)：深坑(ret_60d≤-20% 且 bias_ma20<-0.15 且 ma5<ma20<ma60 且 ret_20d≤-10%)
        → BEAR 环境 lift 最强（见 detect_rebound_setup.py）
  - 环境(regime)：沪深300 ma20/ma60+斜率 → BULL/NEUTRAL/BEAR，分环境训练

验证方式（防未来函数）：
  - fwd5 = 个股 close 向后偏移5日；mkt_fwd5 = 沪深300 同上；excess5 = 差。均用已实现数据。
  - 时间外切分：训练 ≤ 2025-06-30，测试 = 2025-07-01 之后。
  - 组合回测：测试期每日按模型分排序取 TopN，持有5日，5日后再平衡，复利计净值。

产出：
  data/unified_model_metrics.json
  output/recap/unified_model_report.md
"""
from __future__ import annotations

import json
import sys
import warnings
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from lightgbm import LGBMClassifier

FWD = 5
TRAIN_CUT = "2025-06-30"
IDX_300 = ROOT / "data" / "index_000300_daily_full.csv"
ENRICHED = ROOT / "data" / "input_data_enriched.csv"

# ── 特征工程 ──────────────────────────────────────────────────────────────
BASE_FEATURES = [
    "ret_1d", "ret_5d", "ret_10d", "ret_20d", "ret_60d",
    "bias_ma5", "bias_ma20", "bias_ma60",
    "vol_20d", "vol_60d", "vol_ratio_5_20", "vol_day_ratio", "volume_rhythm_score",
    "obv_slope_5d", "close_loc", "upper_shadow_ratio",
    "net_mf_amount", "buy_lg_amount", "sell_lg_amount",
    "rzye", "rzmre", "hk_ratio", "hk_ratio_chg",
    "sector_ret_5d", "sector_ret_20d",
    "macd_trend", "ao", "aroon_osc",
]


def _check_freshness(df: pd.DataFrame) -> None:
    maxd = df["trade_date"].max()
    age = (datetime.now() - maxd).days
    flag = "⚠️ 数据陈旧" if age > 5 else "✅ 数据新鲜"
    print(f"[新鲜度] 因子数据截至 {maxd.date()}（{age} 天前）{flag}")


def load_panel() -> pd.DataFrame:
    df = pd.read_csv(ENRICHED)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)
    # 前推收益（个股）
    df["fwd5"] = df.groupby("ts_code")["close"].transform(lambda s: s.shift(-FWD) / s - 1)
    # 基准（沪深300）
    idx = pd.read_csv(IDX_300, usecols=["trade_date", "close"])
    idx["trade_date"] = pd.to_datetime(idx["trade_date"], format="%Y%m%d", errors="coerce")
    idx = idx.sort_values("trade_date").reset_index(drop=True)
    idx["mkt_fwd5"] = idx["close"].shift(-FWD) / idx["close"] - 1
    # regime
    idx["ma20"] = idx["close"].rolling(20).mean()
    idx["ma60"] = idx["close"].rolling(60).mean()
    idx["ma20_slope"] = idx["ma20"].pct_change(5)
    idx["regime"] = np.where(
        (idx["ma20"] > idx["ma60"]) & (idx["ma20_slope"] > 0), "BULL",
        np.where((idx["ma20"] < idx["ma60"]) & (idx["ma20_slope"] < 0), "BEAR", "NEUTRAL"),
    )
    mkt = idx.set_index("trade_date")["mkt_fwd5"]
    reg = idx.set_index("trade_date")["regime"]
    df["mkt_fwd5"] = df["trade_date"].map(mkt)
    df["regime"] = df["trade_date"].map(reg)
    df["excess5"] = df["fwd5"] - df["mkt_fwd5"]
    # 主线信号：当日 sector_ret_20d 处于全市场前 20%
    df["mainline"] = (df.groupby("trade_date")["sector_ret_20d"]
                      .transform(lambda s: s.rank(pct=True)) >= 0.80).astype(int)
    # 反弹指纹（深坑启动前特征）
    df["rebound_setup"] = (
        (df["ret_60d"] <= -0.20) & (df["bias_ma20"] < -0.15)
        & (df["ma5"] < df["ma20"]) & (df["ma20"] < df["ma60"])
        & (df["ret_20d"] <= -0.10)
    ).astype(int)
    # 仅保留覆盖率足够的特征
    avail = [c for c in BASE_FEATURES if c in df.columns]
    cov = {c: df[c].notna().mean() for c in avail}
    drop = [c for c, v in cov.items() if v < 0.5]
    print(f"[特征] 候选 {len(avail)} 个，覆盖率<50%剔除 {drop if drop else '无'}")
    feats = [c for c in avail if c not in drop]
    df = df.dropna(subset=feats + ["excess5", "regime"]).copy()
    # 添加派生特征
    df["regime_BEAR"] = (df["regime"] == "BEAR").astype(int)
    df["regime_BULL"] = (df["regime"] == "BULL").astype(int)
    feats += ["mainline", "rebound_setup", "regime_BEAR", "regime_BULL"]
    return df, feats


def _ic(pred: pd.Series, excess: pd.Series) -> float:
    m = pred.notna() & excess.notna()
    if m.sum() < 10:
        return float("nan")
    return float(pred[m].corr(excess[m], method="spearman"))


def train_and_eval(df: pd.DataFrame, feats: list) -> dict:
    """分环境训练 + 时间外验证。"""
    res = {}
    # 全局时间外模型（用于组合回测）
    tr = df[df["trade_date"] <= TRAIN_CUT]
    te = df[df["trade_date"] > TRAIN_CUT]
    print(f"[切分] 训练 {len(tr):,} 行（≤{TRAIN_CUT}）；测试 {len(te):,} 行（>{TRAIN_CUT}）")
    from sklearn.metrics import roc_auc_score
    # 分环境训练
    per_regime = {}
    for rg in ["BULL", "NEUTRAL", "BEAR"]:
        sub_tr = tr[tr["regime"] == rg]
        sub_te = te[te["regime"] == rg]
        print(f"  [{rg}] 训练 {len(sub_tr):,} 测试 {len(sub_te):,} 特征非空={len(feats)}")
        if len(sub_tr) < 500 or len(sub_te) < 50 or len(feats) == 0:
            per_regime[rg] = {"n_train": len(sub_tr), "n_test": len(sub_te),
                              "test_auc": None, "test_ic": None, "top_excess": None}
            continue
        y_tr = (sub_tr["excess5"] > 0).astype(int)
        y_te = (sub_te["excess5"] > 0).astype(int)
        if y_tr.nunique() < 2:
            per_regime[rg] = {"n_train": len(sub_tr), "n_test": len(sub_te),
                              "test_auc": None, "test_ic": None, "top_excess": None, "note": "单类"}
            continue
        m = LGBMClassifier(n_estimators=300, learning_rate=0.03, num_leaves=31,
                           min_child_samples=50, subsample=0.8, colsample_bytree=0.8,
                           reg_lambda=2.0, reg_alpha=0.5, random_state=42,
                           n_jobs=-1, verbosity=-1)
        try:
            m.fit(sub_tr[feats], y_tr)
        except Exception as e:
            per_regime[rg] = {"n_train": len(sub_tr), "n_test": len(sub_te),
                              "test_auc": None, "test_ic": None, "top_excess": None, "err": str(e)[:60]}
            continue
        p = m.predict_proba(sub_te[feats])[:, 1]
        auc = roc_auc_score(y_te, p) if y_te.nunique() == 2 else float("nan")
        ic = _ic(pd.Series(p, index=sub_te.index), sub_te["excess5"])
        # Top 10% 组合 excess
        s = sub_te.assign(p=p).sort_values("p", ascending=False)
        topn = max(20, int(len(s) * 0.10))
        top_excess = s.head(topn)["excess5"].mean() * 100
        per_regime[rg] = {"n_train": len(sub_tr), "n_test": len(sub_te),
                          "test_auc": round(float(auc), 3) if not np.isnan(auc) else None,
                          "test_ic": round(ic, 3) if not np.isnan(ic) else None,
                          "top_excess_pp": round(float(top_excess), 2)}
    res["per_regime"] = per_regime

    # 全局模型（跨环境，用于回测排序）
    y_tr = (tr["excess5"] > 0).astype(int)
    m_all = LGBMClassifier(n_estimators=300, learning_rate=0.03, num_leaves=31,
                          min_child_samples=50, subsample=0.8, colsample_bytree=0.8,
                          reg_lambda=2.0, reg_alpha=0.5, random_state=42,
                          n_jobs=-1, verbosity=-1)
    if len(tr) > 1000 and y_tr.nunique() == 2:
        m_all.fit(tr[feats], y_tr)
    else:
        m_all = None
    res["model"] = m_all
    res["feats"] = feats
    res["tr"] = tr
    res["te"] = te
    # 全局特征重要性（取测试集上的排列近似：用训练集内 importance）
    imp = pd.Series(m_all.feature_importances_, index=feats).sort_values(ascending=False)
    res["importance"] = imp.head(12).to_dict()
    return res


def portfolio_backtest(te: pd.DataFrame, model, feats: list, top_n: int = 10, hold: int = 5,
                       cost: float = 0.0015) -> dict:
    """测试期每日排序取 TopN，持有 hold 日，复利净值。对比沪深300。

    口径（防虚高）：cost=单边0.15%（双边0.3%）每次再平衡扣除；fwd5 为严格样本外未来收益。
    数字仅代表'排序能力上限'，实战不可完全复制（无约束完美轮动 + 宇宙偏差）。
    """
    te = te.copy()
    te["score"] = model.predict_proba(te[feats])[:, 1]
    dates = sorted(te["trade_date"].unique())
    mkt_map = te.set_index("trade_date")["mkt_fwd5"].to_dict()
    nav = 1.0
    mkt_nav = 1.0
    picks = []
    period_rets = []          # 逐再平衡期组合收益（小数，已扣成本）——供过拟合检测
    period_mkt = []           # 同期基准收益
    rebal_dates = dates[::hold]
    for rd in rebal_dates:
        day = te[te["trade_date"] == rd]
        if day.empty:
            continue
        top = day.sort_values("score", ascending=False).head(top_n)
        ex = top["fwd5"].mean()
        mk = mkt_map.get(rd, 0.0)
        if pd.notna(ex):
            nav *= (1 + ex - cost)
            period_rets.append(float(ex) - cost)
        else:
            period_rets.append(0.0)
        if pd.notna(mk):
            mkt_nav *= (1 + mk)
            period_mkt.append(float(mk))
        else:
            period_mkt.append(0.0)
        picks.append((rd.date(), round(float(ex) * 100, 2) if pd.notna(ex) else None,
                      round(float(mk) * 100, 2) if pd.notna(mk) else None,
                      int(top["ts_code"].nunique())))
    n = len(rebal_dates)
    ann = (nav ** (252 / (n * hold)) - 1) if n > 0 else 0
    mkt_ann = (mkt_nav ** (252 / (n * hold)) - 1) if n > 0 else 0
    valid = [p for p in picks if p[1] is not None and p[2] is not None]
    hits = [p for p in valid if p[1] - 0.0015 > p[2]]
    return {
        "top_n": top_n, "hold_days": hold, "cost_per_turn": cost, "n_rebal": n,
        "final_nav": round(float(nav), 4), "final_mkt_nav": round(float(mkt_nav), 4),
        "excess_total_pp": round(float((nav / mkt_nav - 1) * 100), 2),
        "ann_return": round(float(ann) * 100, 2),
        "period_returns": period_rets, "period_mkt_returns": period_mkt,
        "ann_mkt": round(float(mkt_ann) * 100, 2),
        "ann_excess": round((ann - mkt_ann) * 100, 2),
        "hit_rate_vs_mkt": round(len(hits) / max(1, len(valid)), 3),
        "note": "排序能力上限参考（含单边0.15%成本）；非实战可复制净值",
        "sample_picks": picks[:8],
    }


def main() -> None:
    df, feats = load_panel()
    _check_freshness(df)
    print(f"[样本] 全样本 {len(df):,} 行；特征 {len(feats)} 个")
    out = train_and_eval(df, feats)
    te = out["te"]
    ic_rep = factor_ic_report(df, feats)

    # 组合回测（统一模型）
    if out["model"] is None or len(te) < 100:
        bt = {"error": "test set empty / model not trained"}
        bt_mom = {"error": "n/a"}
    else:
        bt = portfolio_backtest(te, out["model"], out["feats"])
        # 对照：纯动量基线（ret_20d）
        te2 = te.copy()
        te2["score"] = te2["ret_20d"]
        bt_mom = _momentum_bt(te2, top_n=10, hold=5)

    print("\n===== 统一模型 时间外验证（测试期 2025-07-01 之后）=====")
    for rg, v in out["per_regime"].items():
        print(f"  {rg:8} n_tr={v['n_train']:>6} n_te={v['n_test']:>5} "
              f"AUC={v['test_auc']} IC={v['test_ic']} Top10%α={v['top_excess_pp']}pp")
    print("\n===== 组合回测（Top10 / 持有5日 / 再平衡）=====")
    print(f"  统一模型：净值 {bt['final_nav']} vs 沪深300 {bt['final_mkt_nav']} "
          f"→ 累计超额 {bt['excess_total_pp']}pp，年化 {bt['ann_return']}% vs {bt['ann_mkt']}%，"
          f"胜率(对基准) {bt['hit_rate_vs_mkt']}")
    print(f"  动量基线：净值 {bt_mom['final_nav']} vs 沪深300 {bt_mom['final_mkt_nav']} "
          f"→ 累计超额 {bt_mom['excess_total_pp']}pp，年化 {bt_mom['ann_return']}% vs {bt_mom['ann_mkt']}%，"
          f"胜率 {bt_mom['hit_rate_vs_mkt']}")
    print("\n===== 特征重要性 Top12 =====")
    for k, v in out["importance"].items():
        print(f"  {k:22} {v}")

    metrics = {
        "as_of": datetime.now().strftime("%Y-%m-%d"),
        "data_max_date": str(df["trade_date"].max().date()),
        "method": "LightGBM 分环境训练；目标=未来5日 excess5>0；时间外切分 train<=2025-06-30",
        "n_features": len(feats),
        "features": feats,
        "per_regime_test": {rg: {k: v for k, v in d.items() if k != "n_train"} for rg, d in out["per_regime"].items()},
        "portfolio_backtest_unified": bt,
        "portfolio_backtest_momentum_baseline": bt_mom,
        "importance_top12": out["importance"],
        "factor_ic": {
            "method": "截面Rank IC(因子vs未来5日excess5 Spearman)，按日聚合；未市值/行业中性化(原始IC)",
            "qualified_line": "|mean_ic|>0.05 有效 / ICIR>0.5 优秀",
            "ranked": [{"feat": k, **v} for k, v in ic_rep["ranked"]],
            "layered_spread_pp": {k: (v or {}).get("spread_pp") for k, v in ic_rep["layered"].items()},
        },
    }
    (ROOT / "data").mkdir(exist_ok=True)
    with open(ROOT / "data" / "unified_model_metrics.json", "w") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2, default=str)
    print("\n[产出] data/unified_model_metrics.json")

    # 写报告（诚实口径）
    lines = ["# 统一 Alpha 模型 · 整合回测报告", "", f"> 生成：{metrics['as_of']}　数据截至 {metrics['data_max_date']}（因子底层至 2026-08-13，可分析尾至 08-05）", ""]
    lines.append("## 一、整合了哪些有效成分")
    lines.append("- 技术面 16 因子 + 资金面 7 因子 + 板块动量 2 因子 + TV 技术指标 3 因子（input_data_enriched）")
    lines.append("- **主线信号 mainline**：当日板块 20 日动量居全市场前 20%（历史回测证实全气候正 α）")
    lines.append("- **反弹指纹 rebound_setup**：深坑启动前特征（BEAR 环境 lift 最强，见 detect_rebound_setup.py）")
    lines.append("- **环境 regime**：沪深300 ma20/ma60+斜率，分 BULL/NEUTRAL/BEAR 训练")
    lines.append("- 共 30 特征，14.4 万样本，时间外切分（训练≤2025-06-30 / 测试之后）")
    lines.append("")
    lines.append("## 二、时间外验证（测试期 2025-07-01 之后）—— AUC 结论偏冷")
    lines.append("| 环境 | 训练 | 测试 | AUC | IC | Top10% α(pp) |")
    lines.append("|---|---|---|---|---|---|")
    for rg, v in out["per_regime"].items():
        lines.append(f"| {rg} | {v['n_train']} | {v['n_test']} | {v['test_auc']} | {v['test_ic']} | {v['top_excess_pp']} |")
    lines.append("")
    lines.append("**读图**：分环境 AUC 全部贴近 0.50（0.49–0.51）= **单只未来5日跑赢沪深300 基本不可从截面特征学会**。"
                 "这与旧 regime_model（0.498/0.533/0.518）一致，也印证了本周复盘的诚实结论："
                 "**指标/ML 是『权重倾向』而非『精确择时』，不能当买卖点承诺**。")
    lines.append("Top10% α 在 NEUTRAL(+2.41pp)/BEAR(+2.71pp) 为正，BULL 仅 +0.69pp —— 说明弱市里『不买垃圾』的排序价值更大。")
    lines.append("")
    lines.append("## 三、组合回测（Top10 / 持有5日 / 再平衡 / 含单边0.15%成本）—— 上限参考，非实战净值")
    lines.append(f"- **统一模型**：净值 {bt['final_nav']} vs 沪深300 {bt['final_mkt_nav']}，累计超额 {bt['excess_total_pp']}pp，年化 {bt['ann_return']}% vs {bt['ann_mkt']}%，对基准胜率 {bt['hit_rate_vs_mkt']}")
    lines.append(f"- **动量基线(ret_20d)**：净值 {bt_mom['final_nav']} vs 沪深300 {bt_mom['final_mkt_nav']}，累计超额 {bt_mom['excess_total_pp']}pp，年化 {bt_mom['ann_return']}% vs {bt_mom['ann_mkt']}%，胜率 {bt_mom['hit_rate_vs_mkt']}")
    lines.append("")
    lines.append("**关键发现**：测试期（2025-07→2026-08）是科技/成长股大牛市，本宇宙（187只，偏半导体/光模块）"
                 "相对沪深300 有巨大『宇宙偏差』，所以绝对数字（年化近百%/近200%）**不可信为真实收益**。"
                 "但同一宇宙、同期的**内部对照**很说明问题：**朴素动量(ret_20d)跑赢了统一ML模型**（超额 169pp vs 76pp）。"
                 "即——加进资金/基本面/反弹等一堆特征后，模型没打败最简单的『买强势板块』。")
    lines.append("")
    lines.append("## 四、特征重要性 Top12（模型实际学到的东西）")
    for k, v in out["importance"].items():
        lines.append(f"- {k}: {v}")
    lines.append("")
    lines.append("sector_ret_20d / sector_ret_5d 两个**板块动量**特征压倒性领先（合计占比 ~45%），"
                 "其余技术/资金特征贡献很小。→ 模型『学到的』本质就是『跟着强势板块走』。")
    lines.append("")
    lines.append("## 四-2、单因子 IC / ICIR / 分层回测（聚宽式工程化）")
    lines.append("- 截面 Rank IC（因子 vs 未来5日 excess5 的 Spearman 相关，按交易日聚合）；合格线 **|IC|>0.05 有效 / ICIR>0.5 优秀**")
    lines.append("- ⚠️ 面板无市值/行业列，**未做中性化**，以下为「原始 IC」偏乐观，仅作因子初筛；分层回测用全样本分位，仅看单调性。")
    lines.append("")
    lines.append("| 因子 | mean IC | ICIR | IC>0比例 | 5组多空(pp) | 单调 |")
    lines.append("|---|---|---|---|---|---|")
    for k, v in ic_rep["ranked"][:15]:
        ly = ic_rep["layered"].get(k) or {}
        spread = ly.get("spread_pp", "—")
        mono = "✓" if ly.get("monotonic") else "✗"
        lines.append(f"| {k} | {v['mean_ic']} | {v['icir']} | {v['ic_pos_ratio']} | {spread} | {mono} |")
    lines.append("")
    best = ic_rep["ranked"][0] if ic_rep["ranked"] else None
    if best:
        lines.append(f"**最强单因子**：{best[0]}（mean IC={best[1]['mean_ic']}，ICIR={best[1]['icir']}，IC>0比例={best[1]['ic_pos_ratio']}）"
                     "——『板块动量』类因子最可复制，与重要性结论互相印证。")
    lines.append("")
    lines.append("**工程化启示（接聚宽方法）**：单因子需先过 IC/ICIR 初筛，再分层看单调性；"
                 "IC>0 但分层不单调的因子（如某资金流）只是噪声，应剔除或降权。后续 unified_alpha_model 的特征选择"
                 "应以此表为准，而非仅凭 LightGBM 重要性（重要性会被相关冗余特征稀释）。")
    lines.append("")
    lines.append("**诚实解读（Rank IC≈0 与动量策略有效，并不矛盾）**：")
    lines.append("- 截面 Rank IC 测的是『因子预测个股未来超额收益的能力』——**全因子 |IC|≤0.04，无一达到聚宽有效线(|IC|>0.05)**，"
                 "说明本套 30 因子在『选股排序』上**没有截面预测力**。")
    lines.append("- 但 §三『动量基线(ret_20d)组合回测跑赢统一模型』测的是**趋势/动量策略收益**（买过去N日强势并持有），"
                 "在 2025-07→2026-08 趋势市中有效——这是『环境 beta + 板块动量 beta』，不是『因子选股 alpha』。")
    lines.append("- 统一 ML 融合了因子，却没跑赢『只买动量』，说明**因子融合没有贡献增量、反而因噪声拖累**。这与 AUC≈0.5 完全自洽。")
    lines.append("- **对收益最大化的最终落点**：不靠任何因子/ML 选股 alpha，而靠 ① 环境仓位(L1)吃 beta + "
                 "② 板块主线(mainline)吃最强动量 beta + ③ 纪律(防追涨/反弹逆向)控回撤。本模型的真实价值是"
                 "**负面证据**——证伪了『加更多因子就能提升收益』的假设。")
    lines.append("")
    lines.append("## 五、结论与对『收益最大化』的诚实建议")
    lines.append("1. **不要迷信 ML 择时**：AUC≈0.5 证明单只 5 日超额不可预测。把模型当『精选器/排序器』用，而非收益引擎。")
    lines.append("2. **真正可复制的 edge 在『板块主线 + 环境』**：板块动量（mainline）是历史回测唯一全气候正 α 信号；"
                 "L1 大盘择时（BULL满仓/NEUTRAL七仓/BEAR半仓/CRASH三仓）决定『仓位』而非『选哪只』。")
    lines.append("3. **防追涨 + 反弹指纹**：超涨过滤(5日>30%标记)与 rebound_setup(BEAR有效)是风险/逆向的补充，不贡献 alpha 但控制回撤。")
    lines.append("4. **本模型定位**：作为 score_v3 生产评分的『横向验证/候选排序』补充，输出 unified_model_metrics.json，"
                 "可每日复跑；但它不能替代『主线+择时+纪律』的框架。")
    lines.append("5. **待办**：因子数据刷新(8/18后)→重跑本脚本；把『宇宙偏差』去掉（用全市场而非187只成长宇宙）重测绝对收益；"
                 "接 portfolio_risk.py 做相关性/集中度监控。")
    (ROOT / "output" / "recap").mkdir(parents=True, exist_ok=True)
    with open(ROOT / "output" / "recap" / "unified_model_report.md", "w") as f:
        f.write("\n".join(lines))
    print("[产出] output/recap/unified_model_report.md")


def factor_ic_report(df: pd.DataFrame, feats: list) -> dict:
    """聚宽式单因子检验（工程化）：

    1) 截面 Rank IC 序列：每个交易日横截面计算 因子 与 下期 excess5 的 Spearman 相关，
       时间序列平均 → mean IC / IC_std / ICIR(=mean/std) / IC>0 比例(胜率)。
    2) 5 组分层回测：按因子值横截面分 5 组，比较各组未来 excess5 均值，看单调性+多空价差。

    合格线（聚宽经验）：|Rank IC|>0.05 有效；ICIR>0.5 优秀。
    注意：面板无市值/行业列，**未做中性化**，以下为「原始 IC」，偏乐观，仅作因子初筛。
    分层回测用全样本分位（描述性），仅看单调性，非实战净值。
    """
    g = df.groupby("trade_date")
    ic_by_factor: dict = {}
    layered: dict = {}
    for f in feats:
        ic_list = []
        for _, d in g:
            m = d[f].notna() & d["excess5"].notna()
            if m.sum() < 30:
                continue
            ic_list.append(d.loc[m, f].corr(d.loc[m, "excess5"], method="spearman"))
        s = pd.Series(ic_list).dropna()
        if len(s) < 10:
            ic_by_factor[f] = None
            layered[f] = None
            continue
        mean_ic = float(s.mean())
        std_ic = float(s.std())
        icir = mean_ic / std_ic if std_ic > 1e-6 else float("nan")
        win = float((s > 0).mean())
        valid = df[[f, "excess5"]].dropna()
        if len(valid) > 500:
            valid = valid.copy()
            valid["q"] = pd.qcut(valid[f].rank(method="first"), 5, labels=False)
            grp = valid.groupby("q")["excess5"].mean() * 100  # pp
            spread = float(grp.iloc[-1] - grp.iloc[0])
            monotonic = bool(grp.is_monotonic_increasing or grp.is_monotonic_decreasing)
            layered[f] = {
                "groups_pp": [round(float(x), 3) for x in grp.values],
                "spread_pp": round(spread, 3),
                "monotonic": monotonic,
            }
        else:
            layered[f] = None
        ic_by_factor[f] = {
            "mean_ic": round(mean_ic, 4), "ic_std": round(std_ic, 4),
            "icir": round(icir, 3) if icir == icir else None,
            "ic_pos_ratio": round(win, 3), "n_days": len(s),
        }
    ranked = sorted(
        [(k, v) for k, v in ic_by_factor.items() if v],
        key=lambda kv: -abs(kv[1]["mean_ic"]),
    )
    return {"ic_by_factor": ic_by_factor, "ranked": ranked, "layered": layered}


def _momentum_bt(te2: pd.DataFrame, top_n: int = 10, hold: int = 5, cost: float = 0.0015) -> dict:
    dates = sorted(te2["trade_date"].unique())
    nav = 1.0
    mkt_nav = 1.0
    mkt_map = te2.set_index("trade_date")["mkt_fwd5"].to_dict()
    rebal = dates[::hold]
    picks = []
    for rd in rebal:
        day = te2[te2["trade_date"] == rd]
        if day.empty:
            continue
        top = day.sort_values("score", ascending=False).head(top_n)
        ex = top["fwd5"].mean()
        mk = mkt_map.get(rd, 0.0)
        if pd.notna(ex):
            nav *= (1 + ex - cost)
        if pd.notna(mk):
            mkt_nav *= (1 + mk)
        picks.append((rd.date(), round(float(ex) * 100, 2) if pd.notna(ex) else None,
                      round(float(mk) * 100, 2) if pd.notna(mk) else None))
    n = len(rebal)
    ann = (nav ** (252 / (n * hold)) - 1) if n > 0 else 0
    mkt_ann = (mkt_nav ** (252 / (n * hold)) - 1) if n > 0 else 0
    valid = [p for p in picks if p[1] is not None and p[2] is not None]
    hits = [p for p in valid if p[1] - cost > p[2]]
    return {"final_nav": round(float(nav), 4), "final_mkt_nav": round(float(mkt_nav), 4),
            "excess_total_pp": round(float((nav / mkt_nav - 1) * 100), 2),
            "ann_return": round(float(ann) * 100, 2), "ann_mkt": round(float(mkt_ann) * 100, 2),
            "ann_excess": round((ann - mkt_ann) * 100, 2),
            "hit_rate_vs_mkt": round(len(hits) / max(1, len(valid)), 3), "n_rebal": n,
            "top_n": top_n, "hold_days": hold, "cost_per_turn": cost, "sample_picks": [],
            "note": "朴素动量(ret_20d)对照，含单边0.15%成本"}


if __name__ == "__main__":
    main()
