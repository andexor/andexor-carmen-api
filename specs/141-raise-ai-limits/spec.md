<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Higher daily AI limits

**Created**: 2026-12-22

**Status**: Built.

**Input**: Ed, 2026-12-22: raise `ai.daily_budget_usd` to $10.00 and `auto_run.daily_cap` to 50, on the preview and in production, with a migration. This changes the first values in `specs/123-daily-ai-budget/spec.md` (decision 13, FR-001) and `specs/125-run-rules/spec.md` (FR-012).

## Requirements

- **FR-001**: Migration `0102` sets `ai.daily_budget_usd` from 2 to 10 and `auto_run.daily_cap` from 25 to 50. A value that a person changed stays, so a database that holds 10 and 50 already is not changed.
- **FR-002**: The fallbacks in the code for a missing setting stay 2 and 25 (`budget.DEFAULT_BUDGET`, `budget.DEFAULT_CAP`): the lower amount is the safe one when the setting cannot be read.
- **FR-003**: Both are changed again on the Settings screen, with no migration.

Every rule about what counts, what waits, and when a day begins stays as it is. No endpoint changes.

## Success Criteria

- **SC-001**: `./test-unit.sh` passes, with a test of the two values on the real schema.
- **SC-002**: After the merge, both databases hold 10 and 50.
