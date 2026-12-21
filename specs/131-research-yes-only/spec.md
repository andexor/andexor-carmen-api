<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Research records some facts only as YES

**Feature Branch**: `claude/project-thread-usktpv`

**Created**: 2026-12-21

**Status**: Part 1 (migration `0089`) and Part 2 (code) built.

**Input**: The real run of #376 (issue #375) on www.cloudflare.com. gpt-oss-120b proposed `online_checkout = NO` from the pages it read, although the prompt tells it to say only that it found none (`specs/128-online-checkout/spec.md`). Cloudflare takes payment on dash.cloudflare.com, so the NO counted a need that is not there.

## Decisions (Ed, 2026-12-21)

1. Research may record `online_checkout` only as YES. A NO comes only from a person. Pages that were read, or searches that were made, never show that something is absent, and a source that says so outright is extremely rare.
2. The rule is data, not a list in code: a column of `enrichment_key` says which keys research may record as NO. Rejected: a stronger prompt alone (the model ignored the present wording) and leaving it as it is.

## Requirements

- **FR-001**: `enrichment_key.research_may_say_no` is 1 by default and 0 for `online_checkout` (migration `0089`, Part 1). The key's description says so.
- **FR-002**: For a key with `research_may_say_no` 0, `ai.clean_facts` drops a NO that a research run proposes, whatever the model and whether it searches. Every other value of such a key is kept. (Part 2.)
- **FR-003**: A person's fact and a service's fact (`add_facts`) are not changed: a person may record NO.
- **FR-004**: Something research did not find is never a fact, so the question stays unknown until research finds checkout or a person answers it.

## The action of each endpoint

No endpoint changes.

## Ship plan

Part 1 is migration `0089` alone (Ed reviews). Part 2 is the code in `ai.clean_facts` and `runs.research_statements`, with tests.
