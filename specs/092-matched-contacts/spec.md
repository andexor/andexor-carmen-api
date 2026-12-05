<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: A company search says which contacts matched

**Feature Branch**: `206-matched-contacts`

**Created**: 2026-12-05

**Status**: Implemented.

**Input**: Issue #206. The UI's search shows the contact that matched (UI PRD 5.12).

## User Scenarios & Testing

### User Story 1 - A company search says which contacts matched (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a company with two contacts that match a search,
   **When** `GET /api/v1/companies?q=` is read,
   **Then** its `matched_contacts` holds both, in the order of their names.
2. **Given** a company that matches by its own name only,
   **When** the same is read,
   **Then** its `matched_contacts` is empty.

## Requirements

- **FR-001**: Each item of the company list holds `matched_contacts`: the `id`, `name`, and `email` of every contact of the company whose name or email holds the text of `q`.
- **FR-002**: It is empty without `q`, and when only the company matched. The companies that are listed do not change.

## Endpoints

| Endpoint | Action |
|----------|--------|
| `GET /api/v1/companies` | `READ` |

No data model change.

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| A read that fails, also a column that cannot be read back | The failure is logged with the step `list_companies` and answered with the standard error shape |
| Two requests at once, or a write during the read | A read only. Each statement sees one state of the database |
| A long or hostile search text | It is bound, never a `LIKE` pattern, as before |

## Success Criteria

- **SC-001**: On the preview, a search for a contact names it, and the answer matches the OpenAPI document.
