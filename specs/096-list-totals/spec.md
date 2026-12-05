<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Every list says how long it is

**Feature Branch**: `219-list-totals`

**Created**: 2026-12-05

**Status**: Implemented.

**Input**: Issue #219. Ed, 2026-12-05: the UI shows every paged list with counts such as "1-10 of 132", and nothing is hidden because it is empty. A full list that only suggests there is more is not enough. This changes specs/006-today/spec.md and specs/023-weekday-digest/spec.md (FR-003, FR-006); where they differ, this spec governs.

## User Scenarios & Testing

### User Story 1 - Know how much there is (Priority: P1)

**Acceptance Scenarios**:

1. **Given** 132 companies,
   **When** `GET /api/v1/companies?limit=10` is read,
   **Then** the answer holds 10 items and `total` 132.
2. **Given** a day with nothing to report,
   **When** the digest is made,
   **Then** it holds every section, each with "(0 of 0)" and "- None".

## Requirements

- **FR-001**: Every list that is answered in pages holds `total`, the number of rows that match its filters, read in the same transaction as the page. `next_cursor` stays.
- **FR-002**: `GET /api/v1/today` holds `totals`, one number for each of its lists, and takes `cursor`, the rows to skip. `limit` and `cursor` cut every list alike; a screen that pages one list reads that list from the answer.
- **FR-003**: `POST /api/v1/imports/preview` takes `limit` (1 to 100, default 10) and `cursor`; `row_count` is its total.
- **FR-004**: The digest holds every section, also an empty one, in a fixed order. A heading says "(1-N of M)", or "(0 of 0)" with the line "- None". It no longer says "more than", "and more", or "Nothing to report".
- **FR-005**: A list is cut only by `core.read_page` and `core.read_lists`. A test fails for another statement with `OFFSET ?`, and for a route with `cursor` whose answer has no total.

## Endpoints

No endpoint is added. No migration.

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| A count or a page fails | The request fails and is logged with the step of its list; no page is given without its total |
| A write between two pages | The total is that of the moment of each page; a row can be repeated or skipped, as in every list |
| A cursor past the end | No items, with the true total |
| Long lists | Each page also counts its whole list; add stored counts when a list is large enough to be slow |

## Success Criteria

- **SC-001**: On the preview, a page and Today answer their totals, and they match the OpenAPI document.
