<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Research looks for a phone answered at any hour

**Feature Branch**: `claude/project-thread-ctd60x`

**Created**: 2026-12-21

**Status**: Built: Part 1 (migration `0090`) and Part 2 (migrations `0091` and `0092`, and the prompts); the real runs on the preview are in the pull request of Part 2.

**Input**: Issue #321. In the real runs of 2026-12-09 most models left the question "Is their phone answered at any hour?" (`00000000-0000-4000-8000-000000000224`, `specs/119-seed-offerings/spec.md`) unanswered, because research never looked. It is the question of the offering AI Phone Assistant. Carmen reads what is published; it never places a call.

## Decisions (Ed, 2026-12-21)

1. The question is company-wide (`specs/128-online-checkout/spec.md`): it is about how the business answers its phone, not about one of its sites. The company is YES when any property that counts says YES, and the answer names that property.
2. YES is a statement that calls are answered 24 hours a day, 7 days a week, or after hours: by staff, an answering service, a call center, or an AI assistant. A line for emergencies only ("24/7 emergency service" by phone) is also YES. Voicemail is not.
3. NO is limited phone hours, a notice that callers leave a voicemail after hours, or limited opening hours alone ("Open Mon-Fri 9-5"). This changes the text of issue #321, which wanted an outright statement. Some of these NOs will be wrong, for a business that has an answering service and does not say so; a person's fact corrects one.
4. A statement of decision 2 beats limited hours: a plumber open from 8 to 5 with a 24/7 emergency line is YES.
5. Nothing found, neither hours nor a statement, is no fact and never a NO (`specs/072-add-ai-models/spec.md`). So research may record NO for this key (`enrichment_key.research_may_say_no` stays 1), unlike `online_checkout` (`specs/131-research-yes-only/spec.md`): hours that were found are evidence, not an absence.
6. The setting `ai.research.max_searches` goes from 5 to 16: one run looks for about ten things, and issues #319 to #328 add more. The daily AI budget stays $2. A real run with 5 searches cost $0.41 (Claude Sonnet 5.5, 2026-12-21). With 16 allowed, a real run used 12 and cost $0.89.
7. The caller is anyone, not an enterprise customer (Ed, after the real run of 2026-12-21, in which Cloudflare got a YES for the 24-hour hotline of its Enterprise plan). A line for existing, paying, or enterprise customers only is not a YES, and says nothing about other callers: with limited hours for everyone else the answer is NO, and with nothing else found there is no fact. A plumber's emergency line that anyone may call stays a YES.

## Requirements

### Part 1: migration `0090`

- **FR-001**: The well-known fact `phone_answered_any_hour` (`YES_NO`) in `enrichment_key`, with a description that begins "Answers:", names the question, and states decisions 2 to 5.
- **FR-002**: Question 224 gets `enrichment_key` `phone_answered_any_hour` and `company_wide` 1. It keeps its id, prompt, section (`NEED`), weight, service (`agentic-systems`), and offering (`ai-phone-assistant`).
- **FR-003**: The migration asks for a rescoring (`rescore.requested`).
- **FR-008**: The migration sets `ai.research.max_searches` to 16 where it is still 5.

### Part 2: code

- **FR-009**: Migration `0091` puts decision 7 in the description of the fact, which the facts step reads. The prompts ask who may call each line.
- **FR-010**: Migration `0092` puts the rule of decisions 2, 3, and 7 in `help` of question 224, which a scoring model gets with the question. When research gives no fact, a model judges the question from the dossier, and in the real run of 2026-12-22 it answered YES for a hotline "only for enterprise customers".
- **FR-004**: `src/prompts/research.md` and `src/prompts/research-pages.md` ask when the business answers its phone, and for its phone hours and opening hours as they are stated, with the source of each. When none is found the dossier says only that.
- **FR-005**: Code answers question 224 from the fact (`scoring.fact_answer`), and the company's answer is `scoring.company_answers`. Neither needs new code.
- **FR-006**: Tests: the key is seeded and the question points at it and is company-wide; `fact_answer` answers from a YES and from a NO, and gives nothing for no fact; both prompts ask for it.
- **FR-007**: A real run on the preview with Claude Sonnet 5.5 (it searches) and with gpt-oss-120b (it reads the site's pages), and what they cost, in the pull request of Part 2. Ed runs `./test-ai.sh`, since a cloud session cannot reach the preview.

## The action of each endpoint

No endpoint changes.

## How this breaks (design for failure)

| Question | Answer |
| --- | --- |
| Part 1 is live and Part 2 is not | The facts step already reads the key, so a dossier that happens to mention hours gives the fact. Otherwise a model judges the question, as today. |
| Two properties differ | YES wins for the company, and each property keeps its own answer. |
| A listing's hours are old | The fact carries its source, and a person's fact replaces it. |
| A 24-hour line for paying customers only | Not a YES (decision 7). A directory's "9 AM to 5 PM" for the main number then makes it NO. |
| "Open 24 hours" with no word about the phone | No fact: it is not a limited hour and says nothing about calls. |
| A run costs more than the daily budget | Runs that Carmen starts wait as `HELD` when their estimate, the average of the last runs of the model, does not fit in `ai.daily_budget_usd`, and Ed gets the day's email. About one company a day is researched by itself, or none if the estimate is over $2. A run that a person starts is never held. |
