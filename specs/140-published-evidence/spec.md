<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: A NO rests on something published

**Feature Branch**: `claude/project-thread-pprfk6`

**Created**: 2026-12-22

**Status**: Part 1 (migration `0100`) and Part 2 (code and prompts) built. Part 3 (removals) follows when Part 2 is live.

**Input**: Ed asked whether the different rules of the questions for a NO had caused problems. They had. `online_checkout` and `newsletter` never got a NO from research, `regular_blog` got one when no blog was found, and the other questions needed evidence. On the preview, models gave a NO for announcements, prices, and a blog because they saw none, whatever the wording said.

## Decisions (Ed, 2026-12-22)

1. One standard of evidence holds for every yes-or-no question that research or a model answers:

   | Answer | When |
   | --- | --- |
   | YES | The company published something that shows it. |
   | NO | The company published something that shows the opposite, such as "call for an estimate" or only a gmail.com address. |
   | Unknown | Neither was found. |

2. There is no exception. `online_checkout` and `newsletter` can get a NO from published evidence, which replaces decisions 1 to 3 of `specs/131-research-yes-only/spec.md` and the NO rule of `specs/137-newsletter/spec.md`. That no blog was found is unknown, which replaces the last case of decision 2 of `specs/138-regular-blog/spec.md`.
3. Code checks that each NO comes with its evidence, because models do not reliably follow the wording.
4. It is a standing rule for every similar question from now on.

Readings of these decisions, made while building:

5. "Every question" includes the yes-or-no questions with no fact of their own, such as "Do they have enough new leads?", and facts under a key that the table does not know. FAIL for Core Web Vitals is a NO. Ratings, numbers, and choices are not yes-or-no answers.
6. What counts as a NO for the questions that had none: for checkout, the company takes no orders or payments online, or tells customers to order or pay by phone, by mail, or in person; for the newsletter, the company says that it sends none or has stopped, or the newest issue in its archive is older than 12 months; for a form on their own site, the company tells customers to call or email for a request, or links them to a form on another site.
7. An old newest post or news item shows a NO only when newer ones are not said to be possible. A page that was read in part shows nothing about what is above that part.
8. Limited hours stay a NO for the phone question (`specs/132-phone-answered/spec.md`): they are published.

## Requirements

### Part 1: migration `0100`

- **FR-001**: The description of `online_checkout`, `newsletter`, `regular_blog`, `contact_form_on_site`, and `recent_announcements`, and the `help` of questions 219, 220, 228, 229, and 231, state the rule. A unit test holds that every NEED question with a rule says that nothing found is not a NO, and that no exception is left. The SRT domain `UNKNOWN_REASON` gets the code `NO_EVIDENCE`. The migration also holds the new wording of question 226 (`specs/135-online-quotes/spec.md`, decisions 9 and 10). No stored answer changes: production has no company, and the preview has no NO of a real model in effect.

### Part 2: code

- **FR-002**: A model gives with each yes-or-no fact or answer a `quote`, the words that show it, before the value (`ai.FACTS_SCHEMA`, `ai.ANSWERS_SCHEMA`).
- **FR-003**: `src/evidence.py`, which is pure, decides whether a quote shows a NO: a part of it, of at least 8 characters, stands in a sentence of what the model read, and neither that sentence nor the quote's own says only that something is missing or was not found. Quotation marks, dashes, spaces, and emphasis are compared in one form. A sentence that has "no" in it still counts when the company speaks or gives an instruction in it, or when it holds an email address, a time, or a year ("The company publishes no price and tells customers to call for an estimate").
- **FR-004**: `ai.clean_facts` drops a research NO whose quote does not stand in the dossier, for every key. The quote goes into the fact's notes, so a person reads it with the answer. The drop is logged (`carmen_no_without_evidence`). A NO for `recent_announcements` also needs an old date: its notes or its quote name one (`specs/139-recent-announcements/spec.md`, FR-012), and neither they nor any sentence about news in the dossier names a date in the last 12 months (`evidence.news_is_old`). On www.katzsdelicatessen.com gpt-oss-120b gave a NO from the company's own post of 2022, while the newest item of the page was from 2026-11-06; by decision 8 of that spec a recent item of any kind is no NO. FR-005 holds a scoring model to the same.
- **FR-005**: `runs.without_unshown` takes a scoring model's NO without such a quote out of the run's answers, for every yes-or-no question. The question stays unknown and is in no score. It gets a row in `ai_run_unknown` with the reason `NO_EVIDENCE` and the model's words, and the run's timeline entry counts it.
- **FR-006**: Jev quotes nothing. It is asked a third question for each yes-or-no question (`ai.NO_SHOWN`): whether the material states something that shows the NO. Below `ANSWERABLE_AT` its NO is unknown, with the reason `NO_EVIDENCE`. This is the model's judgment and not a check of words.
- **FR-007**: A person's fact and a service's fact (`add_facts`) are not changed. A NO that code takes from a stored fact or a measurement needs no quote.
- **FR-008**: The four prompts state the rule. The research prompts ask for the company's own words for a NO.
- **FR-009**: The column `enrichment_key.research_may_say_no` is no longer read. The counts of a run and of a model have `unknown_no_evidence` in place of `unknown_person_only`, and the reports have the finding `NO_EVIDENCE` in place of `PERSON_ONLY`.
- **FR-010**: Real runs on the preview with Claude Sonnet 5.5, gpt-oss-120b, and Jev follow, and what they cost goes in the pull request of Part 2.

### After the first real runs (2026-12-22)

- **FR-012**: A denial of any kind is no evidence, not only "no" and "not found": "the website does not currently support online purchases" is a reader's conclusion. An offer such as "free, no-obligation estimate" is no denial. For the questions about one kind of published thing (`evidence.KINDS`: price, booking, form, checkout, email, phone, newsletter, blog) the quote must also be of that kind. For a price, a booking, or a form, the company asks customers to call, visit, or send a request; a price range, a starting price, or a phone number alone shows no NO. A new fact key whose NO rests on one kind of thing gets an entry.

- **FR-013**: A YES to `regular_blog` needs a date in the last six months in what the model read, and a YES to `recent_announcements` one in the last 12 months (`ai.RECENT_YES`, `evidence.is_recent`). The date must stand in a part of the report, from one heading to the next, that is about posts or news, so that the date of a review or an event does not count. The dates that the prompt gives (the day of the run and the start of the last 12 and six months) do not count, because a report can repeat them. A month with no day counts when any of its days would. Without such a date the research fact is dropped and logged (`carmen_yes_without_evidence`), and a scoring model's YES is unknown with a note and no reason code. On bravoroof.com gpt-oss-120b called a post of 2025-11-03 one of the last six months on 2026-12-22. The date can still be that of another item in the same part, so this finds a YES that cannot be right and not every wrong one.
- **FR-014**: A YES to `phone_answered_any_hour` needs a sentence about calls in what the model read that says they are answered at any hour ("Available 24 Hours 7 Days a Week" with the phone number), or who answers them after hours (`evidence.is_any_hour`). Being open 24 hours says nothing about the phone (`specs/132-phone-answered/spec.md`), and 24 hours on some days only is not any hour. When the report says "24 hrs on weekends", its own summary "a 24-hour phone line" does not count either. Without such a sentence the YES is treated as in FR-013. On katzsdelicatessen.com, which is open from 8 to 11 on weekdays, gpt-oss-120b answered NO in one run of 2026-12-22 and YES in the next. A line for existing customers only is still held by the wording alone.
- **FR-015**: A YES to "Are they active on social media?" needs a date in the last three months in a part of the report about social media, and a YES to "Is the business listed on Google Maps with a claimed profile?" a sentence that says the listing on Google is claimed or verified, or that the owner replies to reviews there (`evidence.is_claimed`). A link shows neither. In the real runs up to 2026-12-22 models answered YES from links alone. Migration `0103` gives both questions `help`, and the keys `social_media_active` and `google_business_profile`, by which code checks the YES. Research records either fact when a report happens to hold it, and its prompts do not ask for them yet: issue #388 adds code that reads posts, and issue #319 the search for the listing. Until then most companies have no answer to either question. Hours and photos, which issue #319 calls signs of a claim, do not count, because Google and its users add them too.

### Part 3: removals

- **FR-011**: Migration `0101` drops `research_may_say_no`, turns the rows with the reason `PERSON_ONLY` into `NO_EVIDENCE`, and removes that code. The note of such a row stays as it was written.

## The action of each endpoint

No endpoint is added and no action changes. The answers named in FR-009 change.

## Tried directly on gpt-oss-120b (2026-12-22)

With stored dossiers of www.gtplumber.com and www.katzsdelicatessen.com, and the rule in the prompt, the model still gave a NO for up to eight questions of one site because nothing was found, and quoted the sentence that says so. So the wording alone does not hold the rule. The quotes of those runs are the cases of the unit tests.

## How this breaks (design for failure)

| Question | Answer |
| --- | --- |
| Part 1 is live and Part 2 is not | The old code still drops a NO for `online_checkout` and `newsletter`. A blog that was not found may still get a NO. |
| A model quotes words that are there and show nothing | For a key in `evidence.KINDS` the question is unknown unless the words are of the right kind (FR-012). Otherwise the NO is kept: code does not know what words mean. The quote is shown with the answer, so a person can see it. |
| The dossier itself reports something wrongly | The quote is held to the dossier, not to the company's page. |
| A model has the evidence and quotes the wrong sentence | The NO is lost and the question is unknown, which lowers no score. |
| A company says "no online orders" in words that read like a finding | Unknown, unless the sentence holds "we", "our", "us", or an instruction. A person's fact answers it. |
| An older NO is in effect and a new run finds nothing | The older answer stays, as for every question that a run does not answer. |
