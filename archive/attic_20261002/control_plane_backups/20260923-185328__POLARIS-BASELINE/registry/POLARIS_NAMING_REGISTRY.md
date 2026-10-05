# POLARIS Naming Registry

- System: 北极星系统 / Polaris System
- Registry status: ACTIVE
- Owner: Polaris Control Plane
- Change authority: Class-B, control_plane-only approval
- Created by task: POLARIS-B-NAMING-GOVERNANCE

## Registered names

| Name | Type | Canonical form | Status | Owner | Notes |
|---|---|---|---|---|---|
| Polaris System | System name | 北极星系统 / Polaris System | ACTIVE | Polaris Control Plane | Canonical bilingual system identity |
| POLARIS | Identifier prefix | POLARIS | RESERVED | Polaris Control Plane | Reserved for control-plane task, route, receipt, and runtime identifiers |
| POLARIS-NAMING-REGISTRY | Historical task ID | POLARIS-NAMING-REGISTRY | COMPLETED | Polaris Control Plane | A-stage naming registration task; immutable historical identifier |
| POLARIS-B-NAMING-GOVERNANCE | Governance task ID | POLARIS-B-NAMING-GOVERNANCE | ACTIVE | Polaris Control Plane | B-stage naming governance task |
| POLARIS_NAMING_REGISTRY | Registry artifact | POLARIS_NAMING_REGISTRY.md | ACTIVE | Polaris Control Plane | Canonical registry artifact |
| POLARIS_NAMING_POLICY | Policy artifact | POLARIS_NAMING_POLICY.md | ACTIVE | Polaris Control Plane | Canonical naming policy artifact |

## Reserved forms

- `POLARIS-*` task identifiers are reserved for Polaris control-plane work.
- `POLARIS_*` artifact stems are reserved for canonical Polaris governance and runtime records.
- `Polaris System` and `北极星系统 / Polaris System` are canonical system display names.

## Registration rules

- Add a registry row before creating a new canonical Polaris identifier or artifact stem.
- Preserve historical identifiers, paths, and receipts; never rename them to satisfy a new convention.
- Mark deprecated forms as `DEPRECATED`; do not silently reuse them.
- Record the creating task ID and change authority for every new canonical row.
