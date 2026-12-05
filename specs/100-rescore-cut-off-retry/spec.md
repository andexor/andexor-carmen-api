<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: A rescore job that the platform cut off is tried once more

**Feature Branch**: `227-rescore-cut-off-retry`

**Created**: 2026-12-05

**Status**: Implemented.

**Input**: Issue #227. Cloudflare has twice canceled a rescore delivery. Carmen counted that as a failure and switched `rescore.auto` to `OFF`. Ed decided on 2026-12-05 that such a job is tried once more. This changes `specs/054-rescore-no-retry/spec.md` and FR-002 of `specs/084-claim-redelivery/spec.md` for this one case.

## User Scenarios and Testing

### User Story 1 - One cancellation does not switch rescoring off (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a rescore job that the platform cut off before it recorded anything, **When** its message is delivered again or another job takes over its claim, **Then** the rescoring runs, the log holds `carmen_rescore_cut_off`, and no failure is counted.
2. **Given** that the retry is cut off too, **When** the next job takes over, **Then** it counts as a failure as in `specs/053-rescore-failures/spec.md`: the switch goes `OFF` and one email is sent.
3. **Given** a job that recorded how it ended, **When** a later job is cut off, **Then** that one has a retry of its own.

## Requirements

- **FR-001**: A cut-off rescore job MUST be tried once more before it counts as a failure.
- **FR-002**: A job that failed with an error MUST NOT be retried.
- **FR-003**: The retry is the row `rescore.retry` of `job_claim`. It is taken in one statement, and given back only by the holder of the rescore claim, so that two cancellations in a row can never repeat without end.

## How it breaks

- The database refuses the taking of the retry: nothing runs, the claim stays unfinished, and a later job takes it over.
- The database refuses the giving back: the error is logged, and the next cut-off job is reported instead of retried.
- A retry that stops halfway: scores are written under each company's mark, so a repeat is safe.

## Endpoints

No endpoint is added, and no action changes. No migration.

## Not in this feature

- AI runs, imports, and proposal jobs keep their own rules.
