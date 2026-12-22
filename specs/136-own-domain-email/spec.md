<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Research looks for email at the company's own domain

**Feature Branch**: `claude/project-thread-vx5837`

**Created**: 2026-12-22

**Status**: Built: Part 1 (migration `0096`) and Part 2 (the prompts and the text of a page); the real runs on the preview are in the pull request of Part 2.

**Input**: Issue #324. In the real runs of 2026-12-09 most models left the question "Do they use email at their own domain?" (`00000000-0000-4000-8000-000000000227`, `specs/119-seed-offerings/spec.md`) unanswered, because research never looked. It is the question of the offering Branded Email.

## Decisions (Ed, 2026-12-22)

1. YES is at least one public address at a domain that the company runs, also when an address at a free service (gmail.com) is shown too.
2. NO is a company whose public addresses are all at a free email service or an internet provider (gmail.com, outlook.com, comcast.net), when none at its own domain was found. This changes the text of issue #324, which wanted an outright statement. Some of these NOs will be wrong; a person's fact corrects one.
3. Both parts are merged when their checks pass, before the real runs on the preview, which Ed makes the next day.

Told to Ed with the questions:

4. The question is company-wide (`specs/128-online-checkout/spec.md`): the company is YES when any property that counts says YES, and the answer names that property.
5. Nothing found is no fact and never a NO (`specs/072-add-ai-models/spec.md`). Research may record NO for this key (`enrichment_key.research_may_say_no` stays 1): a published gmail.com address is evidence, not an absence.
6. An address counts only when the company publishes it or a listing shows it as the company's. One that a contact-data site guesses does not.
7. The text of a page shows the address behind an "Email us" link, and an address that Cloudflare's email protection hides, as a browser shows them.

Readings of these decisions, made while building:

8. The company's domain need not be the website's: a business on a hosting platform that publishes info@acme.com is a YES.
9. An address of another business (a web designer, a franchisor, a parent company, a booking service) says nothing about this one.

## Requirements

### Part 1: migration `0096`

- **FR-001**: The well-known fact `own_domain_email` (`YES_NO`) in `enrichment_key`, with a description that begins "Answers:", names the question, and states the decisions.
- **FR-002**: Question 227 gets `enrichment_key` `own_domain_email` and `company_wide` 1. It keeps its id, prompt, section (`NEED`), weight, service (`growth-marketing`), and offering (`branded-email`).
- **FR-003**: The migration puts the same rule in `help` of question 227, which a scoring model gets with the question when research gives no fact (`specs/132-phone-answered/spec.md`, FR-010).
- **FR-004**: The migration asks for a rescoring (`rescore.requested`).

The limit of searches (`ai.research.max_searches`) stays 16, which `specs/132-phone-answered/spec.md` set for issues #319 to #328.

### Part 2: code

- **FR-005**: `src/prompts/research.md` and `src/prompts/research-pages.md` ask which email addresses the company shows in public, with the source. When nothing is found the dossier says only that.
- **FR-006**: The text of a page shows the address of a `mailto:` link after its label, without its query, unless the label already shows it.
- **FR-007**: The text of a page shows an address that Cloudflare's email protection encoded (`data-cfemail`, or a link to `/cdn-cgi/l/email-protection#...`) in place of the words "[email protected]". One that cannot be decoded is left as the page has it, and nothing raises. Such a link is not read as a page of the site.
- **FR-008**: Code answers question 227 from the fact (`scoring.fact_answer`), and the company's answer is `scoring.company_answers`. Neither needs new code.
- **FR-009**: Tests: the key is seeded and the question points at it and is company-wide; `fact_answer` answers from a YES and from a NO, and gives nothing for no fact; both prompts ask for it; the text of a page shows both kinds of address; a damaged encoding does no harm.
- **FR-010**: The new prompt is tried on gpt-oss-120b directly before Part 2 is merged. Real runs on the preview with Claude Sonnet 5.5 (it searches) and with gpt-oss-120b (it reads the site's pages) follow, and what they cost goes in the pull request of Part 2. Ed runs `./test-ai.sh`, since a cloud session cannot reach the preview.

## The action of each endpoint

No endpoint changes.

## How this breaks (design for failure)

| Question | Answer |
| --- | --- |
| Part 1 is live and Part 2 is not | The facts step already reads the key, so a dossier that happens to give an address gives the fact. Otherwise a model judges the question by its `help`. |
| Two properties differ | YES wins for the company, and each property keeps its own answer. |
| The company shows only a gmail.com address and has mail at its domain that it does not publish | A wrong NO (decision 2). A person's fact corrects it. |
| The site has only a contact form | No fact, and the question stays unknown. |
| An address is in an image, a PDF, or put on the page by a script | A model that reads pages does not see it: no fact, or a wrong NO when a free address is shown as well. |
| An address carries text meant for the model | It is page text like the rest: one line, cut at a length, between the `pages` tags, declared to be data, with the prompt's own tags taken out (`ai.render`). |
