<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: The health check names the version that answers

**Feature Branch**: `213-health-version`

**Created**: 2026-12-05

**Status**: Implemented.

**Input**: Issue #213. A smoke test ran 11 seconds after a deploy and was answered by the previous version. The UI will use the version too.

## User Scenarios & Testing

### User Story 1 - The smoke test tests what was deployed (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a new version of the preview was deployed,
   **When** the previous version still answers,
   **Then** the smoke test waits.
2. **Given** `GET /api/v1/health` on a deployed Worker,
   **When** it is read,
   **Then** it holds `ok` and the `version` that answers.

## Requirements

- **FR-001**: `GET /api/v1/health` answers `ok` and `version`: the ID of the Worker version, from the version metadata binding `CF_VERSION_METADATA`, or null where there is none. It touches no dependency.
- **FR-002**: Both environments of `wrangler.jsonc` hold the binding, and a unit test fails when one does not.
- **FR-003**: `deploy-prev.sh` reads the version it deployed and starts the smoke test only after 5 health answers in a row name it. It fails when the deploy names no version, or after 60 tries.

## Endpoints

| Endpoint | Action |
|----------|--------|
| `GET /api/v1/health` | `PUBLIC` |

No data model change.

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| The version cannot be read | It is logged with the step `read_version`, and the answer is still `ok` with a null version |
| The new version never answers | The check fails and prints the wanted version and the last answer |
| An old version answers one request after 5 new ones | Possible, and much less likely than before. The check then fails and is run again |
| Wrangler words the deploy output differently | The script fails and says that no version was named |

## Success Criteria

- **SC-001**: The preview check of this pull request waits for its own version and passes.
