<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Research records some facts only as YES

**Feature Branch**: `claude/project-thread-usktpv`

**Created**: 2026-12-21

**Status**: Part 1 (migration `0089`) and Part 2 (code) built. Part 3 (scoring, migration `0094`) built 2026-12-22.

**Changed later**: Replaced by `specs/140-published-evidence/spec.md` (Ed, 2026-12-22): a NO needs published evidence, for every question, and none is only a person's.

**Input**: The real run of #376 (issue #375) on www.cloudflare.com. gpt-oss-120b proposed `online_checkout = NO` from the pages it read, although the prompt tells it to say only that it found none (`specs/128-online-checkout/spec.md`). Cloudflare takes payment on dash.cloudflare.com, so the NO counted a need that is not there.

## Decisions (Ed, 2026-12-21)

1. Research may record `online_checkout` only as YES. A NO comes only from a person. Pages that were read, or searches that were made, never show that something is absent, and a source that says so outright is extremely rare.
2. The rule is data, not a list in code: a column of `enrichment_key` says which keys research may record as NO. Rejected: a stronger prompt alone (the model ignored the present wording) and leaving it as it is.

3. (2026-12-22) The same holds in scoring. In a later run gpt-oss-120b researched www.cloudflare.com and proposed no fact, as decided, but the scoring model then judged the question from the research report and answered NO, because none was seen. The question tells the model the rule, and code does not use a model's NO there. Rejected: the wording alone, as in decision 2.

## Requirements

- **FR-001**: `enrichment_key.research_may_say_no` is 1 by default and 0 for `online_checkout` (migration `0089`, Part 1). The key's description says so.
- **FR-002**: For a key with `research_may_say_no` 0, `ai.clean_facts` drops a NO that a research run proposes, whatever the model and whether it searches. Every other value of such a key is kept. (Part 2.)
- **FR-003**: A person's fact and a service's fact (`add_facts`) are not changed: a person may record NO.
- **FR-004**: Something research did not find is never a fact, so the question stays unknown until research finds checkout or a person answers it.

- **FR-005**: The column `research_may_say_no` decides for scoring too: a question whose `enrichment_key` has 0 there gets no NO from a model.
- **FR-006**: `runs.without_person_only` takes such a NO out of a scoring run's answers, whatever the model. The question stays unknown and is in no score. It gets a row in `ai_run_unknown` with the reason `PERSON_ONLY` (new in the SRT domain `UNKNOWN_REASON`), the model's words, and its numbers, and the run's timeline entry counts it. It is no failure of the run. A YES is kept, and so is a NO that code takes from a fact a person entered (FR-003).
- **FR-007**: The question's `help`, which a scoring model gets with the question, says when the answer is YES and that it is never NO (migration `0094`).
- **FR-008**: The counts of a run and of a model have `unknown_person_only`, and the reports on the models have the finding `PERSON_ONLY`, with `counted` false.

## The action of each endpoint

No endpoint is added and no action changes. The answers of the run routes, the model statistics, and the model reports gain what FR-008 names.

## Ship plan

Part 1 is migration `0089` alone (Ed reviews). Part 2 is the code in `ai.clean_facts` and `runs.research_statements`, with tests. Part 3 is migration `0094` with its code in one pull request: the migration only adds, and no stored answer changes (production has no answer to this question, and the preview has no NO).
