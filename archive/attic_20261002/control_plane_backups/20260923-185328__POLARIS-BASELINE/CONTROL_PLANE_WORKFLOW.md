# Polaris Control Plane Workflow

- System: 北极星系统 / Polaris System

## Purpose

This document describes the standard path from a user objective to routed agent execution under the control plane.

## Standard flow

1. User states an objective.
2. The central controller classifies the task, identifies scope, non-goals, approval class, and likely agents.
3. A queue item is created in `control_plane/queue/inbox/`.
4. If the task is valid, it is normalized into `ready/` and assigned a route record.
5. For non-trivial work, an active task card is created in `control_plane/active/`.
6. The selected executor performs only the scoped work.
7. Evidence is written to disk: logs, reports, hashes, baselines, or backups as needed.
8. The controller validates the result against gates and either closes, blocks, escalates, or rolls back the task.

## Routing logic

- Use Hermes for repository-local implementation and bounded code or governance work.
- Use WorkBuddy for external workflow facts when local state is insufficient.
- Use PI Agent for authoritative holdings and buy/sell truth.
- Use local analysis models for interpretation and summarization only.
- Keep cross-agent consistency, acceptance, and stop/go decisions with the central controller.

## Approval logic

- Class A: read-only discovery and planning.
- Class B: bounded repository-local implementation and tests.
- Class C: authorized audit/output overwrite with recovery.
- Class D: high-risk business or production change.

No example, template, or prior successful task automatically authorizes a higher class.

## Disk-first rule

Task continuity must come from on-disk artifacts rather than long chat history. When chat and disk disagree, re-check disk state before proceeding.

## Stop/go rule

The controller should stop and request approval whenever the next action would:
- broaden scope,
- change approval class,
- touch authoritative business state,
- overwrite outputs without approved recovery,
- or conflict with the task card or charter.
