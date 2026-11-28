<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Audit fixes 22 to 26

**Feature Branch**: `112-audit-fixes-22-26`

**Created**: 2026-11-28

**Status**: Implemented, and live on the preview.

**Input**: Issue #112. The audit of 2026-11-27 left six smaller findings out of its report, numbered 21 to 26 when Ed asked about them on 2026-11-28. Ed asked for all of them to be fixed. Finding 21 (a model's agreement rate) is not changed, by Ed's decision; see "Not in this feature". This spec changes `specs/003-activities-and-tasks/spec.md`, `specs/009-ai-runs/spec.md`, `specs/024-renewal-policy/spec.md`, and `specs/033-audit-fixes/spec.md`. Where this spec and an earlier document differ, this spec governs.

## Why

Each of the five is small, and each gets worse with more people and more regions. A renewal could be approved twice for one term. "Tomorrow" meant the day after tomorrow for anyone working in the evening west of Greenwich. Every scoring run paid a model for the questions of services that are no longer active. One business could be stored twice by writing its website with a dot at the end. And the queue handler, which must not raise, raised for a message it did not know.

## User Scenarios and Testing

### User Story 1 - A renewal is approved once (Priority: P2)

**Independent Test**: `./preview-test.sh` approves a renewal with no end date, with the agreement's end date, and a second time with that same date.

**Acceptance Scenarios**:

1. **Given** an active agreement that renews on approval and ends on 2027-06-30,\
   **When** its renewal is approved for the end date 2027-06-30,\
   **Then** the end date moves forward by one term, the change is recorded, and the alert's task is done, as before.
2. **Given** that renewal was approved,\
   **When** a second approval for 2027-06-30 arrives, from a second click or a second person,\
   **Then** it is answered 409, and the end date stays as the first approval left it.
3. **Given** an approval with no end date, or one that is not a date,\
   **When** it is sent,\
   **Then** it is answered 400.
4. **Given** two approvals for the same end date at the same moment,\
   **When** both are carried out,\
   **Then** one is answered 200 and one 409, and the timeline has one entry.

### User Story 2 - A date phrase means the person's day (Priority: P2)

**Independent Test**: The unit tests count "tomorrow" and "tomorrow at 3pm" from 8:30 pm in Atlanta. `./preview-test.sh` sets a task's due date to "tomorrow" and expects tomorrow in the zone of the setting.

**Acceptance Scenarios**:

1. **Given** the setting `digest.time_zone` is `America/New_York`, and it is 8:30 pm there on 28 November,\
   **When** a task's due date is sent as "tomorrow",\
   **Then** the due date is 29 November, though it is already 29 November in UTC.
2. **Given** the same moment,\
   **When** a timeline entry's time is sent as "tomorrow at 3pm",\
   **Then** it is stored as 2026-11-29T20:00:00Z: 3 pm in Atlanta, in UTC.
3. **Given** a date that is stated outright, such as `2026-12-01` or `12/1/2026`,\
   **When** it is sent,\
   **Then** it is stored as before, and the setting is not read.
4. **Given** the setting is missing, unknown, or cannot be read,\
   **When** a date phrase is sent,\
   **Then** it is counted in UTC, as before, and the request does not fail for it.

### User Story 3 - A retired service costs nothing (Priority: P3)

**Independent Test**: The unit tests give `scoring.in_use` a service that is not active and one that is not offered.

**Acceptance Scenarios**:

1. **Given** a service that is not active, with three questions,\
   **When** a scoring run starts,\
   **Then** the model is not asked those three questions, and no answer of the run is stored for them.
2. **Given** a service that is active and not offered,\
   **When** a scoring run starts,\
   **Then** its questions are asked as before: it is recorded, though it never counts toward Need.

### User Story 4 - A business is stored once (Priority: P3)

**Independent Test**: The unit tests give `records.derive_domain` a website with a dot at the end of its host.

**Acceptance Scenarios**:

1. **Given** a company with the website `acme.com`,\
   **When** a company with the website `acme.com.` is created,\
   **Then** it is answered 409 and names the first, as for any second company with the same domain.

### User Story 5 - The queue handler does not raise (Priority: P3)

**Independent Test**: The unit tests give the handler a message with a run, one whose failure could not be recorded, and four with no id.

**Acceptance Scenarios**:

1. **Given** a message that holds no `import_id`, no `proposal_agreement_id`, and no `run_id`,\
   **When** the queue delivers it,\
   **Then** the handler writes `carmen_queue_message_unknown` to the Worker log, acknowledges the message, and raises nothing.

### Edge Cases

- The time zone is one for the whole organization today: the setting that the digest uses. A zone for each person, contact, or company is a later feature, and will replace the setting here.
- A date filter in a query (`due_before`) is counted in the same zone as a date in a body.
- A fact's `observed_at`, a lead from another service, and a CSV import do not read the setting: a phrase there is counted in UTC, as before.
- A question of a retired service that was answered before stays stored. It counts for nothing, as before, and counts again when the service is made active.
- `GET /rubric` still lists the questions of a retired service, so that a manager can see and edit them.
- Neither database held a domain with a dot at its end, so no stored company changes.
- An approval may name its date in any form that a date may have. It is compared in ISO 8601 form.

## Requirements

### Functional Requirements

Renewal:

- **FR-001**: `POST /agreements/{agreement_id}/renewal` takes a body with `end_date`, the agreement's end date as the caller saw it (`contract.RenewalBody`). A missing date, or one that is not understood, is answered 400.
- **FR-002**: An approval whose `end_date` is not the agreement's end date is answered 409.
- **FR-003**: The timeline entry and the new end date are written only while the agreement still has the end date that was read, in one `batch`. An approval that changes no row is answered 409.

Date phrases:

- **FR-004**: `records.parse_moment`, `iso_date`, `iso_timestamp`, `iso`, and `clean` take a time zone. A phrase is counted from the current moment in that zone, and its answer is a moment in that zone, so a time in a phrase is local and is stored in UTC. With no zone, or an unknown one, a phrase is counted in UTC.
- **FR-005**: `records.is_phrase` says whether a text is a date phrase: a text that is not a date stated outright.
- **FR-006**: `phrase_zone(request, given)` in `src/app.py` answers the setting `digest.time_zone` when a field named `*_date`, `*_at`, or `*_before` holds a phrase, and none otherwise, so the setting is read only when it is needed. It never raises.
- **FR-007**: The endpoints that create or edit a timeline entry, a task, a deal, or an agreement pass that zone to `clean`. `GET /tasks` passes it for `due_before`.

Scoring:

- **FR-008**: `scoring.in_use(criteria, services)` answers the active questions without those of a service that is not active. A scoring run asks and answers only those.

Domains:

- **FR-009**: `records.derive_domain` takes the dots off the end of a host before anything else.

Queue:

- **FR-010**: The queue handler reads `run_id` the same safe way as the other two ids. A message with none of the three is logged as `carmen_queue_message_unknown` and acknowledged.

### Endpoints

None are added, and no action changes. `POST /agreements/{agreement_id}/renewal` (`WRITE`) now takes a body and may answer 400.

### Not in this feature

- Finding 21, a model's agreement rate. It is the share of a model's answers that equal the answers in effect, so an applied run counts its own answers. Comparing only with a person's answers would count only the answers a person changed, and would show the most-used model as the worst. Ed decided on 2026-11-28 to leave the number as it is: the share of a model's answers that still stand.
- A time zone for each person, contact, or company.

### What is not tested

- Two approvals at the same moment against a deployed Worker. The second, later approval is covered by the smoke test, and the condition on both writes is the same one.
- A scoring run on the preview with a retired service. The smoke test changes no service to inactive, because that would rescore every company of the preview; the choice of questions is covered by the unit tests.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes, with no type errors.
- **SC-002**: `./preview-test.sh` passes: an approval with no date is answered 400, a second approval for the same date 409, and a due date of "tomorrow" is tomorrow in the zone of the setting.
