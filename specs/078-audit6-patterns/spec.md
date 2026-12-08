<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Sixth audit, fixed by pattern

**Feature Branch**: `179-audit6-patterns`

**Created**: 2026-12-03

**Status**: Implemented.

**Input**: Issue #179. A Ponytail audit of the whole repo. Every finding is fixed by its pattern, and each pattern gets a rule and a test. This spec changes `specs/025-service-proposals/spec.md`, `specs/036-proposals-once/spec.md`, `specs/054-rescore-no-retry/spec.md`, and `specs/077-audit5-classes/spec.md`.

## Requirements

### Queued work is claimed, and is named by what it is

- **FR-001**: A proposals job claims its start in `job_claim` before it does anything. While one delivery holds a start, another does nothing. A repeated delivery of the same start takes it over, and so does any job after 16 minutes. A fresh or a chosen start is carried out once.
- **FR-002**: The record of a proposals email holds its start (`notification.start_at`), and a start records one email of its kind. A run made by a job holds its start (`ai_run.proposals_start`), and a fresh job uses only the runs of its own start. Nothing decides from a time alone whose email or run it is.
- **FR-003**: One rescore job works at a time. A forced job that finds it working marks the claim, and the working job queues the work again when a newer request waits. A claim that no job finished within 20 minutes counts as a failed rescoring (spec 054: no retry).
- **FR-003a**: A recompute that a person asks for is carried out. It marks a working job's claim in the claim's own transaction, and that job queues it also when it fails. It runs after a cut-off job is recorded as failed. A repeated delivery of its message is no new request.\n- **FR-004**: A second message for a run that is being worked on does nothing. Only a repeated delivery of a message ends the run as interrupted.
- **FR-005**: A chosen proposals email says so when another result was applied instead of the chosen one.

### A delete holds all that it records

- **FR-006**: A delete is written only while every field of the record is as read, also a fact's key, a deal's name and primary contact, and a record with no company.
- **FR-007**: Whether an approved renewal closed a task is decided by the write.

### Input and replies are bounded

- **FR-008**: Text in a body is at most 100,000 bytes (`specs/115-audit7/spec.md`). A year is from 1000 to 2999.
- **FR-009**: An import row with more values than the file has headers is refused, and its company and contact values meet the bounds of every other door.
- **FR-010**: A provider's reply is a result only when its stop reason is known to mean a complete answer (`end_turn`, `stop_sequence`, `pause_turn`; `stop` for Workers AI). A Jev reply with no readable judgment fails the run, and a pick with an unreadable chance is not made. A fact's source is a web address or empty.
- **FR-011**: Company text in a research prompt is one line a value.

### One rule on every path

- **FR-012**: A terminated agreement always has `terminated_at`, on create and on edit.
- **FR-013**: An agreement is never its own ancestor; the database holds this.
- **FR-014**: A model has only the capabilities its adapter has.
- **FR-014a**: Migration 0050 clears a capability that a stored model's adapter does not have.\n- **FR-014b**: An edit whose changes come to nothing writes no log line and no timeline entry.\n- **FR-015**: The API document names 409 for every write and 413 for an upload.

### The runtime's limits

- **FR-016**: At most 6 uptime checks are under way at once.
- **FR-017**: The digest names up to 500 unsent messages.

### What reaches production is what was tested

- **FR-018**: Before every deploy `tools/vendor.sh` makes pywrangler's lock file from `uv.lock` and fails when a version differs. The pipeline installs with `uv sync --locked`.
- **FR-019**: A deploy by hand checks again, after the preview's smoke test, that it holds the current `main` with no local changes. Neither pipeline job loses a waiting run to a newer one. The Cloudflare token is given only to the steps that deploy, and the scripts that install packages drop it.
- **FR-020**: A smoke test failure is always written to stderr, a wait for a run ends with a check of its status, and a scheduler call is checked for failed steps. A smoke test that stops halfway switches the stub model off. A local database that could not be built is removed. A smoke test call whose TLS handshake fails is made again, up to 3 times; no other failure is.
- **FR-021**: The handler tests run on the schema with its triggers.

## Not changed

An agreement that is created already completed starts no proposals job: it records work of the past (spec 025 speaks of the edit that completes one).

## Endpoints

No endpoint is added, and no action changes.
