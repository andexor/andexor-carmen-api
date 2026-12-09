<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: A dollar budget for the first scores

**Created**: 2026-12-09

**Status**: Built (#280).

**Input**: Ed, 2026-12-08: a limit in dollars matters more than a number of companies. Decided 2026-12-09: 10 US dollars a day, and the cap of companies stays beside it (`specs/112-first-scores/spec.md`).

## Requirements

- **FR-001**: A run's cost is computed in one place (`runs.RUN_COST`) from its input and output tokens and web searches and the list prices on its model's row. `ai_model.search_usd_per_thousand` is the price of searches: 10 for Claude. `GET`, `POST`, and `PATCH /api/v1/ai/models` carry it as they carry the other prices.
- **FR-002**: Every run in an answer carries `cost_usd`: `GET /api/v1/companies/{company_id}/runs` and `GET /api/v1/runs/{run_id}` (`READ`), `PATCH /api/v1/runs/{run_id}` (`WRITE`). Null when it cannot be known.
- **FR-003**: No company is started once the first scores of the last 24 hours cost the setting `first_score.daily_budget_usd` (10) or more. The statement that starts a run decides it. The last company started may take the total a little past the budget. 0 starts nothing.
- **FR-004**: A run whose cost is not known counts as the average of the last 20 successful runs of the model that is about to be used, of its kind, or else 0.35 (research) and 0.02 (scoring). A run that ended without ever beginning counts as 0.
- **FR-005**: The cap `first_score.daily_cap` holds as before. Whichever is reached first stops new starts.

## Prices

Read from the providers on 2026-12-09: Claude bills 10 US dollars for 1,000 searches and not for a failed one; Jev bills input tokens alone (0.042 a million), which its row already says.

## Limits

The budget covers the first scores alone: a run a person starts, and the proposals job, are not held by it. A model with a higher price for long prompts is priced at its lower price.
