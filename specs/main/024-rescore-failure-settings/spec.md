<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Settings and an email kind for a rescoring that failed

**Feature Branch**: `81-rescore-failure-settings`

**Created**: 2026-11-29

**Status**: Implemented. The migration is applied to the preview and the production database.

**Input**: Issue #81. Asked for by Ed on 2026-11-28: a rescoring that fails is retried once, then stopped, and reported in the Worker log, on the timeline of each company it left out, and by email. The code that uses the settings is `specs/053-rescore-failures/spec.md` in `andexor-carmen-api`.

## User Scenarios and Testing

### User Story 1 - A rescoring that keeps failing stops and is reported (Priority: P2)

**Independent Test**: `GET /api/v1/settings` of `andexor-carmen-api` lists `rescore.failures` with the value `0` and `rescore.max_attempts` with the value `2`.

**Acceptance Scenarios**:

1. **Given** a rescoring is waiting and `rescore.failures` is `0`,\
   **When** the rescoring fails,\
   **Then** `rescore.failures` is `1`, and the scheduler tries once more.
2. **Given** `rescore.failures` has reached `rescore.max_attempts`,\
   **When** the scheduler runs,\
   **Then** the rescoring is not tried, and an email of the kind `RESCORE_FAILED` was recorded when the last attempt failed.
3. **Given** a stopped rescoring,\
   **When** a new change asks for a rescoring, or a rescoring succeeds,\
   **Then** `rescore.failures` is `0` again.

## Requirements

- **FR-001**: The migration `0026_rescore_failure_settings` adds the setting `rescore.failures` with the value `0` and the setting `rescore.max_attempts` with the value `2`.
- **FR-002**: The migration adds the code `RESCORE_FAILED` to the domain `NOTIFICATION_KIND`.
- **FR-003**: No table changes, and no stored score is changed.
- **FR-004**: The migration is applied to the preview database first and then to the production database.

## Success Criteria

- **SC-001**: `./tools/build_schema.sh && python3 tools/check_schemas.py` prints ALL PASS.
- **SC-002**: Both databases are at schema version 26 and hold the two settings and the code. Checked on 2026-11-29.
