<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Code that nothing uses is removed

**Feature Branch**: `110-remove-dead-code`

**Created**: 2026-11-28

**Status**: Implemented.

**Input**: Issue #110. Finding 20 of the audit of 2026-11-27, the last of the twenty. Ed chose the fix on 2026-11-28: remove all three. This spec changes `specs/000-repo-setup/spec.md` (FR-002) and `specs/011-ai-adapter-workers-ai/spec.md`. Where this spec and an earlier document differ, this spec governs.

## Why

Three pieces of code did nothing here, and each misled the next reader. `plantuml.sh` and `install-plantuml.sh` draw the diagrams in `doc/uml`, and this repo has no such folder: `setup.md` told a new developer to run a script that fails. Every adapter's `research` method took a parameter `pages` that no caller passed and no method read, which suggested a way for page text to reach a model that does not exist.

## User Scenarios and Testing

### User Story 1 - The setup notes hold no step that fails (Priority: P3)

**Independent Test**: A search of the repo for `plantuml` finds only the earlier spec that this one changes.

**Acceptance Scenarios**:

1. **Given** a new developer who follows `setup.md`,\
   **When** they reach its end,\
   **Then** no step asks for PlantUML or Java.
2. **Given** a diagram of the data model is wanted,\
   **When** it is drawn,\
   **Then** it is drawn in `andexor-carmen-main`, which holds the diagrams and both scripts.

### User Story 2 - An adapter shows only what it uses (Priority: P3)

**Independent Test**: `./unit-test.sh` passes with strict type checking, so no caller passed the parameter.

**Acceptance Scenarios**:

1. **Given** an adapter in `src/ai.py`,\
   **When** its `research` method is read,\
   **Then** it takes the environment, the model, and the company, and nothing else.
2. **Given** a model that cannot search,\
   **When** it researches a company,\
   **Then** its adapter reads the company's website through `src/pages.py`, as before.

## Requirements

### Functional Requirements

- **FR-001**: `plantuml.sh` and `install-plantuml.sh` are removed from this repo, with the "PlantUML" section of `setup.md`. They are no longer among the files that this repo copies from `andexor-carmen-main`.
- **FR-002**: `.gitignore` still ignores the folder `.tools/`, with a comment that no longer names PlantUML, so that a download that a developer already has is never committed.
- **FR-003**: The parameter `pages` is removed from the `research` method of all five adapters in `src/ai.py`.
- **FR-004**: No behavior changes. No endpoint, action, table, or setting changes.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes, with no type errors.
- **SC-002**: `./preview-test.sh` passes as before.
