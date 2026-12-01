# Feature Specification: The smoke test does not depend on which scheduler run did the work

**Feature Branch**: `173-smoke-scheduler-race`

**Created**: 2026-12-01

**Status**: Implemented

**Input**: Issue #173. Ed, 2026-12-01: "Yes, go ahead and fix them all."

## What was wrong

The preview's hourly scheduler run (the Cron Trigger) works on the same data as the smoke test. On 2026-12-01 the run of 16:00 UTC made the test's renewal alert two seconds before the test's own run returned. The test required its own run to count at least one alert, so the check on `main` failed and the production deploy was skipped. Carmen behaved correctly: one alert, stubbed.

The same shape was in the counts of ended agreements (`expired`, `completed`), in the count of queued rescore jobs (`rescored`), and in a step that expected a new company to have no uptime check yet.

A scheduled uptime check is not affected: a run does not reserve a site, so a test's run that meets a site another run is still checking checks it too, and a check is stored before that run returns.

## Requirements

- **FR-001**: A smoke test step checks what is stored (the agreement's status, the notification, the cleared rescore request, the uptime checks), never what its own scheduler run counted. A count of 0 may be expected, because another run cannot add to it.
- **FR-002**: When a scheduler run returns, the records of its work are stored, whichever run made them. An alert's email may still be on its way from the other run, so the step waits while the alert is `QUEUED`.
- **FR-003**: No step expects that scheduler work has not been done yet.
- **FR-004**: A unit test fails for a smoke test that reads a count of a scheduler run's answer other than an expected 0. It takes the names of the counts from the contract, so a new count is covered.

## A unit test with the same weakness

The first check of the pull request failed in a unit test of `specs/073-no-approval/spec.md`: 2 emails where 1 was expected. The test's helper gave every delivery a new start moment, so its "delivered again" was a second start, and it passed only when both fell within one second. The application was right: a repeated delivery carries the same message.

- **FR-005**: A unit test that delivers a message again delivers the same message. The helper makes no start moment and fails for a message without one.

The hourly run and the application are not changed.

## How this breaks

| What goes wrong | What is done |
| --- | --- |
| The hourly run does the work before the test's run | FR-001; tried on the preview with one more run made just before the test's own |
| The hourly run is still sending the alert | FR-002 |
| The hourly run checks the new site before the first uptime step | FR-003 |
| A new step reads a count again | FR-004; the rule in `CLAUDE.md` |
| The hourly run sends a real email or pays a model for the test's data | It cannot: the job reads `pipeline_test` from the data (`specs/074-prev-like-prod/spec.md`) |
