<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Schemathesis in the unit tests

**Feature Branch**: `181-schemathesis`

**Created**: 2026-12-03

**Status**: Implemented.

**Input**: Issue #181. A reviewer that finds faults in another way than reading the code: requests generated from the API document.

## Requirements

- **FR-001**: `./test-unit.sh` sends generated requests, well formed and not, to every operation of the API document except the `DELETE` operations (`tests/test_fuzz.py`).
- **FR-002**: The test fails for a server error, and for an answer whose status, content type, or body the API document does not describe.
- **FR-003**: It runs the application on a throwaway database with the schema and its triggers, holding one record of each kind. The queue, the bucket, the website check, and the runtime's JavaScript are stand-ins: nothing leaves the process, no model is paid, and no email is sent. The preview and production are never called.
- **FR-004**: The same requests are made on every run, so a failure can be repeated.
- **FR-005**: At least 55 operations are answered with success at least once, so that the test does not only collect refusals.
- **FR-006**: `POST /api/v1/machine/facts` is described with 404, which the first run found missing.

## Endpoints

No endpoint is added, and no action changes.
