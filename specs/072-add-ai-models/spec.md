<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: The AI models, their list prices, and runs that fail clearly

**Feature Branch**: `165-add-ai-models`

**Created**: 2026-11-30

**Status**: In progress.

**Input**: Issue #165. Ed reviewed a report on new models on 2026-11-30 and asked for all the recommended ones except Claude Opus 5.5, because of its price. This spec adds to `specs/011-ai-adapter-workers-ai/spec.md` and `specs/012-ai-adapter-typesafe/spec.md`. Where they differ, this spec governs.

**Changed 2026-12-01**, after the real runs, at Ed's request: the models that failed or were worth little are removed, each model gets its list price, and the failures seen are prevented. Migration 0035 added seven models and had already reached the preview, so migration 0036 removes the ones that are not kept; 0035 is not edited.

## User Scenarios and Testing

### User Story 1 - Only models that are worth using are offered (Priority: P1)

**Independent Test**: The unit tests of the class `ModelCatalog`.

1. **Given** both migrations have run on a database with no run of a removed model,\
   **When** the models are listed,\
   **Then** the removed models are gone.
2. **Given** a removed model that has a run,\
   **When** the migration runs,\
   **Then** its row is kept, disabled, with its run, and a default that named a removed model names Claude Sonnet.

### User Story 2 - Each model shows its list price (Priority: P1)

**Independent Test**: `GET /api/v1/ai/models`.

1. **Given** the models that are left,\
   **When** they are listed,\
   **Then** each but the stub has its input price and its output price.

### User Story 3 - A failure never looks like a result (Priority: P1)

**Independent Test**: The unit tests named under "How this breaks".

1. **Given** a model that fails, answers nothing, or does not finish,\
   **When** its run is processed,\
   **Then** the run is `FAILED` with a reason that is safe to show, and a proposals job tries the next model.

## Requirements

### The models that are left

| Model | Research | Scoring | Input, $ for 1M tokens | Output |
| --- | --- | --- | --- | --- |
| Claude Sonnet 5.5 (plus $10 for 1,000 web searches) | yes | yes | 2.00 | 10.00 |
| gpt-oss-120b | yes | yes | 0.35 | 0.75 |
| GLM-5.3 | yes | yes | 1.40 | 4.40 |
| Llama 3.3 70B | yes | **no** | 0.293 | 2.253 |
| Jev 1.14.0 | no | yes | 0.042 | free |
| Claude Haiku 5.5 (plus searches; 0.50 / 2.50 above 100,000 prompt tokens) | yes | yes | 0.10 | 0.50 |
| DeepSeek V4.1 Flash | yes | yes | 0.30 | 1.20 |

The stub has no price. The prices are the list prices of 2026-11-30.

Claude Haiku 5.5 is kept. Its web search gave nothing in four real runs, and the old code ended each `SUCCEEDED`. The cause was not the website: see "Claude's web search" below.

### Models tried and not kept

| Model | Why | List price then, in / out |
| --- | --- | --- |
| GLM-4.7-Flash | The research run failed after 360 s: Workers AI request timeout | 0.06 / 0.40 |
| Qwen 3.8 27B | The research run failed after 221 s: the same timeout | 0.45 / 3.20 |
| Gemma 4 26B | It worked, but was far slower than the others: 151 s for research and 128 s for scoring | 0.10 / 0.30 |
| Clef | Compared with Jev below: no difference in any answer that both gave, at about 15 times Jev's cost for each run | 0.24 / free |
| Clef-flash | The same, at about 2.4 times Jev's cost, with more answers that rest on weak evidence | 0.038 / free |
| Hermes | Never ran: not in the Workers AI catalog since feature 011 | none |

Claude Opus 5.5 was not tried, because of its price. Llama 3.3 70B is kept for research only: it answered no scoring question (feature 011).

- **FR-001**: Migration 0036 removes each model of the table above that no run names. One that a run names is kept, disabled, with a note: a run is history, and preview test data is never deleted. A default that named a removed model, or Llama for scoring, is set to Claude Sonnet.
- **FR-002**: Llama 3.3 70B has `can_score` 0.
- **FR-003**: `ai_model` has `input_usd_per_mtok` and `output_usd_per_mtok`: US dollars for one million tokens, as prices are published (2, 0.35, 0.042). They are for Ed to read when ranking models, together with a weight; no money is calculated from them. NULL is not known, 0 is free. The database refuses a negative price. The API also refuses one above 1,000 and anything that is not a number with 400. Migration 0036 first stored millionths of a dollar; Ed refused that on 2026-12-01, and migration 0038 replaces the columns and carries the values over.
- **FR-004**: When an edit changes a model's provider or model id, a price that the same edit does not give is emptied, so no price is shown for another model.
- **FR-005**: The decision adapter and the context sizes of the removed models are removed. The code `WORKERS_AI_DECISION` stays, inactive, because a retired row on the preview names it. The TypeSafe judgments are still logged several to a line, because a log line is cut at 8,000 characters.
- **FR-006**: DeepSeek V4.1 Flash keeps its context size (1,048,576 tokens).

### Failures

- **FR-007**: Claude research with no web search that gave results fails before the facts request. The API answers 200 for a failed search; the error is a block in the reply. When some searches worked, the failed ones are logged.
- **FR-015**: Claude calls web search directly (`allowed_callers` `["direct"]`), without dynamic filtering, and the research prompt says how many searches it may make (`ai.research.max_searches`). The API's `max_uses` stays as the limit that holds. Direct search is the default for every model that can search (Ed, 2026-12-01). Today only the Claude adapter searches; the others read pages that Carmen fetches. An adapter that gets web search later calls it directly too.
- **FR-008**: A research run with no usable fact fails. A scoring run fails when the model gave answers and none of them can be used. A scoring run with no answer at all does not fail: the prompt tells a model to leave out what the material does not support, and Jev may leave every question unsettled (feature 012).
- **FR-009**: One run takes at most `ai.run.timeout_seconds` (300; from 30 to 600). All runs of one proposals job share 720 seconds, of the 900 that a queue delivery has, and no model is tried with less than 60 left. The job then sends its email with the failure, as before.
- **FR-010**: A Workers AI answer that was cut off at the token limit is asked for once more with twice the limit; the tokens of both are counted. The second limit never passes what the context window leaves beside the prompt, and there is no second try when that is no more than the first. A run that is still cut off fails. A Workers AI time-out (code 3046) says so in the run's error.
- **FR-011**: `ai.model_problem` decides whether the code can run a model: its provider has an adapter, and a Workers AI model has a context size in the code. Creating a model, switching one on, or changing its provider or model id is refused with 400 when it cannot run; a disabled one can still be edited. The edit is written only while the provider and the model id are still the ones that were checked, and is read again otherwise. Runs and the proposals job use the same rule.

### Which models a proposals job tries

This changes `specs/025-service-proposals/spec.md` (Ed, 2026-12-01).

- **FR-013**: There is no limit on the number of models. Migration 0037 removes the setting `proposal.max_tries`. A job tries every enabled model that can do a part, in order, until one succeeds or its time is used. Research stops trying with 180 of the job's 720 seconds left, so that scoring has time. With slow failures a job can still run out of time before the end of the list; it logs which model was not tried.
- **FR-014**: Every enabled model with `can_score` may score, whether it also researches or not. The models that only score come first: now Jev. Among them, and among the others, the default comes first, then the catalog order. So a job now scores with Jev before it tries the default scoring model, Claude Sonnet.

For research the order is as before: the default, then the catalog order.

### A NO on weak evidence

Ed's decision of 2026-12-01. It changes `specs/012-ai-adapter-typesafe/spec.md`.

- **FR-016**: A NO from Jev to a yes-or-no question is kept only when the companion question reaches 0.7, the threshold that a rating or a choice already needs. Otherwise, also when no companion was returned, the question is unknown: no answer, no points, no Need from it. A YES on weak evidence is kept and marked, as before.
- **FR-017**: Every judgment that Jev returns and that gives no answer is stored in `ai_run_unknown`: a NO on weak evidence, a rating or a choice on weak evidence (feature 012 dropped these without a word), and a yes-or-no that Jev is not sure of either way. The run's details and the comparison show it with no value and the note as its rationale, and the run's timeline entry says how many there are. Applying a run, the scores, and the model statistics do not read the table. It is written in the same batch as the run's answers, under the same condition, so a run that was ended while it worked stores no note either.
- **FR-018** (migration 0041): Beside the note, the row holds what a screen needs to show, sort, and filter, because Ed looks for results that were right and could not be proven, to improve the questions: `reason` (SRT `UNKNOWN_REASON`: `WEAK_EVIDENCE` or `NOT_SURE`), `leaning` and `leaning_probability` (for `NOT_SURE`, the probability of yes), `evidence` (the score of the companion question) and `evidence_needed` (the threshold then), and `question`, the wording as asked, so that a later change does not rewrite it. The API returns these on the run's details and the comparison.
- The note reads, for example: "Jev scored NO (0.86) on weak evidence, so this is left unknown. Asked "is there enough information to answer this?", Jev scored 0.07; 0.70 is needed. Jev had 0 facts and a research report of 2,129 characters."
- Weak is judged for each question by its own companion score. How many other questions the run answered plays no part. Jev gives scores and no reasons, so a note cannot say what was missing. The count of facts and the length of the report say what it had to read.
- A judgment that did not come back, or cannot be read, has nothing to note; it is in the Worker log.
- A language model marks no evidence, so FR-016 does not reach it. Its prompt tells it to leave out what the material does not support.
- On the six reports of the comparison below, 26 of Jev's 27 NO answers were marked weak. With this rule they are unknown, so research of that kind will seldom show a need.

### What an answer rests on, and the numbers of a run

Ed's decisions of 2026-12-01.

- **FR-019**: "Weak evidence" is Carmen's rule, not Jev's word. For each question Carmen also asks Jev whether there is enough information to answer it; Jev returns a score; Carmen calls the evidence weak when it is below 0.70, or missing. 0.70 is a chosen threshold. It has not been compared with checked answers. Every answer and note that says "weak evidence" says this too (`ai.WEAK_MEANS`), and the descriptions of the codes say it for a screen.
- **FR-020** (migration 0042): Each answer of a run stores `basis` (SRT `ANSWER_BASIS`): `STRONG`; `WEAK` (kept and counted in the scores, a YES on weak evidence); `FACT` (code took it from a fact, with no model); `NOT_RATED` (a model that gives no evidence score, which is every language model). It also stores the evidence score, the threshold, and the question as asked. The basis is set by code. Nothing a model writes can set it.
- **FR-021**: Every run shows six numbers: `answers_strong`, `answers_weak`, `answers_fact`, `answers_not_rated`, `unknown_weak`, `unknown_not_sure`. The model statistics show the same six over every run of a model. They are counted from the stored rows. The run's timeline entry says them in words. They count rubric questions, not research facts.
- **FR-023**: What Carmen knows goes into the note (Ed, 2026-12-01). To every note of a question left unknown, and to every answer on weak evidence, Carmen adds who wrote the research that was scored and whether it searched the web, and how often, or that only the company's facts were scored. For a question that is tied to a fact (`enrichment_key`), it adds whether that fact was among those the model was given, and its value.
- **FR-022**: This changes FR-024 of `specs/009-ai-runs/spec.md` (Ed, 2026-12-01). Applying a run, by a person or by the proposals job, replaces only the answers to the questions that the run answers. Every other current answer stays, whether a person or an earlier run gave it, with its own source, run, and time. A person clears an answer with `PUT /companies/{id}/answers` and the value null. The scores are computed from the answers that are then stored. The `DELETE` itself names what it removes.
- **FR-024** (Ed, 2026-12-01): Code takes a judged answer from the fact that the question is tied to (`enrichment_key`), and no model is asked that question, when the fact states an answer: its type suits the question (a yes-or-no question from a yes-or-no fact, or a code fact of `PASS` or `FAIL`; a rating from a rating; a number from a number; a choice from a code that is one of its choices), and its value is an answer of the question's type. Without such a fact the model is asked as before. The facts are those a measured question uses: the company's latest facts, with the scored research run's facts over them, and over those the latest fact for each key that a person entered (Ed, 2026-12-01: a person's fact beats a research model's). A fact whose key or value a person changes with `PATCH /facts/{id}` (WRITE) gets the source `MANUAL`; a change of its notes alone does not. A fact that only the checker measures is still the checker's. A key that the research run gives two different values for states nothing, and the model is asked. The answer's basis is `FACT`, and its rationale gives the fact, its value, and whether a person entered it, or it is from the research (and which) or from the company's other stored facts. A measured question keeps its own rule (`specs/021-measured-criteria/spec.md`). Jev's adapter no longer takes numbers from facts itself.
- **FR-025** (migration 0043, Ed, 2026-12-01: "I want to be able to identify it when it happens"): When a person's fact answers a question and the scored research says something else (compared without regard to case), the answer stores what the research said in `research_value`, the run and the comparison show it, the rationale says so, and the run's timeline entry names each such question with both values. A screen finds these by `research_value` alone. Nothing else sets it.
- The research facts that now answer questions are a research model's word. The prompt `facts.md` tells it that something not found, or not checked, is no fact, and never a NO, because missing evidence never counts as a need.
- Older runs have no basis, reason, or question, and count in none of the six. All test data is removed before launch, so nothing fills them in.

### For the UI

Notes from Ed for `andexor-carmen-ui`, to be designed there. Nothing of this is built yet.

1. **A score of 0 for lack of evidence must say so.** When Need is 0 because too little is known, the screen must say that there was not enough evidence, so that it is not read as "no need".
2. **Show every finding**, also those left out of the scores, with its note, reason, numbers, and the question as asked. Wherever "weak evidence" appears, show what it means. Ed uses this to improve the questions and the setup and use of the models, and to keep closing gaps.
3. **A dashboard that tells the story of a run**, in words, bar charts, line graphs, or both, from the numbers and the rows. An example in Ed's words, put in terms of questions: "Of 20 questions, 7 were answered. 3 rest on strong evidence, 3 on weak evidence, and 1 comes from a fact. 13 were left out: 5 for weak evidence and 8 because the model was not sure." It names the question and the answer of each strong one. A picture of this analysis can be put into a proposal.
4. **A separate report on the models with no company named** (anonymous), with sections for strong findings, weak evidence, and not sure, grouped by question and answer. It will likely need an endpoint of its own. A dossier, a note, or a free-text answer must not let a company be recognized in it.
5. **Mark where research differs from a person's fact** (`research_value`), with both values, so that Ed can see it and decide which is right.
6. **Show where each current answer came from, and how old it is.** An answer stays until a run or a person replaces it, so a company's answers can come from several runs. For an answer taken from a fact, show whether the fact is from research or stored.

### How this breaks

| What goes wrong | What the code does now | Unit test |
| --- | --- | --- |
| A web search fails inside a successful reply | FR-007 | `test_research_with_no_search_that_gave_results_fails_before_the_facts_request` |
| A model "succeeds" with nothing | FR-008 | `test_a_research_run_with_no_facts_fails`, `test_a_scoring_run_fails_when_no_answer_can_be_used_and_not_when_there_is_none` |
| A model is slow, or never answers | FR-009 | `test_a_model_that_does_not_finish_in_time_fails_the_run`, `test_a_job_with_no_time_left_tries_no_model` |
| A long-thinking model uses up the answer tokens | FR-010 | `test_a_cut_off_answer_is_asked_for_once_more_with_twice_the_room_and_both_are_counted`, `test_a_second_try_never_asks_for_more_than_the_window_holds` |
| A model the code cannot run is switched on | FR-011 | `test_a_model_the_code_cannot_run_is_not_enabled_and_a_bad_price_is_refused`, `test_a_model_is_not_enabled_when_it_became_another_model_in_between` |
| A price is wrong, or belongs to another model | FR-003, FR-004 | `test_a_model_that_becomes_another_model_loses_the_old_price`, `test_a_price_set_while_a_model_is_renamed_does_not_stay_on_the_new_one` |
| A research model writes NO for what it only failed to find, and code takes it as the answer | The prompt forbids it; each answer says it came from a fact, and which research. Code cannot tell such a NO from a real one | none: it is a model's behavior |
| A fact is linked to a question it does not answer, or the research gives two values | FR-024: the model is asked | `test_a_fact_answers_a_question_only_when_its_type_and_value_suit_it`, `test_code_takes_a_judged_answer_from_its_fact_and_asks_no_model_for_it` |
| An old answer outlives the evidence for it | FR-022 keeps it on purpose; it keeps its run and time, and a person can clear it | `test_applying_a_run_keeps_every_current_answer_that_the_run_does_not_replace` |
| Two deliveries of a run, or one that is stopped while it works | As before: one claim, and nothing of the result is stored unless the run is still `RUNNING` (features 009 and 064) | `test_a_run_that_was_failed_while_it_worked_stores_nothing` |

What is left, and why:

- **A run that is stopped at its time limit** has still been billed by the provider for the work it did, and its tokens are not recorded. The request to the provider cannot be called back.
- **A poor result that is not empty** passes these checks, for example two facts where fifteen were there to find. A person reviews every run that a person starts; the proposals job applies its scores unreviewed.
- **A list price goes out of date.** It is a record of 2026-11-30, changed by `PATCH /api/v1/ai/models/{id}` or a migration.
- **A model that the account cannot use** is found only by a call. The run fails with a safe message and the next model is tried.
- **The preview holds the migrations while the pull request is open**, as `CLAUDE.md` describes. This is the pipeline's rule, not the code of the API.

### Endpoints

None are added. `GET /ai/models` (READ) and `POST` and `PATCH /ai/models` (MANAGE) have the two price fields, and `POST` and `PATCH` answer 400 as in FR-003 and FR-011. `PATCH` answers 409 when the model changes again and again while it is edited.

### Testing

- **FR-012**: The unit tests make no network call, and `deploy-prev.sh` and the pipeline call no real model. Because the adapters changed, one real research and scoring run of each model with a changed adapter path is made on the preview.

### The size limits of Clef (2026-11-30)

Direct calls to the two models, with one fact hidden in repeated filler and a yes-or-no question about it. With no fact the answer was 0.01.

- Clef read the whole of an input of 62,561 tokens (the fact was found), and refused one that needed 65,769 with HTTP 413, "the maximum is 65529". Nothing was cut.
- Clef-flash read the whole of an input of 33,961 tokens, with the fact found at the start, at each quarter, and at the end, although its documented window is 24,576. At about twice that it refused the request. Nothing was cut at any size tried.
- `input_tokens` counts the state once and every question: about 4 bytes of ordinary text for each token, 1 byte of digits, and about 1 byte of the questions.

Cutting was never seen, but it is documented. The decision adapter that guarded against it was removed with the two models; this is kept for whoever tries them again.

### Real runs on the preview (2026-11-30)

`./ai-test.sh run`, website `https://www.cloudflare.com`, one run each. Clef and Clef-flash scored a dossier that Haiku researched in the same call. Costs are estimates from the token counts at list prices, plus $10 for 1,000 searches.

| Model | Result | Tokens in / out, research | Tokens in / out, scoring | Estimated cost |
| --- | --- | --- | --- | --- |
| Claude Haiku 5.5 | **Not usable.** All three research runs ended `SUCCEEDED`, but web search failed: each dossier read says that it did (input-format errors, then the call limit), and the runs proposed 0, 2, and 0 facts | 37,275 / 1,441 (first run) | 2,273 / 52 | $0.015 for the first run |
| DeepSeek V4.1 Flash | Succeeded: 15 facts, 6 answers | 5,496 / 11,914 | 2,867 / 3,063 | $0.021 |
| Gemma 4 26B | Succeeded: 5 facts, 4 answers. Slow: 151 s and 128 s | 5,046 / 6,136 | 2,394 / 5,741 | $0.004 |
| GLM-4.7-Flash | **Failed** in research after 360 s: `AiError: 3046: Request timeout` | - | - | not known |
| Qwen 3.8 27B | **Failed** in research after 221 s: `AiError: 3046: Request timeout` | - | - | not known |
| Clef | Succeeded: 8 answers in 1 s | - | 5,729 / 0 | $0.0014 |
| Clef-flash | Succeeded: 9 answers in 1 s | - | 5,532 / 0 | $0.0002 |

- When these runs were made, a server tool's error did not fail a Claude run: the API answers 200 with an error block, and the adapter did not look for one. FR-007 closes this.

### Claude's web search (2026-12-01)

With dynamic filtering Claude runs its searches from code of its own. On the preview, with FR-007 in place, a Sonnet run on `cloudflare.com` still ended `SUCCEEDED`: its dossier said that every search had failed with "Server tool use limit exceeded", it proposed 1 fact, and no search error was logged. The likely cause, not proven from the reply's blocks, is that the code asked for more searches than `max_uses` and lost the results of all of them. With direct calls (FR-015), each of three runs searched and none reported a failure:

| Run | Searches | Facts | Scoring answers |
| --- | --- | --- | --- |
| Sonnet, `cloudflare.com` | 4 | 6 | 8 |
| Haiku, `apache.org` | 2 | 10 | 6 |
| Haiku, `mozilla.org` (nothing earlier that day) | 5 | 7 | 3 |

These three were made before the prompt named the limit. With it named, a fourth run (Sonnet, `cloudflare.com`) used 5 searches, reported no failure, and gave 6 facts and 5 answers. Direct calls put every search result into the prompt, so research can read more tokens: this run read 116,984, the earlier Sonnet run 39,663, and the run of feature 010 54,134. Haiku's higher price starts above 100,000 prompt tokens. On the same day DeepSeek (12 facts, 4 answers) and gpt-oss-120b (9 facts, 4 answers) succeeded with the changed Workers AI adapter. With `ai.run.timeout_seconds` at 30, a DeepSeek research run failed after 30 seconds with "The model did not finish within 30 seconds", and the scoring run that waited for it failed with it. The setting was put back to 300.

### Jev beside Clef and Clef-flash (2026-12-01)

All three scored the same six research reports on the preview, three with detail (15, 10, and 5 facts) and three thin or empty (2, 0, and 0). Answers that code takes from a fact are not counted. The cost of all 18 runs was about $0.011.

| | Jev | Clef | Clef-flash |
| --- | --- | --- | --- |
| Answers | 44 | 48 | 57 |
| NO answers marked "weak evidence" | 26 of 27 | 27 of 28 | 41 of 41 |
| Need on the six reports | 0, 100, 0, 100, 100, 100 | 100 on all six | 100 on all six |
| Input tokens | 13,861 | 36,241 | 36,241 |
| Cost for each run, about | $0.0001 | $0.0015 | $0.0002 |

- Where two of the models both answered a question, they never differed (31, 34, and 40 shared answers).
- Jev left more questions unsettled. On two reports with detail, a weak NO that only Clef and Clef-flash gave raised Need to 100.
- **The weak-evidence NO is not a fault of Clef.** Jev does it too: on a report with no fact it gave 8 NO answers, each marked weak, and Need was 100. It followed from the rule of feature 012, which kept a yes-or-no answer however little evidence it rested on. FR-016 changes that rule. An earlier version of this spec laid it to the Clef models alone, from runs in which Jev was not tried.
- Ed saw these results on 2026-12-01 and decided to remove both Clef models.

### Out of Scope

- A ranking of the models by cost and weight. Ed reviews a ranking first.
- A price for web searches as a column of its own.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes, with no type errors and no network call.
- **SC-002**: The check `Preview and smoke test` passes.
- **SC-003**: The result of each real run is recorded here.

## Manual steps

None. No new key, account, gateway, or credit.
