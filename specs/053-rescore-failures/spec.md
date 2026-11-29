<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: A failed rescoring is retried once, then stopped and reported

**Feature Branch**: `120-rescore-failures`

**Created**: 2026-11-29

**Status**: Implemented, and live on the preview.

**Input**: Issue #120. On 2026-11-28 Ed asked whether a rescoring that fails keeps repeating, and asked for: one retry for a failed run, an abort of the whole job after several failures in a row, and a record in the Worker log, on the company timeline, and by email, with the error type, the error message, the reason, and the id and name of each company. On 2026-11-29 Ed added: with many customers a rescoring in which every company fails must stop and alert at once, before its first pass ends, not after a second pass; and a stopped rescoring switches automatic rescoring off, so Ed turns it on again after he has found and fixed the cause. The settings and the email kind come from `specs/024-rescore-failure-settings/spec.md` in `andexor-carmen-main`. This spec changes `specs/034-rescore-retry/spec.md`, `specs/051-rescore-on-queue/spec.md`, and `specs/052-recompute-on-queue/spec.md`. Where this spec and an earlier document differ, this spec governs.

## Why

A rescoring that failed left its request set, and the scheduler tried it again every hour, with no end. The failures were written to the Worker log only, so nobody was told, and a rescoring that could never succeed repeated forever. Inside one run, a database that refused every batch was still asked for every company, five times over.

## User Scenarios and Testing

### User Story 1 - One retry, then a stop (Priority: P1)

**Independent Test**: The unit tests of `RescoreFailureTest` in `tests/test_runs.py`.

**Acceptance Scenarios**:

1. **Given** a rescoring is waiting and has not failed,\
   **When** an attempt fails, on the queue or in the scheduler,\
   **Then** the failure is written to the Worker log, `rescore.failures` becomes 1, and the scheduler tries once more.
2. **Given** `rescore.failures` is 1 and `rescore.max_attempts` is 2,\
   **When** the next attempt fails,\
   **Then** `rescore.failures` becomes 2, the failure is written to the Worker log, to the timeline of each company that was left out, and into one email, and the rescoring is not tried again.
3. **Given** a rescoring is stopped,\
   **When** it is recorded,\
   **Then** the setting `rescore.auto` is `OFF`, so neither the scheduler nor a change to the rubric rescores anything, and every digest names the switch until it is `ON` again (`specs/040-rescore-switch/spec.md`).
4. **Given** a stopped rescoring and the cause is fixed,\
   **When** a person sets `rescore.auto` to `ON`,\
   **Then** `rescore.failures` is 0 and the waiting rescoring runs once, on the queue.
5. **Given** a stopped rescoring,\
   **When** a person asks for a recompute,\
   **Then** `rescore.failures` is 0 and the rescoring is tried, whatever the switch says; the switch stays `OFF`.
6. **Given** `rescore.failures` is 1,\
   **When** the next attempt succeeds,\
   **Then** `rescore.failures` is 0.

### User Story 2 - A job that cannot work is aborted (Priority: P2)

**Independent Test**: The unit test `test_three_failed_batches_in_a_row_abort_the_job`.

**Acceptance Scenarios**:

1. **Given** a rescoring of many companies,\
   **When** three batches in a row fail in one round,\
   **Then** the whole job is aborted at once: no other company is asked for, the rescoring is stopped with no retry, and the Worker log, the timelines, and the email are written right then.
2. **Given** an aborted rescoring of 1,000 companies,\
   **When** it is recorded,\
   **Then** only the companies of the failed batches get a timeline entry, and the log and the email say how many companies were not reached.
3. **Given** one company that several writers want at the same moment,\
   **When** its batch fails,\
   **Then** it is read again up to `SCORE_TRIES` times, as before: failed batches are counted inside one round.

### User Story 3 - A failure can be found and understood (Priority: P1)

**Independent Test**: The unit tests `test_the_first_failure_is_logged_and_counted_and_nothing_else` and `test_the_last_failure_reaches_the_timeline_and_one_email`.

**Acceptance Scenarios**:

1. **Given** a batch that fails,\
   **When** it is recorded,\
   **Then** the Worker log holds the event `carmen_rescore_batch_failed` with the error type, the error message, and the id and name of each company in the batch.
2. **Given** an attempt that fails,\
   **When** it is recorded,\
   **Then** the Worker log holds the event `carmen_rescore_failed` with `job` (queue or scheduler), `attempt`, `max_attempts`, `stopped`, `aborted`, `failure`, `error` (the type), `description` (the message), `requested`, `companies_left`, `companies_not_reached`, and `companies` (id and name, at most 100).
3. **Given** the last attempt failed,\
   **When** it is recorded,\
   **Then** each company that was left out has a SYSTEM entry on its timeline: "The scores of the company Acme could not be recomputed and may be out of date. The rescoring failed 2 times and is not tried again. Reason: RuntimeError: the batch was refused".
4. **Given** the last attempt failed,\
   **When** it is recorded,\
   **Then** one email of the kind `RESCORE_FAILED` goes to the recipient of the digest, with the reason, the request, the job, and the companies by name and id (at most 50, then how many more).

### Edge Cases

- The database is away: the count cannot be stored, so the attempt is not counted and the scheduler tries again in an hour. The Worker log holds each failure. The limit applies as soon as the database answers.
- A failure before any company was read (the rubric could not be read) names no company: there is no timeline entry, and the email says so.
- A timeline entry or the email cannot be stored: the step is logged with the company ids, and the rest goes on. `rescore_failed` never raises.
- The reason on a timeline and in an email is the error type and message, cut at 300 characters. It is a database or a code error, never text from outside and never a secret.

## Requirements

### Functional Requirements

- **FR-001**: `rescore_job(env, job, force)` MUST be the only caller of `rescore_all`. The queue (`process_rescore`) and the scheduler's step `rescore` both go through it. It MUST NOT raise.
- **FR-002**: `rescore_job` MUST do nothing when no request waits, when the switch is `OFF` and no person asked, and when `rescore.failures` has reached `rescore.max_attempts` (fallback 2).
- **FR-003**: A failed attempt MUST be written to the Worker log first, then counted in `rescore.failures`.
- **FR-004**: The attempt that reaches the limit MUST also write a SYSTEM entry on the timeline of each company that was left out, in batches, and send one email of the kind `RESCORE_FAILED` through `notification(...)`, from the template `rescore_failed`.
- **FR-005**: `rescore_mark` MUST put `rescore.failures` back to 0 in the same statement that records the request. A rescoring that succeeds after a failure MUST put it back to 0 too.
- **FR-006**: `rescore_all` MUST abort with `RescoreFailed` after `ABORT_AFTER_BATCHES` (3) failed batches in a row in one round. `left` names the id and name of each company whose scores could not be written, `aborted` says that it stopped early, and `not_reached` counts the companies it never tried. Each failed batch MUST be logged with its companies.
- **FR-008**: An aborted rescoring MUST be the last attempt at once: `rescore.failures` is set to the limit, and the timeline entries and the email are written by that same attempt. Only a rescoring that went through every company and left some out is tried once more.
- **FR-009**: Timeline entries MUST be written only for the companies in `left`, never for the companies that were not reached, so a stopped rescoring writes at most a few batches.
- **FR-010**: The attempt that stops a rescoring MUST set `rescore.auto` to `OFF` and write that change to the Worker log first. `PATCH /api/v1/settings` MUST put `rescore.failures` back to 0 in the same batch when it sets `rescore.auto` to `ON`, so the waiting rescoring runs.
- **FR-007**: `rescore.failures` MUST be a whole number of at least 0 and `rescore.max_attempts` a whole number of at least 1 (`records.setting_problem`).

### Endpoints

No endpoint is added or removed, and no action changes. `POST /api/v1/scheduler/run` (`MANAGE`) answers `rescored` 0 and names `rescore` under `failed` when the attempt failed.

### The email's wording

Changed on 2026-11-29 (issue #122): the subject is "The rescoring job failed and was stopped", and the first sentence is "The job that recomputes the scores of the companies was aborted after 3 batches in a row failed." or "... failed 2 times, for some of the companies." The earlier wording, "The rescoring of all companies failed", read as if every company had failed, which is not so for a job that is aborted after three batches.

### Not in this feature

- A new line in the digest for a stopped rescoring. The email tells the recipient at the moment of the stop, and the digest's line for a switch that is `OFF` with a rescoring waiting repeats it every day.
- The same limit for other jobs (imports, AI runs, proposals). Each has its own record of a failure already.

### What is not tested

- A failed rescoring on the preview. A failure cannot be made there without breaking the database for the other tests, so the retry, the stop, and the records are covered by unit tests. The smoke test checks that the count is 0 after its rescorings and that the limit is 2.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes with the seven tests of `RescoreFailureTest`.
- **SC-002**: `./preview-test.sh` passes: every rescoring on the queue still succeeds, `rescore.failures` is 0, and `rescore.max_attempts` is 2 and refuses 0.
