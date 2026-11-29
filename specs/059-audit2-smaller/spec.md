<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Second audit, the smaller findings

**Feature Branch**: `134-audit2-smaller`

**Created**: 2026-11-29

**Status**: Implemented, and live on the preview.

**Input**: Issue #134. The audit of 2026-11-29 left eleven smaller findings out of its twenty. On 2026-11-29 Ed asked for them to be fixed, and for the limit of `specs/058-audit2-stuck-runs/spec.md` to become a setting. Nine are fixed here. Two wait for Ed's decision: a renewal date that drifts off the end of the month, and the old value in a change log sentence when two people edit one record at the same moment. Where this spec and an earlier document differ, this spec governs.

## User Scenarios and Testing

### User Story 1 - Rare cases under two writers (Priority: P3)

**Independent Test**: The unit tests `test_a_failure_that_another_job_counted_is_reported_once` and `test_a_deleted_company_with_no_mark_counts_as_changed`.

**Acceptance Scenarios**:

1. **Given** an agreement that was terminated after a renewal approval read it,\
   **When** the approval is stored,\
   **Then** nothing changes, the answer is 409, and the Worker log holds a second line that says the renewal was not approved after all.
2. **Given** two rescore jobs that fail at the same moment,\
   **When** both record the failure,\
   **Then** one counts it and reports it; the other finds it counted and reports nothing.
3. **Given** two leads at the same moment for one existing company with no primary contact,\
   **When** the second is refused by the database,\
   **Then** it reads again and adds its contact as not primary; both leads succeed.
4. **Given** two scheduler runs at the same moment,\
   **When** both end the same agreement,\
   **Then** the agreement is ended once, with one timeline entry.
5. **Given** a company with no score mark that is deleted while the rescore job writes its batch,\
   **When** the batch is refused,\
   **Then** the job sees a change, not a failure, and reads again.

### User Story 2 - Small wrong results (Priority: P3)

**Independent Test**: The unit test `test_a_list_that_was_cut_says_so`.

**Acceptance Scenarios**:

1. **Given** 120 overdue tasks,\
   **When** the digest is made,\
   **Then** the list shows 50, its heading says "more than 50", and its last line says "and more".
2. **Given** an administrator removed a host from the setting `company.shared_hosts`,\
   **When** another service adds facts by that domain,\
   **Then** the company is found: `add_facts` reads the setting, as `create_lead` does.

### User Story 3 - The checks and scripts say more (Priority: P3)

**Independent Test**: The unit tests of `NeverCalledTest`, and `./preview-test.sh`.

**Acceptance Scenarios**:

1. **Given** a route that the smoke test never calls with success,\
   **When** the contract check runs,\
   **Then** it fails and names the route. A `DELETE` is left out, and so are the three routes in `NOT_CALLED`, each with its reason.
2. **Given** `cf` fails inside a pipe in `preview-create.sh` or `preview-delete.sh`,\
   **When** the script stops,\
   **Then** it prints the line and the command.
3. **Given** the pipeline installs the `cf` CLI,\
   **When** it runs,\
   **Then** it installs a fixed version, not the latest.

### User Story 4 - The limit for a stuck run is a setting (Priority: P3)

**Independent Test**: The unit test `test_the_scheduler_stops_runs_that_nothing_works_on`.

**Acceptance Scenarios**:

1. **Given** the setting `ai.run.stuck_minutes` holds 30,\
   **When** the scheduler runs,\
   **Then** runs older than 30 minutes are stopped.
2. **Given** no such setting, or a value that is not a whole number of at least 1,\
   **When** the scheduler runs,\
   **Then** the fallback of 60 minutes is used.

## Requirements

### Functional Requirements

- **FR-001**: The conditional writes of `approve_renewal` MUST also require `status = 'ACTIVE'`, and a refused approval MUST write a second Worker log line.
- **FR-002**: `rescore_failed` MUST count a failure with `UPDATE ... WHERE CAST(value AS INTEGER) < limit RETURNING key`, and report only when that write returned a row. When the write itself fails it still reports.
- **FR-003**: `create_lead` MUST read again and try once more after a conflict, for a new and for an existing company.
- **FR-004**: `add_facts` MUST derive the domain with `await shared_hosts(database)`.
- **FR-005**: The digest MUST read one row more than `DIGEST_ROWS` for each list, and `notify.digest_sections(lists, most)` MUST show `most` rows and say when there are more.
- **FR-006**: `end_agreements` MUST write the timeline entry and the new status only while the agreement is still `ACTIVE`.
- **FR-007**: `scores_moved` MUST count a company that is gone as changed, whatever its mark was.
- **FR-008**: `tools/contract_check.py` MUST fail for every operation that is not a `DELETE`, is not in `NOT_CALLED`, and was not called with a 2xx answer. The smoke test calls the edit of a service and of a rubric question with an unchanged value.
- **FR-009**: `preview-create.sh` and `preview-delete.sh` MUST print the line and the command when they stop on an error. The pipeline MUST install `cf` at a fixed version.
- **FR-010**: `stop_stuck_runs(env, settings)` MUST read its limit from the setting `ai.run.stuck_minutes`, with `STUCK_RUN_MINUTES` (60) as the fallback. `records.setting_problem` requires a whole number of at least 1. The setting itself is added by a migration in `andexor-carmen-main`.

### Endpoints

No endpoint is added or removed, and no action changes.

### Not in this feature

- A renewal date that drifts off the end of the month after several approvals. It needs a rule for which day to keep, which is Ed's decision.
- The old value in a change log sentence when two people edit one record at the same moment. It needs a check of the record's version on every edit, which is Ed's decision.
- Two uptime checks of one site in a day when two scheduler runs happen at the same moment.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes with the tests named above.
- **SC-002**: `./preview-test.sh` passes with the stricter contract check: 67 operations are compared.
