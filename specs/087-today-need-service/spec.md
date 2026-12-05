<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Today leads name the service that drives Need

**Feature Branch**: `201-today-need-service`

**Created**: 2026-12-05

**Status**: Implemented.

**Input**: Issue #201. The UI's Today screen shows, for each top lead, the service driving Need (UI PRD 5.1).

## User Scenarios & Testing

### User Story 1 - Today leads name the service that drives Need (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a top lead with Need scores for two offered services,
   **When** `GET /api/v1/today` is read,
   **Then** its `need_service` is the one with the higher score.
2. **Given** a top lead with no scored offered service,
   **When** the same is read,
   **Then** its `need_service` is null.

## Requirements

- **FR-001**: Each item of `top_leads` holds `need_service`: `service_id`, `name`, and `need_score`, or null.
- **FR-002**: It is the service with the highest stored `need_score` among those that are offered and active. A tie is broken by the service's `sort_order`, then its id.

## Endpoints

| Endpoint | Action |
|----------|--------|
| `GET /api/v1/today` | `READ` |

No data model change.

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| A read that fails, also a column that cannot be read back | The failure is logged with the step `load_today` and answered with the standard error shape |
| Two requests at once, or a write during the read | A read only. Each statement sees one state of the database |
| A service changed and the rescoring has not run yet | `need_service` follows the stored service scores and can differ from `need_score` until it runs |

## Success Criteria

- **SC-001**: On the preview, every item of `top_leads` holds `need_service`, and the answer matches the OpenAPI document.
