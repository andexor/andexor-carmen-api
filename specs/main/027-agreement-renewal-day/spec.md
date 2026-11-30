<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: An agreement remembers the day its term ends on

**Feature Branch**: `87-agreement-renewal-day`

**Created**: 2026-11-29

**Status**: Implemented. The migration is applied to the preview and the production database.

**Input**: Issue #87. The audit of `andexor-carmen-api` of 2026-11-29 found that repeated renewals drift off the end of the month: January 31, February 28, March 28. On 2026-11-29 Ed chose: keep the first end day. The code is `specs/061-renewal-day/spec.md` in `andexor-carmen-api`. The renewal policy itself is `specs/024-renewal-policy/spec.md` in `andexor-carmen-api`.

## User Scenarios and Testing

### User Story 1 - A renewal goes back to its day (Priority: P2)

**Independent Test**: A read of `pragma_table_info('agreement')` in each database lists `renewal_day`.

**Acceptance Scenarios**:

1. **Given** an agreement that ends on January 31 with a term of one month,\
   **When** its renewal is approved three times,\
   **Then** it ends on February 28, then March 31, then April 30, and `renewal_day` is 31.
2. **Given** an agreement with a `renewal_day`,\
   **When** a person changes its end date by hand,\
   **Then** `renewal_day` is empty, and the next approval takes the day of the new end date.

## Requirements

- **FR-001**: The migration `0029_agreement_renewal_day` adds `agreement.renewal_day`, an integer from 1 to 31 that may be NULL.
- **FR-002**: No stored agreement is changed: the column is NULL for every agreement until its next approval.
- **FR-003**: Only `andexor-carmen-api` writes the column. A caller cannot set it.
- **FR-004**: The migration is applied to the preview database first and then to the production database.

## Success Criteria

- **SC-001**: `./tools/build_schema.sh && python3 tools/check_schemas.py` prints ALL PASS.
- **SC-002**: Both databases are at schema version 29 and have the column. Checked on 2026-11-29.
