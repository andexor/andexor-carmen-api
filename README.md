# Andexor Carmen API

Andexor Carmen is the Customer Relationship Management (CRM) system for Andexor Network. It tracks a company from first lead information, through research, qualification, and scoring, into deals, agreements, and the ongoing customer relationship.

This repo holds the back-end services: FastAPI on Cloudflare Python Workers with D1 and R2, served at `carmen.andexor.net/api/*`, behind Cloudflare Access. It is also the **governing repository** of Carmen: it holds the master Product Requirements Document (PRD), the common data model, and the Spec Kit constitution, which `andexor-carmen-main` held until it was merged into this repo (`specs/070-merge-main-repo/spec.md`).

| Repo | Role |
| --- | --- |
| `andexor-carmen-api` | Back-end services, the data model, and the governing documents (this repo) |
| `andexor-carmen-ui` | Front-end web app (Next.js on Cloudflare Workers) |

- Requirements: [`PRD.md`](PRD.md). Part I is the product, for both Carmen apps (it was the master PRD); Part II is what this app must do. It is frozen. Later decisions are in [`specs/`](specs/), and where they differ from a PRD, the spec governs.
- Data model: [`db/README.md`](db/README.md), with the migrations in `db/carmen/` and the diagrams in `doc/uml/`.
- Conventions: [`CLAUDE.md`](CLAUDE.md).
- Constitution: `.specify/memory/constitution.md`, written here and copied unchanged into `andexor-carmen-ui`.
- Machine setup: [`setup.md`](setup.md). Manual platform steps: [`MANUAL-TASKS.md`](MANUAL-TASKS.md).
- The pipeline: [`CICD.md`](CICD.md). The Cloudflare CLI and MCP servers: [`cli-and-mcp.md`](cli-and-mcp.md).

Work follows Spec Kit. The feature backlog is section 13 of the PRD.

```
PRD.md               the Product Requirements Document (frozen): Part I the product, Part II this app
prompt.txt           the request that Carmen began with
specs/               Spec Kit specifications; 000-repo-setup records what changed since the PRD
specs/main/          the specifications of andexor-carmen-main, with their own numbers
db/                  the common data model: README.md, and the numbered migrations in carmen/
doc/uml/             PlantUML entity-relationship diagrams, generated from the schema
src/worker.py        the Worker entry point: requests, the queue, the hourly scheduler, and the machine methods over a Service Binding
src/app.py           the FastAPI application: the endpoints of the records, the machine methods, and the settings
src/core.py          the application object, the caller and the role check, and the helpers every module shares
src/outbox.py        records and sends every email
src/scores.py        stored scores and the rescore job
src/runs.py          AI runs
src/csv_import.py    CSV imports
src/preferences.py   how each person likes to see each view
src/reports.py       reports on the models, with no company named
src/uptime.py        the uptime checker
src/logos.py         a company's logo: the icon of its website
src/notes.py         the notes of a company
src/questions.py     questions about a company and their answers
src/proposals.py     service proposals
src/scheduler.py     the hourly scheduler and the digest
src/records.py       what a caller may write to each kind of record, the date rule, and the domain rule
src/scoring.py       the scoring engine: points, Fit, Need, confidence, recommendation
src/ai.py            AI adapters (stub, Claude, Workers AI, Jev), and the cleaning of what a model returns
src/prompts/         the prompts a model is given, as files with {{name}} placeholders
src/pages.py         reads a company's own website for a model that cannot search, its home page in a real browser
src/imports.py       the rules of a CSV import: reading the file, the column mapping, one row
src/access.py        Cloudflare Access token verification
src/models.py        GENERATED: the fields of every stored record and record body, for the OpenAPI specification
src/contract.py      the answers and bodies that are more than one record
tools/               the schema: new_migration.sh, build_schema.sh, check_schemas.py, migrate.py, gen_erd.py, public_suffix.py;
                     the contract: gen_models.py writes src/models.py from the schema, contract_check.py checks answers
src/notify.py        notifications: when the digest is due, what a message says, the email providers
src/templates/email/ the text of each email: the first line is the subject
src/roles.py         who may do what
tests/               unit tests, run by test-unit.sh
.github/workflows/   the pipeline: preview and smoke test, then production
wrangler.jsonc       the production Worker, and the preview Worker under env.preview
pyproject.toml       dependencies, managed with uv
pyrightconfig.json   strict type checking, for Pylance and for test-unit.sh
reports/             license and vulnerability reports, written by setup.sh
.specify/            Spec Kit; memory/constitution.md is written here and copied to andexor-carmen-ui
CICD.md              how the pipeline is built
cli-and-mcp.md       the Cloudflare CLI and the MCP servers
plantuml.sh          draws the diagrams in doc/uml as images (install-plantuml.sh first)
```

## Environments

| | Production | Preview |
| --- | --- | --- |
| Worker | `andexor-carmen-api` | `andexor-carmen-api-preview` |
| Route | `carmen.andexor.net/api/*` | `carmen-preview.andexor.net/api/*` |
| OpenAPI 3.1 specification, signed in | `https://carmen.andexor.net/api/openapi.json` | `https://carmen-preview.andexor.net/api/openapi.json` |
| Swagger UI, signed in | `https://carmen.andexor.net/api/docs` | `https://carmen-preview.andexor.net/api/docs` |
| D1 database, in the `us` jurisdiction | `andexor-carmen-api-prod` | `andexor-carmen-api-prev` |
| R2 bucket for documents and import files (`DOCS`), in the `us` jurisdiction | `andexor-carmen-api-prod` | `andexor-carmen-api-prev` |
| R2 bucket for company logos (`LOGOS`), in the `us` jurisdiction | `andexor-carmen-api-logos-prod` | `andexor-carmen-api-logos-prev` |
| Queue for AI runs and CSV imports (`RUNS`) | `andexor-carmen-api-runs-prod` | `andexor-carmen-api-runs-prev` |

Nothing is served from `workers.dev`.

## Scripts

| Script | Does |
| --- | --- |
| `setup.sh` | Installs the dependencies and writes the license and vulnerability reports |
| `test-unit.sh` | The schema checks, the strict type check (Pyright, as Pylance uses), then the unit tests, among them generated requests to every operation but DELETE (Schemathesis) and property tests of the pure code (Hypothesis): roles, token claims, record rules, the scoring engine, allowed origins, every route declares an action |
| `run.sh` | Local run at `http://localhost:8787`, with a local database built from the migrations. Acts as the user named by `DEV_USER_EMAIL` in `.dev.vars` |
| `preview-create.sh` | Disabled: it does nothing and is kept for reference. It made the preview database, buckets, and queue |
| `tools/node.sh` | Installs `wrangler`, `cf`, and `pyright` at the exact versions of `package-lock.json`. The test, deploy, and local run scripts run it |
| `tools/plan.sh` | Says what the pipeline does for a commit: which tests run, and whether production is deployed. It asks the next two |
| `tools/changed.sh` | Says how much testing the difference between two commits needs: none on the preview (`text`), the short smoke test, or the full one, by the lists it holds |
| `tools/tested.sh` | Says whether a commit of `main` holds exactly the files that its pull request's check passed on. The pipeline then deploys production without testing them again |
| `tools/vendor.sh` | Makes the deploy's lock file from `uv.lock`, vendors the packages, and fails when a deployed version is not the tested one. Every deploy runs it |
| `deploy-prev.sh` | Runs `test-unit.sh` (not with `--tested`, which the pipeline gives), migrates the preview database, deploys the preview Worker, and smoke tests it through Cloudflare Access; `--short` runs the short smoke test |
| `test-digest.sh` | Runs the scheduler on the preview now and sends today's digest at once, without waiting for its hour. The preview sends email by itself, as production does. Not part of the pipeline |
| `test-ai.sh` | Tries a real AI model on the preview, on demand: list, enable, or disable models, or run one (Claude, Workers AI, or a scoring-only model such as Jev with `--research`); `score` scores a stored research run again with a model, to compare versions on one dossier. `run` and `score` cost money. Not part of the pipeline |
| `preview-delete.sh` | Disabled: it does nothing and is kept for reference. It removed the preview Worker and its data |
| `test-email.sh` | Sends one real test message straight through Cloudflare Email Sending, without Carmen. Needs the `EMAIL_TEST_*` values in `.env` |
| `test-carmen.sh` | Prints the HTTP status that production answers to the Access service token in `.env`, which is allowed on the preview only |
| `test-carmen-preview.sh` | Prints the HTTP status that the preview answers to the same token |
| `health.sh` | Health check through Cloudflare Access: `./health.sh [preview\|production] [tries]`, 1 second apart |
| `deploy-prod.sh` | Production deploy by hand: runs `deploy-prev.sh` first, then migrates and deploys production |
| `reset.sh` | Highly destructive, for a reset Ed decided: deletes both databases that `wrangler.jsonc` names and creates them again, empty, in the `us` jurisdiction, writes their new ids into `wrangler.jsonc`, and empties every bucket in place. It asks you to type RESET first. Everything it prints also goes to a git-ignored `reset-<time>.log`, and the terminal waits for Enter before it closes. Kept with mode 644, so it is run on purpose: `bash reset.sh` |

## The data model

A schema change is a numbered migration in `db/carmen/`, in the same pull request as the code that needs it.

```
./tools/new_migration.sh short_name     # creates db/carmen/NNNN_short_name.base.sql; write the changes there
./tools/build_schema.sh                 # builds the .sql files and the diagrams
python3 tools/check_schemas.py          # runs every migration on SQLite and tries the rules
./tools/public_suffix.py <commit> <list file> >> db/carmen/NNNN_name.base.sql   # loads the Public Suffix List at a commit (specs/126-properties/spec.md)
```

Both need SQLite 3.47 or later. When the SQLite in your `python3` is older, they re-run themselves on a Python that `uv` manages, so install `uv`.

The pipeline applies the migrations: a pull request migrates the preview database before its smoke test, and a push to `main` migrates production before it deploys. When the files of `main` are exactly the ones the pull request's check passed on, `main` does not test them again (`specs/130-faster-ci/spec.md`). When only text changed (`tools/changed.sh`), the unit tests alone run, and production is not deployed when it already runs that code (`specs/142-skip-smoke-for-text/spec.md`). When only `src/` and `tests/` changed, the smoke test is the short one; the full one runs for every other change and every night (`specs/143-short-smoke-test/spec.md`). `python3 tools/migrate.py prev --dry-run` (or `prod`) shows what is pending.
