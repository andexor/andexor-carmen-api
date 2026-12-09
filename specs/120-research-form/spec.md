<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Research looks for a form on the company's own site

**Created**: 2026-12-09

**Status**: Built (#317).

**Input**: In the real runs of 2026-12-09 most models left the question "Can customers send a request or sign up through a form on their own site?" unanswered, because research never looked (`specs/119-seed-offerings/spec.md`).

## Requirements

- **FR-001**: The research prompt asks for a form that a customer fills in on the company's own pages, and for the pages that have one.
- **FR-002**: The well-known fact `contact_form_on_site` (`YES_NO`) is stored only when the dossier settles it: YES for a form found, NO only when the dossier says the pages have none, and no fact for what was not found, which is never a NO (`specs/072-add-ai-models/spec.md`).
- **FR-003**: The question is tied to the fact (`enrichment_key`), so code answers it from the fact and no model is asked it (`specs/072-add-ai-models/spec.md`). A person's own answer is kept as for every question.
- **FR-004**: A rescoring is asked for, since the answers come from facts. No endpoint changes.

## What can go wrong

- Research shares its searches (`ai.research.max_searches`) among everything it looks for. A model that cannot search reads the company's own pages, which is where a form is.
- A site that builds its form with a script may show none to a page reader: then there is no fact, and the question stays for a model to judge.
