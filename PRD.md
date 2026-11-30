<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins <ed@andexor.net>
-->

# PRD: Andexor Carmen

This is the Product Requirements Document (PRD) of Andexor Carmen. It was the initial source of truth, used only to seed the first requirements into Spec Kit, and it is frozen: a later requirement, and any change to what this document says, is a Spec Kit specification in `specs/`, and where a specification and this document differ, the specification governs.

Andexor Carmen is the Customer Relationship Management (CRM) system for Andexor Network. It follows a company from the first scrap of lead information, through research, qualification, and scoring, into meetings and deals, and on through signed agreements and the ongoing customer relationship.

The name is "CRM" said aloud: C-a-R-M-e-n.

## How this document is built

It was merged on 2026-11-30 from two documents, by Ed's decision, when `andexor-carmen-main` was merged into `andexor-carmen-api` (`specs/070-merge-main-repo/spec.md`).

| Part | Was | Says | Its sections are cited as |
| --- | --- | --- | --- |
| Part I: The product | The master PRD of `andexor-carmen-main`, version 1.0 (FINAL), 2026-11-18 | What Carmen is, for both apps: purpose, components, stack, lifecycle, security, the data model, scoring and AI, intake, environments, the user experience | "Master 1" to "Master 14", or "master section 7" in older documents |
| Part II: The API | The PRD of `andexor-carmen-api`, draft 1.0, 2026-11-23 | What the API must do: endpoints, the scoring engine, AI runs, the scheduler, scripts, the pipeline, discovery, and the feature backlog | "section 1" to "section 13", as before |

Every section keeps the number it had, so every citation in a specification still leads to the same text. Part II refines Part I and may not contradict it. The PRD of the front end, `andexor-carmen-ui`, is in that repo and refines Part I in the same way.

The merge changed no requirement. It changed only the statements about which repo holds what: the repo map in Master 2, the requirements row in Master 4, the migrations line in Master 10, Master 13, and in Part II the first line of section 3, one line of section 6, and one row of section 9. `specs/070-merge-main-repo/spec.md` lists each.

Where to read about one subject in both parts:

| Subject | Part I | Part II |
| --- | --- | --- |
| Names, routes, and bindings | Master 2 | section 2 |
| Security and roles | Master 6 | section 4 |
| The data model | Master 7 | section 3 |
| Scoring | Master 8.1, Master 8.2 | sections 5.4 and 6 |
| AI runs and models | Master 8.3, Master 8.4 | sections 5.5 and 7 |
| Lead intake and machine methods | Master 9 | sections 5.9 and 5.10 |
| Environments and the pipeline | Master 10 | sections 9 and 10 |
| Risks, questions, and discovery | Master 12 | section 11 |
| Out of scope | Master 1 | section 12 |

# Part I: The product

## Master 1. Purpose

Carmen exists to answer two questions quickly and to remember everything afterward:

1. **Is this lead worth reaching out to?** Research the company, answer a short rubric, and get a Fit score, a Need score, and a plain call: Reach out, Maybe, or Skip.
2. **What do I do next, and for whom?** One Today view of follow-ups due, leads waiting to be scored, deals in motion, and agreements coming up for renewal.

It must do this with as little typing as possible. A lead can be created from a company name or a website alone. Every other field is optional and can be filled in later, by hand, by an import, by another tool, or by an AI model.

Carmen must:

1. Capture leads from four sources: manual quick-add, the Contact Us form on andexor.net, Comma-Separated Values (CSV) import, and Andexor Grass Spider.
2. Hold enriched lead data as facts, each with its source and date, from manual entry, from other tools, and from AI research.
3. Qualify each company against a rubric that is organized by service, covers only the services Andexor offers when computing Need, and can be edited without a deploy.
4. Score each company for Fit and for Need, and let research and scoring be run many times with different AI models so the models can be compared.
5. Track prospects as they become known: contacts, meetings, notes, tasks, and one or more deals per company.
6. Manage customers: Master Services Agreements (MSAs), Statements of Work (SOWs), and other agreements, under one-time, monthly retainer, performance-based, and pay-as-you-go engagement models, with the signed documents stored in Carmen.
7. Remind: a daily digest email of follow-ups, and alerts before an agreement ends or renews.

**Out of scope for version 1:** invoicing, payments, and revenue reporting; sending email to prospects or syncing a mailbox or calendar; marketing automation and sequences; generating agreement documents; e-signature; customer-facing portals; multi-user roles beyond the data model's readiness for them (Master 6).

## Master 2. Naming convention and repository map

Names follow the standing Andexor convention (`andexor-<system>-<tier>`). Everything lives in the `andexor` GitHub organization. Both repos are public. Until 2026-11-30 a third repo, `andexor-carmen-main`, held this document, the data model, and the constitution; it was merged into `andexor-carmen-api`.

| Repo | Role | Deploys |
| --- | --- | --- |
| `andexor-carmen-api` | Back-end services (FastAPI) and the only owner of the database. Also the governing repo: this PRD, the common data model (`db/`), diagrams, and the Spec Kit constitution | Worker `andexor-carmen-api` |
| `andexor-carmen-ui` | Front-end web app (Next.js) | Worker `andexor-carmen-ui` |

| Resource | Production | Preview |
| --- | --- | --- |
| Hostname | `carmen.andexor.net` | `carmen-preview.andexor.net` |
| UI Worker | `andexor-carmen-ui` | `andexor-carmen-ui-preview` |
| API Worker | `andexor-carmen-api` | `andexor-carmen-api-preview` |
| Route to the API | `carmen.andexor.net/api/*` | `carmen-preview.andexor.net/api/*` |
| Route to the UI | `carmen.andexor.net/*` | `carmen-preview.andexor.net/*` |
| D1 database | `andexor-carmen-api-prod` | `andexor-carmen-api-prev` |
| R2 bucket (documents) | `andexor-carmen-api-prod` | `andexor-carmen-api-prev` |

## Master 3. System components

```
Browser ── Cloudflare Access ──> carmen.andexor.net
                                   ├─ /api/*  ─> andexor-carmen-api  (FastAPI, Python Worker)
                                   │               ├─ D1   (the common data model)
                                   │               ├─ R2   (agreement documents)
                                   │               ├─ AI   (Workers AI binding: open models)
                                   │               ├─ Claude API   (research with web search, scoring)
                                   │               ├─ TypeSafe API (Jev: scoring only)
                                   │               └─ Cron Trigger (daily digest, renewal alerts)
                                   └─ /*      ─> andexor-carmen-ui   (Next.js static export)

andexor-net-website-contact-us ── Service Binding: create_lead ──────────> andexor-carmen-api
Andexor Grass Spider ─────────── Service Binding or service token: ──────> andexor-carmen-api
                                  create_lead, add_facts
```

- The UI holds no data and no secrets. It calls the API on its own origin.
- The API is the only thing bound to the database and the bucket.
- Other Andexor systems never touch the database. They call two machine methods (Master 9).

## Master 4. Platform and stack decisions

These follow `andexor-net-website`, `andexor-net-website-contact-us`, `andexor-net-website-ping`, and `andexor-glimpse-main`. Where those disagree, the more recent one wins and the difference is noted.

| Decision | Choice | Rationale or constraint |
| --- | --- | --- |
| Front-end framework | Latest Next.js as a static export (`output: "export"`), rendered client side, Node.js and npm | Same toolchain as `andexor-net-website`; a static export keeps the UI Worker to static assets only |
| Back-end framework | Latest FastAPI on Cloudflare Python Workers, managed with uv, built and deployed with pywrangler | Same as the ping and Contact Us services |
| Hosting | Cloudflare for everything: Workers, static assets, D1, R2, Workers AI, Access, Cron Triggers | One account, one bill |
| Database | One Cloudflare D1 database, owned by `andexor-carmen-api`. Separate preview and production databases | One database, one Worker |
| Documents | Cloudflare R2, private bucket, reached only through the API | Signed agreements are stored in Carmen (decision 2026-11-14) |
| Authentication | Cloudflare Access in front of `carmen.andexor.net`; the API also verifies the Access JSON Web Token (JWT) on every request | No passwords stored; defense in depth |
| Routing | Two Workers Routes per hostname: `carmen.andexor.net/api/*` to the API and `carmen.andexor.net/*` to the UI in production, and the same two routes on `carmen-preview.andexor.net` for the preview. Not Workers Custom Domains. Nothing is served from `workers.dev` | Standing convention; the existing `*.andexor.net` certificate covers both hostnames |
| API versioning | Every path starts `/api/v1/` | Same as the ping service |
| Finite values | UPPERCASE codes in the System Reference Table (SRT), enforced by triggers | Standing convention; a new stage or type is a migration, not a code change |
| Identifiers | Lowercase Universally Unique Identifiers (UUIDs) | Standing convention |
| AI | A provider interface with adapters for the Claude API, Cloudflare Workers AI, TypeSafe AI, and a stub; models are rows in the database (Master 8) | Models must be addable and comparable without a code change |
| Scheduling | Cloudflare Cron Triggers on the API Worker | Daily digest and renewal alerts |
| Notifications | Email through a provider interface, stubbed until a provider is operational, exactly as in Andexor Glimpse | No provider chosen yet (Q5) |
| Secrets | Cloudflare Secrets Store, bound per Worker; never in a repo | Standing convention |
| Robots | `X-Robots-Tag: noindex, nofollow`, disallow-all `robots.txt`, robots meta tag, no sitemap | Internal tool |
| Observability | Workers Logs, Traces, and issue detection on, head sampling rate 1, structured JSON logs, a request ID in every error response | Standing convention |
| CI/CD | GitHub Actions: deploy to one shared preview, smoke test, then deploy to production; the smoke test is a required check (Master 10) | Same gate as the ping service |
| Requirements | GitHub Spec Kit (`specify init --integration claude`) in both repos; one constitution, written in `andexor-carmen-api` and copied to `andexor-carmen-ui` | Standing convention |
| License and files | Apache-2.0, SPDX header on every file that allows comments, straight quotes only | Standing convention |

## Master 5. Lifecycle

### Master 5.1 One company record, three stages

There is one record per company. It is never converted, copied, or re-keyed. Its stage changes, and each stage simply makes more optional things relevant.

| Stage | Meaning | Enters when | What becomes relevant |
| --- | --- | --- | --- |
| `LEAD` | A company Carmen knows about | Created from any source | Enrichment facts, rubric answers, Fit and Need scores |
| `PROSPECT` | In conversation | The first deal is created, or set by hand | Contacts, meetings, notes, tasks, deals |
| `CUSTOMER` | Has an agreement in effect | The first agreement becomes `ACTIVE` | Agreements, documents, renewals |
| `FORMER` | Was a customer | The last agreement ends and none is active | History; can become `PROSPECT` again |
| `DISQUALIFIED` | Not worth pursuing | Set by hand, with a reason | Kept so it is not re-imported as new |

Stage changes that follow from a fact (first deal, first active agreement, last agreement ended) happen automatically and are written to the timeline. A stage can always be set by hand.

### Master 5.2 Deals

A company can have several deals at once, for example a website rebuild and a monthly retainer. Deal stages: `QUALIFYING`, `MEETING`, `PROPOSAL`, `NEGOTIATION`, `WON`, `LOST`. A lost deal records a reason. A deal names the services it covers and, optionally, an engagement model, a one-time value, and a monthly value.

### Master 5.3 Agreements

- A Master Services Agreement (MSA) carries the umbrella terms for a customer.
- A Statement of Work (SOW) describes specific work and points at its parent MSA. A change order points at its SOW.
- Any agreement can stand alone, for example a Non-Disclosure Agreement (NDA) signed before any deal.
- Statuses: `DRAFT`, `SENT`, `ACTIVE`, `COMPLETED`, `EXPIRED`, `TERMINATED`.

Engagement models, kept to the fields a CRM needs:

| Model | What Carmen records |
| --- | --- |
| `ONE_TIME` | Amount, paid once |
| `RETAINER` | Amount per month, start date, optional end date, auto-renewal, renewal notice days |
| `PERFORMANCE` | Performance terms as text (what is measured and how it is paid), optional base amount |
| `PAY_AS_YOU_GO` | Optional setup fee, start date; month to month, usage billed elsewhere |

Carmen records what was agreed. It does not calculate invoices or track payments.

## Master 6. Users, security, and access

- **Version 1 has one user: Ed.** Cloudflare Access protects `carmen.andexor.net` (the UI at `/` and the API at `/api/*` share one Access application), with an allow-list of email addresses. `carmen-preview.andexor.net` has its own Access application, covering `/` and `/api/*` the same way.
- **Ready for a team.** The `app_user` table and an `owner_id` on companies, deals, agreements, and tasks exist from the first migration. The API creates the `app_user` row for an allowed email on first sign-in. Roles (`ADMIN`, `MEMBER`, `READER`) are defined but, in version 1, every signed-in user is treated as `ADMIN`. Adding people later is an Access policy change plus role enforcement, with no data migration.
- **The API trusts nothing.** It verifies the Access JWT (signature, audience, expiry) on every request and takes the user's email from it. A request without a valid token gets 401, including on `carmen-preview.andexor.net`.
- **Machine callers.** Other Workers use Service Bindings. Anything that is not a Worker uses a Cloudflare Access service token. Neither path is reachable anonymously (Master 9).
- **Documents.** The R2 bucket is private. Files are streamed through the API to a signed-in user; there are no public or pre-signed links.
- **Personal data.** Carmen holds business contact details for people at companies. It holds no payment card data and no passwords. Deleting a company deletes its contacts, facts, answers, runs, activities, and tasks. A company with agreements or documents cannot be deleted, only archived.
- **Secrets.** `carmen-claude-api-key`, `carmen-typesafe-api-key`, and any email provider key live in Cloudflare Secrets Store and are bound only to the API Worker.
- **DNS.** Two hand-made records: proxied `AAAA carmen` and proxied `AAAA carmen-preview`, each with content `100::`.

## Master 7. Data model

The common data model is the Data Definition Language (DDL) in [`db/carmen/0001_init.sql`](db/carmen/0001_init.sql), explained in [`db/README.md`](db/README.md). Both apps follow it: the API implements it, and the UI uses the same names for the same things. The table below is a summary; the DDL governs.

| Table | Holds | Required to create a row |
| --- | --- | --- |
| `company` | The lead, prospect, or customer; its stage, source, and current scores | A name or a website |
| `contact` | People at a company | A name or an email |
| `service` | The service catalog, each with an "offered" switch | A name |
| `enrichment_fact` | Enriched lead data as key and value, with source and date | Company, key, value |
| `rubric_criterion` | The rubric: Fit criteria, and Need criteria per service | Section, prompt |
| `rubric_answer` | The answers in effect for a company | Company, criterion, value (points are computed in code) |
| `company_service` | Need score per company per service | Computed |
| `ai_model` | The models offered for research and for scoring | Provider, model id, label |
| `ai_run` | One research run or one scoring run | Company, kind, model |
| `ai_run_fact`, `ai_run_answer`, `ai_run_service` | What a run proposed or answered, and the scores it produced | Written by the run |
| `deal`, `deal_service` | Potential sales and the services they cover | Company (the API fills in the name) |
| `agreement`, `agreement_service` | MSAs, SOWs, and other agreements | Company, type |
| `document` | Metadata for files in R2 | A company and a file (the API fills in the name, type, size, checksum, and storage key) |
| `activity` | The timeline: notes, calls, meetings, emails, automatic entries | Company |
| `task` | Next steps with optional due dates | A title |
| `import_batch` | One row per CSV upload | Written by the import |
| `notification` | Every digest and alert | Written by the scheduler |
| `setting` | Tunable values: score thresholds, digest hour, defaults | Seeded |
| `app_user` | People who can sign in | Created on first sign-in |
| `srt`, `schema_migration` | Reference codes; applied migrations | Seeded |

**The fewest-required-fields rule.** The right-hand column lists what a person or another system must supply. No table may require a field beyond those, other than values the system generates or computes itself (identifiers, timestamps, and the items noted in the column). Adding a required field needs a Spec Kit specification that says why. Defaults fill the rest: stage `LEAD`, source `MANUAL`, deal stage `QUALIFYING`, deal name "<company> deal", agreement status `DRAFT`, activity kind `NOTE`, task status `OPEN`.

**Duplicates.** A company's `domain` is derived from its website (lowercase, no scheme, no `www.`, no path). Two unarchived companies cannot share a domain. Every intake path matches on domain first and adds to the existing company instead of creating a second one.

## Master 8. Qualification, scoring, and AI

### Master 8.1 The rubric

- The rubric has two sections. **Fit** criteria apply to every company and ask whether it is Andexor's kind of customer. **Need** criteria belong to one service and ask how much the company needs that service.
- Each criterion has a prompt, a weight from 1 to 10, and its own answer type:

| Answer type | Answer | Points (0 to 1) |
| --- | --- | --- |
| `YES_NO` | Yes, No, or left unknown | Yes = 1, No = 0, or reversed per criterion |
| `RATING` | 0 to 5 | Answer divided by 5, or reversed per criterion |
| `NUMBER` | A number | Looked up in bands set on the criterion |
| `CHOICE` | One choice from a list | Set per choice |

- Criteria and services are edited in the UI. The migration seeds eight services from andexor.net and a small starter rubric to be replaced with real criteria (Q1).
- Each service has an **offered** switch. A service that is not offered can still be recorded as something a company needs, but it never counts toward the Need score.
- An unanswered criterion is unknown. Unknown never lowers a score; it lowers confidence.

### Master 8.2 The scores

All arithmetic is done in code, never by a model.

- **Fit** (0 to 100) = 100 × (sum of weight × points) ÷ (sum of weights), over answered Fit criteria.
- **Need per service** (0 to 100) = the same formula over that service's answered criteria.
- **Need** (0 to 100) = the highest Need per service among offered services. One strong need is enough to make a company worth a call.
- **Confidence** (0 to 100) = the weight of answered criteria ÷ the weight of all active criteria in play.
- **Recommendation**, from thresholds in `setting`: `REACH_OUT` when Fit and Need are both at or above 60 and confidence is at or above 40; `SKIP` when Fit or Need is below 30; otherwise `MAYBE`.

The UI shows Fit and Need separately, as two numbers and as a position on a two-by-two grid, with the per-service breakdown beneath.

### Master 8.3 Research and scoring runs

Research and scoring are two separate jobs, and each can be run any number of times per company with any model that supports the job.

- A **research run** gathers information about a company and produces a written dossier and a list of proposed facts. A model with web search searches for itself. For a model without web search, the API fetches the company's website pages and gives the model the text.
- A **scoring run** answers the rubric and produces Fit, Need, per-service Need, and confidence. It reads either the dossier of one research run or the company's accepted facts. One dossier can be scored by several models, which makes the comparison fair: same input, different judge.
- **Nothing a run produces changes the company until Ed says so.** He accepts or rejects proposed facts one at a time or all at once. He applies one scoring run, which makes its answers the answers in effect; he can then change any answer by hand.
- **Every run is kept**, with its model, the model identifier used at the time, its answers, its scores, input and output tokens, and duration. Ed can rate a run from 1 to 5 and leave a note.
- **Comparison.** For one company: runs side by side, criterion by criterion, with disagreements highlighted. Across companies: per model, the number of runs, average rating, average duration, average tokens, and how often its answers match the answers in effect (the answers Ed ended up keeping).

### Master 8.4 Models

| Model | Provider | Model id | Research | Scoring | At launch |
| --- | --- | --- | --- | --- | --- |
| Claude | Claude API | `claude-sonnet-5-5` | Yes, with web search | Yes | Enabled |
| gpt-oss-120b | Cloudflare Workers AI | `@cf/openai/gpt-oss-120b` | Yes, from fetched pages | Yes | Enabled |
| GLM-5.3 | Cloudflare Workers AI | `@cf/zai-org/glm-5.3` | Yes, from fetched pages | Yes | Enabled |
| Llama 3.3 70B | Cloudflare Workers AI | `@cf/meta/llama-3.3-70b-instruct-fp8-fast` | Yes, from fewer fetched pages (24,000-token context) | Yes | Enabled |
| Hermes | To be decided | To be decided | Yes, from fetched pages | Yes | Disabled: not in the Workers AI catalog on 2026-11-15 |
| Jev | TypeSafe AI | `jev-latest` | No | Yes | Disabled until Ed has a key |
| Stub | Built in | `stub` | Yes | Yes | Disabled in production; enabled in preview |

- **Models are configuration.** A model is one row in `ai_model` with its provider, model id, label, what it can do, and an enabled switch. Ed adds, changes, enables, and disables models in Settings. Only enabled models are offered when starting a run. Disabling a model never removes its past runs.
- Adding a model from a provider that already has an adapter needs no code change. A new provider needs a new adapter in the API.
- The research step sizes what it sends to each model's context window, so a small-context model reads fewer pages.
- **Jev** is a decision model: it answers questions that have a defined set of answers and returns a probability for each, and it does not write text. That matches rubric criteria closely: `YES_NO`, `RATING`, and `CHOICE` criteria are sent to Jev as its three question types. It has no research ability, so it always scores a dossier written by another model, and it returns no written rationale. Its vendor says it cannot do arithmetic or counting, so `NUMBER` criteria are not sent to it; the API answers those from accepted facts in code, and leaves them unknown when there is no fact.

## Master 9. Lead intake and machine methods

| Source | How it arrives | Notes |
| --- | --- | --- |
| Manual quick-add | UI form: name or website | Everything else optional |
| Contact Us form | `andexor-net-website-contact-us` calls `create_lead` over a Service Binding after it stores its own row | Name, email, phone, website, and the help text become a company, a primary contact, and a first note. Needs a small change in the Contact Us repo (Q4) |
| CSV import | UI upload: map columns, preview, import | Unmapped columns can become facts; duplicates are reported, not created |
| Andexor Grass Spider | Will call `create_lead` and `add_facts` | A future integration: Grass Spider is at an early stage. Carmen provides the methods now so nothing here has to change later. Domains will arrive with their Registration Data Access Protocol (RDAP) and Start of Authority (SOA) data as facts (Q6) |

Machine methods on `andexor-carmen-api`:

- `create_lead(source, name?, website?, contact?, note?, source_ref?, facts?)` returns the company id and whether it was created or matched.
- `add_facts(company_id or domain, facts[])` adds enrichment facts.

Both are idempotent on `(source, source_ref)`.

## Master 10. Environments and CI/CD

Both app repos use a gated CI/CD pipeline like this:

```
Pull request   -> deploy to the preview Worker -> smoke test -> required check
Merge to main  -> deploy to the preview Worker -> smoke test -> deploy to production -> health check
```

- One shared preview environment at `carmen-preview.andexor.net`, served by the Workers `andexor-carmen-ui-preview` and `andexor-carmen-api-preview` through Workers Routes; runs take turns. The `workers.dev` subdomain and `workers.dev` preview URLs are turned off for every Carmen Worker.
- Preview and production never share a database or a bucket. The smoke test's writes never run against production.
- The required status check `Preview and smoke test` and the default-branch ruleset are as in the ping service.
- Workers Builds stays disconnected; only GitHub Actions deploys.
- Each repo has its own Cloudflare API token.
- Create and teardown scripts for the preview environment are committed. Production has no teardown script.
- **Preview is gated too.** Unlike the ping service, Carmen's preview must not be public, because a CRM's preview is one mistake away from real data. Cloudflare Access is turned on for `carmen-preview.andexor.net`, and CI signs in with an Access service token held in GitHub secrets (R3).
- **Migrations.** The API's deploy workflow applies numbered migrations from `db/carmen/` to the preview database before the smoke test and to production before the production deploy. Runtime code never issues DDL.

## Master 11. User experience requirements

These bind the UI PRD.

- **Related at first sight.** Carmen uses the Andexor Network Design System as the website renders it: always dark, Andexor Blue and Old Gold, Play, Roboto, and Source Code Pro, `>>` mono eyebrows, Font Awesome icons, no emoji, no link underlines.
- **Phone matters.** Every screen works from 360 px to 1920 px. Quick-add, notes, and tasks are designed thumb-first.
- **Today first.** The home screen is the Today view.
- **Few required fields.** No form shows more than the fields required by Master 7 as required. Optional fields are grouped and collapsed.
- **Fast capture.** A lead can be added in one field and one tap. A note can be added from any company screen without leaving it.
- **Long operations.** AI runs and imports return at once with a job and show progress; the user is never left looking at a frozen screen.
- **Accessibility.** Web Content Accessibility Guidelines (WCAG) 2.2 AA: keyboard operable, labeled controls, visible focus, sufficient contrast.
- **Dates and money.** Dates in the viewer's time zone. Money formatted from cents.

## Master 12. Risks, constraints, and open questions

| # | Risk or question | Why it matters | Resolution path |
| --- | --- | --- | --- |
| R1 | FastAPI on Python Workers: package support and cold start | Third-party Software Development Kits (SDKs) may not load on the Pyodide runtime | Call the Claude and TypeSafe APIs with plain HTTP requests, not SDKs; measure cold start in discovery |
| R2 | An AI run outlasts one request | Research with web search can take a minute or more | Return 202 with a run id; do the work with `waitUntil` or a Cloudflare Queue; the UI polls. Discovery task in the API PRD |
| R3 | Cloudflare Access on `carmen-preview.andexor.net`, with a service token from GitHub Actions | The preview gate depends on it | Verify in discovery; fall back to the API rejecting any request without a valid Access JWT or service token, which it does anyway |
| R4 | D1 limits | 10 GB per database and per-query limits | Far above CRM volume; documents live in R2, not D1 |
| R5 | AI answers can be wrong | A wrong answer can send Ed after a bad lead or away from a good one | Nothing is applied without Ed's action; every answer shows its source; comparison and ratings exist to learn which models to trust |
| R6 | AI cost | Web search research is paid per use | Tokens recorded per run; the comparison view shows cost drivers per model; no automatic or bulk runs in version 1 |
| R7 | Prompt injection from fetched pages | A company's website is untrusted text handed to a model | Models get no tools beyond search, output is parsed into fixed fields, and nothing is applied automatically |
| Q1 | The real rubric | The seeded criteria are placeholders | Ed writes the Fit criteria and the Need criteria per service in the UI once it exists, or supplies them for a seed migration |
| Q2 (closed 2026-11-15) | Hermes is not on Workers AI | Checked 2026-11-15: the Workers AI catalog lists 40 text models and none from Nous Research. Hermes would need another host and therefore another adapter | Resolved: launch with Claude plus three Workers AI models (`@cf/openai/gpt-oss-120b`, `@cf/zai-org/glm-5.3`, `@cf/meta/llama-3.3-70b-instruct-fp8-fast`). Hermes stays in the model list, disabled, until a host is chosen |
| Q3 | Jev access | Ed does not have Jev yet and intends to get it | The adapter is built against TypeSafe's published interface and the model stays disabled until a key is in Secrets Store |
| Q4 | Contact Us change | Sending form submissions to Carmen needs a Service Binding and a call in `andexor-net-website-contact-us` | A spec in that repo once `create_lead` exists |
| Q5 | Email provider | The digest and alerts are stubbed until a provider exists | Same decision as Andexor Glimpse; one provider for both |
| Q6 | Grass Spider transport | Grass Spider is a long-term project that has barely started, so nothing can call Carmen yet | Carmen ships `create_lead` and `add_facts` and the `GRASS_SPIDER` source code now; the transport (Service Binding or Access service token) is chosen when Grass Spider is ready to call them |
| Q7 (closed 2026-11-15) | Pay as you go | `PAY_AS_YOU_GO` was added to the three engagement models requested, to match the setup-fee-plus-month-to-month model in the services agreement | Resolved: keep it |
| Q8 | Which Claude model | The seed row uses a mid-tier Claude model; any Claude model id can be set in Settings | Ed picks after comparing runs |

## Master 13. App PRDs

Each app has its own PRD. The API's is Part II of this document; the UI's is `PRD.md` in `andexor-carmen-ui`. An app PRD may refine Part I but not contradict it. Both are frozen, so a conflict is resolved by a Spec Kit specification.

| App PRD | Repo | Owns |
| --- | --- | --- |
| Front end | `andexor-carmen-ui` | Screens, navigation, design system use, responsive behavior, accessibility, UI tests, UI pipeline |
| Back end | `andexor-carmen-api` | Endpoints, scoring engine, AI adapters and runs, intake, documents, scheduler, migrations runner, API pipeline |

Implementation order: `andexor-carmen-api` (with this PRD, the data model, and the constitution) → `andexor-carmen-ui`. Each app PRD ends with its Spec Kit feature backlog, in the order the features should be specified.

## Master 14. Readiness checklist

- [x] Name chosen: Andexor Carmen (2026-11-14)
- [x] Repo names chosen: `andexor-carmen-main`, `-ui`, `-api`
- [x] Users: Ed now, team later (Master 6)
- [x] Record model: one company record with stages, plus separate deals (Master 5)
- [x] Lead sources: manual, Contact Us, CSV, Grass Spider (Master 9)
- [x] Agreements: tracked, with documents stored in R2 (Master 5.3)
- [x] Rubric: mixed answer types (Master 8.1)
- [x] Scores: Fit and Need, separately (Master 8.2)
- [x] AI: repeatable research and scoring runs, model comparison, Claude plus three Workers AI models at launch, Hermes and Jev listed but disabled (Master 8.3 and Master 8.4)
- [x] Relationship tracking: timeline, tasks, daily digest, renewal alerts
- [x] UI: Today view first, always dark, phone matters
- [x] Engagement models: one-time, retainer, performance-based, pay as you go
- [x] Common data model drafted and passing `tools/check_schemas.py`
- [X] Ed reviews this PRD and the two child PRDs
- [ ] Q1, Q3, Q4, Q5, Q6, Q8 answered (Q2 and Q7 closed)
- [ ] API contract (`api/carmen-api.openapi.yaml`) drafted from the API PRD
- [X] Repos created in the `andexor` organization and pushed
- [ ] Discovery: R1, R2, R3

# Part II: The API

Status when written: DRAFT 1.0, 2026-11-23.

## 1. Goal

Provide every back-end service Andexor Carmen needs: store and serve the common data model, compute Fit and Need scores, run AI research and scoring with a choice of models, take in leads from four sources, store agreement documents, and send reminders.

## 2. Context

- Name: `andexor-carmen-api`. Description: Andexor Carmen API.
- Language and framework: Python on Cloudflare Workers, FastAPI mounted through the Workers `asgi` module, managed with `uv`, run and deployed with `pywrangler`, as in `andexor-net-website-ping`.
- Route: `carmen.andexor.net/api/*` on zone `andexor.net`, declared in `wrangler.jsonc`. The preview Worker is `andexor-carmen-api-preview`, routed at `carmen-preview.andexor.net/api/*`. `workers_dev` and `preview_urls` are both false; nothing is served from `workers.dev`.
- The only caller with a browser is `andexor-carmen-ui`, on the same origin in production.
- This Worker is the only owner of the database and the bucket (Master 4).

### Bindings

| Binding | Kind | Production | Preview |
| --- | --- | --- | --- |
| `DB` | D1 | `andexor-carmen-api-prod` | `andexor-carmen-api-prev` |
| `DOCS` | R2 | `andexor-carmen-api-prod` | `andexor-carmen-api-prev` |
| `AI` | Workers AI | account | account |
| `CLAUDE_API_KEY` | Secrets Store (`carmen-claude-api-key`) | yes | not bound; preview uses the stub |
| `TYPESAFE_API_KEY` | Secrets Store (`carmen-typesafe-api-key`) | when available | not bound |
| `RUNS` | Queue (if discovery D2 chooses a queue) | `andexor-carmen-api-runs` | `andexor-carmen-api-runs-prev` |

Vars: `ALLOWED_ORIGINS`, `ACCESS_TEAM_DOMAIN`, `ACCESS_AUD`. Cron Trigger: hourly.

## 3. Data model

The schema is `db/carmen/` in this repo, summarized in Master 7. The deploy workflow applies its migrations (section 10). JSON field names equal column names. Codes are passed through as stored.

## 4. Conventions for every endpoint

- **Base path:** `/api/v1`.
- **Authentication:** every request must carry a valid Cloudflare Access JSON Web Token (JWT) in `Cf-Access-Jwt-Assertion`, verified against the team's public keys, audience, and expiry. The user's email comes from the token. On first sight of an allowed email the API creates the `app_user` row. No valid token: 401. The one exception is `GET /api/v1/health`.
- **Roles:** enforced on every request, deny by default (constitution Principle VI; `specs/000-repo-setup/spec.md`, Change 5).
- **Required fields:** only those in Master 7. Unknown JSON keys are ignored. Missing optional keys are stored as NULL.
- **Validation:** types, SRT codes (the triggers are the last line of defense, not the first), and the required fields. Nothing else.
- **Lists:** `limit` (default 50, maximum 200) and `cursor`; a response carries `next_cursor` when there is more. Filters are query parameters named after columns. `q` searches name, domain, and contact name and email.
- **Success:** 200 with the resource, 201 with the created resource, 202 with a job, or 204.
- **Errors:** `{"ok": false, "error": "<CODE>", "request_id": "<id>"}` with 400, 401, 404, 409, 413, or 500. Detail goes to the log only, per constitution principle VIII.
- **Cross-Origin Resource Sharing (CORS):** echo the request's `Origin` when it is in `ALLOWED_ORIGINS`. Production needs none; preview and local development do.
- **Timeline:** every write that changes a stage, a score, or an agreement status also inserts an `activity` row. The UI never has to.
- **`updated_at`** is set by the API on every update.
- **Speed:** any operation measured above 1 second returns 202 and runs in the background.

## 5. Endpoints

### 5.1 System

| Method and path | Does |
| --- | --- |
| `GET /health` | 200 `{"ok": true}`. Liveness only; touches no dependency |
| `GET /me` | The signed-in user |
| `GET /srt` | All active SRT rows, for labels and pick lists |
| `GET /settings`, `PATCH /settings` | Read and change `setting` values |
| `GET /today` | One call for the Today view: tasks due and overdue, leads with no score, top leads by recommendation, deals with no open task, agreements inside their renewal window, runs still in progress |

### 5.2 Companies and contacts

| Method and path | Does |
| --- | --- |
| `GET /companies` | List; filter by `stage`, `source`, `recommendation`, `owner_id`, `archived`; sort by name, created, Fit, or Need |
| `POST /companies` | Create. Requires `name` or `website`. Derives `domain`. If the domain exists, returns 409 with the existing company's id |
| `GET /companies/{id}` | The company with its contacts, per-service Need, open deals, active agreements, and open tasks |
| `PATCH /companies/{id}` | Update any field, including `stage` (a `DISQUALIFIED` stage accepts `disqualified_reason`) |
| `DELETE /companies/{id}` | Delete with everything under it; 409 if it has agreements or documents |
| `POST /companies/{id}/archive`, `/unarchive` | Hide from, or return to, normal lists |
| `GET /companies/{id}/contacts`, `POST` | List; create (requires `name` or `email`) |
| `PATCH /contacts/{id}`, `DELETE /contacts/{id}` | Update, including `is_primary` (clears the previous primary); delete |

### 5.3 Enrichment facts

| Method and path | Does |
| --- | --- |
| `GET /companies/{id}/facts` | Facts, newest first; `latest=true` returns one per key |
| `POST /companies/{id}/facts` | Add one or many (`key`, `value`, optional `source_detail`); source `MANUAL` |
| `DELETE /facts/{id}` | Remove a fact |

### 5.4 Services and rubric

| Method and path | Does |
| --- | --- |
| `GET /services`, `POST /services`, `PATCH /services/{id}` | The catalog, including the `offered` switch. Changing `offered` recomputes Need for every company in the background |
| `GET /rubric` | All criteria, grouped Fit then by service |
| `POST /rubric`, `PATCH /rubric/{id}` | Create or change a criterion. Criteria are retired with `active = 0`, never deleted, so old runs stay readable. Changing weight, type, or configuration recomputes scores in the background |
| `GET /companies/{id}/answers` | The answers in effect, with each criterion |
| `PUT /companies/{id}/answers` | Set, change, or clear (value null) one or many answers; source `MANUAL`. Recomputes and returns the scores |

### 5.5 AI models and runs

| Method and path | Does |
| --- | --- |
| `GET /ai/models` | Models; filter by `can_research`, `can_score`, `active` |
| `POST /ai/models`, `PATCH /ai/models/{id}` | Add or change a model, including enabling and disabling it (`active`). The provider must have an adapter. A disabled model cannot start a run; its past runs remain |
| `POST /companies/{id}/runs` | Start runs. Body: `kind` (`RESEARCH` or `SCORING`), `ai_model_ids` (one or many), and for scoring an optional `input_run_id`. Creates one run per model and returns 202 with the run ids |
| `POST /companies/{id}/runs/research-and-score` | Convenience: one research run, then one scoring run per listed scoring model on its dossier |
| `GET /companies/{id}/runs` | Runs for the company, newest first, with model, status, scores, tokens, duration, rating |
| `GET /runs/{id}` | One run with its dossier and facts, or its answers and per-service scores |
| `PATCH /runs/{id}` | Set `user_rating` and `user_note` |
| `POST /runs/{id}/facts/decide` | Accept or reject proposed facts: a list of fact ids with `ACCEPTED` or `REJECTED`, or `all` |
| `POST /runs/{id}/apply` | Make a scoring run's answers the answers in effect; recompute and return the scores |
| `GET /companies/{id}/runs/compare?run_ids=` | Criterion by criterion: the answer in effect and each run's answer, points, probability, and rationale, with disagreements flagged |
| `GET /ai/models/stats` | Per model and kind: runs, failures, average rating, average duration, average tokens, and agreement rate with the answers in effect |

### 5.6 Deals

| Method and path | Does |
| --- | --- |
| `GET /deals` | List; filter by `stage`, `company_id`, `owner_id`; `open=true` excludes `WON` and `LOST` |
| `POST /deals` | Create. Requires `company_id`. Name defaults to "<company> deal". Moves a `LEAD` company to `PROSPECT` |
| `GET /deals/{id}`, `PATCH /deals/{id}`, `DELETE /deals/{id}` | Read; update, including `stage` and `service_ids`; delete. `WON` and `LOST` set `closed_at`; `LOST` accepts `lost_reason` |

### 5.7 Agreements and documents

| Method and path | Does |
| --- | --- |
| `GET /agreements` | List; filter by `company_id`, `type`, `status`, `engagement_model`; `renewing_within_days=` |
| `POST /agreements` | Create. Requires `company_id` and `type`. A parent must belong to the same company |
| `GET /agreements/{id}` | The agreement with its children, services, and documents |
| `PATCH /agreements/{id}` | Update. Status `ACTIVE` moves the company to `CUSTOMER`. When the last active agreement ends, the company moves to `FORMER` |
| `DELETE /agreements/{id}` | Delete a `DRAFT` only; 409 otherwise or if it has children |
| `POST /companies/{id}/documents` | Upload (multipart): file, optional `agreement_id`. Stores the object in R2, then the row. 413 above `document.max_size_bytes` |
| `GET /documents/{id}` | Metadata |
| `GET /documents/{id}/content` | The file, streamed, with its content type and a download file name |
| `DELETE /documents/{id}` | Delete the row, then the object |

### 5.8 Activities and tasks

| Method and path | Does |
| --- | --- |
| `GET /companies/{id}/activities` | The timeline, newest first; filter by `kind` |
| `POST /companies/{id}/activities` | Log a note, call, meeting, or email. Nothing but the company is required; kind defaults to `NOTE` |
| `PATCH /activities/{id}`, `DELETE /activities/{id}` | Hand-logged entries only; automatic entries are permanent |
| `GET /tasks` | List; filter by `status`, `company_id`, `due_before`, `owner_id` |
| `POST /tasks` | Create. Requires `title` |
| `PATCH /tasks/{id}`, `DELETE /tasks/{id}` | Update; `status: DONE` sets `completed_at` |

### 5.9 Import

| Method and path | Does |
| --- | --- |
| `POST /imports/preview` | Upload a CSV; returns the headers, a suggested mapping to company and contact fields, and the first rows |
| `POST /imports` | Upload the CSV with the chosen mapping. Unmapped columns can be kept as facts. Returns 202 with an `import_batch` id |
| `GET /imports/{id}` | Counts: rows, created, duplicates (matched on domain, listed), errors (listed with row numbers) |
| `DELETE /imports/{id}` | Undo: delete the companies this batch created that are still untouched `LEAD`s |

### 5.10 Machine methods

Exposed as Service Binding methods on the Worker entrypoint and, for callers that are not Workers, as `POST /api/v1/machine/leads` and `POST /api/v1/machine/facts` behind a Cloudflare Access service token.

- `create_lead(source, name?, website?, contact?, note?, source_ref?, facts?)` → `{company_id, created}`. Matches on domain, then on `(source, source_ref)`. A match adds the contact, note, and facts to the existing company.
- `add_facts(company_id | domain, facts[], source)` → `{added}`.

## 6. Scoring engine

A pure module with no input or output, so it can be tested without a Worker.

- `points(criterion, value)` implements the table in `db/README.md`.
- `score(criteria, answers, services)` implements Master 8.2 and returns Fit, Need per service, Need, confidence, and recommendation.
- It is called in three places: when answers in effect change (writes `company_service` and the company's scores, and a `SCORE_CHANGE` activity when Fit or Need moves by 5 or more or the recommendation changes); when a scoring run finishes (writes the run's own scores); and on recompute after a rubric or service change.
- Thresholds come from `setting` on every call.

## 7. AI runs

### 7.1 Provider interface

One adapter per `AI_PROVIDER` code, each with two methods:

- `research(company, pages?) -> {dossier, facts[], input_tokens, output_tokens}`
- `score(criteria, material) -> {answers[{criterion_id, value, probability?, rationale?}], input_tokens, output_tokens}`

| Adapter | Research | Scoring |
| --- | --- | --- |
| `CLAUDE` | Messages API over plain HTTPS with the web search tool. Asked for a dossier and a list of facts using the well-known keys | Messages API; asked for one answer per criterion in a fixed JSON shape, with a one-sentence rationale |
| `WORKERS_AI` | `AI` binding. The API first fetches up to `ai.research.max_pages` pages from the company's own site (home, about, services, contact), strips them to text, trims them to fit the model's context window, and passes them in | `AI` binding; same JSON shape as Claude |
| `TYPESAFE` | Not supported | One request carrying the material and one typed question per criterion: `YES_NO` as a yes-or-no question, `RATING` as a six-level scale, `CHOICE` as a choice. Probabilities are stored. `NUMBER` criteria are answered in code from accepted facts through `enrichment_key`, or left unknown. No rationale |
| `STUB` | Returns a fixed dossier and two facts | Returns deterministic answers derived from the criterion id |

No provider's Software Development Kit (SDK) is used; all calls are plain HTTP requests (master R1).

### 7.2 Run lifecycle

1. `POST .../runs` inserts one `ai_run` per model with status `QUEUED` and returns 202.
2. The work happens off the request (discovery D2 picks `waitUntil` or a Queue). The run moves to `RUNNING`, then `SUCCEEDED` or `FAILED` with `error`, `duration_ms`, and token counts.
3. Research writes `dossier` and `ai_run_fact` rows. Scoring writes `ai_run_answer` rows, runs the scoring engine, and writes the run's scores and `ai_run_service` rows.
4. A `SYSTEM` activity records that the run finished. Nothing on the company changes.
5. The UI polls `GET /runs/{id}`.

A model's output that cannot be parsed is retried once, then the run fails. An answer for a criterion that does not exist or a value outside the criterion's type is dropped and logged. Runs are started only by a user; there are no automatic or bulk runs in version 1.

### 7.3 Material for scoring

With `input_run_id`: that run's dossier and all of its facts, accepted or not. Without: the company's fields and its latest accepted fact per key. The material is identical for every model scoring the same input.

### 7.4 Prompts

Research and scoring prompts are files in `prompts/`, with named placeholders, so Ed can edit them. A prompt change is a normal pull request. Fetched page text is passed as data, marked as untrusted, and never as instructions.

## 8. Scheduler and notifications

The Cron Trigger fires hourly. Each firing:

- **Daily digest:** when the local hour in `digest.time_zone` equals `digest.hour_local` and no digest row exists for today, build the digest (tasks due today, tasks overdue, agreements in their renewal window, leads waiting for a score) and send it. Nothing is sent when every list is empty.
- **Renewal alerts:** for each `ACTIVE` agreement with an `end_date`, when today is `renewal_notice_days` (or the default) before it and no alert row exists for that agreement and date, send one alert and create an open task "Renewal: <title>" due on the notice date.
- **Expiry:** an `ACTIVE` agreement past its `end_date` that does not auto-renew becomes `EXPIRED`.

Sending goes through a provider interface `(channel, recipient, subject, body) -> provider_ref`. Version 1 ships the stub: it writes a `notification` row with status `STUBBED` and renders the message to the log (master Q5). Templates are files in `templates/email/`.

## 9. Scripts

| Script | Does |
| --- | --- |
| `scripts/create_env.py` | Creates the production D1 database and R2 bucket if missing and writes their ids into `wrangler.jsonc`. Idempotent |
| `scripts/migrate.py` | Applies unapplied migrations to the named environment, recording each in `schema_migration` |
| `preview-create.sh`, `preview-delete.sh`, `preview-test.sh` | As in the ping service, extended to the preview bucket and to activating the stub model in the preview database. Teardown refuses to touch production |
| `health.sh`, `deploy.sh`, `run.sh` | Health check, production deploy by hand, local run |

## 10. CI/CD

The pipeline in `andexor-net-website-ping/CICD.md`, adapted and recorded in this repo's `CICD.md`, with these differences:

- **Migrate before test.** The preview job runs `scripts/migrate.py` against the preview database before the smoke test. The production job runs it against production before deploying.
- **Smoke test** (preview only, through an Access service token): health check with retries; create a company from a website; read it back; set one answer and check that a Fit score comes back; start a stub research run and a stub scoring run and wait for both to succeed; apply the scoring run; upload a small document and download it; delete what it created. Any unexpected status fails the job.
- **Unit tests** for the scoring engine and the answer-to-points rules run before the preview deploy. This is a deliberate difference from the ping service, which has none: a wrong score is silent, and silent errors here cost real outreach decisions.
- **Token permissions:** Workers Scripts Edit, Workers Routes Edit on the `andexor.net` zone, D1 Edit (for migrations), Workers R2 Storage Edit, Workers AI Read, Secrets Store Edit, and Queues Edit if a queue is used. One token for this repo only.
- **Secrets in GitHub:** `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`, `ACCESS_CLIENT_ID`, `ACCESS_CLIENT_SECRET`, in both the Actions and Dependabot stores.
- Required check `Preview and smoke test`, the default-branch ruleset, Dependabot for `uv`, and Workers Builds disconnected, all as in the ping service.

### Manual tasks

These cannot be scripted and will be listed in `MANUAL-TASKS.md`, batched as in the ping service.

- **Workers AI:** nothing to switch on. It is included in the Workers plan and is reached through the `AI` binding declared in `wrangler.jsonc`. GLM-5.3 needs a paid billing method, which the Workers Paid plan satisfies. Usage above the daily free allocation is billed; set a billing notification in the Cloudflare dashboard.
- **Claude API key:** create a key in the Claude Console, add billing there, and store it in Cloudflare Secrets Store as `carmen-claude-api-key`.
- **TypeSafe key:** when available, store it as `carmen-typesafe-api-key`, then enable the Jev model in Settings.
- **Cloudflare Access:** one application for `carmen.andexor.net`, one for `carmen-preview.andexor.net`, and one service token for CI.
- **DNS:** the proxied `AAAA carmen` and `AAAA carmen-preview` records, each with content `100::`.
- **Cloudflare API token** for this repo, with the permissions above, added to the Actions and Dependabot secret stores.
- **GitHub:** the default-branch ruleset, after the workflow has run once.

## 11. Discovery tasks

| # | Question | Decides |
| --- | --- | --- |
| D1 | Cold start and request time for FastAPI with this many routes on Python Workers | Whether routes need trimming or lazy imports |
| D2 | Can a Python Worker finish a 60-second-plus AI call under `waitUntil`, or is a Queue consumer needed? | The run mechanism in 7.2 |
| D3 | Cloudflare Access on `carmen-preview.andexor.net`, with a service token from GitHub Actions | The preview gate (master R3) |
| D4 | Workers AI binding from Python with the three launch models; each model's context and output limits; whether the `web_search_options` parameter some models list is usable; what a day of normal use costs in Neurons | The `WORKERS_AI` adapter |
| D5 | The Claude Messages API web search tool: request shape, cost, and how to cap searches per run | The `CLAUDE` research adapter |
| D6 | TypeSafe Jev API: request shape for its three question types, limits, and access route | The `TYPESAFE` adapter and master Q3 |
| D7 | R2 upload and streamed download through a Python Worker at 25 MiB | The document size limit |
| D8 | Verifying an Access JWT in Pyodide without native cryptography packages | The authentication module |

## 12. Out of scope

- Everything out of scope in Master 1.
- Per-user data visibility, and audit logs beyond the timeline.
- Rate limiting and bot checks (Access stands in front).
- Automatic, scheduled, or bulk AI runs.
- Server-Sent Events (SSE); polling is enough for version 1.

## 13. Spec Kit feature backlog

Specify these in order with `/speckit-specify`. Each is a vertical slice that leaves the pipeline green.

| # | Feature | Covers |
| --- | --- | --- |
| 001 | Skeleton and pipeline | Worker, health, Access verification, role enforcement, `/me`, migrations runner, preview scripts, CI/CD, discovery D1, D3, D8 |
| 002 | Companies and contacts | 5.2, `/srt`, duplicate detection |
| 003 | Activities and tasks | 5.8, automatic timeline entries |
| 004 | Services, rubric, and scoring | 5.4, section 6, unit tests |
| 005 | Enrichment facts | 5.3 |
| 006 | Today | `GET /today` |
| 007 | Deals | 5.6, automatic stage changes |
| 008 | Agreements and documents | 5.7, R2, discovery D7 |
| 009 | AI runs: framework and stub | 5.5, 7.2, 7.3, compare, stats, discovery D2 |
| 010 | AI adapter: Claude | 7.1, discovery D5 |
| 011 | AI adapter: Workers AI | 7.1, page fetching sized to each model's context, discovery D4, the three launch models |
| 012 | AI adapter: TypeSafe (Jev) | 7.1, discovery D6 |
| 013 | CSV import | 5.9 |
| 014 | Machine methods | 5.10; then specs in the Contact Us and Grass Spider repos |
| 015 | Scheduler and notifications | Section 8 |
| 016 | Settings | `/settings`, model management |
