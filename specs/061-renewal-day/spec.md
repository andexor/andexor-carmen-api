<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: A renewed term ends on the agreement's own day of the month

**Feature Branch**: `137-renewal-day`

**Created**: 2026-11-29

**Status**: Implemented, and live on the preview.

**Input**: Issue #137. One of the smaller findings of the audit of 2026-11-29: repeated renewals drift off the end of the month (January 31, February 28, March 28). On 2026-11-29 Ed chose: keep the first end day. The column is `specs/027-agreement-renewal-day/spec.md` in `andexor-carmen-main`. This spec adds to `specs/024-renewal-policy/spec.md` and `specs/049-audit-fixes-22-26/spec.md`.

## User Scenarios and Testing

### User Story 1 - A renewal goes back to its day (Priority: P2)

**Independent Test**: The unit test of `records.add_months` with a kept day, and `./preview-test.sh`, which reads `renewal_day` after an approval and after an end date set by hand.

**Acceptance Scenarios**:

1. **Given** an agreement that ends on 2027-01-31 with a term of one month and no kept day,\
   **When** its renewal is approved,\
   **Then** it ends on 2027-02-28 and `renewal_day` is 31.
2. **Given** that agreement,\
   **When** its renewal is approved three more times,\
   **Then** it ends on 2027-03-31, 2027-04-30, and 2027-05-31.
3. **Given** an agreement with a kept day,\
   **When** a person changes its end date by hand,\
   **Then** `renewal_day` is empty, and the next approval keeps the day of the new end date.
4. **Given** a body that names `renewal_day`,\
   **When** an agreement is created or edited,\
   **Then** the field is not taken: only an approval and an edit of the end date write it.

### Edge Cases

- An agreement that had already drifted before this feature (it ends on the 28th but began on the 31st) keeps the 28th: the first day is not stored anywhere. Setting its end date by hand to the right day corrects it.
- A term that ends on February 29 keeps 29, and ends on February 28 in a year without one.

## Requirements

### Functional Requirements

- **FR-001**: `records.add_months(day, months, keep)` MUST land on the day `keep` when the month has it, and on the month's last day when it does not.
- **FR-002**: `approve_renewal` MUST use the agreement's `renewal_day`, or the day of its end date when there is none, and MUST store that day with `COALESCE(renewal_day, ?)` in the same conditional update as the end date.
- **FR-003**: `update_agreement` MUST set `renewal_day` to NULL in the same update when `end_date` changes.
- **FR-004**: `renewal_day` is in the agreement's record model and not in `AGREEMENT_FIELDS`.

### Endpoints

No endpoint is added or removed, and no action changes. The agreement in every answer has the new field `renewal_day`.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes: 2027-01-31 renewed monthly gives 02-28, 03-31, 04-30, 05-31.
- **SC-002**: `./preview-test.sh` passes: after an approval `renewal_day` is the day of the end date it was approved for, and after an end date set by hand it is null.
