<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Merge andexor-carmen-main into this repo

**Feature Branch**: `161-merge-main-repo`

**Created**: 2026-11-30

**Status**: Implemented on the branch. Not merged until Ed has reviewed it.

**Input**: Issue #161. Ed decided on 2026-11-30 to merge the governing repo into the API repo before work on the UI begins. A third repo fits a system of many small services, where no one service owns the shared model. Carmen's data model has one consumer, the API, and every schema change cost two pull requests in a required order. `andexor-carmen-main` itself is not changed by this work. This spec replaces `specs/000-repo-setup/spec.md` FR-006 and FR-013 (no schema here, a checkout of the main repo in the pipeline), `specs/048-remove-dead-code/spec.md` FR-001 (the PlantUML scripts return, because the diagrams now live here), and `specs/main/019-who-applies-a-migration/spec.md` where it says a migration is applied by hand before its pull request.

## User Scenarios and Testing

### User Story 1 - A schema change is one pull request (Priority: P1)

**Independent Test**: `./unit-test.sh` runs the schema checks, the type check, and the unit tests with no other repo on the machine. The unit test `test_nothing_needs_a_second_repo`.

**Acceptance Scenarios**:

1. **Given** a change that needs a new column,\
   **When** its pull request is opened,\
   **Then** the migration and the code are in it together, and its check migrates the preview, deploys the preview, and smoke tests the two together.
2. **Given** that pull request is merged,\
   **When** the pipeline of `main` runs,\
   **Then** it migrates production and then deploys, with nothing for a person to do.
3. **Given** a machine with only this repo,\
   **When** `./run.sh`, `./preview-test.sh`, or `./deploy.sh` runs,\
   **Then** it finds the migrations in `db/carmen/` and the runner in `tools/`.

### User Story 2 - Nothing that the main repo held is lost (Priority: P1)

**Independent Test**: Every migration in `db/carmen/` and every file under `doc/` is byte for byte the file in `andexor-carmen-main` at its commit `4bf4fcd`. `python3 tools/check_schemas.py` prints ALL PASS.

**Acceptance Scenarios**:

1. **Given** a file that only the main repo had,\
   **When** this repo is read,\
   **Then** the file is here: the migrations, the schema tools, the diagrams, the master PRD, its specs, `CICD.md`, `cli-and-mcp.md`, `prompt.txt`, and the PlantUML scripts.
2. **Given** a file that both repos had with different content (`CLAUDE.md`, `README.md`, `setup.md`, `MANUAL-TASKS.md`),\
   **When** it is read here,\
   **Then** it holds what both said, in one order, with each statement about where things live brought up to date.
3. **Given** the two PRDs,\
   **When** they are read here,\
   **Then** they are one file, `PRD.md`: Part I is the master PRD and Part II is this app's PRD, each section has the number it had, and no requirement is changed.

### User Story 3 - A migration cannot break what is running (Priority: P1)

**Independent Test**: The rules in `CLAUDE.md`, "The data model and its migrations", and in the constitution, principle V.

**Acceptance Scenarios**:

1. **Given** a deploy that fails after production was migrated,\
   **When** the old code keeps running,\
   **Then** it still works, because a migration only adds what the old code does not need and removes nothing it uses.
2. **Given** a pull request whose migration has reached the preview database,\
   **When** the migration turns out wrong,\
   **Then** it is corrected by one more migration, never by editing the file, and the preview's test data is kept.

## Requirements

### Functional Requirements

- **FR-001**: `db/` (with `db/carmen/` and its 33 migrations), `doc/uml/`, and the six schema tools (`new_migration.sh`, `build_schema.sh`, `build_schema.py`, `check_schemas.py`, `migrate.py`, `gen_erd.py`) are copied from `andexor-carmen-main`, unchanged but for FR-002.
- **FR-002**: `0001_init.sql` and `0002_schema_review_fixes.sql` were built before the generator took its present form. `build_schema.BUILT_EARLIER` names them: `build_schema.py` keeps them and `check_schemas.py` does not compare them with the generator. Once on `main` they are held unchanged like every migration there.
- **FR-003**: `preview-test.sh`, `preview-create.sh`, `deploy.sh`, `run.sh`, `tools/gen_models.py`, and `.github/workflows/ci.yml` use `db/carmen/` and `tools/migrate.py` in this repo. The variable `CARMEN_MAIN` and the second checkout in the pipeline are removed.
- **FR-004**: `unit-test.sh` runs `tools/check_schemas.py` first, so the schema checks and the type check that the main repo's workflow `checks.yml` ran are part of this repo's required check, `Preview and smoke test`. That workflow is not copied: two workflows with a job of the same name would both report under the required check. The pipeline's checkout fetches the whole history, because the schema checks compare the migrations with `origin/main`.
- **FR-005**: The two PRDs are merged into `PRD.md`, by Ed's decision of 2026-11-30, as the one exception to their being frozen. Part I is the master PRD, with its sections named "Master 1" to "Master 14"; Part II is this app's PRD, with its sections 1 to 13. Every section keeps its number, so a citation in a specification ("master section 7", "section 5.2") still leads to the same text. A reference inside Part I to one of its own sections now says "Master N". The file begins with how it is built and a table of where each subject is in both parts.
- **FR-013**: The merge of the PRDs changes no requirement. Besides the two titles and status lines, it changes only these statements about which repo holds what: in Part I, the convention line and the repo table of Master 2 (two repos; the `api/` folder that was never made is no longer named), the requirements row of Master 4, the migrations line of Master 10, and Master 13 (its title, first paragraph, table heading, and implementation order); in Part II, the "Governed by" line (removed), the first line of section 3 (the schema is `db/carmen/` here; the copy script that was never made is no longer named), the `db/README.md` path in section 6, and the `sync_schema.sh` row of section 9 (removed). The readiness checklist of Master 14 is history and is unchanged.
- **FR-006**: The specs of the main repo are in `specs/main/`, with their own numbers. New specs continue this repo's numbers. Spec Kit's numbering looks only at folders whose name begins with digits, so it is not affected.
- **FR-007**: `CLAUDE.md`, `README.md`, `setup.md`, and `MANUAL-TASKS.md` are merged from both repos. `CICD.md`, `cli-and-mcp.md`, `prompt.txt`, `plantuml.sh`, and `install-plantuml.sh` are copied. `.gitignore` already held every entry of the main repo's.
- **FR-008**: A document from before this merge that names `andexor-carmen-main` is history and is not rewritten. `CLAUDE.md` says how to read it: `andexor-carmen-main/PRD.md` is Part I of `PRD.md`, `andexor-carmen-main/specs/NNN` is `specs/main/NNN`, and every other path is the same path here.
- **FR-009**: The constitution is version 3.0.0 (MAJOR: principle I and the governance are redefined). It names this repo as the governing one, and principle V gains the rules for a migration: in the same pull request as its code, applied by the pipeline, harmless to the code that is running, and never edited once it has reached a database.
- **FR-010**: A pull request that touches `db/` waits for Ed's review.
- **FR-011**: `install-spec-kit.sh` installs Spec Kit 1.4.5. The Spec Kit files in `.specify/` are this repo's own, which were newer than the main repo's; they are not made again by this change.
- **FR-014**: Every script that calls `uv run` or `uv sync` clears `VIRTUAL_ENV` first (Ed, 2026-11-30). A terminal whose editor points that variable at `.venv-workers` made each call print a warning, although uv used the project's `.venv` either way. The unit test `test_a_script_that_calls_uv_clears_the_environment_a_terminal_may_have_set` holds this for every script, also one added later.
- **FR-012**: `andexor-carmen-main` is not changed. Archiving it is a manual step in `MANUAL-TASKS.md`.

### Endpoints

No endpoint is added or removed, and no action changes. No migration is added: both databases stay at schema version 33.

## Out of Scope

- The Git history of the files that came from the main repo. They are copied as they are at its commit `4bf4fcd`; their history stays readable in that repo, which is to be archived, not deleted.
- Moving the front end's setup notes into `andexor-carmen-ui`, which does not exist yet. They are kept in `setup.md` under their own heading.

## Success Criteria

- **SC-001**: `./unit-test.sh` passes: the schema checks print ALL PASS, the type check is clean for `src`, `tests`, and `tools` (the six schema tools included), and the unit tests pass with `test_nothing_needs_a_second_repo`.
- **SC-002**: The check `Preview and smoke test` passes on the pull request with no checkout of another repo: the preview database is found up to date at version 33, and the smoke test passes.
- **SC-003**: Every file in `db/carmen/` and `doc/` is identical to the file in `andexor-carmen-main`.
