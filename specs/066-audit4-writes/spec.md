<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Fourth audit, writes that decide from an earlier read (fixes 5, 7 to 13, 16, 17)

**Feature Branch**: `149-audit4-writes`

**Created**: 2026-11-29

**Status**: Implemented, and live on the preview.

**Input**: Issue #149. The fourth audit, of 2026-11-29, findings 5, 7 to 13, 16, and 17, with three smaller findings (a question answered twice in one call, two helpers that disagreed on a deleted company, a false 500 after a stored rubric change) and the end-to-end tests of finding 20. Ed decided on 2026-11-29 that a task needs a company when it is created and keeps it. This spec changes `specs/003-activities-and-tasks/spec.md` and `specs/042-task-links/spec.md` in that point: a task can no longer be created without a company, and its company can no longer be changed.

## User Scenarios and Testing

### User Story 1 - A member cannot take over a record to delete it (Priority: P1)

**Independent Test**: The unit test `test_a_member_cannot_take_over_a_record_and_then_delete_it`.

**Acceptance Scenarios**:

1. **Given** a deal, an agreement, or a task owned by another person,\
   **When** a `MEMBER` sends an edit that changes its owner,\
   **Then** the answer is 403 and nothing is changed.
2. **Given** a record the caller owns, or a caller who may delete any record,\
   **When** the owner is changed,\
   **Then** the edit is stored as before.

### User Story 2 - A task has a company and keeps it (Priority: P1)

**Independent Test**: The unit tests `test_a_task_needs_a_company_and_keeps_it` and `test_a_task_from_before_the_rule_is_given_its_company_with_an_entry_there`.

**Acceptance Scenarios**:

1. **Given** a new task with no company, no deal, and no agreement,\
   **When** it is created,\
   **Then** the answer is 400.
2. **Given** a new task with a deal or an agreement and no company,\
   **When** it is created,\
   **Then** it gets the company of that link, as before.
3. **Given** a task with a company,\
   **When** an edit names another company, or none,\
   **Then** the answer is 400 and the task stays where it is.
4. **Given** a task from before this rule, with no company,\
   **When** it is given a company,\
   **Then** the edit is stored, and that company's timeline gets the entry.

### User Story 3 - A stage follows what is stored at the write (Priority: P1)

**Independent Test**: The unit tests `test_an_agreement_made_active_makes_a_customer_also_when_the_other_one_just_ended`, `test_a_customer_gets_no_stage_entry_from_one_more_active_agreement`, and `test_a_first_deal_writes_its_stage_entry_only_when_the_stage_moved`.

**Acceptance Scenarios**:

1. **Given** a customer whose other agreement ends between this request's read and its write,\
   **When** an agreement becomes active,\
   **Then** the company is `CUSTOMER`, with an entry that names the stage it had.
2. **Given** a company that is a customer at the write,\
   **When** one more agreement becomes active,\
   **Then** no stage entry is written.
3. **Given** two first deals for one lead at the same moment,\
   **When** both are created,\
   **Then** the timeline holds the change to `PROSPECT` once.

### User Story 4 - A delete and an archive are recorded once (Priority: P2)

**Independent Test**: The unit tests `test_a_record_deleted_in_between_is_answered_404_and_recorded_once`, `test_two_archive_calls_leave_one_entry`, and `test_an_agreement_that_became_active_in_between_is_not_deleted`.

**Acceptance Scenarios**:

1. **Given** a contact, a timeline entry, a task, a fact, a deal, or a document that another request deleted a moment ago,\
   **When** this request's delete is written,\
   **Then** the answer is 404 and no second entry is written.
2. **Given** two archive calls for one company at the same moment,\
   **When** both are written,\
   **Then** the timeline holds one entry, and the second call answers the archived company.
3. **Given** a draft agreement that became active between the read and the write,\
   **When** the delete is written,\
   **Then** the answer is 409 and the agreement stays.

### User Story 5 - A new primary contact names the one it replaced (Priority: P2)

**Independent Test**: The unit test `test_a_new_primary_contact_names_the_contact_it_really_replaced`.

**Acceptance Scenarios**:

1. **Given** another contact became the primary one between the read and the write,\
   **When** a new primary contact is created,\
   **Then** the entry names that contact, and the new contact is stored once.

### User Story 6 - A renewal closes its task only when it was approved (Priority: P2)

**Independent Test**: The unit tests `test_an_approved_renewal_closes_its_task_and_says_so_once` and `test_a_renewal_that_lost_to_another_change_leaves_its_task_open`.

**Acceptance Scenarios**:

1. **Given** an agreement with an open renewal task,\
   **When** its renewal is approved,\
   **Then** the task is done, and the entry ends with "The renewal task was closed."
2. **Given** an approval that is refused because another change came first,\
   **When** its batch runs,\
   **Then** the task stays open.

### User Story 7 - A run that was failed stores nothing (Priority: P2)

**Independent Test**: The unit tests `test_a_run_that_was_failed_while_it_worked_stores_nothing` and `test_deciding_many_facts_binds_one_value_for_all_of_them`.

**Acceptance Scenarios**:

1. **Given** a run that was failed while its consumer still worked,\
   **When** the consumer finishes,\
   **Then** no fact, no answer, and no "finished" entry is stored, and the run stays `FAILED`.
2. **Given** a run with 150 proposed facts,\
   **When** all are decided in one call,\
   **Then** the guard binds two values.

## Requirements

### Functional Requirements

- **FR-001**: `update_deal`, `update_agreement`, and `update_task` MUST answer 403 when the edit changes `owner_id` and `may_delete` is false for the stored owner (`takes_over`).
- **FR-002**: `create_task` MUST answer 400 when the task has no company after `linked_company`. `update_task` MUST answer 400 when the task has a company and the edit gives it another or none. Its change log entry MUST go to the company the task has after the edit.
- **FR-003**: `create_agreement` and `update_agreement` MUST add `company_stage_move(..., "CUSTOMER", ...)` whenever the agreement becomes active, whatever stage was read, with `sure` false when the read saw a customer.
- **FR-004**: `create_deal` MUST write its stage entry by an insert that holds only while the company is still a `LEAD`, before the stage update in the same batch.
- **FR-005**: `audit` MUST put `edit_guard` first also for a delete that passes `guard`; it then holds that the record still exists. The deletes of a contact, a timeline entry, a task, a fact, a deal, an agreement, and a document MUST pass `guard` and carry `reread`.
- **FR-006**: `delete_agreement` MUST add `edit_guard` for the status `DRAFT`.
- **FR-007**: `set_archived` MUST add `edit_guard` for `archived_at`, and `archive_company` and `unarchive_company` MUST carry `reread`.
- **FR-008**: `create_contact` MUST add `PRIMARY_STILL` for the primary contact it read when the new contact is primary, and carry `reread`.
- **FR-009**: `approve_renewal` MUST close the open renewal tasks only while the agreement is active with the new end date, and MUST add "The renewal task was closed." to its entry when such a task was open.
- **FR-010**: The batch that stores a run's result MUST start with a statement that fails unless the run is `RUNNING`; `process_run` MUST then store nothing and settle the message.
- **FR-011**: `still_proposed` MUST bind the fact ids as one JSON value.
- **FR-012**: `set_answers` MUST answer 400 when a criterion is named twice in one call.
- **FR-013**: `scores_moved` MUST be the only helper that says whether another writer wrote a company's scores; `score_moved` is removed.
- **FR-014**: `rescore_after` MUST NOT raise when the switch cannot be read: the change is stored, and the scheduler queues the job.

### Endpoints

No endpoint is added or removed, and no action changes. `POST /api/v1/tasks` (`WRITE`) now answers 400 for a task with no company. `PATCH /api/v1/tasks/{id}`, `PATCH /api/v1/deals/{id}`, and `PATCH /api/v1/agreements/{id}` (`WRITE`) can now answer 403.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes with `tests/test_handlers.py` and `test_a_question_answered_twice_in_one_call_is_refused`.
- **SC-002**: `./preview-test.sh` passes, with a task that has no company answered 400 and a task's move to another company answered 400.
