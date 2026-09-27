# Queue Item

- Task ID: CONTROL-BOOTSTRAP
- Status: INBOX
- Requested by: Kaka
- Objective: Create the minimal runnable control-plane queue and runtime skeleton.
- Scope: Governance files and directory skeleton only.
- Non-goals: No business-code changes; no output refresh; no holdings/trades/scoring/scheduling writes.
- Approval class: B
- Assigned agent: Hermes
- Inputs:
  - control_plane/CONTROL_PLANE_CHARTER.md
- Expected outputs:
  - control_plane/queue/*
  - control_plane/runtime/*
  - minimal README files
- Stop conditions:
  - Any step proposes changes outside control_plane/
  - Any business or production file is touched
- Next action: Promote to READY after review.
