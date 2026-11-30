<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: The rescore job is tried once

**Feature Branch**: `83-rescore-one-attempt`

**Created**: 2026-11-29

**Status**: Implemented. The migration is applied to the preview and the production database.

**Input**: Issue #83. On 2026-11-29 Ed changed course on `specs/024-rescore-failure-settings/spec.md`: no retry for the rescore job. A failure may have a cause that a second attempt cannot cure, and with many companies a second attempt costs as much as the first. After some time with real failures it will be clearer which kinds can be retried. The code is `specs/054-rescore-no-retry/spec.md` in `andexor-carmen-api`. Where this spec and spec 024 differ, this spec governs.

## User Scenarios and Testing

### User Story 1 - A failed rescore job is not tried again (Priority: P1)

**Independent Test**: `GET /api/v1/settings` of `andexor-carmen-api` lists `rescore.max_attempts` with the value `1`.

**Acceptance Scenarios**:

1. **Given** `rescore.max_attempts` is `1`,\
   **When** the rescore job fails,\
   **Then** `rescore.failures` reaches the limit at once, and the job is not tried again until a person turns `rescore.auto` to `ON` or asks for a recompute.

## Requirements

- **FR-001**: The migration `0027_rescore_one_attempt` sets `rescore.max_attempts` to `1` and its description to say that 1 is no retry.
- **FR-002**: The setting stays, so a retry can be allowed again by a change of its value.
- **FR-003**: No table changes, and no stored score is changed.
- **FR-004**: The migration is applied to the preview database first and then to the production database.

## Success Criteria

- **SC-001**: `./tools/build_schema.sh && python3 tools/check_schemas.py` prints ALL PASS.
- **SC-002**: Both databases are at schema version 27 and hold `rescore.max_attempts` with the value `1`. Checked on 2026-11-29.
