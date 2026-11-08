# -*- coding: utf-8 -*-
"""Migrate a v3-primary snapshot to the v4 canonical schema.

Old v4-cutover snapshots used ``score_v3`` as the PRIMARY slot and kept the
v3.7 value in ``score_v3_legacy``. The canonical v4 schema is:

    score_v4        primary score
    rank_today_v4   rank of score_v4
    score_v3        v3.7 legacy score
    rank_today_v3   rank of score_v3
    score_v3_legacy alias of score_v3 (deprecated)

The migration never changes ``score_v4``. It only moves the old PRIMARY value
back to the legacy columns and adds the v4 rank.
"""
from __future__ import annotations

import argparse
import shutil
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PATHS = (
    ROOT / "output" / "recap" / "scores_all_20261106.csv",
    ROOT / "output" / "signal_demo_all.csv",
)


def migrate_frame(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    required = {"score_v3", "score_v4", "score_v3_legacy"}
    missing = sorted(required - set(df.columns))
    if missing:
        raise ValueError(f"missing columns: {missing}")
    out = df.copy()
    legacy = pd.to_numeric(out["score_v3_legacy"], errors="coerce")
    v4 = pd.to_numeric(out["score_v4"], errors="coerce")
    before = {
        "rows": int(len(out)),
        "old_primary_equals_v4": int(
            (pd.to_numeric(out["score_v3"], errors="coerce") - v4).abs().le(1e-12).sum()
        ),
        "legacy_differs_from_v4": int((legacy - v4).abs().gt(1e-12).sum()),
    }
    out["score_v3"] = legacy
    out["score_v3_legacy"] = legacy
    out["rank_today_v3"] = legacy.rank(method="first", ascending=False)
    out["rank_today_v4"] = v4.rank(method="first", ascending=False)
    out["score_primary_col"] = "score_v4"
    after = {
        "legacy_equals_score_v3": int((out["score_v3"] - legacy).abs().le(1e-12).sum()),
        "v4_differs_from_legacy": int((v4 - legacy).abs().gt(1e-12).sum()),
        "rank_today_v4_nonnull": int(out["rank_today_v4"].notna().sum()),
    }
    return out, {"before": before, "after": after}


def migrate_file(path: Path, *, backup_suffix: str | None = None) -> dict:
    df = pd.read_csv(path, encoding="utf-8-sig")
    out, report = migrate_frame(df)
    suffix = backup_suffix or f".bak_v3primary_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    backup = path.with_name(path.name + suffix)
    shutil.copy2(path, backup)
    out.to_csv(path, index=False, encoding="utf-8-sig")
    return {"path": str(path), "backup": str(backup), **report}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", help="CSV paths (default: latest v4 snapshots)")
    args = parser.parse_args()
    paths = [Path(p) for p in args.paths] if args.paths else [p for p in DEFAULT_PATHS if p.exists()]
    for path in paths:
        print(migrate_file(path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
