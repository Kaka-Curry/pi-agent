# POLARIS Queue Dispatch Policy

- System: 北极星系统 / Polaris System
- Dispatch policy status: ACTIVE
- Established by: POLARIS-E-AUTONOMOUS-BUILD-QUEUE

## Dispatch gate

A task may be dispatched only when all of the following are true:

1. Scope is fully inside `control_plane/`.
2. Approval ceiling does not exceed class B.
3. Declared target set is explicit.
4. Non-goals and stop conditions are written.
5. Required evidence paths are known in advance.

## Dispatch outcomes

- `DISPATCH`: task may enter execution.
- `HOLD`: task is valid but waiting on missing evidence or sequencing.
- `REJECT`: task violates scope, approval, or business-state boundaries.

## Recording rule

Every dispatch decision must be recoverable from files alone, without depending on chat context.
