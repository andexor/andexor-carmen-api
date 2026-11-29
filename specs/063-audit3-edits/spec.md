<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Third audit, edits and their guards (fixes 4, 5, 6, 7, 14)

**Feature Branch**: `142-audit3-edits`

**Created**: 2026-11-29

**Status**: Implemented, and live on the preview.

**Input**: Issue #142. The third audit, of 2026-11-29, findings 4, 5, 6, 7, and 14, with the guard test of finding 13. This spec changes `specs/060-true-old-value/spec.md` and `specs/043-primary-contact-entry/spec.md`, and adds to `specs/009-ai-runs/spec.md`. Where this spec and an earlier document differ, this spec governs.

## Why

Spec 060 made an edit hold only while the fields it changes are as they were read. Five gaps were left. An edit still wrote every field the body sent, so a field repeated unchanged could undo a colleague's change. The stage and the primary contact were outside the guard. A record deleted in between passed it. And a proposed fact could be accepted twice.

## User Scenarios and Testing

### User Story 1 - An edit writes only what it changes (Priority: P1)

**Independent Test**: `./preview-test.sh` sends a whole form that repeats the stage and the city, and counts one new timeline entry.

**Acceptance Scenarios**:

1. **Given** a screen sends `{"phone": "555", "stage": "LEAD"}` for a company it read as a lead, and an agreement made the company a customer in between,\
   **When** the edit is stored,\
   **Then** only the phone is written, and the company stays a customer.
2. **Given** an edit whose every field equals the stored record,\
   **When** it is sent,\
   **Then** nothing is written and the record is answered as it is.
3. **Given** a contact edit that repeats `is_primary` false while another person makes that contact primary,\
   **When** it is stored,\
   **Then** the mark is not written back.

### User Story 2 - Stage and primary contact are guarded too (Priority: P2)

**Independent Test**: The unit test `test_the_guards_fail_in_a_real_database_when_the_record_moved_or_is_gone`.

**Acceptance Scenarios**:

1. **Given** two stage changes of one company, or of one deal, at the same moment,\
   **When** both are stored,\
   **Then** the second is read again and its entry names the stage the first one set.
2. **Given** two people who make two different contacts primary at the same moment,\
   **When** both are stored,\
   **Then** the second sentence names the first one's contact as the one replaced.

### User Story 3 - A record that is gone is 404, not an entry (Priority: P2)

**Independent Test**: The same unit test: the guard fails for an id that is not there.

**Acceptance Scenarios**:

1. **Given** one person deletes a task while another marks it done,\
   **When** the edit's batch runs,\
   **Then** the guard fails, the edit is read again, the answer is 404, and no timeline entry is written.

### User Story 4 - A proposed fact is accepted once (Priority: P2)

**Independent Test**: The same unit test, for `still_proposed`.

**Acceptance Scenarios**:

1. **Given** two requests that accept the same proposed fact at the same moment,\
   **When** both are stored,\
   **Then** the fact is stored once with one entry; the second request is read again and is answered 409, or does nothing when it asked for every open fact.

## Requirements

### Functional Requirements

- **FR-001**: `update_company`, `update_contact`, and `update_task` MUST write only the fields that differ from the record that was read, and answer the record as it is when none does. A task's `completed_at` is written with a changed status.
- **FR-002**: `update_company` and `update_deal` MUST add `edit_guard` for the stage when the stage changes.
- **FR-003**: `update_contact` MUST add `PRIMARY_STILL` and an `edit_guard` for `is_primary` when the primary mark changes.
- **FR-004**: `edit_guard` MUST fail when the record is no longer there.
- **FR-005**: `decide_facts` MUST carry `@reread` and put `still_proposed` first in its batch.
- **FR-006**: A unit test MUST run `edit_guard`, `PRIMARY_STILL`, and `still_proposed` on an SQLite database and find the database's error text `MOVED`.

### Endpoints

No endpoint is added or removed, and no action changes. `POST /api/v1/runs/{id}/facts/decide` (`WRITE`) can answer 409 for a fact that was decided in the same moment.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes with the test named above.
- **SC-002**: `./preview-test.sh` passes: a whole form that changes one field adds one entry.
