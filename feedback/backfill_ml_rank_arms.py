# -*- coding: utf-8 -*-
"""
只回填 Paper AB 的 ML 臂（不重跑其它 experiment arm）。

臂：
  experiment_ml_rank         — 纯 score_ml eligible TopN（always 满员）
  experiment_ml_rank_gated   — 同上，但主线闸不过则空仓
  experiment_v3_ml           — 0.75×rank(score_v3) + 0.25×score_ml

用法：
  python feedback/backfill_ml_rank_arms.py --last-n 1
  python feedback/backfill_ml_rank_arms.py --last-n 5 --force
  python feedback/backfill_ml_rank_arms.py --allow-lookahead-backfill

说明：
  - 默认拒绝全量历史回填（单一最新模型扫全部历史日 = 前视偏差）
  - 只回填 reco_date > 模型 train_end 的日期；更早须 --allow-lookahead-backfill
  - 若 output/paper_ab_*.csv 缺失，默认从 output/_archive/root 恢复最新一份
  - 若仍无历史且给了 --last-n，则按行情日历种子最近 N 日（仅写 ML 列）
  - 同日 soft_risk_off_skip 时 ML 臂空仓（与 baseline 同闸）
"""

from __future__ import annotations

import argparse
import shutil
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from feedback.ml_rank_model import attach_score_ml, load_bundle  # noqa: E402
from feedback.paper_ab_engine import (  # noqa: E402
    DAILY_COLUMNS,
    DAILY_CSV,
    MISS_COLUMNS,
    MISS_CSV,
    ML_RANK_ARMS,
    OUTPUT_DIR,
    PICK_COLUMNS,
    ml_model_train_end,
    ml_row_is_void,
    stamp_ml_lookahead_void,
    write_ml_void_notice,
    PICKS_CSV,
    TOP_N,
    _eligible_mask,
    _forward_returns,
    _load_csv,
    _load_prices,
    _macd_trend_scores_for_day,
    _oracle_codes,
    _pick_rows,
    _tag_miss,
    pick_ml_rank_top,
)
from live_primary_picks import prepare_scored_snapshot, select_live_execution_topn  # noqa: E402
from scoring import (  # noqa: E402
    apply_live_primary_overlays,
    attach_macd_trend_blend,
    score_cross_section,
    set_market_stance,
)
from universe import CANDIDATE_TS_CODES, attach_stock_names  # noqa: E402

ARCHIVE_ROOT = OUTPUT_DIR / "_archive" / "root"


def _best_archive(prefix: str) -> Path | None:
    """按文件大小选最大归档（历史天数通常更多）；同大小取较新 mtime。"""
    if not ARCHIVE_ROOT.is_dir():
        return None
    cands = [p for p in ARCHIVE_ROOT.glob(f"{prefix}*.csv") if p.stat().st_size > 0]
    if not cands:
        return None
    cands.sort(key=lambda p: (p.stat().st_size, p.stat().st_mtime))
    return cands[-1]


def ensure_paper_ab_csvs(*, restore_archive: bool = True, force_restore: bool = False) -> bool:
    need = [
        (PICKS_CSV, "paper_ab_picks"),
        (DAILY_CSV, "paper_ab_daily"),
        (MISS_CSV, "paper_ab_miss_detail"),
    ]
    if (
        (not force_restore)
        and all(dst.is_file() and dst.stat().st_size > 0 for dst, _ in need)
    ):
        return True
    if not restore_archive and not force_restore:
        return PICKS_CSV.is_file() and PICKS_CSV.stat().st_size > 0
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    for dst, prefix in need:
        if (not force_restore) and dst.is_file() and dst.stat().st_size > 0:
            continue
        src = _best_archive(prefix)
        if src is None:
            print(f"paper_ab 归档缺失: {prefix}*.csv")
            continue
        shutil.copy2(src, dst)
        print(f"已从归档恢复 {dst.name} ← {src.name} ({src.stat().st_size // 1024}KB)")
    return PICKS_CSV.is_file() and PICKS_CSV.stat().st_size > 0


def _ml_daily_patch(
    *,
    b_codes: set[str],
    code_sets: dict[str, set[str]],
    fwd_map: dict[str, dict[str, float]],
    oracle3: set[str],
    miss_rows: list[dict],
) -> dict:
    def _avg(codes: set[str], key: str) -> float:
        vals = [fwd_map[c][key] for c in codes if c in fwd_map and pd.notna(fwd_map[c].get(key))]
        return float(np.mean(vals)) if vals else np.nan

    def _hit(codes: set[str], key: str) -> float:
        vals = [fwd_map[c][key] for c in codes if c in fwd_map and pd.notna(fwd_map[c].get(key))]
        return float(np.mean([v > 0 for v in vals])) if vals else np.nan

    def _top_miss_reason(arm: str) -> str:
        miss_a = [r for r in miss_rows if r["arm"] == arm and r["kind"] == "miss_oracle"]
        cnt = Counter(t for r in miss_a for t in str(r.get("reason_tags") or "").split(",") if t)
        return cnt.most_common(1)[0][0] if cnt else ""

    patch: dict = {}
    for arm in ML_RANK_ARMS:
        codes = code_sets.get(arm, set())
        patch[f"top10_overlap_baseline_{arm}"] = len(b_codes & codes)
        patch[f"{arm}_only"] = ",".join(sorted(codes - b_codes))
        patch[f"pick_avg_1d_{arm}"] = _avg(codes, "ret_1d")
        patch[f"pick_hit_1d_{arm}"] = _hit(codes, "ret_1d")
        patch[f"pick_avg_5d_{arm}"] = _avg(codes, "ret_5d")
        patch[f"pick_hit_5d_{arm}"] = _hit(codes, "ret_5d")
        patch[f"pick_avg_10d_{arm}"] = _avg(codes, "ret_10d")
        patch[f"pick_hit_10d_{arm}"] = _hit(codes, "ret_10d")
        patch[f"overlap_oracle3_{arm}"] = len(codes & oracle3)
        patch[f"pick_avg_3d_{arm}"] = _avg(codes, "ret_3d")
        patch[f"n_miss_{arm}"] = len(oracle3 - codes)
        patch[f"top_miss_reason_{arm}"] = _top_miss_reason(arm)
    return patch


def process_day_ml_arms(
    prices: pd.DataFrame,
    reco_date: pd.Timestamp,
    *,
    bundle,
    baseline_codes: set[str] | None = None,
) -> tuple[list[dict], dict, list[dict]]:
    """只打分 baseline 闸门 + ML 两臂。"""
    day = prices[prices["trade_date"] == reco_date]
    day = day[day["ts_code"].isin(CANDIDATE_TS_CODES)]
    day = day.drop_duplicates(subset=["ts_code"], keep="last")
    if len(day) < 50:
        return [], {}, []

    # 去重后的行情，避免 fwd/reindex 因重复 (ts_code, trade_date) 炸
    prices_u = prices.drop_duplicates(subset=["ts_code", "trade_date"], keep="last")

    df_day = prepare_scored_snapshot(prices_u, reco_date, day)
    df_day = df_day.drop_duplicates(subset=["ts_code"], keep="last")
    macd_map = _macd_trend_scores_for_day(prices_u, reco_date)
    try:
        base = attach_stock_names(score_cross_section(df_day))
        base = base.drop_duplicates(subset=["ts_code"], keep="last")
        base = attach_macd_trend_blend(base, macd_map)
        base = apply_live_primary_overlays(base, prices_u, reco_date, macd_scores=macd_map)
        base = base.drop_duplicates(subset=["ts_code"], keep="last")
        ml = attach_score_ml(base, prices_u, reco_date, bundle=bundle)
        ml = ml.drop_duplicates(subset=["ts_code"], keep="last")
    finally:
        set_market_stance(None)

    live_pick = select_live_execution_topn(base, prices_u, reco_date, default_top_n=TOP_N)
    skipped = live_pick.selection_mode == "soft_risk_off_skip"
    exp_n = int(live_pick.risk.top_n) if not skipped else 0

    if baseline_codes is None:
        b_codes = set(live_pick.top["ts_code"].astype(str)) if not live_pick.top.empty else set()
        if skipped:
            b_codes = set()
    else:
        b_codes = set(baseline_codes)

    tops: dict[str, pd.DataFrame] = {}
    for arm in ML_RANK_ARMS:
        if skipped or exp_n <= 0:
            tops[arm] = ml.iloc[0:0].copy()
        else:
            tops[arm] = pick_ml_rank_top(arm, ml, exp_n)

    elig = base[_eligible_mask(base)].copy()
    if "score_ml" in ml.columns:
        elig = elig.drop(columns=["score_ml", "score_v3_ml"], errors="ignore").merge(
            ml[["ts_code", "score_ml", "score_v3_ml"]], on="ts_code", how="left"
        )
    code_sets = {
        arm: set(tops[arm]["ts_code"].astype(str)) for arm in ML_RANK_ARMS if not tops[arm].empty
    }
    union_codes = set(elig["ts_code"].astype(str)) | b_codes
    for s in code_sets.values():
        union_codes |= s
    all_codes = sorted(union_codes)
    fwd_map = _forward_returns(prices_u, reco_date, all_codes) if all_codes else {}
    fwd3 = {
        c: fwd_map[c]["ret_3d"]
        for c in all_codes
        if c in fwd_map and pd.notna(fwd_map[c].get("ret_3d"))
    }
    oracle3 = _oracle_codes(elig, fwd3)
    oracle5 = _oracle_codes(
        elig,
        {
            c: fwd_map[c]["ret_5d"]
            for c in all_codes
            if c in fwd_map and pd.notna(fwd_map[c].get("ret_5d"))
        },
    )

    picks: list[dict] = []
    for arm in ML_RANK_ARMS:
        if tops[arm].empty:
            continue
        picks.extend(_pick_rows(reco_date, arm, tops[arm], fwd_map, oracle3, oracle5))

    miss_rows: list[dict] = []
    for arm in ML_RANK_ARMS:
        picked = code_sets.get(arm, set())
        for code in oracle3 - picked:
            row = elig[elig["ts_code"] == code]
            if row.empty:
                continue
            rs = row.iloc[0]
            rank_score = rs.get("score_ml") if arm != "experiment_v3_ml" else rs.get("score_v3_ml")
            miss_rows.append(
                {
                    "reco_date": reco_date.strftime("%Y-%m-%d"),
                    "arm": arm,
                    "kind": "miss_oracle",
                    "ts_code": code,
                    "name": rs.get("name", ""),
                    "fwd_ret_3d": fwd3.get(code, np.nan),
                    "rank_score": rank_score,
                    "score_v2": rs.get("score_v2"),
                    "ret_60d": rs.get("ret_60d"),
                    "ret_20d": rs.get("ret_20d"),
                    "score_pullback_20": rs.get("score_pullback_20"),
                    "score_trend_60": rs.get("score_trend_60"),
                    "score_eligible_rank": rs.get("score_eligible_rank"),
                    "cta_sharpe": rs.get("cta_sharpe"),
                    "reason_tags": ",".join(_tag_miss(rs, elig)),
                }
            )

    patch = _ml_daily_patch(
        b_codes=b_codes,
        code_sets=code_sets,
        fwd_map=fwd_map,
        oracle3=oracle3,
        miss_rows=miss_rows,
    )
    return picks, patch, miss_rows


FULL_HISTORY_REFUSED = (
    "拒绝全量 ML 臂回填：单一最新模型扫全部历史日含前视偏差。"
    "日链请用 --last-n 1；覆盖 train_end 之前须 --allow-lookahead-backfill（数字仍作废）。"
)


def backfill_ml_rank_arms(
    *,
    last_n: int | None = None,
    force: bool = False,
    restore_archive: bool = True,
    force_restore: bool = False,
    progress_every: int = 5,
    allow_lookahead_backfill: bool = False,
) -> int:
    if last_n is None and not allow_lookahead_backfill:
        print(FULL_HISTORY_REFUSED)
        return 0

    has_hist = ensure_paper_ab_csvs(
        restore_archive=restore_archive, force_restore=force_restore
    )
    prices = _load_prices()
    if prices.empty:
        print("缺少因子面板，跳过 ml backfill")
        return 0

    bundle = load_bundle()
    if bundle is None:
        print("缺少 ML 模型：先跑 python feedback/train_ml_rank_model.py")
        return 0

    picks_df = _load_csv(PICKS_CSV, PICK_COLUMNS)
    daily_df = _load_csv(DAILY_CSV, DAILY_COLUMNS)
    miss_df = _load_csv(MISS_CSV, MISS_COLUMNS)
    for col in DAILY_COLUMNS:
        if col not in daily_df.columns:
            daily_df[col] = np.nan

    baseline_by_date: dict[str, set[str]] = {}
    if picks_df.empty:
        if not last_n:
            print("paper_ab picks 为空：请加 --last-n，或先恢复/跑通 paper_ab")
            return 0
        dates = sorted(prices["trade_date"].unique())[-last_n:]
        date_list = [pd.Timestamp(d) for d in dates]
        print(f"paper_ab picks 为空：按行情日历种子 {len(date_list)} 日 ML 臂", flush=True)
    else:
        if not has_hist:
            print("警告：历史文件不完整，继续用已恢复/空表")
        picks_df["reco_date"] = pd.to_datetime(
            picks_df["reco_date"], format="mixed", errors="coerce"
        )
        picks_df = picks_df.dropna(subset=["reco_date"])
        dates = sorted(picks_df["reco_date"].unique())
        if last_n:
            dates = dates[-last_n:]
        date_list = [pd.Timestamp(d) for d in dates]
        for d in date_list:
            key = d.strftime("%Y-%m-%d")
            baseline_by_date[key] = set(
                picks_df.loc[
                    (picks_df["reco_date"] == d) & (picks_df["arm"] == "baseline"),
                    "ts_code",
                ].astype(str)
            )

    train_end = bundle.train_end or ml_model_train_end()
    if not allow_lookahead_backfill:
        before = len(date_list)
        date_list = [d for d in date_list if not ml_row_is_void(d, train_end)]
        skipped_void = before - len(date_list)
        if skipped_void:
            print(
                f"跳过 {skipped_void} 日（reco_date ≤ train_end={train_end}，前视偏差）",
                flush=True,
            )
        if not date_list:
            print("无 train_end 之后的日期可回填（OOS）")
            return 0

    print(
        f"ml_rank 补录：{len(date_list)} 日 | force={force} | backend={bundle.backend}"
        f" | train_end={train_end} | lookahead={allow_lookahead_backfill}",
        flush=True,
    )
    updated = 0
    skipped_have = 0
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    for i, reco_date in enumerate(date_list, 1):
        key = reco_date.strftime("%Y-%m-%d")
        if not picks_df.empty:
            have = set(
                picks_df.loc[picks_df["reco_date"] == reco_date, "arm"].astype(str).unique()
            )
            if (not force) and all(a in have for a in ML_RANK_ARMS):
                skipped_have += 1
                continue

        b_codes = baseline_by_date.get(key)
        try:
            picks, patch, miss = process_day_ml_arms(
                prices,
                reco_date,
                bundle=bundle,
                baseline_codes=b_codes if b_codes is not None else None,
            )
        except Exception as exc:
            print(f"  ml backfill {key} 失败: {exc}", flush=True)
            continue

        if not picks_df.empty:
            picks_df = picks_df[
                ~((picks_df["reco_date"] == reco_date) & (picks_df["arm"].isin(ML_RANK_ARMS)))
            ]
        if picks:
            picks_df = pd.concat([picks_df, pd.DataFrame(picks)], ignore_index=True)

        if not daily_df.empty and key in daily_df["reco_date"].astype(str).values:
            idx = daily_df.index[daily_df["reco_date"].astype(str) == key][0]
            for k, v in patch.items():
                if k not in daily_df.columns:
                    daily_df[k] = pd.Series([pd.NA] * len(daily_df), dtype="object")
                # 字符串列（*_only / top_miss_reason_*）避免写入 float 列告警
                if isinstance(v, str) or k.endswith("_only") or k.startswith("top_miss_reason_"):
                    daily_df[k] = daily_df[k].astype("object")
                    daily_df.at[idx, k] = v
                else:
                    daily_df.at[idx, k] = np.nan if (isinstance(v, float) and pd.isna(v)) else v
        else:
            row = {"reco_date": key, **{c: np.nan for c in DAILY_COLUMNS if c != "reco_date"}}
            row.update(patch)
            daily_df = pd.concat([daily_df, pd.DataFrame([row])], ignore_index=True)

        if not miss_df.empty and "reco_date" in miss_df.columns and "arm" in miss_df.columns:
            miss_df = miss_df[
                ~((miss_df["reco_date"].astype(str) == key) & (miss_df["arm"].isin(ML_RANK_ARMS)))
            ]
        if miss:
            miss_df = pd.concat([miss_df, pd.DataFrame(miss)], ignore_index=True)
            for c in MISS_COLUMNS:
                if c not in miss_df.columns:
                    miss_df[c] = np.nan

        updated += 1
        if updated == 1 or i % progress_every == 0 or i == len(date_list):
            picks_df.to_csv(PICKS_CSV, index=False, encoding="utf-8-sig")
            daily_df.to_csv(DAILY_CSV, index=False, encoding="utf-8-sig")
            miss_df.to_csv(MISS_CSV, index=False, encoding="utf-8-sig")
            print(
                f"  ml backfill 进度 {i}/{len(date_list)}，已更新 {updated} 日"
                f"（跳过已有 {skipped_have}）",
                flush=True,
            )

    if updated:
        if not daily_df.empty and "reco_date" in daily_df.columns:
            daily_df = stamp_ml_lookahead_void(daily_df, train_end)
            write_ml_void_notice(
                n_void=int(daily_df.get("ml_arms_lookahead_void", pd.Series(dtype=int)).sum())
                if "ml_arms_lookahead_void" in daily_df.columns
                else None,
                n_rows=len(daily_df),
            )
        picks_df.to_csv(PICKS_CSV, index=False, encoding="utf-8-sig")
        daily_df.to_csv(DAILY_CSV, index=False, encoding="utf-8-sig")
        miss_df.to_csv(MISS_CSV, index=False, encoding="utf-8-sig")
    print(
        f"paper_ab ML 臂补录完成：更新 {updated} 日，跳过已有 {skipped_have}",
        flush=True,
    )
    print(f"  picks → {PICKS_CSV}")
    print(f"  daily → {DAILY_CSV}")
    return updated


def main() -> int:
    parser = argparse.ArgumentParser(description="只回填 paper_ab ML 两臂")
    parser.add_argument("--last-n", type=int, default=None, help="仅最近 N 个已记录日（无历史时按行情日历）。缺省且无 --allow-lookahead-backfill 则拒绝全量回填")
    parser.add_argument("--force", action="store_true", help="覆盖已有 ML 臂")
    parser.add_argument(
        "--allow-lookahead-backfill",
        action="store_true",
        help="允许用当前模型回填 train_end 之前的日期（数字打作废标记，不得用于晋升）",
    )
    parser.add_argument("--no-restore-archive", action="store_true", help="不从 _archive 恢复")
    parser.add_argument(
        "--force-restore",
        action="store_true",
        help="强制用归档中体积最大的 paper_ab 覆盖当前 output",
    )
    parser.add_argument("--progress-every", type=int, default=5)
    args = parser.parse_args()
    backfill_ml_rank_arms(
        last_n=args.last_n,
        force=args.force,
        restore_archive=not args.no_restore_archive,
        force_restore=args.force_restore,
        progress_every=args.progress_every,
        allow_lookahead_backfill=args.allow_lookahead_backfill,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
