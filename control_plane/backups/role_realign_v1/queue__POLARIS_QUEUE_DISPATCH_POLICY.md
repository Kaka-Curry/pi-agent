# POLARIS Queue Dispatch Policy

- System: 北极星系统 / Polaris System
- Dispatch policy status: ACTIVE
- Established by: POLARIS-E-AUTONOMOUS-BUILD-QUEUE
- Last amended: 2026-09-24 by POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1 (Class-B repository envelope)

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
4. This amendment applies only to Class-B `PROPOSAL_ONLY` or `READ_ONLY` tasks. It must not authorize
   `EXECUTION_AUTHORIZED` tasks.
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

### Implementation status (recorded 2026-09-24)

The envelope above is the contract; the gate is implemented in code. As of 2026-09-24 the dispatch gate in
`control_plane/hermes_dispatcher_bridge.py` still enforces the pre-amendment rule (`control_plane/` only),
because that file lay outside the write scope of the amending card. Until the gate is brought into line under
a separate authorization, a request declaring `tests/` or `docs/` is still refused by the bridge, whatever
this text says. Evidence and the exact remaining change:
`control_plane/receipts/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__RECEIPT.md`.

## Dispatch outcomes

- `DISPATCH`: task may enter execution.
- `HOLD`: task is valid but waiting on missing evidence or sequencing.
- `REJECT`: task violates scope, approval, or business-state boundaries — including any requested path outside
  the Class-B repository envelope, any path touching a protected domain, an approval class above B, or any
  execution mode other than `READ_ONLY` / `PROPOSAL_ONLY`.

## Recording rule

Every dispatch decision must be recoverable from files alone, without depending on chat context.
