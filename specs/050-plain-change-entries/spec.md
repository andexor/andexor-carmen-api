<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Change log entries are plain sentences

**Feature Branch**: `114-plain-change-entries`

**Created**: 2026-11-28

**Status**: Implemented, and live on the preview.

**Input**: Issue #114. On 2026-11-28 Ed asked for the other change log entries to be reworded into plain sentences, as was done for the primary contact (`specs/043-primary-contact-entry/spec.md`). An entry such as "Deal X edited: monthly_value_cents None to 50000" is not written for a person. This spec changes the wording that `specs/018-change-log/spec.md` gave. Where this spec and an earlier document differ, this spec governs.

## Why

The timeline is read by the people who work with a company. An entry that shows a column name, a number of cents, an id, or `None` makes them translate before they can read. With a sales team, most entries on a timeline are about somebody else's change, so each one must say by itself what happened.

## User Scenarios and Testing

### User Story 1 - An edit reads as a sentence (Priority: P1)

**Independent Test**: `./preview-test.sh` edits a fact, a deal, a company, and a task, and reads the sentence of each on the timeline.

**Acceptance Scenarios**:

1. **Given** a deal named Renewal with no monthly value,\
   **When** its monthly value is set to 500.00,\
   **Then** the timeline says "The monthly value of the deal Renewal has been set to 500.00 USD."
2. **Given** a task with the title "Call back",\
   **When** the title is changed to "Call back on Monday",\
   **Then** the timeline says 'The title of the task Call back has changed from "Call back" to "Call back on Monday".'
3. **Given** a company with the city Atlanta,\
   **When** the city is emptied,\
   **Then** the timeline says 'The city of the company Acme has been removed. It was "Atlanta".'
4. **Given** a deal owned by Ann Margaret,\
   **When** its owner becomes Bob Smithers,\
   **Then** the timeline says "The owner of the deal Renewal has changed from Ann Margaret to Bob Smithers."
5. **Given** an edit that changes two fields,\
   **When** it is recorded,\
   **Then** the entry holds one sentence for each field, and each sentence names the record.

### User Story 2 - A delete reads as a sentence and keeps what was held (Priority: P1)

**Independent Test**: The unit test `test_a_change_is_described_with_the_old_values`.

**Acceptance Scenarios**:

1. **Given** a fact has_website with the value YES and the source MANUAL,\
   **When** it is deleted,\
   **Then** the timeline says "The fact has_website has been deleted. It held: value YES, source MANUAL."

### User Story 3 - The other entries are sentences too (Priority: P2)

**Independent Test**: `./preview-test.sh` approves a renewal and reads its sentence.

**Acceptance Scenarios**:

1. **Given** a company in the stage LEAD,\
   **When** its stage is changed to PROSPECT,\
   **Then** the timeline says "The stage of the company Acme has changed from LEAD to PROSPECT."
2. **Given** a company whose first deal is created, or whose agreement became active or ended,\
   **When** its stage follows,\
   **Then** the timeline says "The stage of this company has changed from LEAD to PROSPECT, because a deal was created."
3. **Given** a company whose scores change notably,\
   **When** they are stored,\
   **Then** the timeline says "The scores have changed: Fit from 40 to 60, Need from nothing to 30, and the recommendation from nothing to PURSUE."
4. **Given** an agreement whose renewal is approved for 6 months,\
   **When** it is recorded,\
   **Then** the timeline says "The renewal of the agreement Hosting has been approved for 6 months. The end date has changed from 2027-06-30 to 2027-12-30."
5. **Given** a company that is archived,\
   **When** it is recorded,\
   **Then** the timeline says "The company Acme has been archived.", and "has been taken out of the archive." for the reverse.
6. **Given** an answer that a person or a run changes,\
   **When** it is recorded,\
   **Then** the timeline says 'The answer to "Is the site reliably up?" has changed from YES to NO.', and starts with "With the run by" and the model's name when a run replaced it.

### Edge Cases

- A linked record that has no name, or whose name could not be read, is shown as "a record with no name". The read of the names never fails the change.
- A question or a value that holds braces is shown as it is: no template is filled with text from outside.
- A value that is a code in capitals (a stage, a status, YES), a number, or a date is shown without quotation marks. Any other text is shown between straight double quotation marks.
- An empty value, an empty text, and an empty list are all shown as "nothing" in a delete, and decide between "set to", "removed", and "changed from".

## Requirements

### Functional Requirements

- **FR-001**: `records.describe_change` MUST write an edit as one sentence for each changed field: "The <field> of <record> has been set to <new>." when there was no value, "The <field> of <record> has been removed. It was <old>." when the new value is empty, and "The <field> of <record> has changed from <old> to <new>." otherwise.
- **FR-002**: `records.describe_change` MUST write a delete as "<Record> has been deleted. It held: <field> <value>, ...".
- **FR-003**: A field MUST be named in words (`records.field_label`): the column name with spaces, without the endings `_id`, `_cents`, and `_json`. `service_ids` is "services".
- **FR-004**: A value MUST be shown as a person reads it (`records.shown`): the name of a linked record, an amount with two decimals and the record's currency for a column that ends in `_cents`, "yes" or "no" for a switch, and "nothing" for no value.
- **FR-005**: `audit` MUST read the names of the linked records of a change (`link_names`, one batch, only when a link is part of the change) and MUST NOT fail the change when that read fails. The links and their names are `records.LINKS`.
- **FR-006**: The Worker log line of a change MUST hold the sentence and, under `before` and `after`, the stored values as they are, so that an id or a number of cents is not lost. It is written before the change, as before.
- **FR-007**: Every caller of `audit` MUST name its record with its article in lowercase ("the deal Renewal"). The entries for a stage change, a score change, an archive, an approved renewal, and an agreement that the scheduler ends MUST be sentences that end with a full stop.
- **FR-008**: An entry written before this feature keeps its old wording. No stored entry is changed.

### Endpoints

No endpoint is added or removed, and no action changes. Every endpoint that edits or deletes a record writes the new wording.

### Not in this feature

- Wording in another language. The entry is stored as English text; a timeline in the reader's language needs the change stored as data, which is a later feature.
- A date in words ("December 1, 2026"). A date stays in ISO 8601 form, which reads the same in every region.
- A sentence of its own for a switch ("The active of the service X ..."). A switch is edited only on a service, a rubric question, and an AI model, which have no company, so such a sentence reaches the Worker log only.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes with the tests `test_a_change_is_described_with_the_old_values` and `test_a_change_is_written_for_a_person`, which fail on the old wording.
- **SC-002**: `./preview-test.sh` passes and reads the new sentence for an edited fact, deal, company, and task, and for an approved renewal.
- **SC-003**: No entry made after this feature shows a column name with an underscore, an id, a number of cents, or `None`.
