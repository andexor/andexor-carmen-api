<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Research looks for announcements in the past year

**Feature Branch**: `claude/project-thread-f9auge`

**Created**: 2026-12-22

**Status**: Built: Part 1 (migration `0099`) and Part 2 (the prompts and the pages that are read); the real runs on the preview are in the pull request of Part 2.

**Input**: Issue #328. In the real runs of 2026-12-09 most models left the question "Have they announced news about themselves in the past year?" (`00000000-0000-4000-8000-000000000231`, `specs/119-seed-offerings/spec.md`) unanswered, because research never looked. It is the question of the offering Press Releases.

## Decisions (Ed, 2026-12-22)

1. The question is company-wide (`specs/128-online-checkout/spec.md`): the company is YES when any property that counts says YES, and the answer names that property.
2. YES is a press release or a news post that the company published about itself in the last 12 months, on its own site or on a press release service such as PR Newswire: an opening, a hire, an award, a new product, a partnership. How-to articles, sales promotions, social media posts, and stories written by a newspaper do not count.
3. NO is a company with a news or press page whose newest dated item is more than 12 months old. This changes the text of issue #328, which wanted an outright statement. A few of these NOs will be wrong, when a newer release is only elsewhere; a person's fact corrects one.
4. No news page, or news without dates, is no fact: the question stays unknown.
5. Both parts are merged when their checks pass, before the real runs on the preview, which Ed makes afterwards.

Told to Ed with the questions:

6. A YES stays until the property is researched again, like every other fact.

Readings of these decisions, made while building:

7. An announcement of the last 12 months found anywhere it counts wins over an old news page: YES.
8. A news page whose recent items are not announcements (articles, promotions) is neither a YES nor a NO, because its newest item is recent. A blog of articles is not a news or press page; `specs/138-regular-blog/spec.md` covers it.

## Requirements

### Part 1: migration `0099`

- **FR-001**: The well-known fact `recent_announcements` (`YES_NO`) in `enrichment_key`, with a description that begins "Answers:", names the question, and states the decisions. Its `research_may_say_no` stays 1. The description asks for the address of the announcement or the news page in `source_url`, and for what was announced and its date in `notes`.
- **FR-002**: Question 231 gets `enrichment_key` `recent_announcements` and `company_wide` 1. It keeps its id, prompt, section (`NEED`), weight, service (`growth-marketing`), and offering (`press-releases`).
- **FR-003**: The migration puts the same rule in `help` of question 231, which a scoring model gets with the question when research gives no fact.
- **FR-004**: The migration asks for a rescoring (`rescore.requested`).

The limit of searches (`ai.research.max_searches`) stays 16, which `specs/132-phone-answered/spec.md` set for issues #319 to #328.

### Part 2: code

- **FR-005**: `src/prompts/research.md` and `src/prompts/research-pages.md` ask for the company's own announcements, with the date of the newest and whether it is in the last 12 months, and for the newest dated item of its news or press page. The dossier says whether a date is in the period, so the steps that read it need no date. The prompts say that a news or press page also counts for the question about a blog (`specs/138-regular-blog/spec.md`): in a direct test gpt-oss-120b said "I looked for a blog and found none" of a site with a news page, which is a NO for `regular_blog`.
- **FR-006**: `pages.pick_links` reads the site's own press page (`pages.PRESS`) as it reads its blog or news page, and not every release on it. The text of a page shows where a link about press releases goes when it names its host. The limit of pages (`ai.research.max_pages`) does not change.
- **FR-007**: Code answers question 231 from the fact (`scoring.fact_answer`), the company's answer is `scoring.company_answers`, and the explanation gives the fact's notes and source (`runs.fact_detail`). None needs new code.
- **FR-008**: Tests: the key is seeded and the question points at it and is company-wide; `fact_answer` answers from a YES and from a NO, and gives nothing for no fact; both prompts ask for it; a press page is read; the text of a page shows where a link to a press release service goes.
- **FR-009**: The new prompts are tried on gpt-oss-120b directly before Part 2 is merged. Real runs on the preview with Claude Sonnet 5.5 (it searches) and with gpt-oss-120b (it reads the site's pages) follow, and what they cost goes in the pull request of Part 2. Ed runs `./test-ai.sh`, since a cloud session cannot reach the preview.

### Correction after the first real run

On www.katzsdelicatessen.com, gpt-oss-120b answered YES for this question and for `regular_blog` from a Press page that lists stories by Parade, CBS News, and others. The text of the page had the headlines and no word of who wrote them: only the address of each link said so.

- **FR-010**: The text of a page shows the host of a link whose label is a headline (more than three words) and that leads to another site: "(on another site: parade.com, not a post of this company)". Where the page lists the same headline again with a link to its own page about the story, as Katz's does beside the dates, that one is marked too: with the first mark alone, the model took the second for the company's own post in 4 of 4 tries. A link in a header, nav, or footer is left alone, and a link to a press release service, Medium, Substack, or LinkedIn shows its whole address.
  Only the host of the link decides whether a headline is marked, never a word in it or in its address. In the second real run the newest story on Katz's page was the one without a mark, because its address ends in "hanukkah-dinner-package" and "package" is a word of the price search (`specs/135-online-quotes/spec.md`); the model answered YES from it. An address about booking, prices, or a newsletter is still shown, before the mark, except the site's own address of a story that another site wrote.
  The mark says in words what it means. With "(on another site: parade.com)" alone on the text of the real page, gpt-oss-120b gave no YES for this question in 6 of 6 finished tries, but a wrong YES for `regular_blog` in 4 of 6; with "not a post of this company" added, none for either question in 4 of 4.
  On the site's own blog, news, or press page (its address says so) the headline itself is left out: "(a story on another site: parade.com, not a post of this company) November 6, 2026". The mark beside a headline was not enough. In the third real run, with eight pages to read and not one, gpt-oss-120b again reported the marked story of November 6, 2026 as the company's own news and as its newest blog post. The date stays, because it says that the page has a recent item, so it is no evidence for a NO. On any other page the headline and the mark stay, so a link such as "Schedule your free visit online" keeps its words.
- **FR-011**: Both research prompts say that a story that leads to a newspaper or another business was written there and is not an announcement, and that a page that only lists such stories is not a blog. A news or press page counts for the question about a blog by the company's own posts alone.

- **FR-012**: `ai.clean_facts` drops a research NO for `recent_announcements` whose notes name no year. On the real dossier of www.gtplumber.com, which has no news page, gpt-oss-120b gave the NO in 6 of 6 tries with notes such as "No press releases or news posts found on site", and in 2 of 2 with a stronger prompt. A NO rests on the date of the newest item, which the key's description asks for in the notes, so code holds the rule (decision 4). A scoring model that judges the question when there is no fact is held by the question's `help` alone.

## The action of each endpoint

No endpoint changes.

## How this breaks (design for failure)

| Question | Answer |
| --- | --- |
| Part 1 is live and Part 2 is not | The facts step already reads the key, so a dossier that happens to mention a dated announcement gives the fact. Otherwise a model judges the question by its `help`. |
| Two properties differ | YES wins for the company, and each property keeps its own answer. |
| The newest release is only on a press release service, and the model reads only pages | The model does not see it. An old news page then gives a wrong NO (decision 3); a model that searches, or a person's fact, corrects it. |
| Press releases are PDF files | They are not read. The page that lists them is, with the dates it shows. |
| An announcement becomes older than 12 months after it was researched | The YES holds until the property is researched again (decision 6). |
| A page or a link's address carries text meant for the model | It is page text like the rest: between the `pages` tags, declared to be data. |
