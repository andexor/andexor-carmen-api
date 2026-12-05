<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: A deal says when it entered its stage

**Feature Branch**: `204-deal-stage-entered`

**Created**: 2026-12-05

**Status**: Implemented.

**Input**: Issue #204. The UI's pipeline board shows the days each deal has been in its stage (UI PRD 5.7).

## User Scenarios & Testing

### User Story 1 - A deal says when it entered its stage (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a deal that never changed stage,
   **When** it is read,
   **Then** `stage_entered_at` is its `created_at`.
2. **Given** a deal whose stage was changed,
   **When** it is read,
   **Then** `stage_entered_at` is the time of that change.

## Requirements

- **FR-001**: Every answer that holds a deal with its services (the list, one deal, create, edit, and the open deals of a company) holds `stage_entered_at`.
- **FR-002**: It is the `created_at` of the deal's latest `STAGE_CHANGE` entry, else the deal's `created_at`. Such an entry cannot be edited or deleted.
- **FR-003**: The deals of `GET /api/v1/today` do not hold it.

## Endpoints

| Endpoint | Action |
|----------|--------|
| `GET /api/v1/deals` | `READ` |
| `GET /api/v1/deals/{deal_id}` | `READ` |
| `GET /api/v1/companies/{company_id}` | `READ` |

No data model change.

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| A read that fails, also a column that cannot be read back | The failure is logged with the step of the read and answered with the standard error shape |
| Two requests at once, or a write during the read | A read only. Each statement sees one state of the database |
| A stage change and its entry | They are one transaction, so one is never seen without the other |

## Success Criteria

- **SC-001**: On the preview, a deal holds `stage_entered_at`, and the answer matches the OpenAPI document.
