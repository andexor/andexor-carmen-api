<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Properties: company, property, and everything about a property

**Created**: 2026-12-19

**Status**: Part 1 (PR 349), Part 2a (PR 350), Part 2b (PR 351), and Part 2c (PR 352) merged: runs, facts, answers, and scores per property, and the combined scores of a company. Migration 0082 keys answers and cleared rows by property.

**Input**: Ed, 2026-12-19, in the design doc "Carmen run rules: properties, screening, and run triggers", with every question answered. It ships with `specs/125-run-rules/spec.md`, in the same four parts. It changes `specs/111-stage-history/spec.md` (a stage is a property's), `specs/110-service-scores/spec.md` (scores are a property's, the company's are combined), `specs/102-company-logo/spec.md` and `specs/026-uptime-checker/spec.md` (a property's site), and `specs/112-first-scores/spec.md` (a property is started).

## Decisions (Ed, 2026-12-19)

1. The hierarchy is company, then property, then everything about that property. The word is "property", never "site".
2. A company has zero or more properties: a domain (acme.com), a subdomain (shop.acme.com), a site on a hosting platform (acme.myshopify.com), or a page on a shared host (facebook.com/acme).
3. Each property has its own stage and stage history, deals, agreements, research and scoring runs, facts, answers, scores, logo, and uptime checks. Carmen can strike a deal for one property of a company and not another.
4. Nothing rolls up from one property to another. Disqualifying a property never disqualifies another property, or blocks it.
5. The company shows a combined view: its stage is `DISQUALIFIED` when any property is, and otherwise the most advanced stage of its properties, in the order `CUSTOMER`, `PROSPECT`, `FORMER`, `LEAD`. A company with no property is a `LEAD`. The combined stage is computed when it is read, never stored.
6. The company's combined score for a service is the score of its property with the highest Need for that service, the primary property on a tie. The lead service is then chosen from those as it is today.
7. The primary property is the first a company gets; a person can change it. It decides the website and the logo shown for the company.
8. A website that matches a property of another company is refused with 409, naming that company, and that is the end of it: two companies are never merged, by a person or by automation.
9. A site that research finds is added as a property, by automation, when it links back to a property the company already has, or is under the same registrable domain. A person can remove it, and a property a person removed is never added again by automation.
10. Hosting platforms are the private section of the Public Suffix List plus the `PLATFORM_HOST` rules: both are tables joined in the queries, never constants in code.
11. A deal and an agreement name the property they are for. When the company has one property, it is filled in.
12. A person can disqualify a whole business at once: one action disqualifies every property of the company, with the same reason. Automation disqualifies one property at a time, and never a property that is a customer or a former customer: it asks a person.
13. Research by a company's name and its contact's name alone, for a company with no property, is later work, in other issues.

## Requirements

### Data

- **FR-001**: `property`: `id`, `company_id` (cascade), `website`, `domain`, `kind` (SRT `PROPERTY_KIND`: `DOMAIN`, `SUBDOMAIN`, `HOSTED`, `SHARED_PAGE`), `stage` (SRT `PROPERTY_STAGE`, the codes of `COMPANY_STAGE`), `disqualified_reason`, `is_primary`, `fit_score`, `need_score`, `confidence`, `recommendation`, `lead_service_id`, `scored_at`, `score_token`, `logo_website`, `logo_at`, `logo_key`, the three hand-off columns of a stage change, `created_by`, `created_at`, `updated_at`. Unique indexes: `domain`; `website` for a `SHARED_PAGE`; one primary property for each company. `property_removed` (`company_id`, `host`) holds the hosts a person removed from a company, which automation never adds to it again (decision 9).
- **FR-002**: `property_stage_history` replaces `company_stage_history`, with the same triggers and the same rule that `stages.set_stage` alone writes a stage (`specs/111-stage-history/spec.md`).
- **FR-003**: `property_service` and `property_offering` hold a property's scores, written by `score_writes` alone under the property's `score_token`. `company_service` and `company_offering` hold the combined scores (decision 6), written in the same batch.
- **FR-004**: `property_id` on `deal`, `agreement`, `ai_run`, `enrichment_fact`, `fact_cleared`, `rubric_answer`, `rubric_cleared`, `uptime_check`. A trigger holds that the property belongs to the row's company while `company_id` is still there (until Part 3).
- **FR-005**: `public_suffix` (`rule`, `private`) holds the Public Suffix List, from a pinned commit of github.com/publicsuffix/list (the same list as publicsuffix.org/list/public_suffix_list.dat), written by `tools/public_suffix.py`. A rule outside ASCII is stored as written and in its ASCII form. An update is one more migration made with the same tool.

### Matching a website to a property

- **FR-006**: One function, `properties.match`, runs for a new company, a lead, an import, an edit that gives a website, and a site that research finds:
  1. The host of the address, without `www.`.
  2. A host under a `SHARED_HOST` rule: a `SHARED_PAGE` property, matched only by its exact address.
  3. A host whose registrable domain, by the Public Suffix List with its private section, is the host itself under a private suffix, or a host under a `PLATFORM_HOST` rule: a `HOSTED` property, matched by that host alone.
  4. Any other host: its registrable domain by the Public Suffix List. A host equal to a property's domain is that property. A host under the registrable domain of a company's property is a new `SUBDOMAIN` property of that company.
  5. No match: a new property of the company being written, or of a new company.
- **FR-007**: A website that matches a property of another company is refused with 409, naming that company (decision 8). A site that research finds and that matches another company is left out, with a timeline entry naming the other company.

### Stage, scores, and runs

- **FR-008**: A run is the run of one property. `FIRST_SCORE` starts a property with no score and no run (`specs/125-run-rules/spec.md`, FR-014).
- **FR-009**: A stage move that follows a deal or an agreement moves that property's stage alone (`stages.property_stage_move`).
- **FR-010**: Disqualifying one property: `PATCH /api/v1/properties/{id}` with `stage` `DISQUALIFIED` and a reason. Disqualifying a business: `POST /api/v1/companies/{id}/disqualify` with a reason, which disqualifies every property in one batch.
- **FR-011**: Research that disqualifies a property (issue #346 and later) moves a `LEAD` or `PROSPECT` property; for a `CUSTOMER` or `FORMER` property it asks a question on the company (`questions`) and names it in the digest.
- **FR-012**: `GET /api/v1/companies` and `GET /api/v1/companies/{id}` answer the combined stage and scores and, on the company, its properties. The stage filter of the list filters by the combined stage.

### Routes

- **FR-013**: `GET /api/v1/companies/{id}/properties` (`READ`), `POST /api/v1/companies/{id}/properties` (`WRITE`), `GET /api/v1/properties/{id}` (`READ`), `PATCH /api/v1/properties/{id}` (`WRITE`: `website`, `stage`, `disqualified_reason`, `is_primary`), `DELETE /api/v1/properties/{id}` (`DELETE`: the property and everything about it; refused while it has a deal or an agreement). A removal by a person adds its host to `property_removed`.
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
- The uptime fact (`uptime_percent`) is stored on the primary property, the one whose site is checked, until Part 2d checks each property.
- Migration `0082` (a migration-only pull request after #352) makes `rubric_answer`, `rubric_cleared`, and `fact_cleared` again without their primary keys by company: the unique indexes by property hold one row for a property and a question or a key, so two properties of one company answer the same question, and clear the same fact, each for itself.
- A site that research finds (FR-007, second sentence; decision 9) is its own pull request after this one.

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| A site on a hosting platform is joined to the company of another customer of the same platform | The private section of the Public Suffix List and the `PLATFORM_HOST` rules keep them apart |
| A platform is missing from both | A subdomain joins a company only when the company has a property under the same registrable domain. A person adds a `PLATFORM_HOST` rule (a migration) and moves the wrong property; stage is per property, so no other property changed |
| Research attaches a partner's, a vendor's, or a parent company's site | A found site is attached only when it links back to a property the company has, or is under the same registrable domain |
| Two companies hold properties under one registrable domain | The website is refused with 409, naming the other company |
| A company with no website | A `LEAD` with no property; no run today |

## Success Criteria

- **SC-001**: After Part 3, `company` has no `website`, `domain`, `stage`, or `logo_*` column, and `company_stage_history` is gone.
- **SC-002**: A unit test proves that disqualifying one property leaves another property of the same company at its stage and lets its runs start.
- **SC-003**: A unit test proves that acme.myshopify.com and xyz.myshopify.com become properties of two companies, and shop.acme.com joins the company of acme.com.
