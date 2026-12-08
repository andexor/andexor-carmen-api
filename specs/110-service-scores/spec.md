<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Every service has its own scores, and the company has those of its lead service

**Feature Branch**: `256-score-every-service-on-its-own-fit-a-recommendation-and-the-lead-service`

**Created**: 2026-12-08

**Status**: Built, not yet run on the preview.

**Input**: Issue #256, the second part of `specs/101-service-scores/spec.md` (FR-007 to FR-019, User Stories 1 and 2). It follows `specs/109-question-services/spec.md`, which gave a question its services and left Fit as one number for the company. Ed, 2026-12-08: seeded `FIT` questions will get services soon, so this is built and tested for `FIT` questions that name services, not only for general ones.

This spec says what was built and where it differs from spec 101. Where the two differ, this one governs. It amends `specs/087-today-need-service/spec.md` (the service of a top lead) and `specs/106-company-list-filters/spec.md` (the quick reason).

## The rule

**A score is always the score of one service.** The company has no score of its own: its Fit, Need, confidence, and recommendation are those of its lead service.

## What changes

- **FR-001**: A question counts for a service when it names the service, or when it is a general `FIT` question (one function, `scoring.about`). A `FIT` question that names services is in the Fit of those services alone.
- **FR-002**: A service is scored once a scored question that names it has an answer that suits the question. General answers alone score no service: every service would then show the same Fit. A retired service is not scored.
- **FR-003**: Fit of a service is 100 times the share of points earned over its answered `FIT` questions. Need is 100 times the share of points not earned over its answered `NEED` questions (`specs/022-need-direction/spec.md`). Either is null while no question of its section has an answer. Unknown never lowers a score.
- **FR-004**: Confidence of a service is the weight answered over the weight of all its questions, Fit and Need together. Once a service is scored, every question of it is in play, the general ones too.
- **FR-005**: The recommendation of a service follows from its own three numbers and the `score.*` settings, as the company's did: `REACH_OUT` needs Fit, Need, and confidence at their limits; `SKIP` needs Fit or Need below its limit; otherwise `MAYBE`.
- **FR-006**: The lead service is the best of the offered, active services that have a score: by the recommendation (`REACH_OUT`, `MAYBE`, `SKIP`), then the lower of Fit and Need (a null counts as -1), then their sum, then `service.sort_order`, then the id. A service that is not offered is scored and shown, and is never the lead. With no offered service scored, the company has no lead service and no scores: all four are null.
- **FR-007**: `company_service` holds `fit_score` and `recommendation` beside `need_score` and `confidence`, and `company.lead_service_id` names the lead. `score_writes` alone writes them, in the one batch that writes the company's scores under `score_token`. `SCORED_COMPANY` reads the lead with its name.
- **FR-008**: A `SCORE_CHANGE` entry is written as before, and also when the lead service changes. It then ends with one more sentence that names both by `service.name`.
- **FR-009**: The quick reason of a company is that of its lead service: the list reads only the answers to the questions that count for it. It is computed when it is read and never stored.
- **FR-010**: `GET /api/v1/companies` adds `lead_service` (`id`, `name`, or null) to each item. The filter `need_service_id` is unchanged: it reads the service's own Need, so a company can be listed for a service that is not its lead.
- **FR-011**: `GET /api/v1/companies/{id}/services` lists every active service in the order of the services, each with its stored scores, `scored`, `lead`, `offered`, and its own reason in one line; a service with no score has nulls. `GET /api/v1/companies/{id}/services/{service_id}/reasons` lists every question that counts for the service, answered or not, with its answer, where it came from, `scored`, `service_ids` (empty: general), and its `effect`. Both answer `items` and `total`, and neither is cut: the lists are as long as the services and the questions.
- **FR-012**: The service of a top lead on Today (`need_service`) is the lead service, with its Need. The field keeps its name.
- **FR-013**: A change of a service's `sort_order` asks for the rescoring of every company, as `offered` and `active` do, because the order decides a lead between equals.
- **FR-015**: The proposals job proposes no service that is a `SKIP` by its own numbers, however high its Need (Ed, 2026-12-08): in the email, in `GET` of a company's proposals, and in the comparison of a run.
- **FR-014**: The name of a service is read from `service.name` when an answer is made. A test renames a service and finds the new name in every answer that carries one.

## Where this differs from spec 101

- **A run keeps what the company keeps** (Ed, 2026-12-08; spec 101 left it out). `ai_run_service` holds `fit_score` and `recommendation` beside `need_score` and `confidence`, and `ai_run.lead_service_id` names the run's lead service: a run's own Fit, Need, confidence, and recommendation are those of the lead service of the run's answers, by the same function. A run's answer carries `lead_service_id` and `lead_service_name`. A run from before migration 0060 has none of the three.
- **Status codes.** An unknown company or service is 404 `NOT_FOUND` with a request id, as everywhere in this API, not a code of its own.
- **The two lists are not paged.** They are whole, with their `total` (FR-011).
- **`effect`** is null for a question with no answer and for one that is not in the score.
- **Confidence of a service covers Fit and Need.** `company_service.confidence` and `ai_run_service.confidence` were the share of a service's Need questions that were answered. They now also count its Fit questions, the general ones included, so the number beside a Need (in a run, in the proposals email) is lower than before for the same answers.
- **A company with general answers only has no scores.** Before, it had a Fit and a recommendation. It is now among the leads that wait for a first score on Today until a question that names a service is answered.

## Endpoints

| Endpoint | Action | Answers |
|----------|--------|---------|
| `GET /api/v1/companies` | `READ` | 200 as before, each item with `lead_service` |
| `GET /api/v1/companies/{company_id}/services` | `READ` | 200 `items` and `total`; 404 |
| `GET /api/v1/companies/{company_id}/services/{service_id}/reasons` | `READ` | 200 `items` and `total`; 404 |
| `PUT /api/v1/companies/{company_id}/answers`, `POST /api/v1/runs/{run_id}/apply` | `WRITE` | 200 the scores, each service with `fit_score` and `recommendation`, and `lead_service` |

## For the UI

- A company's `fit_score`, `need_score`, `confidence`, and `recommendation` are those of `lead_service`. Show the lead beside them.
- `GET /companies/{id}` still answers `services`, now with `fit_score` and `recommendation`, for the scored services only. `GET /companies/{id}/services` has every service.
- `reason` in the list is about the lead service. Each service has its own in `GET /companies/{id}/services`.
- A company with a null `lead_service` has null scores.
- Right after a deploy, or after a change of the rubric, the stored scores follow the earlier state until the rescoring in the background has run; a reason follows the answers at once.

## Data model

Migration `0059_service_scores`: `company_service.fit_score`, `company_service.recommendation` (SRT `RECOMMENDATION`), and `company.lead_service_id` (a service). Migration `0060_run_service_scores`: the same two columns on `ai_run_service`, and `ai_run.lead_service_id`. Both only add, so the code that is running keeps working. Nothing is filled in: the smoke test's `POST /rubric/recompute` brings the companies of the preview to the new rule, and production holds no company (spec 101, FR-019).

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| Two writers score one company at the same moment | The service rows, the lead, and the company's numbers are one batch under `score_token`. The later writer is refused, reads again, and writes what follows from the answers then. The timeline names the lead that was stored, not the one read first (tested with a change between the read and the write) |
| The batch stops halfway | Nothing of it is written |
| A lead service is retired, or no longer offered | The change asks for a rescoring in its own batch, and another service leads by its own numbers. Until the job has run, the stored lead is the old one; the list then gives it no reason from its own questions |
| A lead service is deleted | Refused by the database while a company names it, or has a score for it |
| A service is renamed | Every answer carries the new name at once: none is stored beside a score |
| The order of the services changes | A rescoring is asked for (FR-013) |
| A service has a Fit and no Need, or the other way round | The missing one is null. It can be `MAYBE` or `SKIP`, never `REACH_OUT`, and counts as -1 when the lead is chosen. It is never proposed by the proposals job, which needs a Need |
| Every service is a `SKIP` | The one that came closest leads, and the company is a `SKIP` with that service's reason |
| Only services that are not offered have a score | No lead, and the company has no scores |
| An answer no longer suits its question | It counts as unknown, and scores no service |
| The migration has run and the new code is not live yet | The old code writes the columns it knows and leaves the new ones empty |
| The new code is live and the rescoring has not run | A company has its earlier numbers and no lead until the job has written it. The job is arithmetic alone |
| The first rescoring after the deploy | Every company with answers gets one timeline entry: its lead service changed from nothing to a service, or its Fit went to nothing because only general questions are answered. That is test data on the preview; production holds no company |
| A list of 200 companies reads its reasons | One statement for the page, as before, with one more condition |
| The company or the service does not exist | 404, nothing read further |
| The database is down | The step is logged (`load_company_services`, `load_service_reasons`) and the standard error shape is answered |

## Success Criteria

- **SC-001**: A handler test on the real schema, with questions the test creates: no marketing budget, a technology budget, a slow site. Growth Marketing is `SKIP`, Technical SEO is `REACH_OUT`, the company is `REACH_OUT` with Technical SEO as its lead, and Technical SEO stays as it was when the marketing answers change.
- **SC-002**: A test scores a company by a person's answers, by an applied run, and by the rescoring of every company, and finds its stage unchanged each time.
- **SC-003**: A test renames a service and finds the new name in the list, the services of the company, the company, Today, and the next timeline entry.
- **SC-004**: A rule in `tests/test_properties.py`: for any questions and answers, the company's scores are those of its lead service, and the lead is an offered service.
- **SC-005**: On the preview, the check of the pull request applies the migration, and the smoke test finds one lead among every service of a company, the reasons of that service, and `lead_service` in the list.
