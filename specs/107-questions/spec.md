<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Questions about a company, raised by a change of recommendation or asked by a person

**Feature Branch**: `233-qna-table-and-endpoints-questions-raised-by-a-change-of-recommendation`

**Created**: 2026-12-07

**Status**: Built, not yet run on the preview.

**Input**: Issue #233, from `andexor-carmen-ui` spec 028 (questions). Ed, 2026-12-06: when the recommendation of a company changes between two reports, Carmen asks what happened; a person may ask any number of questions, also about the same report; two people may answer at once without a conflict; an open question is on the to-do list. Ed, 2026-12-07: a report is a scoring run whose result was applied to the company.

## What a report is

Nothing in the API was called a report. A **report** is a scoring run (`ai_run`, kind `SCORING`) that was applied to the company (`applied_at` is set). A comparison run that is never applied is no report and raises no question. Two reports are consecutive by the time they were applied. The recommendation of a report is the run's own (`ai_run.recommendation`), which is what a list of reports shows beside it.

## User Scenarios & Testing

### User Story 1 - Carmen asks when the recommendation moves (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a company whose last report said MAYBE,
   **When** a scoring run that says REACH_OUT is applied, by itself or by a person,
   **Then** one question of the kind `RECOMMENDATION_CHANGE` exists with both reports and both recommendations, written in the same transaction as the scores.
2. **Given** the same run is applied a second time, or two deliveries apply it at the same moment,
   **Then** there is still one question.
3. **Given** a report that says the same as the one before it, or the first report of a company,
   **Then** no question is made.

### User Story 2 - A person asks and people answer (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a company,
   **When** a person asks a question, with or without one of its reports,
   **Then** it is stored, whatever other questions exist.
2. **Given** two people answer one question at the same moment,
   **Then** both entries are stored, each with its author and time.
3. **Given** a person edits their own entry with the version they read,
   **Then** it is changed; with an older version the answer is 409, and another person's entry is refused with 403.

### User Story 3 - An open question is on the to-do list (Priority: P1)

**Acceptance Scenarios**:

1. **Given** open questions,
   **When** the UI reads `GET /api/v1/questions/open`,
   **Then** it gets them newest first, a page at a time, with the total and each company's name.
2. **Given** a company with an open question,
   **When** the company list is read,
   **Then** the item holds `next_question`, the oldest open one, beside `next_task`.

## Requirements

- **FR-001**: `qna` holds a question: `company_id`, `kind` (SRT `QNA_KIND`: `RECOMMENDATION_CHANGE`, `ASKED`), `ai_run_id` (the report it is about, or none), and for the automatic kind `previous_run_id`, `from_recommendation`, and `to_recommendation`. An `ASKED` question holds its words in `question` (1 to 1000 characters). An automatic question stores no words: a screen builds them from the two reports.
- **FR-002**: `qna_answer` holds one entry of one person: `qna_id`, `body` (1 to 4000 characters), `version`, `created_by`, `created_at`, `updated_at`. A question is open while it has no entry. Nothing stores "answered".
- **FR-003**: The automatic question is one statement (`runs.CHANGE_QUESTION`) in the batch of `apply_scoring`, after the write that marks the run applied. It decides in SQL: the run's recommendation differs from that of the last other report of the company that gave one. A unique index on the pair of reports, for this kind only, keeps one question for each pair. The statement ignores a duplicate.
- **FR-004**: A person's question may name a report. The insert is one statement that writes only while the company exists and the run is an applied scoring run of that company. The database holds the same rule for the company with a foreign key on `(company_id, ai_run_id)`.
- **FR-005**: Adding an entry is one insert that touches no other row. An edit names the `version` it read and is written only to that version and only by the author (`questions.EDIT`). Its timeline entry keeps the text that was replaced, as for a note. Automation never writes an entry.
- **FR-006**: No route deletes a question or an entry. They go with their company. A question asked by a person counts as work on a company, so the undo of an import keeps that company (`csv_import.UNTOUCHED`).
- **FR-007**: Asking a question and adding an entry write no timeline entry.
- **FR-008**: A question is answered in one shape everywhere (`contract.Question`): its columns, `company_name`, `report` and `previous_report` (each `id`, `created_at`, `applied_at`), and `answers`, the newest first (`specs/108-newest-first-open-first/spec.md`).
- **FR-009**: The company list answers `next_question` for each company. The sort `next_task` is unchanged: a question has no due date.
- **FR-010**: The open list leaves out the questions of an archived company.

## Endpoints

| Endpoint | Action | Answers |
|----------|--------|---------|
| `GET /api/v1/companies/{company_id}/questions` | `READ` | 200 a page of the open questions, or of all with `status=ALL`, newest first, with `total`; 404 |
| `GET /api/v1/questions/open` | `READ` | 200 a page of open questions of every company, newest first, with `total` |
| `POST /api/v1/companies/{company_id}/questions` | `WRITE` | 201 the question; 400; 404 |
| `POST /api/v1/questions/{question_id}/answers` | `WRITE` | 201 the entry; 400; 404 |
| `PATCH /api/v1/answers/{answer_id}` | `WRITE` | 200 the entry; 400; 403; 404; 409 |

Bodies: a question is `{"question": "...", "ai_run_id": "..."}` (the report is optional); an entry is `{"body": "..."}`; an edit is `{"body": "...", "version": 1}`.

## For the UI

- The words of a `RECOMMENDATION_CHANGE` question are built from `previous_report`, `report`, `from_recommendation`, and `to_recommendation`. Each report carries `created_at` (when the run was asked for) and `applied_at` (when it became the company's scores). `applied_at` moves when a person applies an old run again; `created_at` never moves.
- A report of another company, or a run that was never applied, is refused with 400, not 422: this API answers 400 for every body it refuses.
- An entry carries `created_by`, a user id, as a note does.
- "Next task" is `next_task` when it has a `due_date`, else `next_question`, else none. The API gives both and does not choose.
- 409 on an edit means the entry has moved on: read the question again. 403 means the entry is another person's.

## Data model

Migration `0057_qna`: the SRT domain `QNA_KIND`, the tables `qna` and `qna_answer` with their indexes, and the unique index `ai_run_company_id_id_uq`, which the foreign keys of `qna` need. It only adds, so the code that is running keeps working.

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| Two applies of one company at the same moment | The scores of a company are written under its score mark, so one apply is refused, reads again, and sees the other as the report before it. Each change gets its question |
| Two deliveries apply the same run | The second finds the run applied and writes nothing. If both reach the insert, the unique index keeps one question and the statement ignores the duplicate; the apply does not fail for it |
| The apply's batch fails | Nothing is written: no scores, no applied mark, no question |
| A person applies an old run again | It becomes the newest report. If its recommendation differs from the report before it, that pair gets a question; an earlier question of another pair stays |
| A report gave no recommendation | It raises no question and is passed over as "the report before" |
| Two people answer at once | Two inserts, two entries |
| A person edits an entry on two devices | The second edit names a version that is gone: 409, nothing written, no timeline entry |
| A person edits another person's entry | 403. The write holds the author too, so a changed author cannot be overwritten |
| A question names a report of another company, or a run that is not applied | 400, nothing stored. The foreign key refuses another company's run also for a write that is not the API's |
| A question or an entry is empty or too long | 400, nothing stored. The database holds the same limits |
| The company is deleted while a question is asked | The insert finds no company and writes nothing: 404 |
| The question is stored and reading it back fails | The step `load_question` is logged and the standard error shape is answered. The question is in the next read of the list |
| Many open questions | The lists are paged with their totals, newest first |
| An entry holds markup or a prompt for a model | It is stored as typed and answered as JSON text. No model reads it |
| The database is down | The step is logged and the standard error shape is answered. Nothing is half stored: every write is one statement or one batch |

## Open points for Ed

- An undated open task is still `next_task`. UI spec 028 shows a question before it; the UI can do that from the two fields.
- The service token of the preview has no user, so the entries of a smoke test have no author, and that token can edit them. A person's entries are theirs alone.

## Success Criteria

- **SC-001**: A handler test on the real schema applies two runs with different recommendations and finds one question, also when the same question arrives between the apply's read and its write.
- **SC-002**: A handler test adds an entry while another person's entry arrives, and finds both.
- **SC-003**: On the preview, a question is asked, found in the open list and as the company's `next_question`, answered twice, found only with `status=ALL` after that, and one entry is edited once and refused the second time.
