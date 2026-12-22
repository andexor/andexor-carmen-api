<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Research looks for an online price or quote

**Feature Branch**: `claude/project-thread-c5wfzb`

**Created**: 2026-12-22

**Status**: Built: Part 1 (migration `0095`) and Part 2 (the prompts and the pages that are read); the real runs on the preview are in the pull request of Part 2.

**Input**: Issue #323. In the real runs of 2026-12-09 most models left the question "Can customers get a price or a quote online without waiting?" (`00000000-0000-4000-8000-000000000226`, `specs/119-seed-offerings/spec.md`) unanswered, because research never looked. It is the question of the offering Quotes and Proposals.

## Decisions (Ed, 2026-12-22)

1. YES is any published price for something the company sells: a price list, a price on a product or a service, a starting price ("from $99"), a price range, or a typical cost, also when the real price needs a call or a visit. A calculator or a form that gives a price at once is a YES too.
2. NO is a company that tells customers to call, email, visit, or send a form for a price or an estimate, when no price was found. This changes the text of issue #323, which wanted an outright statement. Some of these NOs will be wrong; a person's fact corrects one.

Carried over from `specs/133-online-booking/spec.md`, and told to Ed with the first question:

3. The question is company-wide (`specs/128-online-checkout/spec.md`): the company is YES when any property that counts says YES, and the answer names that property.
4. Nothing found is no fact and never a NO (`specs/072-add-ai-models/spec.md`). A phone number or a contact form that says nothing about prices is nothing found. Research may record NO for this key (`enrichment_key.research_may_say_no` stays 1): a stated way to get a price is evidence, not an absence.
5. The customer is anyone: prices that only existing customers can see, as behind a customer login, are not a YES and say nothing about others.
6. A form whose answer staff send later is not a YES (issue #323).

Readings of these decisions, made while building:

7. One published price is enough, also when the company quotes other things it sells by hand. A menu with prices and an online shop's prices count.
8. A discount, a coupon, and a "free estimate" give no price, so they are not a YES. A price that a listing or an article guesses for the company is not published by it, so it is not one either; the company's own page in a shop or a tool that it links to is.

Changed by Ed later the same day, after the real runs on www.kirkeyroofing.com and www.bravoroof.com:

9. The question is "Can customers find out online what their own order or job will cost?". YES is a set price for something the company sells, or a calculator or a form that gives a price at once. This replaces decision 1: a starting price ("from $99"), a price range, and a typical cost, also of the company's own jobs, are not a YES, and a figure for the industry or the area is not one either ("It's a general rough estimate, nothing a consumer should construe as an estimate specific for them"). Such a figure is no evidence for a NO: beside an instruction to call, email, visit, or send a form for a price the answer is NO, which rests on the instruction (`specs/140-published-evidence/spec.md`), and alone it gives no fact.
10. A reading of decision 9: a price by the hour or by the square foot with no total does not tell customers what their own job will cost, so it is not a YES. One set price is still enough when the company quotes other things by hand (decision 7).

11. A list that has one set price is a YES, also when its other prices are starting prices (decision 7). In the real runs of 2026-12-22 gpt-oss-120b read the list of www.jjsbarber.com ("Cut $30+up", "Line Up $20") twice: once as set prices, a right YES, and once as starting prices, a wrong NO whose evidence was "Cut $30+up". Both research prompts now say that one set price is enough and what to write. An amount is no evidence for a NO (decision 9), so the facts and the scoring prompt ask for the words that send customers to the company for a price. In direct trials, 5 of 5 dossiers of a made-up page with the same kind of list call its prices set prices, and the facts step quoted "Free, no-obligation estimate" for www.bravoroof.com in the 2 trials that finished, where the real run had quoted a range. A dossier that still calls such a list starting prices gets a wrong NO from the prompt alone (2 of 2); the check of `src/evidence.py` is where code refuses an amount as evidence.

Migration `0100` holds the new question, description, and help, and both research prompts ask which kind of figure the company gives.

## Requirements

### Part 1: migration `0095`

- **FR-001**: The well-known fact `online_quotes` (`YES_NO`) in `enrichment_key`, with a description that begins "Answers:", names the question, and states the decisions.
- **FR-002**: Question 226 gets `enrichment_key` `online_quotes` and `company_wide` 1. It keeps its id, prompt, section (`NEED`), weight, service (`agentic-systems`), and offering (`quotes-and-proposals`).
- **FR-003**: The migration puts the same rule in `help` of question 226, which a scoring model gets with the question when research gives no fact (`specs/132-phone-answered/spec.md`, FR-010).
- **FR-004**: The migration asks for a rescoring (`rescore.requested`).

The limit of searches (`ai.research.max_searches`) stays 16, which `specs/132-phone-answered/spec.md` set for issues #319 to #328.

### Part 2: code

- **FR-005**: `src/prompts/research.md` and `src/prompts/research-pages.md` ask how a customer learns a price, with the source. When nothing is found the dossier says only that.
- **FR-006**: `pages.pick_links` also reads the pages of the same site whose address or label matches `pages.PRICING` (pricing, rates, plans, a quote, an estimate, a menu, and the like). The limit of pages (`ai.research.max_pages`) does not change.
- **FR-007**: The text of a page shows where a link that matches `pages.PRICING` goes when its address names its host, as it does for a booking link: a quote tool is often on another host.
- **FR-008**: Code answers question 226 from the fact (`scoring.fact_answer`), and the company's answer is `scoring.company_answers`. Neither needs new code.
- **FR-009**: Tests: the key is seeded and the question points at it and is company-wide; `fact_answer` answers from a YES and from a NO, and gives nothing for no fact; both prompts ask for it; a pricing page is read, and a quote link's address is shown.
- **FR-010**: Real runs on the preview with Claude Sonnet 5.5 (it searches) and with gpt-oss-120b (it reads the site's pages), and what they cost, in the pull request of Part 2. Ed runs `./test-ai.sh`, since a cloud session cannot reach the preview.
- **FR-011**: The room kept for the prompt around the pages (`ai.PROMPT_TOKENS`) goes from 1,500 to 2,000 tokens, because the longer prompt no longer fit it. A model with the smallest context gets 500 tokens less of page text.
- **FR-012**: An invitation to call for an estimate is reported and gives a NO (decision 2). In the real run of 2026-12-22 on www.gtplumber.com, whose title on every page is "CALL TODAY FOR YOUR FREE ESTIMATE...", gpt-oss-120b wrote a dossier without it, and no fact followed. Both research prompts now name that phrase as an instruction to call, no longer name a "free estimate" next to a discount as something that is not a price, and give the sentence to write, in the words of the fact's description. `src/prompts/facts.md` says that an instruction the dossier reports is something that was found. In direct trials the changed research prompt reported the invitation in 6 of 6 dossiers. From a dossier that reports it plainly, the facts step gave the NO in 7 of 10 trials with the changed `facts.md` and in 5 of 15 without it. When the fact is still missing, the scoring model judges the question from a dossier that now holds the evidence. `ai.PROMPT_TOKENS` goes from 3,000 to 3,500, because the prompt, with what issue #328 added, no longer fit.

## The action of each endpoint

No endpoint changes.

## How this breaks (design for failure)

| Question | Answer |
| --- | --- |
| Part 1 is live and Part 2 is not | The facts step already reads the key, so a dossier that happens to mention prices gives the fact. Otherwise a model judges the question by its `help`. |
| Two properties differ | YES wins for the company, and each property keeps its own answer. |
| The company publishes one price and quotes the rest by hand | YES when it is a set price (decisions 7 and 9), although staff still write most quotes. A person's fact corrects one that matters. |
| Prices are put on the page by a script, or are in a PDF | A model that reads pages does not see them, because no script is run and no PDF is read. If the page also says "call for a quote", the fact is a wrong NO; a model that searches, or a person's fact, corrects it. |
| A site has many pages that match | The limit of pages holds, and pages nearer the top of the site come first, as before. |
| A link's address carries text meant for the model | It is page text like the rest: between the `pages` tags, declared to be data, with the prompt's own tags taken out (`ai.render`). |
