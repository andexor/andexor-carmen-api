<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Constitution 2.4.0, writes hold under concurrency and lose no data

**Feature Branch**: `95-constitution-concurrency`

**Created**: 2026-11-30

**Status**: Written. No migration and no code.

**Input**: Issue #95. Four audits of `andexor-carmen-api` kept finding the same two kinds of fault after the code was written: a write that rested on an earlier read, and a way to lose data. Ed asked on 2026-11-30 that the rules that prevent them be part of the constitution, so that they are in every design from its first specification, and that a problem seen twice be fixed as a class.

## User Scenarios and Testing

### User Story 1 - A design states its guardrails before code (Priority: P1)

**Independent Test**: Read a new specification against principle XI and the delivery workflow: each write in it says what holds when two run at once and when it stops halfway.

**Acceptance Scenarios**:

1. **Given** a new feature with a write,\
   **When** its specification and plan are written,\
   **Then** they say which conditions the write checks in its own statement or transaction, and what a failure leaves behind.
2. **Given** a handler that reads and then writes,\
   **When** it is built,\
   **Then** it has a test in which a change arrives between the read and the write, as `tests/test_handlers.py` in `andexor-carmen-api` does.
3. **Given** a fault of a kind that was fixed before,\
   **When** it is fixed again,\
   **Then** every place with the same shape is fixed with it, and a rule or a check is added.

## Requirements

- **FR-001**: Principle XI, "Writes Hold Under Concurrency and Lose No Data (API)", is added. It states that every condition a write depends on is checked in the write's own statement or transaction, that an entry is written under the same condition as its change, that such a handler has a test with a change in between, and the rules that prevent data loss.
- **FR-002**: Principle VIII gains what a failure's log line holds, that a known cause has its own status and code, that a 500 answer and a silent failure are rare and intended, and that bad input is refused at the boundary. Prevention is added to handling and does not replace it: a handler stays unless it can be shown with little effort that the call cannot fail (Ed, 2026-11-30).
- **FR-003**: The delivery workflow gains two rules: a specification and a plan answer "how does this break?" before code, with one more read of the whole design before tasks; and a problem seen twice is fixed as a class.
- **FR-004**: The version is 2.4.0 (MINOR: a principle is added). The child repos receive the copy when work next begins in them.

## Success Criteria

- **SC-001**: `./tools/build_schema.sh && python3 tools/check_schemas.py` prints ALL PASS, as before: nothing in the schema changes.
- **SC-002**: `andexor-carmen-api` already meets principle XI in the places its fourth audit covered (its `specs/066-audit4-writes/spec.md`).
