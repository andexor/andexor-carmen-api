<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Every service is scored on its own

**Feature Branch**: `241-service-scores`

**Created**: 2026-12-07

**Status**: Draft, for Ed's review. Nothing here is built. The implementation changes `db/`, so its pull request waits for Ed.

**The databases are new** (Ed, 2026-12-07, issue #245, `specs/103-us-jurisdiction/spec.md`): both were deleted and created again from the migrations alone. Production holds no company. The preview holds only what the smoke test writes. So this feature carries no earlier data forward: no backfill, and no rule for a company scored under the old rule (FR-019, FR-022).

**Input**: Issue #241, and Ed, 2026-12-07, while looking at the UI mock-up. This amends master PRD 8.1 and 8.2 (Fit is no longer one number for the company), `specs/022-need-direction`, and `specs/087-today-need-service`, `specs/088-company-next-task`, and `specs/089-need-service-filter` where they read the company's scores. The UI follows after this (`andexor-carmen-ui`, `specs/025-company-screen`, `specs/024-filters-and-grid`).

## The problem, in one sentence

A Fit question is answered once for the whole company, so one answer about one kind of service (no marketing budget) pulls Fit below the Skip line for every service, and the company is cut off from services it could well buy (Technical SEO from an IT budget).

## The class of problem

Anywhere one answer or one number stands for "the company" when it is only true of one service. This spec closes it for Fit, Need, the recommendation, the reasons, and the question list. A rule keeps it closed: **a question names the services it is about, and a score is always the score of one service** (see FR-003 and FR-021).

## Words (Ed, 2026-12-07)

| Ed says | In the database | Count today |
| --- | --- | --- |
| service category | `service` (Web Development, Web Hosting, Technical SEO, Agentic Systems, Cost Reduction, Process Re-engineering, Lead Generation, Growth Marketing) | 8 |
| service offering | `service_offering`, new, many under one service | 0 |

In this spec and in the schema "service" means what Ed calls a service category. `service.category` (`TECHNICAL`, `BUSINESS`) is only a grouping of the eight and is not touched. Every name a person sees comes from `service.name` (and `service_offering.name`), spelled and cased as stored. No code, no API response, and no screen carries a service name of its own.

## User Scenarios & Testing

### User Story 1 - One missing budget does not end the conversation (Priority: P1)

**Independent Test**: A company has no marketing budget and an IT department that can pay for Technical SEO. It is scored.

**Acceptance Scenarios**:

1. **Given** a company whose answers say no marketing budget, a technology budget that matches the pricing, and a slow site,
   **When** it is scored,
   **Then** Growth Marketing is `SKIP`, Technical SEO is `REACH_OUT`, and the company is `REACH_OUT` with Technical SEO as its lead service.
2. **Given** a company that is `SKIP` for every offered service,
   **When** it is scored,
   **Then** the company is `SKIP`, its lead service is the one that came closest, and its reason is that service's lowest reason (FR-014).
3. **Given** any scoring result,
   **Then** the company's stage is unchanged. No score and no recommendation ever sets `DISQUALIFIED` or any other stage.

### User Story 2 - I can see every service and every reason (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a scored company,
   **When** `GET /api/v1/companies/{id}/services` is read,
   **Then** every offered service is there with its Fit, Need, confidence, recommendation, and its top reason, in the order of `service.sort_order`, including a service with no score yet (scores null, `scored` false).
2. **Given** a service,
   **When** `GET /api/v1/companies/{id}/services/{service_id}/reasons` is read,
   **Then** every question that is about that service, answered or not, is there with its answer, its points, its weight, its effect, whether it is in the score, and where the answer came from.
3. **Given** a company list,
   **When** it is read,
   **Then** each company has its lead service and its one-line reason, so the list needs no second call.

### User Story 3 - I can see how stages moved (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a person changes a company from `DISQUALIFIED` to `LEAD`,
   **Then** one row of `company_stage_history` exists with both stages, the person, the reason, and the company's recommendation, Fit, Need, and lead service at that moment, written by the database in the same transaction as the change.
2. **Given** 20 such changes,
   **When** `GET /api/v1/stage-changes?from_stage=DISQUALIFIED&to_stage=LEAD` is read,
   **Then** the 20 are listed with a `total`, and each row carries the `company_id`, so a company's scoring runs (`GET /companies/{id}/runs`) can be read for a pattern.
3. **Given** a stage that the first deal, the first active agreement, or the end of the last agreement changes,
   **Then** the row has source `AUTOMATIC` and no person.

### User Story 4 - Offerings under a service (Priority: P2, second migration)

**Acceptance Scenarios**:

1. **Given** ten offerings under Web Development and four with a Need score from their linked questions,
   **When** the company's services are read,
   **Then** Web Development lists those four, best first, each with its own Need and its top reason, and the others are reachable with "all offerings".
2. **Given** a person says "Web Development is useful, but Lead Generation is the more immediate need",
   **Then** the company page already shows Lead Generation's Fit, Need, and reasons, because every service is scored.

### User Story 5 - The questions are reviewed (Priority: P1, a decision by Ed)

**Acceptance Scenarios**:

1. **Given** the review table at the end of this spec,
   **When** Ed has decided each row,
   **Then** the seed migration (or a data migration) is written from his decisions, and no question stays that he did not keep.

## Requirements

### Questions and services

- **FR-001**: A table `rubric_criterion_service (criterion_id, service_id)`, primary key both columns, holds which services a question is about. It replaces `rubric_criterion.service_id`, which is dropped in the same migration (two ways to say one thing drift apart).
- **FR-002**: A `NEED` question has at least one link. A `FIT` question has any number. A `FIT` question with no link is general: it is in the Fit of every offered service. A `FIT` question with links is in the Fit of those services only. A trigger refuses to delete the last link of a `NEED` question (`a NEED question keeps one service`), and a second refuses to change a question's section to `NEED` while it has no link. To replace the links of a `NEED` question the API inserts the new links first and then deletes the old ones, in one batch. The API writes a new `NEED` question and its links in one batch. The scoring code ignores, and logs by id, a `NEED` question with no link, and a test fails if the seed has one.
- **FR-003**: A question that is about several services counts in each of them with the same weight and the same answer. One answer, stored once in `rubric_answer`, is used by every service the question is about.
- **FR-004**: `rubric_criterion.scored` (0 or 1, default 1). A question with 0 is still asked, answered, stored, shown among the reasons, and available as a filter, and it is in no score. This is how an indicator (for example, whether they run ads) is kept without it ever lowering or raising a number.
- **FR-005**: `POST /rubric` and `PATCH /rubric/{id}` take `service_ids` (a list) and `scored`. A change of either, of the weight, or of the type recomputes every company in the background, as changes of weight do now (PRD 5.4). The recompute is arithmetic only: no model is called and nothing is paid.
- **FR-006**: The names of services come only from `service.name`. `GET /services` returns `id`, `name`, `category`, `offered`, `sort_order`, `active`. The UI's filter options, headings, and cards read them from there. Two tests: one renames a service in a test database and finds the new name in every response that carries one; one fails when a seeded service name appears in the source outside the seed migration, the tests, and an allow-list file of prose (prompts and copy such as "Web Hosting" in a sentence), which a person edits on purpose.

### Scores

- **FR-007**: A service is scored once at least one scored question linked to it has an answer; general `FIT` answers alone do not make a service scored (every service would then show the same Fit). A scored service has a `company_service` row with `need_score`, `fit_score`, `confidence`, and `recommendation` (the `RECOMMENDATION` domain); `fit_score` is new. Any of Fit and Need may be null inside a scored row (for example no `NEED` question answered yet), and the rules treat null as today: `REACH_OUT` needs both, `SKIP` needs one below its limit, otherwise `MAYBE`. As today, rows are written only for scored services. `GET .../services` (FR-015) returns the unscored services too, from `service`, with null scores.
- **FR-008**: Need of a service is as today: 100 times the share of points not earned over its answered, scored `NEED` questions (`specs/022-need-direction`).
- **FR-009**: Fit of a service is 100 times the share of points earned over its answered, scored `FIT` questions: the general ones and those linked to the service. Unknown never lowers a score; it lowers confidence.
- **FR-010**: Confidence of a service is the weight answered over the weight in play, over the same questions as Fit and Need together, once the service has an answer.
- **FR-011**: The recommendation of a service uses the thresholds of `setting` as today (`REACH_OUT` at Fit and Need of at least 60 and confidence of at least 40; `SKIP` when Fit or Need is below 30; otherwise `MAYBE`), on that service's own numbers.
- **FR-012**: The lead service of a company is chosen from the offered, active services that have a score, ordered by: the recommendation (`REACH_OUT`, then `MAYBE`, then `SKIP`), then the lower of the service's Fit and Need (higher first, a null counting as -1), then Fit plus Need, then `sort_order`. `company.lead_service_id` holds it (null when none is scored).
- **FR-013**: The company's `fit_score`, `need_score`, `confidence`, and `recommendation` are those of its lead service. This amends master PRD 8.2, where Need was the highest Need of any service and confidence covered every service in play. Everything that reads the company's scores keeps working and now means "its best service": the list, the grid, the sorts, the digest (`notify.py`), the Today page and its unscored list (`core.py` `TODAY_UNSCORED`). The "need service" of `specs/087-today-need-service` becomes the lead service. The filter `need_service_id` of `specs/089-need-service-filter` is not the lead: it matches a company when that service's own Need is at or above the threshold (it reads `company_service`), so a company can be listed for a service that is not its lead; the list says so by showing the lead beside it. A company that no service has scored has none, as today. A service that is not offered is scored and shown, and is never the lead.
- **FR-014**: The quick reason of a company is computed when it is read, from the current answers and weights, for its lead service; nothing is stored. For the seconds between a change of weights or links and the end of its background recompute, a reason can follow the new rubric while the stored recommendation still follows the old one; it never describes an answer that is not in effect. A list of a page reads the reasons of its companies in one grouped statement over `rubric_answer` (the plan proves it for 100 rows; if it does not, the reason is stored under `score_token`). Effect values: for `NEED`, weight times (1 minus points); for `FIT`, weight times points. Ties: the higher weight, then `sort_order`, then `id`.
  - `REACH_OUT`: the `NEED` answer of the largest effect, and the `FIT` answer of the largest effect.
  - `SKIP`: for the side or sides below its limit, the answer that most explains it: for Fit, the `FIT` answer with the largest weight times (1 minus points); for Need, the `NEED` answer with the largest weight times points (the strongest sign that they already have it).
  - `MAYBE`, or no score: none.
  This is the "highest or lowest ranking reason" Ed asked for. The ranking can grow later without a change of schema, because reasons are derived.
  - `REACH_OUT`: the `NEED` answer of the largest effect, and the `FIT` answer of the largest effect.
  - `SKIP`: for the side or sides below its limit, the answer that most explains it: for Fit, the `FIT` answer with the largest weight times (1 minus points); for Need, the `NEED` answer with the largest weight times points (the strongest sign that they already have it).
  - `MAYBE`, or no score: none.
  This is the "highest or lowest ranking reason" Ed asked for. The ranking can grow later (more reasons, a better order) without a change of schema, because reasons are derived.
- **FR-015**: `GET /api/v1/companies/{id}/services` and `.../services/{service_id}/reasons` are as in User Story 2. The reasons list also holds the questions with no answer (value null, "Not answered"), and says for each whether it is in the score (`scored`), whether it is general or linked, and its effect. Both are lists with a `total`.
- **FR-016**: `GET /api/v1/companies` adds `lead_service` (`id`, `name`) and `reason` (one line, or null) to each item, and keeps `need_service_id` (`specs/089-need-service-filter`) as it is: a company is listed when the Need of that service is at or above the threshold.
- **FR-017**: The scores of a company and its `company_service` rows are written in one batch under `score_token` (`db/README.md`), now including `fit_score`, `recommendation`, and `lead_service_id`. `lead_service_id` is written by that batch alone (`score_writes`), and `SCORED_COMPANY` reads it, with the lead service's name for FR-018, so the token guards it like the other score columns. A second writer at the same moment cannot leave a lead service that does not follow from the service rows. `db/README.md` lists the guarded columns and is updated with the migration.
- **FR-018**: A `SCORE_CHANGE` activity is written under the rule of `specs/003` (Fit or Need moved by 5 or more, or the recommendation changed), and also when the lead service changes; its text names the old and the new lead service by `name`.
- **FR-019**: No company holds scores from the old rule that must be kept: production has no company, and the preview has only the smoke test's (see "The databases are new" above). So the migration marks nothing for rescoring and brings no score forward. A company that the smoke test left on the preview is brought to the new rule by the smoke test's own `POST /rubric/recompute`, which runs in every check: arithmetic only, so it costs nothing, and safe to repeat. A company that has never been scored has no lead service and no per-service Fit: the API says `lead_service` null and `reason` null for it, and the stage history snapshots whatever is there.

### Stage history

- **FR-020**: A table `company_stage_history` is append-only: `id`, `company_id` (cascade with the company), `from_stage` (null for the first row), `to_stage`, `source` (`STAGE_CHANGE_SOURCE`: `PERSON`, `AUTOMATIC`), `changed_by` (null unless `PERSON`), `reason`, `recommendation`, `fit_score`, `need_score`, `lead_service_id`, `changed_at`. Foreign keys to `app_user` and `service` are NO ACTION, never SET NULL (a SET NULL would be an update that the append-only triggers refuse). Triggers on `company` write it:
  - after insert: a first row (`AUTOMATIC`, `from_stage` null);
  - `AFTER UPDATE OF stage ... WHEN OLD.stage IS NOT NEW.stage` (SQLite runs an `OF stage` trigger for any update that names `stage`, so the condition is required): a row with `from_stage` from `OLD.stage`, the scores from `NEW`, and source, person, and reason from the hand-off columns `company.stage_change_source`, `company.stage_changed_by`, and `company.stage_change_reason` (falling back to `disqualified_reason` for `DISQUALIFIED`). The API sets the hand-off columns in the same statement that changes `stage`. The trigger then clears all three in a second statement, which does not run it again.
  - a second trigger, `AFTER UPDATE OF stage_change_source, stage_changed_by, stage_change_reason WHEN OLD.stage IS NEW.stage AND` any of them is not null, clears them: a hand-off set with no change of stage is not kept for the next, automatic, change. A stage change with no source is recorded as `AUTOMATIC` with no person, never as a stale earlier person.
  - Rows are never updated or deleted by anyone: triggers refuse both unless the company no longer exists. The cascade of a company's delete is the one exception, proven by a test on the real schema (D1 removes the parent row before the cascade runs, so the trigger sees no company).
  - A company is deleted by `DELETE /companies/{id}` and by the undo of a CSV import. Its history goes with it, as its facts and answers do. Before the delete the API writes the history rows to the Worker log, as `specs/018-change-log` does for every deleted record. The undo of an import deletes companies that the import just made, whose history holds nothing of value.
  - after insert: a first row (`AUTOMATIC`, `from_stage` null);
  - after an update of `stage`: a row with `from_stage` from `OLD.stage`, the scores from `NEW`, and the source, person, and reason from the hand-off columns `company.stage_change_source`, `company.stage_changed_by`, and (for `DISQUALIFIED`) `company.disqualified_reason`. The API sets the first two in the same statement that changes `stage`; the trigger then clears them in a second statement (an update of other columns does not run it again). A stage change that arrives with no source is recorded as `AUTOMATIC`, never as a stale earlier person.
  - Rows are never updated or deleted by anyone; triggers refuse both unless the company no longer exists (the company's own delete). Deleting a company deletes its history. That is the one case, and it is a person's deliberate act.
- **FR-021**: One function, `set_stage` (a new module), is the only code that writes `company.stage`: the generic company update, the CSV import, and the three automatic rules of PRD 5.1 all call it, and it sets the hand-off columns. No score, recommendation, or run calls it. A test reads the source and fails for an `UPDATE company SET stage` or an insert that sets `stage` outside `set_stage`, and a second test scores a company in every way and finds `stage` unchanged. (The guardrail for User Story 1.3.)
- **FR-022**: No backfill. The history of a company starts with its first change of stage after this migration, or with its creation (the first row, `from_stage` null). A test company that is already on the preview has no row until its stage changes; that is accepted, because it is test data.
- **FR-023**: `GET /api/v1/stage-changes` lists rows with `from_stage`, `to_stage`, `source`, `since`, `until`, and `company_id` filters, newest first, with `total` and `limit` and `offset` (`specs/096-list-totals`). `GET /api/v1/companies/{id}/stage-changes` is the same for one company. Both are open to every role that reads companies. The command line and the MCP tools of `cli-and-mcp.md` get the same list.

### Offerings (the second migration)

- **FR-024**: `service_offering (id slug, service_id not null, name unique, description, offered, sort_order, active)`. `rubric_criterion_offering (criterion_id, offering_id)` says which questions are about an offering, and `company_offering (company_id, offering_id, need_score, confidence)` holds its Need, from the same formula as FR-008 over its linked `NEED` questions. It is arithmetic over the same stored answers, so nothing new is asked of a model until Ed adds questions. An offering has no Fit of its own: it shows the Fit of its service. A trigger refuses a link between a question and an offering unless the question is linked to the offering's service.
- **FR-025**: `GET /companies/{id}/services` lists, under each service, the offerings with a Need, best first, and the number of the others. Offerings arrive with the seed that Ed prepares from the cards on his service pages (a separate issue; not part of this migration).

## How this breaks (design for failure)

| Question | Answer |
| --- | --- |
| Two scorings of one company finish together | The write is conditional on `score_token`; the later one reads again and redoes the arithmetic. The `company_service` rows, the lead service, and the company's scores are one batch (FR-017). |
| A person changes a stage while a score is written | They touch different columns. The score write never names `stage`, and the stage write never names the scores, so neither can overwrite the other (tested). The history row copies the scores that are there at that moment. |
| Two people change the stage at once | Two rows, each with the `from_stage` its own statement saw (`OLD.stage`), so the chain stays readable. A stage that was already the new value writes no row. |
| The API forgets to set the source of a stage change | The row says `AUTOMATIC`, with no person: wrong but never a stale person's name. A test covers every stage endpoint. |
| The migration stops halfway | It is one batch (`tools/migrate.py`), so a half migration does not exist. `DROP COLUMN` cannot remove `service_id` (a table check, an index, and a foreign key use it), so `rubric_criterion` is rebuilt: create the new table, copy the rows, create the link rows from the old `service_id`, drop the old, rename the new. `rubric_answer`, `ai_run_answer`, `rubric_cleared`, and `ai_run_unknown` point at `rubric_criterion(id)` without a cascade, so the batch starts with `PRAGMA defer_foreign_keys = ON` (`foreign_keys = OFF` does nothing inside a transaction). No earlier migration rebuilds a table, so the plan proves this on a copy of the preview database before the pull request is opened. |
| A `NEED` question has no service | The scoring code leaves it out, logs the question id, and the check in the tests fails the build. Deleting the last link is refused (FR-002). |
| A service is retired (inactive) | A question is asked of a model when it is active and at least one of its services is active (`in_use` today drops only inactive services' questions). Its scores stay readable and it is never the lead. A service that is merely not offered is scored, shown, and never the lead (FR-013). |
| Every service is `MAYBE` or unscored | The lead is the best by FR-012, or null; the company has the same numbers as that service, or none. |
| A question is about all eight services | One row per service in the link table is allowed, and so are none (a general `FIT` question). A `NEED` question with all eight links counts in all eight. |
| A question is moved out of the score (`scored` 0) | Its answers stay; the scores are recomputed in the background; the next read shows it among the reasons with "not in the score". |
| The reasons list is huge | It is bounded by the number of active questions (tens), and paged with a `total` anyway. |
| The reason cannot be built (no answers) | `reason` is null and the list shows no line, as for `MAYBE` today. |
| A person deletes a company | Its history goes with it (FR-020). Disqualified companies are never deleted by the application; deleting is not part of any workflow. |
| Which status does the API answer for these | Unknown service or company: 404 with a code (`service_not_found`, `company_not_found`). A `service_ids` value that is not a service: 422 `service_unknown`. A `NEED` question with no `service_ids`: 422 `need_requires_service`. Never 500. |
| Hostile or odd input | `service_ids` over 20 entries, or repeated: 422. Reason and history lists limit `limit` to 100. Text from outside (a note, an answer) is untrusted data in every response. |
| What does the person see, and what does the log say | A short code and a request id. The log line names the step (`score`, `link`, `stage_history`), the company and service ids, the error type, and what was and was not written. |

## The review of the questions (Ed decides each row)

Principles for the review: a question is about services, never about "the company" when it is only true of one kind. A fact that describes the company (where it is, how it likes to meet, how big) is a field and a filter, not an answer to be scored, unless it truly changes whether Andexor can serve them well. A sign that a need might exist (they run ads, they do not) is an indicator, not a verdict. New questions come from the headings of the cards on the service pages of andexor.net, as a seed in a later issue.

| Id | Question today | Section and weight | Proposal |
| --- | --- | --- | --- |
| 101 | Is the business in metro Atlanta? | FIT 3, general | `scored` 0. Where they are is a filter (City, ZIP, Geographic Scale: UI 027 FR-013). |
| 106 | Is the business willing to work online? | FIT 3, general | `scored` 0. It is the Meeting Mode field. |
| 102 | How many employees does it have? | FIT 2, general | Keep, general. The bands are a judgement to confirm. |
| 103 | Can I reach a decision maker? | FIT 3, general | Keep, general. |
| 104 | How well does their likely budget match my pricing? | FIT 3, general | Split in three by the budget that pays: marketing (Growth Marketing, Lead Generation), technology (Web Development, Web Hosting, Technical SEO, Agentic Systems), operations (Cost Reduction, Process Re-engineering). This is the case in the problem statement. |
| 105 | Who handles their web and marketing today? | FIT 2, general | Split in two: "Who handles their website today?" (Web Development, Web Hosting, Technical SEO) and "Who handles their marketing today?" (Growth Marketing, Lead Generation). |
| 201 | Does the site pass Core Web Vitals on mobile? | NEED 3, Technical SEO | Keep; also about Web Hosting and Web Development. |
| 202 | How visible are they for their main search terms? | NEED 3, Technical SEO | Keep; also about Growth Marketing and Lead Generation. |
| 203 | Do they have a website? | NEED 4, Web Development | Keep. |
| 211 | Does their website look up to date? | NEED 4, Web Development | Keep. |
| 204 | Is the site easy to use on a phone? | NEED 2, Web Development | Keep; also about Technical SEO. |
| 205 | Is the site fast? | NEED 3, Web Hosting | Keep; also about Web Development and Technical SEO. |
| 212 | Is the site secure? | NEED 3, Web Hosting | Keep. |
| 213 | Is the site reliably up? | NEED 3, Web Hosting | Keep. |
| 206 | Are their repeated customer questions answered automatically? | NEED 3, Agentic Systems | Keep. Mostly unknown without a conversation. |
| 207 | How active is their marketing today? | NEED 3, Growth Marketing | Reword. Being active or not is no measure of need. Replace with "Does their marketing bring in customers they can count?" and "Do they know where their new customers come from?"; keep this one as `scored` 0. |
| 208 | Do they have enough new customers? | NEED 4, Lead Generation | Keep. |
| 214 | Do they have enough new leads? | NEED 4, Lead Generation | Keep. |
| 209 | Do they describe their work as automated? | NEED 3, Process Re-engineering | `scored` 0 until better questions exist; it reads text, not facts. |
| 215 | Do they describe their work as reliable? | NEED 3, Process Re-engineering | `scored` 0, same reason. |
| 210 | Are their tools already consolidated? | NEED 3, Cost Reduction | Keep. Mostly unknown. |
| 216 | Are their vendors already consolidated? | NEED 3, Cost Reduction | Keep. Mostly unknown. |

Every change in this table is a data migration (or a seed edit before the first real data) and is reviewed with the seed that comes from the service pages.

## Decisions made here that Ed can change

1. The lead service is the one with the best recommendation, then the better of its two lower numbers (FR-012). The alternative is the highest sum.
2. The company's numbers are its lead service's, so the grid and the list keep one dot per company.
3. A shared question counts fully in each service it is about (FR-003).
4. The reasons are derived at read time, not stored (FR-014). If lists of 100 companies prove slow, a stored copy comes later, under `score_token`.
5. History goes with a deleted company (FR-020).
6. The words: the eight services are "service" in the schema, and "offering" is the new level below them.

## Impact

- **Schema**: `rubric_criterion` (rebuilt without `service_id`, with `scored`), `rubric_criterion_service`, `company_service`, `company` (`lead_service_id`, `stage_change_source`, `stage_changed_by`), `company_stage_history`, SRT domain `STAGE_CHANGE_SOURCE`; offerings in a second migration. `db/README.md`, the diagrams, and `tools/check_schemas.py` follow.
- **Code**: `src/scoring.py` (`score`, `in_use`, `_tally` take the links), `src/scores.py`, `src/runs.py` (what a scoring run asks), `src/proposals.py`, `src/reports.py`, `src/app.py` (list filters and sort, new endpoints), `src/models.py`, and `tests/` (`core.py` `RUBRIC_FROM`, `ai.py` the question payload to a model, `tools/check_schemas.py`, `tests/test_fuzz.py` `SEEDED_FROM`, and `scoring.py` read the `service_id` of a criterion today). Readers of the company's scores: `notify.py` (digest), `core.py` `TODAY_UNSCORED`, `app.py` (list sorts and filters), and the run comparison screens. `ai_run_service` has no Fit: the Fit of a run per service is not stored by this spec; a run's own Fit stays the company's, as it is now, and is added to `ai_run_service` only when Ed asks.
- **Contract**: the OpenAPI document adds the endpoints, `lead_service`, `reason`, and `service_ids`; the UI is generated against it.
- **Cost**: none at runtime. The rescoring is arithmetic. A question with `scored` 0 is still asked (its answer is wanted), so a scoring run asks as many questions as before; retiring a question or a service is what makes it ask fewer.
- **UI** (after Ed's review of this): the company page shows a section of all services with Fit, Need, recommendation, and the top reason, and a way to open all reasons; the header shows the lead service; Need By Service reads service names from the API; the "Service Needed" filter reads them too.

## Success Criteria

- **SC-001**: The scenario of User Story 1.1 is a test on the real schema with questions the test creates (so it does not wait for the review of Story 5), and its Technical SEO result stays `REACH_OUT` when the marketing answers change.
- **SC-002**: The tests of FR-006 and FR-021 exist and fail when their rule is broken.
- **SC-003**: `python3 tools/migrate.py prev --dry-run` names the migration as pending, the check of the pull request applies it, and after the smoke test every company on the preview has a lead service or is unscored, with no error in the rescoring job.
- **SC-004**: A database test changes `stage` by plain SQL, with and without hand-off columns, and finds one row each time with the right source; an API test per route that changes a stage finds `PERSON` and the person.
