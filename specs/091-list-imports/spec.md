<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: List imports

**Feature Branch**: `205-list-imports`

**Created**: 2026-12-05

**Status**: Implemented.

**Input**: Issue #205. The UI needs a list of imports, to find one when the answer to its start was lost (UI PRD 5.10).

## User Scenarios & Testing

### User Story 1 - List imports (Priority: P1)

**Acceptance Scenarios**:

1. **Given** two imports,
   **When** `GET /api/v1/imports` is read,
   **Then** both are listed, the newest first.
2. **Given** a service token with the role `MACHINE`,
   **When** it asks for the list,
   **Then** the answer is 403.

## Requirements

- **FR-001**: `GET /api/v1/imports` answers a page (`items`, `next_cursor`) of `import_batch` rows, newest first, with `limit` (1 to 200, default 50) and `cursor`.
- **FR-002**: An item holds the row, with `file_name`, the counts, `created_by`, `started_at`, and `finished_at`. Whether a finished import succeeded, with its message, duplicates, and errors, is read from `GET /api/v1/imports/{import_id}`: the list reads no object from the bucket.

## Endpoints

| Endpoint | Action |
|----------|--------|
| `GET /api/v1/imports` | `READ` |

No data model change.

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| A read that fails, also a column that cannot be read back | The failure is logged with the step `list_imports` and answered with the standard error shape |
| Two requests at once, or a write during the read | A read only. Each statement sees one state of the database |
| An import starts while pages are read | A row can be repeated on the next page, as in every list |

## Success Criteria

- **SC-001**: On the preview, the list holds the import the smoke test made, and the answer matches the OpenAPI document.
