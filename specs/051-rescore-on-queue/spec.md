<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Rescore on the queue

**Feature Branch**: `116-rescore-on-queue`

**Created**: 2026-11-28

**Status**: Implemented, and live on the preview.

**Input**: Issue #116. `specs/034-rescore-retry/spec.md` left the move of the rescoring from the request to the `RUNS` queue for Ed to decide. On 2026-11-28 Ed decided: use the queue. This spec changes `specs/034-rescore-retry/spec.md` and `specs/040-rescore-switch/spec.md`. Where this spec and an earlier document differ, this spec governs.

## Why

A change to a rubric question, a service, or a score setting moves the scores of every company. Until now the request that made the change also rescored every company before it answered. With more companies the person waits longer, and past the limits of one request the rescoring is cut off. Work that outlasts a request belongs on the queue, where a consumer ran 200 seconds (`specs/009-ai-runs/spec.md`).

## User Scenarios and Testing

### User Story 1 - A change is answered at once (Priority: P1)

**Independent Test**: `./preview-test.sh` changes a threshold, sees the request for a rescoring in the answer, and waits until the queue has cleared it.

**Acceptance Scenarios**:

1. **Given** the switch `rescore.auto` is `ON`,\
   **When** a change that moves every score is stored,\
   **Then** the answer comes without rescoring, the setting `rescore.requested` holds the request, and a message that holds `rescore` is on the queue.
2. **Given** that message,\
   **When** the queue handler takes it,\
   **Then** every company that has answers is rescored and `rescore.requested` is cleared.
3. **Given** the switch is `OFF`,\
   **When** such a change is stored,\
   **Then** nothing is queued, and the request waits until the switch is `ON` again, as before.

### User Story 2 - Nothing is lost and nothing is done twice (Priority: P1)

**Independent Test**: The unit tests of `RescoreSwitchTest` and `QueueMessageTest` in `tests/test_runs.py`.

**Acceptance Scenarios**:

1. **Given** the queue cannot take the message,\
   **When** the change is stored,\
   **Then** the change is answered as stored, the failure is logged, and the scheduler rescores within the hour, because the request is still set.
2. **Given** the queued rescoring fails,\
   **When** the handler ends,\
   **Then** it has raised nothing, the message is acknowledged, the request is still set, and the scheduler rescores.
3. **Given** two messages for one request, or a message that comes after the scheduler rescored,\
   **When** the second is handled,\
   **Then** it finds no request and rescores nothing.
4. **Given** the switch was turned `OFF` after a message was queued,\
   **When** the message is handled,\
   **Then** nothing is rescored and the request stays.

### Edge Cases

- A second change while a rescoring runs writes a new request. The rescoring clears only the request it found, so the second change's message rescores again.
- Two rescorings at the same moment are safe: each write of scores is guarded by the company's mark (`specs/039-score-version-mark/spec.md`).

## Requirements

### Functional Requirements

- **FR-001**: `rescore_after` MUST NOT rescore. With the switch not `OFF` it MUST send the message `{"rescore": true}` to `RUNS`.
- **FR-002**: A failure to send MUST be logged with the step `queue_rescore` and MUST NOT fail the request: the change is stored and its request is set.
- **FR-003**: The queue handler MUST call `process_rescore` for a message whose `rescore` is true, and acknowledge it.
- **FR-004**: `process_rescore` MUST NOT raise. It MUST do nothing when `rescore.requested` is empty or `rescore.auto` is `OFF`, and otherwise call `rescore_all`.
- **FR-005**: `POST /api/v1/rubric/recompute` and the scheduler's step `rescore` stay as they are.

### Endpoints

No endpoint is added or removed, and no action changes. The endpoints that call `rescore_after` answer before the scores are new: `POST /api/v1/rubric` and `PATCH /api/v1/rubric/{id}` (`MANAGE`), `PATCH /api/v1/services/{id}` (`MANAGE`), and `PATCH /api/v1/settings` (`MANAGE`).

### Not in this feature

- `POST /api/v1/rubric/recompute` still rescores inside the request and answers the number of companies. A person asks for it and waits for the number; moving it needs a new answer, so it is a decision of its own.
- A sign on a screen that scores are being recomputed. The setting `rescore.requested` is not empty during that time, so a screen can show it.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes with the six tests of `RescoreSwitchTest` and the rescoring test of `QueueMessageTest`.
- **SC-002**: `./preview-test.sh` passes: after a threshold change, and after the switch goes `ON` with a request waiting, the answer shows the request and the queue clears it.
