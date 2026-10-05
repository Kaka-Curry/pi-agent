#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""杨宁「阵营资金流 + 位置纪律」透镜 — audit-only 回测检验

命题来源：抖音/金融界 @主力行为学（杨宁，资质 A0780620100001）日更复盘蒸馏。
  核心命题 A（跷跷板/血包）：市场存量博弈，阵营之间此消彼长 → 阵营相对强度的
                            极端值预示**反向**（反转假说）
  核心命题 B（位置纪律）：跌破 5 天线 = 短期离场信号

本脚本只做检验，不写回主链（不碰 score_v3 / 不碰任何权重文件）。
输出：output/yangning_lens_stats.json

用法：python3 yangning_camp_rs.py
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

ROOT = Path(__file__).resolve().parent
IDX = ROOT / "data" / "index_lens"
OUT = ROOT / "output" / "yangning_lens_stats.json"

# 阵营代理（杨宁原话：权重科技=易中天+创业板；小盘=中证1000/2000；老登=白酒煤炭电力）
CAMP = {
    "tech": ("sz399006", "创业板指"),       # 权重科技 / A 阵营
    "small": ("sh000852", "中证1000"),      # 小盘 / B 阵营（中证2000 数据不可得，用 1000 代理）
    "old": ("sh000922", "中证红利"),        # 老登 / C 阵营
    "bench": ("sh000300", "沪深300"),
}
WINDOWS = [5, 10, 20]
FORWARD = [1, 3, 5]


def load(code: str) -> pd.Series:
    df = pd.read_csv(IDX / f"{code}.csv")
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").set_index("date")
    return df["close"].astype(float)


def spearman_ic(f: pd.Series, y: pd.Series) -> dict:
    d = pd.concat([f, y], axis=1).dropna()
    if len(d) < 30:
        return {"n": len(d), "ic": None, "t": None, "p": None}
    ic, p = stats.spearmanr(d.iloc[:, 0], d.iloc[:, 1])
    n = len(d)
    t = ic * math.sqrt((n - 2) / max(1e-12, 1 - ic**2)) if abs(ic) < 0.999 else float("nan")
    return {"n": n, "ic": round(float(ic), 4), "t": round(float(t), 3), "p": round(float(p), 4)}


def quintile_profile(f: pd.Series, y: pd.Series, q: int = 5) -> list[dict]:
    d = pd.concat([f.rename("f"), y.rename("y")], axis=1).dropna()
    if len(d) < 30:
        return []
    try:
        d["bucket"] = pd.qcut(d["f"], q, labels=False, duplicates="drop")
    except ValueError:
        return []
    rows = []
    for b, g in d.groupby("bucket"):
        rows.append({
            "bucket": int(b) + 1,
            "n": int(len(g)),
            "factor_mean": round(float(g["f"].mean()), 4),
            "fwd_mean": round(float(g["y"].mean()), 4),
            "win_rate": round(float((g["y"] > 0).mean()), 3),
        })
    return rows


def long_short(f: pd.Series, y: pd.Series, reverse: bool) -> dict:
    """按因子符号做多空：reverse=True 表示反转假说（因子高→做空差值）。"""
    d = pd.concat([f.rename("f"), y.rename("y")], axis=1).dropna()
    if len(d) < 30:
        return {}
    sign = -np.sign(d["f"]) if reverse else np.sign(d["f"])
    pnl = sign * d["y"]
    mu = float(pnl.mean())
    sd = float(pnl.std(ddof=1))
    sharpe = mu / sd * math.sqrt(252) if sd > 0 else float("nan")
    return {
        "mean_daily": round(mu, 5),
        "std_daily": round(sd, 5),
        "sharpe_ann": round(float(sharpe), 3),
        "win_rate": round(float((pnl > 0).mean()), 3),
        "cum": round(float(pnl.sum()), 4),
        "n": int(len(pnl)),
    }


def main() -> int:
    px = {k: load(v[0]) for k, v in CAMP.items()}
    df = pd.DataFrame(px).dropna()
    print(f"[data] {len(df)} rows  {df.index[0].date()} ~ {df.index[-1].date()}")

    # ---------- 命题 A：阵营相对强度 → 反转 or 动量 ----------
    ret = {k: df[k].pct_change() for k in CAMP}
    pairs = [
        ("small_vs_tech", "small", "tech", "小盘(中证1000) vs 权重科技(创业板指)"),
        ("old_vs_tech", "old", "tech", "老登(中证红利) vs 权重科技(创业板指)"),
        ("small_vs_old", "small", "old", "小盘 vs 老登"),
    ]
    results_a: dict[str, dict] = {}
    for pname, a, b, desc in pairs:
        results_a[pname] = {"desc": desc, "windows": {}}
        for w in WINDOWS:
            rs = (df[a] / df[a].shift(w) - 1) - (df[b] / df[b].shift(w) - 1)
            block = {"window": w, "forward": {}}
            for k in FORWARD:
                fwd = (df[a] / df[a].shift(-k) - 1) - (df[b] / df[b].shift(-k) - 1)
                block["forward"][f"T+{k}"] = {
                    "ic": spearman_ic(rs, fwd),
                    "quintiles": quintile_profile(rs, fwd),
                    "ls_momentum": long_short(rs, fwd, reverse=False),
                    "ls_reversal": long_short(rs, fwd, reverse=True),
                }
            results_a[pname]["windows"][f"{w}d"] = block

    # ---------- 命题 B：位置纪律（跌破 MA5 / MA20 / MA60）----------
    results_b: dict[str, dict] = {}
    for camp, (code, name) in CAMP.items():
        s = df[camp]
        block = {}
        for ma in (5, 20, 60):
            m = s.rolling(ma).mean()
            above = (s > m).astype(int)
            for k in FORWARD:
                fwd = s.shift(-k) / s - 1
                d = pd.concat([above.rename("a"), fwd.rename("y")], axis=1).dropna()
                if len(d) < 30:
                    continue
                up = d[d["a"] == 1]["y"]
                dn = d[d["a"] == 0]["y"]
                t, p = stats.ttest_ind(up, dn, equal_var=False) if len(up) > 5 and len(dn) > 5 else (float("nan"), float("nan"))
                block[f"ma{ma}_T+{k}"] = {
                    "n_above": int(len(up)), "n_below": int(len(dn)),
                    "mean_above": round(float(up.mean()), 5) if len(up) else None,
                    "mean_below": round(float(dn.mean()), 5) if len(dn) else None,
                    "diff": round(float(up.mean() - dn.mean()), 5) if len(up) and len(dn) else None,
                    "t": round(float(t), 3) if t == t else None,
                    "p": round(float(p), 4) if p == p else None,
                }
        results_b[camp] = {"name": name, "tests": block}

    # ---------- 命题 C：跷跷板（两组指数收益相关性）----------
    rr = pd.DataFrame({f"{k}_ret1": ret[k] for k in CAMP}).dropna()
    corr = {}
    for w in (20, 60):
        sub = rr.rolling(w).corr().dropna()
        last = sub.groupby(level=0).last() if isinstance(sub.index, pd.MultiIndex) else sub
        corr[f"roll{w}_latest"] = {
            f"{a}_{b}": round(float(rr[a + "_ret1"].rolling(w).corr(rr[b + "_ret1"]).iloc[-1]), 3)
            for a, b in [("tech", "small"), ("tech", "old"), ("small", "old")]
        }
        series = rr["tech_ret1"].rolling(w).corr(rr["small_ret1"]).dropna()
        corr[f"tech_small_roll{w}"] = {
            "mean": round(float(series.mean()), 3),
            "min": round(float(series.min()), 3),
            "max": round(float(series.max()), 3),
            "pct_negative": round(float((series < 0).mean()), 3),
        }

    # ---------- 命题 D（数据驱动修正）：真实对立轴 = 成长 vs 红利 ----------
    # 由 C 段发现 tech 与 small 高度同步（rho≈0.85），合并为"成长"一侧
    growth = (df["tech"] / df["tech"].iloc[0] + df["small"] / df["small"].iloc[0]) / 2
    results_d: dict[str, dict] = {}
    for w in WINDOWS:
        rs = (growth / growth.shift(w) - 1) - (df["old"] / df["old"].shift(w) - 1)
        block = {}
        for k in FORWARD:
            fwd = (growth / growth.shift(-k) - 1) - (df["old"] / df["old"].shift(-k) - 1)
            block[f"T+{k}"] = {
                "ic": spearman_ic(rs, fwd),
                "quintiles": quintile_profile(rs, fwd),
                "ls_momentum": long_short(rs, fwd, reverse=False),
                "ls_reversal": long_short(rs, fwd, reverse=True),
            }
        results_d[f"{w}d"] = block

    payload = {
        "audit_only": True,
        "writes_main_chain": False,
        "generated_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": "杨宁@主力行为学 日更复盘蒸馏（2026-08-03~09-11）",
        "sample": {"n": int(len(df)), "start": str(df.index[0].date()), "end": str(df.index[-1].date())},
        "proxies": {k: {"code": v[0], "name": v[1]} for k, v in CAMP.items()},
        "A_camp_rs": results_a,
        "B_position_ma": results_b,
        "C_seesaw_corr": corr,
        "D_growth_vs_dividend": results_d,
        "caveat": "样本仅 1 年(260 交易日)，且落在单一市场段落；结论为透镜级，禁止晋升主链。",
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2))

    # ---------- 控制台摘要 ----------
    print("\n=== A. 阵营相对强度 RS → 未来差值收益（时序 Spearman IC）===")
    print(f"{'pair':<16}{'win':<5}{'fwd':<6}{'IC':>8}{'t':>7}{'p':>8}  {'反转LS夏普':>10}{'动量LS夏普':>10}  判读")
    for pname, blk in results_a.items():
        for wkey, b in blk["windows"].items():
            for fkey, r in b["forward"].items():
                ic = r["ic"]
                rv = r["ls_reversal"].get("sharpe_ann")
                mo = r["ls_momentum"].get("sharpe_ann")
                verdict = "—"
                if ic["t"] is not None:
                    if ic["ic"] < 0 and ic["t"] < -2:
                        verdict = "反转显著 ✓(支持杨宁)"
                    elif ic["ic"] > 0 and ic["t"] > 2:
                        verdict = "动量显著 ✗(反杨宁)"
                    else:
                        verdict = "不显著"
                print(f"{pname:<16}{wkey:<5}{fkey:<6}{ic['ic']:>8}{ic['t']:>7}{ic['p']:>8}  "
                      f"{(f'{rv:.2f}' if rv==rv else '—'):>10}{(f'{mo:.2f}' if mo==mo else '—'):>10}  {verdict}")

    print("\n=== B. 位置纪律：站上 vs 跌破均线的未来收益差（diff>0 支持'站上更好'）===")
    for camp, blk in results_b.items():
        for key, r in blk["tests"].items():
            flag = "✓" if (r["t"] is not None and r["t"] > 2) else ("✗" if (r["t"] is not None and r["t"] < -2) else "—")
            print(f"{blk['name']:<12}{key:<12} diff={str(r['diff']):>9}  t={str(r['t']):>7}  p={str(r['p']):>7}  {flag}")

    print("\n=== C. 跷跷板：tech vs small 滚动相关 ===")
    for k, v in corr.items():
        print(f"  {k}: {v}")

    print("\n=== D. 修正轴：成长(创业板+中证1000) vs 红利 → 未来差值收益 ===")
    print(f"{'win':<6}{'fwd':<6}{'IC':>8}{'t':>7}{'p':>8}  {'反转LS夏普':>10}{'动量LS夏普':>10}  判读")
    for wkey, b in results_d.items():
        for fkey, r in b.items():
            ic = r["ic"]
            rv = r["ls_reversal"].get("sharpe_ann")
            mo = r["ls_momentum"].get("sharpe_ann")
            verdict = "—"
            if ic["t"] is not None:
                if ic["ic"] < 0 and ic["t"] < -2:
                    verdict = "反转显著 ✓"
                elif ic["ic"] > 0 and ic["t"] > 2:
                    verdict = "动量显著"
                else:
                    verdict = "不显著"
            print(f"{wkey:<6}{fkey:<6}{ic['ic']:>8}{ic['t']:>7}{ic['p']:>8}  "
                  f"{(f'{rv:.2f}' if rv==rv else '—'):>10}{(f'{mo:.2f}' if mo==mo else '—'):>10}  {verdict}")
    print(f"\n[saved] {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
