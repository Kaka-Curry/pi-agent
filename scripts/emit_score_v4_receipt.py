# -*- coding: utf-8 -*-
"""Emit or verify the PMT score-version receipt (SCORE_VERSION_RECEIPT_V1).

The receipt is the machine-readable bridge between PMT runtime and the
stock-selector freeze/self-check:

    scoring_config.py + scoring_v4.py + active weights + live snapshot
        -> score_version_receipt.json

It records file hashes, the git commit/branch, the runtime evidence from
``scores_all_*.csv``, and whether the working tree was clean at emission time.
A receipt emitted from a dirty tree is marked ``WORKTREE_UNCOMMITTED`` and must
not be treated as synced production by downstream checks.

Usage::

    python scripts/emit_score_v4_receipt.py
    python scripts/emit_score_v4_receipt.py --scores output/recap/scores_all_20261106.csv
    python scripts/emit_score_v4_receipt.py --verify control_plane/runtime/score_version_receipt.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CONTRACT = "SCORE_VERSION_RECEIPT_V1"
DEFAULT_OUTPUT = ROOT / "control_plane" / "runtime" / "score_version_receipt.json"

# The minimum runtime file set that defines the production score.
RUNTIME_FILES = (
    "scoring_config.py",
    "scoring_v4.py",
    "scoring_v3.py",
    "scoring_common.py",
    "scoring_v38.py",
    "v3_stage.py",
    "v3_lead_overlay.py",
    "rebound_priority_boost.py",
    "live_primary_picks.py",
    "ranking_snapshot.py",
    "signal_demo.py",
    "output/v4_research/v4_active_weights.json",
)

OUTER_WEIGHTS = {
    "V3_W_LAUNCH": 0.45,
    "V3_W_REVERSAL": 0.15,
    "V3_W_VOLUME_RHYTHM": 0.40,
    "V3_W_FACTOR": 0.0,
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_sha256(payload: dict) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def git_source_state() -> dict:
    commit = _git("rev-parse", "HEAD").stdout.strip()
    branch = _git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    status = _git("status", "--porcelain", "--", *RUNTIME_FILES).stdout
    dirty_files = [line for line in status.splitlines() if line.strip()]
    return {
        "branch": branch,
        "commit": commit,
        "commit_available": bool(commit),
        "state": "WORKTREE_UNCOMMITTED" if dirty_files else "CLEAN",
        "dirty_runtime_files": dirty_files,
    }


def latest_scores_path(explicit: str | None = None) -> Path:
    if explicit:
        path = Path(explicit)
        if not path.is_absolute():
            path = ROOT / path
        if not path.exists():
            raise FileNotFoundError(f"scores snapshot not found: {path}")
        return path
    candidates = sorted((ROOT / "output" / "recap").glob("scores_all_*.csv"))
    if not candidates:
        raise FileNotFoundError("no output/recap/scores_all_*.csv snapshot found")
    return candidates[-1]


def collect_runtime_evidence(scores_path: Path) -> dict:
    import pandas as pd

    df = pd.read_csv(scores_path, encoding="utf-8-sig")
    required = {"score_v3", "score_v4", "score_v3_legacy", "score_pipeline_version"}
    missing = sorted(required - set(df.columns))
    if missing:
        raise ValueError(f"scores snapshot missing columns: {missing}")

    v3 = pd.to_numeric(df["score_v3"], errors="coerce")
    v4 = pd.to_numeric(df["score_v4"], errors="coerce")
    legacy = pd.to_numeric(df["score_v3_legacy"], errors="coerce")
    versions = df["score_pipeline_version"].astype(str).value_counts(dropna=False).to_dict()
    both = v3.notna() & v4.notna()
    trade_dates = sorted(df["trade_date"].astype(str).unique().tolist()) if "trade_date" in df.columns else []

    evidence = {
        "scores_path": str(scores_path.relative_to(ROOT)) if scores_path.is_relative_to(ROOT) else str(scores_path),
        "score_snapshot_sha256": sha256_file(scores_path),
        "rows": int(len(df)),
        "trade_dates": trade_dates[-3:],
        "pipeline_versions": {str(k): int(v) for k, v in versions.items()},
        "all_pipeline_v4": bool(len(versions) == 1 and str(next(iter(versions))) == "v4.0"),
        "score_v4_nonnull": int(v4.notna().sum()),
        "score_v3_differs_from_v4": int((both & (v3 - v4).abs().gt(1e-12)).sum()),
        "score_v3_legacy_equals_score_v3": int((v3.notna() & legacy.notna() & (v3 - legacy).abs().le(1e-12)).sum()),
    }
    if "rank_today_v4" in df.columns:
        rank = pd.to_numeric(df["rank_today_v4"], errors="coerce")
        expected = v4.rank(method="first", ascending=False)
        evidence["rank_today_v4_present"] = int(rank.notna().sum())
        evidence["rank_today_v4_matches_score_v4"] = int((rank - expected).abs().le(1e-12).sum())
    return evidence


def _weights_payload() -> dict:
    path = ROOT / "output" / "v4_research" / "v4_active_weights.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return {
        "path": str(path.relative_to(ROOT)),
        "deployment_status": data.get("deployment_status", data.get("status")),
        "validation_status": data.get("validation_status"),
        "deployment_since": data.get("deployment_since"),
        "valid_until": data.get("valid_until"),
        "primary_column": data.get("primary_column"),
        "value_source": data.get("value_source"),
        "weights": data.get("weights", {}),
        "rollback_env": data.get("rollback_env"),
    }


def _checks(config: dict, weights: dict, evidence: dict, source: dict) -> list[dict]:
    today = date.today().isoformat()
    outer = {
        "V3_W_LAUNCH": float(config["V3_W_LAUNCH"]),
        "V3_W_REVERSAL": float(config["V3_W_REVERSAL"]),
        "V3_W_VOLUME_RHYTHM": float(config["V3_W_VOLUME_RHYTHM"]),
        "V3_W_FACTOR": float(config["V3_W_FACTOR"]),
    }
    rows = evidence["rows"]
    checks = [
        {
            "name": "pipeline_version_is_v4",
            "ok": config["SCORE_PIPELINE_VERSION"] == "v4.0",
            "detail": config["SCORE_PIPELINE_VERSION"],
        },
        {
            "name": "primary_column_is_score_v4",
            "ok": config["PRIMARY_SCORE_COL"] == "score_v4",
            "detail": config["PRIMARY_SCORE_COL"],
        },
        {
            "name": "v3_component_weights_unchanged",
            "ok": outer == OUTER_WEIGHTS,
            "detail": outer,
        },
        {
            "name": "weights_are_production_primary",
            "ok": weights["deployment_status"] == "PRODUCTION_PRIMARY",
            "detail": weights["deployment_status"],
        },
        {
            "name": "weights_not_expired",
            "ok": bool(weights["valid_until"] and str(weights["valid_until"]) >= today),
            "detail": weights["valid_until"],
        },
        {
            "name": "snapshot_all_pipeline_v4",
            "ok": bool(evidence["all_pipeline_v4"]),
            "detail": evidence["pipeline_versions"],
        },
        {
            "name": "snapshot_v4_coverage_complete",
            "ok": evidence["score_v4_nonnull"] == rows,
            "detail": f"{evidence['score_v4_nonnull']}/{rows}",
        },
        {
            "name": "snapshot_primary_is_score_v4",
            "ok": evidence["score_v4_nonnull"] == rows,
            "detail": f"{evidence['score_v4_nonnull']}/{rows}",
        },
        {
            "name": "snapshot_legacy_is_distinct",
            "ok": evidence["score_v3_differs_from_v4"] == rows,
            "detail": f"{evidence['score_v3_differs_from_v4']}/{rows}",
        },
        {
            "name": "snapshot_legacy_alias_matches",
            "ok": evidence["score_v3_legacy_equals_score_v3"] == rows,
            "detail": f"{evidence['score_v3_legacy_equals_score_v3']}/{rows}",
        },
    ]
    return checks


def build_receipt(scores_path: Path | None = None) -> dict:
    import scoring_config as config

    scores = latest_scores_path(str(scores_path) if scores_path else None)
    evidence = collect_runtime_evidence(scores)
    weights = _weights_payload()
    source = git_source_state()

    config_view = {
        "SCORE_PIPELINE_VERSION": str(config.SCORE_PIPELINE_VERSION),
        "PRIMARY_SCORE_COL": str(config.PRIMARY_SCORE_COL),
        "V3_W_LAUNCH": float(config.V3_W_LAUNCH),
        "V3_W_REVERSAL": float(config.V3_W_REVERSAL),
        "V3_W_VOLUME_RHYTHM": float(config.V3_W_VOLUME_RHYTHM),
        "V3_W_FACTOR": float(config.V3_W_FACTOR),
    }
    checks = _checks(config_view, weights, evidence, source)
    all_ok = all(item["ok"] for item in checks)

    file_hashes = {
        name: sha256_file(ROOT / name)
        for name in RUNTIME_FILES
        if (ROOT / name).exists()
    }
    missing_files = sorted(set(RUNTIME_FILES) - set(file_hashes))
    if missing_files:
        checks.append(
            {
                "name": "runtime_files_present",
                "ok": False,
                "detail": missing_files,
            }
        )
        all_ok = False

    generator_sha = sha256_file(Path(__file__).resolve())
    identity_payload = {
        "contract": CONTRACT,
        "version": config_view["SCORE_PIPELINE_VERSION"],
        "source_commit": source["commit"],
        "source_state": source["state"],
        "file_sha256": file_hashes,
        "score_snapshot_sha256": evidence["score_snapshot_sha256"],
        "outer_weights": {
            "V3_W_LAUNCH": config_view["V3_W_LAUNCH"],
            "V3_W_REVERSAL": config_view["V3_W_REVERSAL"],
            "V3_W_VOLUME_RHYTHM": config_view["V3_W_VOLUME_RHYTHM"],
            "V3_W_FACTOR": config_view["V3_W_FACTOR"],
        },
        "v4_component_weights": weights["weights"],
    }
    receipt_id = _canonical_sha256(identity_payload)

    return {
        "contract": CONTRACT,
        "receipt_id": receipt_id,
        "emitted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "emitted_on": date.today().isoformat(),
        "version": config_view["SCORE_PIPELINE_VERSION"],
        "pipeline_version": config_view["SCORE_PIPELINE_VERSION"],
        "deployment_status": weights["deployment_status"],
        "validation_status": weights["validation_status"],
        "deployment_since": weights["deployment_since"],
        "valid_until": weights["valid_until"],
        "primary_score_col": config_view["PRIMARY_SCORE_COL"],
        "value_source": "score_v4",
        "legacy_score_col": "score_v3",
        "legacy_alias_col": "score_v3_legacy",
        "v38_column": "score_v3_8_contrarian",
        "v38_status": "PAPER_ONLY",
        "outer_weights": identity_payload["outer_weights"],
        "v3_component_weights": identity_payload["outer_weights"],
        "v4_component_weights": weights["weights"],
        "v4_component_weight_score_v3": weights["weights"].get("score_v3"),
        "source": source,
        "generator": {
            "path": str(Path(__file__).resolve().relative_to(ROOT)),
            "sha256": generator_sha,
        },
        "file_sha256": file_hashes,
        "runtime_evidence": evidence,
        "rollback": {
            "env": weights["rollback_env"] or "POLARIS_PRIMARY_V4=0",
            "behavior": "PRIMARY score_v4 is reverted to the v3.7 legacy value; score_v3 keeps the same legacy value",
        },
        "checks": checks,
        "status": "VERIFIED" if all_ok else "DEGRADED",
        "sync_status": (
            "SYNCED" if all_ok and source["state"] == "CLEAN"
            else "WORKTREE_UNCOMMITTED" if all_ok
            else "UNVERIFIED"
        ),
    }


def _identity_from_receipt(receipt: dict) -> dict:
    return {
        "contract": CONTRACT,
        "version": receipt.get("version"),
        "source_commit": (receipt.get("source") or {}).get("commit"),
        "source_state": (receipt.get("source") or {}).get("state"),
        "file_sha256": receipt.get("file_sha256") or {},
        "score_snapshot_sha256": (receipt.get("runtime_evidence") or {}).get("score_snapshot_sha256"),
        "outer_weights": receipt.get("outer_weights") or {},
        "v4_component_weights": receipt.get("v4_component_weights") or {},
    }


def verify_receipt(path: Path, *, root: Path = ROOT, check_files: bool = True) -> dict:
    receipt = json.loads(path.read_text(encoding="utf-8"))
    errors: list[str] = []
    if receipt.get("contract") != CONTRACT:
        errors.append(f"contract mismatch: {receipt.get('contract')!r}")
    expected_id = _canonical_sha256(_identity_from_receipt(receipt))
    if receipt.get("receipt_id") != expected_id:
        errors.append("receipt_id does not match payload")
    if receipt.get("version") != "v4.0":
        errors.append(f"version is {receipt.get('version')!r}, expected 'v4.0'")
    if receipt.get("primary_score_col") != "score_v4":
        errors.append("primary_score_col is not score_v4")
    if receipt.get("value_source") != "score_v4":
        errors.append("value_source is not score_v4")
    if (receipt.get("outer_weights") or {}) != OUTER_WEIGHTS:
        errors.append("outer weights changed")
    if receipt.get("status") != "VERIFIED":
        errors.append(f"receipt status is {receipt.get('status')!r}")
    if (receipt.get("source") or {}).get("state") != "CLEAN":
        errors.append("receipt was emitted from a dirty working tree")
    if check_files:
        for name, expected in (receipt.get("file_sha256") or {}).items():
            target = root / name
            if not target.exists():
                errors.append(f"missing runtime file: {name}")
                continue
            actual = sha256_file(target)
            if actual != expected:
                errors.append(f"sha256 mismatch: {name}")
    return {"ok": not errors, "errors": errors, "receipt_id": receipt.get("receipt_id")}


def _write_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + "\n"
    handle = tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=str(path.parent), delete=False, suffix=".tmp"
    )
    try:
        handle.write(raw)
        handle.flush()
        handle.close()
        Path(handle.name).replace(path)
    finally:
        if not handle.closed:
            handle.close()
        Path(handle.name).unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scores", help="explicit scores_all_*.csv snapshot")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="receipt output path")
    parser.add_argument("--verify", help="verify an existing receipt instead of emitting")
    parser.add_argument("--no-file-check", action="store_true", help="skip runtime file hashes during verify")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    if args.verify:
        result = verify_receipt(
            Path(args.verify), check_files=not args.no_file_check
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1

    receipt = build_receipt(Path(args.scores) if args.scores else None)
    _write_atomic(Path(args.output), receipt)
    if not args.quiet:
        summary = {
            "receipt": str(Path(args.output)),
            "status": receipt["status"],
            "sync_status": receipt["sync_status"],
            "version": receipt["version"],
            "source_commit": receipt["source"]["commit"],
            "receipt_id": receipt["receipt_id"],
            "failed_checks": [c["name"] for c in receipt["checks"] if not c["ok"]],
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if receipt["status"] == "VERIFIED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
