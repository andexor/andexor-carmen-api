<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: The review of the seeded questions is applied

**Feature Branch**: `282-apply-the-review-of-the-seeded-questions`

**Created**: 2026-12-08

**Status**: Built, not yet run on the preview.

**Input**: Issue #282, part of #241. `specs/101-service-scores/spec.md`, User Story 5, holds the review table with a proposal for each of the 22 seeded questions. Ed, 2026-12-08: apply every row as proposed.

This is data alone: migration `0063_question_review` changes rows of `rubric_criterion`, `rubric_criterion_service`, and `enrichment_key`. No table and no code changes. Every question stays editable afterward through the rubric routes.

## The rule

**A question is about services, never about "the company" when it is only true of one kind.** A fact that describes the company (where it is, how it likes to meet) is a field and a filter, not a score. A question that is replaced is retired, not rewritten, so the answers it has stay true to its wording.

## What changes

- **FR-001**: Five questions are asked and stored, and are in no score (`scored` 0): "Is the business in metro Atlanta?", "Is the business willing to work online?", "How active is their marketing today?", "Do they describe their work as automated?", and "Do they describe their work as reliable?".
- **FR-002**: "How well does their likely budget match my pricing?" is retired. Three `FIT` questions of the same kind and weight take its place, by the budget that pays: the marketing budget (Growth Marketing, Lead Generation), the technology budget (Web Development, Web Hosting, Technical SEO, Agentic Systems), and the operations budget (Cost Reduction, Process Re-engineering).
- **FR-003**: "Who handles their web and marketing today?" is retired. Two `FIT` questions with the same choices and weight take its place: "Who handles their website today?" (Web Development, Web Hosting, Technical SEO) and "Who handles their marketing today?" (Growth Marketing, Lead Generation).
- **FR-004**: The fact key `current_provider` answered the retired question and is retired with it. Each new question has its own fact key, `website_provider` and `marketing_provider`, with the same codes, so research looks for each and code answers the question from it.
- **FR-005**: Four questions count for more services than before: Core Web Vitals (also Web Hosting and Web Development), search visibility (also Growth Marketing and Lead Generation), easy to use on a phone (also Technical SEO), and site speed (also Web Development and Technical SEO).
- **FR-006**: Two new `NEED` questions for Growth Marketing, worded so that yes is the good outcome: "Does their marketing bring in customers they can count?" and "Do they know where their new customers come from?".
- **FR-007**: The other eleven questions stay as they are.
- **FR-008**: The migration asks for a rescoring of every company, as `rescore_mark` does: the request is set and the failure count is 0. The scheduler puts the job on the queue.

## How this breaks (design for failure)

| Question | Answer |
| --- | --- |
| A company has an answer to a retired question | The answer stays stored and readable. The question is in no score and is asked of no model, as for every retired question. The company's scores follow from the questions in use after the rescoring. |
| A company has the fact `current_provider` | The fact stays. It answers no question any more, and research no longer looks for it. |
| The migration runs before the new code is live | It changes data alone, and the running code reads the rubric on every use, so it works with the new questions at once. |
| The rescoring fails | As for every rescoring (`specs/053-rescore-failures/spec.md`): it is counted, and the scores stay as they were until it succeeds. |
| The scores are read between the migration and the rescoring | They are the old ones for up to an hour. Production holds no scored company. |
| A service gets a Fit from a question that is seldom known (a budget) | Unknown never lowers a score; it lowers confidence. A budget is mostly known only after a conversation, so these questions raise the confidence a `REACH_OUT` needs. Ed can keep one out of the score with `scored`. |
| Ed dislikes a row later | Every question is edited through `PATCH /api/v1/rubric/{id}`: its wording, weight, services, and `scored`. No migration is needed. |

## Success Criteria

- **SC-001**: `tools/check_schemas.py` finds, on the migrated schema, five questions out of the score, two retired, five `FIT` questions with thirteen service links, and no active question on a retired fact key.
- **SC-002**: The unit tests pass with the reviewed questions, and the smoke test passes on the preview, where the rescoring that the migration asked for runs.
