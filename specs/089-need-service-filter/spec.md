<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Filter the company list by service needed

**Feature Branch**: `203-need-service-filter`

**Created**: 2026-12-05

**Status**: Implemented.

**Input**: Issue #203. The UI's company list filters by the service a company needs (UI PRD 5.2).

## User Scenarios & Testing

### User Story 1 - Filter the company list by service needed (Priority: P1)

**Acceptance Scenarios**:

1. **Given** two companies, one at and one below the Need threshold for a service,
   **When** `GET /api/v1/companies?need_service_id=` names it,
   **Then** only the first is listed.
2. **Given** a service id that does not exist,
   **When** the same is asked,
   **Then** the list is empty.

## Requirements

- **FR-001**: `need_service_id` keeps the companies whose stored Need for that service is at or above the setting `score.reach_out.min_need`, 60 when it is missing.
- **FR-002**: A service that is not active matches nothing. A service that is not offered can still be filtered by.
- **FR-003**: It combines with every other filter and sort. An unknown id gives an empty list, as the other filters do.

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
| The threshold is changed while pages are read | A later page uses the new threshold, so rows can be repeated or skipped, as for any change during paging |

## Success Criteria

- **SC-001**: On the preview, the filter answers 200 and matches the OpenAPI document.
