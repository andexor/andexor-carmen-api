<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: The history of a company's stage

**Feature Branch**: `243-stage-history-a-table-written-by-database-triggers-and-the-stage-changes-endpoints`

**Created**: 2026-12-08

**Status**: Built, not yet run on the preview.

**Input**: Issue #243, the third part of `specs/101-service-scores/spec.md` (FR-020 to FR-023, User Story 3). It follows `specs/110-service-scores/spec.md`, which gave a company its lead service.

This spec says what was built and where it differs from spec 101. Where the two differ, this one governs.

## The rule

**The database keeps every change of a company's stage, whoever makes it.** A row says from which stage to which, who or what made the change, why, and the company's recommendation, Fit, Need, and lead service at that moment. Nobody changes or deletes a row.

## What changes

- **FR-001**: The table `company_stage_history` holds one row for each stage a company came to: `id`, `company_id`, `from_stage` (null in the first row, the company's creation), `to_stage`, `source` (a code of the SRT domain `STAGE_CHANGE_SOURCE`, `PERSON` or `AUTOMATIC`, held by a check of the table), `changed_by` (a user, only with `PERSON`), `reason` (at most 2000 characters), `recommendation`, `fit_score`, `need_score`, `lead_service_id`, `changed_at`.
- **FR-002**: Triggers on `company` write the rows, in the statement that changes the stage:
  - after an insert: the first row;
  - after an update of `stage`, only when the stage really changed: a row with the stage that the statement replaced;
  - the source, the person, and the reason come from three hand-off columns of `company` (`stage_change_source`, `stage_changed_by`, `stage_change_reason`), which the writer sets in the same statement and the trigger empties again. With no source the row says `AUTOMATIC` and names no person. With no reason, a move to `DISQUALIFIED` takes `disqualified_reason`;
  - a hand-off that comes with no change of stage is emptied at once by a third trigger, so it never waits for a later change.
- **FR-003**: `stages.set_stage` in the new module `src/stages.py` is the only code that changes `company.stage`: the edit of a company, the first deal, an agreement that becomes active, and the end of the last active agreement (`stages.company_stage_move`, which the scheduler uses too). Its statement sets the hand-off and changes nothing while the company already has the stage. `core.update` refuses a stage of a company, and a unit test reads the source for any other `UPDATE company SET ... stage`.
- **FR-004**: `PATCH /api/v1/companies/{id}` takes `stage_change_reason` with a `stage`. It is refused with 400 when it is no text, is longer than 2000 characters, or comes with no `stage`. The answer of the edit is read after the triggers, so the three hand-off columns are null in every answer.
- **FR-005**: Rows are append-only: one trigger refuses every update of a row, and one refuses a delete while the row's company exists. The delete of a company removes its rows through the foreign key, after the company's own row is gone.
- **FR-006**: `DELETE /api/v1/companies/{id}` writes the company's history to the Worker log before the delete: at most the newest 200 rows, 50 in a line, with the number of all of them.
- **FR-007**: `GET /api/v1/stage-changes` and `GET /api/v1/companies/{id}/stage-changes` list the rows newest first, with `total`, `limit`, `cursor`, and `next_cursor` as every paged list, and the filters `from_stage`, `to_stage`, `source`, `since` (at or after), `until` (before), and for the first also `company_id`. A row also carries `company_name`, `lead_service_name`, and `changed_by_name`, read when the list is answered. Both need `READ`. An unknown company answers 404 on the second route and an empty list on the first. A moment that is not stated outright answers 400 (`specs/068-explicit-dates/spec.md`).
- **FR-008**: The undo of a CSV import keeps a company whose history holds more than its first row (`csv_import.UNTOUCHED`).

## Where this differs from spec 101

- **The first row names no person.** A company that a person creates gets `AUTOMATIC`, as spec 101 says. The triggers would take a hand-off on an insert too; the API sets none.
- **Inserts are not routed through `set_stage`** (spec 101, FR-021, asked for it). An insert has no stage before it and nothing to hand off: the trigger writes the first row from the new row itself. So the three inserts of a company (the create route, the CSV import, `create_lead`) stay as they are, and the test of FR-003 looks for updates.
- **`from_stage`, `to_stage`, and `recommendation` of a row carry no SRT check.** They are copies of the company's own columns, which hold only codes. With a check, a stage that is retired later would stop every company from leaving it.
- **A reason for the change itself** (`stage_change_reason`) is new. Spec 101 named only `disqualified_reason`.
- **The lists are paged with `cursor`**, as every list of the API, not with `offset`.
- **The undo of an import writes no history to the log.** It deletes only a company with the row of its creation alone (FR-008), which the import's own record covers.
- **No command line and no MCP tool exists for Carmen** (`cli-and-mcp.md` is about Cloudflare), so the list has none. Both routes are in the API document.
- **No backfill** (spec 101, FR-022; the issue's `BACKFILL` source is older than that decision). A company that exists gets its first row with its next change of stage.

## The action of each endpoint

| Endpoint | Action |
| --- | --- |
| `GET /api/v1/stage-changes` | `READ` |
| `GET /api/v1/companies/{id}/stage-changes` | `READ` |
| `PATCH /api/v1/companies/{id}` (now with `stage_change_reason`) | `WRITE` |

## How this breaks (design for failure)

| Question | Answer |
| --- | --- |
| Two people change the stage at the same moment | The edit holds the stage it read (`edit_guard`) and is run again from its read when it moved. Each row takes its `from_stage` from the statement that wrote it, so the chain reads from one row to the next (tested). |
| A writer forgets the hand-off, or changes a stage by plain SQL | The row is written all the same, as `AUTOMATIC` with no person: wrong at most in the source, never a stale person's name (tested). |
| A hand-off is set and no stage changes | `set_stage` changes nothing while the company has the stage already, and a trigger empties a hand-off that came alone (tested). |
| The change stops halfway | The row and the change are one statement, and the statement is in the batch of the edit with its timeline entry: all or nothing. |
| The history row cannot be written | The stage change fails with it, and the caller gets an error with a log line that names the step. The trigger is written so that data cannot cause this: the reason is cut to its limit, a person is named only for `PERSON`, the copied codes are not checked again, and the source of a row is held by a check of the table, not by the SRT rows. A person's change still needs the code `PERSON` to be active, and a `stage_changed_by` that is no user is refused. |
| A stage is retired later | A company still leaves it and still gets its row (tested). |
| A reason is huge, empty, or no text | Refused with 400 at the boundary; an empty one is no reason. The database holds the limit too. |
| A person deletes a company | Its rows go with it, after they were written to the Worker log. A direct delete or update of a row is refused by the database (tested with and without recursive triggers). |
| The delete of a company and a stage change at the same moment | The change may be missing from the log line. Issue #264 gives this delete its guard. |
| The table `company` is made again by a later migration | Dropping it would remove every row of the history through the foreign key, and inserting the companies again would write a false first row for each. Such a migration copies the history aside and restores it, with the triggers dropped first and created again last. `CLAUDE.md` and `db/README.md` say so. |
| The migration runs before the new code is live | It only adds. The running code keeps working, and a stage it changes in between is recorded as `AUTOMATIC`. |
| The list is huge | It is paged, with a total, at most 200 rows a page; two indexes serve the order. |
| Which status does the API answer | 200; 400 for a moment or a reason that is refused; 404 for an unknown company on the company's route; never 500 for input. |
| What does the log say | `load_stage_history`, `read_stage_changes`, `list_stage_changes`, `list_company_stage_changes`, and `update_company`, each with the error and the request id. |

## Success Criteria

- **SC-001**: A test on the real schema changes a company from `DISQUALIFIED` to `LEAD` through the API and finds one row with both stages, the person, the reason, and the company's scores and lead service (spec 101, User Story 3.1).
- **SC-002**: A test finds `AUTOMATIC` with no person for the first deal, an agreement that becomes active, and the end of the last agreement (User Story 3.3).
- **SC-003**: A test changes a stage by plain SQL with and without the hand-off and finds one row each time with the right source (spec 101, SC-004).
- **SC-004**: The test of FR-003 fails for any other writer of `company.stage`, and the test of `specs/110-service-scores/spec.md` still finds that no scoring changes a stage.
- **SC-005**: The smoke test finds the three rows of its company on the preview: its creation, its first deal, and the change by hand with its reason.
