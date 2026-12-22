<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: A short smoke test for pull requests

**Created**: 2026-12-22

**Status**: Built.

**Input**: Issue #426. Ed, 2026-12-22: "if you are running unit tests or smoke tests locally before pushing a PR, then a smoke test in CI should be very minimal." The full smoke test makes over 400 calls and waits for six rescorings; it took 8.7 minutes on the latest run of that day. In the 200 runs before it, no failure of the smoke test was found that led to a fix of the app's code: five were fixed in the smoke test itself, and two waited for a rescoring. This spec builds on `specs/142-skip-smoke-for-text/spec.md`.

## Decisions (Ed, 2026-12-22)

1. A pull request gets a short smoke test. The full one runs every night, and for a change of migrations, configuration, or dependencies.
2. The risk is accepted: a fault that only the full smoke test finds can reach production before the night's run finds it.

## Requirements

- **FR-001**: `./deploy-prev.sh --short` migrates and deploys the preview as before, then makes one pass through each part that only the deployed Worker has: Cloudflare Access with and without credentials, a write from another site, D1 (a batch, triggers, a unique index, a foreign key, a search), a file to R2 and back, a stub research run with its scoring run through the queue, one rescoring, the time zone data, and one scheduler run. Its answers are compared with the specification, but not every route is called.
- **FR-002**: The short one is enough when only `src/`, `tests/`, and text differ (`tools/changed.sh`). Every other file asks for the full one, a file of a new kind and `deploy-prev.sh` itself among them.
- **FR-003**: On a push to `main` that is tested again, the difference is the one with what production runs.
- **FR-004**: The full smoke test runs every night at 08:23 UTC on `main`, and by hand from the Actions page (`workflow_dispatch`). Neither deploys production.
- **FR-005**: A night's run that fails opens an issue assigned to Ed, or adds a comment to the one that is open.
- **FR-006**: While an open pull request with a migration has put the preview database ahead of `main`, the night's run tests nothing and says so in a notice. The check of that pull request ran the full smoke test.
- **FR-007**: `deploy-prod.sh`, the production deploy by hand, runs the full one.
- **FR-008**: The full smoke test starts with the steps of the short one, so a change of those steps is run by the pull request that makes it. What the short one covers is not done twice: the full one waits for as many rescorings as before.

## How does this break?

- **A route's answer no longer fits its model**: the generated requests of the unit tests (`specs/079-schemathesis/spec.md`) compare it before the push, and the night's run compares it on the preview.
- **A short run stops halfway**: the stub model is switched off by the same exit step as in the full one.
- **The night's run meets a pull request's run**: they take turns on the preview, as all runs do.

## Endpoints

No endpoint is added, and no action changes.
