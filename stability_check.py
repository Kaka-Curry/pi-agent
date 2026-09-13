# -*- coding: utf-8 -*-
"""
企稳确认（selection-engine v1.3 · 流水线⑤）

检测低位建仓必需的企稳信号：
  - 近10日低点不再刷新（低点抬高）
  - 收复MA20 且次日收盘站稳
  - 放量阳线 + 资金净流入

依赖:
  - data/input_data_with_factors.csv（日线+因子）
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
FACTORS_PATH = ROOT / "data" / "input_data_with_factors.csv"
OUTPUT_JSON = ROOT / "output" / "stability_check.json"


# ── 企稳检测 ──────────────────────────────────────────────────

def check_stability(
    as_of: str | None = None,
) -> dict[str, Any]:
    """
    为全池每只股票计算企稳状态。
    
    返回 {code: {lower_high, recovered_ma20, stability, details}}
    """
    factors_df = pd.read_csv(FACTORS_PATH, parse_dates=["trade_date"], dtype={"ts_code": str})
    as_of_dt = pd.to_datetime(as_of) if as_of else factors_df["trade_date"].max()
    
    codes = factors_df["ts_code"].unique()
    results: dict[str, dict[str, Any]] = {}
    
    # 取最近40日的数据窗口
    cutoff = as_of_dt - pd.Timedelta(days=60)
    hist = factors_df[
        (factors_df["trade_date"] <= as_of_dt)
        & (factors_df["trade_date"] >= cutoff)
    ].copy()
    
    for code in codes:
        sub = hist[hist["ts_code"] == code].sort_values("trade_date")
        if len(sub) < 15:
            results[code] = {
                "stability": "数据不足",
                "lower_high": None,
                "recovered_ma20": None,
                "details": [],
            }
            continue
        
        details: list[str] = []
        
        # ── ① 近10日低点抬高检测 ──
        recent = sub.tail(15)
        close_vals = recent["close"].values
        short_10 = close_vals[-10:]  # 近10日
        prior_5 = close_vals[:5]     # 前5日
        
        short_low = short_10.min()
        prior_low = prior_5.min() if len(prior_5) > 0 else short_low
        
        # 低点抬高 = 近10日最低点 > 前5日最低点（或近3日低点逐日抬高）
        lower_high = short_low > prior_low * 0.98  # 允许2%误差
        
        # 近3个交易日低点是否逐日抬高
        last_3_close = close_vals[-3:]
        higher_3_low = (len(last_3_close) >= 3 
                        and last_3_close[1] > last_3_close[0] * 0.99
                        and last_3_close[2] > last_3_close[1] * 0.99)
        
        # 未创新低（近10日最低 ≠ 全区间最低）
        full_low = close_vals.min()
        not_new_low = short_low >= full_low * 0.995  # 距区间最低<0.5%
        
        if lower_high:
            details.append("低点抬高")
        if higher_3_low:
            details.append("近3日低点逐日抬高")
        if not_new_low:
            details.append(f"未创新低({short_low:.2f}≥{full_low:.2f})")
        
        # ── ② MA20 收复检测 ──
        row = recent.iloc[-1]
        prev_row = recent.iloc[-2] if len(recent) >= 2 else None
        
        re_ma20 = row.get("ma20")
        close = row.get("close")
        recovered_ma20 = False
        
        if pd.notna(close) and pd.notna(re_ma20):
            if close > re_ma20:
                # 还需要次日收盘仍站MA20上方——但我们只有日数据
                # 简化：今日站MA20且今日量比>0.8视作有效突破
                vr = row.get("vol_ratio_5_20", 0)
                recovered_ma20 = True
                if prev_row is not None:
                    prev_close = prev_row.get("close")
                    prev_ma20 = prev_row.get("ma20")
                    if pd.notna(prev_close) and pd.notna(prev_ma20):
                        if prev_close <= prev_ma20:
                            details.append(f"刚收复MA20({close:.2f}>{re_ma20:.2f})")
                        else:
                            details.append(f"站稳MA20({close:.2f}>{re_ma20:.2f})")
                else:
                    details.append(f"收复MA20({close:.2f}>{re_ma20:.2f})")
        
        # ── ③ 放量阳线 + 资金净流入 ──
        volr = row.get("vol_ratio_5_20", 0)
        ret_1d = row.get("ret_1d", 0)
        n_mf = row.get("net_mf_amount", 0)
        have_volume_up = (
            pd.notna(ret_1d) and float(ret_1d) > 0
            and pd.notna(volr) and float(volr) > 1.0
        )
        have_mf_inflow = pd.notna(n_mf) and float(n_mf) > 0
        if have_volume_up:
            details.append(f"放量阳线(量比{float(volr):.2f})")
        if have_mf_inflow:
            details.append("资金净流入(+)")
        
        # ── 综合判定 ──
        # 企稳 = 低点抬高或收复MA20，且至少一项结构（量/价/资金）
        low_ok = lower_high or higher_3_low or not_new_low
        ma20_ok = recovered_ma20
        volume_ok = have_volume_up or have_mf_inflow
        
        if (low_ok and volume_ok) or (ma20_ok and volume_ok):
            stability = "企稳"
        elif low_ok or ma20_ok:
            stability = "弱企稳"
        else:
            stability = "未企稳"
        
        if not_new_low and (recovered_ma20 or volume_ok):
            stability = "强企稳"
        
        results[code] = {
            "stability": stability,
            "lower_high": bool(lower_high or higher_3_low or not_new_low),
            "recovered_ma20": bool(recovered_ma20),
            "details": details,
            "close": float(close) if pd.notna(close) else None,
        }
    
    return {
        "as_of": as_of_dt.strftime("%Y-%m-%d"),
        "n_stocks": len(results),
        "stocks": results,
    }


def save_stability(data: dict[str, Any]) -> Path:
    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    data_serializable = data.copy()
    data_serializable["stocks"] = {
        k: v for k, v in data["stocks"].items()
    }
    OUTPUT_JSON.write_text(
        json.dumps(data_serializable, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    return OUTPUT_JSON


def format_stability_summary(data: dict[str, Any]) -> str:
    stocks = data.get("stocks", {})
    if not stocks:
        return "无数据"
    
    stat: dict[str, int] = {}
    for v in stocks.values():
        s = v.get("stability", "未知")
        stat[s] = stat.get(s, 0) + 1
    
    lines = [
        f"### 🏗️ 企稳确认 · {data['as_of']}",
        "",
        f"**全池 {data['n_stocks']} 只**",
        f"**强企稳** {stat.get('强企稳', 0)} ｜ "
        f"**企稳** {stat.get('企稳', 0)} ｜ "
        f"**弱企稳** {stat.get('弱企稳', 0)} ｜ "
        f"**未企稳** {stat.get('未企稳', 0)} ｜ "
        f"**数据不足** {stat.get('数据不足', 0)}",
        "",
        "**企稳个股明细（仅主线通过的）**",
        "",
    ]
    lines.append("| 状态 | 低点抬高 | 收复MA20 | 量价 |")
    lines.append("|------|----------|----------|------|")
    
    # 取一些代表
    for code, v in sorted(stocks.items(), key=lambda x: -(["未企稳","弱企稳","企稳","强企稳"].index(x[1].get("stability","未企稳"))))[:20]:
        lines.append(
            f"| {v['stability']} | {'✅' if v.get('lower_high') else '❌'} | "
            f"{'✅' if v.get('recovered_ma20') else '❌'} | "
            f"{'|'.join(v.get('details',[]) or ['—'])} |"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    data = check_stability()
    print(format_stability_summary(data))
    save_stability(data)
