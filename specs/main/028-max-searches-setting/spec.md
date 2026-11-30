<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: The setting ai.research.max_searches

**Feature Branch**: `89-max-searches-setting`

**Created**: 2026-11-29

**Status**: Implemented. The migration is applied to the preview and the production database.

**Input**: Issue #89. The third audit of `andexor-carmen-api`, of 2026-11-29, found that the code reads the limit on billed web searches from the setting `ai.research.max_searches`, which no migration had added. The code is `src/ai.py` there, and its rule is `specs/062-audit3-addresses-dates/spec.md` (FR-004).

## User Scenarios and Testing

### User Story 1 - The search limit can be changed (Priority: P3)

**Independent Test**: `GET /api/v1/settings` of `andexor-carmen-api` lists `ai.research.max_searches` with the value `5`.

**Acceptance Scenarios**:

1. **Given** `ai.research.max_searches` is `5`,\
   **When** a research run by a model that searches the web is made,\
   **Then** it may make at most 5 searches, as before.
2. **Given** an administrator sets it to `3`,\
   **When** the next research run is made,\
   **Then** it may make at most 3 searches.

## Requirements

- **FR-001**: The migration `0030_max_searches_setting` adds the setting `ai.research.max_searches` with the value `5`, the fallback the code already used.
- **FR-002**: The value is a whole number from 1 to 20. `andexor-carmen-api` refuses any other value.
- **FR-003**: No table changes.
- **FR-004**: The migration is applied to the preview database first and then to the production database.

## Success Criteria

- **SC-001**: `./tools/build_schema.sh && python3 tools/check_schemas.py` prints ALL PASS.
- **SC-002**: Both databases are at schema version 30 and hold the setting with the value `5`. Checked on 2026-11-29.
