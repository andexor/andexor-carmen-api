<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Third audit, the scheduler and AI runs (fixes 2, 3, 8, 9, 15)

**Feature Branch**: `144-audit3-scheduler-runs`

**Created**: 2026-11-29

**Status**: Implemented, and live on the preview.

**Input**: Issue #144. The third audit, of 2026-11-29, findings 2, 3, 8, 9, and 15, with the tests of finding 13, the texts of finding 20, and the two smaller findings. This spec changes `specs/024-renewal-policy/spec.md` (its "not yet" for the scheduler), `specs/055-audit2-fixes-1-2-3-7/spec.md` (FR-001 and FR-005), `specs/057-audit2-remaining/spec.md` (FR-006), `specs/058-audit2-stuck-runs/spec.md`, and `specs/059-audit2-smaller/spec.md` (FR-010). Where this spec and an earlier document differ, this spec governs.

## User Scenarios and Testing

### User Story 1 - A customer whose agreement ends becomes a former customer (Priority: P1)

**Independent Test**: The unit test `test_a_stage_move_is_decided_where_it_is_written`, which runs the statements on SQLite.

**Acceptance Scenarios**:

1. **Given** a customer whose only active agreement is past its end date,\
   **When** the scheduler ends it,\
   **Then** the company is `FORMER`, and its timeline says "The stage of this company has changed from CUSTOMER to FORMER, because the last active agreement ended."
2. **Given** a customer with another agreement that is still active,\
   **When** the scheduler ends one,\
   **Then** the company stays `CUSTOMER` and no stage entry is written.
3. **Given** a person approves the renewal of an agreement, or cancels it, between the scheduler's read and its write,\
   **When** the scheduler's batch runs,\
   **Then** that agreement is left alone: it is not ended, not counted, and gets no proposals job.

### User Story 2 - An active agreement makes a customer (Priority: P2)

**Independent Test**: The same unit test.

**Acceptance Scenarios**:

1. **Given** a company that was read as a lead and became a prospect in the same moment,\
   **When** an agreement becomes active,\
   **Then** the company is `CUSTOMER`, and the entry names PROSPECT as the stage it had.

### User Story 3 - A measured answer comes from the checker alone (Priority: P1)

**Independent Test**: The unit test `test_a_measured_question_reads_the_stored_facts_under_the_run_s_facts`.

**Acceptance Scenarios**:

1. **Given** the checker stored `uptime_percent` 80 and a research run proposes `uptime_percent` 100,\
   **When** a scoring run scores that research run,\
   **Then** "Is the site reliably up?" is answered from 80.
2. **Given** no stored `uptime_percent` and a research run that proposes one,\
   **When** the scoring run answers,\
   **Then** the question stays unknown.

### User Story 4 - A run is failed or finished once (Priority: P2)

**Independent Test**: The unit tests `test_a_run_is_failed_only_while_it_is_still_open` and `test_the_scheduler_stops_runs_that_nothing_works_on`.

**Acceptance Scenarios**:

1. **Given** a run that succeeded, or was failed a moment ago,\
   **When** `fail_run` is called for it,\
   **Then** nothing is written: no entry, and its waiting scoring runs are not failed.
2. **Given** a run the scheduler stopped while a consumer still worked on it,\
   **When** the consumer finishes,\
   **Then** the run stays `FAILED`.
3. **Given** `ai.run.stuck_minutes` is sent as 5,\
   **When** the setting is changed,\
   **Then** the answer is 400: the least is 20. A stored value under 20 is treated as the fallback of 60.

## Requirements

### Functional Requirements

- **FR-001**: `end_agreements` MUST add `company_stage_move(..., "CUSTOMER", "FORMER", ...)` after each agreement it ends, in the same batch.
- **FR-002**: `end_agreements` MUST write only while the agreement is still `ACTIVE` and still past its end date, and MUST count and queue proposals only for the agreements whose update returned a row.
- **FR-003**: `company_stage_move` MUST move to `CUSTOMER` while the stage is anything but `CUSTOMER`, and to `FORMER` while the stage is `CUSTOMER` and no agreement is active. The entry takes the old stage from the row.
- **FR-004**: `facts_for_measuring` MUST leave the keys in `CHECKER_FACTS` (`uptime_percent`) out of a research run's facts.
- **FR-005**: The three statements of `fail_run` MUST hold only while the run is `QUEUED` or `RUNNING`, with the run's own update last. The finishing update of `process_run` MUST hold only while the run is `RUNNING`.
- **FR-006**: `ai.run.stuck_minutes` MUST be at least `STUCK_RUN_FLOOR` (20), in `records.setting_problem` and in `stop_stuck_runs`.
- **FR-007**: The smoke test's put-back MUST notice a refused request, and the smoke test MUST read a list of deals that holds a deal.

### Endpoints

No endpoint is added or removed, and no action changes.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes with the tests named above and `test_a_lead_that_another_call_beat_is_read_again_and_stored_once`.
- **SC-002**: `./preview-test.sh` passes: the scheduler still completes and expires its agreements and reports them.
