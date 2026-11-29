<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Second audit, fix 6: an AI run never stays in progress forever

**Feature Branch**: `132-audit2-stuck-runs`

**Created**: 2026-11-29

**Status**: Implemented, and live on the preview.

**Input**: Issue #132. The audit of 2026-11-29, finding 6. Ed held it, asked why a message should go back on the queue when the aim is to stop, and on 2026-11-29 chose: fail the run now, and let the scheduler sweep what is left. No work is tried again. This spec changes `specs/009-ai-runs/spec.md` and `specs/015-scheduler-and-notifications/spec.md`. Where this spec and an earlier document differ, this spec governs.

## Why

When the first read of a run failed, the queue handler acknowledged the message and did nothing else. The run stayed `QUEUED`, with the scoring runs that waited for it, and was shown as in progress for good. A run that was cut off while `RUNNING` and whose message was used up stayed `RUNNING` the same way. Nothing ended such runs.

## User Scenarios and Testing

### User Story 1 - A run that cannot be read is ended at once (Priority: P1)

**Independent Test**: The unit test `test_a_run_that_cannot_be_read_is_ended_by_its_id_and_not_delivered_again`.

**Acceptance Scenarios**:

1. **Given** a queued run whose first read fails,\
   **When** its message is handled,\
   **Then** the run and the scoring runs that wait for it are marked `FAILED` by the run's id, the company's timeline gets an entry, and the message is acknowledged.
2. **Given** the run cannot be marked either, because the database is away,\
   **When** the message is handled,\
   **Then** nothing is raised, the message is acknowledged all the same, and the scheduler ends the run later. The work is not started a second time.

### User Story 2 - The scheduler stops what nothing works on (Priority: P1)

**Independent Test**: The unit test `test_the_scheduler_stops_runs_that_nothing_works_on`.

**Acceptance Scenarios**:

1. **Given** a run that has been `QUEUED` since more than 60 minutes, or `RUNNING` since more than 60 minutes,\
   **When** the scheduler runs,\
   **Then** the run is marked `FAILED` with "The run did not finish and was stopped", the scoring runs that wait for it are failed, the timeline gets an entry, and the Worker log a line.
2. **Given** the scheduler's answer,\
   **When** it is read,\
   **Then** `runs_stopped` says how many runs were stopped in this run, at most 25.

### Edge Cases

- A scoring run waits `QUEUED` while its research run works. A research run takes minutes, far less than the limit, so a waiting run is not stopped.
- A run that succeeded is never changed (`specs/055-audit2-fixes-1-2-3-7/spec.md`, FR-005).

## Requirements

### Functional Requirements

- **FR-001**: `process_run` MUST call `fail_unread_run(env, run_id)` and answer true when the first read of the run raised. `fail_unread_run` MUST NOT raise.
- **FR-002**: `fail_unread_run` MUST write, in one batch, the timeline entry, the failure of the waiting scoring runs, and the failure of the run, each only while the run is `QUEUED`.
- **FR-003**: `stop_stuck_runs(env)` MUST fail, through `fail_run`, every run that is `QUEUED` with a `created_at`, or `RUNNING` with a `started_at`, older than `STUCK_RUN_MINUTES` (60), at most 25 in one run of the scheduler.
- **FR-004**: The scheduler MUST run `stop_stuck_runs` as a step of its own, name it under `failed` when it raises, and answer `runs_stopped`.
- **FR-005**: No run is started again by either path.

### Endpoints

- `POST /api/v1/scheduler/run` (`MANAGE`): its answer has the new field `runs_stopped`.

### Not in this feature

- The limit as a setting. It is a constant with a `shortcut:` comment; a setting needs a migration in `andexor-carmen-main`.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes with the two tests named above.
- **SC-002**: `./preview-test.sh` passes in the pipeline: the scheduler's answer fits the specification with `runs_stopped`.
