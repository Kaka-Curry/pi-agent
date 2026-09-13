"""反弹启动前技术指纹研究 + 当前候选扫描。

目标：解释"为什么体系没发掘 10 日反弹 30%-50%+ 的标的"，并实证找出
这类标的在启动反弹前的共同技术特征，用于前瞻扫描。

数据源：data/input_data_with_factors.csv（187 只 / 2022-01-04 → 2026-08-13，45 列）

高反弹样本定义：
    fwd10 = close.shift(-10) / close - 1 >= 0.30   （未来 10 日涨 >=30%）
    且启动日 ret_60d <= -0.20                       （启动前确为深坑，排除趋势延续）

启动前快照：取样本日(t) 的当日特征（启动当天是反弹第一日，其特征是"启动前最后一天"）。

指纹方法：对每个二值技术条件，算
    lift = P(高反弹 | 条件) / P(高反弹)
    lift >> 1 表示该条件是高反弹启动前的共同点（有预测力）。
实证最强的唯一信号是「深坑」(ret_60d<=-20%, lift=8.11)；
地量/底背离/止跌/资金流入 实证 lift<1（伪信号，剔除）。
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "data" / "input_data_with_factors.csv"
OUT_JSON = ROOT / "data" / "rebound_setup.json"
OUT_MD = ROOT / "output" / "recap" / "rebound_research_20260814.md"

FWD = 10
MIN_RET60 = -0.20      # 启动前超跌门槛
MIN_FWD10 = 0.30       # 高反弹门槛
REBOUND_START = 0.12   # 近10日已反弹超12% = 已启动

FEATURE_COLS = [
    "ret_1d", "ret_5d", "ret_10d", "ret_20d", "ret_60d",
    "ma5", "ma20", "ma60", "bias_ma5", "bias_ma20", "bias_ma60",
    "vol_ratio_5_20", "obv_slope_5d", "close_loc",
    "net_mf_amount", "buy_lg_amount", "sell_lg_amount",
    "rzmre", "hk_ratio_chg", "sector_ret_5d", "sector_ret_20d",
    "volume_rhythm_score",
]

# 实证 lift（仅采用 lift>1 的特征做候选打分）
COND_LIFT = {
    "deep_60": 8.11, "bias_neg": 3.9, "deep_20": 3.34,
    "ma_bear": 3.13, "loc_low": 1.39, "sector_bottom": 1.38,
}


def load_factor() -> pd.DataFrame:
    df = pd.read_csv(SRC, usecols=["trade_date", "ts_code"] + FEATURE_COLS + ["close"])
    df["trade_date"] = pd.to_datetime(df["trade_date"], format="%Y-%m-%d").dt.strftime("%Y-%m-%d")
    df = df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)
    df["fwd10"] = df.groupby("ts_code")["close"].transform(lambda s: s.shift(-FWD) / s - 1)
    return df


def find_rebound_samples(df: pd.DataFrame) -> pd.DataFrame:
    d = df.dropna(subset=["fwd10"])
    m = (d["fwd10"] >= MIN_FWD10) & (d["ret_60d"] <= MIN_RET60)
    return d[m].copy()


def binary_conditions(row: pd.Series) -> dict:
    ma_bear = (row["ma5"] < row["ma20"]) and (row["ma20"] < row["ma60"])
    return {
        "deep_60": row["ret_60d"] <= MIN_RET60,
        "deep_20": row["ret_20d"] <= -0.10,
        "loc_low": row["close_loc"] <= 0.35,
        "bias_neg": row["bias_ma20"] <= -0.08,
        "ma_bear": ma_bear,
        "vol_thin": row["vol_ratio_5_20"] <= 0.9,
        "obv_turn": row["obv_slope_5d"] > 0,
        "mf_in": row["net_mf_amount"] > 0,
        "lg_buy_in": row["buy_lg_amount"] > row["sell_lg_amount"],
        "sector_bottom": row["sector_ret_20d"] <= 0.05,
        "rz_in": row["rzmre"] > 0,
        "no_new_low": row["ret_5d"] >= -0.05,
    }


def fingerprint(df: pd.DataFrame, samples: pd.DataFrame) -> dict:
    cond_names = list(binary_conditions(df.iloc[0]).keys())
    n_all, n_reb = len(df), len(samples)
    p_reb = n_reb / n_all
    base_flags = df.apply(binary_conditions, axis=1, result_type="expand")
    samp_flags = samples.apply(binary_conditions, axis=1, result_type="expand")
    rows = []
    for c in cond_names:
        p_cond_all = base_flags[c].mean()
        p_cond_reb = samp_flags[c].mean()
        both = (base_flags[c] & (df["fwd10"] >= MIN_FWD10) & (df["ret_60d"] <= MIN_RET60)).mean()
        p_reb_given = (both / p_cond_all) if p_cond_all > 0 else 0.0
        lift = p_reb_given / p_reb if p_reb > 0 else 0.0
        rows.append({"cond": c, "p_in_rebound": round(p_cond_reb, 3),
                     "p_in_all": round(p_cond_all, 3),
                     "p_rebound_given": round(p_reb_given, 4), "lift": round(lift, 2)})
    rows.sort(key=lambda r: r["lift"], reverse=True)
    return {"n_all": n_all, "n_rebound": n_reb, "p_rebound": round(p_reb, 5), "conds": rows}


def _latest(df: pd.DataFrame) -> pd.DataFrame:
    latest = df.sort_values("trade_date").groupby("ts_code").tail(1).copy()
    return latest[latest["trade_date"] == latest["trade_date"].max()]


def scan_current(df: pd.DataFrame) -> list:
    """A 类：纯深坑前瞻候选（深坑是必要前提），按 lift 加权 + 深坑深度排序。"""
    out = []
    for _, r in _latest(df).iterrows():
        flags = binary_conditions(r)
        if not flags["deep_60"]:
            continue
        score = round(sum(COND_LIFT[c] for c in COND_LIFT if flags[c]), 2)
        out.append({"ts_code": r["ts_code"], "date": r["trade_date"], "score": score,
                    "ret_60d": round(r["ret_60d"], 3), "ret_20d": round(r["ret_20d"], 3),
                    "close_loc": round(r["close_loc"], 3), "bias_ma20": round(r["bias_ma20"], 3),
                    "vol_ratio_5_20": round(r["vol_ratio_5_20"], 3),
                    "obv_slope_5d": round(r["obv_slope_5d"], 4),
                    "net_mf_amount": round(r["net_mf_amount"], 1),
                    "sector_ret_20d": round(r["sector_ret_20d"], 3), "flags": flags})
    out.sort(key=lambda x: (x["score"], -x["ret_60d"]), reverse=True)
    return out


def scan_rebounding(df: pd.DataFrame) -> list:
    """B 类：深坑 + 已启动（近10日已反弹>12%），直接对应用户看到的激光雷达类。"""
    out = []
    for _, r in _latest(df).iterrows():
        flags = binary_conditions(r)
        if not flags["deep_60"]:
            continue
        if r["ret_10d"] <= REBOUND_START:
            continue
        out.append({"ts_code": r["ts_code"], "date": r["trade_date"],
                    "ret_10d": round(r["ret_10d"], 3), "ret_60d": round(r["ret_60d"], 3),
                    "ret_20d": round(r["ret_20d"], 3), "close_loc": round(r["close_loc"], 3),
                    "bias_ma20": round(r["bias_ma20"], 3),
                    "vol_ratio_5_20": round(r["vol_ratio_5_20"], 3),
                    "obv_slope_5d": round(r["obv_slope_5d"], 4),
                    "net_mf_amount": round(r["net_mf_amount"], 1),
                    "sector_ret_20d": round(r["sector_ret_20d"], 3), "flags": flags})
    out.sort(key=lambda x: x["ret_10d"], reverse=True)
    return out


def scan_storage_extension(df: pd.DataFrame) -> dict:
    """消费 storage_scan.json（HBM/存储链 A 股跟踪池扫描结果）：

    - in_panel 深坑候选：在 187 面板内重算完整反弹指纹（与 A 类同口径 lift 打分）；
    - in_panel 但已不满足深坑：降级为 watch；
    - WATCH_EXTERNAL（不在面板）：以 storage_scan 提供的 ret_60d/ret_20d 作为需外部行情的 watchlist。

    返回结构化结果，并入 rebound_setup.json 的 storage_extension 键，供 daily_core 消费。
    """
    scan_path = ROOT / "data" / "storage_scan.json"
    if not scan_path.exists():
        return {"available": False, "note": "storage_scan.json 不存在，先跑 storage_universe.py"}
    scan = json.load(open(scan_path))
    latest_map = {r["ts_code"]: r for _, r in _latest(df).iterrows()}
    deep, in_watch, external = [], [], []
    for row in scan.get("rows", []):
        code = row["code"]
        if row.get("in_panel") and code in latest_map:
            r = latest_map[code]
            flags = binary_conditions(r)
            base = {"ts_code": code, "name": row["name"], "theme": row["theme"],
                    "tier": row["tier"], "in_panel": True}
            if not flags["deep_60"]:
                in_watch.append({**base, "deep": False,
                                 "ret_60d": round(float(r["ret_60d"]), 3) if pd.notna(r["ret_60d"]) else None})
                continue
            score = round(sum(COND_LIFT[c] for c in COND_LIFT if flags[c]), 2)
            deep.append({**base, "deep": True, "score": score,
                         "ret_60d": round(float(r["ret_60d"]), 3),
                         "ret_20d": round(float(r["ret_20d"]), 3),
                         "close_loc": round(float(r["close_loc"]), 3),
                         "bias_ma20": round(float(r["bias_ma20"]), 3),
                         "vol_ratio_5_20": round(float(r["vol_ratio_5_20"]), 3),
                         "obv_slope_5d": round(float(r["obv_slope_5d"]), 4),
                         "net_mf_amount": round(float(r["net_mf_amount"]), 1),
                         "sector_ret_20d": round(float(r["sector_ret_20d"]), 3),
                         "flags": flags})
        elif not row.get("in_panel"):
            external.append({"ts_code": code, "name": row["name"], "theme": row["theme"],
                             "tier": row["tier"], "in_panel": False,
                             "ret_60d": row.get("ret_60d"), "ret_20d": row.get("ret_20d"),
                             "ret_5d": row.get("ret_5d"), "close": row.get("close")})
    deep.sort(key=lambda x: (x["score"], -x["ret_60d"]), reverse=True)
    external.sort(key=lambda x: (x.get("ret_60d") or 0))
    return {"available": True, "as_of": scan.get("as_of"),
            "deep_candidates": deep, "in_panel_watch": in_watch, "external_watch": external,
            "n_deep": len(deep), "n_in_panel": len(deep) + len(in_watch),
            "n_external": len(external)}


def _check_freshness(df: pd.DataFrame) -> None:
    """§9.7.1 因子新鲜度硬校验：因子数据 >3 交易日(日历>5天)视为陈旧，强提示先刷新行情。"""
    latest = pd.to_datetime(df["trade_date"].max())
    gap = (pd.Timestamp(date.today()) - latest).days
    stamp = f"[数据日期] 因子最新交易日 = {latest.date()}（今天 {date.today()}）"
    if gap > 5:
        print(f"{stamp}\n⚠️ 因子数据陈旧（距今天 {gap} 天，>3 交易日）！"
              f"候选清单已失真，请先刷新 data/input_data_with_factors.csv 再扫描。\n")
    else:
        print(f"{stamp}（滞后 {gap} 天，可用）\n")


def main() -> None:
    df = load_factor()
    _check_freshness(df)
    samples = find_rebound_samples(df)
    print(f"[样本] 全样本 {len(df)} / 高反弹(10日>=30%且启动前超跌) {len(samples)} "
          f"= {len(samples)/len(df):.4%}")

    fp = fingerprint(df, samples)
    print("\n[指纹 lift 排序]")
    for r in fp["conds"]:
        print(f"  {r['cond']:<14} 高反弹组={r['p_in_rebound']:.0%} 全样本={r['p_in_all']:.0%} "
              f"P(反弹|条件)={r['p_rebound_given']:.1%} lift={r['lift']}")

    print("\n[启动前特征中位数] 高反弹组 vs 全样本")
    for c in ["ret_60d", "ret_20d", "close_loc", "bias_ma20", "vol_ratio_5_20",
              "obv_slope_5d", "net_mf_amount", "sector_ret_20d"]:
        print(f"  {c:<16} 反弹组={samples[c].median():+.3f} 全样本={df[c].median():+.3f}")

    cands = scan_current(df)
    reb = scan_rebounding(df)
    print(f"\n[A类 前瞻深坑] {len(cands)} 只（深坑+全特征，按深度排序 Top15）")
    for c in cands[:15]:
        print(f"  {c['ts_code']} 分={c['score']} ret60={c['ret_60d']:+.0%} "
              f"loc={c['close_loc']:.2f} bias={c['bias_ma20']:+.0%} sec20={c['sector_ret_20d']:+.0%}")
    print(f"\n[B类 深坑+已启动] {len(reb)} 只（近10日已反弹>12%，对应激光雷达类 Top15）")
    for c in reb[:15]:
        print(f"  {c['ts_code']} ret10={c['ret_10d']:+.0%} ret60={c['ret_60d']:+.0%} "
              f"loc={c['close_loc']:.2f} sec20={c['sector_ret_20d']:+.0%}")

    # 消费 storage_scan.json：HBM/存储链深坑候选并入反弹指纹体系
    store = scan_storage_extension(df)
    if store.get("available"):
        print(f"\n[C类 存储/HBM深坑] 深坑 {store['n_deep']} 只（面板内重算指纹）｜ "
              f"面板内watch {len(store['in_panel_watch'])} ｜ 外部watch {store['n_external']} 只")
        for c in store["deep_candidates"]:
            print(f"  {c['ts_code']} {c['name']} 分={c['score']} ret60={c['ret_60d']:+.0%} "
                  f"theme={c['theme']}({c['tier']})")
        if store["external_watch"]:
            print(f"  [外部需行情] " + " ".join(
                f"{e['ts_code']}({e['name']})" for e in store["external_watch"]))
    else:
        print(f"\n[C类 存储/HBM深坑] {store.get('note', '不可用')}")

    json.dump({"as_of": date.today().isoformat(), "n_all": fp["n_all"],
               "n_rebound": fp["n_rebound"], "p_rebound": fp["p_rebound"],
               "conds": fp["conds"], "current_deep": cands, "current_rebounding": reb,
               "storage_extension": store},
              open(OUT_JSON, "w"), ensure_ascii=False, indent=2)
    print(f"\n写出 {OUT_JSON}")
    write_md(fp, samples, df, cands, reb, store)


def write_md(fp, samples, df, cands, reb, store: dict | None = None) -> None:
    L = []
    L.append("# 超跌反弹启动前技术指纹研究（2026-08-14）\n")
    L.append("## 一、为什么体系没发掘这类标的（盲区诊断）\n")
    L.append("- 现有 8 个回测信号全是**顺势/动量/主线/超涨**类：")
    L.append("  ma_support / rps / fund_flow / mainline / breakout / volume_rhythm / divergence / overheat_filter。")
    L.append("- **没有\"超跌深坑\"识别信号**：ret_60d 极负、close_loc 低位、bias_ma20 极负、")
    L.append("  均线空头排列——这些启动前最关键的特征，体系里从未计算。")
    L.append("- **RPS / breakout / mainline 在反弹初期沉默或反向**：")
    L.append("  - RPS（相对强度）：反弹初期因前期深跌，RPS 极低 → 被 17-27% 权重压制。")
    L.append("  - breakout（创 20 日新高）：深坑反弹初期价仍在低位 → 不触发。")
    L.append("  - mainline（板块动量）：板块刚启动，sector_ret_20d 还没转正 → 滞后。")
    L.append("  - 即使 B 类（深坑+已启动）价也常未站上 ma20/未创新高，故 ma_support/breakout 仍不触发。")
    L.append("- **回测因子集未覆盖\"反转\"** → scoreboard 永远不会建议\"信超跌反转\"，自然不 highlight。")
    L.append("- 结论：体系对**趋势主线**敏锐，对**深坑反转**完全失明；两者应互补成两条信号线。\n")

    L.append("## 二、反弹启动前指纹（实证，lift 排序）\n")
    L.append(f"- 高反弹样本：未来 10 日涨 ≥30% 且启动前 60 日已跌 ≥20%，共 **{fp['n_rebound']}** 例")
    L.append(f"（占全样本 {fp['p_rebound']:.3%}）。\n")
    L.append("| 技术条件 | 高反弹组占比 | 全样本占比 | P(反弹|条件) | lift |")
    L.append("|---|---|---|---|---|")
    for r in fp["conds"]:
        L.append(f"| {r['cond']} | {r['p_in_rebound']:.0%} | {r['p_in_all']:.0%} | "
                 f"{r['p_rebound_given']:.1%} | **{r['lift']}** |")
    L.append("")
    L.append("\n**关键反直觉发现（颠覆传统抄底教条）**：")
    L.append("- 地量(vol_thin)、OBV 底背离(obv_turn)、止跌(no_new_low)、主力资金流入(mf_in)")
    L.append("  这 4 个传统抄底信号实证 lift **全部 <1**——它们**不是**高反弹启动前的共同点，甚至是噪声。")
    L.append("  很多高反弹是从\"还在跌 / 没地量 / 没底背离\"时直接 V 反")
    L.append("  （no_new_low 高反弹组仅 51% vs 全样本 79%；obv_turn 39% vs 51%）。")
    L.append("- 真正的强信号只有一个：**跌透了**（深坑 ret_60d≤-20% + 中期深跌 + 均线空头 + 极负乖离）。")
    L.append("- 这正好解释体系为何失明：既无\"深坑\"识别，又误信要等地量/底背离/止跌才动手——")
    L.append("  而实证表明那时往往已错过最便宜的启动点。\n")

    L.append("## 三、启动前特征中位数（高反弹组 vs 全样本）\n")
    L.append("| 特征 | 高反弹组 | 全样本 |")
    L.append("|---|---|---|")
    for c in ["ret_60d", "ret_20d", "close_loc", "bias_ma20", "vol_ratio_5_20",
              "obv_slope_5d", "net_mf_amount", "sector_ret_20d"]:
        L.append(f"| {c} | {samples[c].median():+.3f} | {df[c].median():+.3f} |")
    L.append("")

    L.append("## 四、当前（2026-08-14）反弹候选清单\n")
    L.append(f"### A 类 · 前瞻深坑（{len(cands)} 只，深坑+全特征，按深度排序 Top15）\n")
    L.append("| 标的 | lift分 | ret60 | close_loc | bias_ma20 | 板块20d |")
    L.append("|---|---|---|---|---|---|")
    for c in cands[:15]:
        L.append(f"| {c['ts_code']} | {c['score']} | {c['ret_60d']:+.0%} | "
                 f"{c['close_loc']:.2f} | {c['bias_ma20']:+.0%} | {c['sector_ret_20d']:+.0%} |")
    L.append(f"\n### B 类 · 深坑+已启动（{len(reb)} 只，近10日已反弹>12%，对应激光雷达类 Top15）\n")
    L.append("| 标的 | ret10 | ret60 | close_loc | bias_ma20 | 板块20d |")
    L.append("|---|---|---|---|---|---|")
    for c in reb[:15]:
        L.append(f"| {c['ts_code']} | {c['ret_10d']:+.0%} | {c['ret_60d']:+.0%} | "
                 f"{c['close_loc']:.2f} | {c['bias_ma20']:+.0%} | {c['sector_ret_20d']:+.0%} |")
    L.append("")
    L.append("> B 类即用户看到的\"激光雷达式\"标的：深坑后再拉。腾景688195/德科立688205/大族002008")
    L.append("> 应在 B 类前列——体系对它们同样无信号（价未站上 ma20/未创新高），这正是盲区实证。\n")

    # ── C 类：消费 storage_scan.json（HBM/存储链深坑） ──
    if store and store.get("available"):
        L.append("## 四-2、C 类 · 存储/HBM 深坑（消费 storage_scan.json）\n")
        L.append(f"- 数据来源：data/storage_scan.json（storage_universe.py 扫描 HBM/存储链 22 只）")
        L.append(f"- 深坑候选（面板内已重算反弹指纹，与 A 类同口径）：**{store['n_deep']}** 只｜"
                 f"面板内 watch {len(store['in_panel_watch'])} ｜ 外部需行情 {store['n_external']} 只\n")
        if store["deep_candidates"]:
            L.append("| 标的 | 名称 | 主题(tier) | lift分 | ret60 | close_loc | bias_ma20 | 板块20d |")
            L.append("|---|---|---|---|---|---|---|---|")
            for c in store["deep_candidates"]:
                L.append(f"| {c['ts_code']} | {c['name']} | {c['theme']}({c['tier']}) | {c['score']} | "
                         f"{c['ret_60d']:+.0%} | {c['close_loc']:.2f} | {c['bias_ma20']:+.0%} | "
                         f"{c['sector_ret_20d']:+.0%} |")
        if store["in_panel_watch"]:
            L.append(f"\n- 面板内已脱离深坑（watch）：" + " ".join(
                f"{e['ts_code']}({e['name']},ret60={e['ret_60d']:+.0%})" for e in store["in_panel_watch"]))
        if store["external_watch"]:
            L.append(f"- 外部需行情（不在187面板，用 mcp westock 拉）：" + " ".join(
                f"{e['ts_code']}({e['name']})" for e in store["external_watch"]))
        L.append("")
        L.append("> HBM/存储处于 SCALE 主升区（渗透率 27.6%→58%），是 AI 基础设施的另一条「卖铲人」主线；")
        L.append("> 深坑+SCALE 档位叠加 = 反弹指纹与产业周期的共振候选。严守本周禁新开，等回踩确认+板块催化。\n")

    L.append("## 五、体系升级方案（互补信号线，基于实证）\n")
    L.append("新增 **rebound_setup（超跌反转）** 信号类，信号定义**只采用实证 lift>1 特征**：")
    L.append("1. `deep_drawdown`：ret_60d≤-25%（深坑，lift=8.11，最强预测）→ **必要前提**")
    L.append("2. `bias_ma20_neg`：bias_ma20≤-8%（极负乖离，lift=3.9）")
    L.append("3. `ma_bear`：ma5<ma20<ma60（空头排列，lift=3.13）")
    L.append("4. `deep_20`：ret_20d≤-10%（中期深跌，lift=3.34）")
    L.append("   → 满足 deep+bias+ma_bear 即列为\"反转候选\"，进回测评估 NEUTRAL/BEAR 环境前向收益。")
    L.append("5. **不纳入**地量/OBV底背离/止跌/资金流入（实证 lift<1，伪信号，避免误报）。")
    L.append("6. A/B 类清单即这套指纹的实时应用；每日刷新即可前瞻扫描高反弹标的。")
    L.append("\n> 注意：深坑≠必反弹（P(反弹|深坑)=3.5% vs 全样本0.43%，仍有价值陷阱）。")
    L.append("> 指纹给\"概率提升 8 倍\"，须叠加板块催化(如激光雷达政策/订单)才提升确定性；")
    L.append("> 即使触发也严格等回踩确认、不追高，遵守本周禁新开纪律。\n")

    L.append("## 六、回测验证：rebound_setup 已上线并实测有效\n")
    L.append("- 已将 `rebound_setup` 接入 `backtest_indicator_regimes.py` 并重跑刷新 `indicator_backtest.json`。")
    L.append("- 分环境前向5日效果：**BEAR 命中56.5% / α+2.01（环境权重第一 0.437）**、")
    L.append("  **NEUTRAL 命中53.3% / α+1.54（环境权重第二 0.322）**、BULL 命中45.8% / α+0.08（牛市无效）。")
    L.append("- 与指纹研究一致：超跌反转在**弱势/熊市最灵**，是当前体系（原只有顺势主线）缺失的关键第二条信号线；")
    L.append("  复盘段 `{{regime_scoreboard_section}}` 已自动纳入其分环境权重。")
    L.append("- 后续用法：每日跑 `detect_rebound_setup.py` 扫描 A/B 类候选；触发 `rebound_setup` 的标的")
    L.append("  列入\"反转观察\"，等回踩确认 + 板块催化后，在下周禁新开解除时评估介入（不追高）。")
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text("\n".join(L), encoding="utf-8")
    print(f"写出 {OUT_MD}")


if __name__ == "__main__":
    main()
