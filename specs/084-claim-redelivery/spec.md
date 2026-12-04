<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: The repeat of a cancelled delivery frees its claim

**Feature Branch**: `195-rescore-claim-redelivery`

**Created**: 2026-12-04

**Status**: Implemented.

**Input**: Issue #195. The platform cancelled a queue delivery of the rescoring just after it claimed the work. Its repeat did not know the claim as its own, so every rescoring was blocked until the claim ran out.

## Requirements

- **FR-001**: The holder of a rescore claim is the queue message. A repeated delivery of that message takes over its own unfinished claim at once.
- **FR-002**: The takeover is a cut-off job, which is a failure and is not retried (`specs/054-rescore-no-retry/spec.md`).
- **FR-003**: A request that a person made while the dead claim was held stays marked through the takeover, and gets an attempt of its own.

## Endpoints

No endpoint is added, and no action changes.
