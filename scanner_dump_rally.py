# -*- coding: utf-8 -*-
"""
砸后拉扫描：识别「盘中先砸 → 带量收回」形态，辅助抓大资金介入的第一时间窗口。

数据优先级：
  1. 分钟线（data/minute_bars/YYYYMMDD/）→ 精确砸深、收回时刻、午前/午后
  2. 日线 OHLC + vol_day_ratio → 无分钟时的收盘代理
  3. enrichment 大单净流入（若有）→ 主力确认（非必需）

用法：
  python scanner_dump_rally.py
  python scanner_dump_rally.py --date 20260721
  python scanner_dump_rally.py --codes holdings,top,focus

输出：
  output/scanner_dump_rally_YYYYMMDD.csv
  output/scanner_dump_rally_YYYYMMDD.md
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import logging

ROOT = Path(__file__).resolve().parent
INPUT_CSV = ROOT / "data" / "input_data.csv"
FACTORS_CSV = ROOT / "data" / "input_data_with_factors.csv"
ENRICH_CSV = ROOT / "data" / "enrichment_daily.csv"
MINUTE_DIR = ROOT / "data" / "minute_bars"
HOLDINGS_JSON = ROOT / "data" / "holdings.json"
TOP10_CSV = ROOT / "output" / "signal_demo_top10.csv"
OUT_DIR = ROOT / "output"

# 默认阈值（可被 CLI 覆盖）
DEFAULT_DIP = -0.03          # 盘中相对昨收最大回撤 ≤ -3%
DEFAULT_RECLAIM = 0.0        # 收回开盘价（相对开盘 ≥ 0）
DEFAULT_DAY_RET = 0.02       # 全日至少 +2%（过滤一日游弱反抽）
DEFAULT_VOL_RATIO = 1.1      # 量比下限
MIN_SCORE_LIST = 55          # 上榜最低分


def _name_map() -> dict[str, str]:
    try:
        from universe import STOCK_NAME_MAP
        return dict(STOCK_NAME_MAP)
    except Exception as exc:
        logging.warning("[SILENT-FAIL] universe.STOCK_NAME_MAP 导入失败，名称映射为空: %s", exc)
        return {}


def _resolve_codes(spec: str) -> list[str] | None:
    """holdings,top,focus,universe 或逗号分隔 ts_code；None=全池。"""
    from universe import CANDIDATE_TS_CODES
    from intraday_divergence import FOCUS_CODES

    spec = (spec or "universe").strip().lower()
    if spec in ("universe", "all", "*"):
        return list(CANDIDATE_TS_CODES)

    codes: list[str] = []
    for part in spec.split(","):
        p = part.strip().lower()
        if not p:
            continue
        if p == "holdings" and HOLDINGS_JSON.exists():
            rows = json.loads(HOLDINGS_JSON.read_text(encoding="utf-8"))
            codes.extend(str(r["ts_code"]) for r in rows if int(r.get("shares") or 0) > 0)
        elif p == "top" and TOP10_CSV.exists():
            top = pd.read_csv(TOP10_CSV)
            codes.extend(top["ts_code"].astype(str).tolist())
        elif p == "focus":
            codes.extend(FOCUS_CODES)
        elif p in ("universe", "all"):
            codes.extend(CANDIDATE_TS_CODES)
        else:
            codes.append(part.strip().upper())
    # 去重保序
    seen: set[str] = set()
    out: list[str] = []
    for c in codes:
        c = c.upper()
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out or list(CANDIDATE_TS_CODES)


def _load_day_panel(as_of: pd.Timestamp, codes: list[str]) -> pd.DataFrame:
    src = FACTORS_CSV if FACTORS_CSV.exists() else INPUT_CSV
    df = pd.read_csv(src, parse_dates=["trade_date"])
    df["ts_code"] = df["ts_code"].astype(str)
    day = df[(df["trade_date"] == as_of) & (df["ts_code"].isin(codes))].copy()
    if day.empty:
        raise SystemExit(f"无 {as_of.date()} 行情，请先跑 script_0_download_daily / daily_core")

    # prev close via merge shift
    hist = df[df["ts_code"].isin(codes)][["ts_code", "trade_date", "close"]].sort_values(
        ["ts_code", "trade_date"]
    )
    hist["prev_close"] = hist.groupby("ts_code")["close"].shift(1)
    prev = hist[hist["trade_date"] == as_of][["ts_code", "prev_close"]]
    day = day.merge(prev, on="ts_code", how="left")
    # fallback from ret_1d
    if "ret_1d" in day.columns:
        miss = day["prev_close"].isna() | (day["prev_close"] <= 0)
        day.loc[miss, "prev_close"] = day.loc[miss, "close"] / (1 + day.loc[miss, "ret_1d"].replace(0, np.nan))
    return day


def _load_mf(as_of: pd.Timestamp) -> pd.DataFrame:
    if not ENRICH_CSV.exists():
        return pd.DataFrame()
    enr = pd.read_csv(ENRICH_CSV, parse_dates=["trade_date"])
    enr["ts_code"] = enr["ts_code"].astype(str)
    sub = enr[enr["trade_date"] == as_of].copy()
    keep = [c for c in ["ts_code", "net_mf_amount", "buy_lg_amount", "sell_lg_amount"] if c in sub.columns]
    return sub[keep] if keep else pd.DataFrame()


def _minute_path(ts_code: str, as_of: pd.Timestamp) -> Path:
    return MINUTE_DIR / as_of.strftime("%Y%m%d") / f"{ts_code.replace('.', '_')}.csv"


def _analyze_minute(ts_code: str, as_of: pd.Timestamp, prev_close: float) -> dict[str, Any] | None:
    path = _minute_path(ts_code, as_of)
    if not path.exists() or prev_close is None or not np.isfinite(prev_close) or prev_close <= 0:
        return None
    m = pd.read_csv(path)
    if m.empty or "trade_time" not in m.columns or "close" not in m.columns:
        return None
    m["trade_time"] = pd.to_datetime(m["trade_time"])
    m = m.sort_values("trade_time").reset_index(drop=True)
    if len(m) < 10:
        return None

    open_p = float(m.iloc[0]["open"]) if "open" in m.columns else float(m.iloc[0]["close"])
    if open_p <= 0:
        return None

    m["ret_vs_prev"] = m["close"] / prev_close - 1.0
    m["ret_vs_open"] = m["close"] / open_p - 1.0
    if "low" in m.columns:
        low_i = int(m["low"].astype(float).idxmin())
        low_px = float(m.loc[low_i, "low"])
    else:
        low_i = int(m["close"].idxmin())
        low_px = float(m.loc[low_i, "close"])
    low_ret = low_px / prev_close - 1.0
    low_time = m.loc[low_i, "trade_time"]

    vol = pd.to_numeric(m["vol"], errors="coerce").fillna(0) if "vol" in m.columns else pd.Series(0, index=m.index)

    # 第一时间买点：先破开盘 → 之后首次收回开盘（非「全日最低点之后」）
    broke = m[m["close"] < open_p * 0.998]  # 略低于开盘，避免噪声
    if "low" in m.columns:
        broke_low = m[m["low"].astype(float) < open_p * 0.998]
        if not broke_low.empty:
            broke = broke_low
    reclaim_time = pd.NaT
    first_break_i = None
    if not broke.empty:
        first_break_i = int(broke.index[0])
        after_break = m.loc[first_break_i:]
        reclaim_rows = after_break[after_break["close"] >= open_p]
        if not reclaim_rows.empty:
            reclaim_time = reclaim_rows.iloc[0]["trade_time"]

    dump_end_i = first_break_i if first_break_i is not None else low_i
    dump_vol = float(vol.iloc[: dump_end_i + 1].sum()) if dump_end_i is not None else 0.0
    reclaim_vol = float(vol.iloc[dump_end_i:].sum()) if dump_end_i is not None else float(vol.sum())

    reclaim_vs_open = float(m.iloc[-1]["close"]) / open_p - 1.0

    day = as_of.date()
    am_end = m[m["trade_time"] <= pd.Timestamp(year=day.year, month=day.month, day=day.day, hour=11, minute=30)]
    pm = m[m["trade_time"] >= pd.Timestamp(year=day.year, month=day.month, day=day.day, hour=13, minute=0)]
    am_ret = float(am_end.iloc[-1]["close"]) / open_p - 1.0 if not am_end.empty else np.nan
    pm_ret = (
        float(m.iloc[-1]["close"]) / float(pm.iloc[0]["close"]) - 1.0
        if not pm.empty and float(pm.iloc[0]["close"]) > 0
        else np.nan
    )

    return {
        "has_minute": True,
        "open_px": open_p,
        "low_ret": low_ret,
        "low_time": str(low_time)[11:16] if pd.notna(low_time) else "",
        "reclaim_time": str(reclaim_time)[11:16] if pd.notna(reclaim_time) else "",
        "broke_open": first_break_i is not None,
        "reclaim_vs_open": reclaim_vs_open,
        "am_ret": am_ret,
        "pm_ret": pm_ret,
        "pm_vs_am": (pm_ret - am_ret) if np.isfinite(am_ret) and np.isfinite(pm_ret) else np.nan,
        "dump_vol": dump_vol,
        "reclaim_vol": reclaim_vol,
        "vol_reclaim_ratio": (reclaim_vol / dump_vol) if dump_vol > 0 else np.nan,
    }


def _score_row(r: dict[str, Any]) -> tuple[float, list[str]]:
    """0–100 分 + 理由。"""
    score = 40.0
    why: list[str] = []

    dip = float(r.get("low_ret") or 0)
    if dip <= -0.08:
        score += 18
        why.append(f"深砸{dip:.1%}")
    elif dip <= -0.05:
        score += 14
        why.append(f"中砸{dip:.1%}")
    elif dip <= -0.03:
        score += 8
        why.append(f"浅砸{dip:.1%}")

    cvo = float(r.get("close_vs_open") or 0)
    if cvo >= 0.08:
        score += 16
        why.append(f"收回强{cvo:.1%}")
    elif cvo >= 0.04:
        score += 12
        why.append(f"收回{cvo:.1%}")
    elif cvo >= 0.0:
        score += 6
        why.append("收回开盘")

    day_ret = float(r.get("ret_1d") or 0)
    if day_ret >= 0.08:
        score += 10
        why.append(f"日涨{day_ret:.1%}")
    elif day_ret >= 0.04:
        score += 6

    vr = r.get("vol_day_ratio")
    if vr is not None and np.isfinite(vr):
        if vr >= 2.0:
            score += 12
            why.append(f"巨量{vr:.1f}x")
        elif vr >= 1.3:
            score += 8
            why.append(f"放量{vr:.1f}x")
        elif vr >= 1.1:
            score += 4

    cl = r.get("close_loc")
    if cl is not None and np.isfinite(cl) and cl >= 0.85:
        score += 6
        why.append("收在高位")

    # minute extras
    if r.get("has_minute"):
        score += 4
        vrr = r.get("vol_reclaim_ratio")
        if vrr is not None and np.isfinite(vrr) and vrr >= 1.2:
            score += 8
            why.append(f"拉升量>砸盘量({vrr:.1f}x)")
        pm_am = r.get("pm_vs_am")
        if pm_am is not None and np.isfinite(pm_am) and pm_am >= 0.03:
            score += 6
            why.append("午后强于午前")
        rt = r.get("reclaim_time") or ""
        if rt and rt <= "11:00":
            score += 6
            why.append(f"午前收回@{rt}")
        elif rt and rt <= "13:30":
            score += 4
            why.append(f"早收@{rt}")

    # moneyflow
    mf = r.get("net_mf_amount")
    if mf is not None and np.isfinite(mf):
        if mf > 0:
            score += 8
            why.append("大单净流入")
        else:
            score -= 4
            why.append("大单仍流出")
    lg_buy = r.get("buy_lg_amount")
    lg_sell = r.get("sell_lg_amount")
    if lg_buy is not None and lg_sell is not None and np.isfinite(lg_buy) and np.isfinite(lg_sell):
        if lg_buy > lg_sell * 1.1:
            score += 4
            why.append("大单买>卖")

    return float(np.clip(score, 0, 100)), why


def scan_dump_rally(
    as_of: str | pd.Timestamp | None = None,
    *,
    codes: list[str] | None = None,
    dip: float = DEFAULT_DIP,
    min_day_ret: float = DEFAULT_DAY_RET,
    min_vol_ratio: float = DEFAULT_VOL_RATIO,
    min_score: float = MIN_SCORE_LIST,
) -> pd.DataFrame:
    if as_of is None:
        df0 = pd.read_csv(INPUT_CSV, usecols=["trade_date"])
        as_of_ts = pd.to_datetime(df0["trade_date"]).max()
    else:
        as_of_ts = pd.Timestamp(str(as_of)[:10] if "-" in str(as_of) else pd.Timestamp(str(as_of)))

    if codes is None:
        from universe import CANDIDATE_TS_CODES
        codes = list(CANDIDATE_TS_CODES)

    day = _load_day_panel(as_of_ts, codes)
    names = _name_map()
    mf = _load_mf(as_of_ts)
    if not mf.empty:
        day = day.merge(mf, on="ts_code", how="left")

    rows: list[dict[str, Any]] = []
    for _, r in day.iterrows():
        code = str(r["ts_code"])
        prev = float(r["prev_close"]) if pd.notna(r.get("prev_close")) else np.nan
        if not np.isfinite(prev) or prev <= 0:
            continue
        open_p = float(r["open"])
        high_p = float(r["high"])
        low_p = float(r["low"])
        close_p = float(r["close"])
        ret_1d = float(r["ret_1d"]) if "ret_1d" in r and pd.notna(r["ret_1d"]) else close_p / prev - 1.0
        low_ret = low_p / prev - 1.0
        open_ret = open_p / prev - 1.0
        close_vs_open = close_p / open_p - 1.0 if open_p > 0 else np.nan
        close_loc = float(r["close_loc"]) if "close_loc" in r and pd.notna(r.get("close_loc")) else (
            (close_p - low_p) / (high_p - low_p + 1e-8)
        )
        vol_ratio = float(r["vol_day_ratio"]) if "vol_day_ratio" in r and pd.notna(r.get("vol_day_ratio")) else np.nan
        rhythm = float(r["volume_rhythm_score"]) if "volume_rhythm_score" in r and pd.notna(r.get("volume_rhythm_score")) else np.nan

        # hard filters (OHLC)
        if low_ret > dip:
            continue
        if close_vs_open < DEFAULT_RECLAIM:
            continue
        if ret_1d < min_day_ret:
            continue
        if np.isfinite(vol_ratio) and vol_ratio < min_vol_ratio:
            continue

        rec: dict[str, Any] = {
            "trade_date": str(as_of_ts.date()),
            "ts_code": code,
            "name": names.get(code, code),
            "ret_1d": ret_1d,
            "open_ret": open_ret,
            "low_ret": low_ret,
            "close_vs_open": close_vs_open,
            "close_loc": close_loc,
            "vol_day_ratio": vol_ratio,
            "volume_rhythm_score": rhythm,
            "has_minute": False,
            "low_time": "",
            "reclaim_time": "",
            "am_ret": np.nan,
            "pm_ret": np.nan,
            "pm_vs_am": np.nan,
            "vol_reclaim_ratio": np.nan,
            "net_mf_amount": float(r["net_mf_amount"]) if "net_mf_amount" in r and pd.notna(r.get("net_mf_amount")) else np.nan,
            "buy_lg_amount": float(r["buy_lg_amount"]) if "buy_lg_amount" in r and pd.notna(r.get("buy_lg_amount")) else np.nan,
            "sell_lg_amount": float(r["sell_lg_amount"]) if "sell_lg_amount" in r and pd.notna(r.get("sell_lg_amount")) else np.nan,
        }

        mstat = _analyze_minute(code, as_of_ts, prev)
        if mstat:
            rec.update(mstat)
            # refine dip with minute low if deeper
            rec["low_ret"] = min(rec["low_ret"], float(mstat["low_ret"]))

        score, why = _score_row(rec)
        rec["score"] = round(score, 1)
        rec["trigger"] = "；".join(why)
        if rec.get("reclaim_time"):
            rec["buy_hint"] = f"参考买点：破开盘后首次收回 @{rec['reclaim_time']}"
        elif rec.get("has_minute"):
            rec["buy_hint"] = "有分钟但未收回开盘（或未破开盘）· 仅作形态观察"
        else:
            rec["buy_hint"] = "无分钟：收盘确认 V 型；次日需分钟线盘中抓收回"
        rows.append(rec)

    out = pd.DataFrame(rows)
    if out.empty:
        return out
    out = out[out["score"] >= min_score].sort_values(["score", "ret_1d"], ascending=False)
    return out.reset_index(drop=True)


def write_outputs(df: pd.DataFrame, as_of: pd.Timestamp) -> tuple[Path, Path]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tag = as_of.strftime("%Y%m%d")
    csv_path = OUT_DIR / f"scanner_dump_rally_{tag}.csv"
    md_path = OUT_DIR / f"scanner_dump_rally_{tag}.md"

    if df.empty:
        csv_path.write_text("", encoding="utf-8")
        md_path.write_text(
            f"# 砸后拉扫描 · {as_of.date()}\n\n> 无命中（阈值内）。\n",
            encoding="utf-8",
        )
        return csv_path, md_path

    show_cols = [
        "ts_code", "name", "score", "ret_1d", "low_ret", "close_vs_open",
        "vol_day_ratio", "low_time", "reclaim_time", "pm_vs_am",
        "vol_reclaim_ratio", "net_mf_amount", "trigger", "buy_hint",
    ]
    show_cols = [c for c in show_cols if c in df.columns]
    df.to_csv(csv_path, index=False, encoding="utf-8-sig")

    n_min = int(df["has_minute"].sum()) if "has_minute" in df.columns else 0
    lines = [
        f"# 砸后拉扫描 · {as_of.date()}",
        "",
        f"> 命中 **{len(df)}** 只 · 含分钟线 **{n_min}** 只 · "
        f"规则：盘中砸≤{DEFAULT_DIP:.0%} + 收回开盘 + 日涨≥{DEFAULT_DAY_RET:.0%} + 量比≥{DEFAULT_VOL_RATIO}",
        "",
        "## 操作口径",
        "",
        "1. **第一时间买点**：分钟线上，**先破开盘 → 首次收回开盘**（`reclaim_time`；不是全日最低点）。",
        "2. 大单净流入翻红为确认，不是必要条件（今日 enrichment 可能缺失）。",
        "3. 已涨停/近涨停：只观察不追；次日低开再按同一规则。",
        "4. 危机日（DEFCON）仍服从 soft 闸门：扫描≠允许加仓。",
        "",
        "| 分数 | 名称 | 日涨 | 砸深 | 收回开盘 | 量比 | 低点 | 收回时刻 | 理由 |",
        "|---:|---|---:|---:|---:|---:|---|---|---|",
    ]
    for _, r in df.head(30).iterrows():
        lines.append(
            f"| {r['score']:.0f} | {r['name']} | {r['ret_1d']*100:.1f}% | "
            f"{r['low_ret']*100:.1f}% | {r['close_vs_open']*100:.1f}% | "
            f"{(r['vol_day_ratio'] if pd.notna(r.get('vol_day_ratio')) else float('nan')):.2f} | "
            f"{r.get('low_time') or '—'} | {r.get('reclaim_time') or '—'} | {r.get('trigger','')} |"
        )
    lines += ["", f"CSV：`{csv_path.relative_to(ROOT)}`", ""]
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return csv_path, md_path


def format_recap_section(as_of: pd.Timestamp | None = None) -> str:
    if as_of is None:
        df0 = pd.read_csv(INPUT_CSV, usecols=["trade_date"])
        as_of = pd.to_datetime(df0["trade_date"]).max()
    tag = pd.Timestamp(as_of).strftime("%Y%m%d")
    md = OUT_DIR / f"scanner_dump_rally_{tag}.md"
    if md.exists():
        return md.read_text(encoding="utf-8")
    return "## 砸后拉扫描\n\n> 尚未生成，请运行 `python scanner_dump_rally.py`。\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="砸后拉 · 大资金介入扫描")
    p.add_argument("--date", type=str, default=None, help="YYYYMMDD 或 YYYY-MM-DD")
    p.add_argument(
        "--codes",
        type=str,
        default="universe",
        help="universe | holdings,top,focus | 或逗号 ts_code",
    )
    p.add_argument("--dip", type=float, default=DEFAULT_DIP)
    p.add_argument("--min-day-ret", type=float, default=DEFAULT_DAY_RET)
    p.add_argument("--min-vol-ratio", type=float, default=DEFAULT_VOL_RATIO)
    p.add_argument("--min-score", type=float, default=MIN_SCORE_LIST)
    args = p.parse_args(argv)

    codes = _resolve_codes(args.codes)
    as_of = None
    if args.date:
        d = args.date.replace("-", "")
        as_of = f"{d[:4]}-{d[4:6]}-{d[6:8]}"

    df = scan_dump_rally(
        as_of,
        codes=codes,
        dip=args.dip,
        min_day_ret=args.min_day_ret,
        min_vol_ratio=args.min_vol_ratio,
        min_score=args.min_score,
    )
    if as_of:
        as_of_ts = pd.Timestamp(as_of)
    else:
        as_of_ts = pd.to_datetime(pd.read_csv(INPUT_CSV, usecols=["trade_date"])["trade_date"]).max()

    csv_path, md_path = write_outputs(df, as_of_ts)
    print(f"砸后拉扫描 {as_of_ts.date()}：命中 {len(df)} 只")
    if not df.empty:
        cols = [c for c in ["score", "name", "ret_1d", "low_ret", "reclaim_time", "trigger"] if c in df.columns]
        show = df[cols].head(15).copy()
        if "ret_1d" in show:
            show["ret_1d"] = (show["ret_1d"] * 100).round(1)
        if "low_ret" in show:
            show["low_ret"] = (show["low_ret"] * 100).round(1)
        print(show.to_string(index=False))
    print(f"→ {csv_path}")
    print(f"→ {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
