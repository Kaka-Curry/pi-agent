# READY Queue Template

- Template status: ACTIVE
- Queue class: Class-B / control-plane-only

## Required fields

- Task ID
- Requested objective
- Authorized scope
- Approval ceiling
- Declared target set
- Non-goals
- Stop conditions
- Expected receipt path

## Ready-state rule

Do not move a task from template to live ready state until every required field is filled concretely.
