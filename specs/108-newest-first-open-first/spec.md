<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: A list by date is newest first, and tasks and questions show the open ones first

**Feature Branch**: `233-qna-table-and-endpoints-questions-raised-by-a-change-of-recommendation`

**Created**: 2026-12-07

**Status**: Built, not yet run on the preview.

**Input**: Ed, 2026-12-07, on issue #233: every list must be expected to keep growing, so a list by date is shown newest first by default, although the oldest first reads more easily. Tasks and questions show only the open ones by default, with "Show All" in the UI, which then reads "Show Open Tasks" or "Show Open Questions".

## Requirements

- **FR-001**: Every list that is ordered by a date that has passed (created, changed, happened, uploaded, checked, finished) is newest first. That already held for the timeline, notes, runs, findings, imports, deals, documents, notifications, uptime checks, and facts. It is new for: the questions of a company and the open questions (`specs/107-questions/spec.md`), the answers of a question, the renewals of an agreement in `GET /api/v1/agreements/{id}`, Today's `deals_without_task` and `runs_in_progress`, and the unsent messages named in the digest email.
- **FR-002**: A list of what is to come stays soonest first: tasks by due date, agreements by end date. A job that takes the oldest work first is no list.
- **FR-003**: `GET /api/v1/tasks` answers the open tasks by default. `status=ALL` answers every task, and a code of `TASK_STATUS` answers the tasks with that status, as before.
- **FR-004**: `GET /api/v1/companies/{company_id}/questions` answers the open questions by default, and every question with `status=ALL`.
- **FR-005**: A company's `next_question` stays the oldest open question: it is one question to act on, not a list.

## Endpoints

No new endpoint. Changed: `GET /api/v1/tasks` (`READ`), `GET /api/v1/companies/{company_id}/questions` (`READ`), `GET /api/v1/questions/open` (`READ`), `GET /api/v1/agreements/{agreement_id}` (`READ`), `GET /api/v1/today` (`READ`).

## For the UI

- A call of `GET /api/v1/tasks` with no `status` now answers only open tasks. "Show All" sends `status=ALL`.
- The same for a company's questions. The `total` of the default list is the number of open ones.

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| A new list is written oldest first | A unit test fails for an ascending order by a passed date that is not a job's own pick with its `LIMIT` |
| A caller sends a status that is no code | No task has it: an empty list with total 0 |
| A row is added while a person pages through a list | It is first, so a row of the page before can show again on the next page; nothing is skipped. This is the known limit of the row offset (`core.page`) |

## Success Criteria

- **SC-001**: A handler test finds only the open tasks and questions by default and all of them with `status=ALL`, the newest question and the newest answer first.
