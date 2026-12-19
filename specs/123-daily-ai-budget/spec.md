<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: A daily budget for every AI run

**Created**: 2026-12-19

**Status**: Built.

**Input**: Issue #335 (Ed, 2026-12-09), settled with Ed on 2026-12-19. This changes `specs/118-first-score-budget/spec.md` (FR-003, the budget of the first scores alone over a rolling 24 hours) and `specs/112-first-scores/spec.md` (FR-003, the cap over a rolling 24 hours). It changes UI spec 027 FR-010: a run a person starts is no longer refused at the budget.

## Decisions (Ed, 2026-12-19)

1. Every paid run counts: Carmen's own first scores, a person's runs, comparisons, and the proposals job.
2. The day begins at 00:00 UTC.
3. The cap of companies (`first_score.daily_cap`) stays, counted over the same day.
4. Nothing goes over the budget by itself: a run that would wait is held for the next day, and the day after, as long as it takes, never dropped.
5. A run starts only when today's spending plus its estimated cost fits.
6. A run a person starts (a button in the UI) always runs, and counts. Every other run waits.
7. Held runs start again in this order: a person's first, then the oldest.
8. Once research has started, its scoring run always finishes.
9. A held run waits with no time limit.
10. The rule is the same on the preview and in production (`specs/074-prev-like-prod/spec.md`).
11. A request that is not a person's and does not fit is answered 202, with the runs that wait and when the next day begins.
12. One email on each day that the limit is reached, with what waits, so a rising count is seen.
13. The setting is `ai.daily_budget_usd`, 2 US dollars, changed on the Settings screen like any setting.

## Requirements

- **FR-001**: The budget is the setting `ai.daily_budget_usd`, US dollars from 0 to 1000 (2 at first). It replaces `first_score.daily_budget_usd` (migration `0077`). Code keeps the fallback 2 for a missing setting.
- **FR-002**: Today's spending is what the runs that began today (by `started_at`, from 00:00 UTC) cost (`runs.RUN_COST`, now defined in `src/budget.py`), and the estimate of a run whose cost is not known yet. The stub costs nothing. A run that never began costs nothing.
- **FR-003**: The estimate of a run is the average cost of the last 20 successful runs of its model and kind, or else 0.35 for research and 0.02 for scoring (`specs/118-first-score-budget/spec.md`, FR-004). What a run commits is its estimate and those of the scoring runs that wait for it.
- **FR-004**: A run fits when today's spending, what the runs queued before it commit, and what it commits are within the budget (`budget.FITS`). A scoring run that waits for research that is queued or held is counted with that research.
- **FR-005**: A run never waits, and still counts, when a person started it (`requested_by`), when its model is the stub, or when it is a scoring run that was made before its research began (decision 8).
- **FR-006**: Every other run is checked in the statement that claims it (`runs.CLAIM`), so two deliveries at the same moment cannot both pass. A run that does not fit becomes `HELD` (SRT `RUN_STATUS`), with `held_at`, and its message is settled. Its waiting scoring runs stay `QUEUED`, and `stop_stuck_runs` leaves both alone.
- **FR-007**: A request to start runs that is not a person's (a service token) holds at once the runs that do not fit: they are not queued, and the answer (202) carries `held_run_ids` and `resume_at`, the next 00:00 UTC. For a person both are empty.
- **FR-008**: The scheduler's step `release_held` puts held runs back on the queue, a person's first and then the oldest, while each fits after the queued ones, and stops at the first that does not. The claim checks again. The answer of the scheduler counts them in `runs_released`.
- **FR-009**: The first scores start a company only while the research and its scoring fit (`budget.ROOM`, in the statement that starts the run). The cap counts the starts since 00:00 UTC. A company that waits has no run; the scheduler looks again every hour.
- **FR-010**: The proposals job checks the budget before each run it makes. When the day has no room it makes no run, sends no email, and waits: `agreement.proposals_due_at` is set, and the scheduler queues the job again (`queue_due_proposals`). A run of the job that another start overtook at its claim is ended as failed, "Not run: daily budget reached", and the job waits the same way.
- **FR-011**: The first time on a day that anything waits for the budget, one email of the kind `BUDGET_REACHED` goes to `digest.recipient`: what was spent of the budget, the held runs, the proposals jobs that wait, the companies with no score that were never researched, and when held runs start again. Its subject names the day, and `notification(...)` sends one a day.
- **FR-012**: The digest has the section "AI runs waiting for the daily budget". The Today screen's runs in progress include held runs.
- **FR-013**: `GET /api/v1/ai/budget` (`READ`) answers `date`, `budget_usd`, `spent_usd`, `reached`, `held_runs`, `waiting_proposals`, and `resume_at`, from the same sums that decide. The UI shows "Spent $x of $y today." from it.
- **FR-014**: The pipeline uses the stub, which is never held, so the smoke test pays nothing and sends no budget email. It checks that its stub runs are not held, and calls `GET /api/v1/ai/budget`.

## Actions

| Endpoint | Action |
|----------|--------|
| `GET /api/v1/ai/budget` | `READ` |
| `POST /api/v1/companies/{company_id}/runs`, `POST .../runs/research-and-score` | `WRITE`, as before; the answer adds `held_run_ids` and `resume_at` |
| `POST /api/v1/scheduler/run` | as before; the answer adds `runs_released` |

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| Two runs are claimed at the same moment near the limit | The check is in the claim's own statement: one fits, the other is held |
| A run costs more than its estimate | The day can end a few cents past the budget; the next run that does not fit waits |
| Many held runs and little room | The step starts the oldest that fit and stops; the rest wait for the next hour or day |
| A held run's message is delivered again | The run is not `QUEUED`, so the delivery skips it |
| The queue refuses a released run | It is held again and tried at the next hour |
| The setting is changed while runs wait | The next claim or hourly step reads the new amount |
| Midnight UTC passes | Runs that began yesterday no longer count; the next hourly step starts what fits |
| The email cannot be sent | Nothing waits on it; the runs are held all the same and the digest names unsent messages |

## Success Criteria

- **SC-001**: `./test-unit.sh` passes, with the cases of `tests/test_handlers.py` `DailyBudget` and `FirstScores` on the real schema.
- **SC-002**: The smoke test passes on the preview: the claim and the budget sums run on D1.
