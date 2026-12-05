<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: A person's view preferences are stored in the database

**Feature Branch**: `223-user-preferences`

**Created**: 2026-12-05

**Status**: Implemented.

**Input**: Issue #223. Ed: how a view is remembered must be stored in the database, not in a cookie, so that nothing is lost when a cookie expires or is deleted, and it must be applied whenever the view is shown.

## User Scenarios & Testing

### User Story 1 - My views are as I left them, on every device (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a person saved a sort for the view `companies`,
   **When** they read their preferences from another device,
   **Then** the sort is there.
2. **Given** two screens change different settings of one view,
   **When** both save,
   **Then** both changes are kept.
3. **Given** a `READER`,
   **When** they save a preference,
   **Then** it is stored. No record of the business changes.

## Requirements

- **FR-001**: `user_preference` holds one row for each user and view: `view`, `settings` (a JSON object of at most 4000 characters), `updated_at`. A user has at most 100 views.
- **FR-002**: `GET /api/v1/me/preferences` returns the caller's own rows.
- **FR-003**: `PATCH /api/v1/me/preferences/{view}` merges the body into the stored settings in one statement. A null value removes a setting, so the UI's default applies again. Nothing else is deleted.
- **FR-004**: The new action `PREFER` is allowed to `READER`, `MEMBER`, and `ADMIN`. No caller reaches another person's preferences: the user is taken from the sign-in, never from the request.
- **FR-005**: The API does not read the settings. The UI names them and their values.
- **FR-006**: Rows with no user belong to a service token that acts as `ADMIN`, which only the preview's test token does.

## Endpoints

| Endpoint | Action |
|----------|--------|
| `GET /api/v1/me/preferences` | `READ` |
| `PATCH /api/v1/me/preferences/{view}` | `PREFER` |

## Data model

Migration `0052_user_preference`: the table `user_preference`. It only adds, so the code that is running keeps working.

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| Two saves at the same moment | Each merges into what is stored then. For the same setting, the later one wins |
| A save that is sent twice | The same result |
| A view name or settings that are too long, not an object, or one view too many | 400, nothing stored. The database holds the limits too |
| The database is down | The step (`list_preferences` or `save_preference`) is logged and the standard error shape is answered. Nothing is half stored |
| A stored value cannot be read back | The list fails and is logged. Nothing is answered as if there were no preferences |
| A user is removed from the database | Their preferences go with them |

## Success Criteria

- **SC-001**: On the preview, two saves of one view are merged, and the answer matches the OpenAPI document.
