#!/usr/bin/env python
"""组合加权扫描：等权是否浪费了 score_v3 的信息？

零成本实验——不需要重放，直接用 rec_backfill_picks.csv 里的 score_v3 /
rank_today_v3 重算组合收益。

口径与其他扫描器严格一致：
  · 买 = T+1 开盘（Top10 盘后出，T 日收盘买不到）
  · 卖 = T+h 收盘
  · 基准 = 池内其余等权（隔离赛道 beta，只量选股 alpha）
  · 闸门 = 留一法（去掉任意一天，提升必须仍为正）

用法：
    ./.venv/bin/python weighting_scan.py            # 全周期
    ./.venv/bin/python weighting_scan.py --h 4      # 单周期
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

import backfill_recommendations as BF

OUT_JSON = Path("data/weighting_scan.json")
PICKS = Path("data/rec_backfill_picks.csv")
HORIZONS = (1, 3, 4, 5, 10)


def build_matrix(h: int):
    """返回 (R, B, meta)：R=推荐票前向收益宽表(index=ts_code, col=trade_date)
    B=每日基准 Series，meta=每日推荐票分数表。"""
    picks = pd.read_csv(PICKS, dtype={"trade_date": str})
    wo, wc, dates = BF._price_wide()
    pos = {d: i for i, d in enumerate(dates)}
    from universe import CANDIDATE_TS_CODES
    pool = [c for c in CANDIDATE_TS_CODES if c in wc.index]

    recs, benches, metas = [], [], []
    for td, g in picks.groupby("trade_date"):
        if td not in pos:
            continue
        i = pos[td]
        if i + h >= len(dates):
            continue
        codes = [c for c in g["ts_code"] if c in wc.index]
        if not codes:
            continue
        o = wo[dates[i + 1]].reindex(codes)
        c = wc[dates[i + h]].reindex(codes)
        r = (c / o - 1).replace([np.inf, -np.inf], np.nan)
        for code, v in r.items():
            recs.append({"trade_date": td, "ts_code": code, "r": v})
        # 基准：池内其余
        others = [x for x in pool if x not in set(codes)]
        if others:
            ob = wc[dates[i + h]].reindex(others) / wo[dates[i + 1]].reindex(others) - 1
            ob = ob.replace([np.inf, -np.inf], np.nan).dropna()
            if len(ob):
                benches.append({"trade_date": td, "bench": float(ob.mean())})
        sub = g.set_index("ts_code").reindex(codes)
        m = pd.DataFrame({
            "trade_date": td, "ts_code": codes,
            "score_v3": sub["score_v3"].values,
            "rank_today_v3": sub["rank_today_v3"].values,
        })
        metas.append(m)

    rec = pd.DataFrame(recs).dropna(subset=["r"])
    R = rec.pivot(index="ts_code", columns="trade_date", values="r")
    B = pd.DataFrame(benches).set_index("trade_date")["bench"]
    M = pd.concat(metas, ignore_index=True)
    return R, B, M


def weights_for(day_meta: pd.DataFrame, scheme: str) -> pd.Series:
    """给定某天的推荐票元数据，返回归一化权重（index=ts_code）。"""
    s = day_meta.set_index("ts_code")
    n = len(s)
    if n == 0:
        return pd.Series(dtype=float)

    if scheme == "equal":
        w = pd.Series(1.0, index=s.index)

    elif scheme.startswith("rank_lin"):
        # rank 1 权重最高，线性递减到最后一个（不为 0）
        rk = s["rank_today_v3"].rank(method="first")
        w = (n - rk + 1).astype(float)

    elif scheme.startswith("rank_sqrt"):
        rk = s["rank_today_v3"].rank(method="first")
        w = np.sqrt((n - rk + 1).astype(float))

    elif scheme.startswith("score_softmax"):
        # scheme 形如 score_softmax_1.0，数字 = 温度系数 × score 标准差
        k = float(scheme.split("_")[-1])
        x = s["score_v3"].astype(float)
        sd = x.std()
        if not np.isfinite(sd) or sd <= 0:
            return pd.Series(1.0, index=s.index)
        w = np.exp((x - x.mean()) / (k * sd))

    elif scheme.startswith("score_zpos"):
        # 只给高于均值的票加权，低于均值等权（不做空、不剔除）
        x = s["score_v3"].astype(float)
        z = (x - x.mean()) / (x.std() if x.std() > 0 else 1.0)
        w = np.maximum(z, 0) + 0.5

    elif scheme.startswith("drop_tail"):
        # 剔除排名最后的 m 名；scheme 形如 drop_tail_3
        m = int(scheme.split("_")[-1])
        rk = s["rank_today_v3"].rank(method="first")
        w = (rk <= n - m).astype(float)
    else:
        raise ValueError(f"未知加权方案: {scheme}")

    tot = w.sum()
    if not np.isfinite(tot) or tot <= 0:
        return pd.Series(1.0 / n, index=s.index)
    return w / tot


def loo_gate(excess: pd.Series, base_val: float) -> dict:
    """留一法：逐日剔除，看组合超额是否仍高于基准方案的超额。"""
    vals = excess.dropna()
    if len(vals) < 5:
        return {"n": len(vals), "ok": False, "reason": "样本不足"}
    gains = []
    for d in vals.index:
        g = vals.drop(index=d).mean() - base_val
        gains.append(float(g))
    g = np.array(gains)
    n_pos = int((g > 0).sum())
    return {
        "n": len(vals),
        "median": float(np.median(g)),
        "min": float(g.min()),
        "max": float(g.max()),
        "n_pos": n_pos,
        "all_pos": bool(n_pos == len(g)),
    }


def run(h: int, schemes: list[str]) -> dict:
    R, B, M = build_matrix(h)
    days = [d for d in sorted(R.columns) if d in B.index]
    out = {}

    print(f"\n{'=' * 74}\n持有周期 T+{h}   推荐日 {len(days)} 天\n{'=' * 74}")

    series: dict[str, pd.Series] = {}
    for sc in schemes:
        vals = {}
        for td in days:
            dm = M[M["trade_date"] == td]
            if dm.empty:
                continue
            w = weights_for(dm, sc)
            col = R[td].reindex(w.index).dropna()
            w = w.reindex(col.index)
            if w.sum() <= 0 or len(col) == 0:
                continue
            vals[td] = float((col * w / w.sum()).sum())
        s = pd.Series(vals)
        series[sc] = s - B.reindex(s.index)

    base_ex = series["equal"].mean()
    print(f"\n{'方案':<22}{'超额':>10}{'日均bp':>9}{'日胜率':>9}{'t(配对eq)':>11}{'留一法min':>11}{'闸':>5}")
    print("-" * 78)
    for sc in schemes:
        s = series[sc]
        ex = s.mean()
        win = float((s > 0).mean())
        d = (s - series["equal"]).dropna()
        t = float(d.mean() / (d.std(ddof=1) / np.sqrt(len(d)))) if len(d) > 2 and d.std(ddof=1) > 0 else float("nan")
        if sc == "equal":
            gate = {"min": float("nan"), "all_pos": True, "median": float("nan")}
            mark = "—"
        else:
            gate = loo_gate(s, base_ex)
            mark = "✅" if gate.get("all_pos") else "❌"
        print(f"{sc:<22}{ex:>+9.2%}{ex / h * 1e4:>9.1f}{win:>9.1%}"
              f"{t:>11.2f}{gate['min'] * 1e4:>11.1f}{mark:>5}")
        out[sc] = {"excess": float(ex), "per_day_bp": float(ex / h * 1e4),
                   "day_win": win, "t_vs_equal": t,
                   "loo_min_bp": float(gate["min"] * 1e4) if np.isfinite(gate["min"]) else None,
                   "loo_pass": bool(gate.get("all_pos"))}
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="组合加权扫描")
    ap.add_argument("--h", type=int, default=0, help="只跑指定周期（默认全跑）")
    a = ap.parse_args()

    schemes = [
        "equal",
        "rank_lin",
        "rank_sqrt",
        "score_softmax_2.0",
        "score_softmax_1.0",
        "score_softmax_0.5",
        "score_zpos",
        "drop_tail_2",
        "drop_tail_3",
    ]
    hs = (a.h,) if a.h else HORIZONS
    res = {f"T+{h}": run(h, schemes) for h in hs}

    print(f"\n{'=' * 74}")
    print("判读：留一法 min > 0 才算过闸。等权是基准，不参与闸门。")
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps({
        "generated": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"),
        "source": str(PICKS),
        "results": res,
    }, indent=2, ensure_ascii=False))
    print(f"\n→ 已写 {OUT_JSON}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


def oos_check(h: int, schemes: list[str]) -> dict:
    """时间分段样本外检验：前半段选最优参数，后半段看它还灵不灵。

    判定必须用**相对等权的提升量**，不能用绝对水平。2026-09-05 踩过：
    只看后半段绝对收益，8 个方案全部「✅后半仍优」——因为后半段整体
    alpha 就是大（2026 年 T+5 超额 +4.02% vs 2024 仅 +0.70%），任何向
    高分组倾斜的权重都会把已有 alpha 放大。**那是环境放大器，不是独立
    alpha**。换成提升量后，全部方案前半为负、后半为正，符号相反 = 出局。
    """
    R, B, M = build_matrix(h)
    days_all = [d for d in sorted(R.columns) if d in B.index]
    half = len(days_all) // 2
    segs = {"前半": days_all[:half], "后半": days_all[half:]}

    ex = {}
    for sc in schemes:
        vals = {}
        for td in days_all:
            dm = M[M["trade_date"] == td]
            if dm.empty:
                continue
            w = weights_for(dm, sc)
            col = R[td].reindex(w.index).dropna()
            w = w.reindex(col.index)
            if w.sum() <= 0 or len(col) == 0:
                continue
            vals[td] = float((col * w / w.sum()).sum())
        ex[sc] = pd.Series(vals) - B.reindex(list(vals))

    print(f"\n{'=' * 74}\nT+{h} 分段样本外检验（前半选参数 → 后半验证）\n{'=' * 74}")
    print(f"{'方案':<22}{'前半提升':>10}{'后半提升':>10}{'同号?':>8}{'闸':>6}")
    print("-" * 74)
    res = {}
    for sc in schemes[1:]:
        lift = {k: float((ex[sc].reindex(v).mean() - ex["equal"].reindex(v).mean()) / h * 1e4)
                for k, v in segs.items()}
        same = (lift["前半"] > 0) == (lift["后半"] > 0)
        ok = same and lift["后半"] > 0
        print(f"{sc:<22}{lift['前半']:>+10.1f}{lift['后半']:>+10.1f}"
              f"{'是' if same else '否':>8}{'✅' if ok else '❌':>6}")
        res[sc] = {"lift_first_bp": lift["前半"], "lift_second_bp": lift["后半"],
                   "same_sign": same, "pass": ok}
    eq = {k: float(ex["equal"].reindex(v).mean() / h * 1e4) for k, v in segs.items()}
    print(f"\n  等权自身：前半 {eq['前半']:+.1f} bp/日 → 后半 {eq['后半']:+.1f} bp/日"
          f"（环境差异 {eq['后半'] - eq['前半']:+.1f}）")
    print("  ⚠️ 提升量与后半段 alpha 水平成正比放缩 = 环境放大器指纹，非独立 alpha")
    res["_equal_bp"] = eq
    return res
