# POLARIS Queue Dispatch Policy

- System: 北极星系统 / Polaris System
- Dispatch policy status: ACTIVE
- Established by: POLARIS-E-AUTONOMOUS-BUILD-QUEUE
- Last amended: 2026-09-27 by POLARIS-ROLE-REALIGN-V1 (Class-B envelope: execution mode settled, G7 closed)
- Prior amendment: 2026-09-24 by POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1 (Class-B repository envelope)

## Dispatch gate

A task may be dispatched only when all of the following are true:

1. Scope is admissible: every declared allowed path lies inside the Class-B repository envelope
   (`control_plane/`, `tests/`, `docs/`) defined below, and no declared path touches a protected domain.
2. Approval ceiling does not exceed class B.
3. Declared target set is explicit.
4. Non-goals and stop conditions are written.
5. Required evidence paths are known in advance.

## Class-B repository envelope

Amendment of 2026-09-24 (card `POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1`), replacing the former
condition "scope is fully inside `control_plane/`":

1. Every requested allowed path must be under exactly one of:
   - `control_plane/`
   - `tests/`
   - `docs/`
2. Paths outside this allowlist must be rejected.
3. The following protected domains remain categorically forbidden, including if a path falls under an
   otherwise permitted top-level directory:
   - holdings
   - trading
   - scoring_math
   - production_scheduling
   - publish_policy
   - PI Agent authoritative portfolio records
4. This amendment applies to Class-B tasks **in any task mode**. `EXECUTION_AUTHORIZED` is admissible
   inside the envelope, subject to the standing constraints: approval class ≤ B, an owner-issued
   authorization block present and unexpired, `execution_authorized` consistent with `task_mode`, every
   declared path inside one of the three roots, and no declared path touching a protected domain.
   Approval classes C and D remain manual-only and are never auto-dispatched.

   **Decision record (G7 closed, 2026-09-27, owner: Kaka; card `POLARIS-ROLE-REALIGN-V1`):** the earlier
   wording of this item — that the amendment "must not authorize `EXECUTION_AUTHORIZED` tasks" — is
   **withdrawn**. The owner's ruling: the Class-B envelope executor needs an execution mode, otherwise no
   construction work inside the envelope can ever be dispatched. The gate in
   `control_plane/hermes_dispatcher_bridge.py` already behaved this way (scope envelope applied uniformly to
   every task mode; only the ≤ B ceiling and the `execution_authorized` / `task_mode` consistency rule are
   additionally enforced for execution mode). Observed 2026-09-27 with a Class-B request declaring
   `task_mode = EXECUTION_AUTHORIZED` and `execution_authorized = true`, allowed paths inside the envelope:
   `rc=5 status=dry_run_ready failed=[]`. Policy text and implementation now agree.
   What this decision does **not** do: it grants nothing to any specific agent. Execution identity inside the
   envelope is `Cursor` (the only slot with hands); the controller slot emits `PROPOSAL_ONLY` only; the bridge
   validates authorizations and never issues them. In the same realignment, four open cards previously
   carrying `EXECUTION_AUTHORIZED` under `Perplexity` were re-registered as `PROPOSAL_ONLY` under `Cursor`
   (`granted: []`) — see `control_plane/receipts/POLARIS-ROLE-REALIGN-V1_receipt.md`.
   Unresolved governance conflicts still stop at `awaiting_approval` (item 5).
5. This amendment does not remove:
   - explicit controller/orchestrator authorization requirements
   - expiry checks
   - duplicate-task protection
   - receipt requirements
   - dispatcher validation
   - single-card dispatch requirements
   - `awaiting_approval` stop behavior for any unresolved governance conflict
6. `tests/` and `docs/` are permitted **only as repository support artifacts**. This does not authorize
   changes to trading, portfolio, scoring, production scheduling, publishing, or any business-domain
   artifact.

### Implementation status (amended 2026-09-27 by `POLARIS-ROLE-REALIGN-V1`)

The envelope above is the contract; the gate is implemented in code. The note recorded 2026-09-24 — that the
dispatch gate in `control_plane/hermes_dispatcher_bridge.py` still enforced the pre-amendment rule
(`control_plane/` only), so that a request declaring `tests/` or `docs/` was refused — **no longer holds**.
The gate was brought into line by the follow-up work of
`POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1`, and the three-root envelope is now the live
behaviour:

- `tests/test_hermes_dispatcher_bridge.py::test_envelope_admits_every_permitted_root` — parametrized over
  `control_plane/receipts/`, `tests/test_hermes_dispatcher_bridge.py`, `docs/hermes_dispatcher_bridge.md`;
  each reaches `status = dry_run_ready` with `failed_checks == []`.
- `tests/test_hermes_dispatcher_bridge.py::test_envelope_admits_a_request_declaring_tests_and_docs_together`.
- `tests/test_hermes_dispatcher_bridge.py::test_gate_labels_the_scope_check_as_the_class_b_envelope`
  (the check is named `scope.inside_class_b_envelope`; `scope.inside_control_plane` is gone).
- Outside the three roots — e.g. `output/audit/probe.md`, `tests_old/test_legacy.py`, `docs_archive/old.md` —
  is still refused, and `../data/holdings.json` still fails the envelope plus the protected-domain check.

Evidence trail of the earlier state: `control_plane/receipts/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__RECEIPT.md`.

**Governance closure (2026-09-27).** The open item G7 — whether a Class-B envelope task may carry
`EXECUTION_AUTHORIZED` — has been ruled by the owner (Kaka): **yes**, subject to the standing constraints
(approval class ≤ B, owner-issued unexpired authorization, `execution_authorized` consistent with
`task_mode`, all paths inside the three envelope roots, no protected domain). The ruling is recorded in item 4
of §Class-B repository envelope above; the gate behaviour described in this section is the implementation it
endorses. The "undecided governance item" state recorded in this file on 2026-09-27 earlier the same day no
longer applies.

## Dispatch outcomes

- `DISPATCH`: task may enter execution.
- `HOLD`: the request is valid but cannot dispatch yet — an expired authorization window (`expires_at`) or a
  duplicate `task_id` without `--overwrite`. The item is written to `queue/blocked/…__HOLD.md` as `BLOCKED`
  with `status=awaiting_approval` and bridge exit code 3.
- `REJECT`: a boundary violation — any path outside the three envelope roots (`scope.*`), any protected
  domain, a missing or unresolvable authorization block (`controller_authorization`, `authorization_ref.*`),
  an approval class above B (`approval_ceiling`), an `execution_authorized` inconsistent with `task_mode`,
  a malformed `task_id`, or a stale agent receipt. Written as `REJECTED`, bridge exit code 2.
- A task mode is **not** a rejection reason: `EXECUTION_AUTHORIZED` inside the envelope is admissible
  provided the approval class is ≤ B, the authorization block is owner-issued and unexpired, and no
  protected domain is touched (G7 ruling, 2026-09-27 — see §Class-B repository envelope).

Observed gate classification (probe, 2026-09-27, self-contained against a scratch root; no repository writes):

| request | decision (failed check) |
|---|---|
| class B, `EXECUTION_AUTHORIZED`, owner auth, in-envelope, future `expires_at` | `DISPATCH` |
| class B, `PROPOSAL_ONLY`, same envelope | `DISPATCH` |
| `approval_class=C` | `REJECT` (`approval_ceiling`) |
| `execution_authorized=false` with `task_mode=EXECUTION_AUTHORIZED` | `REJECT` (`execution_authorized_consistent`) |
| authorization block absent | `REJECT` (`controller_authorization`) |
| authorization `expires_at` in the past | `HOLD` (`expires_at`) |
| `allowed_paths` = `output/audit/` | `REJECT` (`scope.inside_class_b_envelope`) |
| `allowed_paths` = `control_plane/holdings/` | `REJECT` (`protected_domain`) |

## Recording rule

Every dispatch decision must be recoverable from files alone, without depending on chat context.
