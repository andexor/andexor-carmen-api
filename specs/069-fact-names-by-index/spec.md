<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: List fact names through the index

**Feature Branch**: `155-fact-names-by-index`

**Created**: 2026-11-29

**Status**: Implemented, and live on the preview.

**Input**: Issue #155. The fourth audit, of 2026-11-29, found that `GET /api/v1/facts/keys` read every stored fact on each call. `andexor-carmen-main` added the index `enrichment_fact_key_idx` for it (its `specs/029-fact-key-index/spec.md`), and constitution 2.2.0 states how an index is named.

## User Scenarios and Testing

### User Story 1 - The suggestions for fact names stay quick (Priority: P3)

**Independent Test**: The unit test `test_the_fact_names_in_use_are_listed_through_the_index`, which runs the query on SQLite with the real schema.

**Acceptance Scenarios**:

1. **Given** many stored facts with a few distinct names,\
   **When** the fact names are listed,\
   **Then** one row of the index is read for each name. Measured on 150,000 facts: 0.2 ms, against 56 ms before.
2. **Given** the same facts,\
   **When** the names are listed,\
   **Then** the list holds the same names in the same order as before: the well-known names, then every other name in use, each once.

## Requirements

### Functional Requirements

- **FR-001**: `FACT_KEYS` in `src/app.py` MUST find the names in use by stepping through `enrichment_fact_key_idx` from one name to the next, and MUST NOT read every fact.
- **FR-002**: The answer of `GET /api/v1/facts/keys` MUST be unchanged.
- **FR-003**: `.specify/memory/constitution.md` MUST be the copy of version 2.2.0 from `andexor-carmen-main`.

### Endpoints

No endpoint is added or removed, and no action changes. `GET /api/v1/facts/keys` stays `READ`.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes with the test named above, which also checks the query plan.
- **SC-002**: `./preview-test.sh` passes: the list of fact names still holds the smoke test's own name.
