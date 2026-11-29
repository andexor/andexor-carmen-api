<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: The rescore job aborts at its first failure

**Feature Branch**: `124-rescore-no-retry`

**Created**: 2026-11-29

**Status**: Implemented, and live on the preview.

**Input**: Issue #124. On 2026-11-29 Ed changed course on `specs/053-rescore-failures/spec.md`: no retry for the rescore job. A failure may have a cause that a second attempt cannot cure, so the job writes the failure to the log and the timeline and aborts at once. After some time with real failures it will be clearer which kinds can be retried. Ed also decided that a batch refused because a person saved an answer at the same moment is no failure: those companies are read again. The limit of one attempt is `specs/025-rescore-one-attempt/spec.md` in `andexor-carmen-main`. Where this spec and spec 053 differ, this spec governs.

## Why

Spec 053 allowed one retry by the scheduler and aborted a run after three failed batches in a row. With many companies that still meant up to three failed batches, and a second pass, before the job stopped. A real failure of the database is not cured by asking again, and each further batch costs time and queries.

## User Scenarios and Testing

### User Story 1 - The first failure aborts the job (Priority: P1)

**Independent Test**: The unit tests `test_the_first_failure_aborts_the_job_and_is_logged_recorded_and_emailed` and `test_with_many_companies_the_job_stops_at_the_first_batch`.

**Acceptance Scenarios**:

1. **Given** a rescore job of 1,000 companies,\
   **When** the database refuses a batch for a real error,\
   **Then** no further batch is sent, and the job ends.
2. **Given** that failure,\
   **When** it is recorded,\
   **Then** the Worker log holds `carmen_rescore_batch_failed` and `carmen_rescore_failed`, each company of the batch has a timeline entry, one email is sent, `rescore.failures` is at the limit, and `rescore.auto` is `OFF`.
3. **Given** a stopped job,\
   **When** the scheduler runs,\
   **Then** nothing is rescored.
4. **Given** the cause is fixed,\
   **When** a person sets `rescore.auto` to `ON`, or asks for a recompute,\
   **Then** the job runs again from the start.

### User Story 2 - A save at the same moment is no failure (Priority: P1)

**Independent Test**: The unit test `test_a_save_at_the_same_moment_is_no_failure`.

**Acceptance Scenarios**:

1. **Given** a person saves an answer for a company while the job writes that company's batch,\
   **When** the database refuses the batch to keep the person's newer scores,\
   **Then** the job sees that a company's mark moved, reads the companies of the batch again, and goes on; nothing is reported and the switch stays as it is.
2. **Given** a batch was refused and no company's mark moved, or the marks could not be read,\
   **When** the job decides,\
   **Then** it is a real failure, and the job aborts.

### Edge Cases

- Other writers are first for the same companies `SCORE_TRIES` (5) times over: the job gives up and reports it like a failure, with the wording that the scores kept being changed by others.
- A company deleted while the job runs counts as a mark that moved: the batch is read again without it.
- The timeline sentence is "The scores of the company Acme could not be recomputed and may be out of date. The rescore job was stopped and is not tried again. Reason: ...".
- The email's first sentence is "The rescore job was aborted at its first failure. It is not tried again."

## Requirements

### Functional Requirements

- **FR-001**: `rescore_all` MUST abort with `RescoreFailed` (`aborted` true) at the first batch that fails for a real error. `ABORT_AFTER_BATCHES` is removed.
- **FR-002**: A batch that failed is no error when `scores_moved` finds that the mark of one of its companies changed or that a company is gone; it reads the marks of the batch in one query, and answers false when it cannot tell.
- **FR-003**: The fallback for a missing `rescore.max_attempts` MUST be 1.
- **FR-004**: The records of a failure, the switch, and the restart stay as `specs/053-rescore-failures/spec.md` set them (FR-003 to FR-005 and FR-008 to FR-010 there).

### Endpoints

No endpoint is added or removed, and no action changes.

### Not in this feature

- Retries of other jobs. An AI run already fails at once with no retry and no fallback to another model (`specs/009-ai-runs/spec.md`).
- A rule for which failures may be retried. Ed decides that after real failures have been seen.

### What is not tested

- A failed rescore job on the preview, for the reason given in spec 053. The smoke test checks that queued rescorings succeed and that the limit is 1.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes with the five tests of `RescoreFailureTest`.
- **SC-002**: `./preview-test.sh` passes with `rescore.max_attempts` at 1.
