<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Second audit, fixes 9 to 11, 13 to 16, and 18 to 20

**Feature Branch**: `130-audit2-remaining`

**Created**: 2026-11-29

**Status**: Implemented, and live on the preview.

**Input**: Issue #130. The audit of 2026-11-29, findings 9, 10, 11, 13, 14, 15, 16, 18, 19, and 20, approved by Ed. Finding 8 (an old amount in the new currency) is skipped: only USD is handled for now. Finding 6 is held. This spec changes `specs/050-plain-change-entries/spec.md`, `specs/011-ai-adapter-workers-ai/spec.md` (FR-005), `specs/049-audit-fixes-22-26/spec.md`, and `specs/024-renewal-policy/spec.md`. Where this spec and an earlier document differ, this spec governs.

## Why

None of these loses data today. Together they make entries read unevenly, give a bare error for odd input, leave a wrong stage when two people work at the same moment, and let the smoke test pass or drift when it should not.

## User Scenarios and Testing

### User Story 1 - Change log entries read right (Priority: P2)

**Independent Test**: The unit tests `test_only_a_code_field_is_shown_without_quotation_marks`, `test_a_key_that_is_no_column_gets_no_column_rule`, and `test_two_questions_with_one_wording_stay_two_answers`.

**Acceptance Scenarios**:

1. **Given** a company whose city is "NYC",\
   **When** the city is changed to "New York",\
   **Then** the entry says 'changed from "NYC" to "New York"': text keeps its quotation marks, and only a field that holds a code (a stage, a status, the currency) is shown bare.
2. **Given** a company with an owner,\
   **When** the company is deleted,\
   **Then** the Worker log line names the owner and holds the stored values and the company's id.
3. **Given** an agreement with no services,\
   **When** it is deleted,\
   **Then** the entry does not mention services.
4. **Given** a proposed fact whose key is `active`,\
   **When** it is rejected,\
   **Then** the entry says "has changed from PROPOSED to REJECTED".
5. **Given** two questions with the same wording,\
   **When** one save changes both answers,\
   **Then** the entry holds two sentences, and the Worker log holds both by the question's id.

### User Story 2 - Odd input gets a clear answer (Priority: P3)

**Independent Test**: The unit test `test_odd_input_is_refused_not_an_error`.

**Acceptance Scenarios**:

1. **Given** an answer whose `criterion_id` is a list or an object,\
   **When** answers are saved,\
   **Then** the answer is 400.
2. **Given** a date in the last hours of the year 9999 with a zone behind UTC,\
   **When** it is sent,\
   **Then** the answer is 400.
3. **Given** "12/01/2026 3pm" and "12/01/2026 3:00 PM",\
   **When** each is stored,\
   **Then** both give the same moment: a full date with a clock time is taken as stated.
4. **Given** `digest.recipient` is set to an address with a stray `<` or `>`,\
   **When** it is sent,\
   **Then** the answer is 400.

### User Story 3 - A dotted website can be read (Priority: P3)

**Independent Test**: The unit test `test_only_a_public_web_address_is_fetched`.

**Acceptance Scenarios**:

1. **Given** a company whose website is `acme.com.`,\
   **When** its site is read or its uptime is checked,\
   **Then** the address is accepted, as its domain already was. `127.0.0.1.` and `localhost.` are still refused.

### User Story 4 - A stage follows its agreements also under two writers (Priority: P2)

**Independent Test**: The unit test `test_a_stage_move_is_decided_where_it_is_written`.

**Acceptance Scenarios**:

1. **Given** a customer with two active agreements and two people who end one each at the same moment,\
   **When** both edits are stored,\
   **Then** the company is `FORMER`, with one timeline entry: the move is decided in the statement that writes it, after the agreement's own write.
2. **Given** two agreements that become active at the same moment,\
   **When** both are stored,\
   **Then** the company is `CUSTOMER` with one entry.

### User Story 5 - The smoke test can be trusted (Priority: P2)

**Independent Test**: Reading `preview-test.sh`: the check after the wait for a proposals email, and the function `restore`.

**Acceptance Scenarios**:

1. **Given** the second proposals email never arrives,\
   **When** the wait runs out,\
   **Then** the smoke test fails.
2. **Given** the smoke test stops between changing a setting and putting it back,\
   **When** it exits,\
   **Then** it puts `score.min_confidence` and `import.max_rows` back to the values it read and sets `rescore.auto` to `ON`.

## Requirements

### Functional Requirements

- **FR-001**: `records.shown` MUST leave the quotation marks off a text only when its column is in `records.CODE_COLUMNS` (the keys of every `*_CODES` list, and `currency`), or when the value belongs to no column and is a word in capitals.
- **FR-002**: `records.describe_change` MUST apply no column rule to a key when `subject` is given.
- **FR-003**: `delete_company` MUST record the delete through `audit`, with the company's id among the values.
- **FR-004**: Answer changes MUST be kept by the question's id; `answer_subject(prompts, model)` gives the wording.
- **FR-005**: `pages.site_url` and `pages._host` MUST ignore a trailing dot of the host name when they check and compare it.
- **FR-006**: `company_stage_move` MUST write its timeline entry and its change only while the company still has the stage that was read, and a move to `FORMER` only while no agreement is active. A caller adds it after the agreement's own write, and for a move to `FORMER` whenever the company is a customer and an active agreement ends.
- **FR-007**: `records.iso_timestamp` MUST raise `BadBody` for a moment that cannot be put in UTC; `TIME_FORMATS` holds an hour with AM or PM and no minutes; `records._email` refuses `<` and `>`.
- **FR-008**: The smoke test MUST fail when a proposals email it waits for is not stored, and MUST put back the settings it changed when it exits with an error.

### Endpoints

No endpoint is added or removed, and no action changes.

### Not in this feature

- A host name whose last label is not in Latin letters (for example `.рф`) is still refused by the page reader. It belongs with the work on regions and languages.
- The stage change when a first deal is created keeps its own conditional update; two first deals at the same moment can still write two entries.
- Unit tests for the contact, company, and task handlers themselves. The smoke test covers their paths.
- The eleven smaller findings that the audit left out of its twenty.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes with the tests named above.
- **SC-002**: `./preview-test.sh` passes in the pipeline.
