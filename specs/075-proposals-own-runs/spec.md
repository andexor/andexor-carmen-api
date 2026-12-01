# Feature Specification: A proposals job uses again only its own runs

**Feature Branch**: `170-proposals-own-runs`

**Created**: 2026-12-01

**Status**: Implemented

**Input**: Issue #170. Ed, 2026-12-01: "Fix the proposals job so it can't accidentally reuse comparison results." And: a comparison run may serve A/B testing, but a real proposal for a prospect or customer is not based on a comparison run.

This changes the reuse of `specs/036-proposals-once/spec.md`.

## What was wrong

A job used again the newest run of the company that one of its models had finished within `proposal.reuse_minutes`, whoever had made it. A comparison, or any other test run, could be applied to the company and become the base of a proposal, also by a job that started by itself.

## Requirements

- **FR-001** (migration 0046): `ai_run.by_proposals` is 1 for a run that a proposals job made, and 0 for every other run. Only the job sets it. A run's JSON has it.
- **FR-002**: A job uses again only a run with `by_proposals` 1. The condition is part of the statement that picks the run. No option is needed. An empty `requested_by` is no such mark: a run started with a service token, as `ai-test.sh` does, has none either.
- **FR-003**: As before, a job that is started or delivered twice inside `proposal.reuse_minutes` uses its own finished runs again and pays once, and `fresh=true` uses none.
- **FR-004**: The API document says it, on the `fresh` option and in "Testing without surprises".

## How this breaks

| What goes wrong | What is done |
| --- | --- |
| A comparison, a run with no requester, or a person's run is newer than the job's own | FR-002; unit test |
| A job is delivered twice | FR-003; unit test |
| A run made before this change | It has 0, so no job uses it again; at worst one job pays for new research |
| A person scores the job's research with another model | That scoring run has 0 and is not used |
| The migration is on the database before the new code | The old code ignores the column |

## Out of Scope

- A job that uses a result a person selects (`run_id`), and A/B test proposals. They are in the design of issue #167.

## Manual steps

None.
