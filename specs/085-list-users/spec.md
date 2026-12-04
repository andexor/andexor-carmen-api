<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: List users

**Feature Branch**: `197-list-users`

**Created**: 2026-12-04

**Status**: Implemented.

**Input**: Issue #197. "I need an API to get a list of users, using GET /api/v1/users. Let it list all records in the app_user table."

## User Scenarios & Testing

### User Story 1 - See who the users are (Priority: P1)

**Acceptance Scenarios**:

1. **Given** rows in `app_user`, active and inactive,
   **When** a person with any role calls `GET /api/v1/users`,
   **Then** the answer is 200 and holds every row.
2. **Given** a service token with the role `MACHINE`,
   **When** it calls `GET /api/v1/users`,
   **Then** the answer is 403.

## Requirements

- **FR-001**: `GET /api/v1/users` answers `items`, every row of `app_user`, active and inactive, sorted in SQL by `display_name` without regard to case. A user with no `display_name` comes last. Users with the same name, or with none, are in the order of `email`.
- **FR-002**: Each item holds `id`, `email`, `display_name`, `role`, `active`, and `created_at`.
- **FR-003**: The list is not paged, like `GET /api/v1/settings`. The users are the people who sign in, so the list stays short.
- **FR-004**: A failed read is logged with its step, `list_users`, and answered with the standard error shape.

## Endpoints

| Endpoint | Action |
|----------|--------|
| `GET /api/v1/users` | `READ` |

No data model change.

## Success Criteria

- **SC-001**: On the preview, `GET /api/v1/users` with the service token answers 200 with `items`, and the answer matches the OpenAPI document.
