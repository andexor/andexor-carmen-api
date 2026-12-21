<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Run rules: screening rules and run triggers

**Created**: 2026-12-19

**Status**: Specified.

**Input**: Ed, 2026-12-19, in the design doc "Carmen run rules: properties, screening, and run triggers", with every question answered. It replaces the bespoke filters of `specs/112-first-scores/spec.md` and `specs/124-first-score-on-website/spec.md` with data, and gives every run the same rules. It ships with `specs/126-properties/spec.md`, in the four parts of "How it ships" below. Related issues: #342 (email verification, not scheduled), #346 (Stripe prohibited businesses, not scheduled), #347 (a job that learns spam rules, not scheduled).

## Decisions (Ed, 2026-12-19)

1. Every AI run follows the same rules, whoever or whatever starts it. Nothing is special to a first score.
2. The rules are data in tables, read on every use: a change applies to the next run with no deploy.
3. A rule never decides whether a value is stored. A lead, a website, and an email address are always stored; a rule decides only what Carmen does with the value after it is stored.
4. A rule blocks or allows. An `ALLOW` rule wins over a `BLOCK` rule of the same purpose that matches the same value, built-in rules included.
5. A person's run on a blocked property is refused with 409, naming the rule and how to turn it off.
6. A property can become blocked later: the rules are read again at every run, and a disqualified property is blocked.
7. A built-in rule can be turned off, never deleted or changed. A rule is never deleted: it is turned off, so its history stays.
8. Every run records its trigger: `MANUAL` (a person, with a button in the UI), `SERVICE` (a service token: `test-ai.sh`, another Worker), `FIRST_SCORE`, and `AGREEMENT_COMPLETED`.
9. One automatic-run policy: `auto_run.switch`, `auto_run.daily_cap`, `auto_run.per_run`, and the daily AI budget `ai.daily_budget_usd`. An import uses `auto_run.per_run` too.
10. A `SERVICE` run costs money, so it counts: it is held by the daily AI budget, and counted in `auto_run.daily_cap` and `auto_run.per_run`.
11. The email rules (`EMAIL_CHECK`) apply to every verification provider behind one provider interface. Their rows are seeded inactive until issue #342 is built, and each SQL statement written for it says "Implemented later: issue #342".
12. `PLATFORM_SITE_HOST` and `PLATFORM_PAGE_HOST` are rows of the table, joined in the queries: no host is a constant in code, and a new one is one migration.
13. No old name is kept: `first_score.*`, `ai_run.by_first_score`, `ai_run.by_proposals`, `company.shared_hosts`, and `src/first_scores.py` are gone once Part 3 is merged.

## Requirements

### Screening rules

- **FR-001**: A screening rule is a row of `screen_rule`: `id`, `purpose`, `subject`, `match_type`, `value`, `effect`, `active`, `built_in`, `note`, `created_by`, `created_at`, `updated_at`. A unique index on `purpose`, `subject`, `match_type`, `value` (`screen_rule_purpose_subject_match_type_value_uq`). `note` says why the rule exists.
- **FR-002**: The SRT domains are:
  - `SCREEN_PURPOSE`: `RESEARCH` (every paid run), `SITE_CHECK` (uptime and logo checks), `EMAIL_CHECK` (every email verification provider), `PLATFORM_PAGE_HOST`, `PLATFORM_SITE_HOST`.
  - `SCREEN_SUBJECT`: `DOMAIN` (the property's domain), `PROPERTY_STAGE`, `EMAIL` (a whole address), `EMAIL_DOMAIN`.
  - `SCREEN_MATCH`: `EXACT`, `UNDER` (the value and every name below it), `IP_ADDRESS` (any IPv4 or IPv6 address; `value` is empty).
  - `SCREEN_EFFECT`: `BLOCK`, `ALLOW`.
  `TEXT` and `CONTAINS` come with issue #347 and are not codes yet.
- **FR-003**: The seeded rules:

  | Purpose | Subject | Match | Effect | Values | Built in | Active |
  |---|---|---|---|---|---|---|
  | `RESEARCH`, `SITE_CHECK` | `DOMAIN` | `UNDER` | `BLOCK` | example, invalid, test, localhost, local, example.com, example.net, example.org (RFC 2606, RFC 6761) | yes | yes |
  | `RESEARCH`, `SITE_CHECK` | `DOMAIN` | `IP_ADDRESS` | `BLOCK` | | yes | yes |
  | `EMAIL_CHECK` | `EMAIL_DOMAIN` | `UNDER` | `BLOCK` | the same reserved names | yes | no (issue #342) |
  | `EMAIL_CHECK` | `EMAIL_DOMAIN` | `IP_ADDRESS` | `BLOCK` | | yes | no (issue #342) |
  | `RESEARCH` | `PROPERTY_STAGE` | `EXACT` | `BLOCK` | `DISQUALIFIED` | yes | yes |
  | `PLATFORM_PAGE_HOST` | `DOMAIN` | `UNDER` | `BLOCK` | the hosts of the setting `company.shared_hosts` as it is today | no | yes |
  | `PLATFORM_SITE_HOST` | `DOMAIN` | `UNDER` | `BLOCK` | wordpress.com, weebly.com, squarespace.com, godaddysites.com | no | yes |

- **FR-004**: A value is screened for a purpose by one rule: it is blocked when an active `BLOCK` rule of the purpose matches it and no active `ALLOW` rule of the purpose matches it. Matching ignores case and a final dot. `UNDER` is `v = r OR substr(v, -length(r) - 1) = '.' || r`; `IP_ADDRESS` is a value made only of digits and dots (an IPv4 address in any of its forms) or one that holds a colon (an IPv6 address), which no domain name is; `EXACT` is equality. A value is always bound, never a `LIKE` pattern.
- **FR-005**: Two forms, one rule. `screens.blocked(purpose, column)` in `src/screens.py` returns the SQL condition for a job that picks many rows in one statement (automatic runs, uptime checks, logo checks): it joins `screen_rule`, so a blocked row never takes a place in a `LIMIT`, and the rules are read in the statement that writes. `screening.blocked(purpose, values, rules)` in `src/screening.py` is pure and answers for one value (a person's run, a lead, an email check). A Hypothesis rule in `tests/test_properties.py` fails when the two disagree for any value and any set of rules.
- **FR-006**: `PLATFORM_PAGE_HOST` and `PLATFORM_SITE_HOST` are read by the matching of a website to a property (`specs/126-properties/spec.md`); `records.derive_domain` reads the rules, not a setting.
- **FR-007**: `GET /api/v1/screen-rules` (`READ`, paged with `total`, filters `purpose` and `active`), `POST /api/v1/screen-rules` and `PATCH /api/v1/screen-rules/{id}` (`MANAGE`). A `PATCH` of a built-in rule may change `active` alone. No `DELETE`. Each change is logged through `audit`; a rule has no company, so it writes no timeline entry.
- **FR-008**: `records.setting_problem` has no rule for blocked names any more; `records.screen_rule_problem` checks a rule: a known purpose, subject, match, and effect; `value` empty for `IP_ADDRESS` and given for the others; a domain value is a name (letters, digits, hyphens, dots) of at most 253 characters.

### Run triggers

- **FR-009**: `ai_run.run_trigger` (SRT `RUN_TRIGGER`: `MANUAL`, `SERVICE`, `FIRST_SCORE`, `AGREEMENT_COMPLETED`) is set on every run when it is made, and never changed. A run that a person asks for is `MANUAL`; one that a machine caller asks for is `SERVICE`; one that Carmen makes for a property with no score is `FIRST_SCORE`; one that the proposals job makes is `AGREEMENT_COMPLETED`. A scoring run made with its research carries the research's trigger.
- **FR-010**: A unique index `ai_run_property_id_first_uq` holds one `FIRST_SCORE` research run for a property.
- **FR-011**: Every paid run passes the `RESEARCH` rules for its property in the statement that makes it. A run of the stub is exempt, so the pipeline stays free. A `MANUAL` or `SERVICE` request for a blocked property is refused with 409, naming the rule (`screen_rule_id`). The `SITE_CHECK` rules hold the uptime and logo picks; a company of the pipeline (`pipeline_test`) is checked all the same, so that the smoke test still calls a name under `.example`, which never resolves and costs nothing.
- **FR-012**: The automatic-run policy is the settings `auto_run.switch` (`ON` or `OFF`, fallback `ON`), `auto_run.daily_cap` (research runs a day from 00:00 UTC, fallback 25), `auto_run.per_run` (research runs that one scheduler run or one import starts, fallback 5), and `ai.daily_budget_usd` (`specs/123-daily-ai-budget/spec.md`).
- **FR-013**: `FIRST_SCORE` and `AGREEMENT_COMPLETED` runs are started only while `auto_run.switch` is `ON`, and count in the cap and the limit per run. `SERVICE` runs are held by the budget and the cap, and count in the cap and the limit per run; the switch does not stop them. A service token request that names more research models than `auto_run.per_run` is refused with 400. `MANUAL` runs are never held and count in the budget only.
- **FR-014**: `src/auto_runs.py` has one start function. A trigger is a definition: its code, its condition in SQL, and its doors. The `FIRST_SCORE` condition: the property has no score and has never had a run. Its doors are a new property (a new company, a lead, a finished import, an edit that gives a website, a site that research finds) and the scheduler's step `auto_runs`. The `AGREEMENT_COMPLETED` condition and door are those of `specs/025-service-proposals/spec.md`.
- **FR-015**: `budget.EXEMPT` reads `run_trigger = 'MANUAL'` instead of `requested_by`. The pipeline's start keeps its mark (`pipeline_auto_run`, which replaces `pipeline_first_score`).

### Coherence

- **FR-016**: The names of this spec replace the old ones everywhere: the database (Part 1 adds, Part 3 removes), the API (fields and parameters), `src/`, the scripts (`deploy-prev.sh`), `CLAUDE.md`, `db/README.md`, the E/R diagrams, and the tests.

## Actions

| Endpoint | Action |
|----------|--------|
| `GET /api/v1/screen-rules` | `READ` |
| `POST /api/v1/screen-rules` | `MANAGE` |
| `PATCH /api/v1/screen-rules/{id}` | `MANAGE` |
| `POST /api/v1/companies/{company_id}/runs`, `.../runs/research-and-score` | `WRITE`, as before; refused with 409 for a blocked property |

## How it ships

1. **Part 0** (pull request #348): the databases are rebuilt from the migrations (`MANUAL-TASKS.md`).
2. **Part 1**: one migration that only adds `screen_rule`, its SRT domains and seeded rules, `RUN_TRIGGER`, `ai_run.run_trigger` and its index, the `auto_run.*` settings (copied from `first_score.*`), and the tables of `specs/126-properties/spec.md`.
3. **Part 2**: the code, with no migration, possibly in several pull requests.
4. **Part 3**: one migration that only removes what the code no longer reads, each drop with `-- Unused since #<Part 2 pull request>`.

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| A person adds an `ALLOW` rule for a reserved name | It wins, as decided: that name is researched. The rule's `note` and its log say who did it |
| A rule is changed while a job is picking properties | The job's statement reads the rules once; the next run reads the new ones |
| The SQL form and the Python form disagree | The Hypothesis rule fails before the pull request can merge |
| A built-in rule is turned off | It stops applying at once; turning it on again restores it. It cannot be deleted |
| A `SERVICE` run arrives when the day's cap is reached | It is held, as a run past the budget is, and starts on a later day |

## Success Criteria

- **SC-001**: `grep -rn "first_score\|by_first_score\|by_proposals\|shared_hosts\|blocked_names" src/ tests/ db/README.md CLAUDE.md deploy-prev.sh` finds nothing after Part 3, except in the migrations, which are history.
- **SC-002**: The smoke test passes with `pipeline_auto_run`, and calls `GET /api/v1/screen-rules`.
- **SC-003**: A unit test refuses a run of a property whose domain is reserved, and allows it once an `ALLOW` rule matches.
