# -*- coding: utf-8 -*-
"""PMT score v4.0 production primary.

v4 is a dynamic cross-sectional allocation, not a fixed factor formula:

    score_v4 = sum_i w_i(t) * pct_rank(component_i)

Components are v2, v3 math, and two slow-factor composites.  Weights are
re-estimated quarterly from trailing rank ICs with a softmax transform and a
25% equal-weight prior.  The active weights live in
``output/v4_research/v4_active_weights.json``.

The static helpers below remain for research/ablation.
``attach_live_v4_score`` attaches the v4 raw column. Since 2026-11-08 the
canonical PRIMARY columns are ``score_v4`` / ``rank_today_v4``.
``promote_v4_to_primary`` finalizes the v4 primary when intra-day gates pass
(env ``POLARIS_PRIMARY_V4``, default on); ``POLARIS_PRIMARY_V4=0`` or a gate
failure writes the v3.7 legacy value into ``score_v4``. The v3.7 score stays
in ``score_v3`` and is mirrored to ``score_v3_legacy``.

Note: the ``V3_W_*`` weights are not v4 outer weights. They build the
``score_v3`` component, which still enters v4 with roughly 6.8% weight and is
the 100% rollback value.
"""

from __future__ import annotations

import json
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
DEFAULT_VALUATION = ROOT / "output" / "valuation_daily.csv"
DEFAULT_FUND_HISTORY = ROOT / "output" / "fundamental_history_panel.csv"
DEFAULT_ACTIVE_WEIGHTS = ROOT / "output" / "v4_research" / "v4_active_weights.json"

V4_CORE_WEIGHT = 0.50
V4_MAX_VALUATION_STALENESS_DAYS = 10
V4_MAX_WEIGHT_GRACE_DAYS = 30
V4_FACTORS = (
    ("v4_ma20_slope_5", -1),
    ("v4_grossprofit_margin_delta", 1),
    ("v4_log_amount_20d", -1),
    ("v4_bp", 1),
)
V4_FACTOR_COLUMNS = tuple(name for name, _ in V4_FACTORS)
V4_SLOW_FORMULAS = {
    "score_slow_ma20": V4_FACTORS,
    "score_slow_ao": (
        ("v4_ao_5_34", -1),
        ("v4_grossprofit_margin_delta", 1),
        ("v4_log_amount_20d", -1),
        ("v4_bp", 1),
    ),
}
V4_ALL_FACTOR_COLUMNS = tuple(
    dict.fromkeys(column for formula in V4_SLOW_FORMULAS.values() for column, _ in formula)
)
V4_COMPONENTS = ("score_v2", "score_v3", "score_slow_ma20", "score_slow_ao")
V4_DEFAULT_WEIGHTS = {
    "score_v2": 0.25,
    "score_v3": 0.25,
    "score_slow_ma20": 0.25,
    "score_slow_ao": 0.25,
}


def _pct_rank(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").rank(pct=True, method="average")


def build_v4_factor_composite(sub: pd.DataFrame) -> pd.Series:
    """Cross-sectional, family-neutral slow-factor composite in [0, 1]."""
    if sub.empty:
        return pd.Series(dtype=float)
    oriented: list[pd.Series] = []
    for column, direction in V4_FACTORS:
        if column not in sub.columns or not sub[column].notna().any():
            continue
        rank = _pct_rank(sub[column])
        oriented.append(rank if direction > 0 else 1.0 - rank)
    if not oriented:
        return pd.Series(np.nan, index=sub.index, dtype=float)
    return pd.concat(oriented, axis=1).fillna(0.5).mean(axis=1).clip(0.0, 1.0)


def build_v4_score(sub: pd.DataFrame, *, core_weight: float = V4_CORE_WEIGHT) -> pd.Series:
    """Blend the v2 trend/vol core with the new slow-factor composite."""
    if sub.empty:
        return pd.Series(dtype=float)
    if "score_v2" not in sub.columns:
        return pd.Series(np.nan, index=sub.index, dtype=float)
    core_weight = float(np.clip(core_weight, 0.0, 1.0))
    core = _pct_rank(sub["score_v2"])
    composite = build_v4_factor_composite(sub)
    has = core.notna() & composite.notna()
    out = pd.Series(np.nan, index=sub.index, dtype=float)
    out.loc[has] = (
        core_weight * core.loc[has] + (1.0 - core_weight) * composite.loc[has]
    ).clip(0.0, 1.0)
    return out


def attach_v4_score(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for column in V4_FACTOR_COLUMNS:
        if column not in out.columns:
            out[column] = np.nan
    out["score_v4_factor_coverage"] = out[list(V4_FACTOR_COLUMNS)].notna().sum(axis=1)
    out["score_v4_factor"] = build_v4_factor_composite(out)
    out["score_v4"] = build_v4_score(out)
    return out


def _oriented_composite(
    frame: pd.DataFrame, factors: tuple[tuple[str, int], ...]
) -> pd.Series:
    parts: list[pd.Series] = []
    for column, direction in factors:
        if column not in frame.columns or not frame[column].notna().any():
            continue
        rank = _pct_rank(frame[column])
        parts.append(rank if direction > 0 else 1.0 - rank)
    if not parts:
        return pd.Series(np.nan, index=frame.index, dtype=float)
    return pd.concat(parts, axis=1).fillna(0.5).mean(axis=1).clip(0.0, 1.0)


def attach_live_slow_composites(df: pd.DataFrame) -> pd.DataFrame:
    """Add both slow composites and their component percentile ranks."""
    out = df.copy()
    for column in V4_ALL_FACTOR_COLUMNS:
        if column not in out.columns:
            out[column] = np.nan
    out["score_slow_ma20"] = _oriented_composite(out, V4_SLOW_FORMULAS["score_slow_ma20"])
    out["score_slow_ao"] = _oriented_composite(out, V4_SLOW_FORMULAS["score_slow_ao"])
    v3_col = "score_v3_math" if "score_v3_math" in out.columns else "score_v3"
    component_cols = {
        "score_v2": "score_v2",
        "score_v3": v3_col,
        "score_slow_ma20": "score_slow_ma20",
        "score_slow_ao": "score_slow_ao",
    }
    for component, column in component_cols.items():
        if column in out.columns:
            out[f"{component}_v4_rank"] = _pct_rank(out[column])
        else:
            out[f"{component}_v4_rank"] = np.nan
    out["score_v4_factor_coverage"] = out[list(V4_ALL_FACTOR_COLUMNS)].notna().sum(axis=1)
    return out


def load_active_v4_weights(path: Path = DEFAULT_ACTIVE_WEIGHTS) -> dict:
    """Load and validate quarterly paper weights.  Missing weights fail closed."""
    if not path.exists():
        raise FileNotFoundError(f"v4 active weights not found: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    raw = payload.get("weights") if isinstance(payload, dict) else None
    if not isinstance(raw, dict):
        raise ValueError("v4 active weights missing 'weights' mapping")
    weights: dict[str, float] = {}
    for component in V4_COMPONENTS:
        value = raw.get(component)
        if not isinstance(value, (int, float)) or not np.isfinite(value) or float(value) < 0.0:
            raise ValueError(f"invalid v4 weight: {component}={value!r}")
        weights[component] = float(value)
    total = sum(weights.values())
    if total <= 0.0:
        raise ValueError("v4 active weights sum to zero")
    payload["weights"] = {key: value / total for key, value in weights.items()}
    return payload


def _weights_are_stale(payload: dict, as_of: pd.Timestamp) -> tuple[bool, int | None]:
    raw = payload.get("valid_until")
    if not raw:
        return False, None
    valid_until = pd.Timestamp(raw)
    days = int((pd.Timestamp(as_of).normalize() - valid_until.normalize()).days)
    return days > V4_MAX_WEIGHT_GRACE_DAYS, days


def _latest_fundamental_rows(
    as_of: pd.Timestamp, fundamental_path: Path
) -> pd.DataFrame:
    if not fundamental_path.exists():
        return pd.DataFrame()
    hist = pd.read_csv(fundamental_path, encoding="utf-8-sig")
    hist.columns = [column.lstrip("\ufeff") for column in hist.columns]
    if "ann_date" not in hist.columns:
        return pd.DataFrame()
    hist["ann_date"] = pd.to_datetime(hist["ann_date"], errors="coerce")
    hist["end_date"] = pd.to_datetime(hist["end_date"], errors="coerce")
    # A report announced after the prior close is not known at today's close.
    # Requiring ann_date < as_of is deliberately conservative.
    hist = hist[hist["ann_date"].lt(pd.Timestamp(as_of).normalize())]
    if hist.empty:
        return pd.DataFrame()
    hist = hist.sort_values(["ts_code", "ann_date", "end_date"])
    return hist.groupby("ts_code", sort=False).tail(1)


def _latest_pb_snapshot(
    as_of: pd.Timestamp,
    valuation_path: Path,
    max_staleness_days: int = V4_MAX_VALUATION_STALENESS_DAYS,
) -> tuple[pd.DataFrame, pd.Timestamp | None, int | None, str]:
    if not valuation_path.exists():
        return pd.DataFrame(), None, None, "missing"
    val = pd.read_csv(valuation_path, encoding="utf-8-sig")
    val.columns = [column.lstrip("\ufeff") for column in val.columns]
    if not {"ts_code", "trade_date", "pb"}.issubset(val.columns):
        return pd.DataFrame(), None, None, "malformed"
    val["trade_date"] = pd.to_datetime(
        val["trade_date"].astype(str), format="%Y%m%d", errors="coerce"
    )
    val = val.dropna(subset=["trade_date"]).sort_values(["ts_code", "trade_date"])
    if val.empty:
        return pd.DataFrame(), None, None, "malformed"
    latest_date = pd.Timestamp(val["trade_date"].max())
    normalized_as_of = pd.Timestamp(as_of).normalize()
    if latest_date > normalized_as_of:
        return pd.DataFrame(), latest_date, None, "future_date"
    staleness_days = int((normalized_as_of - latest_date.normalize()).days)
    if staleness_days > int(max_staleness_days):
        return pd.DataFrame(), latest_date, staleness_days, "stale"
    available = val[val["trade_date"].le(normalized_as_of)]
    available = available.drop_duplicates("ts_code", keep="last")
    pb = pd.to_numeric(available["pb"], errors="coerce")
    available = available.assign(
        v4_bp=(1.0 / pb.where(pb > 0.0)).clip(upper=20.0)
    )
    return available[["ts_code", "v4_bp"]], latest_date, staleness_days, "ok"


def compute_live_v4_factor_snapshot(
    prices: pd.DataFrame,
    as_of: pd.Timestamp | str,
    *,
    valuation_path: Path = DEFAULT_VALUATION,
    fundamental_path: Path = DEFAULT_FUND_HISTORY,
) -> tuple[pd.DataFrame, dict]:
    """Compute the frozen four-factor snapshot using only data available at ``as_of``.

    Historical paper backfill is intentionally refused when the valuation file
    contains a future date.  The returned diagnostics explain the refusal.
    """

    as_of = pd.Timestamp(as_of)
    diag: dict = {
        "as_of": str(as_of),
        "valuation_latest": None,
        "valuation_usable": False,
        "valuation_staleness_days": None,
        "valuation_reason": "missing",
        "fundamental_usable": False,
        "factor_coverage_mean": None,
    }
    if prices is None or prices.empty:
        return pd.DataFrame(), diag
    work = prices.copy()
    if "trade_date" not in work.columns:
        return pd.DataFrame(), diag
    work["trade_date"] = pd.to_datetime(work["trade_date"], errors="coerce")
    work = work[work["trade_date"].le(as_of)].sort_values(["ts_code", "trade_date"])
    if work.empty:
        return pd.DataFrame(), diag

    rows: list[dict] = []
    for code, group in work.groupby("ts_code", sort=False):
        if len(group) < 25:
            continue
        close = pd.to_numeric(group["close"], errors="coerce")
        ma20 = (
            pd.to_numeric(group["ma20"], errors="coerce")
            if "ma20" in group.columns
            else close.rolling(20, min_periods=20).mean()
        )
        current = float(ma20.iloc[-1]) if pd.notna(ma20.iloc[-1]) else np.nan
        prior = float(ma20.iloc[-6]) if len(ma20) >= 6 and pd.notna(ma20.iloc[-6]) else np.nan
        slope = current / prior - 1.0 if np.isfinite(current) and np.isfinite(prior) and prior > 0 else np.nan
        amount = pd.to_numeric(group["amount"], errors="coerce").tail(20)
        log_amount = float(np.log1p(amount.mean())) if amount.notna().any() else np.nan
        ao_value = np.nan
        if {"high", "low"}.issubset(group.columns) and len(group) >= 34:
            high = pd.to_numeric(group["high"], errors="coerce")
            low = pd.to_numeric(group["low"], errors="coerce")
            median_price = (high + low) / 2.0
            fast = median_price.rolling(5, min_periods=5).mean()
            slow = median_price.rolling(34, min_periods=34).mean()
            last_close = float(close.iloc[-1]) if pd.notna(close.iloc[-1]) else np.nan
            if pd.notna(fast.iloc[-1]) and pd.notna(slow.iloc[-1]) and last_close > 0:
                ao_value = float((fast.iloc[-1] - slow.iloc[-1]) / last_close)
        rows.append(
            {
                "ts_code": str(code),
                "v4_ma20_slope_5": slope,
                "v4_ao_5_34": ao_value,
                "v4_log_amount_20d": log_amount,
            }
        )
    snapshot = pd.DataFrame(rows)
    if snapshot.empty:
        return snapshot, diag

    fund = _latest_fundamental_rows(as_of, fundamental_path)
    if not fund.empty and "grossprofit_margin_delta" in fund.columns:
        fund_map = fund.set_index("ts_code")["grossprofit_margin_delta"].astype(float)
        snapshot["v4_grossprofit_margin_delta"] = snapshot["ts_code"].map(fund_map)
        diag["fundamental_usable"] = bool(snapshot["v4_grossprofit_margin_delta"].notna().any())
    else:
        snapshot["v4_grossprofit_margin_delta"] = np.nan

    pb, latest_date, staleness_days, valuation_reason = _latest_pb_snapshot(as_of, valuation_path)
    diag["valuation_latest"] = str(latest_date.date()) if latest_date is not None else None
    diag["valuation_staleness_days"] = staleness_days
    diag["valuation_reason"] = valuation_reason
    if not pb.empty:
        diag["valuation_usable"] = True
        snapshot = snapshot.merge(pb, on="ts_code", how="left")
    else:
        snapshot["v4_bp"] = np.nan
    diag["factor_coverage_mean"] = float(snapshot[list(V4_ALL_FACTOR_COLUMNS)].notna().mean().mean())
    return snapshot, diag


def attach_live_v4_score(
    day_scored: pd.DataFrame,
    prices: pd.DataFrame,
    as_of: pd.Timestamp | str,
    *,
    valuation_path: Path = DEFAULT_VALUATION,
    fundamental_path: Path = DEFAULT_FUND_HISTORY,
    weights_path: Path = DEFAULT_ACTIVE_WEIGHTS,
) -> pd.DataFrame:
    """Attach the quarterly-weighted v4 dynamic score for paper evaluation."""
    out = day_scored.copy()
    snapshot, diag = compute_live_v4_factor_snapshot(
        prices,
        as_of,
        valuation_path=valuation_path,
        fundamental_path=fundamental_path,
    )
    for column in V4_ALL_FACTOR_COLUMNS:
        out[column] = np.nan
    if not snapshot.empty:
        bundle = snapshot.drop_duplicates("ts_code", keep="last")
        out = out.drop(columns=[column for column in V4_ALL_FACTOR_COLUMNS if column in out.columns], errors="ignore")
        out = out.merge(bundle, on="ts_code", how="left")
    out = attach_live_slow_composites(out)
    out["score_v4_valuation_ok"] = bool(diag.get("valuation_usable", False))
    out["score_v4_valuation_reason"] = str(diag.get("valuation_reason", "unknown"))
    out["score_v4_valuation_latest"] = diag.get("valuation_latest")

    try:
        payload = load_active_v4_weights(weights_path)
        weights = payload["weights"]
        stale, age_days = _weights_are_stale(payload, pd.Timestamp(as_of))
        if stale:
            raise ValueError(f"v4 active weights stale by {age_days} days")
        out["score_v4_weight_refit"] = payload.get("refit_date")
        out["score_v4_weight_valid_until"] = payload.get("valid_until")
        out["score_v4_weights_source"] = str(weights_path)
        score = np.zeros(len(out), dtype=float)
        has_any = np.zeros(len(out), dtype=bool)
        for component, weight in weights.items():
            values = pd.to_numeric(out[f"{component}_v4_rank"], errors="coerce").to_numpy(dtype=float)
            has_any |= np.isfinite(values)
            score += float(weight) * np.where(np.isfinite(values), values, 0.5)
        out["score_v4"] = pd.Series(score, index=out.index).where(has_any)
        out["score_v4_weight_v2"] = weights["score_v2"]
        out["score_v4_weight_v3"] = weights["score_v3"]
        out["score_v4_weight_slow_ma20"] = weights["score_slow_ma20"]
        out["score_v4_weight_slow_ao"] = weights["score_slow_ao"]
    except Exception as exc:
        warnings.warn(f"v4 active weights unavailable: {exc}", RuntimeWarning, stacklevel=2)
        out["score_v4"] = np.nan
        out["score_v4_weights_source"] = "unavailable"
        out["score_v4_weight_refit"] = None
        out["score_v4_weight_valid_until"] = None

    if not out.empty and not bool(out["score_v4_valuation_ok"].iloc[0]):
        warnings.warn(
            "v4 valuation unavailable: "
            f"reason={diag.get('valuation_reason')} latest={diag.get('valuation_latest')} "
            f"as_of={diag.get('as_of')}",
            RuntimeWarning,
            stacklevel=2,
        )
    return out


def _env_primary_v4_enabled(env_var: str = "POLARIS_PRIMARY_V4") -> bool:
    """Default ON. Force off with 0 / false / no (case-insensitive)."""
    import os

    raw = os.environ.get(env_var, "1")
    if raw is None:
        return True
    return str(raw).strip().lower() not in {"0", "false", "no"}


def _revert_primary_to_legacy(out: pd.DataFrame) -> tuple[pd.DataFrame, bool]:
    """Fail-closed rollback: PRIMARY score_v4 takes the v3.7 legacy value."""
    from scoring_config import (
        PRIMARY_LEGACY_SCORE_COL,
        PRIMARY_RANK_COL,
        PRIMARY_SCORE_COL,
    )

    if PRIMARY_SCORE_COL != "score_v4" or PRIMARY_LEGACY_SCORE_COL not in out.columns:
        return out, False
    out = out.copy()
    legacy = pd.to_numeric(out[PRIMARY_LEGACY_SCORE_COL], errors="coerce")
    out["score_v4"] = legacy
    out[PRIMARY_RANK_COL] = legacy.rank(method="first", ascending=False)
    out["score_v3_legacy"] = legacy
    if "score_pipeline_version" in out.columns:
        out["score_pipeline_version"] = "v3.7-legacy"
    print(
        "promote_v4_to_primary: ROLLBACK — "
        "score_v4 <- v3.7 legacy; PRIMARY stays available but is not v4"
    )
    return out, False


def promote_v4_to_primary(
    df_scored: pd.DataFrame,
    *,
    min_coverage: float = 0.80,
    env_var: str = "POLARIS_PRIMARY_V4",
) -> tuple[pd.DataFrame, bool]:
    """Finalize score_v4 as PRIMARY (score_v4), keeping v3.7 in score_v3.

    Cutover (all required):
      - ``POLARIS_PRIMARY_V4`` not in {0,false,no} (default "1" = promote)
      - non-null ``score_v4`` coverage ≥ ``min_coverage`` of df rows
      - ``score_v4_valuation_ok`` truthy on first row / scalar
      - weights usable (attach success implied; all-NaN score_v4 = fail)

    On success (v4 canonical schema): ``score_v4`` is PRIMARY, ``score_v3``
    keeps the v3.7 legacy value, ``score_v3_legacy`` is kept as an alias,
    and ``rank_today_v4`` is recomputed (descending rank 1..n on non-null
    scores, method=first). ``score_pipeline_version`` is set to ``v4.0``.

    If a caller still runs with the old ``PRIMARY_SCORE_COL=score_v3``
    configuration, the function falls back to copying ``score_v4`` onto that
    slot so historical callers keep working.

    On skip/fail: score_v4 is reverted to the v3.7 legacy value; no exception
    (fail-closed for the score, fail-open for the day chain).
    Returns ``(df, promoted)``.
    """
    from scoring_config import PRIMARY_RANK_COL, PRIMARY_SCORE_COL

    out = df_scored
    n = len(out)
    if n == 0:
        print("promote_v4_to_primary: empty frame — skip")
        return _revert_primary_to_legacy(out)

    if not _env_primary_v4_enabled(env_var):
        print(
            f"promote_v4_to_primary: {env_var} disabled — "
            "PRIMARY stays v3.7 legacy fallback (no cutover)"
        )
        return _revert_primary_to_legacy(out)

    if "score_v4" not in out.columns:
        print("promote_v4_to_primary: score_v4 missing — skip (PRIMARY unchanged)")
        return _revert_primary_to_legacy(out)

    score_v4 = pd.to_numeric(out["score_v4"], errors="coerce")
    n_valid = int(score_v4.notna().sum())
    coverage = (n_valid / float(n)) if n else 0.0
    if n_valid == 0 or coverage < float(min_coverage):
        print(
            f"promote_v4_to_primary: coverage fail "
            f"({n_valid}/{n}={coverage:.1%} < {float(min_coverage):.0%}) — "
            "PRIMARY unchanged"
        )
        return _revert_primary_to_legacy(out)

    valuation_ok = False
    if "score_v4_valuation_ok" in out.columns:
        try:
            val = out["score_v4_valuation_ok"].iloc[0]
            if isinstance(val, (pd.Series, list, tuple)):
                val = val[0] if len(val) else False
            valuation_ok = bool(val) and not (isinstance(val, float) and np.isnan(val))
        except Exception as exc:
            print(
                f"promote_v4_to_primary: valuation_ok read fail ({exc}) — "
                "PRIMARY unchanged"
            )
            return _revert_primary_to_legacy(out)
    if not valuation_ok:
        reason = (
            out["score_v4_valuation_reason"].iloc[0]
            if "score_v4_valuation_reason" in out.columns
            else "missing_or_false"
        )
        print(
            f"promote_v4_to_primary: valuation_ok=False "
            f"(reason={reason}) — PRIMARY unchanged"
        )
        return _revert_primary_to_legacy(out)

    # Weights: attach_live_v4_score leaves all-NaN score_v4 when stale/missing.
    # Optional explicit stale check if weight metadata columns present.
    if "score_v4_weight_valid_until" in out.columns:
        raw_until = out["score_v4_weight_valid_until"].iloc[0]
        if raw_until is not None and not (isinstance(raw_until, float) and np.isnan(raw_until)):
            as_of = None
            if "trade_date" in out.columns:
                as_of = pd.to_datetime(out["trade_date"].iloc[0], errors="coerce")
            if as_of is not None and pd.notna(as_of):
                stale, age_days = _weights_are_stale(
                    {"valid_until": raw_until}, pd.Timestamp(as_of)
                )
                if stale:
                    print(
                        f"promote_v4_to_primary: weights stale "
                        f"(age_days={age_days}) — PRIMARY unchanged"
                    )
                    return _revert_primary_to_legacy(out)

    out = out.copy()
    from scoring_config import PRIMARY_LEGACY_SCORE_COL, V3_SCORE_COL

    legacy = None
    if V3_SCORE_COL in out.columns:
        legacy = pd.to_numeric(out[V3_SCORE_COL], errors="coerce")
    elif "score_v3_legacy" in out.columns:
        legacy = pd.to_numeric(out["score_v3_legacy"], errors="coerce")
    if legacy is not None:
        out[PRIMARY_LEGACY_SCORE_COL] = legacy
        out["score_v3_legacy"] = legacy

    # v4 canonical: score_v4 already IS the PRIMARY column; do not overwrite it.
    if PRIMARY_SCORE_COL != "score_v4":
        out[PRIMARY_SCORE_COL] = score_v4
    # 有分样本降序 rank 1..n
    ranked = score_v4.rank(method="first", ascending=False)
    out[PRIMARY_RANK_COL] = ranked

    if "score_pipeline_version" in out.columns:
        out["score_pipeline_version"] = "v4.0"

    print(
        f"promote_v4_to_primary: CUTOVER ok — "
        f"coverage={coverage:.1%} valuation_ok=True | "
        f"PRIMARY={PRIMARY_SCORE_COL} = score_v4 | "
        f"score_v3/score_v3_legacy retained as v3.7 legacy | "
        f"{PRIMARY_RANK_COL}=rank(score_v4) | score_pipeline_version=v4.0"
    )
    return out, True
