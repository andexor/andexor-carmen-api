<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Research that reads pages sees the company's other sites

**Feature Branch**: `claude/project-thread-usktpv`

**Created**: 2026-12-21

**Status**: Merged as #376. Run on the preview by Ed on 2026-12-21 with gpt-oss-120b on www.cloudflare.com ($0.011412): Carmen recorded `company_site = https://dash.cloudflare.com` from the home page. The model's `online_checkout = NO` from the same run led to `specs/131-research-yes-only/spec.md`.

**Input**: Issue #375. In the real runs of #374 (issue #318), gpt-oss-120b read www.cloudflare.com and never learned of dash.cloudflare.com, where Cloudflare takes payment: a model that cannot search gets the visible text of the company's own pages, and `src/pages.py` used a page's links only to pick more pages of the same site. So no `company_site` fact followed, and `src/found_sites.py` never made those properties (`specs/126-properties/spec.md`, decisions 14 to 24).

## Decisions (Ed, 2026-12-21)

1. A link to another host is judged before it is followed. A related site is:
   - a name under the company's own registrable domain (dash.cloudflare.com from www.cloudflare.com), from any page;
   - a **site-wide** link to a platform (the `PLATFORM_PAGE_HOST` and `PLATFORM_SITE_HOST` screening rules) whose handle names the company (linkedin.com/company/andexor from andexor.net);
   - a site-wide link to another domain whose first label names the company (acme-shop.com from acme.com). A footer credit such as "Website by XYZ Design" names someone else and is left alone.
2. A platform link is recorded, never fetched: LinkedIn, X, Facebook, and Instagram mostly refuse a fetcher, and a fetch would take a place of the company's own pages.
3. Code records each related site as a `company_site` fact of the run, with the page that links to it as its source. The model does not have to copy them.
4. Rejected: following every site-wide link, and a model judging each link.

## Requirements

- **FR-001**: A link is **site-wide** when it is in the `header`, `nav`, or `footer` of a page read, or on every page read when more than one was (`pages.read_page`).
- **FR-002**: A domain or a handle **names the company** when, in lowercase letters and digits alone, it holds the company's name (without an ending such as Inc or LLC) or the first label of its registrable domain, or is held by it; the shorter of the two has at least 4 characters (`pages.name_tokens`, `pages.names`). A handle is a part of the link's path (`company`, `andexor`), or the first label of a platform site (`acme` of acme.myshopify.com).
- **FR-003**: `pages.related_links` is the rule, pure, over the pages read, the platform rules, and the Public Suffix List rows of their hosts (`records.site_of`, moved from `properties` so that `pages` can use it). Site-wide sites come first, then in the order they were seen, at most 20. A link that is not a plain web address (`javascript:`, a user name, an address literal) is left alone.
- **FR-004**: `pages.read_company_site` keeps a third of the pages after the home page for related sites (2 of 8 by default, `ai.research.max_pages`): it reads the home page and the same-site pages first, then fetches the links of related sites that are not platforms in the room left. A related site that redirects to another host is left out with a reason, as a same-site page is. A failure of the rule never fails the research: the company's own pages are used as before.
- **FR-005**: `ai.related_facts` adds a `company_site` fact for each related site to the research run's facts, with `source_url` the page that links to it. They go through `clean_facts` and `src/found_sites.py` as any other: a new site becomes an UNCONFIRMED property until its evidence is checked.
- **FR-006**: The research prompt for pages (`src/prompts/research-pages.md`) says that some pages may be of other sites the company runs, and asks about checkout on the website in the record alone (`specs/128-online-checkout/spec.md`, decision 1).
- **FR-007**: A model that searches is not changed: it finds the company's other sites itself.

## The action of each endpoint

No endpoint changes.

## How this breaks (design for failure)

| Question | Answer |
| --- | --- |
| A footer links to a partner's LinkedIn page | Its handle names the partner, so it is left alone. |
| A company's name is short (Co) or common | A name or label under 4 characters matches nothing; the subdomain rule still holds. |
| A handle holds the name by chance (github.com/acme-fan) in a footer | It is recorded and becomes an UNCONFIRMED property; the found-sites check and Ownership to review decide. |
| A site links to hundreds of hosts | At most 300 hosts are looked up in the Public Suffix List, and 20 sites recorded. |
| The database cannot be read for the rules | The research goes on with the company's own pages, and the Worker log has `carmen_related_links_failed`. |
