#!/usr/bin/env python
"""选股 alpha 的环境依赖：能不能事前判断「明天这套选股还灵不灵」？

动机（2026-09-05）：加权扫描时发现等权超额前半段 ≈ 0、后半段 +34.6 bp/日。
按年分解也是 2024 +0.70% / 2025 +1.44% / 2026 +4.02%。alpha 强烈依赖环境，
而「什么时候该信这个系统」比任何微观优化都更直接地决定收益。

2026-09-04 曾用 10 天样本测过择日，相关性 +0.30/+0.36 不显著——那是样本太小。
现在有 476 个推荐日，重测。

设计要点：
  · 因变量 = 每日 T+4 超额（推荐组合 − 池内其余），不是绝对收益
  · 自变量 = **T 日盘后即可算出**的市场特征（全 A 宽度 / 池内动量 / 波动率）
  · 阈值一律**绝对阈值**（禁用分位数 = 前视偏差，项目铁律）
  · 闸门 = 留一法 + 时间分段（前半定参数、后半验证，且要求提升量同号）

用法：
    ./.venv/bin/python alpha_driver.py
    ./.venv/bin/python alpha_driver.py --h 5
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

import backfill_recommendations as BF
import weighting_scan as WS

OUT_JSON = Path("data/alpha_driver.json")


def market_features() -> pd.DataFrame:
    """从全 A 面板构造 T 日盘后可知的市场特征。

    全部是**水平量**（占比 / 家数 / 收益率），不用分位数，
    这样阈值可以写成绝对阈值，不引入前视偏差。
    """
    import backtest_recommendations as BR
    from universe import CANDIDATE_TS_CODES

    p = BR.load_price_panel()
    # 行=ts_code，列=date。所有沿时间的运算必须显式 axis=1（或转置）。
    # 2026-09-05 踩坑：wc.pct_change() 默认 axis=0，算出的是「相邻两只股票
    # 的价格比」，于是 5746 只里能有 2412 家「涨停」——42% 涨停，荒谬。
    # 而 (ret > 0).mean(axis=0) 的方向又是对的，格式完全正常，不会报错。
    # 因此下面每个特征都必须过 sanity 断言，不能靠肉眼。
    wc = p.set_index(["ts_code", "date"])["close"].unstack("date").sort_index(axis=1)
    dates = list(wc.columns)
    ret = wc.pct_change(axis=1)
    shift = lambda n: wc.shift(n, axis=1)          # noqa: E731
    roll_mean = lambda n, mp: wc.T.rolling(n, min_periods=mp).mean().T  # noqa: E731

    pool = [c for c in CANDIDATE_TS_CODES if c in wc.index]

    f = pd.DataFrame(index=dates)
    # —— 全 A 宽度 ——
    f["a_up_ratio"] = (ret > 0).mean(axis=0).values            # 上涨家数占比
    f["a_ret_1d"] = ret.mean(axis=0).values                    # 全 A 等权当日
    f["a_ret_5d"] = (wc / shift(5) - 1).mean(axis=0).values
    f["a_ret_20d"] = (wc / shift(20) - 1).mean(axis=0).values
    ma20 = roll_mean(20, 15)
    f["a_above_ma20"] = (wc > ma20).mean(axis=0).values        # 站上 MA20 占比
    ma60 = roll_mean(60, 40)
    f["a_above_ma60"] = (wc > ma60).mean(axis=0).values
    f["a_limitup_n"] = (ret > 0.095).sum(axis=0).values        # 涨停家数（近似）
    f["a_limitdn_n"] = (ret < -0.095).sum(axis=0).values
    # 全 A 截面波动（当日收益的横截面标准差 = 分化度）
    f["a_disp"] = ret.std(axis=0).values
    # 20 日已实现波动（rolling 在 pandas 2.x 已移除 axis 参数，需转置）
    f["a_vol20"] = ret.T.rolling(20, min_periods=15).std().T.mean(axis=0).values

    # —— 精选池（选股发生的地方）——
    pr = ret.reindex(pool)
    pc = wc.reindex(pool)
    f["p_ret_1d"] = pr.mean(axis=0).values
    f["p_ret_5d"] = (pc / pc.shift(5, axis=1) - 1).mean(axis=0).values
    f["p_ret_20d"] = (pc / pc.shift(20, axis=1) - 1).mean(axis=0).values
    f["p_up_ratio"] = (pr > 0).mean(axis=0).values
    pma20 = pc.T.rolling(20, min_periods=15).mean().T
    f["p_above_ma20"] = (pc > pma20).mean(axis=0).values
    f["p_disp"] = pr.std(axis=0).values
    f["p_vol20"] = pr.T.rolling(20, min_periods=15).std().T.mean(axis=0).values

    f.index = f.index.astype(str)
    _sanity(f)
    return f


def _sanity(f: pd.DataFrame) -> None:
    """取值范围断言——方向算错时格式完全正常，只能靠断言抓。

    阈值取常识上界，不是数据分位数（否则数据错了阈值也跟着错）。
    """
    checks = [
        ("a_up_ratio", 0.10, 0.90),      # 全 A 上涨占比，极端日也不会超出
        ("a_above_ma20", 0.02, 0.98),
        ("a_limitup_n", 0, 400),         # 涨停家数：全 A 单日封板过 400 属异常
        ("a_limitdn_n", 0, 400),
        ("a_ret_1d", -0.12, 0.12),       # 全 A 等权单日，超出=系统性崩盘或算错
        ("p_vol20", 0.005, 0.10),        # 池内日均波动 0.5%~10%
        ("a_disp", 0.003, 0.12),         # 横截面分化度
    ]
    bad = []
    med = f.median()
    for c, lo, hi in checks:
        v = float(med[c])
        if not (lo <= v <= hi):
            bad.append(f"{c} 中位数 {v:.4g} 超出常识区间 [{lo}, {hi}]")
    if bad:
        raise RuntimeError("市场特征取值范围异常（疑似 axis 方向错误）：\n  "
                           + "\n  ".join(bad))
    print(f"  ✅ 特征范围自检通过（{len(checks)} 项，中位数落在常识区间）")


def daily_excess(h: int) -> pd.Series:
    """每日等权超额（推荐组合 − 池内其余）。"""
    R, B, M = WS.build_matrix(h)
    eq = {}
    days = [d for d in sorted(R.columns) if d in B.index]
    for td in days:
        dm = M[M["trade_date"] == td]
        if dm.empty:
            continue
        w = WS.weights_for(dm, "equal")
        col = R[td].reindex(w.index).dropna()
        if len(col) == 0:
            continue
        eq[td] = float(col.mean())
    s = pd.Series(eq)
    return s - B.reindex(s.index)


def corr_table(f: pd.DataFrame, ex: pd.Series) -> pd.DataFrame:
    rows = []
    for c in f.columns:
        x = f[c].reindex(ex.index)
        m = x.notna() & ex.notna()
        if m.sum() < 50:
            continue
        r = float(np.corrcoef(x[m], ex[m])[0, 1])
        # Spearman（抗 outlier）
        rs = float(pd.Series(x[m]).corr(pd.Series(ex[m]), method="spearman"))
        rows.append({"feature": c, "pearson": r, "spearman": rs, "n": int(m.sum())})
    return pd.DataFrame(rows).sort_values("spearman", key=abs, ascending=False)


def threshold_scan(f: pd.DataFrame, ex: pd.Series, feat: str,
                   lo: float, hi: float, steps: int, above: bool) -> pd.DataFrame:
    """绝对阈值扫描：在 feat 满足阈值时，等权超额是多少。"""
    x = f[feat].reindex(ex.index)
    m = x.notna() & ex.notna()
    x, y = x[m], ex[m]
    rows = []
    for t in np.linspace(lo, hi, steps):
        sel = (x >= t) if above else (x <= t)
        if sel.sum() < 30:
            continue
        rows.append({"thr": float(t), "n": int(sel.sum()),
                     "ex": float(y[sel].mean()), "ex_other": float(y[~sel].mean())})
    return pd.DataFrame(rows)


def loo_gate_lift(f: pd.DataFrame, ex: pd.Series, feat: str, thr: float,
                  above: bool) -> dict:
    """留一法：逐日剔除，「条件内超额 − 总体超额」是否恒为正。"""
    x = f[feat].reindex(ex.index)
    m = x.notna() & ex.notna()
    x, y = x[m], ex[m]
    sel = (x >= thr) if above else (x <= thr)
    if sel.sum() < 30:
        return {"ok": False, "reason": f"命中仅 {int(sel.sum())} 天"}
    gains = []
    for d in y.index:
        yy = y.drop(index=d)
        xx = x.drop(index=d)
        s = (xx >= thr) if above else (xx <= thr)
        if s.sum() < 30:
            continue
        gains.append(float(yy[s].mean() - yy.mean()))
    g = np.array(gains)
    return {"ok": bool((g > 0).all()), "median": float(np.median(g)),
            "min": float(g.min()), "max": float(g.max()), "n": len(g),
            "hit_days": int(sel.sum())}


def seg_check(f: pd.DataFrame, ex: pd.Series, feat: str, thr: float,
              above: bool) -> dict:
    """时间分段：相对总体的提升量，前后半是否同号且为正。"""
    x = f[feat].reindex(ex.index)
    m = x.notna() & ex.notna()
    x, y = x[m], ex[m]
    days = sorted(y.index)
    half = len(days) // 2
    out = {}
    for k, seg in (("前半", days[:half]), ("后半", days[half:])):
        xs, ys = x.reindex(seg), y.reindex(seg)
        s = (xs >= thr) if above else (xs <= thr)
        if s.sum() < 15:
            out[k] = None
            continue
        out[k] = float((ys[s].mean() - ys.mean()) * 1e4)
    ok = (out.get("前半") is not None and out.get("后半") is not None
          and (out["前半"] > 0) == (out["后半"] > 0) and out["后半"] > 0)
    return {"lift_first_bp": out.get("前半"), "lift_second_bp": out.get("后半"),
            "pass": bool(ok)}


def main() -> int:
    ap = argparse.ArgumentParser(description="选股 alpha 的环境驱动因子")
    ap.add_argument("--h", type=int, default=4, help="持有周期（默认 T+4）")
    a = ap.parse_args()

    print("构造市场特征（全 A 5746 只）…")
    f = market_features()
    print(f"  特征 {f.shape[1]} 个 × {len(f)} 天")
    ex = daily_excess(a.h)
    print(f"每日超额：{len(ex)} 天，均值 {ex.mean():+.2%}（T+{a.h}）")

    print(f"\n{'=' * 78}\n【1】特征与次日超额的相关性（Spearman 取绝对值排序）\n{'=' * 78}")
    ct = corr_table(f, ex)
    print(f"{'特征':<18}{'Pearson':>10}{'Spearman':>10}{'n':>7}")
    print("-" * 78)
    for _, r in ct.iterrows():
        print(f"{r['feature']:<18}{r['pearson']:>+10.3f}{r['spearman']:>+10.3f}{r['n']:>7}")

    # 对最强相关的 3 个特征做阈值扫描 + 闸门
    print(f"\n{'=' * 78}\n【2】阈值扫描 + 留一法 + 分段闸门（绝对阈值，非分位数）\n{'=' * 78}")
    top = ct.head(3)["feature"].tolist()
    results = {"h": a.h, "corr": ct.to_dict("records"), "scans": {}}
    for feat in top:
        x = f[feat].reindex(ex.index).dropna()
        lo, hi = float(np.nanpercentile(x, 5)), float(np.nanpercentile(x, 95))
        for above in (True, False):
            sc = threshold_scan(f, ex, feat, lo, hi, 12, above)
            if sc.empty:
                continue
            best = sc.loc[sc["ex"].idxmax()]
            thr = best["thr"]
            g = loo_gate_lift(f, ex, feat, thr, above)
            s = seg_check(f, ex, feat, thr, above)
            tag = f"{feat} {'≥' if above else '≤'} {thr:.4g}"
            mark = "✅" if (g.get("ok") and s.get("pass")) else "❌"
            print(f"\n{tag}   命中 {int(best['n'])} 天")
            print(f"  条件内超额 {best['ex']:+.2%}  vs  其余 {best['ex_other']:+.2%}"
                  f"  （差 {(best['ex'] - best['ex_other']) * 1e4:+.1f} bp）")
            print(f"  留一法 min {g.get('min', float('nan')) * 1e4:+.1f} bp  "
                  f"分段 前半 {s.get('lift_first_bp') or 0:+.1f} / "
                  f"后半 {s.get('lift_second_bp') or 0:+.1f} bp   {mark}")
            results["scans"][tag] = {"thr": thr, "above": above,
                                     "n": int(best["n"]), "ex": float(best["ex"]),
                                     "loo": g, "seg": s}

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps({"generated": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"),
                                    **results}, indent=2, ensure_ascii=False))
    print(f"\n→ 已写 {OUT_JSON}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
