# POLARIS Naming Policy

- System: 北极星系统 / Polaris System
- Policy status: ACTIVE
- Owner: Polaris Control Plane
- Applies to: `control_plane/` only
- Established by: POLARIS-B-NAMING-GOVERNANCE

## Purpose

Provide a stable, auditable naming convention for Polaris control-plane identities, task records, routes, receipts, registries, and governance artifacts.

## Canonical forms

| Object | Required form | Example |
|---|---|---|
| System display name | `北极星系统 / Polaris System` | North-star system identity |
| Task ID | `POLARIS-<AREA>-<PURPOSE>` | `POLARIS-B-NAMING-GOVERNANCE` |
| Registry or policy filename | `POLARIS_<AREA>_<TYPE>.md` | `POLARIS_NAMING_POLICY.md` |
| Route filename | `<TASK-ID>.route.md` | `POLARIS-B-NAMING-GOVERNANCE.route.md` |
| Receipt filename | `<TASK-ID>__<STAGE>-CLOSEOUT.md` | `POLARIS-B-NAMING-GOVERNANCE__B-CLOSEOUT.md` |

## Rules

1. Use uppercase `POLARIS` for identifiers and artifact stems.
2. Use hyphens in task IDs; use underscores in canonical artifact stems.
3. Use English ASCII tokens for identifiers; bilingual prose may appear in titles and descriptions.
4. Create a registry entry before using a new canonical name.
5. Do not rename historical IDs, paths, or receipts; register them as historical when necessary.
6. Keep all Polaris governance records under `control_plane/` unless a higher-scope authorization explicitly states otherwise.

## Change control

- A naming change requires a task card, route record, registry update, and acceptance receipt.
- Class-B authority is sufficient only for `control_plane/` naming records.
- Any change that affects business state, production systems, repository-wide paths, or historical artifact paths stops for explicit higher-scope authorization.
