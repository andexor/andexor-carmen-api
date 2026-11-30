<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Fix the findings of the quality audit of 2026-11-30

**Feature Branch**: `163-audit-quality-fixes`

**Created**: 2026-11-30

**Status**: Implemented.

**Input**: Issue #163. A quality audit of the whole repo found 16 problems, and Ed asked for all of them to be fixed. Where this spec and an earlier spec differ, this spec governs.

## User Scenarios and Testing

### User Story 1 - Nothing reaches production untested (Priority: P1)

1. **Given** a deploy by hand, **When** `./deploy-prod.sh` runs, **Then** it runs `./deploy-prev.sh` first, and stops before the production database when that fails.
2. **Given** two pushes to `main` close together, **When** both pipelines reach the production job, **Then** the jobs run one at a time, and a job whose commit is no longer the head of `main` fails and deploys nothing.

### User Story 2 - A write holds what it decided from (Priority: P1)

1. **Given** a draft agreement, **When** one edit makes it active while another clears its renewal policy, **Then** the second write finds the change, reads again, and refuses or applies its edit to what is stored. No active agreement is left without a policy and a basis.
2. **Given** a rubric question, **When** one edit changes its answer type while another changes its configuration, **Then** no question is left with a configuration that does not suit its type.
3. **Given** an agreement that renews on approval, **When** its policy or term changes between the read and the write of an approval or of the scheduler's ending, **Then** nothing is renewed or ended from the old values.
4. **Given** an uptime check in progress, **When** a person starts a new measurement, or another scheduler run checks the same site, **Then** a company gets at most one scheduled check in `uptime.hours_between_checks`, and the fact `uptime_percent` is computed from the checks that are stored.
5. **Given** two calls that send the same lead, with one source and one `source_ref` and no website, at the same moment, **When** both are stored, **Then** there is one company, and the same contact is on it once.
6. **Given** one import message delivered twice at the same moment, **When** both are handled, **Then** the rows are stored once.

### User Story 3 - A person can trust what they see (Priority: P1)

1. **Given** an imported company that only the uptime checker has touched, **When** the import is undone, **Then** the company is deleted.
2. **Given** two proposed facts with one key, **When** one is accepted and one rejected, **Then** the timeline has a sentence for each, with its value.
3. **Given** an email that failed, **When** the next digest is made, **Then** it names the email. It is still not sent again (`specs/037-record-email-first/spec.md`).
4. **Given** an import that no queue delivery finishes, **When** it is older than `import.stuck_minutes`, **Then** the scheduler ends it as `FAILED`, and it can be undone.
5. **Given** a search of more than 48 bytes, **When** companies are listed, **Then** the answer is 200.

### User Story 4 - A request from another site changes nothing (Priority: P1)

1. **Given** a signed-in person's browser on another site, **When** that site sends a request that is not `GET`, `HEAD`, or `OPTIONS`, **Then** it is refused with 403 before the caller is identified.
2. **Given** the same request from Carmen's own host, from an origin in `ALLOWED_ORIGINS`, or with no `Origin` header (a script or a service), **Then** it is handled as before.

## Requirements

### Functional Requirements

Deploys:

- **FR-001**: `deploy-prod.sh` MUST run `./deploy-prev.sh` before it touches production. A unit test reads the script.
- **FR-002**: The production job of `.github/workflows/ci.yml` MUST have its own concurrency group with `cancel-in-progress: false`, and MUST fail before the migration when its commit is not the head of `main`, or when that cannot be looked up. A unit test reads the workflow.

Writes that rest on a read:

- **FR-003**: `records.RENEWAL_COLUMNS` names every field `renewal_problem` reads. An edit of an agreement that changes one of them MUST hold all of them with `edit_guard` in its batch. A unit test records what `renewal_problem` reads and compares.
- **FR-004**: An approval of a renewal MUST also require, in its writes, the policy `APPROVAL` and the term that was read. The scheduler's ending of an agreement MUST also require the policy and the end date that were read. A renewal alert, with its task, MUST be recorded only while the agreement is active with the end date and the policy that were read.
- **FR-005**: An edit of a rubric question that changes `answer_type` or `config_json` MUST hold both with `edit_guard`, and carries `@reread`.
- **FR-006**: A scheduled uptime check MUST be stored only when, in the same statement, the company still exists, is an unarchived lead or prospect, still has the website that was checked, has fewer than `uptime.window_days` checks, and has none in the last `uptime.hours_between_checks`. A company that fails this is left out and the other checks are stored.
- **FR-007**: The fact `uptime_percent` MUST be computed in SQL from the stored checks, in the batch that stores the check, written only when that check was stored and the value differs from the latest fact. The value has the form it had (`100`, `92.9`), and `pages.percent_up` rounds as the database does.
- **FR-008**: A new measurement by a person (`POST /companies/{id}/uptime`) MUST be written only while the company's website, stage, and archive mark, and the number and the newest of its checks, are as they were read. It carries `@reread`; a reread checks the site again.
- **FR-009**: Migration `0034` adds the unique index `company_source_source_ref_nodomain_uq` on `company(source, source_ref)` for rows with a `source_ref`, no `domain`, and no `archived_at`. `create_lead` already reads again after a 409. A manual create, edit, or unarchive that would break the rule is answered 409.
- **FR-010**: `create_lead` MUST add a contact to an existing company only while, in its batch, no contact with the same email (or, with no email, the same name) is on it. When one has appeared, the batch fails and it reads again once. A lead with neither a website nor a `source_ref` has nothing to be matched on, and stays as it was.
- **FR-011**: Migration `0034` adds `import_batch.started_at` and `import_batch.finished_at`, and the setting `import.stuck_minutes` (60; at least 20, which is above the longest a queue consumer may work). A delivery of an import MUST claim it with one `UPDATE ... WHERE started_at IS NULL`, and does nothing when it gets no claim. `finished_at` is set after the result object is stored. This replaces the rule of `specs/013-csv-import/spec.md` that a second delivery ends the import at once: the scheduler ends it.
- **FR-012**: The scheduler's step `stop_stuck_imports` takes, at most 25 in a run, every import with no `finished_at` that started (or, never started, was created) more than `import.stuck_minutes` ago. When a result object exists it only sets `finished_at`. Otherwise it first sets `started_at` to now in one write that holds only while `finished_at` is empty and `started_at` is still the value that was read, so that a late delivery cannot claim it and a claim made since the read wins. When that write takes no row, nothing more is done. Then it stores a `FAILED` result, then sets `finished_at`. One import that fails does not stop the others. The run's answer counts the imports ended in `imports_stopped`.

What a person sees:

- **FR-013**: The condition `UNTOUCHED` MUST NOT count facts of the sources `CSV` and `UPTIME_CHECK`. Only Carmen's own importer and checker write those two sources: a lead or facts from another service that name one of them are stored with the source `API`.
- **FR-014**: The record of a decision on proposed facts MUST be kept by the fact's id, and each sentence names the key and the value.
- **FR-015**: The digest's list of unsent messages MUST hold `FAILED` messages as well as `QUEUED` ones. Its window starts from the latest digest that was delivered (`SENT` or `STUBBED`), so a digest that failed or was cut off loses nothing.

Requests:

- **FR-016**: A request that is not `GET`, `HEAD`, or `OPTIONS`, and that has an `Origin` header, MUST be refused with 403 unless the origin is `https://` or the request's own scheme followed by the request's own host, or is in `ALLOWED_ORIGINS`. It is logged. A unit test holds that every `GET` route needs `READ` or is public.
- **FR-017**: The search `q` of `GET /companies` MUST use `instr(lower(column), lower(?))`, with the text as typed (the database lowercases both sides the same way), not `LIKE`, whose pattern D1 limits to 50 bytes. `%` and `_` are then ordinary characters. A unit test refuses `LIKE ?` in `src/`.
- **FR-018**: A request that starts runs with, or compares, more than 20 ids MUST be answered 400.

Code:

- **FR-019**: A scoring rescore MUST write each company's point updates in the same batch as that company's scores.
- **FR-020**: Every whole-number setting MUST be read with `records.whole_setting`. A unit test refuses `isdigit` and `int(settings` elsewhere in the code that reads settings.
- **FR-021**: One function puts the service list of a deal or an agreement in a row, and one writes the links.
- **FR-022**: `src/app.py` MUST be split by job into modules, the background jobs first, by moving code only: no new layer, and the same OpenAPI document before and after. The same pull request brings `CLAUDE.md` up to date, and every unit test that reads the source reads all of `src/*.py`.

## How this breaks

| Write | Two at once | Stops halfway | Dependency down, bad input |
|---|---|---|---|
| Agreement or question edit | The guard fails the batch; the edit is read again, 3 tries, then 409 | One batch: all or nothing | A failed write is logged with its step and answered by `db_status` |
| Uptime check | Conditions are in the insert; the second inserts nothing | One batch for all sites | A deleted or changed company is skipped, and no longer fails the others |
| New measurement | The count guard fails the second, which reads again | One batch: delete, record, insert | 409 after 3 tries |
| Lead | Unique index or contact guard; one reread | One batch | Machine answer as before |
| Import claim | One delivery gets the row | The scheduler ends it after `import.stuck_minutes` | A claim that cannot be written is logged and nothing is done; the scheduler ends the import |
| Ending a stuck import | The mark is one statement; two runs store the same result | Without `finished_at` the next due run does it again | Storage down: logged with the import id, tried again later |

No delete is new. The only data removed by new behavior is by undo, which now also removes companies whose only extra records are uptime measurements. Those can be made again. The Worker log keeps the fields of each company that is removed.

### Migration safety

`0034` only adds: two nullable columns, one setting, and one index. The code that runs while production is migrated keeps working. Both databases were checked on 2026-11-30: no rows break the new index. Rows from before have no `finished_at`; the scheduler sets it from their result objects, 25 in a run.

### Endpoints

No endpoint is added or removed, and no action changes. `GET /imports/{id}` also answers `started_at` and `finished_at`. `POST /scheduler/run` also answers `imports_stopped`. Any write may answer 403 for a foreign origin.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes, with a handler test for each case of User Stories 2 and 3 that is run on the real schema, with a change between the read and the write where the story has one.
- **SC-002**: `./deploy-prev.sh` passes, with new calls: a long search, and a write from a foreign origin that is refused.
