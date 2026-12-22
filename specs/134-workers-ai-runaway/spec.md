<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: A Workers AI model that writes blank space without end

**Feature Branch**: `claude/project-thread-x6v74r`

**Created**: 2026-12-22

**Status**: Built; the real runs on the preview are in the pull request.

**Input**: Issue #397. On 2026-12-22 two research runs of `https://www.gtplumber.com` by `@cf/openai/gpt-oss-120b` timed out on the preview: one at Workers AI (error 3046, after 252 seconds), and one at Carmen's limit of 300 seconds.

## The cause

Research with a Workers AI model is two requests: the dossier in prose, then its facts, held to a JSON schema. The second request told the model what to list and never said that the answer is JSON. The schema was enforced all the same. JSON allows any amount of blank space between two values, so a model that does not expect JSON can write blank space, which the schema always permits, until its token limit.

Measured on 2026-12-22 with direct requests to the model, with the prompt and the schema of the facts step and the dossier that Claude wrote of gtplumber.com (the failed runs stored none of their own):

| Prompt | Dossier | Answers that ended properly |
| --- | --- | --- |
| As it was | gtplumber.com | 0 of 6: all reached the limit given, 5 of them in blank space and 1 in a badly escaped text |
| As it was | jjsbarber.com | 2 of 2 |
| With the JSON form stated | gtplumber.com | 8 of 8, in 13 to 39 seconds, with 1,749 to 2,436 tokens |
| With the JSON form stated | jjsbarber.com, cloudflare.com | 2 of 2 |

The Worker log agrees: in the second failed run an answer was cut off at 16,000 tokens after 244 seconds, and Carmen asked again for 32,000, which could not finish in the 56 seconds left. In the first run the dossier had arrived (1,594 tokens in, 1,649 out), and a later request timed out. The log did not name the requests, so that these were the facts requests is the likely reading, not a recorded fact.

## Requirements

- **FR-001**: `src/prompts/facts.md` and `src/prompts/scoring.md` state the JSON form of the answer. Both are held to a schema and neither said so. Claude reads the same prompts, and the form is the one its schema already asks for. A new prompt whose answer is held to a schema states the form too.
- **FR-002**: The first limit of a Workers AI request with a JSON shape is `ai.JSON_TOKENS` (8,000), or less for a model with a small window. The dossier's limit is unchanged.
- **FR-003**: An answer that was cut off in blank space (`ai.ran_on`) is asked for once more with the same limit, not twice the limit: more room does not help it. Any other answer that was cut off is asked for with twice the limit, as before (`specs/072-add-ai-models/spec.md`, FR-010). A second failure fails the run.
- **FR-004**: The Worker log has the time of the page reads (`carmen_site_read`) and of each Workers AI request with its tokens (`carmen_workers_ai_reply`), named `dossier`, `facts`, or `answers`. A failure of a request names it in the run's message.
- **FR-005**: A run that `ai.run.timeout_seconds` ends keeps the usage of the replies that had arrived, so their cost counts in the daily AI budget. `ai.paying` raises `ai.Stopped`, a cancellation that carries the usage, and `process_run` reads it. This holds for every adapter that uses `paying`.
- **FR-006**: No run falls back to another model.

## The action of each endpoint

No endpoint changes, and no migration.

## How this breaks (design for failure)

| Question | Answer |
| --- | --- |
| The model runs on all the same | It stops at 8,000 tokens and is asked once more. A second time fails the run, with the tokens of each reply stored. |
| A model thinks for more than 8,000 tokens before it answers | The answer is cut off with no blank space at its end, and is asked for again with 16,000. |
| The time limit ends a request in progress | What that request had written is not known and not counted. The replies before it are. |
| Workers AI is slow | The run fails as before, and its message and the log now name the request. |
