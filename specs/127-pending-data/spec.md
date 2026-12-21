<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Pending data

**Feature Branch**: `claude/project-thread-w0d5ng`

**Created**: 2026-12-21

**Status**: Built, not yet run on the preview.

**Input**: Issue #354 (Ed, 2026-12-20): some data about a company arrives after the company is entered, over seconds, minutes, hours, or days, and a salesperson cannot tell what is still coming. The Rush button of that issue is split into issue #371, not scheduled, with Ed's decisions on it (2026-12-21).

## The rule

**A company's pending work is the work that Carmen has started, or will start by itself, whose data has not arrived yet.** Each kind is the condition of the job that does the work, read from the runs, the properties, and the agreements when it is asked for. Nothing stores it, so it cannot drift from the work itself.

## Requirements

- **FR-001**: The pending work of a company is listed per property, as items of seven kinds (SRT domain `PENDING_KIND`):

| Kind | Condition | Fills (`PENDING_FIELD`) |
| --- | --- | --- |
| `RESEARCH_RUN`, `SCORING_RUN` | A run of one of the company's properties that is `QUEUED`, `RUNNING`, or `HELD`, and whose result changes the company: `auto_apply` 1, or a run of a proposals job (`proposals_start`). A comparison changes nothing and is not pending. | Research: `FACTS`, `PROPERTIES`. Scoring: `ANSWERS`, `SCORES`. A proposals job's run also `PROPOSALS`. |
| `FIRST_SCORE` | A property that waits for its first score: the condition of `FIRST_SCORE` (`auto_runs.WAITING`, the same as `auto_runs.ELIGIBLE` for a company that a test did not make), not blocked by a `RESEARCH` screening rule. | `FACTS`, `PROPERTIES`, `ANSWERS`, `SCORES` |
| `FOUND_SITES` | A research run that succeeded, is applied by itself, and has `sites_checked_at` empty. | `PROPERTIES` |
| `LOGO` | The logo is due: `logos.LOGO_IS_DUE`, the condition of the scheduler's step `logo_checks`. | `LOGO` |
| `UPTIME` | The property is measured (`uptime.MEASURED`, the condition of the scheduler's step `uptime_checks`) and has fewer checks than `uptime.window_days`. | `UPTIME` |
| `PROPOSALS` | An agreement of one of the company's properties that is `COMPLETED` and has `proposals_due_at` set. | `PROPOSALS` |

- **FR-002**: Each item says why it waits (SRT domain `PENDING_REASON`) and, when the reason has one, the earliest time it starts or is done (`at`, UTC):
  - A run: `RUNNING`; `QUEUED`; `AFTER_RESEARCH` for a queued scoring run whose research is not finished; for a `HELD` run, `DAILY_CAP` when it is a research run that counts in `auto_run.daily_cap` and today's counted runs have reached the cap, otherwise `DAILY_BUDGET`. Both held reasons have `at` the next 00:00 UTC. `HELD` is for automatic runs only: a person's run is never held (Ed, 2026-12-21).
  - A first score: the checks of `auto_runs.start`, in their order (`auto_runs.waiting_reason`): `SWITCH_OFF`, `NO_MODEL`, `DAILY_CAP`, `DAILY_BUDGET`, else `NEXT_SCHEDULER_RUN`, with `at` the next hourly run.
  - Found sites: `QUEUED`. The check is its own message on the `RUNS` queue, right after the run; the scheduler queues it again 15 minutes after a cut-off delivery.
  - A logo: `NEXT_SCHEDULER_RUN`, `at` the next hourly run.
  - Uptime: `NEXT_CHECK`, `at` the first hourly run after the last check plus `uptime.hours_between_checks`, with `checks` and `window_days`.
  - Service proposals: `NEXT_SCHEDULER_RUN`, `at` the first hourly run 60 minutes after `proposals_due_at` (`scheduler.PROPOSALS_DUE`).
- **FR-003**: The Properties section of a company is complete when no item fills `PROPERTIES`: no research run of its properties is unfinished, no property waits for its first score (a found property is researched, and its research can find more sites), and every applied research run has had its found sites checked (Ed's question, 2026-12-21).
- **FR-004**: `GET /api/v1/companies/{id}/pending` answers the items and their `total`, primary property first, then by kind in the order of `PENDING_KIND`, the newest run first. An empty list means nothing is on its way. 404 for an unknown company.
- **FR-005**: The company list carries `pending`, the number of items of each company, and takes the filter `pending` with the codes `PENDING` and `NOT_PENDING` (SRT domain `PENDING_STATE`, Ed's names), counted in `GET /api/v1/companies/facets` as every coded filter is. Both are the same rule in SQL (`pending.PENDING_COUNT`), and a test holds the list's count equal to the route's total.
- **FR-006**: The codes are rows of `srt`, added by migration `0087`, so a screen reads their labels and descriptions as data (Ed, 2026-12-21). No column holds them, so each domain is marked in the migration with `-- SRT domain of an answer: X`; `check_schemas.py` accepts a domain with no trigger only when it is marked so, and fails when a column holds a marked domain (Ed chose this over leaving the codes in the API document alone).

## The action of each endpoint

| Endpoint | Action |
| --- | --- |
| `GET /api/v1/companies/{id}/pending` (new) | `READ` |
| `GET /api/v1/companies` (takes `pending`, answers `pending`) | `READ` |
| `GET /api/v1/companies/facets` (answers `pending`) | `READ` |

## How this breaks (design for failure)

| Question | Answer |
| --- | --- |
| A job's condition changes later | Each kind reads the job's own condition (`auto_runs.WAITING`, `logos.LOGO_IS_DUE`, `uptime.MEASURED`), so the two change together. |
| The work finishes between the read and the screen | The next read leaves it out. Nothing is stored, so nothing is left behind. |
| A page of 100 companies | Six counts for each row, each on an indexed key of the company's properties. |
| A property whose website `pages.site_url` cannot read (`localhost`) | Its uptime stays pending: the checker skips it, as it does today (the shortcut in `uptime.UPTIME_SCAN`). The `SITE_CHECK` rules block reserved names and IP addresses, so such a website is rare. |
| A proposals job that has started | Its runs carry `proposals_start` and are pending with `PROPOSALS`; between its runs and its email, for the moments it applies and sends, nothing shows. |
| The uptime setting is missing | The fallback of `uptime.UPTIME_SETTINGS`, as the checker uses. |

## Readings made here, not asked

1. `RUNNING` work shows as pending: its data has not arrived. Rush (#371) acts only on `QUEUED` and `HELD` runs.
2. A comparison (`auto_apply` 0) is not pending: it changes no field of the company.
3. The fourth domain, `PENDING_FIELD`, names what each item fills, so a screen places "Pending" by data.
4. `NO_MODEL` and `AFTER_RESEARCH` are reasons of their own, so that no item says it waits for the next scheduler run when it does not.
5. A company that a test made never waits for a first score, because Carmen never starts one for it.
