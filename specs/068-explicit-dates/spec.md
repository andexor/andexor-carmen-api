<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: The API reads only explicit dates

**Feature Branch**: `153-date-directions`

**Created**: 2026-11-29

**Status**: Implemented, and live on the preview.

**Input**: Issue #153. Ed decided on 2026-11-29 to take relative dates out of the API. Reading "friday" needs to know whether the day is to come or past, which day begins a week, and the person's time zone, and the API can show none of its guesses to the person before the date is stored. The UI will turn a relative date into a date on the screen, where the person sees the result at once. This spec replaces `specs/003-activities-and-tasks/spec.md` FR-021, the date phrases of `specs/049-audit-fixes-22-26/spec.md` (User Story 2, FR-004 to FR-006), and `specs/065-audit4-input/spec.md` FR-001.

## User Scenarios and Testing

### User Story 1 - A date is stored as it was stated (Priority: P1)

**Independent Test**: The unit test `test_a_relative_date_is_refused_in_every_field`.

**Acceptance Scenarios**:

1. **Given** any date field of any record, or the task filter `due_before`,\
   **When** the date is "tomorrow", "friday", "next week", or "3 months from today",\
   **Then** the answer is 400 and nothing is stored.
2. **Given** the same fields,\
   **When** the date is stated outright ("2026-12-01", "12/1/2026", "Dec 1, 2026", with or without a time),\
   **Then** it is stored as before.
3. **Given** a CSV file with a relative date in a date column,\
   **When** the file is imported,\
   **Then** that row is reported as an error, as for any date that is not understood.

### User Story 2 - The API carries no date library (Priority: P3)

**Independent Test**: The unit test `test_the_date_library_is_gone`.

**Acceptance Scenarios**:

1. **Given** the repo,\
   **When** its dependencies are listed,\
   **Then** `parsedatetime` is not among them.

## Requirements

### Functional Requirements

- **FR-001**: `records.parse_moment` MUST read only ISO 8601 and the forms in `records.DATE_FORMATS` and `records.TIME_FORMATS`, and raise `BadBody` for anything else.
- **FR-002**: `records.fuzzy_moment`, `records.is_phrase`, and `phrase_zone` in `src/app.py` are removed, and `records.iso_date`, `iso_timestamp`, `iso`, and `clean` take no time zone and no moment to count from.
- **FR-003**: The dependency `parsedatetime` is removed from `pyproject.toml` and `uv.lock`.
- **FR-004**: The setting `digest.time_zone` keeps its other uses: the day of the digest, of an alert, and of `GET /api/v1/today`.

### Endpoints

No endpoint is added or removed, and no action changes. Every endpoint with a date field, and `GET /api/v1/tasks` with `due_before`, now answers 400 for a relative date.

## Out of Scope

- Reading a relative date on the screen: that is the UI's, with weeks that run from Sunday to Saturday (Ed, 2026-11-29).

## Success Criteria

- **SC-001**: `./unit-test.sh` passes with the two tests named above.
- **SC-002**: `./preview-test.sh` passes, with a task's due date "tomorrow" answered 400 and tomorrow's date, stated outright, stored.
