<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: A first score starts when a company first has a website or a domain

**Feature Branch**: `claude/project-thread-sk0oho`

**Created**: 2026-12-19

**Status**: Built, not yet run on the preview.

**Input**: Issue #334 (Ed, 2026-12-09). It changes `specs/112-first-scores/spec.md` (FR-001, FR-004, and its decision 4) and keeps everything else of it, with the daily AI budget of `specs/123-daily-ai-budget/spec.md`.

## The rule

**An automatic run starts as soon as a company has a value for its website or its domain, and neither is a blocked name.** A company made with neither waits, and is started the moment one of them gets a value, whoever or whatever sets it. A company is started once in its life.

## What changes

- **FR-001**: A company is startable when its website or its domain has a value and its domain is not blocked. A company with neither is never started, also when the research model can search the web: there is no start by a name alone. This replaces the start of a company with no website by a model that searches (spec 112, decision 4).
- **FR-002**: The domain is derived from the website (`records.derive_domain`), so a website gives both. A website on a shared site (a Facebook page) gives no domain and is a value, so it starts the company; so does a website that cannot be read as an address, which is stored as given.
- **FR-003**: Every write that can give a company its website tries the start at once, with the one function `first_scores.start`, through `first_scores.after_write` (which replaces `after_create`): `POST /api/v1/companies`, a new lead, a finished import (as many companies as `first_score.per_run`, the newest first), and `PATCH /api/v1/companies/{id}` when it gives a website. The start decides in its own `INSERT ... SELECT` that the company is still eligible, so a second writer or the scheduler at the same moment leaves one run. The scheduler's step `first_scores` stays as the safety net.
- **FR-004**: A blocked value does not start a company, and a later real value does: the check is made each time. A company that has a run is never started again, so a website that changes after a run starts nothing.
- **FR-005**: The blocked names are the setting `first_score.blocked_names`: names separated by commas, and a domain is blocked when it is one of them or ends with a dot and one of them. The default is today's list, `example,invalid,test,localhost,local,example.com,example.net,example.org`; `first_scores.BLOCKED_NAMES` holds the same list as the fallback when the setting is missing or holds no name. An address in numbers is always blocked, by code, because it is no name. `records.setting_problem` refuses anything but names of letters, digits, and hyphens separated by dots.
- **FR-006**: Kept as in spec 112: not archived, not `DISQUALIFIED`, no pipeline mark, no earlier AI run, the daily cap, the daily AI budget, and the switch `first_score.auto`. A company of the pipeline is never started by itself; its blocked name does not hold the smoke test's own start with the stub.

## The action of each endpoint

| Endpoint | Action |
| --- | --- |
| `PATCH /api/v1/companies/{id}` (now starts the first score when it gives a website) | `WRITE` |
| `POST /api/v1/companies`, unchanged | `WRITE` |
| `POST /api/v1/machine/leads`, unchanged | `MACHINE` |
| `POST /api/v1/imports` (its companies are started when the import finishes) | `WRITE` |
| `PATCH /api/v1/settings` (takes `first_score.blocked_names`) | `MANAGE` |

## How this breaks (design for failure)

| Question | Answer |
| --- | --- |
| Two writes set the website at once | Each tries the start; the start is one `INSERT ... SELECT` that needs the company to have no run, and the unique index `ai_run_company_id_first_uq` is the last line. One run (tested). |
| An edit gives the website while the scheduler starts the company | The same statement decides: one run. |
| An import of hundreds of companies | At most `first_score.per_run` are started when it finishes; the daily cap and the budget hold the rest for the scheduler's next runs (tested). |
| A value is set and then cleared | The start happened when it was set; clearing it changes nothing. A value cleared before any start leaves the company waiting. |
| A blocked name is corrected to a real one | The edit with the real name starts it (tested). |
| The start fails (database, queue) | The edit, the company, or the import is stored. The failure is logged (`carmen_error` with the step `first_score`, or `carmen_import` with `first_scores_failed`), and the scheduler looks again. |
| An edit of a company that a test made | It is never started by itself, whatever its website. |
| The setting is emptied or removed | The code's list holds, so a blocked name never becomes paid by accident. A wrong value is refused with 400. |
| The UI's quick add and the smoke test | Their websites are under `.example`, so they are free as before. The smoke test's own start carries `pipeline_first_score` and uses the stub. |
| A lead that matches an existing company | It does not change the company's website today, so it starts nothing. No merge of companies exists. |

## Decisions made here that Ed can change

1. A website that gives no domain (a page on a shared site, or text that is no address) counts as a value and starts the company, as the rule says.
2. An address in numbers stays blocked in code and is not in the setting, because it is no name that can be listed.
3. A finished import starts at most `first_score.per_run` of its companies at once; the scheduler starts the rest.
4. A name in the setting blocks itself and every name under it, so `example` blocks every name that ends in `.example`.

## What it costs

No more than spec 112 and the daily AI budget allow. Companies with no website and no domain, which a model that searches would have researched by their name, are no longer paid for until they get one.

## Success Criteria

- **SC-001**: A company with no website and no domain is not started, also when the research model searches.
- **SC-002**: An edit that gives a website starts the company at once; a blocked name does not, and the real one that corrects it does; a later change starts nothing more.
- **SC-003**: A change that arrives between the read and the write leaves one run.
- **SC-004**: The blocked names follow the setting, with the code's list when it is missing; a wrong value is refused.
- **SC-005**: A finished import starts its companies at once, up to `first_score.per_run`; a test's import starts none.
