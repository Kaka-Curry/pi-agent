# -*- coding: utf-8 -*-
"""拉取扩面日频列 → data/enrichment_daily.csv（需 Tushare token）。

默认增量：按交易日补缺口（moneyflow/margin/hk_hold 用 trade_date 一次一日），
合并进已有 CSV。--full 才按股票拉全历史（慢，勿放日链）。

调用：daily_core.run_pipeline（约 360 行）。Glob：本文件已存在，无第二份 0b。
读写：data/input_data.csv、data/enrichment_daily.csv；字段 ts_code, trade_date,
net_mf_amount, buy_lg_amount, sell_lg_amount, rzye, hk_ratio, sector_ret_5d。
日期 datetime / YYYYMMDD。用户：需要补跑，同时解决老是数据不是最更新的问题。
"""
from __future__ import annotations

import argparse
import os
import time
from pathlib import Path

import pandas as pd
import tushare as ts

from enrichment_data import SECTOR_INDEX_CODES, sector_bucket_for_code
from universe import CANDIDATE_TS_CODES

ROOT = Path(__file__).resolve().parent
INPUT_PATH = ROOT / "data" / "input_data.csv"
OUTPUT_PATH = ROOT / "data" / "enrichment_daily.csv"
TOKEN_PATH = ROOT / "tushare_token.txt"
OVERLAP_CAL_DAYS = 10  # 资金流常晚到，重拉近几日


def _pro():
    try:
        from tushare_secrets import get_tushare_token

        token = (get_tushare_token() or "").strip()
    except Exception:
        token = ""
    if not token:
        token = os.environ.get("TUSHARE_TOKEN") or (
            TOKEN_PATH.read_text(encoding="utf-8").strip() if TOKEN_PATH.exists() else ""
        )
    if not token:
        raise RuntimeError("缺少 TUSHARE_TOKEN")
    return ts.pro_api(token)


def _bounds(df):
    d = pd.to_datetime(df["trade_date"])
    return d.min().strftime("%Y%m%d"), d.max().strftime("%Y%m%d")


def _yyyymmdd(v) -> str:
    return pd.Timestamp(v).strftime("%Y%m%d")


def fetch_sector(pro, start, end):
    parts = []
    for bucket, code in SECTOR_INDEX_CODES.items():
        try:
            idx = pro.sw_daily(ts_code=code, start_date=start, end_date=end)
        except Exception as e:
            print(f"  sw_daily {code}: {e}")
            continue
        if idx is None or idx.empty:
            continue
        idx = idx.copy()
        idx["trade_date"] = pd.to_datetime(idx["trade_date"], format="%Y%m%d")
        idx = idx.sort_values("trade_date")
        idx[f"sector_{bucket}_ret"] = idx["close"].pct_change()
        parts.append(idx[["trade_date", f"sector_{bucket}_ret"]])
        time.sleep(0.2)
    if not parts:
        return pd.DataFrame()
    out = parts[0]
    for p in parts[1:]:
        out = out.merge(p, on="trade_date", how="outer")
    for col in [c for c in out.columns if c.endswith("_ret")]:
        out[col.replace("_ret", "_ret_5d")] = out[col].rolling(5).sum()
        out[col.replace("_ret", "_ret_20d")] = out[col].rolling(20).sum()
    return out


def _fetch(pro, fn, ts_code, start, end, rename=None):
    try:
        df = fn(ts_code=ts_code, start_date=start, end_date=end)
    except Exception:
        return None
    if df is None or df.empty:
        return None
    df = df.copy()
    df["trade_date"] = pd.to_datetime(df["trade_date"], format="%Y%m%d")
    df["ts_code"] = ts_code
    if rename:
        df = df.rename(columns=rename)
    return df


def attach_sector(stock_df, sector_wide):
    if sector_wide.empty:
        return stock_df
    stock_df = stock_df.copy()
    stock_df["sector_bucket"] = stock_df["ts_code"].astype(str).map(sector_bucket_for_code)
    m = stock_df.merge(sector_wide, on="trade_date", how="left")
    for bucket in SECTOR_INDEX_CODES:
        r5, r20 = f"sector_{bucket}_ret_5d", f"sector_{bucket}_ret_20d"
        if r5 not in m.columns:
            continue
        mask = m["sector_bucket"] == bucket
        m.loc[mask, "sector_ret_5d"] = m.loc[mask, r5]
        if r20 in m.columns:
            m.loc[mask, "sector_ret_20d"] = m.loc[mask, r20]
    drop = [c for c in m.columns if c.startswith("sector_") and c != "sector_ret_5d" and c != "sector_ret_20d"]
    return m.drop(columns=[c for c in drop if c in m.columns and c not in ("trade_date", "ts_code")], errors="ignore")


def _open_dates(prices: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> list[pd.Timestamp]:
    d = pd.to_datetime(prices["trade_date"]).drop_duplicates().sort_values()
    return [x for x in d if start <= x <= end]


def _fetch_day(pro, api: str, ymd: str) -> pd.DataFrame | None:
    fn = getattr(pro, api)
    frames = []
    kwargs_list = [{}]
    # 2026-10-01 修复：hk_hold 的 exchange 过滤已失效（带 {"exchange": "SH"/"SZ"} 实测恒返回 0 行）。
    # 另注（易误解点）：hk_hold 的 **A 股明细只在季末交易日可得**，非季末只返回港股 →
    # 本函数的日频 hk 结果对 A 股池通常为空，这不代表故障；hk_ratio 的正规来源是
    # script_ffill_hk_ratio.py（季末快照 + 按票前向填充）。禁止恢复 exchange 过滤参数。
    # 详见 output/dsh_hk_feature_regression_20261001.md
    for extra in kwargs_list:
        try:
            df = fn(trade_date=ymd, **extra)
        except Exception as exc:
            print(f"  {api} {ymd} {extra}: {exc}")
            continue
        if df is None or df.empty:
            continue
        frames.append(df)
    if not frames:
        return None
    out = pd.concat(frames, ignore_index=True)
    out["trade_date"] = pd.to_datetime(out["trade_date"], format="%Y%m%d")
    out["ts_code"] = out["ts_code"].astype(str)
    return out


def _filter_pool(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    pool = set(str(c) for c in CANDIDATE_TS_CODES)
    return df[df["ts_code"].astype(str).isin(pool)].copy()


def fetch_incremental(pro, prices: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    dates = _open_dates(prices, start, end)
    if not dates:
        print("  无交易日可补")
        return pd.DataFrame()
    print(f"  按日补 {dates[0].date()} → {dates[-1].date()} （{len(dates)} 日）")
    skeleton = prices[["trade_date", "ts_code"]].drop_duplicates()
    skeleton["trade_date"] = pd.to_datetime(skeleton["trade_date"])
    skeleton["ts_code"] = skeleton["ts_code"].astype(str)
    skeleton = skeleton[
        (skeleton["trade_date"] >= start) & (skeleton["trade_date"] <= end)
    ]
    mf_parts, mg_parts, hk_parts = [], [], []
    # A 股北向明细只在**季末交易日**可得（日频 hk_hold 非季末只返回港股）；
    # 日频 hk 缺失属正常，由 script_ffill_hk_ratio.py 按票前向填充。
    _last_in_month: dict[tuple[int, int], object] = {}
    for _d in dates:
        _last_in_month[(_d.year, _d.month)] = _d  # dates 升序 → 循环结束即为当月最后交易日
    _quarter_last = {v for k, v in _last_in_month.items() if k[1] in (3, 6, 9, 12)}
    hk_empty_days: list[str] = []
    for d in dates:
        ymd = _yyyymmdd(d)
        print(f"  {ymd}")
        mf = _filter_pool(_fetch_day(pro, "moneyflow", ymd))
        if not mf.empty:
            cols = ["trade_date", "ts_code"] + [
                c for c in ("net_mf_amount", "buy_lg_amount", "sell_lg_amount") if c in mf.columns
            ]
            mf_parts.append(mf[cols])
        mg = _filter_pool(_fetch_day(pro, "margin_detail", ymd))
        if not mg.empty:
            cols = ["trade_date", "ts_code"] + [c for c in ("rzye", "rzmre", "rzche") if c in mg.columns]
            mg_parts.append(mg[cols])
        hk = _filter_pool(_fetch_day(pro, "hk_hold", ymd))
        if hk.empty:
            # 非季末日为空=正常（接口按季末口径提供 A 股快照）；季末日为空才是异常，
            # 必须可见——静默跳过正是 09-27~09-29 hk 列从面板消失的原因。
            if d in _quarter_last:
                hk_empty_days.append(ymd)
        else:
            if "ratio" in hk.columns and "hk_ratio" not in hk.columns:
                hk = hk.rename(columns={"ratio": "hk_ratio"})
            cols = ["trade_date", "ts_code"] + [c for c in ("hk_ratio",) if c in hk.columns]
            hk_parts.append(hk[cols])
        time.sleep(0.25)
    if hk_empty_days:
        print(
            f"  ⚠️ hk_hold 有 {len(hk_empty_days)} 个**季末交易日**返回空 A 股明细"
            f"（hk_ratio 快照将缺失，请检查接口权限或改跑 script_ffill_hk_ratio.py）："
            f"{hk_empty_days[:5]}{' …' if len(hk_empty_days) > 5 else ''}"
        )
    out = skeleton.copy()
    for parts, label in ((mf_parts, "mf"), (mg_parts, "mg"), (hk_parts, "hk")):
        if parts:
            chunk = pd.concat(parts, ignore_index=True)
            out = out.merge(chunk, on=["trade_date", "ts_code"], how="left")
            print(f"  merged {label}: {len(chunk)} rows")
    sec_start = (start - pd.Timedelta(days=40)).strftime("%Y%m%d")
    sector_wide = fetch_sector(pro, sec_start, _yyyymmdd(end))
    out = attach_sector(out, sector_wide)
    return out


def fetch_full(pro, prices: pd.DataFrame) -> pd.DataFrame:
    codes = [c for c in CANDIDATE_TS_CODES if c in set(prices["ts_code"].astype(str))]
    start, end = _bounds(prices)
    sector_wide = fetch_sector(pro, start, end)
    out = prices[["trade_date", "ts_code"]].drop_duplicates()
    out["trade_date"] = pd.to_datetime(out["trade_date"])
    out["ts_code"] = out["ts_code"].astype(str)
    mf_parts, mg_parts, hk_parts = [], [], []
    for i, ts_code in enumerate(codes):
        print(f"[{i+1}/{len(codes)}] {ts_code}")
        mf = _fetch(pro, pro.moneyflow, ts_code, start, end)
        if mf is not None:
            cols = ["trade_date", "ts_code"] + [
                c for c in ("net_mf_amount", "buy_lg_amount", "sell_lg_amount") if c in mf.columns
            ]
            mf_parts.append(mf[cols])
        mg = _fetch(pro, pro.margin_detail, ts_code, start, end)
        if mg is not None:
            cols = ["trade_date", "ts_code"] + [c for c in ("rzye", "rzmre", "rzche") if c in mg.columns]
            mg_parts.append(mg[cols])
        hk = _fetch(pro, pro.hk_hold, ts_code, start, end)
        if hk is not None:
            if "ratio" in hk.columns and "hk_ratio" not in hk.columns:
                hk = hk.rename(columns={"ratio": "hk_ratio"})
            cols = ["trade_date", "ts_code"] + [c for c in ("hk_ratio", "hk_ratio_chg") if c in hk.columns]
            hk_parts.append(hk[cols])
        time.sleep(0.35)
    for parts, label in ((mf_parts, "mf"), (mg_parts, "mg"), (hk_parts, "hk")):
        if parts:
            out = out.merge(pd.concat(parts, ignore_index=True), on=["trade_date", "ts_code"], how="left")
            print(f"  merged {label}: {len(parts)} stocks")
    return attach_sector(out, sector_wide)


def _merge_existing(new: pd.DataFrame) -> pd.DataFrame:
    if new is None or new.empty:
        if OUTPUT_PATH.exists():
            return pd.read_csv(OUTPUT_PATH, parse_dates=["trade_date"])
        return pd.DataFrame()
    new = new.copy()
    new["trade_date"] = pd.to_datetime(new["trade_date"])
    new["ts_code"] = new["ts_code"].astype(str)
    if OUTPUT_PATH.exists():
        old = pd.read_csv(OUTPUT_PATH, parse_dates=["trade_date"])
        old["ts_code"] = old["ts_code"].astype(str)
        old["trade_date"] = pd.to_datetime(old["trade_date"])
        idx = ["ts_code", "trade_date"]
        all_ = new.set_index(idx).combine_first(old.set_index(idx)).reset_index()
    else:
        all_ = new
    if "hk_ratio" in all_.columns:
        all_ = all_.sort_values(["ts_code", "trade_date"])
        all_["hk_ratio_chg"] = all_.groupby("ts_code")["hk_ratio"].transform(
            lambda s: pd.to_numeric(s, errors="coerce").diff()
        )
    return all_.sort_values(["trade_date", "ts_code"]).reset_index(drop=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="拉取 enrichment_daily（默认增量）")
    parser.add_argument("--full", action="store_true", help="按股票拉全历史（慢）")
    parser.add_argument(
        "--since-last",
        action="store_true",
        default=True,
        help="只补行情日相对扩面的缺口（默认）",
    )
    args = parser.parse_args()
    base = pd.read_csv(INPUT_PATH, parse_dates=["trade_date"])
    base["ts_code"] = base["ts_code"].astype(str)
    pro = _pro()
    price_end = pd.to_datetime(base["trade_date"]).max()
    if args.full:
        print("全量拉取 enrichment（按股票，较慢）")
        out = fetch_full(pro, base)
        if "hk_ratio" in out.columns and "hk_ratio_chg" not in out.columns:
            out = out.sort_values(["ts_code", "trade_date"])
            out["hk_ratio_chg"] = out.groupby("ts_code")["hk_ratio"].transform(
                lambda s: pd.to_numeric(s, errors="coerce").diff()
            )
    else:
        start = pd.to_datetime(base["trade_date"]).min()
        if OUTPUT_PATH.exists():
            old = pd.read_csv(OUTPUT_PATH, parse_dates=["trade_date"])
            if not old.empty:
                last = pd.to_datetime(old["trade_date"]).max()
                start = last - pd.Timedelta(days=OVERLAP_CAL_DAYS)
                print(f"增量：扩面已有到 {last.date()}，从 {start.date()} 重拉")
        out = fetch_incremental(pro, base, start, price_end)
        out = _merge_existing(out)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUTPUT_PATH, index=False)
    asof = pd.to_datetime(out["trade_date"]).max()
    day = out[pd.to_datetime(out["trade_date"]) == asof]
    mf_cov = (
        pd.to_numeric(day["net_mf_amount"], errors="coerce").notna().mean()
        if "net_mf_amount" in day.columns and not day.empty
        else 0.0
    )
    print(f"写入 {OUTPUT_PATH} asof={asof.date()} n={len(out)} net_mf覆盖={mf_cov:.0%}")
    print(f"列: {[c for c in out.columns if c not in ('trade_date', 'ts_code')]}")


if __name__ == "__main__":
    main()
