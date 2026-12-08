<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: A question names its services, and can be kept out of the score

**Feature Branch**: `244-rubric-questions-linked-to-services-link-table-scored-flag-and-the-rebuild-of-rubric_criterion`

**Created**: 2026-12-08

**Status**: Built, not yet run on the preview.

**Input**: Issue #244, the first part of `specs/101-service-scores/spec.md` (FR-001 to FR-006). Ed, 2026-12-08: this issue stays at the links, the `scored` flag, and the rebuild of the table; Fit and a recommendation for each service, and the lead service (FR-007 to FR-019), are an issue of their own, and the test of User Story 1.1 goes there.

This spec says what was built and where it differs from spec 101. Where the two differ, this one governs.

## What changes

- **FR-001**: The table `rubric_criterion_service (criterion_id, service_id)` holds the services a question is about. `rubric_criterion.service_id` is gone.
- **FR-002**: A `NEED` question has at least one service. A `FIT` question has any number; one with none is general. The database holds the rule for every writer: the trigger `rubric_criterion_service_last_del` refuses to delete the last service of a `NEED` question, `rubric_criterion_need_upd` refuses to change a question to `NEED` while it has none, and `rubric_criterion_service_upd` refuses to change a link (a link is added or removed). The link has no cascade, so a question with services cannot be deleted, and one that a writer replaces (`INSERT OR REPLACE`) keeps its services; a question is retired with `active` 0.
- **FR-003**: A question counts fully, with the same weight and the same answer, in the Need of every service it is about.
- **FR-004**: `rubric_criterion.scored` (0 or 1, default 1). A question with 0 is asked, answered, stored, and shown, and is in no score, no confidence, no quick reason, and no service proposal.
- **FR-005**: `POST /api/v1/rubric` and `PATCH /api/v1/rubric/{id}` take `service_ids` (at most 20) and `scored`. Every answer that holds a question holds `service_ids`, a list: `GET /rubric`, `GET /companies/{id}/answers`, a run's answers, and the comparison of runs. `service_id` is in none of them any more.
- **FR-006**: A change of `service_ids` or of `scored` asks for the rescoring of every company, as a change of weight does. It is arithmetic only.
- **FR-007**: A question is in use while it is active and is general or about at least one active service. A question that is only about retired services is not asked and is in no score, no confidence, and no quick reason (Ed, 2026-12-08); one function, `scoring.in_use`, says so for a scoring run and for the score alike. A `NEED` question with no service (one that a writer other than the API made) is in no score, is not asked, and is logged by id each time the rubric is read for scoring.
- **FR-008**: No service is named in `src/`. A unit test reads the seeded ids and names from the schema and fails for one in the source.

## Until each service has its own Fit

Fit is still one number for the company, over every scored `FIT` question in use, with or without services. A `FIT` question can be given services now; they take effect with per-service Fit. No seeded `FIT` question has one.

## Where this differs from spec 101

- **The order of the rebuild.** Spec 101 says: new table, copy, drop, rename. That fails at the commit, on SQLite 3.53 and on D1 alike, also with `PRAGMA defer_foreign_keys = ON`: dropping the table counts every answer that points at it as a fault, and a rename settles none. What works: copy the rows aside, drop the table, create it again under its own name, insert the rows. Each inserted row settles the answers that point at it. Proven on a D1 database in the `us` jurisdiction, made from migrations 1 to 57 with an answer and a cleared question, and deleted afterward: the rename order was refused and left the table as it was; migration 0058 applied, with 22 questions, 16 links, the answer kept, no foreign key fault, and the foreign keys still enforced.
- **Status codes.** Spec 101 names 422 with `need_requires_service` and `service_unknown`. This API answers 400 `BAD_REQUEST` for every body it refuses, with a request id; the reason is in the Worker log, where both words are written.
- **No allow-list file** for service names in prose: the source holds none today. It is added when a prompt needs one.

## Endpoints

| Endpoint | Action | Answers |
|----------|--------|---------|
| `GET /api/v1/rubric` | `READ` | 200 the questions, each with `service_ids` and `scored` |
| `POST /api/v1/rubric` | `MANAGE` | 201 the question; 400 |
| `PATCH /api/v1/rubric/{criterion_id}` | `MANAGE` | 200 the question; 400; 404 |

Body: any of the fields of a question, `scored` (true or false), and `service_ids` (a list of service ids, which replaces the ones the question had). A new question with `service_ids` and no `section` is a `NEED` question.

## For the UI

- `service_id` of a question is gone everywhere; read `service_ids`. An empty list on a `FIT` question means general.
- To move a question out of the score, send `{"scored": false}`. The scores follow in the background.
- 400 on a question's services means: a `NEED` question with none, an unknown service, or more than 20.

## Data model

Migration `0058_rubric_criterion_service`: `rubric_criterion` is made again without `service_id` and with `scored`; `rubric_criterion_service` with its index and the three triggers; one link for each `NEED` question from its old `service_id`. The index `rubric_criterion_section_service_id_sort_order_idx` becomes `rubric_criterion_section_sort_order_idx`.

**This migration removes a column that the running code reads.** The rule is "add before you remove"; spec 101 (FR-001) chose to drop the column in the same migration, so that two ways to say one thing cannot drift apart. The cost: between the migration of production and the deploy of the new code, about a minute, the old code's rubric and scoring reads fail, and they keep failing if that deploy fails, until it is repeated. Production holds no company, so nothing is scored there in that time.

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| The migration stops halfway | It is one batch: nothing of it stays, and the old table is as it was (proven with the refused rename order) |
| Answers point at the table while it is dropped | The foreign keys are checked at the commit, after the rows are back under the same ids. A row that did not come back would fail the commit |
| Two edits of one question's services at the same moment | Each is "add these, remove the others" in one batch; the later one wins whole. Neither rests on what it read |
| The last service is taken from a `NEED` question, by any writer | Refused by the database. The API answers 400 and writes nothing |
| A question becomes `NEED` while another request removes its last service | The check on the read passed; the trigger refuses the write in its own batch: 400, nothing written (tested with a change between the read and the write) |
| One call changes the section and the services | The batch adds the new services, then changes the question, then removes the others, so `NEED` to `FIT` with none and `FIT` to `NEED` with some both work |
| A service that does not exist is named | The foreign key fails the batch: 400, no question and no link stored |
| A list of 21 services, or a value that is no list | 400 before any write |
| The question is deleted while it is edited | No route deletes a question, and one with services or answers cannot be deleted. Were it gone: the added link finds no question, 400; with no services in the edit, 404 |
| A `NEED` question is made with no service by a writer that is not the API | It is in no score and is not asked; the Worker log names it at each scoring read |
| A service is retired | Its questions are in use only while they are about another active service; otherwise they are not asked and their answers count nowhere. Its links and the answers stay, and count again when the service is active again |
| A service is deleted | Refused while a question is about it, as before |
| The rescoring cannot be queued | The request is stored in the same batch as the change; the scheduler queues it |
| The database is down | The step is logged and the standard error shape is answered. Every write here is one batch |

## Success Criteria

- **SC-001**: `tools/check_schemas.py` holds the rules of FR-002 on the built schema, and that every seeded `NEED` question has a service.
- **SC-002**: Handler tests on the real schema create and edit questions with services, are refused as the table says, and find nothing written after a refusal.
- **SC-003**: On the preview, the check of the pull request applies the migration, the smoke test reads `service_ids` and `scored`, and two refused edits leave the services of a question as they were.
