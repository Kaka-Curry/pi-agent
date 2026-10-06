#!/usr/bin/env python3
"""Serenity 全池重算（audit-only，2026-10-06 kaka 授权）。

把 serenity 结构评分从「副榜 16 只」扩到「全池截面」：
读 signal_demo_all.csv 最新交易日的全池截面，调 build_serenity_layer 算 core/satellite/watch 分层，
落盘 output/serenity_full_pool.csv（供 stock-selector 个股体检表读）。

边界：serenity_layer 是 audit-only（不参与 score_v3 / 交易信号），本脚本只重算 serenity 产物，
不碰评分、权重、持仓、交易。

用法:
  python3 serenity_full_pool.py
"""
from __future__ import annotations

import pandas as pd

from serenity_layer import build_serenity_layer

OUT = "output/serenity_full_pool.csv"


def main() -> int:
    df = pd.read_csv("output/signal_demo_all.csv")
    latest = df[df["trade_date"] == df["trade_date"].max()].copy()
    asof = str(latest["trade_date"].max())
    out = build_serenity_layer(latest[["ts_code", "trade_date"]])
    cols = ["ts_code", "trade_date", "serenity_tier", "serenity_bottleneck_score",
            "serenity_core_eligible", "serenity_reason_tags"]
    out[cols].to_csv(OUT, index=False, encoding="utf-8-sig")
    print(f"✅ serenity 全池 {len(out)} 只（asof {asof}）已落盘 {OUT}")
    print(f"   tier 分布: {out['serenity_tier'].value_counts().to_dict()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
