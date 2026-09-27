#!/usr/bin/env python3
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

DEFAULT_CANONICAL_DIRS = ["pending", "ready", "executing", "running", "completed", "awaiting_approval", "failed"]
DEFAULT_TERMINAL = {"completed", "awaiting_approval", "failed"}
DEFAULT_STATUS_BUCKET_MAPPING = {status: status for status in DEFAULT_CANONICAL_DIRS}
# A-1a canonicalization: `executing` is the only canonical active status; `running` survives as a
# legacy readonly detection input whose canonical equivalent is `executing`.
DEFAULT_ACTIVE_STATUSES = {"executing"}
DEFAULT_LEGACY_STATUSES = {"running"}
DEFAULT_LEGACY_CANONICAL_EQUIVALENT = {"running": "executing"}
RECEIPT_STATUS_RE = re.compile(r"(?im)^[-* ]*status:\s*`?([^\n`]+)")
RECEIPT_TASK_RE = re.compile(r"(?im)^[-* ]*task[_ -]?id:\s*`?([^\n`]+)")


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except Exception as exc:
        return None, str(exc)


def load_lifecycle_contract(repo_root: Path):
    contract_path = repo_root / "control_plane" / "contracts" / "task_lifecycle_contract.json"
    if not contract_path.exists():
        return {
            "contract_path": str(contract_path),
            "loaded": False,
            "canonical_dirs": list(DEFAULT_CANONICAL_DIRS),
            "terminal_statuses": set(DEFAULT_TERMINAL),
            "status_bucket_mapping": dict(DEFAULT_STATUS_BUCKET_MAPPING),
            "active_statuses": set(DEFAULT_ACTIVE_STATUSES),
            "legacy_statuses": set(DEFAULT_LEGACY_STATUSES),
            "legacy_canonical_equivalent": dict(DEFAULT_LEGACY_CANONICAL_EQUIVALENT),
        }

    data, err = load_json(contract_path)
    if err or not isinstance(data, dict):
        return {
            "contract_path": str(contract_path),
            "loaded": False,
            "canonical_dirs": list(DEFAULT_CANONICAL_DIRS),
            "terminal_statuses": set(DEFAULT_TERMINAL),
            "status_bucket_mapping": dict(DEFAULT_STATUS_BUCKET_MAPPING),
            "active_statuses": set(DEFAULT_ACTIVE_STATUSES),
            "legacy_statuses": set(DEFAULT_LEGACY_STATUSES),
            "legacy_canonical_equivalent": dict(DEFAULT_LEGACY_CANONICAL_EQUIVALENT),
            "load_error": err or "contract was not an object",
        }

    canonical_dirs = data.get("canonical_statuses") or list(DEFAULT_CANONICAL_DIRS)
    terminal_statuses = set(data.get("terminal_statuses") or list(DEFAULT_TERMINAL))
    status_bucket_mapping = data.get("status_bucket_mapping") or dict(DEFAULT_STATUS_BUCKET_MAPPING)
    active_statuses = set(data.get("active_statuses") or list(DEFAULT_ACTIVE_STATUSES))
    legacy_statuses = set(data.get("legacy_statuses") or list(DEFAULT_LEGACY_STATUSES))
    legacy_canonical_equivalent = dict(DEFAULT_LEGACY_CANONICAL_EQUIVALENT)
    legacy_policy = data.get("legacy_status_policy") or {}
    if isinstance(legacy_policy, dict):
        for legacy_key, legacy_value in legacy_policy.items():
            if isinstance(legacy_value, dict) and legacy_value.get("canonical_equivalent"):
                legacy_canonical_equivalent[str(legacy_key)] = str(legacy_value["canonical_equivalent"])

    if not isinstance(canonical_dirs, list) or not all(isinstance(x, str) for x in canonical_dirs):
        canonical_dirs = list(DEFAULT_CANONICAL_DIRS)
    if not isinstance(status_bucket_mapping, dict):
        status_bucket_mapping = dict(DEFAULT_STATUS_BUCKET_MAPPING)
    else:
        status_bucket_mapping = {str(k): str(v) for k, v in status_bucket_mapping.items()}
    if not isinstance(terminal_statuses, set):
        terminal_statuses = set(terminal_statuses)

    return {
        "contract_path": str(contract_path),
        "loaded": True,
        "canonical_dirs": canonical_dirs,
        "terminal_statuses": terminal_statuses,
        "status_bucket_mapping": status_bucket_mapping,
        "active_statuses": active_statuses,
        "legacy_statuses": legacy_statuses,
        "legacy_canonical_equivalent": legacy_canonical_equivalent,
    }


def normalize_task_token(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.lower())


def parse_receipt(path: Path):
    text = path.read_text(encoding="utf-8", errors="ignore")
    status_match = RECEIPT_STATUS_RE.search(text)
    task_match = RECEIPT_TASK_RE.search(text)
    return {
        "path": str(path),
        "name": path.name,
        "task_id": task_match.group(1).strip() if task_match else None,
        "status": status_match.group(1).strip() if status_match else None,
    }


def find_receipt_matches(receipts, task_id: str, stem: str):
    tokens = {normalize_task_token(task_id), normalize_task_token(stem)}
    tokens = {t for t in tokens if t}
    matches = []
    for receipt in receipts:
        haystacks = {
            normalize_task_token(receipt["name"]),
            normalize_task_token(receipt.get("task_id") or ""),
        }
        if any(token and token in hay for token in tokens for hay in haystacks if hay):
            matches.append(receipt)
    return matches


def make_finding(base, **overrides):
    finding = {
        "task_id": base.get("task_id"),
        "path": base.get("path"),
        "directory_state": base.get("directory_state"),
        "card_status": base.get("card_status"),
        "receipt_statuses": list(base.get("receipt_statuses") or []),
        "status_authority": base.get("status_authority"),
        "latest_history": base.get("latest_history"),
    }
    finding.update(overrides)
    return finding


def authoritative_state_guess(task):
    if task.get("status_authority"):
        return task.get("card_status")
    if task.get("receipt_statuses"):
        if len(task["receipt_statuses"]) == 1:
            return task["receipt_statuses"][0]
        return "ambiguous_receipt_statuses"
    return task.get("directory_state")


def manual_review_reason(task, task_issues, terminal_statuses):
    if not task_issues:
        return None
    issue_types = sorted({issue.get("type") for issue in task_issues if issue.get("type")})
    parts = []
    if task.get("directory_state") and task.get("card_status") and task.get("directory_state") != task.get("card_status"):
        parts.append(f'directory={task.get("directory_state")} but card={task.get("card_status")}')
    if task.get("receipt_statuses") and task.get("card_status") not in task.get("receipt_statuses"):
        parts.append(f'card status {task.get("card_status")} vs receipts {task.get("receipt_statuses")}')
    if task.get("directory_state") in terminal_statuses and task.get("card_status") not in terminal_statuses:
        parts.append('terminal archive contains non-terminal card status')
    if not task.get("status_authority"):
        parts.append('no status_authority')
    if not parts:
        parts.append('issue types: ' + ', '.join(issue_types))
    return '; '.join(parts)


def auto_resolution_hint(task):
    if task.get("is_consistent") or task.get("needs_manual_review"):
        return None
    if task.get("status_authority") and task.get("authoritative_state_guess") and task.get("card_status") != task.get("authoritative_state_guess"):
        return f'sync card status to authoritative state {task.get("authoritative_state_guess")}'
    if task.get("status_authority") and task.get("directory_state") != task.get("card_status"):
        return f'move card to {task.get("card_status")} directory to match authoritative card status'
    if task.get("receipt_statuses") and len(task.get("receipt_statuses")) == 1 and task.get("card_status") != task.get("receipt_statuses")[0]:
        return f'sync card status to receipt status {task.get("receipt_statuses")[0]}'
    if task.get("receipt_statuses") and len(task.get("receipt_statuses")) == 1 and task.get("directory_state") != task.get("receipt_statuses")[0]:
        return f'move card to {task.get("receipt_statuses")[0]} directory to match receipt status'
    if task.get("latest_history") and task.get("latest_history", {}).get("status"):
        return f'backfill status_authority from latest_history and reconcile to {task.get("latest_history", {}).get("status")}'
    return 'reconcile card, directory, and receipt states using the single authoritative source'


def suggested_authority_source(task):
    if not task.get("needs_manual_review"):
        return None
    if task.get("status_authority"):
        return task.get("status_authority")
    if task.get("latest_history") and task.get("latest_history", {}).get("authority"):
        return f'latest_history.{task.get("latest_history", {}).get("authority")}'
    if task.get("receipt_statuses"):
        return 'agent_receipt.status'
    if task.get("directory_state"):
        return 'directory_state'
    return 'human_decision_required'


def main() -> int:
    repo_root = Path(__file__).resolve().parents[1]
    contract = load_lifecycle_contract(repo_root)
    canonical_dirs = contract["canonical_dirs"]
    terminal_statuses = contract["terminal_statuses"]
    status_bucket_mapping = contract["status_bucket_mapping"]
    legacy_statuses = contract["legacy_statuses"]
    legacy_canonical_equivalent = contract["legacy_canonical_equivalent"]
    tasks_root = repo_root / "control_plane" / "tasks"
    receipts_root = repo_root / "control_plane" / "receipts"
    if not tasks_root.exists():
        print(f"ERROR: tasks root not found: {tasks_root}")
        return 2

    dispatcher_receipts = []
    if receipts_root.exists():
        dispatcher_receipts = [
            parse_receipt(path)
            for path in sorted(receipts_root.glob("*dispatcher_receipt.md"))
        ]

    issues = []
    scanned = 0
    task_views = {}

    for state_dir in canonical_dirs:
        directory = tasks_root / state_dir
        if not directory.exists():
            issues.append(make_finding(
                {
                    "path": str(directory),
                    "directory_state": state_dir,
                    "card_status": None,
                    "receipt_statuses": [],
                    "status_authority": None,
                    "latest_history": None,
                    "task_id": None,
                },
                severity="warn",
                type="missing_directory",
                message=f"missing tasks directory: {state_dir}",
            ))
            continue

        for path in sorted(directory.glob("*.json")):
            scanned += 1
            data, err = load_json(path)
            if err:
                issues.append(make_finding(
                    {
                        "path": str(path),
                        "directory_state": state_dir,
                        "card_status": None,
                        "receipt_statuses": [],
                        "status_authority": None,
                        "latest_history": None,
                        "task_id": path.stem,
                    },
                    severity="error",
                    type="invalid_json",
                    message=err,
                ))
                continue

            card_status = data.get("status")
            status_authority = data.get("status_authority")
            task_id = data.get("task_id", path.stem)
            history = data.get("status_history") or []
            latest_history = history[-1] if history else None
            receipt_matches = find_receipt_matches(dispatcher_receipts, str(task_id), path.stem)
            receipt_statuses = sorted({m["status"] for m in receipt_matches if m.get("status")})
            receipt_names = [m["name"] for m in receipt_matches]

            base = {
                "task_id": task_id,
                "path": str(path),
                "directory_state": state_dir,
                "card_status": card_status,
                "receipt_statuses": receipt_statuses,
                "status_authority": status_authority,
                "latest_history": latest_history,
            }

            task_views[str(task_id)] = {
                "task_id": task_id,
                "path": str(path),
                "directory_state": state_dir,
                "card_status": card_status,
                "receipt_statuses": receipt_statuses,
                "status_authority": status_authority,
                "latest_history": latest_history,
                "receipts": receipt_names,
                "authoritative_state_guess": None,
                "finding_types": [],
                "severity_counts": {},
                "is_consistent": True,
                "needs_manual_review": False,
                "manual_review_reason": None,
                "auto_resolution_hint": None,
                "suggested_authority_source": None,
            }

            if card_status is None:
                issues.append(make_finding(
                    base,
                    severity="error",
                    type="missing_status",
                    message="task card missing status field",
                ))
                continue

            canonical_bucket = status_bucket_mapping.get(card_status, card_status)

            if card_status in legacy_statuses:
                # A-1a: a legacy status is a readonly detection input, never a canonical write target.
                issues.append(make_finding(
                    base,
                    severity="warn",
                    type="legacy_status_in_use",
                    message=(
                        f"card declares legacy status {card_status!r} (readonly detection input); "
                        f"canonical equivalent is {legacy_canonical_equivalent.get(card_status)!r}"
                    ),
                ))

            if canonical_bucket != state_dir:
                issues.append(make_finding(
                    base,
                    severity="warn",
                    type="directory_status_mismatch",
                    message=f"directory={state_dir} but card status={card_status} (canonical bucket={canonical_bucket})",
                ))

            if state_dir in terminal_statuses and card_status not in terminal_statuses:
                issues.append(make_finding(
                    base,
                    severity="warn",
                    type="terminal_directory_nonterminal_card_status",
                    message=f"terminal archive directory {state_dir} contains non-terminal card status {card_status}",
                ))

            if card_status in terminal_statuses and state_dir not in terminal_statuses:
                issues.append(make_finding(
                    base,
                    severity="warn",
                    type="nonterminal_directory_terminal_card_status",
                    message=f"non-terminal directory {state_dir} contains terminal card status {card_status}",
                ))

            if not receipt_matches:
                issues.append(make_finding(
                    base,
                    severity="warn",
                    type="missing_dispatcher_receipt",
                    message="no matching dispatcher receipt found",
                ))
            else:
                if not receipt_statuses:
                    issues.append(make_finding(
                        base,
                        severity="warn",
                        type="dispatcher_receipt_missing_status",
                        receipts=receipt_names,
                        message="matching dispatcher receipt exists but no status line was parsed",
                    ))
                elif card_status not in receipt_statuses:
                    issues.append(make_finding(
                        base,
                        severity="warn",
                        type="card_receipt_status_mismatch",
                        receipts=receipt_names,
                        message=f"card status {card_status} not found in matching dispatcher receipt statuses {receipt_statuses}",
                    ))
                if state_dir not in receipt_statuses:
                    issues.append(make_finding(
                        base,
                        severity="warn",
                        type="directory_receipt_status_mismatch",
                        receipts=receipt_names,
                        message=f"directory state {state_dir} not found in matching dispatcher receipt statuses {receipt_statuses}",
                    ))

    grouped = defaultdict(list)
    for issue in issues:
        grouped[str(issue.get("task_id"))].append(issue)

    tasks = []
    for task_id, task_view in sorted(task_views.items()):
        task_issues = grouped.get(task_id, [])
        task_view["finding_types"] = sorted({issue["type"] for issue in task_issues})
        task_view["severity_counts"] = dict(Counter(issue["severity"] for issue in task_issues))
        task_view["authoritative_state_guess"] = authoritative_state_guess(task_view)
        task_view["is_consistent"] = not task_issues
        task_view["needs_manual_review"] = bool(task_issues) and not task_view.get("status_authority")
        task_view["manual_review_reason"] = manual_review_reason(task_view, task_issues, terminal_statuses) if task_view["needs_manual_review"] else None
        task_view["auto_resolution_hint"] = auto_resolution_hint(task_view)
        task_view["suggested_authority_source"] = suggested_authority_source(task_view)
        tasks.append(task_view)

    manual_review_tasks = [task for task in tasks if task.get("needs_manual_review")]
    consistent_task_count = sum(1 for task in tasks if task.get("is_consistent"))
    inconsistent_task_count = sum(1 for task in tasks if not task.get("is_consistent"))
    manual_review_task_count = len(manual_review_tasks)
    auto_resolvable_tasks = [
        task for task in tasks
        if (not task.get("is_consistent")) and (not task.get("needs_manual_review"))
    ]
    auto_resolvable_task_count = len(auto_resolvable_tasks)
    suggested_authority_source_counts = dict(Counter(
        task.get("suggested_authority_source")
        for task in manual_review_tasks
        if task.get("suggested_authority_source")
    ))
    auto_resolution_hint_counts = dict(Counter(
        task.get("auto_resolution_hint")
        for task in auto_resolvable_tasks
        if task.get("auto_resolution_hint")
    ))

    issue_type_counts = Counter(issue["type"] for issue in issues)
    severity_counts = Counter(issue["severity"] for issue in issues)

    print(json.dumps({
        "summary": {
            "tasks_root": str(tasks_root),
            "receipts_root": str(receipts_root),
            "dispatcher_receipts_scanned": len(dispatcher_receipts),
            "lifecycle_contract_path": contract.get("contract_path"),
            "lifecycle_contract_loaded": contract.get("loaded"),
            "scanned_cards": scanned,
            "issue_count": len(issues),
            "consistent_task_count": consistent_task_count,
            "inconsistent_task_count": inconsistent_task_count,
            "manual_review_task_count": manual_review_task_count,
            "auto_resolvable_task_count": auto_resolvable_task_count,
            "suggested_authority_source_counts": suggested_authority_source_counts,
            "auto_resolution_hint_counts": auto_resolution_hint_counts,
            "severity_counts": dict(severity_counts),
            "issue_type_counts": dict(issue_type_counts),
        },
        "tasks": tasks,
        "manual_review_tasks": manual_review_tasks,
        "auto_resolvable_tasks": auto_resolvable_tasks,
        "findings": issues,
    }, ensure_ascii=False, indent=2))

    return 1 if any(i["severity"] == "error" for i in issues) else 0


if __name__ == "__main__":
    sys.exit(main())
