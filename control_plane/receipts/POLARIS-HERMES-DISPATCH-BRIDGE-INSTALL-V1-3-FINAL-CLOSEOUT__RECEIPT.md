# Receipt — POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT

- Task ID: POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT
- Subject card: POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3
- Agent: Hermes
- Approval class: Class-B
- Execution mode: PROPOSAL_ONLY
- Authority: controller task card of the same task id, `Authorization: Kaka *** approval`, received 2026-09-24T20:16:53+08:00
- Written by: Hermes; content revisions complete 2026-09-24T20:18:31+08:00 (final file mtime reported with the delivery)
- **Result: completed**

Scope of this closeout: one append-only block on the subject active card, plus this task's own lifecycle records.
No bridge invocation, no dry-run, no dispatch, no pytest, no Hermes session, no model call. Every number below was
measured on this machine with `shasum -a 256`, `wc` and `stat`; none is estimated.

---

## 1. Exact write scope — what was created and what was modified

Three files created, one file appended to. Nothing else in the control plane moved.

| Action | Path | SHA-256 (after) | Lines | Bytes |
|---|---|---|---|---|
| create | `control_plane/queue/inbox/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT__INBOX.md` | `378e4fd0284c9a83c635dfda5e127a229d12cf66c1936301e7ec8c40c32e184e` | 90 | 4,428 |
| create | `control_plane/queue/ready/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT__READY.md` | `a84e22a27881a6419be938eec252bb7d506211c07806307b45d7de103fd90d0d` | 44 | 2,213 |
| create | `control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT.md` | `72bae44926a643a30834b022801cbe6399058f3ab985ff8ac7b84ef594670141` | 47 | 2,681 |
| **append only** | `control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md` | `34744a80…` → `768408dda202d404127cbd8f37e986025d47afca76224572d55c959e07f95c18` | 109 → 138 | 6,649 → 8,981 |
| create | `control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT__RECEIPT.md` (this file) | see section 12 | see section 12 | see section 12 |

Appended bytes on the subject card: **2,332 bytes / 29 lines**, being a blank line, a `---` rule, and the
"Closeout block" section. No existing byte was edited, reordered or removed.

Tree accounting: `control_plane` held 184 files before this closeout and 187 after — the three created lifecycle
records. Removed files: 0.

---

## 2. Verification item 1 — hashes before and after (five protected artifacts)

Measured at baseline `2026-09-24T20:17:07+08:00` and again after the closeout at `2026-09-24T20:18:12+08:00`.

| Path | SHA-256 before | SHA-256 after | Bytes | Verdict |
|---|---|---|---|---|
| `control_plane/task_dispatcher.py` | `3d72543ceafbeaeb340f5f436395105eb4d75cb37709e10b52c8e0f8c00f65d8` | same | 25,435 | unchanged |
| `control_plane/hermes_dispatcher_bridge.py` | `73d418ca0af9f9c922feb43418ceece537d76262d2830b7e5eb2c280e9111bbc` | same | 47,640 | unchanged |
| `control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md` | `bf35e9068deca86562861c89a03bf4165a374ee95986d33c2f3976a78fb9f7e3` | same | 3,186 | unchanged |
| `control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__RECEIPT.md` | `3699ba4c31e9e3eb8f9ad361aa16ffd8d07f523aaf06a49868a0910385b97681` | same | 15,944 | unchanged |
| `control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__RECEIPT.md` | `8253ded684942121c57fe719df2a4c3b37d858729b71dc898043a30556ae0fc7` | same | 22,175 | unchanged |

All five are byte-identical before and after. The size column is given once because it too is unchanged.

## 3. Verification item 2 — both historical receipts are byte-identical

- Installation receipt: `control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__RECEIPT.md`
  sha256 `3699ba4c31e9e3eb8f9ad361aa16ffd8d07f523aaf06a49868a0910385b97681`, 15,944 bytes — the same value
  recorded when it was delivered, and the same value before and after this closeout.
- Revalidation receipt: `control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__RECEIPT.md`
  sha256 `8253ded684942121c57fe719df2a4c3b37d858729b71dc898043a30556ae0fc7`, 22,175 bytes — same before and after.

Neither receipt was opened for writing, moved, renamed or deleted. Neither is referenced by this closeout except
as read-only evidence.

## 4. Verification item 3 — the pre-closeout card content is an exact prefix of the final card

| Measurement | Value |
|---|---|
| Pre-closeout card | sha256 `34744a80a0747e1b112c5aec0f70e5483a97568c9f7986314cef5b58c670b4a5`, 109 lines, 6,649 bytes |
| `head -c 6649` of the final card | sha256 `34744a80a0747e1b112c5aec0f70e5483a97568c9f7986314cef5b58c670b4a5` |
| Expected | identical to the pre-closeout hash |
| Final card | sha256 `768408dda202d404127cbd8f37e986025d47afca76224572d55c959e07f95c18`, 138 lines, 8,981 bytes |

The first 6,649 bytes of the final card hash to exactly the pre-closeout digest, so the entire historical content
— the original installation record and the earlier revalidation note — survives byte-for-byte as a prefix, and
the only change is the 2,332-byte closeout block at the end. The card's historical status text
(`AWAITING_APPROVAL`, then `READY_FOR_CONTROLLER_CLOSEOUT`) was not edited; the new block states the current
status instead.

## 5. Verification item 4 — no bridge dispatch, dry-run, pytest, Hermes or LLM run

No bridge command, no `--dry-run`, no dispatcher invocation, no pytest run, no Hermes session and no model call
was executed for this closeout. The work consisted of file reads, three file creations, one append, and the hash
and listing measurements reported here. The card's item 4 explicitly forbids such runs and makes them a stop
condition; nothing was needed from the toolchain to close a card whose evidence already existed.

Consequently this receipt quotes **no** gate verdict, exit code or check count as a product of this task. The
`dry_run_ready` / `decision=DISPATCH` / 21 checks / 0 failures figures cited in the closeout block are the
historical result of `POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION`, reproduced from that task's
receipt.

## 6. Verification item 5 — no task-state directory changed

| Directory | Before | After |
|---|---|---|
| `control_plane/tasks/pending` | 0 | 0 |
| `control_plane/tasks/running` | 0 | 0 |
| `control_plane/tasks/completed` | 5 | 5 |
| `control_plane/tasks/failed` | 0 | 0 |
| `control_plane/tasks/awaiting_approval` | 1 | 1 |

No task was created under any `tasks/` lane by this closeout, and no existing task file was touched. The
`queue/inbox` and `queue/ready` counts rose by one each because this task's own request and ready records live
there (6→7 and 7→8); the `active` and `receipts` directories likewise gained the two records listed in section 1.
These are governance records, not dispatch state.

## 7. Verification item 6 — no `.pyc` file created, deleted or modified

Inventory of every `.pyc` under `control_plane/` and `tests/`, before and after (identical in both measurements):

| SHA-256 (first 16) | Bytes | mtime | Path |
|---|---|---|---|
| `d77e1efa39dee01c` | 58,323 | 2026-09-24 20:11:42 | `control_plane/__pycache__/hermes_dispatcher_bridge.cpython-314.pyc` |
| `8e09190905f029ba` | 31,463 | 2026-09-24 20:11:43 | `control_plane/__pycache__/task_dispatcher.cpython-314.pyc` |
| `d9ec3f11d4bfec77` | 19,245 | 2026-09-24 19:22:59 | `control_plane/runtime/__pycache__/polaris_dashboard.cpython-313.pyc` |
| `d9ec3f11d4bfec77` | 19,245 | 2026-09-24 19:22:59 | `control_plane/backups/20260923-185328__POLARIS-BASELINE/runtime/__pycache__/polaris_dashboard.cpython-313.pyc` |
| `89947e9cd0b73499` | 90,339 | 2026-09-24 20:11:43 | `tests/__pycache__/test_control_plane_state_machine.cpython-314-pytest-9.0.2.pyc` |
| `84ab66b38576f486` | 171,343 | 2026-09-24 20:11:38 | `tests/__pycache__/test_hermes_dispatcher_bridge.cpython-314-pytest-9.0.2.pyc` |

Six files before, six after; every hash, size and mtime identical. No cache was cleaned, and none was created:
because no Python module in the repository was imported during this closeout, no bytecode was written. This
closeout therefore leaves the cache question raised by the earlier alignment card exactly as it found it.

`.pytest_cache` was likewise untouched: `v/cache/nodeids` stayed at its 2026-09-24 20:14:52 mtime and
`v/cache/lastfailed` at 2026-09-24 18:56:21.

## 8. Write-window census — exactly four paths changed

Every file under `control_plane/` with an mtime at or after `2026-09-24 20:16:00`, i.e. the whole closeout window:

1. `control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT.md` (created)
2. `control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md` (appended)
3. `control_plane/queue/inbox/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT__INBOX.md` (created)
4. `control_plane/queue/ready/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT__READY.md` (created)

Four paths, all four inside the Authorized Write Scope. This receipt is the fifth and last write of the task; it
is created after the census above, which is why it does not appear in that list, and it is listed in section 1.
With this receipt the control plane holds **188 files** (184 before the closeout + 3 lifecycle records + this
receipt).

## 9. Zero-dispatch proof

- No dispatcher run: no `task_dispatcher` invocation, no bridge invocation, no `--dry-run`, in this or any step
  of the closeout.
- No dispatch side effect exists to show: `tasks/pending/` is empty (section 6), no new
  `*_bridge_audit.jsonl`, no `bridge_receipt_path`, `agent_receipt_path` or `dispatcher_log_path` was produced by
  this task — the bridge was never executed, so it emitted nothing.
- No real agent: `--hermes-bin` was not used at all; no Hermes session and no model call occurred.
- No task was self-signed: the authorization for this closeout is the controller's card of the same task id.

## 10. Append-only construction of the closeout block

The block was added by matching the card's final historical line and re-stating it followed by the new block, so
the operation is a pure suffix append. It contains, as the card requires: current status COMPLETED / CLOSED;
closeout authority (Kaka controller decision); closeout basis (the revalidation task); the revalidation result
(`dry_run_ready`, `decision=DISPATCH`, 21 checks, 0 failures); the scope gate
(`scope.inside_class_b_envelope` passed for `control_plane/`, `tests/`, `docs/`); the statement that no real
Hermes/LLM invocation, no pending task creation and no dispatch occurred; the statement that both historical
receipts remain unchanged, with their hashes; and the statement that the closeout authorizes no trading,
holdings, scoring, production-scheduling, publish-policy, PI Agent or production-execution action.

## 11. Deviations and disclosures

1. **No gate verdict for this task.** Unlike the two preceding cards, this one was closed without a bridge
   admission run, because the card forbids it (item 4) and the stop conditions make such a run a halt. The
   READY record states this explicitly rather than quoting a verdict that was never produced.
2. **`authorization_ref` resolves to the subject card.** `control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md`
   is the on-disk record named as the authorization reference in the inbox record's controller block. The
   governing authority is the controller's written card of this task id, which exists only as the text conveyed
   to Hermes; the reference therefore points at the closest existing record, and that record is also the subject
   of the closeout.
3. **Counts in `queue/` and `active/` rose by one each.** Recorded in section 6 so the growth is attributable;
   these directories are not the `tasks/` dispatch lanes the card protects.
4. **Timestamps.** Baseline measurement `2026-09-24T20:17:07+08:00`; the three lifecycle records and the card
   append were written at `2026-09-24T20:17:26+08:00` (identical mtimes, one batch); post-closeout measurement
   `2026-09-24T20:18:12+08:00`; final integrity sweep `2026-09-24T20:18:36+08:00`. The card's closeout-block
   header carries the measured append mtime, `2026-09-24T20:17:26+08:00`.
5. **Nothing was cleaned up.** No cache, bytecode or temporary repository artifact was removed, per the card's
   item 6 and its stop condition on cache cleanup. Working files used while preparing the closeout live outside
   the repository (the Hermes scratch directory) and none was created inside it during the closeout window
   (section 8).

## 12. Self-reference

This receipt's own digest is deliberately not self-referential: it cannot contain its own final hash. The
authoritative value is computed after the last write and reported outside the file:

- Path: `control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT__RECEIPT.md`
- SHA-256, lines and bytes: see the post-write measurement reported with the delivery of this task.

## 13. Limits of this receipt

This receipt closes a governance record. It verifies nothing about the bridge's behaviour, because nothing was
run; it does not re-litigate the revalidation, whose evidence is its own receipt; and it neither grants nor
extends any authorization. The bridge installation remains exactly what it was before this card: delivered,
revalidated, and — as of this closeout — closed. Any further change to the bridge requires a new controller card.
