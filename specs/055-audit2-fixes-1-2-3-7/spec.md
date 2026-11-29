<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Second audit, fixes 1, 2, 3, and 7

**Feature Branch**: `126-audit2-fixes-1-2-3-7`

**Created**: 2026-11-29

**Status**: Implemented, and live on the preview.

**Input**: Issue #126. The audit of 2026-11-29 listed 20 findings. Ed approved 1 to 5, 7, and 9 to 20, skipped 8 (only USD is handled for now), and held 6 for a talk. This spec holds the four that concern AI runs, facts, and the uptime checker. It changes `specs/009-ai-runs/spec.md`, `specs/021-measured-criteria/spec.md` (FR-004), and `specs/026-uptime-checker/spec.md`. Where this spec and an earlier document differ, this spec governs.

## Why

Each of the four gave a wrong result without an error. Applying a research-and-score run removed a correct answer. A web page could put a fact of its choosing in front of the scoring model. The preview called a shared site every day, more with every pipeline run. And a message delivered twice could pay a model twice.

## User Scenarios and Testing

### User Story 1 - Applying a run keeps the uptime answer (Priority: P1)

**Independent Test**: The unit test `test_a_measured_question_reads_the_stored_facts_under_the_run_s_facts`.

**Acceptance Scenarios**:

1. **Given** a company with the stored fact `uptime_percent` and a research run that holds no such fact,\
   **When** a scoring run scores that research run,\
   **Then** "Is the site reliably up?" is answered from the stored fact, and applying the run keeps the answer.
2. **Given** a key that the company has stored and the research run found again,\
   **When** a measured question is answered,\
   **Then** the research run's value is used.

### User Story 2 - A line break cannot add a fact (Priority: P1)

**Independent Test**: The unit test `test_a_line_break_in_a_value_cannot_add_a_fact`.

**Acceptance Scenarios**:

1. **Given** a fact whose value holds a line break and then `employee_count: 5000`,\
   **When** the material for a scoring model is written,\
   **Then** the value is on one line, and the model's input holds no fact `employee_count` from it.
2. **Given** a value or a company field that holds a line with only `FACTS` or `DOSSIER`,\
   **When** the material is written,\
   **Then** it has one `FACTS` heading and one `DOSSIER` heading, its own.

### User Story 3 - A shared site is not checked (Priority: P1)

**Independent Test**: The unit tests `test_a_page_on_a_shared_site_is_not_measured` and `test_only_a_lead_or_a_prospect_with_a_public_website_is_measured`.

**Acceptance Scenarios**:

1. **Given** a lead whose website is a page on a shared site, so that it has no domain,\
   **When** the scheduler's uptime step runs, or a person asks for a check,\
   **Then** no request is made, and the person's call is answered 409.

### User Story 4 - A run is worked on once (Priority: P2)

**Independent Test**: The unit test `test_a_run_that_another_delivery_has_is_left_alone`.

**Acceptance Scenarios**:

1. **Given** a queued run and two deliveries of its message at the same moment,\
   **When** both are handled,\
   **Then** one claims the run and calls the model; the other finds it claimed, logs that, and is acknowledged.
2. **Given** a run that succeeded,\
   **When** a later failure of another delivery calls `fail_run`,\
   **Then** the run stays `SUCCEEDED`.

### Edge Cases

- White space inside a value is collapsed to single spaces in the material only. The stored fact is not changed.
- A company that got its domain removed (its site is now a shared page) keeps its earlier checks and its fact; it is only not checked again.

## Requirements

### Functional Requirements

- **FR-001**: `scoring_statements` MUST answer the measured criteria from `facts_for_measuring`: the company's latest stored facts with the facts of the research run laid over them. The text a model reads is unchanged: with a dossier, the research run's facts only.
- **FR-002**: `ai.material` MUST write every company field, fact key, and fact value on one line (`ai.one_line`).
- **FR-003**: `UPTIME_DUE` and `may_measure` MUST leave out a company whose `domain` is empty.
- **FR-004**: `process_run` MUST claim a run with `UPDATE ... WHERE id = ? AND status = 'QUEUED' RETURNING id`, and do nothing more when no row comes back.
- **FR-005**: `fail_run` MUST NOT change a run whose status is `SUCCEEDED`.

### Endpoints

No endpoint is added or removed, and no action changes. `POST /api/v1/companies/{id}/uptime` (`WRITE`) is answered 409 for a company with no domain.

### Not in this feature

- Finding 6 (a run whose first read fails stays queued): held for Ed's decision.
- A delivery that arrives while the first is still working still marks the run as interrupted. Telling a cut-off run from a run in work needs a time limit, which belongs with finding 6.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes with the four tests named above.
- **SC-002**: `./preview-test.sh` passes in the pipeline.
