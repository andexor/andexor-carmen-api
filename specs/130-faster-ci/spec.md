<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Faster CI runs

**Feature Branch**: `claude/project-thread-527squ`

**Created**: 2026-12-21

**Status**: Implemented.

**Input**: Issue #377. A change went through the pipeline twice, about 7.5 minutes on its pull request and about 8.5 on `main` (15 runs of 2026-12-21). Of a run, 2 to 3 minutes were the unit tests and 3 min 45 s the smoke test.

## Decisions (Ed, 2026-12-21)

1. The unit tests share one built database and run on all processors. No test is dropped.
2. `main` does not test again the files that the pull request's check passed on.
3. The fixed waits are shorter.
4. Not part of this: running the smoke test in parallel lanes, which is decided once the new timings are known.

## Requirements

- **FR-001**: `gen_models.database` runs the migrations once for each process and set of files, and gives every caller a copy of its own. No test sees what another wrote.
- **FR-002**: `test-unit.sh` runs the schema checks, the type check, and two sets of unit test files at the same time, shows the output of each, and fails when any of them failed. Every test file is in exactly one set. With arguments it runs only the unit tests they name.
- **FR-003**: The generated requests (`specs/079-schemathesis/spec.md`) are split over the processors, each operation in exactly one part. What they must reach is counted over all parts, as before, and the number of examples is unchanged.
- **FR-004**: On a push to `main`, `tools/tested.sh` decides whether the files were tested. They were when the commit merges one branch that held all of `main`, the merge changed no file, every pull request of the branch's last commit is for `main`, and the newest CI run of that commit for a pull request succeeded. The job `Preview and smoke test` is then skipped, and production is migrated and deployed. In every other case, a failed look-up among them, the run on `main` tests in full.
- **FR-005**: A pull request always runs the job `Preview and smoke test`. GitHub counts a skipped required check as passed, so a unit test holds the condition.
- **FR-006**: `health.sh` asks once a second instead of every 3 seconds. A new version still has to answer 5 times in a row, and has 180 tries, so at least the time it had.

## What follows from it

After a merge that is not tested again, the preview keeps the code of the last pull request that was checked, which has the same files as `main` unless another pull request was checked since. A push to `main` no longer deploys the preview in that case.

## Endpoints

No endpoint is added, and no action changes.
