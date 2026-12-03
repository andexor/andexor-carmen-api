<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Fifth audit, fixed by class

**Feature Branch**: `177-audit5-classes`

**Created**: 2026-12-03

**Status**: Implemented.

**Input**: Issue #177. A Ponytail audit of the whole repo. Every instance of each kind of finding is fixed, and each kind gets a rule and a test. This spec changes `specs/013-csv-import/spec.md`, `specs/025-service-proposals/spec.md`, `specs/036-proposals-once/spec.md`, and `specs/060-true-old-value/spec.md`.

## Requirements

### A write holds what it decided

- **FR-001**: A delete with a timeline entry is written only while every column the entry names, the owner and the status among them, still holds the value that was read. Otherwise it is read again.
- **FR-002**: An edit or a delete that names the services of a deal or an agreement is written only while those service rows are as read.
- **FR-003**: A change of a fact's key or value checks the value against the key the fact will have, and holds both.
- **FR-004**: The statements of a stage move are always added to the batch of the write that may cause it.
- **FR-005**: A delete that a record added meanwhile blocks is answered 409.
- **FR-006**: The undo of an import, the uptime checks, and the stopping of stuck runs count what their writes stored.
- **FR-007**: A proposals start that cannot be queued restores the record it replaced, and only while the record still holds its own start.
- **FR-008**: A contact written by an import carries `contact.import_batch_id`. Undo keeps a company with any other contact.

### Work that stops halfway is finished

- **FR-009**: A research run that is delivered again after it succeeded starts the scoring runs that wait for it.
- **FR-010**: The write that completes a one-time agreement sets `agreement.proposals_due_at`. A proposals job empties it when it starts. The scheduler's step `queue_due_proposals` queues a job that is still due after 60 minutes; its answer counts them in `proposals`. A job that fails after it started is still not retried.
- **FR-011**: Every proposals message carries the moment of its start (`at`). A fresh job that is delivered again sends no second email and uses the runs its first delivery made.

### Input is bounded at the boundary

- **FR-012**: A number in a body is at most 10^15 either way; `term_months` is 1 to 1200; `renewal_notice_days` and the setting `renewal.default_notice_days` are 0 to 3650; a cursor is 0 to 10^9. Anything else is refused.
- **FR-013**: A rubric configuration that is nested too deeply or holds too large a number is refused, not a 500.
- **FR-014**: A prompt's own tags in outside text are disarmed in one pass.
- **FR-015**: A website with "://" in its path or query is read as an address.
- **FR-016**: A provider's reply that is no JSON keeps its status; a 200 that is no JSON fails the run.

### The pipeline and the scripts

- **FR-017**: A newer run of the preview job does not cancel a waiting one.
- **FR-018**: `deploy-prod.sh` runs only on the current `main` with no local changes.
- **FR-019**: Every shell script stops at a failed command and says where. `migrate.py` says which call failed.

### Endpoints

None are added, and no action changes.

## Data model

Migration `0048_audit5_marks` adds `contact.import_batch_id` and `agreement.proposals_due_at`. Both are added columns, so the code that runs keeps working. A contact imported before the migration has no mark, so an undo of such an import keeps its company.

## How this breaks

- A delete of a record that is edited again and again is read up to three times and then answered 409.
- A proposals start refused as recent leaves the mark; the scheduler tries again each hour until a job starts.
- A queue delivery that dies twice still leaves its run to `stop_stuck_runs`, which fails it where a person can see it.

## Success Criteria

- **SC-001**: `./test-unit.sh` passes, with no type errors.
- **SC-002**: `./deploy-prev.sh` passes.
