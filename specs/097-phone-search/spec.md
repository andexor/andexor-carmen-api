<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: A company search finds a phone number

**Feature Branch**: `221-phone-search`

**Created**: 2026-12-05

**Status**: Implemented.

**Input**: Issue #221. Ed: the Companies search must also find a company by phone number.

This changes `specs/092-matched-contacts/spec.md`: a contact also matches by phone.

## User Scenarios & Testing

### User Story 1 - Find a company by a phone number (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a company with the phone `(555) 201-7788`,
   **When** `GET /api/v1/companies?q=555.201.7788` or `?q=+1 (555) 201-7788` is read,
   **Then** the company is listed.
2. **Given** a contact with a matching phone,
   **When** the same is read,
   **Then** its company is listed and `matched_contacts` holds the contact.

## Requirements

- **FR-001**: A search text of digits, spaces, and `( ) + . / -` only, with at least 3 digits, MUST also match the phone of the company and of its contacts. Digits are compared with digits: those marks and the non-breaking space are ignored in the stored phone.
- **FR-002**: A text of 11 digits that starts with 1 is searched without that 1.
- **FR-003**: Any other text matches no phone. Name, domain, and contact name and email match as before.
- **FR-004**: Each item of `matched_contacts` also holds the contact's `phone`.

## Endpoints

| Endpoint | Action |
|----------|--------|
| `GET /api/v1/companies` | `READ` |

No data model change. The search reads every company, as before.

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| A search with marks and no digits, or fewer than 3 digits | No phone matches. An empty set of digits never matches everything |
| A very long or hostile text | It is bound, never part of the statement |
| A phone stored with other marks or letters | The part written as digits and the marks of FR-001 is still found |
| A read that fails | The failure is logged with the step `list_companies` and answered with the standard error shape |
| Two requests at once, or a write during the read | A read only |

## Success Criteria

- **SC-001**: On the preview, a contact's phone typed in another form finds the company, and the answer matches the OpenAPI document.
