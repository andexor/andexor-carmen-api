# Andexor Carmen Constitution

This constitution is written in `andexor-carmen-api`, the governing repository of Andexor Carmen,
and copied, not rewritten, into `andexor-carmen-ui`. A principle marked (UI) or (API) binds that
repo only. Until version 3.0.0 the governing repository was `andexor-carmen-main`, which was then
merged into `andexor-carmen-api`.

## Core Principles

### I. The Master PRD and the Common Data Model Govern
Part I of `PRD.md` in `andexor-carmen-api` is the master Product Requirements Document (PRD), for
both apps; Part II of that file is the API's own PRD, and the UI's is `PRD.md` in its repo. `db/` in
`andexor-carmen-api` is the common data model. The master PRD and each app's PRD seed the
initial requirements and are frozen after their first commit; they MUST NOT be edited afterward. New
requirements, and any change to what a PRD says, MUST go through Spec Kit. Where a Spec Kit artifact
and a PRD differ, the Spec Kit artifact governs. Spec Kit artifacts MUST NOT contradict this
constitution. Names in the data model (tables, columns, codes) MUST be used unchanged in the API's
JSON and in the UI's code.
Rationale: two apps that share one vocabulary cannot drift apart, and one living source of
requirements cannot disagree with itself.

### II. Few Required Fields
A form, an endpoint, or a table MUST NOT require a field beyond those listed as required in master
PRD section 7. Anything else MUST be optional, MUST have a sensible default where one exists, and
MUST be editable later. Adding a required field MUST be done through a Spec Kit specification that
says why.
Rationale: Carmen is only useful if capturing a lead takes seconds.

### III. Simplicity
A feature MUST start in a specification. Nothing is built because it might be needed. Version 1
MUST NOT add invoicing, mailbox or calendar sync, outbound email to prospects, or automation rules
unless a Spec Kit specification requires them.
Rationale: every extra feature is another screen to learn and another thing to break.

### IV. Nothing Reaches Production Untested
Production MUST deploy only after a preview deploy and its smoke test pass, and the smoke test MUST
be a required check on the default branch. Preview and production MUST use separate databases and
buckets. No script or configuration may let a preview touch production data. Smoke-test writes MUST
never run against production. Workers Builds MUST stay disconnected so that only GitHub Actions
deploys.
Rationale: a bad change must never reach production, and test data must never mix with real data.

### V. One Database, One Worker; Codes in the SRT
Only `andexor-carmen-api` is bound to the database and the bucket. Every finite-value field MUST
hold an UPPERCASE code from the System Reference Table (SRT), enforced by generated triggers, and
its column definition MUST carry a `-- SRT domain: X` comment naming the domain.
Adding a code is a migration. Runtime code MUST NOT issue Data Definition Language (DDL).
A schema change MUST be a numbered migration in the same pull request as the code that needs it,
applied by the pipeline: to the preview before the smoke test, to production before the deploy. A
migration MUST leave the code that is running working, so that a deploy that fails after it does
no harm. A migration that has reached a database MUST NOT be edited.
Identifiers the system generates MUST be lowercase.
An index MUST be named with the full name of its table, then its columns in order, then `_idx`,
or `_uq` when it is unique: `enrichment_fact_key_idx` on `enrichment_fact(key)`. An index with a
condition (`WHERE`) MUST add one word for that condition before the ending, and no other index
may: `contact_company_id_primary_uq` on `contact(company_id) WHERE is_primary = 1`.
`tools/check_schemas.py` MUST fail for an index that is named otherwise.
Rationale: least privilege by construction, and one place to look for what a value can be.

### VI. Access Is Verified, Secrets Stay Out of Repos
Every request to the API, in production and in preview, MUST carry a valid Cloudflare Access token
or arrive over a Service Binding. Secrets MUST live in Cloudflare Secrets Store, bound only to the
Worker that needs them. API tokens, keys, and customer data MUST NOT appear in a repo, a log line,
or an error response. The API MUST enforce the signed-in user's role: READER reads anything and
changes nothing; MEMBER reads and changes records but cannot delete anything, change users,
settings, the rubric, the service catalog, or the AI model list; ADMIN can do anything.
Rationale: a CRM holds other people's contact details and signed agreements.

### VII. Automation Applies, a Person Can Change It
A research or scoring result MAY change a company record with no approval. What a person entered,
changed, cleared, or deleted MUST NOT be replaced by automation; a difference MUST be recorded where
the person can find it. Every automatic change MUST be recorded, traced to its run, and open to
change by a person. A result that is older than what is applied, or than a person's later decision,
MUST NOT be applied. A comparison of models MUST NOT change a company. Every run MUST be kept with
its model, answers, scores, token counts, and duration. All score arithmetic MUST be done in code,
never by a model. Text fetched from the web is untrusted input.
Rubric questions, answers, and enrichment facts MUST be worded positively, so that yes, true, or a
high value is always the good outcome (for example "Is the site mobile friendly?"). A need is
identified where an answer is false or low. The scoring and matching code, never a person, MUST do
that translation, and a person MUST NOT have to invert anything in their head.
Rationale: models are wrong sometimes, and comparing them requires an honest record. A person who
reads positive wording everywhere makes fewer mistakes than one who must flip some of it.

### VIII. Errors and Health (API)
Every piece of code that can raise an error MUST be surrounded by its own try/except block, written
inline at that spot, that logs the failing step, the error name and description, and the source
line. Error detail MUST stay in the logs. Responses carry `{"ok": false}`, a short error code where
the caller can act on it, and a `request_id`. `GET /api/v1/health` MUST check liveness only.
A log line for a failure MUST hold what a person needs to act on it: the error's type and message,
the step, the ids and names of the records involved, and what was and was not done. A failure with
a known cause MUST be answered with its own status and code. A 500 answer and a silent failure MUST
be rare and intended, never the default: a catch-all handler alone is not enough. Bad input MUST be
refused at the boundary, and the database's constraints are the last line behind that.
Rationale: operators get located detail from the logs, and a dependency problem cannot cascade
into a failing health check. Prevention is added to handling and does not replace it: a handler
stays also where an error is believed to be prevented, unless it can be shown with little effort
that the call cannot fail.

### IX. Repeatable Scripts
Every setup script MUST be idempotent. Names MUST be read from configuration, not hard-coded. Every
non-production environment a script creates MUST have a committed script that tears it down.
Production MUST NOT have a teardown script. Whenever a manual setup step is found that a person must do on a platform
such as Cloudflare or GitHub, it MUST be listed and tracked in `MANUAL-TASKS.md`. The file is created
when the first such step is found; a repo with no manual steps needs no such file.
Rationale: environments that can be rebuilt and removed by script are safe to change.

### X. One Look (UI)
The UI MUST use the Andexor Network Design System as `andexor-net-website` renders it: always the
dark palette with no theme toggle, the brand fonts, Font Awesome icons, `>>` mono eyebrows, and
color-only hover with no link underlines. It MUST NOT use emoji, italics, or "&" for "and", and
MUST use the Oxford comma. Every screen MUST work from 360 px to 1920 px wide and meet Web Content
Accessibility Guidelines (WCAG) 2.2 AA. Whenever a search finds more than one match, the UI MUST
present a list for the user to choose from.
Rationale: Carmen and andexor.net should be recognizable as siblings at first sight.

### XI. Writes Hold Under Concurrency and Lose No Data (API)
Every condition a write depends on MUST be checked in the write's own statement or transaction: a
stage, a status, an owner, the primary contact, that a record still exists or is still untouched.
A write MUST NOT rest on a read alone, because two people, a person and the scheduler, or a queue
message that is delivered twice can act between the read and the write. A change log or timeline
entry MUST be written under the same condition as its change, in the same transaction, so that an
entry exists exactly when the change happened. A handler that reads and then writes MUST have a
test in which a change arrives between its read and its write, run on the real schema.
No data may be lost by design. The record of a change and the change MUST be one transaction. Where
two stores hold one thing (a file and its row), the order of writes and of deletes MUST be chosen
so that a failure in between leaves nothing that a person can reach in a broken state. A delete, an
undo, or an overwrite MUST touch only what the same statement proves it may touch. Test data on
the preview MUST NOT be deleted by a test.
Rationale: each of these was found by an audit after the code was written, several times over. A
guardrail that is designed in costs one sentence in a specification; one that is found later costs
a fix for every place that lacks it.

### XII. Data Is Stored in the United States
Every store of data MUST be created in the `us` jurisdiction: an R2 bucket, a D1 database, and any
kind of store added later that offers one. A location hint is not enough, because it is a best
effort and names no country. A jurisdiction is set when a store is created and cannot be changed, so
a store outside it is created again, never kept. A bucket binding MUST name the jurisdiction, and a
unit test fails for one that does not. `tools/migrate.py` MUST refuse a database outside the
jurisdiction, so no schema and no data reach it. The scripts that create a store create it there.
Rationale: where data is held is decided once, by Ed, and not left to where a request came from.

## File Conventions

- Every source, script, and configuration file that allows comments MUST begin with the SPDX
  header (Apache-2.0, Andexor Network, Inc., Author Ed Jenkins), copied from an existing file.
- Only straight quotes (') and (") MAY be used, in every file.
- `wrangler.jsonc` MUST stay plain JSON with no comments, because scripts edit it.
- Cascading Style Sheets (CSS) hex colors MUST be uppercase.
- Documentation MUST spell out a name on first use with the acronym in parentheses.

## Tooling

- API: Python managed with `uv`; local runs and deploys with `pywrangler` through `uv run`;
  Cloudflare resources outside the Worker managed with the `cf` CLI.
- UI: Node.js and npm; Next.js static export; Prettier with 4 spaces; Vitest and Playwright.
- No Bun and no Docker unless a reason is recorded in a Spec Kit specification.
- Whenever scaffolding of a Next.js or FastAPI app begins, its initial version MUST be set to `1.0.0` (the version in `package.json` or `pyproject.toml`).

## Delivery Workflow

- Work follows Spec Kit: constitution, specification, plan, tasks, implement.
- A specification and a plan MUST answer "how does this break?" before any code is written: for
  each write, what happens when two run at the same moment, when it stops halfway, when its input
  is wrong, and when a dependency is down. Before tasks are written, the whole design MUST be read
  once more for consistency.
- A problem that shows up a second time is a class, not an instance: the fix MUST cover every
  place with the same shape, and MUST add a rule here or a check that fails by itself.
- Changes reach `main` only through a pull request that passes the required check
  `Preview and smoke test`.

## Governance

This constitution supersedes other practices in the Carmen repos. Amendments MUST be made in
`andexor-carmen-api` through a pull request that states the reason and updates the version. Work proceeds on one repo
at a time: `andexor-carmen-ui` is not a concern until work begins in it, and it then receives the
current constitution, copied unchanged. Versioning follows semantic versioning: MAJOR for
removing or redefining a principle, MINOR for adding a principle or materially expanding guidance,
PATCH for wording fixes. Reviewers MUST check each pull request against these principles, and any
deviation MUST be justified in the pull request.

**Version**: 4.1.0 | **Ratified**: 2026-11-15 | **Last Amended**: 2026-12-07

Amendment 4.1.0 (2026-12-07) adds principle XII. Reason, decided by Ed: all data is stored in the
United States. The buckets and the databases were created with a location hint only, which names no
country; before launch they were deleted and created again, empty, in the `us` jurisdiction (issue #245).

Amendment 4.0.0 (2026-12-01) redefines principle VII, which was "AI Proposes, a Person Decides".
Reason, decided by Ed: to work with speed at scale, with no approval step, and to adapt and refine
the algorithms as needed. See `specs/073-no-approval/spec.md`.
