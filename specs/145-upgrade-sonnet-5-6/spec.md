<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Claude Sonnet 5.5 is upgraded to Sonnet 5.6

**Created**: 2026-12-22

**Status**: Both parts built; compared on the preview (2026-12-23).

**Input**: Ed, 2026-12-22: use `claude-sonnet-5-6` and retire `claude-sonnet-5-5`, as soon as the running tests are done, so that all of those tests use one model. This spec replaces the model named in `specs/main/011-answer-q8/spec.md`.

## What Anthropic says about Sonnet 5.6

Read on 2026-12-22 from the migration guide (`https://platform.claude.com/docs/en/models/sonnet-5-6/migration-guide`).

- **The same**: the list price ($2.00 in and $10.00 out for one million tokens), the context of 1,000,000 tokens, and the longest answer of 128,000 tokens.
- **Effort**: the default falls from `high` to `medium`. The guide says to name it, to start at `medium`, and to compare levels.
- **Answers in a JSON shape**: when the model's output never matches the schema, the API answers 200 with the stop reason `schema_enforcement_failed`. The output must be discarded, is billed, and the same request can succeed when it is sent again.
- **Thinking** cannot be turned off, and an edit of an earlier turn is refused. Carmen does neither: it sends no `thinking` field, and sends a paused search turn back unchanged.
- **Web research**: the model can make many searches for one question.

## Requirements

### Part 1: the Claude requests (issue #434)

- **FR-001**: Every request to Claude names its effort, `CLAUDE_EFFORT` in `src/ai.py`: `medium`. So an upgrade never changes it unseen. Sonnet 5.5 and Haiku 5.5 accept it too.
- **FR-002**: A reply with the stop reason `schema_enforcement_failed` is never read, not even when it holds whole JSON. It counts as output that cannot be read (`BadOutput`): the list of facts is asked for once more without a new search, and scoring is asked for once more by the run. A second failure fails the run. Every request is counted in what the run used.
- **FR-003**: The JSON of a reply is its last text block.
- **FR-004**: A refusal still fails the run. No fallback model is named, because a run never uses another model silently.

### Part 2: the model (issue #433)

- **FR-005**: A migration changes `model_id` from `claude-sonnet-5-5` to `claude-sonnet-5-6` in the row `00000000-0000-4000-8000-000000000001`, as migration `0076` did for Jev. The default models, the scripts, and the sort order name the row, so they need no change. No row names Sonnet 5.5 after that, so nobody can start it: it is retired.
- **FR-006**: Runs already stored keep the model that answered them, in `ai_run.model_id_used`. The report on the models counts by row, so it counts the runs of both versions together.
- **FR-007**: The prices of the row stay as they are.

## How does this break?

- **Part 2 goes live without Part 1**: runs work, with the default effort `medium`, but an answer that does not match the schema fails a run whose search was paid for. So Part 1 goes first.
- **Thinking uses up the answer's room** (`CLAUDE_MAX_TOKENS`, 16,000): the run fails with "cut off at the token limit". The most that a Sonnet 5.5 research run used, in all its requests together, was 9,123 tokens.
- **The model searches more**: `ai.research.max_searches` (16) holds it, and the daily AI budget holds the runs that Carmen starts by itself.

## Before production

- **SC-001**: `./test-unit.sh` passes.
- **SC-002**: Real runs with Sonnet 5.6 on the preview, on sites that Sonnet 5.5 researched on 2026-12-22, compared on facts, answers, evidence, searches, time, and cost. The result is written here. `CLAUDE_EFFORT` is changed only on that evidence.

What Sonnet 5.5 used for them, research and scoring together. Only the last run had the final code of pull request #431:

| Site | Searches | Tokens in | Tokens out | Seconds | Cost |
|------|----------|-----------|------------|---------|------|
| gtplumber.com, 20:09 UTC | 8 | 210,405 | 6,282 | 49 | $0.56 |
| d-mover.com, 20:08 UTC | 9 | 269,044 | 6,025 | 51 | $0.69 |
| splatterdash.com, 22:04 UTC | 12 | 481,235 | 10,302 | 78 | $1.19 |

## Real runs on the preview

2026-12-23, Ed, `./test-ai.sh run`: three runs with Sonnet 5.6, none failed. Each number is Sonnet 5.5 / Sonnet 5.6, research and scoring together.

| Site | Searches | Tokens in | Tokens out | Seconds | Cost |
|------|----------|-----------|------------|---------|------|
| gtplumber.com | 8 / 16 | 210,405 / 450,374 | 6,282 / 10,208 | 48 / 73 | $0.56 / $1.16 |
| d-mover.com | 9 / 16 | 269,044 / 403,203 | 6,025 / 8,691 | 51 / 64 | $0.69 / $1.05 |
| splatterdash.com | 12 / 16 | 481,235 / 618,156 | 10,302 / 11,957 | 78 / 86 | $1.19 / $1.52 |
| Together | 29 / 48 | | | | $2.44 / $3.73 |

- **Answers**: apart from the measured uptime, 5.5 answered 28 questions and 5.6 answered 36. Of the 28, 27 are the same. The other one, whether gtplumber.com takes appointments online, went from NO to unknown: 5.6 gave no evidence with its NO. No answer turned around.
- **Recommendations** are the same on all three: `REACH_OUT`, `SKIP`, and `MAYBE`.
- **A NO of 5.6 with weak evidence**: splatterdash.com has no form on its own site, shown by "Contact us online or call us at 678-373-8030". The quote does not show that. 5.5 left the question unknown.
- **Searches**: 5.6 used all 16 that `ai.research.max_searches` allows in each run. More searches put more text into the prompt, which is most of the higher cost. Only splatterdash.com was researched by both with the same prompts; its cost rose from $1.19 to $1.52.
- **Room for the answer**: at most 11,957 tokens in all requests of a run together, so no request came near its limit of 16,000.

## Endpoints

No endpoint is added, and no action changes.
