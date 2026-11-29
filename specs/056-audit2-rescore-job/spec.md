<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Second audit, the rescore job (fixes 4, 5, 12, 17)

**Feature Branch**: `128-audit2-rescore-job`

**Created**: 2026-11-29

**Status**: Implemented, and live on the preview.

**Input**: Issue #128. The audit of 2026-11-29, findings 4, 5, 12, and 17, approved by Ed, with the tests of finding 16 and the comments of finding 20 that concern the rescore job. This spec changes `specs/015-scheduler-and-notifications/spec.md`, `specs/052-recompute-on-queue/spec.md`, `specs/053-rescore-failures/spec.md`, and `specs/054-rescore-no-retry/spec.md`. Where this spec and an earlier document differ, this spec governs.

## Why

The rescore job was rebuilt in several steps over two days, and four gaps were left. Its email named a wrong cause for a failure outside its batches, and called a job failed whose scores were all written. The scheduler still ran the job inside its own run, ahead of the alerts and the digest. The count and the switch were two writes, so a stopped job could be left with the switch on. And a recompute was answered 202 when it could not be queued.

## User Scenarios and Testing

### User Story 1 - The email names the right cause (Priority: P1)

**Independent Test**: The unit tests `test_a_failure_outside_the_batches_is_named_as_such`, `test_other_writers_first_every_time_is_reported_with_that_cause`, `test_a_request_that_cannot_be_cleared_is_no_failure_of_the_job`, and `test_the_wording_of_a_stopped_job`.

**Acceptance Scenarios**:

1. **Given** the rescore job fails before any batch, for example because the rubric could not be read,\
   **When** it is reported,\
   **Then** the email says "The rescore job failed before it could write the scores of any company.", names no company, and gives the number not reached as "not known".
2. **Given** a batch is refused for a real error,\
   **When** it is reported,\
   **Then** the email says "The rescore job was aborted at its first failure.", as before.
3. **Given** every score was written and only the clearing of the request fails,\
   **When** the job ends,\
   **Then** it has succeeded: the failure is logged, the switch stays as it is, and no email is sent. The request stays set, so the job runs once more and clears it.

### User Story 2 - The scheduler queues the job (Priority: P1)

**Independent Test**: The unit test `test_the_scheduler_queues_a_job_that_waits_and_may_run`, and `./preview-test.sh`, which sets a request by hand, runs the scheduler, and waits for the queue to clear it.

**Acceptance Scenarios**:

1. **Given** a request is set, the switch is not `OFF`, and the job was not stopped,\
   **When** the scheduler runs,\
   **Then** it sends one rescore message to the queue, answers `rescored` 1, and goes on to the alerts and the digest without rescoring anything itself.
2. **Given** no request, or the switch `OFF`, or a stopped job,\
   **When** the scheduler runs,\
   **Then** nothing is queued and `rescored` is 0.
3. **Given** the queue cannot take the message,\
   **When** the scheduler runs,\
   **Then** `rescore` is named under `failed`, and the alerts and the digest are still made.

### User Story 3 - A stopped job is stopped in one step (Priority: P2)

**Independent Test**: The unit test `test_a_queued_rescoring_that_fails_raises_nothing_and_keeps_the_request`.

**Acceptance Scenarios**:

1. **Given** a failure that stops the job,\
   **When** it is recorded,\
   **Then** the count of failures and the switch `OFF` are written in one transaction: both or neither.

### User Story 4 - A recompute that cannot be queued says so (Priority: P2)

**Independent Test**: The unit test `test_a_queue_that_is_away_is_told_to_the_caller`.

**Acceptance Scenarios**:

1. **Given** the queue cannot take the message,\
   **When** a person calls `POST /api/v1/rubric/recompute`,\
   **Then** the answer is 500, not 202. The request is recorded all the same, so with the switch `ON` the scheduler queues the job in its next run.

## Requirements

### Functional Requirements

- **FR-001**: `rescore_failed` MUST word the email with `rescore_how`: failed before it could write any company (the error is not a `RescoreFailed`), aborted at its first failure, or scores kept being changed by others.
- **FR-002**: `rescore_all` MUST NOT raise when only the clearing of the request fails. It logs the step `clear_rescore_request` and returns the count.
- **FR-003**: The scheduler's step `rescore` MUST NOT call `rescore_job`. When `rescore_due(settings)` is true it sends the message through `queue_rescore(env)`. `rescored` in its answer is 1 when a job was queued and 0 otherwise.
- **FR-004**: `rescore_failed` MUST write the count and, when the job is stopped, the switch in one `batch`.
- **FR-005**: `queue_rescore(env, force)` MUST answer whether the message was sent, and MUST NOT raise. `POST /api/v1/rubric/recompute` answers 500 when it was not.
- **FR-006**: `rescore_all` carries a `shortcut:` comment that names its ceiling: one invocation reads every answer and writes every company.

### Endpoints

- `POST /api/v1/rubric/recompute` (`WRITE`): 202, or 500 when the job could not be queued.
- `POST /api/v1/scheduler/run` (`MANAGE`): `rescored` is now the number of rescore jobs queued, 0 or 1.

### Not in this feature

- Rescoring a page of companies per queue message. The `shortcut:` comment names when it is needed.
- Two rescore jobs at the same moment reporting one failure twice (left out of the audit's twenty).

## Success Criteria

- **SC-001**: `./unit-test.sh` passes with the tests named above.
- **SC-002**: `./preview-test.sh` passes: the scheduler answers `rescored` 1 for a waiting request, and the queue clears it.
