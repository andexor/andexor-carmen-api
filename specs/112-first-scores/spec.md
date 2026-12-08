<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: A company with no score is researched and scored by Carmen itself

**Feature Branch**: `232-score-unscored-companies-by-themselves-with-a-daily-cap`

**Created**: 2026-12-08

**Status**: Built, not yet run on the preview.

**Input**: Issue #232 (Ed, 2026-12-05): an unscored company does not appear on the Fit and Need grid, and its score should be pending, so that it is there a few minutes later.

This amends the PRD, which lists automatic and bulk AI runs as out of scope (Part II, the AI runs of `specs/009-ai-runs/spec.md`): until now a run started only when a person asked. It builds on `specs/073-no-approval/spec.md` (a result is applied with no approval) and `specs/074-prev-like-prod/spec.md` (the preview works as production does; only the pipeline skips paid models).

## The rule

**A company with no score is researched and scored by Carmen itself, once.** The runs use the default models and cost money, so a setting caps how many companies are started in any 24 hours, and another switches the starts off.

## What changes

- **FR-001**: A company is started by itself when it has no score (no Fit and no Need), is not archived, is not `DISQUALIFIED`, carries no pipeline mark, and has no AI run of any kind. A company with no website waits while the research model cannot search the web: its run would find nothing. A company at a name that belongs to nobody is never started (Ed, 2026-12-08): a name that ends in `.example`, `.invalid`, `.test`, `.localhost`, or `.local`, the sites `example.com`, `example.net`, and `example.org` with every name under them, and an address in numbers. Tests and nonsense in a form use such names. So a company is started once in its life: a failed run is not started again, and a company that a person already ran is left to that person.
- **FR-002**: A start is one research run with the mark `ai_run.by_first_score`, one scoring run that waits for it, and one timeline entry, in one batch. Both runs have `auto_apply`, so the facts are accepted and the scores applied as for a person's run of one model. The research model is the first usable one by the setting `ai.default_research_model`, and the scoring model the one a person's research gets (`runs.automatic_scorers`). No run is started when no model can do a part.
- **FR-003**: Three settings. `first_score.auto` (`ON` or `OFF`, default `ON`) switches the starts off. `first_score.daily_cap` (0 to 1000, default 25) is the most companies started in any 24 hours; 0 starts none. `first_score.per_run` (1 to 25, default 5) is the most that one run of the scheduler starts.
- **FR-004**: Two doors start it, with one function (`first_scores.start`). When a company is made by `POST /api/v1/companies` or by a lead (`create_lead`), that one company is started at once. The scheduler's new step `first_scores` starts the companies that wait, the newest first: those of an import, those that came while the cap was reached or the switch was off, and those whose start failed before any run was stored. Its answer counts them in `first_scores`.
- **FR-005**: The company is stored whatever happens to its start. A start that fails is logged, and the scheduler looks at the company again.
- **FR-006**: Each start decides in its own statement that the company is still eligible and that the starts of the last 24 hours are under the cap. A unique index holds one such run for a company.
- **FR-007**: A company carries `pipeline_test` when a test made it. The mark is given when the company is made (`POST /api/v1/companies`, a lead, an import, which hands it to each of its companies), is accepted in the preview only (400 elsewhere), and never changes. Carmen starts nothing for such a company by itself.
- **FR-008**: The pipeline tries the path with the stub: `pipeline_first_score` with `pipeline_test` on `POST /api/v1/companies` starts that company's first score at once with the stub models, which cost nothing, whatever the switch and the cap say. The scheduler's run with `pipeline=true` starts none.
- **FR-009**: Every call of a script that makes a company, a lead, or an import carries `pipeline_test`. A unit test reads the scripts and fails for one that does not.
- **FR-010**: The companies that exist when the migration runs get the pipeline mark. Production holds none. The preview holds what tests and the smoke test made, which cannot be told apart, and nothing is paid for them. A person can still start a run for any of them.

## The action of each endpoint

| Endpoint | Action |
| --- | --- |
| `POST /api/v1/companies` (now with `pipeline_test` and `pipeline_first_score`) | `WRITE` |
| `POST /api/v1/machine/leads` (now with `pipeline_test`) | `MACHINE` |
| `POST /api/v1/imports` (now with `pipeline_test`) | `WRITE` |
| `POST /api/v1/scheduler/run` (its answer adds `first_scores`) | `MANAGE` |

## How this breaks (design for failure)

| Question | Answer |
| --- | --- |
| Two starts for one company at the same moment (a create and the scheduler, two scheduler runs) | The start is one `INSERT ... SELECT` that needs the company to have no run. The first wins; the second inserts nothing, and with it no scoring run, no entry, and no message. The unique index is the last line (tested). |
| A person starts a run between the read and the write | The statement finds the person's run and starts nothing (tested). |
| Two starts at once at the last place under the cap | The count is in the statement that inserts, so one is started (tested). |
| A start stops after the batch and before the queue | The runs are stored as `QUEUED` and never sent. The scheduler's step `stop_stuck_runs` fails them after `ai.run.stuck_minutes`, with its timeline entry. They are not started again; a person can start a run. |
| The queue refuses a message | The runs it did not take are failed at once ("The run could not be queued"), with the scoring runs that wait for them, and the error is logged. A run that was sent before the failure is left to its delivery, because its research may be under way and paid for. A person's start of several runs (`runs.store_and_queue`) failed every run of the request before; it now does the same (`runs.fail_unqueued`). |
| The database fails when a company is made | The company is answered as made. The start is logged as failed and stored nothing, so the scheduler starts the company later. |
| A message is delivered twice | A run is claimed in one statement by `process_run`, as every run. |
| An import of 2000 rows | Nothing is started by the import itself. The scheduler starts at most `first_score.per_run` an hour and never more than the cap in 24 hours; the rest wait. |
| The cap is lowered, or the switch turned off, while runs are queued | Runs that are stored go on. Nothing new is started. |
| A company is deleted | Its runs go with it, so they no longer count against the cap. Only an admin deletes a company, and the undo of an import keeps a company that has a run. |
| The default research model is disabled | The next usable model in the catalog's order is taken, as the proposals job does. With none, nothing is started and the log says so. |
| The research finds nothing, or a run fails | The run is failed with its reason on the timeline, as every run. The company stays unscored and is not started again. |
| A test forgets the pipeline mark | A paid run would follow. The unit test of FR-009 fails for every script call without it; the cap bounds what a mistake elsewhere can cost in a day. |
| The preview's hourly scheduler runs during the smoke test | It starts only companies without the mark, and the smoke test makes none. The smoke test's own company asks for its start when it is made, so no scheduler run is needed, and the step checks what is stored. |
| A public form sends leads (the contact form of the website, over a Service Binding) | A lead is started at the door (Ed, 2026-12-08). A lead at a name that belongs to nobody is not: the form's own test posts `test-NNNNN.example.com`, so it costs nothing and needs no change. Spam with a real-looking website is a paid start and takes a place under the cap; the cap bounds the cost of a day, and Turnstile on the form may follow later. |
| The digest is sent by hand (`./test-digest.sh`) | That call is a real scheduler run, so it starts first scores as the hourly run does. The script's header says so. |
| Hostile or wrong input | `pipeline_test` and `pipeline_first_score` that are not true or false, either of them outside the preview, and `pipeline_first_score` without `pipeline_test`: 400. The settings are bounded (`records.setting_problem`). |
| What does the person see, and what does the log say | The timeline entry "Carmen started research by ... and scoring by ... by itself, because the company has no score.", then the entries of the runs. The log event `carmen_first_score` says what was started, and `carmen_error` with the step `first_score` names the company whose start failed. |

## What it costs

Each start is one research run and one scoring run with real models. With the default cap, at most 25 companies are started in 24 hours. Nothing is paid for a company with the pipeline mark, and the pipeline's own start uses the stub.

## Decisions made here that Ed can change

1. The switch is `ON` and the cap is 25 companies in 24 hours from the first deploy. Both are settings.
2. The day of the cap is the last 24 hours, not a calendar day, so no time zone decides it.
3. The companies that exist on the preview are marked as test data and are not started (FR-010). The issue proposed to start today's unscored companies gradually; in production there are none, and on the preview they are leftovers of tests.
4. A company with no website is started too, when the research model searches the web: such a model can research a name.
5. A company that a person has already run, also with a failed run, is not started.
6. "No score" is the rule, not "new": a company that never had a run is started also when its answers are cleared later, or when it is unarchived or leaves `DISQUALIFIED` with no score.
7. A lead is started at the door, as a company a person makes, whatever its source (Ed, 2026-12-08).
8. A deleted company no longer counts against the cap, because its runs go with it. Only an admin deletes a company.

## Success Criteria

- **SC-001**: A test starts two companies and finds for each a research run with the mark, a scoring run that waits, one timeline entry, and one queue message; a second start finds nothing to do.
- **SC-002**: Tests hold the cap, the switch, the limit of one scheduler run, and every reason a company is left alone, with a change that arrives between the read and the write.
- **SC-003**: The unit test of FR-009 fails for a script call that makes a company without the mark.
- **SC-004**: The smoke test makes a marked company that asks for its first score and finds, on the preview, one stub research run with the mark and its scoring run, both succeeded and the result applied.
