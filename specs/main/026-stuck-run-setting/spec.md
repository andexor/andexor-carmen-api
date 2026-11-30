<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: The setting ai.run.stuck_minutes

**Feature Branch**: `85-stuck-run-setting`

**Created**: 2026-11-29

**Status**: Implemented. The migration is applied to the preview and the production database.

**Input**: Issue #85. On 2026-11-29 Ed asked for the time after which an AI run counts as stuck to be a setting, not a constant. The code that reads it is `specs/059-audit2-smaller/spec.md` (FR-010) in `andexor-carmen-api`, which keeps 60 as the fallback.

## User Scenarios and Testing

### User Story 1 - The limit can be changed without a deploy (Priority: P3)

**Independent Test**: `GET /api/v1/settings` of `andexor-carmen-api` lists `ai.run.stuck_minutes` with the value `60`.

**Acceptance Scenarios**:

1. **Given** `ai.run.stuck_minutes` is `60`,\
   **When** the scheduler runs,\
   **Then** a run that has been queued or running for more than 60 minutes is marked failed, and is not started again.
2. **Given** an administrator sets it to `30`,\
   **When** the scheduler runs next,\
   **Then** the limit is 30 minutes.

## Requirements

- **FR-001**: The migration `0028_stuck_run_setting` adds the setting `ai.run.stuck_minutes` with the value `60`.
- **FR-002**: The value is a whole number of minutes, at least 1. `andexor-carmen-api` refuses any other value.
- **FR-003**: No table changes.
- **FR-004**: The migration is applied to the preview database first and then to the production database.

## Success Criteria

- **SC-001**: `./tools/build_schema.sh && python3 tools/check_schemas.py` prints ALL PASS.
- **SC-002**: Both databases are at schema version 28 and hold the setting with the value `60`. Checked on 2026-11-29.
