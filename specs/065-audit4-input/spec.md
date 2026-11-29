<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Fourth audit, dates, imported columns, and research input (fixes 1, 2, 6, 15, 19)

**Feature Branch**: `147-audit4-input`

**Created**: 2026-11-29

**Status**: Implemented, and live on the preview.

**Input**: Issue #147. The fourth audit, of 2026-11-29, findings 1, 2, 6, 15, and 19, with three smaller findings (a half that rounds down, a line break in an email subject, the list of weekdays written twice). This spec changes `specs/013-csv-import/spec.md` FR-007: columns that share a target are joined only for the targets named in FR-002 here.

## User Scenarios and Testing

### User Story 1 - A date that does not exist is refused (Priority: P1)

**Independent Test**: The unit test `test_a_date_that_does_not_exist_is_refused_and_never_read_as_today`.

**Acceptance Scenarios**:

1. **Given** a task, an agreement, a fact, or a CSV column with a date field,\
   **When** the date is "feb 30", "Nov 31, 2027", or "02/30/2026 5pm",\
   **Then** the answer is 400 and nothing is stored. It is never read as today.
2. **Given** a real date written with a month name ("feb 28"),\
   **When** it is sent,\
   **Then** it is read as before.

### User Story 2 - Two columns never make one website or one email (Priority: P1)

**Independent Test**: The unit test `test_two_columns_for_one_website_or_email_keep_the_first_and_are_not_joined`.

**Acceptance Scenarios**:

1. **Given** a file with the columns "Website" and "Domain", both mapped to the company's website,\
   **When** a row is imported,\
   **Then** the website is the first column that holds a value, and the domain is derived from it alone.
2. **Given** the columns "First Name" and "Last Name", or two address lines,\
   **When** a row is imported,\
   **Then** they are joined with a space, as before.

### User Story 3 - Text from outside stays inside its data block (Priority: P1)

**Independent Test**: The unit test `test_text_from_outside_cannot_close_its_tag`.

**Acceptance Scenarios**:

1. **Given** a web page that holds `</pages x>`, `</pages/>`, or `<pages a=1>`,\
   **When** a prompt is made from it,\
   **Then** the tag is taken out, and the prompt is the same as for the page without it.

### User Story 4 - A long Claude search keeps all of its parts (Priority: P2)

**Independent Test**: The unit test `test_a_search_paused_twice_keeps_both_parts`.

**Acceptance Scenarios**:

1. **Given** a research turn that the API pauses twice,\
   **When** the third request is sent,\
   **Then** it holds both paused answers, in order.

### User Story 5 - The website reader reads a page once (Priority: P2)

**Independent Test**: The unit test `test_one_page_in_several_spellings_is_read_once`.

**Acceptance Scenarios**:

1. **Given** a home page that links to `/about`, `/about/`, `https://www.acme.com/about`, and `/about?ref=nav`,\
   **When** the links are picked,\
   **Then** the page is picked once.
2. **Given** a link that redirects to a page that was already read,\
   **When** the site is read,\
   **Then** that page is not sent to the model a second time.

## Requirements

### Functional Requirements

- **FR-001**: `records.fuzzy_moment` MUST answer none when the phrase library found neither a date nor a time, and for a phrase that holds a date in digits, which `fixed_moment` has already refused.
- **FR-002**: `imports.row_values` MUST join columns that share a target only for the targets in `imports.JOINED` (company name, street, and summary; contact name and notes). For any other target the first column with a value is kept.
- **FR-003**: `ai.untag` MUST take out an opening or closing tag of the prompt's names whatever follows the name inside the brackets.
- **FR-004**: `ai.Claude.ask` MUST send every paused answer back, in the order received.
- **FR-005**: `pages.pick_links` MUST treat two links as one page when they differ only in scheme, a leading "www.", a last slash, or a query (`pages.same_page`), and `pages.read_site` MUST drop a page whose final address was already read.
- **FR-006**: `scoring._percent` MUST round a half up also when floating point puts it a little under the half.
- **FR-007**: `notify.render` MUST split a template into subject and body before it is filled, and put each value of the subject on one line.
- **FR-008**: `notify` MUST take the names of the weekdays from `records.DAYS`.

### Endpoints

No endpoint is added or removed, and no action changes.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes with the tests named above, `test_a_line_break_in_a_value_does_not_end_the_subject`, and the half of 22.5 in `test_halves_round_up`.
- **SC-002**: `./preview-test.sh` passes, with a task's due date "feb 30" answered 400.
