<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Offerings and their questions are maintained through the API

**Created**: 2026-12-09

**Status**: Built (#287).

**Input**: Until now only a migration could change an offering or its questions (`specs/114-offerings/spec.md`).

## Requirements

- **FR-001**: `POST /api/v1/services/{service_id}/offerings` (`MANAGE`) makes an offering with a `name`, and optionally a `description`, `offered`, `sort_order`, and `active`. 201 with the offering; 400 with no name; 404 for no such service; 409 for a name another offering has.
- **FR-002**: `PATCH /api/v1/offerings/{offering_id}` (`MANAGE`) changes those fields. 404 for no such offering. An offering is retired with `active` 0, never deleted, and never moved to another service.
- **FR-003**: A rubric question carries `offering_ids`, read by `GET /api/v1/rubric` (`READ`) and written by `POST /api/v1/rubric` and `PATCH /api/v1/rubric/{criterion_id}` (`MANAGE`), replacing the ones it had, at most 40. A new link is taken only for an offering of a service the question is about after the same request; anything else is 400 and nothing is written. A link the question has already is accepted as it is, also while it counts for nothing.
- **FR-004**: A change of an offering's `active` or of a question's offerings asks for a rescoring in the same batch. A new offering, a name, a description, `offered`, and the order ask for none.
- **FR-005**: An edit is recorded in the Worker log and is written only while the fields it changes still hold what it read.

## What can go wrong

- Two people edit one offering: the later one reads again and its entry names what it replaced.
- Two offerings get one name at the same moment: the database refuses the second (409).
- A question loses a service while a link for it is added: the database checks the link inside the batch.

## Not here

The screen is `andexor-carmen-ui`'s.
