<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Third audit, addresses, dates, and settings (fixes 1, 10, 11, 18, 19)

**Feature Branch**: `140-audit3-addresses-dates`

**Created**: 2026-11-29

**Status**: Implemented, and live on the preview.

**Input**: Issue #140. The third audit, of 2026-11-29, listed 20 findings. Ed asked for all to be fixed but 12, 16, and 17. This spec holds the five in the helper modules. It changes `specs/011-ai-adapter-workers-ai/spec.md` (FR-005), `specs/049-audit-fixes-22-26/spec.md`, `specs/057-audit2-remaining/spec.md`, and `specs/016-settings/spec.md`. Where this spec and an earlier document differ, this spec governs.

## User Scenarios and Testing

### User Story 1 - Only the host that was checked is fetched (Priority: P1)

**Independent Test**: The unit tests `test_only_a_public_web_address_is_fetched` and `test_a_link_whose_host_a_fetch_would_read_differently_is_skipped`.

**Acceptance Scenarios**:

1. **Given** a website `http://169.254.169.254\@acme.com/`,\
   **When** the page reader or the uptime checker asks for its address,\
   **Then** there is none, and nothing is fetched: a fetch ends the host at the backslash, so it would go to the address before it.
2. **Given** a page with a link `https://evil.example\@acme.com/contact`, or one with a user name before the host,\
   **When** the links of the same site are picked,\
   **Then** that link is left out.

### User Story 2 - A stated time is stored as stated (Priority: P2)

**Independent Test**: The unit test `test_odd_input_is_refused_not_an_error`.

**Acceptance Scenarios**:

1. **Given** "12/01/2026 3:00pm", "2026-12-01 3pm", "2026-12-01 3:00 PM", or "Dec 1, 2026 3:00pm",\
   **When** it is stored while the organization's zone is America/New_York,\
   **Then** it is 2026-12-01T15:00:00Z: a full date with a clock time is no phrase, and ignores the zone.

### User Story 3 - A website has one reading (Priority: P2)

**Independent Test**: The same unit test.

**Acceptance Scenarios**:

1. **Given** the website `acme.com/a//b`,\
   **When** its domain is derived,\
   **Then** it is acme.com, the host that is fetched.
2. **Given** `https:/acme.com`, which is no address, or a single word,\
   **When** its domain is derived,\
   **Then** there is none.

### User Story 4 - A mistyped number is refused (Priority: P3)

**Independent Test**: The same unit test.

**Acceptance Scenarios**:

1. **Given** a whole-number setting with more than nine digits,\
   **When** it is sent,\
   **Then** the answer is 400.
2. **Given** `uptime.sites_per_run` above 100, or `ai.research.max_searches` outside 1 to 20,\
   **When** it is sent,\
   **Then** the answer is 400.

## Requirements

### Functional Requirements

- **FR-001**: `pages.site_url` MUST give no address, and `pages.pick_links` MUST leave out a link, when the address holds a backslash or a user name (`pages._plain`).
- **FR-002**: `records.TIME_FORMATS` MUST hold an hour and minutes directly followed by AM or PM, and `records.DATE_FORMATS` the ISO date, so that such a text is a fixed moment and not a phrase.
- **FR-003**: `records.derive_domain` MUST read a scheme only before `://`, as `pages.site_url` does, and MUST give no domain for a host with no dot.
- **FR-004**: `records._whole` MUST refuse more than nine digits. `uptime.sites_per_run` is from 1 to 100. `ai.research.max_searches` is from 1 to 20; the setting itself is added by a migration in `andexor-carmen-main`.

### Endpoints

No endpoint is added or removed, and no action changes.

### Not in this feature

- Findings 12 (the pipeline's token), 16 (uptime checks of an old website), and 17 (the rescore job's settings set by hand): skipped by Ed's decision.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes with the tests named above.
- **SC-002**: `./preview-test.sh` passes in the pipeline.
