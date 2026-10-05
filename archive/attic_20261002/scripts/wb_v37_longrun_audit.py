# -*- coding: utf-8 -*-
"""v3.7 vs v3.1 长期样本复审计（WorkBuddy 只读审计 · 2026-09-14）

背景：`audit_v37_weights.py`（2026-09-06）的样本受 `analyze_v3_components.N_DAYS = 120`
限制，只有 2025-12-11 → 2026-06-12 共 115 个可用交易日，且窗口偏牛。该结论已挂在
P0「v3.7 是否回滚」上，判据 (|t| < 2) 却不显著 —— 属于**判定力不足**，不是"没差别"。

本脚本做同一件事的两点加强（**不修改任何主链代码、不修改 Cursor 的文件**）：
  1. 把子分面板窗口从 120 日放大到**可用全样本**（2022-01 → 至今），n 放大近 10×；
  2. 按自然年做**分期配对检验**，看 v3.7 的落差是否 regime 特异。

复用 `feedback/analyze_v3_components.py` 的载入逻辑与 `audit_v37_weights.py` 的四类判据
（monkeypatch 其 SRC/OUT_* 后调用 main()），输出：
  output/v3_component_analysis_long.csv
  output/wb_audit_v37_weights_long.md / .json
  output/wb_v37_longrun_byyear.md

用法：
    ./.venv/bin/python wb_v37_longrun_audit.py [--days N]

⚠️ 执行预算（2026-09-14 实测，**跑之前先看**）：
    `--dates 30`（近 30 日 / 5,790 行）≈ **22~25 s**；
    `--days 0`（全样本 **1,155 日 / 200,164 行 / 193 票**）**>33 min CPU 仍未完成、RSS 1.4 GB**。
    ⇒ 超常规预算，**不要盲跑**；切片外推会系统性低估长样本，须 ×1.5~2（铁律 68）。

⚠️ **不要用「跨日抽稀」来省时间**（铁律 69）：`score_panel_by_date` 内含多层**沿时间轴**运算
（`compute_volume_rhythm_panel`、`_prepare_vol_boost_columns` 的 rolling/`diff`、`v3_factor_slow`、
`serenity_layer`、`fuzong_attention_layer`），抽掉中间日期会改变这些列并污染 `score_v3` 及四个子分。
抽稀只能加在**逐日独立的横截面环节之后**。**宁可报「未完成」，不报一个不可比的数。**

⚠️ 取证开关（2026-09-14）：曾把一次 **6 秒 GC 停顿**误判为「无超时网络调用阻塞」并 kill 了正常运行的进程，
    后复测该进程 `%CPU` 回到 100~200%、`TIME` 由 8:04 涨到 33:28 ⇒ **那不是卡死**（铁律 67）。
    另经**静态 + 动态双证**：打分链**不发起任何外网请求**（探针 `wb_probe_scoring_net.py`，30 日切片 0 次连接）。
    保留两道取证仅为万一：
  - `socket.setdefaulttimeout(--net-timeout)`：让无超时请求快速失败并抛出调用栈；
  - `faulthandler.dump_traceback_later(--stall-probe)`：周期打印全部线程栈，即使异常被 except 吞掉也能看到阻塞帧。
"""
from __future__ import annotations

import argparse
import faulthandler
import json
import socket
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "feedback") not in sys.path:
    sys.path.insert(0, str(ROOT / "feedback"))

LONG_CSV = ROOT / "output" / "v3_component_analysis_long.csv"
BY_YEAR_MD = ROOT / "output" / "wb_v37_longrun_byyear.md"


def build_panel(n_days: int | None) -> pd.DataFrame:
    """与 feedback/analyze_v3_components._load_scored_panel 同口径，仅窗口可配。"""
    import analyze_v3_components as azc  # noqa: N813
    from scoring import PRIMARY_ELIGIBLE_COL, score_panel_by_date
    from universe import CANDIDATE_TS_CODES

    df = pd.read_csv(azc.INPUT)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = df[df["ts_code"].isin(CANDIDATE_TS_CODES)].copy()
    print(f"[longrun] 载入面板 {len(df)} 行 / {df['ts_code'].nunique()} 票，"
          f"{df['trade_date'].min().date()} → {df['trade_date'].max().date()}，开始打分 …",
          flush=True)
    scored = score_panel_by_date(df)
    keep = [
        "trade_date", "ts_code", "close", PRIMARY_ELIGIBLE_COL,
        "score_v3", "ret_1d", "ret_5d", "ret_20d", "ret_60d",
    ]
    keep += [c for c, _ in azc.COMPONENTS]
    keep = [c for c in keep if c in scored.columns]
    panel = scored[keep].merge(
        azc._forward_returns(df[["ts_code", "trade_date", "close"]]),
        on=["ts_code", "trade_date"], how="left",
    )
    if n_days:
        dates = sorted(panel["trade_date"].unique())[-n_days:]
        panel = panel[panel["trade_date"].isin(dates)]
    elig = panel[panel[PRIMARY_ELIGIBLE_COL].astype(bool)].copy()
    for col, _ in azc.COMPONENTS:
        elig[col] = pd.to_numeric(elig[col], errors="coerce")
    elig["score_v3"] = pd.to_numeric(elig["score_v3"], errors="coerce")
    return elig.dropna(subset=["score_v3"])


def by_year(df: pd.DataFrame) -> pd.DataFrame:
    """按自然年分期：v3.7 vs v3.1 的逐日 IC 配对检验。"""
    import audit_v37_weights as av

    cand = {name: (wl, wr, wv, wf) for name, wl, wr, wv, wf in av.CANDIDATES}
    ic = {n: av.daily_ic(df, w) for n, w in cand.items()}
    rows = []
    for yr, sub in df.groupby(df["trade_date"].dt.year):
        idx = sub["trade_date"].unique()
        a = ic[av.V37].reindex(idx)
        b = ic[av.V31].reindex(idx)
        d, t, n = av.paired_t(a, b)
        grid = {name: av.pool_ic(sub, w) for name, w in cand.items()}
        loo_v37, loo_v31 = grid.get(av.V37, np.nan), grid.get(av.V31, np.nan)
        rows.append({
            "year": int(yr),
            "n_days": int(n),
            "rows": int(len(sub)),
            "ic_mean_v37": float(a.mean()),
            "ic_mean_v31": float(b.mean()),
            "diff": d, "t": t,
            "ic5_v37": loo_v37, "ic5_v31": loo_v31,
            "ic5_diff": (loo_v37 - loo_v31),
            "winner": "v3.7" if (np.isfinite(d) and d > 0) else "v3.1",
            "v37_win": bool(np.isfinite(d) and d > 0),
        })
    return pd.DataFrame(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=0,
                    help="子分面板窗口（交易日）。0 = 用可用全样本")
    ap.add_argument("--net-timeout", type=float, default=15.0,
                    help="全局 socket 超时（秒）；0 = 不设（复现卡死用）")
    ap.add_argument("--stall-probe", type=float, default=60.0,
                    help="每 N 秒打印一次线程栈（0 = 关）")
    args = ap.parse_args()
    n_days = args.days or None

    if args.net_timeout:
        socket.setdefaulttimeout(args.net_timeout)
    if args.stall_probe:
        faulthandler.dump_traceback_later(args.stall_probe, repeat=True, exit=False)

    df = build_panel(n_days)
    if args.stall_probe:
        faulthandler.cancel_dump_traceback_later()
    dates = df["trade_date"]
    print(f"[longrun] 可用样本 {dates.min().date()} → {dates.max().date()}，"
          f"{dates.nunique()} 个交易日，{len(df)} 行", flush=True)
    df.to_csv(LONG_CSV, index=False)
    print(f"[longrun] wrote {LONG_CSV}", flush=True)

    # ---- 复用 2026-09-06 的四类判据，仅换样本 ----
    import audit_v37_weights as av

    av.SRC = LONG_CSV
    av.OUT_MD = ROOT / "output" / "wb_audit_v37_weights_long.md"
    av.OUT_JSON = ROOT / "output" / "wb_audit_v37_weights_long.json"
    av.main()

    # ---- 分期 ----
    ydf = by_year(df)
    payload = {
        "sample": {"start": str(dates.min().date()), "end": str(dates.max().date()),
                   "n_days": int(dates.nunique()), "n_rows": int(len(df)),
                   "n_codes": int(df["ts_code"].nunique())},
        "by_year": ydf.to_dict(orient="records"),
    }
    (ROOT / "output" / "wb_v37_longrun_byyear.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    L = ["# v3.7 vs v3.1 · 分期配对检验（长期样本）", ""]
    L.append(f"> 样本 {dates.min().date()} → {dates.max().date()}，"
             f"{dates.nunique()} 个交易日，{len(df)} 行，{df['ts_code'].nunique()} 票。")
    L.append("> 判据与 2026-09-06 同：逐日截面 Spearman IC（fwd_5d），配对 t 检验。")
    L.append("")
    L.append("| 年 | 交易日 | 行数 | 日频IC v3.7 | 日频IC v3.1 | Δ | t | 全样本IC5 v3.7 | v3.1 | Δ | 胜出 |")
    L.append("|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|:-:|")
    for _, r in ydf.iterrows():
        L.append(f"| {r['year']} | {r['n_days']} | {r['rows']} | {r['ic_mean_v37']:.5f} | "
                 f"{r['ic_mean_v31']:.5f} | {r['diff']:+.5f} | {r['t']:+.2f} | "
                 f"{r['ic5_v37']:.4f} | {r['ic5_v31']:.4f} | {r['ic5_diff']:+.4f} | "
                 f"{'**v3.7**' if r['v37_win'] else 'v3.1'} |")
    L.append("")
    wins = int(ydf["v37_win"].sum())
    L.append(f"**v3.7 在 {len(ydf)} 个自然年中赢 {wins} 次。**")
    L.append("")
    BY_YEAR_MD.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))
    print(f"\n[longrun] wrote {BY_YEAR_MD}")


if __name__ == "__main__":
    main()
