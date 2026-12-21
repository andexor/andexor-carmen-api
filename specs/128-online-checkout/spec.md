<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Research looks for online checkout, and company-wide questions

**Feature Branch**: `claude/project-thread-usktpv`

**Created**: 2026-12-21

**Status**: Built: Part 1 (migration `0088`, #373) and Part 2 (code); the real runs on the preview are in the pull request of Part 2.

**Input**: Issue #318. In the real runs of 2026-12-09 most models left the question "Can customers buy or pay on their website?" (`00000000-0000-4000-8000-000000000220`, `specs/119-seed-offerings/spec.md`) unanswered, because research never looked. Since then a company has properties (`specs/126-properties/spec.md`), and Ed's note on the issue: a company may have a brochure website with no checkout and a separate store site with a checkout. Ed's decisions of 2026-12-21 are below.

## The example

Acme, Inc. has two properties: acme.com, its brochure site, with no checkout, and acme.myshopify.com, its shop, with a working checkout.

- acme.com: no checkout. Its own answer to the question is its own.
- acme.myshopify.com: checkout. Its answer is YES.
- Acme, Inc.: has checkout, because acme.myshopify.com has it. Acme does not need an online shop. It may still need web development at acme.com.

## Decisions (Ed, 2026-12-21)

1. The fact is about the researched property's own pages only. A shop on another site of the company is another property: research reports it as a `company_site` fact, it becomes a property of the company (`src/found_sites.py`), and its own research gives it its own fact. acme.com gets no checkout fact from the shop it links to.
2. The question is reworded to "Can customers buy or pay online?": it is about the business, so it names no website.
3. A question can be **company-wide**: about the business as a whole, not about one of its sites. The company's answer to such a question is the best answer of its properties that count, and it names the property it is from. A question about one site's quality (speed, design) is not company-wide, and the company's score of it is decision 6 of `specs/126-properties/spec.md` unchanged: the property with the highest Need. Question 220 is the first company-wide question.
4. Rejected: the company taking the lowest Need for each offering, which would hide the needs of a company's weakest site; and a rule written in code for question 220 alone.

## Requirements

### Part 1: migration `0088` (this pull request)

- **FR-001**: The well-known fact `online_checkout` (`YES_NO`) in `enrichment_key`. Its description begins "Answers:" and names the question: YES when the dossier shows a cart, a buy button, or a payment page that works on the researched site's own pages; NO only when the dossier says outright that customers cannot buy or pay online there; nothing found is no fact, and never a NO (`specs/072-add-ai-models/spec.md`). A shop on another site is not it.
- **FR-002**: `rubric_criterion.company_wide` (0 or 1, default 0). Question 220 gets `company_wide` 1, `enrichment_key` `online_checkout`, and the prompt "Can customers buy or pay online?". The question keeps its id, section (`NEED`), weight, service (`web-development`), and offering (`online-shop`).
- **FR-003**: The migration asks for a rescoring (`rescore.requested`), since answers now come from the fact.

### Part 2: code (the next pull request)

- **FR-004**: The research prompts (`src/prompts/research.md` and `src/prompts/research-pages.md`) ask whether customers can buy or pay online on the researched site's own pages: a cart, a buy button, or a payment page (Shopify, WooCommerce, Stripe checkout, and the like), with the pages that show it. A shop on another site is reported as one of the sites the company runs, as today, and not as checkout of this site.
- **FR-005**: Code answers question 220 from the fact (`scoring.fact_answer`), as for every question tied to a fact; no model is asked it when the fact is there.
- **FR-006**: The company's answer to a company-wide question (`scoring.company_answers`) is, among the company's properties that count (every property but an `UNCONFIRMED` one, as in `scoring.combine`), the answer that earns the most points: for a yes-or-no question YES when any property says YES, NO when one says NO and none says YES, and none when no property has an answer. On equal points: the primary property, then the oldest, then by id, as in `scoring.combine`. The answer names its property.
- **FR-007**: A property's own scores (`property_service`, `property_offering`) and its own answers are unchanged: acme.com's own scores still show a Need for an online shop.
- **FR-008**: The company's combined scores (`company_service`, `company_offering`, the company's lead service) are combined by decision 6 from the scores of each property that counts, each scored with the company's answer to every company-wide question in place of its own. Acme therefore shows no Need for an online shop, and its Need for web development is still the highest one of its properties.
- **FR-009**: Every reader of answers for the combined view uses the same company answers, with the property each is from as `from_property_id`: the quick reason of the list (`REASON_ANSWERS`), `GET /companies/{id}/services` with no `property_id`, and `GET /companies/{id}/services/{service_id}/reasons` with no `property_id`. With `property_id`, a property's own answers are read, and `from_property_id` is that property. The rule has two forms, pure (`scoring.company_answers`) and SQL (`core.COMPANY_ANSWER`), and a test holds them equal.
- **FR-010**: A person sets `company_wide` on a question with `POST /api/v1/rubric` and `PATCH /api/v1/rubric/{criterion_id}`. A change of it changes scores, so it asks for a rescoring as a change of the rubric does.
- **FR-011**: Tests: the key is seeded and question 220 points at it and is company-wide; `fact_answer` answers it from a YES and gives nothing for no fact; `company_answers` for the example and for the tie order; `score_company` for the example (acme.com's own Need for an online shop stays, the company's is 0); the SQL form equals the pure one.
- **FR-012**: A real run on the preview with Claude Sonnet 5.5 (it searches) and with gpt-oss-120b (it reads the site's pages), and what they cost, in the pull request of Part 2. Ed runs `./test-ai.sh`, since a cloud session cannot reach the preview.

## The action of each endpoint

| Endpoint | Action |
| --- | --- |
| `POST /api/v1/rubric` (takes `company_wide`) | `MANAGE`, unchanged |
| `PATCH /api/v1/rubric/{criterion_id}` (takes `company_wide`) | `MANAGE`, unchanged |
| `GET /api/v1/companies/{id}/answers` (answers `company_wide`, `from_property_id`) | `READ`, unchanged |
| `GET /api/v1/companies/{id}/services` | `READ`, unchanged |
| `GET /api/v1/companies/{id}/services/{service_id}/reasons` | `READ`, unchanged |

## How this breaks (design for failure)

| Question | Answer |
| --- | --- |
| Part 1 is live and Part 2 is not | The old code reads the fact as it reads `contact_form_on_site`, and ignores `company_wide`: until Part 2, Acme's combined score still shows acme.com's Need for an online shop, as today. |
| A model that cannot search reads only acme.com | It finds no checkout there, so acme.com has no fact. If acme.com links to the shop, research reports acme.myshopify.com as a site the company runs, which becomes a property and is researched. |
| A shop builds its cart with a script | A page reader may see none: then there is no fact, and the question stays for a model to judge. |
| The shop is found but not yet confirmed as Acme's | An `UNCONFIRMED` property counts for nothing in the company's answers or scores until it is confirmed (`specs/126-properties/spec.md`, decision 22). |
| A person answered the question on one property | A person's answer is that property's answer and takes part in the company's answer as any other. |
| The research limit | Each thing research looks for shares `ai.research.max_searches` (5). The limit is not changed here; issues #319 to #328 add more, and it is looked at with them. |
