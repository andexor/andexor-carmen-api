<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Research looks for online appointment booking

**Feature Branch**: `claude/project-thread-ycqjyg`

**Created**: 2026-12-21

**Status**: Built: Part 1 (migration `0093`) and Part 2 (the prompts and the text of a page); the real runs on the preview are in the pull request of Part 2.

**Input**: Issue #322. In the real runs of 2026-12-09 most models left the question "Can customers book an appointment online?" (`00000000-0000-4000-8000-000000000225`, `specs/119-seed-offerings/spec.md`) unanswered, because research never looked. It is the question of the offering Appointment Booking.

## Decisions (Ed, 2026-12-21)

1. The question is company-wide (`specs/128-online-checkout/spec.md`): the company is YES when any property that counts says YES, and the answer names that property.
2. YES is a customer who picks a date and time and books, on the company's own pages or in a scheduling tool that they link to or embed (Calendly, Booksy, OpenTable, and the like). A form that asks for an appointment, whose time staff set later, is not a YES.
3. NO is a company that tells customers to call, email, or send a request form for an appointment, or says that it takes none online, when no online booking was found. This changes the text of issue #322, which wanted an outright statement. Some of these NOs will be wrong; a person's fact corrects one.
4. Nothing found is no fact and never a NO (`specs/072-add-ai-models/spec.md`). A phone number or a contact form that says nothing about appointments is nothing found. Research may record NO for this key (`enrichment_key.research_may_say_no` stays 1): a stated way to book is evidence, not an absence.

Readings of these decisions, made while building:

5. The customer is anyone, as in `specs/132-phone-answered/spec.md`, decision 7: booking that only existing customers can reach, as behind a customer login, is not a YES and says nothing about others.
6. A table at a restaurant, a call, or a demo at a time the customer picks is an appointment.

## Requirements

### Part 1: migration `0093`

- **FR-001**: The well-known fact `online_booking` (`YES_NO`) in `enrichment_key`, with a description that begins "Answers:", names the question, and states decisions 2 to 6.
- **FR-002**: Question 225 gets `enrichment_key` `online_booking` and `company_wide` 1. It keeps its id, prompt, section (`NEED`), weight, service (`agentic-systems`), and offering (`appointment-booking`).
- **FR-010**: The migration puts the rule of decisions 2 to 5 in `help` of question 225, which a scoring model gets with the question. When research gives no fact, a model judges the question from the dossier, and without `help` it sees only the question (`specs/132-phone-answered/spec.md`, FR-010).
- **FR-003**: The migration asks for a rescoring (`rescore.requested`).

The limit of searches (`ai.research.max_searches`) stays 16, which `specs/132-phone-answered/spec.md` set for issues #319 to #328.

### Part 2: code

- **FR-004**: `src/prompts/research.md` and `src/prompts/research-pages.md` ask how customers make an appointment, with the source. When nothing is found the dossier says only that.
- **FR-005**: A model that cannot search gets only the text of the pages, so a "Book Now" button that opens Calendly was two words with no address. `pages.read_page` now writes the address, without its query, after the label of a link about booking (`pages.BOOKING`, tried on the label and the address) that names its host, and writes the address of an embedded page (`iframe`) on a line of its own.
- **FR-006**: `pages.pick_links` also reads the pages of the same site whose address or label matches `pages.BOOKING`. The limit of pages (`ai.research.max_pages`) does not change.
- **FR-007**: Code answers question 225 from the fact (`scoring.fact_answer`), and the company's answer is `scoring.company_answers`. Neither needs new code.
- **FR-008**: Tests: the key is seeded and the question points at it and is company-wide; `fact_answer` answers from a YES and from a NO, and gives nothing for no fact; both prompts ask for it; the text of a page shows where a booking link and an embedded page go; a booking page is read.
- **FR-009**: A real run on the preview with Claude Sonnet 5.5 (it searches) and with gpt-oss-120b (it reads the site's pages), and what they cost, in the pull request of Part 2. Ed runs `./test-ai.sh`, since a cloud session cannot reach the preview.

## The action of each endpoint

No endpoint changes.

## How this breaks (design for failure)

| Question | Answer |
| --- | --- |
| Part 1 is live and Part 2 is not | The facts step already reads the key, so a dossier that happens to mention booking gives the fact. Otherwise a model judges the question by its `help`. |
| Two properties differ | YES wins for the company, and each property keeps its own answer. |
| A scheduling tool is put on the page by a script | A model that reads pages does not see it, because no script is run. If the page also says "call to schedule", the fact is a wrong NO; a model that searches, or a person's fact, corrects it. |
| The company takes no appointments at all (an online shop) | No fact, and the question stays unknown. |
| A link's address or an `iframe` carries text meant for the model | It is page text like the rest: between the `pages` tags, declared to be data, with the prompt's own tags taken out (`ai.render`). |
