<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Properties: company, property, and everything about a property

**Created**: 2026-12-19

**Status**: Part 1 (PR 349), Part 2a (PR 350), Part 2b (PR 351), and Part 2c (PR 352) merged: runs, facts, answers, and scores per property, and the combined scores of a company. Migration 0082 keys answers and cleared rows by property. Found sites and ownership: Part 1 is migration 0083 (PR 362); Part 2e-1 is migration 0084, the renamed kinds and purposes. Part 3 is migration 0086 with its code: every company has a primary property, and the columns that a property took over are gone.

**Input**: Ed, 2026-12-19, in the design doc "Carmen run rules: properties, screening, and run triggers", with every question answered. It ships with `specs/125-run-rules/spec.md`, in the same four parts. It changes `specs/111-stage-history/spec.md` (a stage is a property's), `specs/110-service-scores/spec.md` (scores are a property's, the company's are combined), `specs/102-company-logo/spec.md` and `specs/026-uptime-checker/spec.md` (a property's site), and `specs/112-first-scores/spec.md` (a property is started).

## Decisions (Ed, 2026-12-19)

1. The hierarchy is company, then property, then everything about that property. The word is "property", never "site".
2. A company has zero or more properties: its own domain (acme.com), its own subdomain (shop.acme.com), a site on a platform (acme.myshopify.com), or a page on a platform (facebook.com/acme).
3. Each property has its own stage and stage history, deals, agreements, research and scoring runs, facts, answers, scores, logo, and uptime checks. Carmen can strike a deal for one property of a company and not another.
4. Nothing rolls up from one property to another. Disqualifying a property never disqualifies another property, or blocks it.
5. The company shows a combined view: its stage is `DISQUALIFIED` when any property is, and otherwise the most advanced stage of its properties, in the order `CUSTOMER`, `PROSPECT`, `FORMER`, `LEAD`. A company with no property is a `LEAD`. The combined stage is computed when it is read, never stored.
6. The company's combined score for a service is the score of its property with the highest Need for that service, the primary property on a tie. The lead service is then chosen from those as it is today.
7. The primary property is the first a company gets; a person can change it. It decides the website and the logo shown for the company.
8. A website that matches a property of another company is refused with 409, naming that company, and that is the end of it: two companies are never merged, by a person or by automation.
9. A site that research finds is added as a property, by automation, when it links back to a property the company already has, or is under the same registrable domain. A person can remove it, and a property a person removed is never added again by automation.
10. Hosting platforms are the private section of the Public Suffix List plus the `PLATFORM_SITE_HOST` rules: both are tables joined in the queries, never constants in code.
11. A deal and an agreement name the property they are for. When the company has one property, it is filled in.
12. A person can disqualify a whole business at once: one action disqualifies every property of the company, with the same reason. Automation disqualifies one property at a time, and never a property that is a customer or a former customer: it asks a person.
13. Research by a company's name and its contact's name alone, for a company with no property, is later work, in other issues.

## Requirements

### Data

- **FR-001**: `property`: `id`, `company_id` (cascade), `website`, `domain`, `kind` (SRT `PROPERTY_KIND`: `OWN_DOMAIN`, `OWN_SUBDOMAIN`, `PLATFORM_SITE`, `PLATFORM_PAGE`), `stage` (SRT `PROPERTY_STAGE`, the codes of `COMPANY_STAGE`), `disqualified_reason`, `is_primary`, `fit_score`, `need_score`, `confidence`, `recommendation`, `lead_service_id`, `scored_at`, `score_token`, `logo_website`, `logo_at`, `logo_key`, the three hand-off columns of a stage change, `ownership` and its hold and hand-off columns (decision 19), `created_by`, `created_at`, `updated_at`. Unique indexes: `domain`; `website` for a `PLATFORM_PAGE`; one primary property for each company. `property_not_related` (`company_id`, `host`, `decided_by`, `decided_at`, `note`) holds the hosts a person decided are not related to a company, which automation never adds to it again (decision 26).
- **FR-002**: `property_stage_history` replaces `company_stage_history`, with the same triggers and the same rule that `stages.set_stage` alone writes a stage (`specs/111-stage-history/spec.md`).
- **FR-003**: `property_service` and `property_offering` hold a property's scores, written by `score_writes` alone under the property's `score_token`. `company_service` and `company_offering` hold the combined scores (decision 6), written in the same batch.
- **FR-004**: `property_id` on `deal`, `agreement`, `ai_run`, `enrichment_fact`, `fact_cleared`, `rubric_answer`, `rubric_cleared`, `uptime_check`. A trigger holds that the property belongs to the row's company while `company_id` is still there (until Part 3).
- **FR-005**: `public_suffix` (`rule`, `private`) holds the Public Suffix List, from a pinned commit of github.com/publicsuffix/list (the same list as publicsuffix.org/list/public_suffix_list.dat), written by `tools/public_suffix.py`. A rule outside ASCII is stored as written and in its ASCII form. An update is one more migration made with the same tool.

### Matching a website to a property

- **FR-006**: One function, `properties.match`, runs for a new company, a lead, an import, an edit that gives a website, and a site that research finds:
  1. The host of the address, without `www.`.
  2. A host under a `PLATFORM_PAGE_HOST` rule: a `PLATFORM_PAGE` property, matched only by its exact address.
  3. A host whose registrable domain, by the Public Suffix List with its private section, is the host itself under a private suffix, or a host under a `PLATFORM_SITE_HOST` rule: a `PLATFORM_SITE` property, matched by that host alone.
  4. Any other host: its registrable domain by the Public Suffix List. A host equal to a property's domain is that property. A host under the registrable domain of a company's property is a new `OWN_SUBDOMAIN` property of that company.
  5. No match: a new property of the company being written, or of a new company.
- **FR-007**: A website that matches a property of another company is refused with 409, naming that company (decision 8). A site that research finds and that matches another company is left out, with a timeline entry naming the other company.

### Stage, scores, and runs

- **FR-008**: A run is the run of one property. `FIRST_SCORE` starts a property with no score and no run (`specs/125-run-rules/spec.md`, FR-014).
- **FR-009**: A stage move that follows a deal or an agreement moves that property's stage alone (`stages.property_stage_move`).
- **FR-010**: Disqualifying one property: `PATCH /api/v1/properties/{id}` with `stage` `DISQUALIFIED` and a reason. Disqualifying a business: `POST /api/v1/companies/{id}/disqualify` with a reason, which disqualifies every property in one batch.
- **FR-011**: Research that disqualifies a property (issue #346 and later) moves a `LEAD` or `PROSPECT` property; for a `CUSTOMER` or `FORMER` property it asks a question on the company (`questions`) and names it in the digest.
- **FR-012**: `GET /api/v1/companies` and `GET /api/v1/companies/{id}` answer the combined stage and scores and, on the company, its properties. The stage filter of the list filters by the combined stage.

### Routes

- **FR-013**: `GET /api/v1/companies/{id}/properties` (`READ`), `POST /api/v1/companies/{id}/properties` (`WRITE`), `GET /api/v1/properties/{id}` (`READ`), `PATCH /api/v1/properties/{id}` (`WRITE`: `website`, `stage`, `disqualified_reason`, `is_primary`), `DELETE /api/v1/properties/{id}` (`DELETE`: the property and everything about it; refused while it has a deal or an agreement). A removal by a person adds its host to `property_not_related`.
- **FR-014**: `website` on a company's create and edit stays as the door to its primary property, so a form with one website field works as before.

## Actions

| Endpoint | Action |
|----------|--------|
| `GET /api/v1/companies/{id}/properties` | `READ` |
| `POST /api/v1/companies/{id}/properties` | `WRITE` |
| `GET /api/v1/properties/{id}` | `READ` |
| `PATCH /api/v1/properties/{id}` | `WRITE` |
| `DELETE /api/v1/properties/{id}` | `DELETE` |
| `POST /api/v1/companies/{id}/disqualify` | `WRITE` |
| `POST /api/v1/properties/{id}/ownership` | `WRITE` |
| `POST /api/v1/properties/{id}/hold` | `WRITE` |
| `POST /api/v1/properties/{id}/move` | `WRITE` |
| `GET /api/v1/properties/{id}/ownership-history` | `READ` |
| `GET /api/v1/companies/{id}/not-related` | `READ` |
| `POST /api/v1/companies/{id}/not-related/reconsider` | `WRITE` |
| `GET /api/v1/ownership-review` | `READ` |
| `POST /api/v1/ownership-conflicts/{id}/resolve` | `WRITE` |

## How Part 2b reads what was not asked (2026-12-20)

- A company's create and edit keep `stage` and `disqualified_reason` as the door to its primary property, as `website` is (FR-014), so a form with one stage field works as before. A company with no website has no property and is a `LEAD`: a create with another stage is refused with 400, and an edit of its stage with 409.
- A deal names its property, or gets the company's only one. An agreement names its property, or gets its deal's, or the company's only one. A company with more than one property and none named is refused with 400. A deal or an agreement of a company with no property has none, and moves no stage.
- `company.stage`, `company.disqualified_reason`, and `company_stage_history` are no longer written; Part 3 removes them. Until then a company is answered with `core.COMPANY_ROW`, whose computed `stage` and `disqualified_reason` (the reason of its disqualified property, the primary one first) follow the stored columns of the same name and replace them in the row.
- `GET /api/v1/stage-changes` and `GET /api/v1/companies/{id}/stage-changes` read `property_stage_history`; each row names its property, its company, and the property's website and domain, and `property_id` filters by one property.
- A lead joins the company whose property is its site or holds its registrable domain, archived or not. An import reports such a row as a duplicate, and so a row under the registrable domain of an earlier row.
- Deleting the primary property makes the oldest other property primary. `POST /companies/{id}/disqualify` leaves a property that is already `DISQUALIFIED` with its own reason.
- A site that research finds (FR-007, second sentence; decision 9) comes with the runs of a property, in Part 2c.

## How Part 2c reads what was not asked (2026-12-20)

- Migration `0081` gives every run, fact, cleared fact, answer, and cleared question of a company its primary property, copies the company's scores to its primary property (`property_service`, `property_offering`, and the score columns of `property`), and adds `property_id` to `company_service` and `company_offering`: the property each combined score is from (decision 6). A row of a company with no property keeps no property.
- Every route that reads or writes a run, a fact, an answer, a cleared fact or question, or proposals takes `property_id` (a query parameter for a read, a body field for a write). Without it, it is the company's primary property. A `property_id` that is not one of the company's is refused with 400.
- A company with no property has no run, fact, or answer that a person enters: a start of runs, a fact, and an answer are refused with 409 (decision 13). A fact that comes with a lead (`create_lead`, `add_facts`) or an import is stored all the same, and its company's first property takes it over when it is made (`properties.primary_writes`). A scoring run of such a company from before properties has no property and cannot be applied (409).
- A writer of scores scores every property of the company and the combined scores in one batch (`scoring.score_company`), under the company's mark (`company.score_token`), so `specs/039-score-version-mark/spec.md` holds unchanged: a change to any property's answers moves the one mark that every writer reads. `property.score_token` is not used, and Part 3 removes it (this replaces "under the property's `score_token`" in FR-003).
- `GET /api/v1/companies/{id}/services` answers the combined scores, each with the `property_id` it is from; with `property_id`, that property's own scores. A reason is read from the answers of the property the score is from. The quick reason of the company list is read from the property its lead service's score is from, else the primary.
- The proposals job of an agreement researches and scores the agreement's property, else the primary property, and proposes the services that property has no agreement for. `GET /api/v1/companies/{id}/proposals` takes `property_id`.
- Deleting a property rescores its company at once (`scores.rescore_company`), so no combined score stays from a property that is gone.
- The uptime fact (`uptime_percent`) is stored on the primary property, the one whose site is checked, until Part 2d checks each property (done: see "How Part 2d reads").
- Migration `0082` (a migration-only pull request after #352) makes `rubric_answer`, `rubric_cleared`, and `fact_cleared` again without their primary keys by company: the unique indexes by property hold one row for a property and a question or a key, so two properties of one company answer the same question, and clear the same fact, each for itself.
- A site that research finds (FR-007, second sentence; decision 9) is its own pull request after this one.

## Decisions on found sites and ownership (Ed, 2026-12-20)

Decided one question at a time in the thread "Make every run follow one set of rules". Decisions 19 to 26 replace decision 9, and decision 25 amends decision 8.

14. Research reports each site the company runs as a fact of its own, with the key `company_site`, and no limit on how many. The value is the site's address, the fact's notes say what the site is for, and its `source_url` says where it was found.
15. The sites that a research run found are checked right after the research succeeds, on the `RUNS` queue (a message holds `found_sites`, the run's id), and `ai_run.sites_checked_at` marks the run as done. The scheduler only finishes a delivery that was cut off.
16. Data that arrives later shows as pending in the UI, with a Rush button for each company: issue #354, specified after this work.
17. The kinds of a property are `OWN_DOMAIN` (acme.com), `OWN_SUBDOMAIN` (shop.acme.com), `PLATFORM_SITE` (acme.myshopify.com), and `PLATFORM_PAGE` (facebook.com/acme). The screening purposes that tell them apart are `PLATFORM_PAGE_HOST` and `PLATFORM_SITE_HOST`. The names change everywhere: database, code, scripts, and documents.
18. A person never sees that platforms come from two sources. The database and the services keep the private section of the Public Suffix List and the `PLATFORM_SITE_HOST` rules apart; the UI and the reports show one list of platforms. No rule or description names the list or a gap in it.
19. Every property is `CONFIRMED` or `UNCONFIRMED` (SRT `PROPERTY_OWNERSHIP`). A site that a person enters, an import brings, or a lead gives starts `CONFIRMED`, with the reason "Entered by <person>", "Imported from <file>", or "Given with the lead", whatever its kind. A site that research finds starts `UNCONFIRMED`, except a name under the domain of a confirmed property of the same company. A platform page that research finds starts `UNCONFIRMED` and is never confirmed automatically.
20. Carmen confirms a found property on evidence it checks itself: (1) the site is a name under the domain of a confirmed property of the same company; (2) the site's home page links to a confirmed property of the same company and shows the company's name; (3) a contact of the company has an email address at the site's domain and the home page shows the company's name. Weaker evidence leaves it `UNCONFIRMED`.
21. Research of an `UNCONFIRMED` property also reports who runs the site, as the facts `site_owner_name`, `site_owner_email`, `site_owner_phone`, and `site_owner_address`, each with its source. They are shown in the review, and they can be evidence for decision 20.
22. An `UNCONFIRMED` property is researched and scored automatically (`FIRST_SCORE`), so a person reads Carmen's summary instead of visiting the site. Its scores do not count in the company's combined score until it is confirmed, and confirming it rescores the company.
23. Every change of ownership, by a person or by Carmen, takes an optional short reason. `property_ownership_history` keeps every decision, also a hold and a move between companies (confirmed for A, unconfirmed, confirmed for B). Triggers write it, as they write the stage history, and a row is never changed.
24. "Ownership to review" is a list, a report, and a screen of the `UNCONFIRMED` properties and of the conflicts, newest first, with their count. A person can confirm a property, assign it to another company, delete it as a duplicate, or hold it with a note. A site that research found and that another company's property holds is a conflict that names both companies. Research and scoring do not wait for a confirmation.
25. Decision 8 is amended: a person may move a property to another company from the review. It takes all of its data with it, the move is in the ownership history and in the timelines of both companies, it is refused while the property has a deal or an agreement, and both companies are rescored. Automation never moves a property, and companies are still never merged.
26. `property_not_related` (company, host, who decided, when, a note) replaces `property_removed`: a host that a person decided is not related to a company, which automation never adds to it again. It is hidden by default; a link "Not related: N" lists them, and the action Reconsider deletes the row with a timeline entry.
27. It ships in parts: Part 1, migration only, which Ed reviews and merges; Part 2e, the renames with their own migration, not related with Reconsider, ownership changes with a reason, moving a property, and the review list; Part 2f, found sites, the evidence checks, and the research prompt, after which Ed runs `./test-ai.sh`; Part 3 later, with the removals; the UI's screens after. Ed merges Part 1 and any pull request that touches `db/`; Claude merges the others when their checks pass.

## How Part 1 reads what was not asked (2026-12-20)

- Migration `0083` only adds, so the code on main keeps working. It adds the new codes of `PROPERTY_KIND` and `SCREEN_PURPOSE`; the rows move to them in the migration of Part 2e, with the code that reads them, because the code on main reads the old codes. Part 3 removes the old codes.
- The check of `property` that a page has no domain names the kind `SHARED_PAGE`, and SQLite changes a check only by making the table again. So the migration of Part 2e makes `property` again. Ed chose (2026-12-20) to empty both databases first, as in Part 0, so it is made with no rows, and it stops a database that still holds a property.
- `property.ownership` is `UNCONFIRMED` when a write names none, so nothing is confirmed by accident; every property that exists is made `CONFIRMED`, with a first row of history whose reason is "Entered before ownership was tracked". Until Part 2e, a property that the code on main makes is `UNCONFIRMED`.
- A hold is `property.ownership_held_at`, and its note is the reason of its row of history (`held` 1). Confirming or moving a property empties the hold.
- The history names the property's company after each change (`company_id`) and, for a move, the one before (`from_company_id`). Neither is a foreign key, so the row of a move stays when the company it names is deleted later.
- A conflict (decision 24) is a row of `ownership_conflict`: the company research ran for, the property that another company holds, the site as found, the run, and, once a person decided, who, when, and a note. One row for a company and a property.
- The timeline entry of an ownership change has the kind `OWNERSHIP_CHANGE`.
- The fact keys of decisions 14 and 21 are active from Part 1, so research on main may report them before Part 2f checks them; they are stored as other facts are.
- `property_not_related` takes the rows of `property_removed`; the migration of Part 2e copies again the rows written until then.

## How Part 2e reads what was not asked (2026-12-20)

- Part 2e ships as two pull requests: 2e-1 holds migration `0084` and the code of the renamed kinds and purposes, because the rows and the code that reads them must change together, and waits for Ed's review; 2e-2 holds the code of not related, ownership changes, moving a property, and the review list, with no migration.
- A site that a person enters, an import brings, or a lead gives is `CONFIRMED` from 2e-1 on, with the reason "Entered by" and the person's name (or "Entered through the API" for a service token), "Imported from" and the file's name, or "Given with the lead".
- `core.platform_page_rules` replaces `core.shared_host_rules`, with the purpose it reads.

## How Part 2e-2 reads what was not asked (2026-12-21)

- The routes are in `src/ownership.py`. Every change writes a timeline entry of the kind `OWNERSHIP_CHANGE`, and the triggers write the ownership history from the hand-off columns.
- `POST /properties/{id}/ownership` takes `CONFIRMED` or `UNCONFIRMED` and an optional reason, and rescores the company. Confirming ends a hold.
- `POST /properties/{id}/hold` takes a note, which is required, and holds only an `UNCONFIRMED` property: a `CONFIRMED` one answers 409. The review shows the note of the latest hold.
- A move by a person makes the property `CONFIRMED` for the new company, in one row of history that names both companies, and ends its hold. It takes its runs, facts, answers, cleared facts and questions, uptime checks, and the questions about its reports; the property's own scores and histories go with it. It is the new company's primary property when that company has none; the old company's oldest other property becomes its primary one. Both companies are rescored.
- The old company keeps the host of a moved property in `property_not_related` ("Moved to" the new company), so research does not raise the same site for it again; a host that the new company had there is taken off its list. Moving to the company of an open conflict about the property closes that conflict.
- Reconsider is `POST /companies/{id}/not-related/reconsider` with the host, not a `DELETE`, because a person reconsiders a decision and nothing of the company's data goes. A conflict is kept where it is with `POST /ownership-conflicts/{id}/resolve`; a closed one answers 409.
- `GET /ownership-review` lists the `UNCONFIRMED` properties (made at) and the open conflicts (found at) together, newest first, with their total; an unconfirmed property carries the current `site_owner_*` facts of its site. The daily digest has the section "Ownership to review" with its count.
- An `UNCONFIRMED` property counts in no combined score (`scoring.combine`); it is still scored for itself.
- Until Part 2d, a company's logo and uptime checks still read the company's own `website`, which a move or a delete of its primary property does not change. Part 2d ended that ("How Part 2d reads").

## How Part 2f reads what was not asked (2026-12-21)

- The check is `src/found_sites.py`. It runs only for a research run whose result is the company's (`auto_apply`): a comparison changes nothing, so its sites are not checked. It reads the run's proposed `company_site` facts, accepted or not.
- Each found site is matched as a person's website is (`properties.match`). It is skipped when it is not a web address, when it is already one of the company's properties, or when its host is in `property_not_related` for the company. A site that another company's property holds, or whose registrable domain it holds, becomes one row of `ownership_conflict` for the company and that property. Every other site becomes a property in the stage `LEAD`, with a `SYSTEM` timeline entry, and is researched and scored by `FIRST_SCORE` like any new property.
- Evidence 1 (decision 20) is read from the company's properties: a name under the domain of its confirmed property starts `CONFIRMED`. Evidence 2 and 3 read the site's home page once (the `SITE_CHECK` rules apply, and the pipeline's companies are fetched as for uptime): the page must show the company's name as whole words, without a legal ending such as LLC, and a name of fewer than 4 letters and digits never counts. A platform page is never fetched and stays `UNCONFIRMED`. The reason of each automatic decision is in the ownership history; an unconfirmed site's reason is "Found by research".
- The same job checks evidence 2 and 3 for the run's own property when it is `UNCONFIRMED`, and rescores the company when that confirms it. Its timeline entry has the kind `OWNERSHIP_CHANGE`.
- The job is claimed with `claim_job` (key `found_sites:<run>`), and every write it makes holds its own condition, so a second delivery adds nothing. The scheduler's step `found_sites` queues, 20 at a time, a run whose check was not done 15 minutes after it finished.
- The research prompts ask for every site the company runs besides the one in its record, with what it is for and its source, and leave out sites of partners, suppliers, customers, and parent or sister companies. For a property that is `UNCONFIRMED` they also ask who runs the site (decision 21). The facts prompt allows several facts of a key whose description says "one fact for each".
- The stub reports found sites only for a domain that starts with `found-`: `shop.<domain>`, `sister-<domain>`, and a Facebook page. The smoke test uses this to see one confirmed, one unconfirmed, and one conflict, and no other test company gains properties.

## How Part 2d reads what was not asked (2026-12-21)

Part 2d needs no migration: `property` has had its logo columns and `uptime_check` its `property_id` since Part 1 (migration `0079`).

- Each property with a domain of its own (every kind but `PLATFORM_PAGE`) gets its own logo and its own uptime checks, whether its ownership is confirmed or not: work never waits for it (decision 19). A platform page is recorded with no logo and is never checked, as before.
- The uptime checker checks a property while the property is a `LEAD` or a `PROSPECT` and its company is not archived, until the property has `uptime.window_days` checks. Its fact `uptime_percent` is the property's, computed from the property's checks.
- The logo job looks for the icon once for each website of a property; an icon is stored under `<property id>/<a random id>` and named by `property.logo_key`. The `SITE_CHECK` rules apply to the property's domain, and the pipeline's companies are exempt, as before.
- `GET` and `POST /companies/{id}/logo` and `/companies/{id}/uptime` take `property_id`, the primary property when it is not given. A company with no property is answered 404 for its logo, 409 for a new measurement or a new look for its logo, and an empty uptime record.
- A company shows the logo of its primary property (decision 7): `core.COMPANY_ROW` answers the primary property's `logo_website`, `logo_at`, and `logo_key`. The company's own logo columns are no longer written and go in Part 3.
- A delete of a company, or an undo of an import, deletes the icons of its properties, named in the delete's own transaction.

## Decisions on Part 3 (Ed, 2026-12-21)

Decided one question at a time in the thread "Make every run follow one set of rules". Decision 28 amends decisions 5 and 25.

28. Every company always has a primary property. A company with no website gets one of the kind `NO_WEBSITE` (SRT `PROPERTY_KIND`), with no website and no domain, which takes its stage, deals, agreements, facts, and answers; the website it is given later fills that property. `property_id` is required in `deal`, `agreement`, `ai_run`, `enrichment_fact`, `fact_cleared`, `rubric_answer`, `rubric_cleared`, and `uptime_check`.
29. `company_id` is dropped from those 8 tables: each row reaches its company through its property. The API still answers `company_id` on a deal, an agreement, and a run, read through the property.
30. Part 3 ships as one pull request, migration `0086` and its code, which Ed reviews. Ed wipes both databases and empties the buckets first, as for migration `0084`; the migration refuses to run while `company` has rows. It also drops `company.website`, `domain`, `stage`, `disqualified_reason`, the logo columns, `company_stage_history`, `property.score_token`, `ai_run.by_first_score`, `ai_run.by_proposals`, and the SRT domain `COMPANY_STAGE`.

## How Part 3 reads what was not asked (2026-12-21)

- A company with no website may have any stage: its property with no website holds it. The refusal of a stage other than `LEAD` for a company with no property is gone.
- A property with no website has no run (409) and no uptime check or logo; Carmen starts no run of it (`FIRST_SCORE` skips it). Research by a company's name stays later work (decision 13).
- The first website that `POST /companies/{id}/properties` adds to a company whose primary property has no website fills that property (201), as an edit of the company's website does. Clearing the website of the primary property makes it `NO_WEBSITE` again; only the primary property may lose its website, and another is refused with 400.
- A property is not deleted when it is its company's only one (409), checked again in the delete's own batch.
- A property moved to a company whose primary property has no website becomes that company's primary property; the property with no website is deleted when it holds no deal, agreement, fact, answer, or cleared row, and stays as a property that is not primary otherwise. A company left with no property by a move gets a new property with no website, with the reason "Left with no site when <host> moved".
- A property with no website is named "the property with no website" in the timeline.
- Two companies from one source record (`source`, `source_ref`) are refused by the unique index of `company`, and the 409 names the company that has it.
- A deal's `property_id` cascades with its property, as its `company_id` did; an agreement's restricts the delete. `qna` keeps its `company_id`: a question is about a company's report.
- A fact is answered without `company_id`.

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| A site on a hosting platform is joined to the company of another customer of the same platform | The private section of the Public Suffix List and the `PLATFORM_SITE_HOST` rules keep them apart |
| A platform is missing from both | A subdomain joins a company only when the company has a property under the same registrable domain. A person adds a `PLATFORM_SITE_HOST` rule (a migration) and moves the wrong property; stage is per property, so no other property changed |
| Research attaches a partner's, a vendor's, or a parent company's site | A found site is attached only when it links back to a property the company has, or is under the same registrable domain |
| Two companies hold properties under one registrable domain | The website is refused with 409, naming the other company |
| A company with no website | Its primary property has the kind `NO_WEBSITE` (decision 28): a `LEAD` until a person moves it, with no run today |

## Success Criteria

- **SC-001**: After Part 3, `company` has no `website`, `domain`, `stage`, or `logo_*` column, and `company_stage_history` is gone.
- **SC-002**: A unit test proves that disqualifying one property leaves another property of the same company at its stage and lets its runs start.
- **SC-003**: A unit test proves that acme.myshopify.com and xyz.myshopify.com become properties of two companies, and shop.acme.com joins the company of acme.com.
