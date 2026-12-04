<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: The API docs page loads only files it can check

**Feature Branch**: `187-docs-integrity`

**Created**: 2026-12-03

**Status**: Implemented.

**Input**: Issue #187, from a security review. This spec changes `specs/031-openapi/spec.md`.

## Requirements

- **FR-001**: `/api/docs` loads the Swagger UI's script and style sheet at one exact version, each with a `sha384` checksum and `crossorigin="anonymous"`, so a browser runs neither when it differs.
- **FR-002**: A unit test fails for a file from another site that has no exact version or no checksum.

## Endpoints

No endpoint is added, and `/api/docs` keeps the action `READ`.
