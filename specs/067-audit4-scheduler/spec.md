<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Fourth audit, import undo, the uptime fact, and renewal alerts (fixes 3, 4, 14, 18, 20)

**Feature Branch**: `151-audit4-scheduler`

**Created**: 2026-11-29

**Status**: Implemented, and live on the preview.

**Input**: Issue #151. The fourth audit, of 2026-11-29, findings 3, 4, 14, and 18, the tests of finding 20, and one smaller finding (seven readers of a number setting with three different checks).

## User Scenarios and Testing

### User Story 1 - Undo of an import keeps what was added later (Priority: P1)

**Independent Test**: The unit test `test_undo_of_an_import_keeps_a_company_that_got_a_contact_or_a_fact_later`, which runs `UNTOUCHED` on SQLite with the real schema.

**Acceptance Scenarios**:

1. **Given** an imported company with only the contact and the facts that the file brought,\
   **When** the import is undone,\
   **Then** the company is deleted.
2. **Given** an imported company that got a contact an hour later, or a fact from a person or another service,\
   **When** the import is undone,\
   **Then** the company is kept and counted as kept.

### User Story 2 - A research run does not propose what only the checker measures (Priority: P1)

**Independent Test**: The unit test `test_a_research_run_does_not_propose_a_fact_that_only_the_checker_measures`.

**Acceptance Scenarios**:

1. **Given** a model that names `uptime_percent` among its facts,\
   **When** the research run is stored,\
   **Then** that fact is not among the proposed facts, so it cannot be accepted.

### User Story 3 - Each term gets its renewal alert (Priority: P1)

**Independent Test**: The unit tests `test_a_renewed_term_gets_its_own_alert_also_when_the_notice_is_longer_than_the_term` and `test_the_same_message_is_recorded_once_and_an_alert_for_another_end_date_is_another_message`.

**Acceptance Scenarios**:

1. **Given** a monthly agreement with 60 notice days whose alert was made and whose renewal was approved,\
   **When** the scheduler runs the next day,\
   **Then** the new term gets its own alert and task.
2. **Given** an agreement whose current end date has its alert,\
   **When** the scheduler runs again,\
   **Then** no second alert is made.

### User Story 4 - A config that mixes the environments fails the unit tests (Priority: P2)

**Independent Test**: The unit test `test_preview_never_shares_data_with_production`.

**Acceptance Scenarios**:

1. **Given** `wrangler.jsonc` with no route under `env.preview`, or with production's route there,\
   **When** `./unit-test.sh` runs,\
   **Then** it fails, before anything is deployed.
2. **Given** a preview whose email provider or proposal models are not `STUB`, or a production with `EMAIL_SUBJECT_PREFIX` or `SERVICE_TOKENS_ARE_ADMIN`,\
   **When** `./unit-test.sh` runs,\
   **Then** it fails.

### User Story 5 - The scheduler counts what it ended (Priority: P2)

**Independent Test**: The unit test `test_the_scheduler_counts_only_the_agreements_it_ended`.

**Acceptance Scenarios**:

1. **Given** two agreements past their end date, one of which is renewed between the scheduler's read and its write,\
   **When** the scheduler ends agreements,\
   **Then** one is counted, its company becomes `FORMER`, and the other is left alone.

## Requirements

### Functional Requirements

- **FR-001**: `UNTOUCHED` MUST leave out a company with a fact whose source is not `CSV`, and a company with a contact stored more than a minute after the company.
- **FR-002**: `research_statements` MUST leave the keys in `CHECKER_FACTS` out of the facts a run proposes.
- **FR-003**: `ALERTS_DUE` MUST count an earlier alert only when its subject ends with "ends" and the agreement's current end date. `notification` MUST count an earlier message as the same only when its subject is the same.
- **FR-004**: `end_agreements` MUST find the result of each agreement's update by the place it recorded when it built the statements.
- **FR-005**: A setting that is a whole number MUST be read with `whole_setting(value, fallback, least)`: plain digits, nine at most, at least `least`, or else the fallback.

### Endpoints

No endpoint is added or removed, and no action changes.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes with the tests named above and `test_a_number_setting_is_its_digits_or_the_fallback`.
- **SC-002**: `./preview-test.sh` passes: the scheduler still makes its alert and task once, and ends its agreements.
