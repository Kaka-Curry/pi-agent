# -*- coding: utf-8 -*-
"""风控停手（DEFCON）闸门有效性审计 —— 逐规则拆解 + 阈值收紧扫描。

背景（2026-09-05）：
    500 天重放显示风控停手检验很难看——停手日池内 +0.41% vs 正常日 +0.36%，
    只「避开」-0.04%，接近踏空。但「停手无效」不等于「该取消风控」：
    很可能是某几条规则在误触发，把好日子也拦掉了。

本脚本回答三个问题：
    1. 每条规则（MASS_DUMP / BREADTH_COLLAPSE / LIMITDOWN_WAVE / POOL_5D_CRASH）
       触发后，池内后续到底跌不跌？谁是噪音源？
    2. 阈值收紧到多少，能把「避开跌幅」做到显著为正？
    3. 收紧后的方案过不过留一法闸门？

口径（与选股 alpha 回测一致）：
    T 日盘后检测危机 → T+1 开盘 → T+h 收盘。停手 = 这一段不持仓。
    判据 = 停手日的池内等权前向收益 vs 未停手日。若停手日池内反而涨 → 踏空。

用法：
    python defcon_audit.py              # 全量审计
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

import backtest_recommendations as BR
import market_crisis_alert as MCA
from universe import CANDIDATE_TS_CODES

OUT_JSON = Path("data/defcon_audit.json")
HORIZONS = (1, 3, 4, 5, 10)

# 现行配置（market_crisis_alert.py）：阈值 + 规则开关。
# POOL_5D_CRASH_ENABLED 于 2026-09-05 置 False（该规则触发后池内反而涨 +2.81%），
# 审计脚本必须跟着它走，否则扫出来的「现行」是已废弃的配置。
CUR = {
    "MASS_DUMP_MIN": MCA.MASS_DUMP_MIN,
    "BREADTH_UP_MAX": MCA.BREADTH_UP_MAX,
    "LIMITDOWN_MIN": MCA.LIMITDOWN_MIN,
    "POOL_5D_CRASH": MCA.POOL_5D_CRASH,
    "EXTREME_MEAN_DAY": MCA.EXTREME_MEAN_DAY,
    "EXTREME_LIMITDOWN": MCA.EXTREME_LIMITDOWN,
    "POOL_5D_CRASH_ENABLED": bool(getattr(MCA, "POOL_5D_CRASH_ENABLED", True)),
}


def _pool_ret_1d(day: pd.DataFrame) -> pd.Series:
    """当日收益（DataFrame 已含 ret_1d 列）。"""
    return day["ret_1d"]


def build_daily_flags() -> pd.DataFrame:
    """逐日重算 4 条规则的原始统计量（不套阈值，阈值在下面单独扫）。

    返回 DataFrame，index=trade_date(str)，列为规则所需的原始量。
    """
    p = BR.load_price_panel()
    p = p[p["ts_code"].isin(CANDIDATE_TS_CODES)].copy()
    # 全 A 面板的日期列名是 date（不是 trade_date）——先统一，避免下游 KeyError
    if "trade_date" not in p.columns:
        p = p.rename(columns={"date": "trade_date"})
    p = p.sort_values(["ts_code", "trade_date"])
    p["ret_1d"] = p.groupby("ts_code")["close"].pct_change()
    p["ret_5d"] = p.groupby("ts_code")["close"].pct_change(5)

    rows = []
    for d, g in p.groupby("trade_date"):
        r = g["ret_1d"].dropna()
        r5 = g["ret_5d"].dropna()
        if len(r) < 50:
            continue
        rows.append({
            "trade_date": pd.Timestamp(d).strftime("%Y%m%d"),
            "n": len(r),
            "n_le_neg8": int((r <= -0.08).sum()),          # MASS_DUMP 原料
            "n_near_limit_down": int((r <= -0.095).sum()),  # LIMITDOWN_WAVE 原料
            "up_ratio": float((r > 0).mean()),              # BREADTH_COLLAPSE 原料
            "mean_ret_1d": float(r.mean()),
            "pool_ret_5d": float(r5.mean()) if len(r5) else np.nan,
        })
    f = pd.DataFrame(rows).set_index("trade_date").sort_index()

    # 前向收益：T+1 开盘 → T+h 收盘（池内等权）
    # 行=股票、列=日期，shift(-h) 沿列轴平移 = 沿时间轴前移。
    o = p.set_index(["ts_code", "trade_date"])["open"].unstack("trade_date")
    c = p.set_index(["ts_code", "trade_date"])["close"].unstack("trade_date")
    o, c = o.sort_index(axis=1), c.sort_index(axis=1)
    # 行=股票、列=日期。shift 默认 axis=0（行=股票方向），
    # 沿时间轴移动必须显式 axis=1（2026-09-05 铁律 17，此处第 3 次踩）。
    for h in HORIZONS:
        fwd = c.shift(-h, axis=1) / o.shift(-1, axis=1) - 1
        f[f"fwd{h}"] = fwd.mean(axis=0).reindex(f.index).values
    _sanity(f)
    return f


def _sanity(f: pd.DataFrame) -> None:
    """取值范围断言（2026-09-05 铁律 17：沿时间轴运算必须显式 axis，写完必须加断言）。

    `pct_change()` / `shift()` 默认 axis=0，而行是股票 —— 一旦方向错，
    算出来的是「相邻两只股票的价格比」，格式完全正常、不报错，
    但结论会彻底反转。用常识上界把它挡住。
    """
    for h in HORIZONS:
        s = f[f"fwd{h}"].dropna()
        if s.empty:
            raise RuntimeError(f"[defcon_audit] fwd{h} 全为空 —— 前向收益矩阵构造失败")
        if s.abs().median() > 0.20:
            raise RuntimeError(
                f"[defcon_audit] fwd{h} 中位数 {s.median():.2%} 超出常识区间 "
                f"（|median| > 20%）—— 极可能是沿时间轴的运算方向错了")
    if not (0.0 <= f["up_ratio"].median() <= 1.0):
        raise RuntimeError(f"[defcon_audit] up_ratio 中位数 {f['up_ratio'].median():.2f} 越界")


def apply_rules(f: pd.DataFrame, thr: dict) -> pd.DataFrame:
    """按给定阈值套规则，返回逐日的 flags 集合与 DEFCON 等级。"""
    out = []
    for d, r in f.iterrows():
        flags = []
        if r["n_le_neg8"] >= thr["MASS_DUMP_MIN"]:
            flags.append("MASS_DUMP")
        if r["up_ratio"] < thr["BREADTH_UP_MAX"]:
            flags.append("BREADTH_COLLAPSE")
        if r["n_near_limit_down"] >= thr["LIMITDOWN_MIN"]:
            flags.append("LIMITDOWN_WAVE")
        if thr.get("POOL_5D_CRASH_ENABLED", True) and pd.notna(r["pool_ret_5d"]) \
                and r["pool_ret_5d"] < thr["POOL_5D_CRASH"]:
            flags.append("POOL_5D_CRASH")
        n_ld = r["n_near_limit_down"]
        mr = r["mean_ret_1d"]
        extreme = (
            ("MASS_DUMP" in flags and "BREADTH_COLLAPSE" in flags)
            or n_ld >= thr["EXTREME_LIMITDOWN"]
            or (pd.notna(mr) and mr <= thr["EXTREME_MEAN_DAY"])
        )
        if not flags:
            level = "OK"
        elif extreme:
            level = "DEFCON1"
        elif len(flags) >= 2:
            level = "DEFCON2"
        else:
            level = "DEFCON3"
        out.append({"trade_date": d, "flags": tuple(flags), "level": level})
    return pd.DataFrame(out).set_index("trade_date")


def loo_min(series: pd.Series, base: float) -> float:
    """留一法：相对 base 的提升，去掉任意一天后的最小值。"""
    return min((series.drop(index=d).mean() - base) for d in series.index)


def main() -> int:
    print("=" * 92)
    print("【DEFCON 闸门有效性审计】193 只候选池，逐规则拆解停手是否真的避开了下跌")
    print("=" * 92)
    f = build_daily_flags()
    print(f"覆盖 {len(f)} 个交易日（{f.index[0]} ~ {f.index[-1]}）\n")

    flags_df = apply_rules(f, CUR)
    f = f.join(flags_df)

    # ---------- 1. 现行规则下各 DEFCON 等级的停手效果 ----------
    print("=" * 92)
    print("【1】现行阈值：各 DEFCON 等级触发后，池内 T+1开盘→T+h收盘 的等权收益")
    print("=" * 92)
    print(f"{'等级':<10}{'天数':>6}" + "".join([f"{'T+'+str(h):>10}" for h in HORIZONS]) + f"{'占比':>8}")
    print("-" * 92)
    for lv in ("OK", "DEFCON3", "DEFCON2", "DEFCON1"):
        s = f[f["level"] == lv]
        if s.empty:
            continue
        cells = "".join([f"{s['fwd'+str(h)].mean():>+10.2%}" for h in HORIZONS])
        print(f"{lv:<10}{len(s):>6}{cells}{len(s)/len(f):>8.1%}")
    print("-" * 92)
    ok_mean = {h: f[f["level"] == "OK"][f"fwd{h}"].mean() for h in HORIZONS}
    print(f"{'停手 vs 正常':<10}{len(f[f['level']!='OK']):>6}"
          + "".join([f"{f[f['level']!='OK']['fwd'+str(h)].mean() - ok_mean[h]:>+10.2%}"
                     for h in HORIZONS]))
    print("\n  判据：负数 = 停手日池内跌得更多 = 停手有效；正数 = 踏空。")

    # ---------- 2. 逐规则拆解：谁是噪音源 ----------
    print("\n" + "=" * 92)
    print("【2】逐规则拆解：单看每条规则触发后的池内收益（规则可叠加，此处为边际视角）")
    print("=" * 92)
    rules = ["MASS_DUMP", "BREADTH_COLLAPSE", "LIMITDOWN_WAVE", "POOL_5D_CRASH"]
    print(f"{'规则':<20}{'触发天':>7}" + "".join([f"{'T+'+str(h):>10}" for h in HORIZONS])
          + f"{'vs未触发T+4':>14}{'留一min':>10}{'判定':>7}")
    print("-" * 92)
    rule_res = {}
    for r in rules:
        m = f["flags"].apply(lambda t: r in t)
        s, o = f[m], f[~m]
        if len(s) < 5:
            print(f"{r:<20}{len(s):>7}   (样本不足)")
            continue
        diff4 = s["fwd4"].mean() - o["fwd4"].mean()
        lm = loo_min(s["fwd4"], o["fwd4"].mean())
        verdict = "✅有效" if diff4 < 0 and lm < 0 else ("❌无效" if diff4 > 0 else "🟡不定")
        print(f"{r:<20}{len(s):>7}" + "".join([f"{s['fwd'+str(h)].mean():>+10.2%}" for h in HORIZONS])
              + f"{diff4:>+14.2%}{lm*1e4:>+10.1f}{verdict:>7}")
        rule_res[r] = {"n": int(len(s)), "diff4": float(diff4), "loo_min_bp": float(lm * 1e4),
                       "fwd": {f"T+{h}": float(s[f"fwd{h}"].mean()) for h in HORIZONS}}
    print("-" * 92)
    print(f"{'未触发任何规则':<20}{len(f[f['flags'].apply(len)==0]):>7}"
          + "".join([f"{f[f['flags'].apply(len)==0]['fwd'+str(h)].mean():>+10.2%}" for h in HORIZONS]))

    # ---------- 3. 阈值收紧扫描 ----------
    print("\n" + "=" * 92)
    print("【3】阈值收紧扫描：更严的阈值 → 停手更少，但每次停手是否更准？")
    print("=" * 92)
    print(f"{'方案':<34}{'停手天':>7}{'占比':>7}{'T+4避开':>10}{'留一min':>10}{'年化机会成本':>14}")
    print("-" * 92)
    schemes = [("现行阈值", CUR)]
    for m in (30, 40, 50, 60, 80):
        schemes.append((f"MASS_DUMP_MIN={m}", {**CUR, "MASS_DUMP_MIN": m}))
    for m in (25, 35, 45, 60):
        schemes.append((f"LIMITDOWN_MIN={m}", {**CUR, "LIMITDOWN_MIN": m}))
    for m in (0.10, 0.08, 0.05):
        schemes.append((f"BREADTH_UP_MAX={m:.2f}", {**CUR, "BREADTH_UP_MAX": m}))
    schemes.append(("组合: MD=50 & LD=45", {**CUR, "MASS_DUMP_MIN": 50, "LIMITDOWN_MIN": 45}))
    schemes.append(("组合: MD=60 & LD=50", {**CUR, "MASS_DUMP_MIN": 60, "LIMITDOWN_MIN": 50}))

    base4 = f["fwd4"].mean()
    scan = {}
    for label, thr in schemes:
        fl = apply_rules(f, thr)
        stop = fl["level"] != "OK"
        n = int(stop.sum())
        if n < 5:
            print(f"{label:<34}{n:>7}{n/len(f):>7.1%}   (停手样本不足 5 天)")
            scan[label] = {"n_stop": n, "insufficient": True}
            continue
        avoid = f.loc[stop[stop].index, "fwd4"].mean() - f.loc[~stop, "fwd4"].mean()
        lm = loo_min(f.loc[stop[stop].index, "fwd4"], f.loc[~stop, "fwd4"].mean())
        # 年化机会成本 = 停手天数占比 × 池内年化涨幅（踏空的代价）
        opp = n / len(f) * base4 * (244 / 4)
        print(f"{label:<34}{n:>7}{n/len(f):>7.1%}{avoid:>+10.2%}{lm*1e4:>+10.1f}{opp:>+14.1%}")
        scan[label] = {"n_stop": n, "share": float(n / len(f)), "avoid_t4": float(avoid),
                       "loo_min_bp": float(lm * 1e4), "opportunity_cost_ann": float(opp),
                       "thresholds": {k: float(v) for k, v in thr.items()}}

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps({
        "generated": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"),
        "pool_n": len(CANDIDATE_TS_CODES),
        "n_days": int(len(f)),
        "current_thresholds": {k: float(v) for k, v in CUR.items()},
        "by_level": {lv: {"n": int((f["level"] == lv).sum()),
                          **{f"T+{h}": float(f[f["level"] == lv][f"fwd{h}"].mean())
                             for h in HORIZONS if (f["level"] == lv).any()}}
                     for lv in ("OK", "DEFCON3", "DEFCON2", "DEFCON1")},
        "by_rule": rule_res,
        "threshold_scan": scan,
    }, indent=2, ensure_ascii=False))
    print(f"\n→ 已写 {OUT_JSON}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
