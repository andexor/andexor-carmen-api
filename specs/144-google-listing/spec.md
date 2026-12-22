<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Research looks for a claimed listing on Google

**Created**: 2026-12-22

**Status**: Built. Seven real runs on the preview gave no wrong answer. The first five gave no YES; the last two, on splatterdash.com with FR-008 to FR-010, both recorded the claimed listing as a YES.

**Input**: Issue #319. The question "Is the business listed on Google Maps with a claimed profile?" (`00000000-0000-4000-8000-000000000221`) has had a fact key and a check of its YES since migration `0103` (`specs/140-published-evidence/spec.md`, FR-015), but no research prompt asked for the listing. None of the 33 reports of real models on the preview named one. [The review and plan](https://claude.ai/artifact/GXcKxnniSBuj1Z453YMrey) compares research with the Google APIs and DataForSEO.

## Decisions

1. (Ed, 2026-12-22) The answer comes from research first. DataForSEO is tested after that (issue #430). The lookup with Google's Places API is issue #429.
2. (Ed, 2026-12-22, `specs/140-published-evidence/spec.md`) YES needs something published that shows it, NO something published that shows the opposite, and otherwise the question is unknown. This spec adds no rule of its own.
3. Code opens the page, not the model. In the fourth real run (splatterdash.com) the search found the right page, but the text that Claude saw did not hold the sentence about the owner. In the fifth, Claude could open pages with its web fetch tool, only at `business.google.com` and at most two: it opened none, because two tries were refused (`url_not_allowed`) and the third was over the limit (`max_uses_exceeded`). The report says that a try to open the company's own site was blocked. The tool was taken out again.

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
- **FR-008**: After a research run with web search, Carmen opens the listing pages that the search found (`src/listings.py`): only addresses that start with `https://business.google.com/v/`, those that the report names first, at most three. Google's `robots.txt` allows these pages to every reader (2026-12-22), and their plain HTML holds the sentence. On that day it stood in the pages of all seven businesses that were looked at.
- **FR-009**: A page is the company's when it shows a phone number of the company: the one in its record, or one that the report gives in a part that does not speak of Google. The number in the part about Google can be that of another business with a like name. The research prompt asks for the phone number on the company's own site.
- **FR-010**: When the company's page has the sentence, code records the fact `google_business_profile` as YES, with the address of the page as its source, in place of what the model gave for that key, and adds a part to the report that says so. A page without the sentence, with no number of the company, or that cannot be opened records nothing. The Worker log says how many pages were found and opened (`carmen_google_listing`).

## How does this break?

- **The page of another business with the same name is taken**: code records a YES only when the phone number is the company's (FR-009). A YES that rests on the report alone is held to the prompt, which asks for a match of the phone number, the address, or the website; the report gives the address of the page, so a person can check it.
- **A model writes "claimed" though no page says so**: the YES is kept, because code holds an answer to the report and not to the page.
- **The company's number is not in the report, or is one from outside the United States and Canada**: nothing is recorded, and the question stays unknown.
- **Google refuses the page to Carmen, or changes the sentence**: nothing is recorded, and the log shows pages found but none claimed.
- **Google stops publishing these pages, or a search does not return them**: the question stays unknown.
- **A sentence names Google and Yelp together**: the answer is lost and the question is unknown, which lowers no score.

## Endpoints

No endpoint is added, and no action changes.
