<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Forms show all fields

**Feature Branch**: `199-show-all-fields`

**Created**: 2026-12-04

**Status**: Accepted. The UI features of `andexor-carmen-ui` build it.

**Input**: Issue #199. "This is the UI for a CRM, so we really need to show all or almost all fields." This spec changes the bullet "Few required fields" of Master 11. Where they differ, this spec governs.

## User Scenarios & Testing

### User Story 1 - See and fill any field (Priority: P1)

**Acceptance Scenarios**:

1. **Given** any form or record screen,
   **When** a person opens it,
   **Then** every field a person can set is there, with nothing collapsed.
2. **Given** a quick add with only a company name or website,
   **When** the person saves,
   **Then** the lead is saved in one tap, with every other field left empty.

## Requirements

- **FR-001**: A form and a record screen show every field a person can set, grouped under headings, with nothing collapsed. An agreement shows the fields that fit its engagement model.
- **FR-002**: Only the fields of Master 7, as refined by later specs, are required. They come first and are marked (constitution II, unchanged).
- **FR-003**: Fields the system fills are shown where useful and are never inputs.
- **FR-004**: A lead can still be added in one field and one tap (Master 11, "Fast capture").
- **FR-005**: An edit sends only the fields the person changed, never the whole form (`specs/063-audit3-edits/spec.md`).

## Endpoints

No endpoint is added or changed. No data model change.
