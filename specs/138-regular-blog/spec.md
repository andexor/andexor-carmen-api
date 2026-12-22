<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Research looks for a blog that is kept up

**Feature Branch**: `claude/project-thread-uq4nqe`

**Created**: 2026-12-22

**Status**: Built: Part 1 (migration `0098`) and Part 2 (the prompts, the text of a page, and the explanation of an answer); the real runs on the preview are in the pull request of Part 2.

**Changed later**: The NO for a blog that was not found (decision 2, FR-006) is replaced by `specs/140-published-evidence/spec.md` (Ed, 2026-12-22): it is unknown.

**Input**: Issue #326. In the real runs of 2026-12-09 most models left the question "Do they publish articles on their site regularly?" (`00000000-0000-4000-8000-000000000229`, `specs/119-seed-offerings/spec.md`) unanswered, because research never looked. It is the question of the offering Blog.

## Decisions (Ed, 2026-12-22)

1. YES is what the issue says: at least three dated posts in the last 12 months, the newest in the last six. A news section counts as a blog. A page that only lists stories by newspapers or other businesses is not one (`specs/139-recent-announcements/spec.md`, FR-011).
2. NO is a blog whose dates show too few recent posts for a YES, a company that says it has no blog, and also a site on which research finds no blog. The last is an exception, for this question alone, to the rule that nothing found is never a NO (`specs/072-add-ai-models/spec.md`), and it changes the text of issue #326. A blog that research missed is then a wrong NO; a person's fact corrects one.
3. Posts without dates leave the question unanswered.
4. A blog on any site of the company counts, and so do regular articles on a page that it runs on Medium, Substack, or LinkedIn.
5. When a blog is found, Carmen states where it was found (its own site, Medium, and so on). That holds for a blog that is out of date too.
6. Both parts are merged when their checks pass and a direct test with gpt-oss-120b does, before the real runs on the preview, which Ed makes the next day.

Told to Ed with the questions:

7. The question is company-wide (`specs/128-online-checkout/spec.md`): the company is YES when any property that counts says YES, and the answer names that property. The question is reworded to "Do they publish articles regularly?", because of decision 4.
8. A site whose pages could not be read gives no NO: a failure never looks like a result.

Readings of these decisions, made while building:

9. A blog that is there, but whose posts research could not read, is no fact. "None was found" is a NO only when research looked for one and says so, never when a dossier is silent.
10. Short posts on social media are not articles, so a LinkedIn page without articles is not a blog.

## Requirements

### Part 1: migration `0098`

- **FR-001**: The well-known fact `regular_blog` (`YES_NO`) in `enrichment_key`, with a description that begins "Answers:", names the question, and states the decisions. Its `research_may_say_no` stays 1. The description asks for the address of the blog in `source_url`, and for where it is and the date of its newest post in `notes`.
- **FR-002**: Question 229 gets the new wording, `enrichment_key` `regular_blog`, and `company_wide` 1. It keeps its id, section (`NEED`), weight, service (`growth-marketing`), and offering (`blog`).
- **FR-003**: The migration puts the same rule in `help` of question 229, which a scoring model gets with the question when research gives no fact.
- **FR-004**: The migration asks for a rescoring (`rescore.requested`).

The limit of searches (`ai.research.max_searches`) stays 16, which `specs/132-phone-answered/spec.md` set for issues #319 to #328.

### Part 2: code

- **FR-005**: `src/prompts/research.md` and `src/prompts/research-pages.md` ask for a blog: where it is, its address, how many dated posts are from the last 12 months, and the date of the newest. The dossier says whether the dates fall in the two periods, so the steps that read it need no date. Both prompts state the day on which each period began, because a model that worked it out by itself was wrong. It tells apart a blog that was not found, posts without dates, and a blog that could not be read.
- **FR-006**: `src/prompts/facts.md` lets a key's own description make a NO of something that was not found. No other key's description does.
- **FR-007**: The text of a page shows the date of a `time` element whose text does not name the year ("3 days ago"), and where a link about a blog goes when it names its host. `pages.pick_links` reads the site's own blog or news page, and not every post of it. The limit of pages (`ai.research.max_pages`) does not change.
- **FR-008**: The explanation of an answer that code took from a research fact also gives the fact's notes and its source, so it says where the blog is. Code names the place of the source (its own site, Medium, Substack, or LinkedIn), because a model may leave it out. That holds for every such question.
- **FR-009**: Tests: the key is seeded and the question points at it and is company-wide; `fact_answer` answers from a YES and from a NO, and gives nothing for no fact; both prompts ask for it; the text of a page shows a date and a blog's address; a blog page is read; the explanation names the place.
- **FR-010**: The new prompts are tried on gpt-oss-120b directly before Part 2 is merged. Real runs on the preview with Claude Sonnet 5.5 (it searches) and with gpt-oss-120b (it reads the site's pages) follow, and what they cost goes in the pull request of Part 2. Ed runs `./test-ai.sh`, since a cloud session cannot reach the preview.

## The action of each endpoint

No endpoint changes.

## How this breaks (design for failure)

| Question | Answer |
| --- | --- |
| Part 1 is live and Part 2 is not | The facts prompt still says that nothing found is never a NO, so a NO comes only from dates or a statement. A dossier that says nothing about a blog gives no answer. |
| Two properties differ | YES wins for the company, and each property keeps its own answer. |
| Research misses a blog | A wrong NO (decision 2). A person's fact corrects it. |
| The blog is on Medium or Substack, and the model reads only pages | Pages of platforms are not fetched (`specs/129-related-links/spec.md`). The model sees the link and says that the posts could not be read: no fact. |
| A script puts the posts on the page | A model that reads pages sees a blog without posts: no fact. |
| A blog goes stale after it was researched | The fact holds until the property is researched again. |
| A post's date or a link's address carries text meant for the model | Only a date in ISO form is taken from the `time` element, and all of it is page text between the `pages` tags, declared to be data. |
