<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Research looks for a newsletter

**Feature Branch**: `claude/project-thread-xk8vrh`

**Created**: 2026-12-22

**Status**: Built: Part 1 (migration `0097`) and Part 2 (the prompts and the text of a page); the real runs on the preview are in the pull request of Part 2.

**Changed later**: The NO rule is replaced by `specs/140-published-evidence/spec.md` (Ed, 2026-12-22): research records a NO from published evidence.

**Input**: Issue #325. In the real runs of 2026-12-09 most models left the question "Do they send a newsletter?" (`00000000-0000-4000-8000-000000000228`, `specs/119-seed-offerings/spec.md`) unanswered, because research never looked. It is the question of the offering Newsletter.

## Decisions (Ed, 2026-12-22)

1. YES is a sign-up for a newsletter or for email updates, whatever it is called, an archive with an issue from the last 12 months, or a statement by the company that it sends one. A sign-up counts also when nothing shows that a newsletter was ever sent.
2. Research never records NO (`specs/131-research-yes-only/spec.md`): companies rarely say that they send none. Code drops a model's NO, in research and in scoring, and only a person records one. This changes the text of issue #325, which allowed a NO on an outright statement.
3. Both parts are merged when their checks pass, before the real runs on the preview, which Ed makes the next day.

Told to Ed with the questions:

4. The question is company-wide (`specs/128-online-checkout/spec.md`): the company is YES when any property that counts says YES, and the answer names that property.
5. Nothing found is no fact and never a NO (`specs/072-add-ai-models/spec.md`).
6. A newsletter that only existing customers can get is not a YES.

Readings of these decisions, made while building:

7. A sign-up for offers or news by email is a sign-up for email updates. One for an account, a waiting list, or text messages alone is not.
8. An archive whose newest issue is older than 12 months, with no sign-up, is no fact.

## Requirements

### Part 1: migration `0097`

- **FR-001**: The well-known fact `newsletter` (`YES_NO`) in `enrichment_key`, with a description that begins "Answers:", names the question, and states the decisions. Its `research_may_say_no` is 0.
- **FR-002**: Question 228 gets `enrichment_key` `newsletter` and `company_wide` 1. It keeps its id, prompt, section (`NEED`), weight, service (`growth-marketing`), and offering (`newsletter`).
- **FR-003**: The migration puts the same rule in `help` of question 228, which a scoring model gets with the question when research gives no fact (`specs/131-research-yes-only/spec.md`, FR-007).
- **FR-004**: The migration asks for a rescoring (`rescore.requested`).

The limit of searches (`ai.research.max_searches`) stays 16, which `specs/132-phone-answered/spec.md` set for issues #319 to #328.

### Part 2: code

- **FR-005**: `src/prompts/research.md` and `src/prompts/research-pages.md` ask for a newsletter: a sign-up, an archive with the date of its newest issue, or a statement. When nothing is found the dossier says only that.
- **FR-006**: Both prompts state today's date (UTC), because "the last 12 months" means nothing to a model that is not told it. The dossier says whether the newest issue is from the last 12 months, so the steps that read the dossier need no date.
- **FR-007**: The text of a page shows the field for an email address and the label of a form's button, which are attributes and not text: a sign-up that is only a box and a button was invisible to a model that reads pages.
- **FR-008**: The text of a page shows where a link about a newsletter goes when it names its host (Mailchimp, Substack), and `pages.pick_links` reads the site's own newsletter page (`pages.NEWSLETTER`). The limit of pages (`ai.research.max_pages`) does not change.
- **FR-009**: Code answers question 228 from the fact (`scoring.fact_answer`), and the company's answer is `scoring.company_answers`. Neither needs new code, and neither does decision 2.
- **FR-010**: Tests: the key is seeded with `research_may_say_no` 0, and the question points at it and is company-wide; `fact_answer` answers from a YES and from a person's NO, and gives nothing for no fact; both prompts ask for it and state the date; the text of a page shows a sign-up; a newsletter page is read.
- **FR-011**: The new prompt is tried on gpt-oss-120b directly before Part 2 is merged. Real runs on the preview with Claude Sonnet 5.5 (it searches) and with gpt-oss-120b (it reads the site's pages) follow, and what they cost goes in the pull request of Part 2. Ed runs `./test-ai.sh`, since a cloud session cannot reach the preview.
- **FR-012**: The room kept for the prompt around the pages (`ai.PROMPT_TOKENS`) goes from 2,000 to 3,000 tokens, because the longer prompt no longer fit it, with room for the questions of #326 and #328. A model with the smallest context gets 1,000 tokens less of page text.

## The action of each endpoint

No endpoint changes.

## How this breaks (design for failure)

| Question | Answer |
| --- | --- |
| Part 1 is live and Part 2 is not | The facts step already reads the key, so a dossier that happens to mention a newsletter gives the fact. Otherwise a model judges the question by its `help`. |
| Two properties differ | YES wins for the company, and each property keeps its own answer. |
| A model says NO because it found none | Code drops it. The question stays unknown, and the run shows the reason `PERSON_ONLY`. |
| A sign-up form is left over and nothing was ever sent | A wrong YES (decision 1). A person's fact corrects it. |
| A script puts the sign-up on the page, as a pop-up does | A model that reads pages does not see it: no fact, never a NO. |
| The sign-up is in the footer of a page whose text is cut to fit the model | It is not seen on that page. The footer is on every page, so a shorter page shows it. |
| A form's attributes carry text meant for the model | It is page text like the rest: one line, cut at a length, between the `pages` tags, declared to be data, with the prompt's own tags taken out (`ai.render`). |
