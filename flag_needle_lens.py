# -*- coding: utf-8 -*-
"""旗 × 针：环节旗上的震荡确认对照（audit-only，不写回 score_v3）。

配方事先写死，不是从全池投票里挖出来的。

AND 买（旧，对照保留）：
  缩量回踩     MACD 柱买 且 RSI 非卖
  浪前 / 第三门 ADX 买 且 MACD 柱买
  洗盘         OBV 买
  升势 / 追涨  反向对照

旗内排除（本轮）：
  缩量回踩     排除 RSI 卖（超买）；中立留下
  浪前 / 第三门 排除 ADX 卖（空头趋势，ADX≥20 且 -DI 主导）；盘整留下
  洗盘         排除 OBV 卖（价量一起下）

TV「买」在 RSI/KDJ 上是超卖，在 ADX 上是趋势已起。环节旗要的不是那根买。

用法：
  .venv/bin/python flag_needle_lens.py
  .venv/bin/python flag_needle_lens.py --date 20260907
  .venv/bin/python flag_needle_lens.py --section
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from universe import STOCK_NAME_MAP
from v3_lead_overlay import _prep_prices, compute_stage_flag_frame, tag_lead_flags

ROOT = Path(__file__).resolve().parent
ALL_PATH = ROOT / "output" / "signal_demo_all.csv"
TECH_DIR = ROOT / "output" / "technicals"
ENRICHED = ROOT / "data" / "input_data_enriched.csv"
OUT_JSON = ROOT / "output" / "flag_needle_lens.json"
OUT_MD = ROOT / "output" / "flag_needle_lens.md"

NEEDLE_SHOW = ("ADX", "MACD_Trend", "RSI", "OBV", "Momentum")
ALL_NEEDLES = (
    "RSI",
    "KDJ_K",
    "KDJ_D",
    "CCI",
    "ADX",
    "MACD",
    "MACD_Trend",
    "AO",
    "Momentum",
    "StochRSI",
    "WilliamsR",
    "UO",
    "OBV",
    "Aroon",
    "BullBear",
)
TECH_KEEP = [
    "trade_date",
    "ts_code",
    "name",
    *ALL_NEEDLES,
]
FLAG_COLS = (
    "v3_lead_setup",
    "v3_prewave_setup",
    "v3_prewave_hard",
    "v3_washout_setup",
    "v3_accel_setup",
    "v3_lead_chase",
)
ENRICHED_USE = [
    "trade_date",
    "ts_code",
    "open",
    "high",
    "low",
    "close",
    "vol",
    "ret_1d",
    "ret_5d",
    "ret_20d",
    "bias_ma20",
    "buy_lg_amount",
    "sell_lg_amount",
    "score_v3_reversal",
]

RECIPES: dict[str, str] = {
    "macd_trend_buy_rsi_not_sell": "MACD柱买且RSI非卖",
    "adx_buy_macd_trend_buy": "ADX买且MACD柱买",
    "obv_buy": "OBV买",
    "momentum_or_ao_buy": "Momentum或AO买",
    "macd_trend_buy": "MACD柱买",
    "rsi_not_sell": "排除RSI卖",
    "adx_not_sell": "排除ADX卖",
    "obv_not_sell": "排除OBV卖",
}

EXCLUDE_BY_FLAG: dict[str, dict[str, str]] = {
    "v3_lead_setup": {
        "label": "缩量回踩",
        "role": "exclude",
        "recipe": "rsi_not_sell",
    },
    "v3_prewave_setup": {
        "label": "浪前v2",
        "role": "exclude",
        "recipe": "adx_not_sell",
    },
    "v3_prewave_hard": {
        "label": "浪前第三门",
        "role": "exclude",
        "recipe": "adx_not_sell",
    },
    "v3_washout_setup": {
        "label": "洗盘",
        "role": "exclude",
        "recipe": "obv_not_sell",
    },
}

RECIPE_BY_FLAG: dict[str, dict[str, str]] = {
    "v3_lead_setup": {
        "label": "缩量回踩",
        "role": "confirm",
        "recipe": "macd_trend_buy_rsi_not_sell",
    },
    "v3_prewave_setup": {
        "label": "浪前v2",
        "role": "confirm",
        "recipe": "adx_buy_macd_trend_buy",
    },
    "v3_prewave_hard": {
        "label": "浪前第三门",
        "role": "confirm",
        "recipe": "adx_buy_macd_trend_buy",
    },
    "v3_washout_setup": {
        "label": "洗盘",
        "role": "confirm",
        "recipe": "obv_buy",
    },
    "v3_accel_setup": {
        "label": "升势放量",
        "role": "contrary",
        "recipe": "momentum_or_ao_buy",
    },
    "v3_lead_chase": {
        "label": "追涨",
        "role": "contrary",
        "recipe": "macd_trend_buy",
    },
}


def needle_dir(val: Any) -> int:
    s = str(val or "").strip().lower()
    if s in ("buy", "买入"):
        return 1
    if s in ("sell", "卖出"):
        return -1
    return 0


def _dir_col(df: pd.DataFrame, col: str) -> pd.Series:
    if col not in df.columns:
        return pd.Series(0, index=df.index, dtype=int)
    return df[col].map(needle_dir).astype(int)


def apply_recipe(df: pd.DataFrame, recipe: str) -> pd.Series:
    if recipe == "macd_trend_buy_rsi_not_sell":
        return (_dir_col(df, "MACD_Trend") == 1) & (_dir_col(df, "RSI") != -1)
    if recipe == "adx_buy_macd_trend_buy":
        return (_dir_col(df, "ADX") == 1) & (_dir_col(df, "MACD_Trend") == 1)
    if recipe == "obv_buy":
        return _dir_col(df, "OBV") == 1
    if recipe == "momentum_or_ao_buy":
        return (_dir_col(df, "Momentum") == 1) | (_dir_col(df, "AO") == 1)
    if recipe == "macd_trend_buy":
        return _dir_col(df, "MACD_Trend") == 1
    if recipe == "rsi_not_sell":
        return _dir_col(df, "RSI") != -1
    if recipe == "adx_not_sell":
        return _dir_col(df, "ADX") != -1
    if recipe == "obv_not_sell":
        return _dir_col(df, "OBV") != -1
    raise ValueError(f"unknown recipe: {recipe}")


def attach_confirms(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for flag, spec in RECIPE_BY_FLAG.items():
        out[f"needle_ok_{flag}"] = apply_recipe(out, spec["recipe"])
    for flag, spec in EXCLUDE_BY_FLAG.items():
        out[f"needle_keep_{flag}"] = apply_recipe(out, spec["recipe"])
    return out


def _as_bool(s: pd.Series) -> pd.Series:
    if pd.api.types.is_bool_dtype(s):
        return s.fillna(False)
    if pd.api.types.is_numeric_dtype(s):
        return s.fillna(0).ne(0)
    return s.astype(str).str.lower().isin(("true", "1", "yes"))


def _mean(xs: pd.Series) -> float | None:
    v = pd.to_numeric(xs, errors="coerce")
    v = v[np.isfinite(v)]
    if v.empty:
        return None
    return float(v.mean())


def _hit(xs: pd.Series) -> float | None:
    v = pd.to_numeric(xs, errors="coerce")
    v = v[np.isfinite(v)]
    if v.empty:
        return None
    return float((v > 0).mean())


def pack_flag_stats(
    df: pd.DataFrame,
    flag: str,
    *,
    fwd_col: str = "fwd_5d",
    require_fwd: bool = False,
    ok_col: str | None = None,
    spec: dict[str, str] | None = None,
) -> dict[str, Any]:
    spec = spec or RECIPE_BY_FLAG[flag]
    work = attach_confirms(df) if f"needle_ok_{flag}" not in df.columns else df
    flag_m = _as_bool(work[flag]) if flag in work.columns else pd.Series(False, index=work.index)
    ok_col = ok_col or f"needle_ok_{flag}"
    if ok_col not in work.columns:
        work = attach_confirms(work)
    ok = work[ok_col].astype(bool)
    if require_fwd and fwd_col in work.columns:
        fwd_all = pd.to_numeric(work[fwd_col], errors="coerce")
        finite = np.isfinite(fwd_all.to_numpy())
        flag_m = flag_m & finite
    sub = work.loc[flag_m]
    fwd = sub[fwd_col] if fwd_col in sub.columns else pd.Series(dtype=float)
    ok_sub = sub[ok_col].astype(bool) if not sub.empty else pd.Series(dtype=bool)
    rec: dict[str, Any] = {
        "flag": flag,
        "label": spec["label"],
        "role": spec["role"],
        "recipe": spec["recipe"],
        "recipe_zh": RECIPES[spec["recipe"]],
        "n_flag": int(flag_m.sum()),
        "n_needle_ok": int((flag_m & ok).sum()),
        "n_needle_off": int((flag_m & ~ok).sum()),
        "mean_5d_flag": _mean(fwd),
        "mean_5d_needle_ok": _mean(sub.loc[ok_sub, fwd_col]) if fwd_col in sub.columns else None,
        "mean_5d_needle_off": _mean(sub.loc[~ok_sub, fwd_col]) if fwd_col in sub.columns else None,
        "hit_5d_flag": _hit(fwd),
        "hit_5d_needle_ok": _hit(sub.loc[ok_sub, fwd_col]) if fwd_col in sub.columns else None,
        "hit_5d_needle_off": _hit(sub.loc[~ok_sub, fwd_col]) if fwd_col in sub.columns else None,
        "needle_buy_pct": {},
    }
    for col in NEEDLE_SHOW:
        if sub.empty or col not in sub.columns:
            rec["needle_buy_pct"][col] = None
        else:
            rec["needle_buy_pct"][col] = round(float((_dir_col(sub, col) == 1).mean()), 3)
    return rec


def classify_needles_in_flag(
    df: pd.DataFrame,
    flag: str,
    *,
    fwd_col: str = "fwd_5d",
) -> list[dict[str, Any]]:
    if flag not in df.columns:
        return []
    flag_m = _as_bool(df[flag])
    if fwd_col in df.columns:
        fwd_all = pd.to_numeric(df[fwd_col], errors="coerce")
        flag_m = flag_m & np.isfinite(fwd_all.to_numpy())
    sub = df.loc[flag_m]
    n = int(len(sub))
    rows: list[dict[str, Any]] = []
    for col in ALL_NEEDLES:
        if col not in sub.columns or n == 0:
            continue
        d = _dir_col(sub, col)
        pct_buy = float((d == 1).mean())
        pct_sell = float((d == -1).mean())
        n_buy = int((d == 1).sum())
        n_sell = int((d == -1).sum())
        mean_buy = _mean(sub.loc[d == 1, fwd_col]) if fwd_col in sub.columns else None
        mean_sell = _mean(sub.loc[d == -1, fwd_col]) if fwd_col in sub.columns else None
        mean_keep = _mean(sub.loc[d != -1, fwd_col]) if fwd_col in sub.columns else None
        gap_ex = None
        if mean_keep is not None and mean_sell is not None:
            gap_ex = float(mean_keep - mean_sell)
        role = "noise"
        if pct_buy >= 0.80:
            role = "flag_already"
        elif n_sell >= 30 and gap_ex is not None and gap_ex >= 0.01:
            role = "exclude_sell_helps"
        elif n_sell >= 30 and gap_ex is not None and gap_ex <= -0.01:
            role = "exclude_sell_hurts"
        elif pct_sell >= 0.80:
            role = "flag_opposite"
        elif pct_buy < 0.03:
            role = "tv_buy_never"
        rows.append(
            {
                "flag": flag,
                "needle": col,
                "n": n,
                "pct_buy": round(pct_buy, 3),
                "pct_sell": round(pct_sell, 3),
                "n_buy": n_buy,
                "n_sell": n_sell,
                "mean_5d_buy": mean_buy,
                "mean_5d_sell": mean_sell,
                "mean_5d_keep": mean_keep,
                "gap_exclude_sell": gap_ex,
                "role": role,
            }
        )
    return rows


def summarize_latest(df: pd.DataFrame) -> dict[str, Any]:
    flags: dict[str, Any] = {}
    for flag, spec in RECIPE_BY_FLAG.items():
        if flag not in df.columns:
            continue
        m = _as_bool(df[flag])
        ok_col = f"needle_ok_{flag}"
        names = []
        sub = df.loc[m]
        for _, r in sub.iterrows():
            names.append(
                {
                    "ts_code": str(r.get("ts_code") or ""),
                    "name": str(r.get("name") or STOCK_NAME_MAP.get(str(r.get("ts_code") or ""), "")),
                    "needle_ok": bool(r.get(ok_col, False)),
                    "needle_keep": bool(r.get(f"needle_keep_{flag}", True)),
                    "ADX": str(r.get("ADX") or ""),
                    "MACD_Trend": str(r.get("MACD_Trend") or ""),
                    "RSI": str(r.get("RSI") or ""),
                    "OBV": str(r.get("OBV") or ""),
                    "Momentum": str(r.get("Momentum") or ""),
                }
            )
        keep_col = f"needle_keep_{flag}"
        n_keep = (
            int((m & df[keep_col].astype(bool)).sum())
            if keep_col in df.columns
            else int(m.sum())
        )
        flags[flag] = {
            "label": spec["label"],
            "role": spec["role"],
            "recipe_zh": RECIPES[spec["recipe"]],
            "n": int(m.sum()),
            "n_needle_ok": int((m & df[ok_col].astype(bool)).sum()) if ok_col in df.columns else 0,
            "n_keep": n_keep,
            "exclude_zh": RECIPES.get((EXCLUDE_BY_FLAG.get(flag) or {}).get("recipe") or "", ""),
            "names": names,
        }
    return {
        "writes_main_chain": False,
        "audit_only": True,
        "flags": flags,
    }


def _yyyymmdd(s: str | None) -> str:
    if not s:
        return datetime.now().strftime("%Y%m%d")
    return str(s).replace("-", "").replace("/", "")[:8]


def _iso(d: str) -> str:
    d = _yyyymmdd(d)
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}"


def _norm_date(s: Any) -> str:
    t = pd.Timestamp(str(s)[:10])
    return t.strftime("%Y-%m-%d")


def latest_trade_date(prefer: str | None = None) -> str:
    if prefer:
        return _yyyymmdd(prefer)
    if ALL_PATH.is_file():
        df = pd.read_csv(ALL_PATH, usecols=["trade_date"])
        if not df.empty:
            return _yyyymmdd(str(df["trade_date"].iloc[0]))
    return datetime.now().strftime("%Y%m%d")


def _load_tech(asof: str) -> pd.DataFrame:
    path = TECH_DIR / f"technicals_{_yyyymmdd(asof)}.csv"
    if not path.is_file():
        return pd.DataFrame()
    df = pd.read_csv(path)
    keep = [c for c in TECH_KEEP if c in df.columns]
    df = df[keep].copy()
    df["ts_code"] = df["ts_code"].astype(str).str.upper()
    df["trade_date"] = df["trade_date"].map(_norm_date)
    return df


def _load_all(asof: str) -> pd.DataFrame:
    if not ALL_PATH.is_file():
        return pd.DataFrame()
    df = pd.read_csv(ALL_PATH)
    df["ts_code"] = df["ts_code"].astype(str).str.upper()
    df["_d"] = df["trade_date"].map(_norm_date)
    day = df.loc[df["_d"] == _iso(asof)].copy()
    return day


def join_latest(all_df: pd.DataFrame, tech_df: pd.DataFrame) -> pd.DataFrame:
    flags = [c for c in FLAG_COLS if c in all_df.columns]
    extra = [c for c in ("lg3", "lg_consec", "name", "ts_code") if c in all_df.columns]
    left = all_df[list(dict.fromkeys(["ts_code"] + extra + flags))].copy()
    left["ts_code"] = left["ts_code"].astype(str).str.upper()
    right = tech_df.copy()
    right["ts_code"] = right["ts_code"].astype(str).str.upper()
    drop_name = "name" in right.columns and "name" in left.columns
    if drop_name:
        right = right.drop(columns=["name"])
    merged = left.merge(right, on="ts_code", how="inner")
    return attach_confirms(merged)


def _load_enriched() -> pd.DataFrame:
    header = pd.read_csv(ENRICHED, nrows=0)
    cols = [c for c in ENRICHED_USE if c in header.columns]
    df = pd.read_csv(ENRICHED, usecols=cols)
    df["ts_code"] = df["ts_code"].astype(str).str.upper()
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    return df


def _tech_snapshot_dates() -> list[str]:
    out = []
    for p in sorted(TECH_DIR.glob("technicals_????????.csv")):
        key = p.stem.replace("technicals_", "")
        if len(key) == 8 and key.isdigit():
            out.append(key)
    return out


def _concat_technicals(dates: list[str]) -> pd.DataFrame:
    frames = []
    for d in dates:
        path = TECH_DIR / f"technicals_{d}.csv"
        df = pd.read_csv(path, usecols=lambda c: c in set(TECH_KEEP))
        df["ts_code"] = df["ts_code"].astype(str).str.upper()
        df["trade_date"] = df["trade_date"].map(_norm_date)
        frames.append(df)
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)


def flags_on_panel(prices: pd.DataFrame) -> pd.DataFrame:
    as_of = pd.Timestamp(prices["trade_date"].max())
    panel = _prep_prices(prices, as_of)
    flags = compute_stage_flag_frame(panel)
    out = pd.concat(
        [panel[["ts_code", "trade_date"]].reset_index(drop=True), flags.reset_index(drop=True)],
        axis=1,
    )
    out["ts_code"] = out["ts_code"].astype(str).str.upper()
    out["trade_date"] = pd.to_datetime(out["trade_date"]).dt.strftime("%Y-%m-%d")
    return out


def build_history_frame(prices: pd.DataFrame, tech: pd.DataFrame) -> pd.DataFrame:
    """旗 × 针 × fwd_5d。不改 score_v3。"""
    px = prices.copy()
    px["ts_code"] = px["ts_code"].astype(str).str.upper()
    px = px.sort_values(["ts_code", "trade_date"])
    g = px.groupby("ts_code", sort=False)
    px["fwd_5d"] = g["close"].shift(-5) / px["close"] - 1.0
    fwd = px[["ts_code", "trade_date", "close"]].copy()
    fwd["trade_date"] = pd.to_datetime(fwd["trade_date"]).dt.strftime("%Y-%m-%d")
    fwd["fwd_5d"] = px["fwd_5d"].to_numpy()
    flagged = flags_on_panel(prices)
    joined = tech.merge(flagged, on=["ts_code", "trade_date"], how="inner")
    joined = joined.merge(fwd, on=["ts_code", "trade_date"], how="left")
    return attach_confirms(joined)


def historical_contrast(prices: pd.DataFrame, tech: pd.DataFrame) -> dict[str, Any]:
    joined = build_history_frame(prices, tech)
    and_rows = [pack_flag_stats(joined, flag, require_fwd=True) for flag in RECIPE_BY_FLAG]
    exclude_rows = [
        pack_flag_stats(
            joined,
            flag,
            require_fwd=True,
            ok_col=f"needle_keep_{flag}",
            spec=EXCLUDE_BY_FLAG[flag],
        )
        for flag in EXCLUDE_BY_FLAG
    ]
    roles: dict[str, list[dict[str, Any]]] = {}
    for flag in ("v3_lead_setup", "v3_prewave_setup", "v3_washout_setup", "v3_accel_setup"):
        roles[flag] = classify_needles_in_flag(joined, flag)
    return {"and": and_rows, "exclude": exclude_rows, "roles": roles}


def _pct(x: float | None) -> str:
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "—"
    return f"{x * 100:.1f}%"


def _mean_zh(x: float | None) -> str:
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "—"
    return f"{x * 100:+.2f}%"


def render_markdown(payload: dict[str, Any]) -> str:
    asof = payload.get("asof") or ""
    err = payload.get("error")
    if err:
        return (
            f"## 旗 × 针对照（audit-only）\n\n"
            f"> 数据日 **{asof}** ｜ **不写回 score_v3**\n\n"
            f"> 未生成对照：{err}\n"
        )
    lines = [
        "## 旗 × 针对照（audit-only）",
        "",
        f"> 数据日 **{asof}** ｜ 旗内排除为本轮 ｜ AND 买只作对照 ｜ **不写回 score_v3** ｜ 不是买单",
        "",
        "排除：缩量丢掉 RSI 卖（超买）；浪前丢掉 ADX 卖（空头趋势，盘整留下）；洗盘丢掉 OBV 卖。"
        "TV 的 RSI/KDJ「买」是超卖，ADX「买」是趋势已起，和这两个旗拧着，所以 AND 买会全灭。",
        "",
        "### 当日：旗内排除（留下的才看）",
        "",
        "| 旗 | n | 留下 | 排除规则 | 被丢掉 |",
        "|---|---:|---:|---|---|",
    ]
    latest = payload.get("latest") or {}
    for flag, spec in EXCLUDE_BY_FLAG.items():
        block = (latest.get("flags") or {}).get(flag) or {}
        names = block.get("names") or []
        kept = [r["name"] for r in names if r.get("needle_keep")]
        dropped = [r["name"] for r in names if not r.get("needle_keep")]
        lines.append(
            f"| {spec['label']} | {block.get('n', 0)} | {block.get('n_keep', 0)} | "
            f"{RECIPES[spec['recipe']]} | {'、'.join(dropped[:6]) or '—'} |"
        )
    lines += [
        "",
        "### 当日：旧 AND 买（对照）",
        "",
        "| 旗 | n | AND过 | 配方 |",
        "|---|---:|---:|---|",
    ]
    for flag, spec in RECIPE_BY_FLAG.items():
        if spec["role"] == "contrary":
            continue
        block = (latest.get("flags") or {}).get(flag) or {}
        lines.append(
            f"| {spec['label']} | {block.get('n', 0)} | {block.get('n_needle_ok', 0)} | "
            f"{RECIPES[spec['recipe']]} |"
        )
    hist_pack = payload.get("history") or {}
    if isinstance(hist_pack, list):
        hist_pack = {"and": hist_pack, "exclude": [], "roles": {}}
    hist_ex = hist_pack.get("exclude") or []
    if hist_ex:
        lines += [
            "",
            "### 历史 5d：旗内排除（已到期）",
            "",
            "| 旗 | n旗 | n留下 | 旗5d | 留下5d | 丢掉5d | 留下命中 |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
        for rec in hist_ex:
            lines.append(
                f"| {rec.get('label')} | {rec.get('n_flag', 0)} | {rec.get('n_needle_ok', 0)} | "
                f"{_mean_zh(rec.get('mean_5d_flag'))} | {_mean_zh(rec.get('mean_5d_needle_ok'))} | "
                f"{_mean_zh(rec.get('mean_5d_needle_off'))} | {_pct(rec.get('hit_5d_needle_ok'))} |"
            )
    hist = hist_pack.get("and") or []
    if hist:
        lines += [
            "",
            "### 历史 5d：旧 AND 买（对照）",
            "",
            "| 旗 | n旗 | n过 | 旗5d | 过5d | 不过5d |",
            "|---|---:|---:|---:|---:|---:|",
        ]
        for rec in hist:
            if rec.get("role") == "contrary":
                continue
            lines.append(
                f"| {rec.get('label')} | {rec.get('n_flag', 0)} | {rec.get('n_needle_ok', 0)} | "
                f"{_mean_zh(rec.get('mean_5d_flag'))} | {_mean_zh(rec.get('mean_5d_needle_ok'))} | "
                f"{_mean_zh(rec.get('mean_5d_needle_off'))} |"
            )
    roles = hist_pack.get("roles") or {}
    role_zh = {
        "flag_already": "跟着旗亮，滤不掉",
        "flag_opposite": "旗亮针在卖",
        "tv_buy_never": "TV买打不到（超卖/金叉太稀）",
        "exclude_sell_helps": "丢掉卖有正差",
        "exclude_sell_hurts": "丢掉卖有负差",
        "noise": "旗内分不开",
    }
    if roles:
        lines += [
            "",
            "### 针在旗里是什么角色（不是废了）",
            "",
            "| 旗 | 针 | 买% | 卖% | 丢掉卖的5d差 | 角色 |",
            "|---|---|---:|---:|---:|---|",
        ]
        flag_label = {k: v["label"] for k, v in RECIPE_BY_FLAG.items()}
        for flag, rows in roles.items():
            for rec in rows:
                if rec.get("role") == "noise" and rec.get("needle") not in NEEDLE_SHOW:
                    continue
                gap = rec.get("gap_exclude_sell")
                lines.append(
                    f"| {flag_label.get(flag, flag)} | {rec.get('needle')} | "
                    f"{_pct(rec.get('pct_buy'))} | {_pct(rec.get('pct_sell'))} | "
                    f"{_mean_zh(gap)} | {role_zh.get(rec.get('role'), rec.get('role'))} |"
                )
        lines += [
            "",
            "历史旗由 enriched 重算。n 只计 5d 已到期。样本不足 30 的排除差不当时点。",
        ]
    if payload.get("history_error"):
        lines += ["", f"> 历史对照失败：{payload['history_error']}。当日表仍有效。"]
    lines += [
        "",
        "> 本透镜不改扫描过滤、不改 monday_e_plan、不写 score_v3。",
        "",
    ]
    return "\n".join(lines)


def run(*, asof: str | None = None, with_history: bool = True) -> dict[str, Any]:
    d = latest_trade_date(asof)
    all_df = _load_all(d)
    tech = _load_tech(d)
    if all_df.empty or tech.empty:
        payload = {
            "asof": _iso(d),
            "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
            "writes_main_chain": False,
            "audit_only": True,
            "error": "缺 signal_demo_all 或 technicals 快照",
            "latest": {"writes_main_chain": False, "flags": {}},
            "history": {"and": [], "exclude": [], "roles": {}},
        }
        _write(payload)
        return payload

    if "v3_prewave_hard" not in all_df.columns and ENRICHED.is_file():
        px = pd.read_csv(
            ENRICHED,
            usecols=lambda c: c in set(ENRICHED_USE) and c != "score_v3_reversal",
        )
        tagged = tag_lead_flags(all_df, px, pd.Timestamp(_iso(d)))
        all_df = all_df.copy()
        all_df["v3_prewave_hard"] = tagged["v3_prewave_hard"].to_numpy()

    joined = join_latest(all_df, tech)
    latest = summarize_latest(joined)
    history: dict[str, Any] = {"and": [], "exclude": [], "roles": {}}
    hist_error = None
    if with_history and ENRICHED.is_file():
        try:
            dates = _tech_snapshot_dates()
            tech_all = _concat_technicals(dates)
            prices = _load_enriched()
            history = historical_contrast(prices, tech_all)
        except Exception as exc:
            hist_error = f"{type(exc).__name__}: {exc}"
            print(f"[旗×针] 历史对照失败（当日表仍写）：{hist_error}")
            history = {"and": [], "exclude": [], "roles": {}}

    payload = {
        "asof": _iso(d),
        "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "writes_main_chain": False,
        "audit_only": True,
        "latest": latest,
        "history": history,
    }
    if hist_error:
        payload["history_error"] = hist_error
    _write(payload)
    return payload


def _write(payload: dict[str, Any]) -> None:
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    OUT_MD.write_text(render_markdown(payload), encoding="utf-8")


def format_recap_section(as_of: str | None = None) -> str:
    want = _iso(_yyyymmdd(as_of) if as_of else latest_trade_date())
    try:
        if OUT_JSON.is_file():
            payload = json.loads(OUT_JSON.read_text(encoding="utf-8"))
            if payload.get("asof") == want and not payload.get("error"):
                return render_markdown(payload)
        return render_markdown(run(asof=_yyyymmdd(as_of) if as_of else None))
    except Exception as exc:
        return (
            "## 旗 × 针对照（audit-only）\n\n"
            f"> 生成失败：{exc}。可手动运行 `python flag_needle_lens.py`。\n"
        )


def main() -> None:
    p = argparse.ArgumentParser(description="旗×针对照（不改 score_v3）")
    p.add_argument("--date", default=None, help="YYYYMMDD")
    p.add_argument("--section", action="store_true")
    p.add_argument("--no-history", action="store_true")
    args = p.parse_args()
    if args.section:
        print(format_recap_section(args.date))
        return
    payload = run(asof=args.date, with_history=not args.no_history)
    print(render_markdown(payload))
    print(f"wrote {OUT_MD}")


if __name__ == "__main__":
    main()
