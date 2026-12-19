<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Jev is called at the U.S. endpoint only

**Created**: 2026-12-19

**Status**: Built.

**Input**: Ed, 2026-12-19: configure Jev to always use the U.S. endpoint only, not the generic API endpoint, by TypeSafe's announcement of regional endpoints (`https://docs.typesafe.ai/api/regional-endpoints`).

## What TypeSafe offers

| Endpoint | Where a request is processed | Price |
|----------|------------------------------|-------|
| `api.typesafe.ai` (the generic one, used until now) | A region picked by the caller's location and the load; two requests may go to two regions | The list price |
| `api.us.typesafe.ai` | The United States only | 1.1 times the list price |

The path, the body, and the key are the same on both.

## Requirements

- **FR-001**: Every request to TypeSafe goes to `https://api.us.typesafe.ai/v1/systemone` (`ai.TYPESAFE_URL`). The generic endpoint is never called and there is no fallback to it: a failure of the U.S. endpoint fails the run, as every provider error does. A unit test fails for any other address, and for the generic host anywhere in `src/ai.py`.
- **FR-002**: Jev's stored list price is the price of the U.S. endpoint: the list price of $0.042 for one million input tokens times 1.1, output free. The migration writes it as that product (`ROUND(0.042 * 1.1, 6)`), never as a typed result (Ed, 2026-12-19). Migration `0074` stored it as a number and had reached the preview, so it is kept and migration `0075` writes the product in its place; a later change of the multiplier or the list price is written the same way. A run's cost, the first-score budget (`specs/118-first-score-budget/spec.md`), and every list of costs read it from the row, so nothing else changes.
- **FR-003**: This keeps the material Carmen sends Jev (company facts and research reports) in the United States, as constitution principle XII keeps what Carmen stores (`specs/103-us-jurisdiction/spec.md`). Nothing differs between the preview and production.
- **FR-004**: No endpoint, setting, or secret changes. `jev-1.14.0` is still the newest numbered version on `https://docs.typesafe.ai/models.md` (`specs/027-pin-jev-version/spec.md`).

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| The U.S. endpoint is down or refuses the key | The run fails with the provider's status, as before; nothing is sent to the generic endpoint |
| TypeSafe changes the U.S. price multiplier | Costs are understated or overstated until a migration sets the new price |
| A newer Jev version is pinned later | The migration that adds it sets the U.S. price |

## Success Criteria

- **SC-001**: `./test-unit.sh` passes, with the test of FR-001.
- **SC-002**: `./test-ai.sh run <Jev id> --research <model id>` on the preview succeeds and its cost uses the new price.
