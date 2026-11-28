# -*- coding: utf-8 -*-
"""探针：生产打分链 `score_panel_by_date` 是否会发起外网连接？（只读诊断 · 2026-09-14）

背景：`wb_v37_longrun_audit.py` 跑全样本时 `lsof` 显示进程持有
`ESTABLISHED -> 60.205.198.20:80`。打分链自身（scoring_*/v3_stage/volume_factors/
serenity_layer/fuzong_attention_layer/reversal_*）**零 HTTP 代码**，故连接必来自
传递依赖或某个库的惰性初始化。本探针用 `socket.create_connection` 钩子把它抓出来。

用法：
    ./.venv/bin/python wb_probe_scoring_net.py [--dates N]

不修改任何主链文件，不写生产产物。
"""
from __future__ import annotations

import argparse
import socket
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
for p in (ROOT, ROOT / "feedback"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

HITS: list[str] = []
_orig = socket.create_connection


def _spy(address, *a, **kw):
    host, port = (address if isinstance(address, tuple) else (address, "?"))[:2]
    stack = [f"    {f.filename.split('/adaptive_factor_search/')[-1]}:{f.lineno} {f.name}"
             for f in traceback.extract_stack()[:-1]][-6:]
    HITS.append(f"[NET] {host}:{port}\n" + "\n".join(stack))
    print(f"[NET] connect -> {host}:{port}\n" + "\n".join(stack), flush=True)
    return _orig(address, *a, **kw)


socket.create_connection = _spy


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dates", type=int, default=30,
                    help="只打分最后 N 个交易日（小切片，秒级）")
    args = ap.parse_args()

    import pandas as pd
    from scoring import score_panel_by_date
    from universe import CANDIDATE_TS_CODES

    df = pd.read_csv(ROOT / "data" / "input_data_with_factors.csv")
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = df[df["ts_code"].isin(CANDIDATE_TS_CODES)].copy()
    keep_dates = sorted(df["trade_date"].unique())[-args.dates:]
    df = df[df["trade_date"].isin(keep_dates)]
    print(f"[probe] 切片 {len(df)} 行 / {df['ts_code'].nunique()} 票 / "
          f"{len(keep_dates)} 日（{pd.Timestamp(keep_dates[0]).date()} → "
          f"{pd.Timestamp(keep_dates[-1]).date()}）", flush=True)
    import time
    t0 = time.time()
    out = score_panel_by_date(df)
    print(f"[probe] 打分完成 {len(out)} 行，用时 {time.time() - t0:.1f}s，"
          f"外网连接 {len(HITS)} 次", flush=True)


if __name__ == "__main__":
    main()
