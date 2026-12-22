<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: No smoke test when only text changes

**Feature Branch**: `claude/project-thread-0s8n71`

**Created**: 2026-12-22

**Status**: Built.

**Input**: Issue #425. Ed, 2026-12-22: "Why does CI run a smoke test on every PR, even if only a text file changes? Can we make it smarter to skip smoke tests when there are no code changes?" A run took 7 to 11 minutes that day, and runs wait for one another because they share one preview. This spec replaces FR-005 of `specs/130-faster-ci/spec.md`. The short smoke test is issue #426.

## Decisions (Ed, 2026-12-22)

1. A pull request that changes text alone runs the unit tests and no smoke test. They still run because they read `README.md`, `MANUAL-TASKS.md`, and the diagrams in `doc/uml/`.
2. The list names what is text, and everything else is code. A path that is missing from it costs a few minutes. A path missing from a list of code would let untested code pass.

## Requirements

- **FR-001**: Text is a `.md` or `.adoc` file in the root folder, everything in `specs/`, `doc/`, `reports/`, and `.specify/`, and the files `LICENSE`, `NOTICE`, `DCO`, and `prompt.txt` (`tools/changed.sh`). A renamed file counts under both names. Every other file is code: the prompts (`src/prompts/*.md`), the email templates, everything in `db/`, `wrangler.jsonc`, and the lock files among them.
- **FR-002**: `tools/plan.sh` decides which tests run and whether production is deployed. Whatever it cannot find out, a failed lookup among them, means every test and a deploy.
- **FR-003**: A pull request is compared with `main`, also when it is for another branch, which may become one for `main` later.
- **FR-004**: A push to `main` is compared with the commit that production runs, the newest deployment to production when it succeeded. When only text differs, the unit tests run and nothing is deployed. It is not compared with `main` before the merge: that commit may have failed to deploy, or may still be waiting, and its code would then never reach production.
- **FR-005**: The check of a pull request with text alone does not count as a test of the code on `main` (`tools/tested.sh`).
- **FR-006**: The unit tests are a job of their own, which does not wait for the preview. The preview is migrated only after they pass, because a migration is final once the preview database holds it.
- **FR-007**: The required check keeps its name, `Preview and smoke test`. It is a job that always runs and passes only when everything that the plan asked for has passed. GitHub counts a skipped required check as passed, so no other job may carry that name. The ruleset on GitHub does not change.

## How does this break?

- **A code merge and a text merge a moment apart**: production's newest deployment is not finished or is older than the code, so the text merge tests in full and deploys the code.
- **The unit tests fail**: the smoke test is skipped, and the required check fails.
- **The plan fails**: every test runs, and production is deployed when they pass.
- **A file of a new kind**: it is code until it is on the list.

## Endpoints

No endpoint is added, and no action changes.
