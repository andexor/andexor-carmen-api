<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Offerings under a service, each with its own Need

**Feature Branch**: `284-offerings-under-a-service-each-with-its-own-need`

**Created**: 2026-12-08

**Status**: Built, not yet run on the preview.

**Input**: Issue #284, the last part of #241: `specs/101-service-scores/spec.md`, FR-024 and FR-025, User Story 4. It follows `specs/110-service-scores/spec.md` (a score is always the score of one service).

This spec says what was built and where it differs from spec 101. Where the two differ, this one governs.

## The rule

**An offering is one thing that is sold under a service, and it has a Need of its own.** Its Fit is the Fit of its service: who a company is does not change from one offering to the next, what it needs does.

## What changes

- **FR-001**: The table `service_offering` holds an offering: `id` (a slug), `service_id`, `name` (unique), `description`, `offered`, `sort_order`, `active`. An offering stays under its service: triggers refuse to move it, by an update and by writing it again.
- **FR-002**: The table `rubric_criterion_offering` says which questions are about an offering. A link is made only for a question that is about the offering's service: a trigger refuses any other. It counts only while the question is about that service, which `scoring.score` decides. A question that loses the service keeps its links, and they count again when the service is put back, so a mistake in the rubric screen loses nothing. A link is added or removed, never changed.
- **FR-003**: The Need of an offering is 100 times the share of points not earned over the answered, scored `NEED` questions about it, and its confidence the weight answered over the weight of all of them: the formula of a service (`specs/110-service-scores/spec.md`, FR-003 and FR-004). An offering is scored once one of its questions has an answer that suits it. A retired offering, and an offering of a retired service, is not scored. A `FIT` question about an offering is no part of its Need.
- **FR-004**: It is arithmetic over the stored answers, in `scoring.score`, so nothing new is asked of a model.
- **FR-005**: The table `company_offering` holds the Need and the confidence of each scored offering of a company. `score_writes` writes it in the batch of the company's scores, under `score_token`, and removes the rows of an offering that is no longer scored. Nothing else writes it.
- **FR-006**: `GET /api/v1/companies/{id}/services` adds two fields to each service: `offerings`, the offerings of the service that have a Need, the highest Need first, each with `offering_id`, `name`, `description`, `offered`, `need_score`, `confidence`, and `reason`; and `other_offerings`, the number of the service's other active offerings. The reason is one line: the answer that shows the need most, with its question, made when the list is read.
- **FR-007**: `GET /api/v1/services/{service_id}/offerings` lists every offering of a service, in their order, with a `total`, also a retired one. 404 for an unknown service. `READ`.
- **FR-008**: No offering is added here. They come from the cards on the service pages, as a seed in a later migration, which also links their questions and asks for a rescoring. That pull request adds a smoke step that expects an offering with a Need: until then the preview holds none, and the smoke test checks the shape alone.

## Where this differs from spec 101

- **No route creates or changes an offering or its questions.** Spec 101 names none, and the seed is a migration. The routes follow when Ed wants to maintain offerings from the screen.
- **The scoring code, not the database alone, decides that a link counts.** Spec 101 named only the trigger that refuses a wrong link. A question can lose a service after its link was made; the link then waits and is ignored, and nothing is deleted that only a migration could make again.
- **An offering cannot be moved to another service.** Its questions are tied to the service it is under.
- **`company_offering.need_score` and `confidence` are never null:** a row exists only for an offering that is scored.
- **A run keeps no Need of an offering.** The scores of a run are those of its services, as before; this is added when it is asked for.

## The action of each endpoint

| Endpoint | Action |
| --- | --- |
| `GET /api/v1/companies/{id}/services` (now with `offerings` and `other_offerings`) | `READ` |
| `GET /api/v1/services/{service_id}/offerings` | `READ` |

## How this breaks (design for failure)

| Question | Answer |
| --- | --- |
| Two writers of one company's scores at the same moment | The rows of `company_offering` are in the batch of the scores, under `score_token`: the later writer reads again and redoes the arithmetic (tested). |
| A write stops halfway | The delete of the old rows and the insert of the new ones are one batch with the scores: all or nothing. |
| A question is linked to an offering of a service it is not about | The database refuses the link (tested). |
| A question loses a service through the rubric route | Its links to that service's offerings stay and count for nothing: the Need of an offering is computed only from questions that are about its service. Put back, they count again (tested). Nothing is lost by a wrong click. |
| An offering is written again under another service (`INSERT OR REPLACE`), for example by a seed | Refused by a trigger, as an update is (tested). Were it to happen all the same, its old links would count for nothing, by the rule above. |
| An offering is retired | It is no longer scored. The next score of a company removes its row; until then the services route leaves it out, because it lists active offerings only (tested). |
| A service is retired | Neither it nor its offerings are scored. |
| Offerings or their questions change | Only a migration does that today, and it sets the rescore request, as migration `0063` did. |
| The migration runs before the new code is live | It only adds tables and triggers on the new tables. The running code never reads them. |
| The list is huge | An offering list is bounded by the offerings of the services (tens). The services route reads them in the one batch it already makes. |
| Which status does the API answer | 200; 404 for an unknown company or service; never 500 for input. |
| What does the log say | `load_company_services`, `read_company_services`, and `list_offerings`, each with the error and the request id. |

## Success Criteria

- **SC-001**: A test on the real schema makes three offerings under a service, links two questions, answers them, and finds the Need of each offering stored and listed under its service, the highest first, with the third counted among the others (spec 101, User Story 4.1).
- **SC-002**: Tests hold the rules: a wrong link is refused, a link is never changed, an offering is never moved, and a question that loses a service keeps its links, which count for nothing until the service is back.
- **SC-003**: A rule in `tests/test_properties.py` holds for any input that a scored offering is an active one, in range, under a scored service.
- **SC-004**: The smoke test finds, on the preview, `offerings` and `other_offerings` on every service of its company, and the offerings route with a total.
