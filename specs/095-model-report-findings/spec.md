<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Model report, finding by finding

**Feature Branch**: `216-model-report-findings`

**Created**: 2026-12-05

**Status**: Implemented.

**Input**: Issue #216. The second form of the anonymous model report (specs/094-model-report-counts/spec.md). Ed, 2026-12-05: one with counts only and one with more detail, to review both and see which is more effective, for every role that reads.

## User Scenarios & Testing

### User Story 1 - Read why a model found what it did (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a scoring run whose explanation names the company, its city, and a contact,
   **When** `GET /api/v1/reports/models/findings` is read,
   **Then** the explanation holds `[removed]` in their places, and the item names no company and no run.

## Requirements

- **FR-001**: `GET /api/v1/reports/models/findings` answers a page (`items`, `next_cursor`) with one item for each finding, newest run first, with `limit` (1 to 100, default 50), `cursor`, and the filters of specs/094-model-report-counts/spec.md FR-004.
- **FR-002**: An item holds the fields of the counts report (model, question, `finding`, `counted`, `answer`), and `question_asked`, `probability`, `evidence`, `evidence_needed`, `explanation`, `run_date` (the day only), and `run_rating`. It holds no company, run, or person, and no dossier, note of a person, or `research_value`.
- **FR-003**: In `explanation` and `question_asked`, code replaces with `[removed]`: web and email addresses, domains, and telephone numbers; the company's name (also without LLC, Inc., and the like), website, domain, email, phone, street, city, and postal code; its contacts' names, emails, and phones; and the values of its facts and of its runs' facts, except codes, numbers, and the website platform (`cms`).
- **FR-004**: When the words to remove cannot be read, the request fails. No text is ever given unchecked.
- **FR-005**: The answer of a number question is null.
- **FR-006**: Every role that may read (`READER`, `MEMBER`, `ADMIN`) may read the report.

## The limit of FR-003

Free text can describe a company in words that no list holds: a nickname, a landmark, an unusual line of business, a person who is not a contact. The removal lowers the chance that a company is recognized; it does not remove it, so note 4 of specs/072-add-ai-models/spec.md is fully met only by the counts report. Every role that reads this report can already read each company and its runs, so it shows them nothing new. It matters when the text leaves Carmen.

## Endpoints

| Endpoint | Action |
|----------|--------|
| `GET /api/v1/reports/models/findings` | `READ` |

No migration.

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| A read that fails | Logged with the step `model_findings` or `redact_findings` and answered with the standard error shape |
| A company's name is a common word | The word is removed wherever it stands in that company's explanations |
| A company is renamed after a run | The old name is not on the list unless a fact or contact holds it |
| A run finishes while pages are read | A row can be repeated on the next page, as in every list |

## Success Criteria

- **SC-001**: On the preview, the report holds the smoke test's findings with no company or run, and the answer matches the OpenAPI document.
