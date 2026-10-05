"""§168 短周期 alpha 实证：买入后 T+1~T+5 大涨的可预测性

问题（用户原话）：「通过复盘选股系统选择的股票，我买入后 T+1 或者接下来的几天
能有大幅上涨，不就是收益最大化了吗？所以重点是选股和买入时机。」

→ 目标函数明确化：max E[r_{t+1 .. t+n}]，n ∈ {1,2,3,5}

与 §167 的关系（不冲突，不同频率域）：
  §167 测月频（fwd 20 日）截面因子 → 0 个可采纳 alpha
  §168 测短周期（fwd 1~5 日）      → 本脚本要回答的问题
  A 股短周期反转是历史上最强效应之一，与「连板 5 日中位 -4.87%」同源。

方法（关键设计，避免上一轮踩过的坑）：
  1. 无前视：信号只用 t 日收盘可观测数据，收益从 t+1 起算。
  2. **不重叠采样**：每 n 日一期，期与期不重叠 —— 重叠会让 t 值虚高数倍。
  3. **纯多头**：D10（域内信号最强前 10%）等权 vs 同域全体等权基准的净超额。
     A 股融券不可行，多空价差不可实现（§167 教训：价差大半来自空头腿）。
  4. **真实往返成本**：短线换手极高，成本是生死线。
     成本 = 印花税 10bp(卖) + 佣金 5bp(双边) + 滑点(按域)
  5. 极值裁剪（data_hygiene 教训）：日收益 clip 到 [-50%, +100%]。

输出：data/all_a/short_horizon.json + output/recap/short_horizon_<date>.md
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
PANEL = ROOT / "data" / "all_a" / "panel_long.parquet"
OUT_JSON = ROOT / "data" / "all_a" / "short_horizon.json"

# 流动性域：amount 单位为千元。2亿=2e5, 5亿=5e5, 10亿=1e6, 30亿=3e6
DOMAINS = [
    (2e5, "≥2亿", 55),    # 往返成本 bp：印花税10 + 佣金5 + 滑点40
    (5e5, "≥5亿", 45),
    (1e6, "≥10亿", 40),
    (3e6, "≥30亿", 35),
]
HORIZONS = (1, 2, 3, 5)
TOP_PCT = 0.10          # D10
MIN_PEERS = 100         # 域内最少样本
ADOPT_T = 2.0           # 显著性门槛


FACTOR_NAMES = [
    "rev_1d", "rev_3d", "rev_5d", "rev_10d",     # 短周期反转族
    "dd_20d",                                     # 超跌位置
    "vol_shrink", "vol_expand", "turn_low",       # 量能
    "rev5_x_shrink", "rev5_x_expand",             # 超跌 × 量能 交互
    "illiq", "size_small", "bp", "lowvol_20d",    # 结构
    "mom_5d",                                     # 对照：短动量（预期负）
]


def load_wide(cols: list[str]) -> dict[str, pd.DataFrame]:
    """float32 宽表，控制内存（1118×5733 float64 单个 51MB）。"""
    out = {}
    for c in cols:
        df = pd.read_parquet(PANEL, columns=["ts_code", "date", c])
        m = df.pivot(index="date", columns="ts_code", values=c).sort_index()
        out[c] = m.astype("float32")
        del df, m
    return out


def make_factor(name: str, w: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """惰性构建单个因子，用完即弃。约定：值越大 = 预期未来收益越高。"""
    ret = w["ret_1d"]
    lr = w["_lr"]
    amt = w["amount"]

    def cum(n: int) -> pd.DataFrame:
        return np.expm1(lr.rolling(n).sum())

    def zs(df: pd.DataFrame) -> pd.DataFrame:
        return df.sub(df.mean(axis=1), axis=0).div(df.std(axis=1) + 1e-12, axis=0)

    def volratio() -> pd.DataFrame:
        return amt / amt.rolling(20).mean()

    if name == "rev_1d":
        return -ret
    if name == "rev_3d":
        return -cum(3)
    if name == "rev_5d":
        return -cum(5)
    if name == "rev_10d":
        return -cum(10)
    if name == "dd_20d":
        close = w["close"]
        return -(close / close.rolling(20).max() - 1)
    if name == "vol_shrink":
        return -volratio()
    if name == "vol_expand":
        return volratio()
    if name == "turn_low":
        turn = w["turnover_rate"]
        return -(turn / turn.rolling(20).mean())
    if name == "rev5_x_shrink":
        return zs(-cum(5)) + zs(-volratio())
    if name == "rev5_x_expand":
        return zs(-cum(5)) + zs(volratio())
    if name == "illiq":
        return -np.log(amt.clip(lower=1))
    if name == "size_small":
        return -np.log(w["total_mv"].clip(lower=1))
    if name == "bp":
        pb = w["pb"]
        return 1.0 / pb.where(pb > 0)
    if name == "lowvol_20d":
        return -ret.rolling(20).std()
    if name == "mom_5d":
        return cum(5)
    raise KeyError(name)


def prep_fwd(lr: pd.DataFrame, n: int) -> np.ndarray:
    """t 行 = 持有 t+1..t+n 的累计收益（无前视）。全因子/全域共用，只算一次。"""
    s = lr.rolling(n).sum().shift(-n)
    return np.expm1(s).to_numpy(dtype="float32")


def run_test(fac_np: np.ndarray, fwd_np: np.ndarray, amt_np: np.ndarray,
             n: int, floor: float, cost_bp: float) -> dict | None:
    """不重叠 n 日调仓，D10 纯多头 vs 同域等权基准的净超额（numpy 快路径）。"""
    starts = np.arange(20, fac_np.shape[0] - n, n)   # 前20日给 rolling 预热
    ex, n_hold = [], []
    for i in starts:
        sig, liq, rr = fac_np[i], amt_np[i], fwd_np[i]
        ok = (liq >= floor) & np.isfinite(sig) & np.isfinite(rr)
        idx = np.flatnonzero(ok)
        if idx.size < MIN_PEERS:
            continue
        k = max(int(idx.size * TOP_PCT), 10)
        s = sig[idx]
        top = idx[np.argpartition(-s, k - 1)[:k]]
        ex.append(float(rr[top].mean() - rr[idx].mean() - cost_bp / 1e4))
        n_hold.append(k)
    if len(ex) < 30:
        return None
    a = np.asarray(ex, dtype=float)
    m, sd = a.mean(), a.std(ddof=1)
    t = m / (sd / np.sqrt(len(a))) if sd > 0 else 0.0
    ann = m * (252.0 / n)
    return {"per_period": round(float(m) * 100, 4), "t": round(float(t), 2),
            "annual_pct": round(float(ann) * 100, 2), "periods": len(a),
            "win_rate": round(float((a > 0).mean()) * 100, 1),
            "n_stocks": int(np.median(n_hold))}


def main() -> None:
    print("=" * 78)
    print("§168 短周期 alpha：买入后 T+1~T+5 的可预测性")
    print("=" * 78)
    w = load_wide(["close", "ret_1d", "amount", "turnover_rate", "total_mv", "pb"])
    w["ret_1d"] = w["ret_1d"].clip(-0.5, 1.0)      # 极值裁剪（data_hygiene 教训）
    ret = w["ret_1d"]
    # 数据体检（§三.5 硬规则）
    print(f"[体检] 宇宙 {ret.shape[1]} 只 | 交易日 {ret.shape[0]} | "
          f"{ret.index[0]} -> {ret.index[-1]}")
    if not (5500 <= ret.shape[1] <= 5800):
        raise SystemExit(f"宇宙股票数 {ret.shape[1]} 异常（应 5500~5800），停跑")

    w["_lr"] = np.log1p(ret)
    lr = w["_lr"]
    amt_np = w["amount"].to_numpy(dtype="float32")
    fwd = {n: prep_fwd(lr, n) for n in HORIZONS}    # 预计算：全因子/全域共用
    print(f"[因子] {len(FACTOR_NAMES)} 个 | 持有期 {HORIZONS} | 域 {[d[1] for d in DOMAINS]}")
    print(f"[成本] 往返 bp（含印花税10+佣金5+滑点）: "
          f"{ {d[1]: d[2] for d in DOMAINS} }\n")

    results: dict = {}
    for name in FACTOR_NAMES:                       # 外层因子：用完即弃，控内存
        fac_np = make_factor(name, w).to_numpy(dtype="float32")
        for floor, dlabel, cost in DOMAINS:
            row = {}
            for n in HORIZONS:
                row[f"h{n}"] = run_test(fac_np, fwd[n], amt_np, n, floor, cost)
            results.setdefault(dlabel, {})[name] = row
        del fac_np
        print(f"  ✓ {name}", flush=True)

    for floor, dlabel, cost in DOMAINS:             # 按域打印表格
        print(f"\n{'─' * 78}\n【{dlabel} 域】往返成本 {cost}bp（* = |t|≥2 显著）")
        print(f"{'因子':16s}" + "".join(f"{'T+1~'+str(n)+'日':>17s}" for n in HORIZONS))
        for name in FACTOR_NAMES:
            cells = []
            for n in HORIZONS:
                r = results[dlabel][name][f"h{n}"]
                if r is None:
                    cells.append(f"{'-':>17s}")
                else:
                    star = "*" if abs(r["t"]) >= ADOPT_T else " "
                    cells.append(f"{r['annual_pct']:+9.1f}%(t{r['t']:+.1f}){star}")
            print(f"{name:16s}" + "".join(cells))

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps({
        "as_of": str(ret.index[-1]),
        "universe": int(ret.shape[1]),
        "method": ("非重叠 n 日调仓；D10 纯多头 vs 同域等权基准；扣往返真实成本；"
                   "信号 t 日收盘可得，收益 t+1 起算"),
        "cost_bps_roundtrip": {d[1]: d[2] for d in DOMAINS},
        "results": results,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n✅ 已写入 {OUT_JSON}")

    # 汇总：找出所有显著正的组合
    print(f"\n{'=' * 78}\n【显著正 alpha 清单】(|t|≥2 且年化>0)\n{'=' * 78}")
    hits = []
    for dlabel, fdict in results.items():
        for fname, hs in fdict.items():
            for hk, r in hs.items():
                if r and r["t"] >= ADOPT_T and r["annual_pct"] > 0:
                    hits.append((r["annual_pct"], dlabel, fname, hk, r))
    if not hits:
        print("无 —— 短周期同样无显著正 alpha（扣成本后）")
    for ann, dlabel, fname, hk, r in sorted(hits, reverse=True):
        print(f"{ann:+8.1f}%/年  {dlabel:>6s}  {fname:16s} {hk:4s} "
              f"t={r['t']:+.2f} 胜率{r['win_rate']}% 期数{r['periods']} "
              f"每期{r['per_period']:+.3f}%")


if __name__ == "__main__":
    main()
