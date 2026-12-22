<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins <ed@andexor.net>
-->

# Andexor Carmen: the common data model

One kind of Cloudflare D1 database, owned by exactly one Worker.

| Folder | Database | Owning Worker | Purpose |
| --- | --- | --- | --- |
| `carmen/` | `andexor-carmen-api-prod`, `andexor-carmen-api-prev` | `andexor-carmen-api` | Everything Carmen knows: companies, contacts, facts, rubric, runs, deals, agreements, documents, activities, tasks |

Both apps follow this model. The API implements it. The UI uses the same names for the same things, so a field called `fit_score` here is `fit_score` in the API's JSON and "Fit" on screen.

## Files

| File | What it is |
| --- | --- |
| `carmen/NNNN_name.base.sql` | One migration, hand-written. Edit it only until it is on `main`. |
| `carmen/NNNN_name.sql` | The base file plus SRT triggers generated from its `-- SRT domain:` comments. Built by `tools/build_schema.sh`. Never edit by hand. |

Every migration on `main` is applied to both databases, the preview first and then production. Migrations `0001` to `0010` were applied by hand with `tools/migrate.py`; from `0011` on, the pipeline of `andexor-carmen-api` applies them. The `schema_migration` table in each database records each migration and when it was applied, and `python3 tools/migrate.py prev --dry-run` (or `prod`) shows whether any is pending. A migration on `main` is frozen: the build keeps it as it is, and `check_schemas.py` fails if it changes.

New migration: `./tools/new_migration.sh short_name`, write the changes, then `./tools/build_schema.sh && python3 tools/check_schemas.py`. Apply: `python3 tools/migrate.py prev`, then `prod`.

## Conventions

- Files are `NNNN_short_name.sql`, four-digit zero-padded, numbered 1, 2, 3 with no gaps, applied in order. `0001_init.sql` is the baseline.
- `tools/migrate.py` reads `schema_migration.version` to find the pending migrations and applies each file in one batch, which D1 runs as a transaction. The batch ends with `INSERT OR IGNORE` of the migration's own `schema_migration` row, which from `0065` on holds the sha256 of the file; `tools/migrate.py` stops when an applied migration differs from its file. `0001` and `0002` insert their own rows, and later files must not.
- Migrations are the only path that runs Data Definition Language (DDL). They run through `tools/migrate.py`. Runtime code never issues `CREATE`, `ALTER`, or `DROP`.
- Identifiers the system generates are lowercase Universally Unique Identifiers (UUIDs). Service ids are lowercase slugs that match the page names on andexor.net.
- Timestamps are ISO-8601 UTC text. Dates are `YYYY-MM-DD`.
- Money is an integer number of cents plus a currency code (default `USD`). A model's list price (`ai_model.input_usd_per_mtok` and `output_usd_per_mtok`) is not money that is counted: it is a note for a person, in US dollars for one million tokens as prices are published, such as 2 or 0.042. NULL is not known, and 0 is free.
- Durations are whole numbers set by triggers, never by code: `ai_run.duration_ms` (milliseconds, start to finish) and `deal.total_deal_time` (seconds, `created_at` to `closed_at`, set when the stage becomes `WON` or `LOST`).
- A field is required only when a row is meaningless without it. See master PRD section 7.

## System Reference Table (SRT)

The `srt` table, `(domain, code, label, description, sort_order, active)`, is the authoritative list of every finite-value code. Codes are UPPERCASE. Each column that holds a code has a pair of generated triggers that reject any value not present and active in `srt` (the update trigger checks only when the column's value changes, so a row that holds a retired code can still be edited), and a `-- SRT domain: X` comment on its column definition naming the domain (SQLite has no column comment syntax, so a SQL comment is the only form). The comments are the only source: `build_schema.py` generates the triggers from the comments in each migration file, and `check_schemas.py` verifies every comment has its triggers and every SRT trigger has a comment. Adding or retiring a value is a migration that touches `srt`, never a code edit. The UI reads labels and order from `srt` through the API.

A domain whose codes appear only in an API answer, computed when read and held by no column, is marked in its migration with the line `-- SRT domain of an answer: X` (`specs/127-pending-data/spec.md`: `PENDING_STATE`, `PENDING_KIND`, `PENDING_REASON`, `PENDING_FIELD`). It has no triggers, and `check_schemas.py` fails when a column holds it or when it has no codes.

A rejected value fails the statement with a message that names the table, column, value, and domain, for example `SRT violation: property.stage value 'HOT' is not in PROPERTY_STAGE`. The message is built from the row, which needs SQLite 3.47 or later. Both databases have it. When the SQLite in your `python3` is older, `build_schema.sh` and `check_schemas.py` re-run themselves on a Python that `uv` manages, so `uv` must be installed.

| Domain | Codes |
| --- | --- |
| `COMPANY_STAGE` | LEAD, PROSPECT, CUSTOMER, FORMER, DISQUALIFIED |
| `LEAD_SOURCE` | MANUAL, CONTACT_US, CSV, GRASS_SPIDER, REFERRAL, OTHER, SBE-2026-ATLANTA |
| `MEETING_MODE` | ONLINE, IN_PERSON, BOTH |
| `RECOMMENDATION` | REACH_OUT, MAYBE, SKIP |
| `STAGE_CHANGE_SOURCE` | PERSON, AUTOMATIC |
| `CONTACT_ROLE` | DECISION_MAKER, INFLUENCER, BILLING, TECHNICAL, OTHER |
| `SERVICE_CATEGORY` | TECHNICAL, BUSINESS |
| `ENRICHMENT_SOURCE` | MANUAL, AI, GRASS_SPIDER, CONTACT_US, CSV, API |
| `ENRICHMENT_VALUE_TYPE` | YES_NO, NUMBER, RATING, DATE, CODE, TEXT |
| `RUBRIC_SECTION` | FIT, NEED |
| `ANSWER_TYPE` | YES_NO, RATING, NUMBER, CHOICE |
| `ANSWER_SOURCE` | MANUAL, AI |
| `PROPOSAL_STATUS` | PROPOSED, ACCEPTED, REJECTED |
| `UNKNOWN_REASON` | WEAK_EVIDENCE, NOT_SURE, PERSON_ONLY, NO_EVIDENCE |
| `ANSWER_BASIS` | STRONG, WEAK, FACT, NOT_RATED |
| `APPLY_SKIP` | NEWER_APPLIED, PERSON_APPLIED, FAILED |
| `KEPT_REASON` | ENTERED, CLEARED, FACT |
| `AI_PROVIDER` | CLAUDE, WORKERS_AI, TYPESAFE, STUB (WORKERS_AI_DECISION is inactive) |
| `AI_RUN_KIND` | RESEARCH, SCORING |
| `RUN_STATUS` | QUEUED, RUNNING, SUCCEEDED, FAILED |
| `DEAL_STAGE` | QUALIFYING, MEETING, PROPOSAL, NEGOTIATION, WON, LOST |
| `ENGAGEMENT_MODEL` | ONE_TIME, RETAINER, PERFORMANCE, PAY_AS_YOU_GO |
| `AGREEMENT_TYPE` | MSA, SOW, NDA, CHANGE_ORDER, OTHER |
| `AGREEMENT_STATUS` | DRAFT, SENT, ACTIVE, COMPLETED, EXPIRED, TERMINATED |
| `AMOUNT_PERIOD` | ONE_TIME, MONTHLY |
| `RENEWAL_POLICY` | ONE_TIME, AUTO_RENEW, APPROVAL |
| `END_BASIS` | SIGNED_CONTRACT, INTERNAL_DECISION |
| `ACTIVITY_KIND` | NOTE, CALL, MEETING, EMAIL, STAGE_CHANGE, SCORE_CHANGE, SYSTEM |
| `TASK_STATUS` | OPEN, DONE, CANCELLED |
| `NOTIFICATION_KIND` | DAILY_DIGEST, RENEWAL_ALERT, SERVICE_PROPOSALS, RESCORE_FAILED, CHOSEN_PROPOSALS |
| `CHANNEL` | EMAIL |
| `NOTIFICATION_STATUS` | STUBBED, QUEUED, SENT, FAILED |
| `USER_ROLE` | READER, MEMBER, ADMIN |

Services, rubric criteria, AI models, and settings are not SRT domains. They are ordinary tables because Ed edits them in the UI.

Roles on `app_user`: the first row in an empty table is always `ADMIN` (a trigger sets it), and every user added after that defaults to `READER`. An `ADMIN` raises a user to `MEMBER` or `ADMIN`.

## How the tables relate

```
company ─┬─ contact
         ├─ property ─┬─ property_stage_history      (every change of its stage; written by triggers, append-only)
         │            ├─ property_ownership_history  (every decision about who holds it)
         │            ├─ enrichment_fact             (accepted facts, each with a source)
         │            ├─ fact_cleared                (keys a person took away)
         │            ├─ rubric_answer ── rubric_criterion ── rubric_criterion_service ── service
         │            ├─ rubric_cleared              (questions a person cleared)
         │            ├─ ai_run ─┬─ ai_run_fact      (RESEARCH: proposed facts)
         │            │          ├─ ai_run_answer    (SCORING: the run's answers)
         │            │          ├─ ai_run_unknown   (SCORING: questions left unknown, with a note)
         │            │          └─ ai_run_service   (SCORING: the run's Need per service)
         │            ├─ deal ── deal_service ── service
         │            ├─ agreement ─┬─ agreement (parent: SOW under MSA)
         │            │             └─ agreement_service ── service
         │            └─ uptime_check                (one daily check of its website)
         ├─ company_service ── service (the combined scores of each service)
         ├─ company_offering ── service_offering ── service (the combined Need of each offering)
         ├─ property_not_related       (hosts a person decided are not the company's)
         ├─ ownership_conflict         (a found site that another company's property holds)
         ├─ document                   (bytes in R2; may name an agreement)
         ├─ qna                        (questions about a report)
         ├─ activity
         └─ task

Every company has a primary property from its creation (`specs/126-properties/spec.md`, decision 28): one with no
website has a property of the kind `NO_WEBSITE`. The rows under a property name it alone, with no `company_id`.

app_user ── user_preference            (how a person likes to see each view)
```

## Entity-relationship diagrams

PlantUML diagrams are in `doc/uml/`, generated from the built schema by `tools/gen_erd.py`, so they cannot drift from the SQL:

- `erd-summary.puml` shows every table as a block and a line wherever a foreign key joins two tables. The `company` and `app_user` tables are joined to many others, so this one is dense.
- `erd-<table>.puml` exists for every table. It shows that table with all its columns, plus the tables it references and the tables that reference it. A table with no relationships, such as `srt`, `setting`, and `schema_migration`, appears alone. Those related tables list only their key columns. The line ends use crow's foot notation: a bar means exactly one parent, a circle means optional, and the fork means many. Each line is labeled with the foreign key column.

Columns are marked `<<PK>>`, `<<FK>>`, and `<<SRT DOMAIN>>`, and `*` means required. `./tools/build_schema.sh` regenerates the files, and `check_schemas.py` fails if they are stale. To draw them, run `./install-plantuml.sh` once and then `./plantuml.sh`, which writes SVG files to `doc/uml/images`. Run `./plantuml.sh` after a table change.

## Rubric answers and `config_json`

A question names the services it is about in `rubric_criterion_service` (`specs/109-question-services/spec.md`). A `NEED` question has at least one, and counts fully in the Need of each; a `FIT` question with none is general. The triggers `rubric_criterion_service_last_del`, `rubric_criterion_need_upd`, and `rubric_criterion_service_upd` hold that for every writer: to replace the services of a question, add the new ones first, then remove the others. A question with services cannot be deleted, and one that is replaced keeps them. A question with `scored` 0 is asked and stored, and is in no score.

`rubric_criterion.config_json` says how an answer becomes points between 0 and 1. It is optional.

| Answer type | Stored `value` | `config_json` | Points |
| --- | --- | --- | --- |
| `YES_NO` | `YES` or `NO` | `{"invert": true}` to make No the good answer. `{"yes_at": 90}` makes the criterion measured: code answers it from the fact named by `enrichment_key`, Yes at or above the number and No below, and no model is asked. `{"measured": true}` alone means there is no rule yet: no model is asked, and the criterion stays unknown until a person answers it | Yes = 1, No = 0 |
| `RATING` | `0` to `5` | `{"invert": true}` to make 0 the good answer | value ÷ 5 |
| `NUMBER` | the number | `{"bands": [{"min": 0, "max": 10, "points": 0.5}, ...]}`; `max: null` means no upper limit | the matching band's points; 0 if none |
| `CHOICE` | a choice code | `{"choices": [{"code": "X", "label": "...", "points": 1.0}, ...]}` | the choice's points |

Points say how good an answer is: every question is worded so that Yes, or a high value, is the good outcome. For a question in the `NEED` section the scoring code of `andexor-carmen-api` turns that into need: Need is the share of the points that were not earned. No Need question carries `invert` for that, and `invert` is only for a question whose wording cannot be made positive.

An unanswered criterion has no row. The scoring formulas are in master PRD section 8.2.

## Research and scoring runs

- `ai_run.kind = 'RESEARCH'` writes `dossier` and rows in `ai_run_fact` with `decision = 'PROPOSED'`. Accepting a fact copies it, including its `notes`, into `enrichment_fact` with `source = 'AI'` and the run's id, and sets `decision = 'ACCEPTED'`.
- `ai_run.kind = 'SCORING'` writes rows in `ai_run_answer` and `ai_run_service` and the run's own `fit_score`, `need_score`, `confidence`, and `recommendation`. `input_run_id` names the research run whose dossier it read; NULL means it read its property's accepted facts. A question that the run left unknown (Jev's evidence was weak, or it was not sure either way) is a row of `ai_run_unknown`: a note, and the reason, the leaning and its probability, the evidence score and the threshold, and the question as asked. It has no value, counts in no score, and is not applied. A question that is tied to a fact (`enrichment_key`) is answered by code, with the basis `FACT`, when a fact of a suiting type states an answer; then no model is asked it. A fact that a person entered (`source = 'MANUAL'`, which a fact also gets when a person changes its key or value) beats the research run's; when the two differ, the answer keeps the research's value in `research_value`.
- Research and scoring need no approval (`andexor-carmen-api`, `specs/073-no-approval/spec.md`). A run with `ai_run.auto_apply` 1 changes its property by itself: research has its facts accepted as it succeeds (`observed_at` is the run's `created_at`), and scoring is applied after its result is stored. `applied_manually` is 1 for a person's apply, and `applied_by` names the person when there is one. `apply_skipped` says why an automatic apply did not happen.
- Applying a scoring run makes the run's answers its property's `rubric_answer` rows (`source = 'AI'`, `ai_run_id` set). It replaces only the answers to the questions that the run answers; every other current answer stays. It never replaces a `MANUAL` answer or fills a question in `rubric_cleared`, and what a person's current fact states is stored in place of the run's answer; `ai_run_answer.kept_reason` and `kept_value` record each difference. It recomputes the scores of the property and the company's combined scores (`company_service`, `company_offering`), and stamps `ai_run.applied_at`.
- `rubric_cleared` holds a question that a person cleared. `fact_cleared` holds a fact key whose current fact a person deleted. The current fact of a key is a person's (`MANUAL`) before any other, then the newest; while the key is in `fact_cleared`, only a person's fact can be current. `uptime_percent` is the uptime checker's, and neither rule applies to it. `ai_run_fact.kept_reason` and `kept_value` record where a research fact differs from what a person decided.
- `agreement.proposals_chosen` is a JSON object with the moment of the last start of each choice of a proposals job that named a result (`<run id>:<0 or 1 for a test>`); `proposals_chosen_at` is the moment of the last such start. A choice holds back only itself.
- Runs are never updated after they finish, except for `user_rating`, `user_note`, `applied_at`, and fact decisions. That is what makes them comparable.
- `ai_run.model_id_used` copies `ai_model.model_id` at run time, so changing a model row later does not rewrite history.
- Timings: `duration_ms` is end to end, `started_at` to `finished_at`, and a trigger sets it when both are present; code never writes it. `model_ms` is the time spent waiting on the model, written by code. Queue wait is `created_at` to `started_at`. Code writes `started_at` and `finished_at` as UTC with milliseconds, for example `2026-11-21T14:03:05.123Z`.

## Well-known enrichment keys

`enrichment_fact.key` is free text in lowercase snake case, so any tool can add facts without a schema change. The well-known keys are rows in the `enrichment_key` table, seeded in `0001_init.base.sql`:

| Column | Meaning |
| --- | --- |
| `key` | The key, for example `has_website` |
| `label` | The name shown in the UI |
| `value_type` | `YES_NO`, `NUMBER`, `RATING`, `DATE`, `CODE`, or `TEXT` (the `ENRICHMENT_VALUE_TYPE` domain), so the UI can show a toggle for a quick YES or NO |
| `description` | What it means, and for a `CODE` key the allowed codes |
| `sort_order`, `active` | Display order, and whether it is suggested |
| `research_may_say_no` | 1 when a research run may record NO for the key; 0 when only a person may, so code drops a research NO (`online_checkout`, `newsletter`; `specs/131-research-yes-only/spec.md`) |

The table is a hint list, not a constraint. `enrichment_fact.key` has no foreign key to it, so a new key never needs a migration. The API suggests the well-known keys plus any key already used in `enrichment_fact`, for auto-complete. A fact that answers a rubric question is an exact value, usually YES or NO, so the matcher can use it without reading prose. Any fact can also carry optional `notes`. `source_detail` says where a fact came from, such as a URL or a tool name. `check_schemas.py` fails if a rubric question's hint is not a key in the table.

## Uptime checks

`uptime_check` holds one row per check of a property's website (`property_id`; `specs/126-properties/spec.md`), made by the scheduler of `andexor-carmen-api` once a day for `uptime.window_days` days (14). The settings `uptime.sites_per_run` (25) and `uptime.hours_between_checks` (23) say how many sites one run checks and how long a site waits for its next check. `up` is 1 when the site answered with a status below 500; no answer, or 500 and above, is 0. After each check the share of the property's successful checks is stored as its fact `uptime_percent` with the source `UPTIME_CHECK`, when it changed. "Is the site reliably up?" is measured from that fact: `{"yes_at": 99}`.

## Documents

`document` holds metadata only. The file is an object in the R2 bucket at `r2_key` (`<company_id>/<document_id>`). The API writes the object first, then the row; it deletes the row first, then the object. `sha256` lets a download be verified.

## The links of a task

A task may name a company, a deal, and an agreement. Its deal and its agreement are under its own company, and a task with a deal or an agreement has a company. The triggers `task_links_ins` and `task_links_upd` refuse any other task with the message `task link outside its company`, for every writer. A deal and an agreement never change company.

## Offerings

An offering is one thing that is sold under a service (`specs/114-offerings/spec.md`): a row of `service_offering` with its `service_id`, which the triggers `service_offering_service_upd` and `service_offering_service_ins` keep unchanged. `rubric_criterion_offering` says which questions are about an offering. A link is made only for a question that is about the offering's service: `rubric_criterion_offering_ins` refuses any other. A question that loses the service later keeps its links, and the scoring code counts a link only while the question is about the service, so putting the service back brings the offering back. A link is added or removed, never changed.

`company_offering` holds how much a company needs an offering: `need_score` and `confidence`, by the formula of a service's Need over the `NEED` questions about the offering. An offering has no Fit of its own. The rows are written with the company's scores, under `score_token`.

## The first score of a property

A property with a website and no score is researched and scored by Carmen itself, once (`specs/125-run-rules/spec.md`). The research run of such a start has `ai_run.run_trigger` `FIRST_SCORE`, and the unique index `ai_run_property_id_first_uq` holds one such run for a property. The counted runs of a day are held under the setting `auto_run.daily_cap`.

`company.pipeline_test` is 1 for a company that a test made: Carmen starts no run for it by itself. It is set when the company is made, in the preview alone, and never changes. `import_batch.pipeline_test` hands the mark to every company of an import. Migration `0062` gave the mark to every company that existed then.

## The history of a property's stage

A stage is a property's (`specs/126-properties/spec.md`); a company shows the combined stage of its properties, computed when it is read. `property_stage_history` holds one row for each stage a property came to (`specs/111-stage-history/spec.md`). Triggers on `property` write it: after an insert, and after an update that really changed `stage`. A row holds the stage before (none in the first row), the stage after, the property's `recommendation`, `fit_score`, `need_score`, and `lead_service_id` at that moment, and who or what made the change: `source` is a code of `STAGE_CHANGE_SOURCE` (`PERSON`, `AUTOMATIC`), held by a check of the table, `changed_by` is set only with `PERSON`, and `reason` is at most 2000 characters.

The writer of a stage tells the trigger the source, the person, and the reason in three hand-off columns of `property`: `stage_change_source`, `stage_changed_by`, and `stage_change_reason`, set in the statement that changes the stage. The trigger empties them again, so the three are empty in every row that is read. A stage changed with no hand-off is recorded as `AUTOMATIC`. With no reason, a move to `DISQUALIFIED` takes `disqualified_reason`.

Rows are only added: triggers refuse every update, and a delete while the row's property exists. The delete of a property removes its rows through the foreign key. So a migration that makes `property` again (drop and create) copies the history aside first, drops these triggers, and restores the rows and the triggers at its end; otherwise the history is emptied and every property gets a false first row. `from_stage`, `to_stage`, and `recommendation` carry no SRT check of their own, so that a code retired later never stops a property from leaving a stage.

## The version mark of a company's scores

`company.score_token` changes with every write of the company's scores (`fit_score`, `need_score`, `confidence`, `recommendation`, `lead_service_id`, its `company_service` rows with their `fit_score`, `need_score`, `confidence`, and `recommendation`, and its `company_offering` rows with their `need_score` and `confidence`). The company's four numbers are those of its lead service, `lead_service_id`: the best of the offered services that have a score, and NULL when none has (`specs/110-service-scores/spec.md`). One batch writes all of it, so a lead service always follows from the service rows beside it. `andexor-carmen-api` computes scores from the answers and the rubric in three steps: read, compute, write. It notes the mark when it reads, and its write goes through only while the mark is unchanged; otherwise it reads again and redoes its work. So two writers at the same moment can never leave scores that do not follow from the answers. The value is a random text with no meaning, NULL until the first write after the column was added. The column is set by the API alone; it is not a field a person edits.

## The proposals job of an agreement

`agreement.renewal_day` is the day of the month a renewing agreement's term ends on (1 to 31). `andexor-carmen-api` writes it when the first renewal is approved, from the end date of that moment, and every later renewal ends on that day, shortened only in a month with fewer days: January 31, February 28, March 31. It is emptied when a person changes the end date by hand, and is NULL for an agreement whose renewal was never approved.

`agreement.pipeline_test` is 1 for an agreement that the pipeline's smoke test created (`andexor-carmen-api`, `specs/074-prev-like-prod/spec.md`): its proposals job uses the stub model, and its proposals email and renewal alert are stubbed. It is set only when the agreement is created, and only in the preview.

`agreement.proposals_started_at` is when the proposals job of the agreement was last put on the queue by `andexor-carmen-api`; NULL means never. A second start within `proposal.reuse_minutes` (60) is refused unless a person asks for a fresh job, and inside that time a job uses its own finished research or scoring run of the company again instead of paying for a new one. Only a run with `ai_run.by_proposals` 1, which a proposals job made, is used again: never a comparison or another run that was asked for. The column is set by the API alone; it is not a field a person edits.

## The renewal policy of an agreement

An agreement's `renewal_policy` says what happens at its end, and it has no default: a person chooses it before the agreement becomes active.

| Policy | End date | At the end |
| --- | --- | --- |
| `ONE_TIME` | Optional | The agreement becomes `COMPLETED` |
| `AUTO_RENEW` | None | Nothing: it runs until it is terminated |
| `APPROVAL` | Required, with `term_months` | It becomes `EXPIRED`, unless the renewal was approved, which moves the end date forward by the term |

`end_basis` says what the end rests on: `SIGNED_CONTRACT`, or `INTERNAL_DECISION` with `end_basis_reason` naming the criteria or the event. The schema checks the codes and that a term is at least one month. Which fields an active agreement must hold is checked by `andexor-carmen-api`.
