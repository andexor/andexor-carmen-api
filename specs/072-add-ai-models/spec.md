<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: More AI models, and Cloudflare's decision models

**Feature Branch**: `165-add-ai-models`

**Created**: 2026-11-30

**Status**: In progress.

**Input**: Issue #165. Ed reviewed a report on new models on 2026-11-30 and asked for all the recommended ones except Claude Opus 5.5, because of its price. This spec adds to `specs/011-ai-adapter-workers-ai/spec.md` and `specs/012-ai-adapter-typesafe/spec.md`. Where they differ, this spec governs.

## User Scenarios and Testing

### User Story 1 - More models can research and score a company (Priority: P1)

**Independent Test**: `./ai-test.sh run <model id>` on the preview.

**Acceptance Scenarios**:

1. **Given** the migration has run,\
   **When** the models are listed,\
   **Then** the seven new models are there, enabled and runnable.
2. **Given** one of the four new open models,\
   **When** a research run is processed,\
   **Then** the page text is cut to that model's own context window, not to the smallest one.

### User Story 2 - A decision model answers the rubric (Priority: P1)

**Independent Test**: The unit tests of the class `DecisionAdapter`, and `./ai-test.sh run <Clef id> --research <model id>`.

**Acceptance Scenarios**:

1. **Given** a scoring run with Clef or Clef-flash,\
   **When** it is processed,\
   **Then** it asks the questions Jev is asked, and decides the answers by the same rules.
2. **Given** material that may not fit the model's context window,\
   **When** the run is processed,\
   **Then** the run is `FAILED` before any model is called, with a message that says the material is too long.
3. **Given** a reply whose input token count shows that the window was full,\
   **When** the run is processed,\
   **Then** the run is `FAILED` and no answer is stored.
4. **Given** more questions than one request takes (64),\
   **When** the run is processed,\
   **Then** they are sent in several requests, each criterion with its companion question, and the token counts are summed.
5. **Given** a failed call, or a reply with no answers,\
   **When** the run is processed,\
   **Then** the run fails or is asked once more, and nothing is guessed.

### User Story 3 - Nothing that runs by itself changes (Priority: P1)

**Independent Test**: The unit test `test_the_new_models_do_not_change_what_the_proposals_job_tries`.

**Acceptance Scenarios**:

1. **Given** the default models and `proposal.max_tries` of 3,\
   **When** the proposals job picks its models,\
   **Then** it picks the same three as before for research and for scoring. That job applies scores with no person in between, so a model that has not been compared yet must not come into it unasked.

## Requirements

### The models

| `model_id` | Provider | Research | Scoring | Web search | Sort order |
| --- | --- | --- | --- | --- | --- |
| `claude-haiku-5-5` | `CLAUDE` | yes | yes | yes | 7 |
| `@cf/deepseek-ai/deepseek-v4.1-flash-1017` | `WORKERS_AI` | yes | yes | no | 8 |
| `@cf/google/gemma-4-26b-a4b-it` | `WORKERS_AI` | yes | yes | no | 9 |
| `@cf/zai-org/glm-4.7-flash` | `WORKERS_AI` | yes | yes | no | 10 |
| `@cf/qwen/qwen3.8-27b` | `WORKERS_AI` | yes | yes | no | 11 |
| `@cf/cloudflare/clef` | `WORKERS_AI_DECISION` | no | yes | no | 12 |
| `@cf/cloudflare/clef-flash` | `WORKERS_AI_DECISION` | no | yes | no | 13 |

- **FR-001**: A migration MUST add the SRT code `AI_PROVIDER` / `WORKERS_AI_DECISION` and the seven rows, enabled. It only adds, so the code that runs while production is migrated keeps working: that code shows the two decision models as not runnable. A row whose provider and model id are already there is left as it is.
- **FR-002**: The sort orders come after every existing model but the stub. So the proposals job tries the same models as before while, for each job, at least `proposal.max_tries` older models are enabled and can do it. Disabling an older model, raising that setting, or naming a new model as a default brings a new model into the job.
- **FR-003**: `WORKERS_AI_CONTEXT` MUST hold the context window of each new open model: DeepSeek 1,048,576; Gemma 256,000; GLM-4.7-Flash 131,072; Qwen 262,144. The other rules of feature 011 hold for them unchanged.
- **FR-004**: Claude Haiku 5.5 runs on the Claude adapter with no change to it.

### The decision adapter

- **FR-005**: The provider `WORKERS_AI_DECISION` calls the `AI` binding with the row's `model_id` and the body `{"model": <the last part of the model id>, "state": ..., "questions": ...}`. It scores only, and refuses to research, whatever the row's flags say. The questions, thresholds, companion questions, and answer rules are those of Jev (`ai.typesafe_questions`, `ai.typesafe_answers`), in one place for both. A rationale names the model that judged ("Clef", "Clef-flash", "Jev"), from the model id and not from the label, which a person can edit.
- **FR-006**: The thresholds were set for Jev. Their fit for Clef is not known, so a comparison of the two on the same dossiers comes before a threshold is changed or Clef is made a default.
- **FR-007**: Cloudflare documents that a long `state` is cut to fit, and the reply does not say so. A score MUST NOT rest on cut material, so there are two checks, both against the documented window: Clef 65,536 tokens; Clef-flash 24,576; a model that is not in the table gets the smallest. Before the first call, every request is estimated as one token for each 2 bytes of the state's JSON text in UTF-8, plus one for each byte of the questions', and a run that would pass 90% of the window fails. Bytes, not characters, so that a script that takes one token for each character is not underestimated. After each call, a reply whose `input_tokens` reach 95% of the window fails the run, and so does a reply with no count. Neither is asked again.
- **FR-008**: One request takes at most 64 questions. More are split, in order, so a criterion and its companion stay together. The run's tokens are the sums.
- **FR-009**: A call that fails, fails the run with the kind of error; the provider's text is only in the Worker log. A reply with no `answers` object is unreadable output, and the run framework asks once more. Every judgment is logged (`carmen_decision_judgments`), 16 to a line, because a log line is cut at 8,000 characters. The same now holds for Jev, whose one line could be cut.
- **FR-010**: `model_id_used` stays the model id of the row. The reply names only the short selector, which says less.

### What was measured before the guard was written (2026-11-30)

Direct calls to the two models, with one fact hidden in repeated filler and a yes-or-no question about it. With no fact the answer was 0.01.

- Clef read the whole of an input of 62,561 tokens (the fact was found), and refused one that needed 65,769 with HTTP 413, "the maximum is 65529". Nothing was cut.
- Clef-flash read the whole of an input of 33,961 tokens, with the fact found at the start, at each quarter, and at the end, although its documented window is 24,576. At about twice that it refused the request. Nothing was cut at any size tried.
- `input_tokens` counts the state once and every question: about 4 bytes of ordinary text for each token, 1 byte of digits, and about 1 byte of the questions.

Cutting was never seen, but it is documented, and Cloudflare may change what it does. The checks stay inside the documented windows.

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

- SC-003 is not met for Haiku, GLM-4.7-Flash, and Qwen. They are enabled in the migration, so Ed was told (FR-012).
- A server tool's error does not fail a Claude run: the API answers 200 with an error block, and the adapter does not look for one. This is older than this feature.
- Both Clef models scored a dossier that held almost nothing, and still answered NO at 0.7 or more to most yes-or-no questions, each marked "weak evidence". The rule of feature 012 keeps such an answer. A NO counts as a need, so thin material raised Need to 100. Jev was not run on the same dossiers.

### How this breaks

- **Two at once, or half done**: a run is claimed and stored as before (feature 009); the adapter writes nothing. A split scoring run whose second request fails stores no answer.
- **A model that is not on the account, or refuses the request shape**: the run fails with a safe message and the log names the model.
- **A reasoning model that uses up the answer tokens**: the run fails as "cut off" (feature 011, FR-013).
- **The preview holds the migration while the pull request is open**: as `CLAUDE.md` describes. The migration is not edited after the first check; a correction is one more migration.

### Endpoints

None are added or changed.

### Testing

- **FR-011**: The unit tests give the decision adapter canned replies and make no network call. `deploy-prev.sh` and the pipeline call no real model.
- **FR-012**: Each new model is tried once on the preview with `./ai-test.sh`. A model whose runs cannot succeed is not left enabled without Ed being told.

### Out of Scope

- Claude Opus 5.5.
- A reasoning level for one model. DeepSeek and Qwen think at their own default.
- Making any new model a default, or putting one into the proposals job.
- Thresholds of its own for Clef.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes, with no type errors and no network call.
- **SC-002**: The check `Preview and smoke test` passes.
- **SC-003**: The result of a real run of each new model is recorded below.

## Manual steps

None. No new key, account, gateway, or credit.
