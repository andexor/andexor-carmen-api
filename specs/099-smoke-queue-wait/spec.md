<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: The smoke test outlasts a late queue delivery

**Feature Branch**: `225-smoke-queue-wait`

**Created**: 2026-12-05

**Status**: Implemented.

**Input**: Issue #225. A main run failed because Cloudflare Queues delivered a rescore message 158 seconds after it was written, and the smoke test had given up after about 130. Nothing was canceled, and the job then succeeded.

## Requirements

- **FR-001**: Every wait of the smoke test for queued work MUST use the one limit `QUEUE_CHECKS` of `deploy-prev.sh`, with at least 600 seconds of waiting (Ed, 2026-12-05).
- **FR-002**: A unit test MUST fail for a counted wait that does not use it, and for a shorter limit.

## Endpoints

No endpoint is added, and no action changes.
