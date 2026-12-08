<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: The findings of the audit of 2026-12-08

**Created**: 2026-12-08

**Status**: Built, one pull request for each issue (#259 to #278).

**Input**: The audit of the whole repo on 2026-12-08, 20 findings, each confirmed against the code and filed as an issue.

## Requirements

- **FR-001** (#259): A fact that the uptime checker owns (`records.CHECKER_FACTS`) is written by the checker alone. Every other door answers 400 for such a key: `POST /api/v1/companies/{company_id}/facts` (`WRITE`), `PATCH /api/v1/facts/{fact_id}` (`WRITE`, for the key the fact has and the key it would get), the machine methods `create_lead` and `add_facts` (`MACHINE`), and a CSV import's mapping (`WRITE`).
- **FR-002** (#260): A measured question is not answered from a fact that the research gives two values for, as for a judged question (`specs/072-add-ai-models/spec.md`).
- **FR-003** (#261): An agreement gets one renewal alert and one task for an end date, also when its notice days or `renewal.default_notice_days` are lowered after the alert was made.
- **FR-004** (#262): `GET /api/v1/reports/models/findings` (`READ`) removes fact values from an explanation only for a key of free text: one with the type `TEXT`, or one that is not in `enrichment_key`. The value of any other well-known key stays, also when a person typed other words there.
- **FR-005** (#263): The proposals email is sent also when the research and scoring step raises, from the stored scores and with a sentence that says so. The job is not queued again, so nothing is paid twice.
- **FR-006** (#264): `DELETE /api/v1/companies/{company_id}` (`DELETE`) is written only while the company still holds what the delete read, is read again when it does not, answers 404 when it is gone, and removes the icon that the deleted row named.
- **FR-007** (#265): `tools/check_schemas.py` fails for a migration not yet on `main` that drops or renames a table or a column, unless its base file names, in a line `-- Unused since #<pull request>`, the earlier pull request whose code stopped the use. No endpoint changes.
- **FR-008** (#266): Text that cannot be encoded (half of a surrogate pair) is answered 400 and not stored: in the JSON body of any route, whichever field holds it, and in the fields of the machine methods. The limit of a text field is 100,000 bytes, no longer 100,000 characters.
- **FR-009** (#267): A queued scoring run is not stopped as stuck while the research run it waits for is queued or running, or finished less than `ai.run.stuck_minutes` ago.
- **FR-010** (#268): `schema_migration` holds the sha256 of each migration applied from `0065` on, and `tools/migrate.py` stops, applying nothing, when an applied migration differs from its file. Rows from before have none and are not compared.
- **FR-011** (#269): A test sends a write with a foreign `Origin` through the whole application and gets 403, and the same write with no `Origin` is carried out.
- **FR-012** (#270): `PATCH /api/v1/settings` (`MANAGE`) answers 400 for `rescore.requested` and `rescore.failures`, which Carmen alone writes. Turning `rescore.auto` to `ON` still puts the count back to 0.
- **FR-013** (#271): Dependabot proposes a release of a GitHub Action only after a week, like a package, and a secret of the pipeline is given to the steps that use it, never to a whole job.
- **FR-014** (#272): A run that fails after a provider replied keeps `input_tokens`, `output_tokens`, and `search_count` of the replies that came, and a run that succeeds after an unreadable asking counts both. A run stopped at its time limit still keeps none (`specs/072-add-ai-models/spec.md`).
- **FR-015** (#273): `tools/migrate.py` migrates the database whose id `wrangler.jsonc` binds for that environment, and keeps no database name of its own. The jurisdiction check stays.
- **FR-016** (#274): Only a terminated agreement holds a termination date: `POST /api/v1/agreements` (`WRITE`) drops one for any other status, and `PATCH /api/v1/agreements/{agreement_id}` (`WRITE`) stores none unless the resulting status is `TERMINATED`. The database holds the same rule, and the rules of an active agreement (`specs/024-renewal-policy/spec.md`), as `CHECK`s of `agreement` (#311).
- **FR-017** (#275): `create_lead` (`MACHINE`) answers a bad request for a source that is not an active code of `LEAD_SOURCE`, also when the lead matches a company, and stores nothing (`specs/014-machine-methods/spec.md`).
- **FR-018** (#276): `POST /api/v1/imports/preview` and `POST /api/v1/imports` (`WRITE`) answer 413 for a file over 5,000,000 characters before it is parsed, and for one over `import.max_rows` at the first row over it.
- **FR-019** (#277): `README.md` and `MANUAL-TASKS.md` name the scripts that exist, say which are disabled, and say which keys the preview binds. A unit test holds the names.
- **FR-020** (#278): The API document describes `renewing_within_days` of `GET /api/v1/agreements` (`READ`) by the end date, as the code and `specs/008-agreements-and-documents/spec.md` FR-002 do.
