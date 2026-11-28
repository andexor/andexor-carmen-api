<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Recompute on the queue

**Feature Branch**: `118-recompute-on-queue`

**Created**: 2026-11-28

**Status**: Implemented, and live on the preview.

**Input**: Issue #118. `specs/051-rescore-on-queue/spec.md` moved the rescoring after a change to the `RUNS` queue and left `POST /api/v1/rubric/recompute` inside the request. On 2026-11-28 Ed decided: move the recompute to the queue too. This spec changes `specs/040-rescore-switch/spec.md` (FR-005) and `specs/051-rescore-on-queue/spec.md` (FR-005). Where this spec and an earlier document differ, this spec governs.

## Why

A recompute rescores every company that has answers, the same work as the rescoring after a change. Inside a request it makes the person wait, and with many companies it is cut off. It was the last rescoring that ran in a request.

## User Scenarios and Testing

### User Story 1 - A recompute is answered at once (Priority: P1)

**Independent Test**: `./preview-test.sh` asks for a recompute, gets 202 with the number of companies, and waits until the queue has cleared the request.

**Acceptance Scenarios**:

1. **Given** companies that have answers,\
   **When** a person calls `POST /api/v1/rubric/recompute`,\
   **Then** the answer is 202 with `companies`, the number of companies that will be rescored, the setting `rescore.requested` holds the request, and a message is on the queue.
2. **Given** that message,\
   **When** the queue handler takes it,\
   **Then** every company that has answers is rescored and `rescore.requested` is cleared.

### User Story 2 - A person's recompute runs while the switch is OFF (Priority: P1)

**Independent Test**: `./preview-test.sh` asks for a recompute while `rescore.auto` is `OFF`, and the request is cleared.

**Acceptance Scenarios**:

1. **Given** the switch `rescore.auto` is `OFF` and a change waits for its rescoring,\
   **When** a person calls `POST /api/v1/rubric/recompute`,\
   **Then** every company is rescored and the request is cleared, as before this feature.
2. **Given** a message of a recompute that comes after another rescoring cleared the request,\
   **When** it is handled,\
   **Then** it rescores nothing.

### Edge Cases

- The queue cannot take the message: the call is still answered 202, and the failure is logged. The request is set, so the scheduler rescores, at once when the switch is `ON` and after it is turned `ON` otherwise.
- The request cannot be recorded: the call is answered 500 and nothing is queued.

## Requirements

### Functional Requirements

- **FR-001**: `POST /api/v1/rubric/recompute` MUST record the request with `rescore_mark` and count the companies that have answers in one batch, send the message `{"rescore": true, "force": true}` through `queue_rescore`, and answer 202 with `companies`.
- **FR-002**: `queue_rescore` MUST NOT raise. `rescore_after` sends through it with `force` false.
- **FR-003**: The queue handler MUST pass the message's `force` to `process_rescore`. With `force`, `process_rescore` MUST NOT look at the switch. It still does nothing when no request waits.
- **FR-004**: `companies` is the number that will be rescored, counted when the call is made. It is no longer the number that was rescored.

### Endpoints

- `POST /api/v1/rubric/recompute`: `WRITE`, as before. Its status is now 202.

### Not in this feature

- An answer that tells when the rescoring ended. A caller reads the setting `rescore.requested`: it is empty when no rescoring waits or runs.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes with `test_a_rescoring_that_a_person_asked_for_runs_while_the_switch_is_off` and the forced message in `QueueMessageTest`.
- **SC-002**: `./preview-test.sh` passes: each recompute is answered 202 and the queue clears its request, also while the switch is `OFF`.
