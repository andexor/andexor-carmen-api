<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: The company list shows the next task and the last activity

**Feature Branch**: `202-company-next-task`

**Created**: 2026-12-05

**Status**: Implemented.

**Input**: Issue #202. The UI's company list shows each company's next task and last activity (UI PRD 5.2).

## User Scenarios & Testing

### User Story 1 - The company list shows the next task and the last activity (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a company with two open tasks,
   **When** `GET /api/v1/companies` is read,
   **Then** `next_task` is the one due first.
2. **Given** a company with a note and a later automatic entry,
   **When** the same is read,
   **Then** `last_activity_at` is the automatic entry's time.

## Requirements

- **FR-001**: Each item holds `next_task` (`id`, `title`, `due_date`) or null: the open task due first, an undated one last, as the task list orders them.
- **FR-002**: Each item holds `last_activity_at` or null: the latest `occurred_at` of any entry on the company's timeline, logged by a person or written by Carmen. An entry dated in the future does not count until its time.
- **FR-003**: Both are read in the list's own statement, for the page that is returned.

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

## Success Criteria

- **SC-001**: On the preview, each item of the company list holds both fields, and the answer matches the OpenAPI document.
