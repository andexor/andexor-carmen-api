<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Research looks for a claimed listing on Google

**Created**: 2026-12-22

**Status**: Built. Four real runs on the preview gave no wrong answer and no YES; FR-008 follows from the fourth, and a run with it is still to be made.

**Input**: Issue #319. The question "Is the business listed on Google Maps with a claimed profile?" (`00000000-0000-4000-8000-000000000221`) has had a fact key and a check of its YES since migration `0103` (`specs/140-published-evidence/spec.md`, FR-015), but no research prompt asked for the listing. None of the 33 reports of real models on the preview named one. [The review and plan](https://claude.ai/artifact/GXcKxnniSBuj1Z453YMrey) compares research with the Google APIs and DataForSEO.

## Decisions

1. (Ed, 2026-12-22) The answer comes from research first. DataForSEO is tested after that (issue #430). The lookup with Google's Places API is issue #429.
2. (Ed, 2026-12-22, `specs/140-published-evidence/spec.md`) YES needs something published that shows it, NO something published that shows the opposite, and otherwise the question is unknown. This spec adds no rule of its own.

## Where research can find it

Google publishes a public page for some businesses, at an address that starts with `https://business.google.com/v/`. It says: "The verification badge means that the business owner has claimed their business listing on Google." A web search finds such pages: on 2026-12-22 one for Shinglemarket - Roofing Supply in Peachtree Corners, GA 30092, and none for Bravo Company Roofing or Katz's Delicatessen. So research answers the question for some companies only.

## Requirements

- **FR-001**: The research prompt of a model that searches asks for that page with one search, asks the model to make sure that the listing is this company's (its phone number, address, or website), and to quote what the listing says about its owner. The limit of searches is unchanged.
- **FR-002**: The prompt of a model that reads only the company's own pages asks whether they say that the listing is claimed. Both prompts say what does not show it (a link, a map, hours, photos, a rating, a number of reviews), and that nothing found is never a conclusion.
- **FR-003**: A YES needs a sentence that names Google and says that the profile or the listing is claimed or verified, or that the owner replies to reviews there (`evidence.is_claimed`). A company that "claimed 4.9 stars", "verified reviews", and the "Google Verified" badge of Google's advertisements do not count.
- **FR-004**: A NO needs a quote that names Google and says that the listing is unclaimed, or that holds Google's question "Own this business?" (`evidence.KINDS`). Before this, "Yelp (unclaimed)", which stands in the reports about www.gtplumber.com, was enough.
- **FR-005**: A sentence that also names another site of listings, such as Yelp or Manta, shows neither, because it does not say which listing is meant. The prompts ask for a sentence of its own.
- **FR-006**: The room kept for the prompt around the pages (`ai.PROMPT_TOKENS`) goes from 3,500 to 4,000 tokens, because the longer prompt no longer fits it. A model with the smallest context gets 500 tokens less of page text.
- **FR-007**: No migration: the fact key, the question, and their wording are those of migration `0103`.
- **FR-008**: Claude may open pages with the web fetch tool, only at `business.google.com`, at most two in a run (`ai.MAX_FETCHES`), and at most about 10,000 tokens of each (`ai.FETCH_TOKENS`). In the fourth real run (splatterdash.com) the search found the right page, with the company's phone number and address, but the report said that the text it saw did not say whether the listing is claimed, while the page itself does say it. A fetch costs its tokens and nothing more. The tool is called directly, as the search is, and the prompt states the limit. A page that could not be opened does not fail the run: the Worker log names the error (`carmen_claude_fetches`), and the question stays unknown.

## How does this break?

- **The page of another business with the same name is taken**: the prompt asks for a match of the phone number, the address, or the website. Code cannot check that; the report gives the address of the page, so a person can.
- **A model writes "claimed" though no page says so**: the YES is kept, because code holds an answer to the report and not to the page.
- **Google or the web fetch tool refuses the page** (its robots rules, an error): the run goes on without it, and the question stays unknown.
- **Google stops publishing these pages, or a search does not return them**: the question stays unknown.
- **A sentence names Google and Yelp together**: the answer is lost and the question is unknown, which lowers no score.

## Endpoints

No endpoint is added, and no action changes.
