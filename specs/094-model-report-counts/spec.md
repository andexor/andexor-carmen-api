<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Model report, counts only

**Feature Branch**: `215-model-report-counts`

**Created**: 2026-12-05

**Status**: Implemented.

**Input**: Issue #215. The anonymous model report of UI backlog item 014 (specs/072-add-ai-models/spec.md, note 4). Ed asked for two forms, to compare them: this one holds counts only; the other, with more detail, is specs/095-model-report-findings/spec.md.

## User Scenarios & Testing

### User Story 1 - See what each model makes of each question (Priority: P1)

**Acceptance Scenarios**:

1. **Given** scoring runs of two companies in which a model answered a question YES on strong evidence,
   **When** `GET /api/v1/reports/models` is read,
   **Then** one item gives that model, question, and answer, with `findings` 2 and `companies` 2.
2. **Given** a question that code answered from a fact,
   **When** the report is read,
   **Then** that answer is not in it.

## Requirements

- **FR-001**: `GET /api/v1/reports/models` answers `items`: one for each model, question, `finding`, `counted`, and `answer`, over all scoring runs, with `findings` and `companies`.
- **FR-002**: `finding` is `STRONG`, `WEAK`, `NOT_SURE`, or `NOT_RATED`. `WEAK` holds the answers on weak evidence (`counted` true) and the questions left out for weak evidence (`counted` false, `answer` the one the model leaned to). `NOT_SURE` is a question left out because the model was not sure. `NOT_RATED` is an answer of a model that rates no evidence, so that every model is in the report. An answer from a fact is no model's finding and is left out, as are older runs that have no basis or reason.
- **FR-003**: The report holds no company, run, person, date of a run, or free text of a run. The answer of a number question is null, because a number can point to one company. The question is the rubric's current wording.
- **FR-004**: The filters are `ai_model_id`, `criterion_id`, `finding`, `since`, and `until`. The two days are `YYYY-MM-DD` in UTC and include the day named. A value that is not understood is 400.
- **FR-005**: Every role that may read (`READER`, `MEMBER`, `ADMIN`) may read the report.

## Endpoints

| Endpoint | Action |
|----------|--------|
| `GET /api/v1/reports/models` | `READ` |

No migration.

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| A read that fails | Logged with the step `model_report` and answered with the standard error shape |
| A wrong day or finding | 400 |
| A run finishes during the read | A read only. One statement sees one state of the database |
| A rubric question names a company | Its wording is shown. The rubric is written by an administrator, about every company |
| `companies` is 1 | The answer is about one company, which the report does not name |
| Many runs | The items are bounded by models, questions, and answers, not by runs. The statement reads every finding; add a stored summary when it is slow |

## Success Criteria

- **SC-001**: On the preview, the report holds the findings of the smoke test's scoring run, and the answer matches the OpenAPI document.
