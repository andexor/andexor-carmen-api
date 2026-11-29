<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: A change log entry names the value an edit really replaced

**Feature Branch**: `136-true-old-value`

**Created**: 2026-11-29

**Status**: Implemented, and live on the preview.

**Input**: Issue #136. One of the smaller findings of the audit of 2026-11-29: when two people edit one record at the same moment, both timeline entries name the same old value, although the second edit replaced the first one's value. On 2026-11-29 Ed chose: fix the sentence only. Both edits are still stored and the later one wins; refusing the second edit waits for the screens. This spec adds to `specs/018-change-log/spec.md` and `specs/050-plain-change-entries/spec.md`.

## Why

With a sales team, two people will sometimes save the same record within the same second. The timeline is the record of what happened. "From A to B" and "from A to C" cannot both be true: the second edit replaced B.

## User Scenarios and Testing

### User Story 1 - The entry names the true old value (Priority: P2)

**Independent Test**: `./preview-test.sh` sends two edits of a company's city at the same moment and reads the timeline. The unit tests `test_an_edit_is_guarded_by_the_values_it_read`, `test_an_edit_whose_record_moved_is_read_again`, and `test_every_edit_with_a_timeline_entry_is_read_again`.

**Acceptance Scenarios**:

1. **Given** a company whose city is Atlanta and two edits at the same moment, to Boston and to Chicago,\
   **When** both are stored,\
   **Then** both are answered 200, one entry says "from Atlanta to Boston" and the other "from Boston to Chicago", or the same with the cities in the other order. Never two entries "from Atlanta".
2. **Given** an edit whose record changed between its read and its write,\
   **When** its batch is refused,\
   **Then** the edit runs again from its read, with every check it makes, and the Worker log holds a line `carmen_edit_again`.
3. **Given** a record that changes under an edit three times in a row,\
   **When** the third try is refused,\
   **Then** the edit is answered 409.
4. **Given** two edits at the same moment that change different fields,\
   **When** both are stored,\
   **Then** neither is read again: an edit is guarded only by the fields it changes.

### Edge Cases

- The services of a deal or an agreement are not a column, so they are not guarded: two edits of the services at the same moment can still both name the same old list.
- An edit of a record with no company (a task with none) has no timeline entry and is not guarded.
- The Worker log line of a try that was refused names an old value that had already been replaced. The line `carmen_edit_again` with the same request id says so.

## Requirements

### Functional Requirements

- **FR-001**: `edit_guard(database, table, row_id, before, after)` MUST give a statement that fails, with the database's "integer overflow", unless every column in `after` still holds its value in `before`.
- **FR-002**: `audit(..., guard=(table, id))` MUST put that statement before the timeline entry, so the entry and the edit are written together or not at all.
- **FR-003**: `failed` MUST raise `RecordMoved` when the database's error is the guard's, and `reread` MUST run the handler again, at most `EDIT_TRIES` (3) times in all, and then answer 409.
- **FR-004**: The edits of a company, a contact, a timeline entry, a task, a fact, a deal, an agreement, and a run's rating MUST pass `guard` and carry `@reread`, directly above the function.

### Endpoints

No endpoint is added or removed, and no action changes. Each of the eight `PATCH` routes named in FR-004 can now answer 409 after three refused tries.

### Not in this feature

- Refusing the second edit. A screen would send the version of the record it showed and get 409 when the record changed since. That is a decision for the screens.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes with the three tests named above.
- **SC-002**: `./preview-test.sh` passes: two edits at the same moment leave one entry that names Atlanta as the old value.
