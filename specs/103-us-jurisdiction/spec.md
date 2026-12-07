<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: All data is stored in the United States

**Feature Branch**: `245-us-jurisdiction`

**Created**: 2026-12-07

**Status**: Implemented.

**Input**: Issue #245. Ed, 2026-12-07: all buckets and both databases are in the US jurisdiction, as a standing policy for new ones. The buckets and the databases had only the location hint `enam`, which is a best effort and names no country. We are not live, so the existing ones are deleted and created again, empty, and the databases are filled by the migrations alone.

## Requirements

- **FR-001**: Every R2 bucket and every D1 database of Carmen is created in the `us` jurisdiction. A location hint is never used in its place.
- **FR-002**: Every bucket binding in `wrangler.jsonc` carries `"jurisdiction": "us"`, in both environments. A unit test fails for one that does not.
- **FR-003**: `tools/migrate.py` refuses a database that is not in the `us` jurisdiction, so the pipeline stops before a schema or any data reaches it. A database binding cannot name a jurisdiction, so this is its guardrail.
- **FR-004**: `preview-create.sh` creates the preview database and the preview buckets in the jurisdiction, and stops for a database that exists outside it. `preview-delete.sh` finds and deletes the buckets there.
- **FR-005**: The constitution holds the rule as principle XII (version 4.1.0).

## What was done on Cloudflare, 2026-12-07

| Store | Before | After |
|-------|--------|-------|
| Bucket `andexor-carmen-api-prev` | no jurisdiction, 306 test objects | deleted; created again in `us`, empty |
| Bucket `andexor-carmen-api-prod` | no jurisdiction, empty | deleted; created again in `us`, empty |
| Database `andexor-carmen-api-prev` | no jurisdiction, test data | deleted; created again in `us` with a new id; every migration applied |
| Database `andexor-carmen-api-prod` | no jurisdiction | deleted; created again in `us` with a new id; every migration applied |

No object and no row was copied. Every setting and every code comes from the migrations. The first person who signs in to an empty database becomes the `ADMIN` again.

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| A bucket is created later without the jurisdiction | Its binding names `us`, so the deploy does not find it and fails; nothing is stored outside |
| A binding is added without the jurisdiction | The unit test fails before the pull request's check deploys anything |
| A database is created later without the jurisdiction | `tools/migrate.py` stops the pipeline with the database's name and where it is |
| `preview-create.sh` runs while an old preview database exists | It stops and names `preview-delete.sh`; it never migrates a database outside the jurisdiction |
| A `cf r2` command is run without `--cf-r2-jurisdiction us` | The bucket is not found. Nothing is changed |
| The Workers that were deployed before this change | They are bound to the deleted stores and fail until this change is deployed. Accepted by Ed: Carmen is not live |

## Success Criteria

- **SC-001**: `cf d1 list` shows both Carmen databases with the jurisdiction `us`, and `cf r2 buckets list --cf-r2-jurisdiction us` lists every Carmen bucket; the list without the jurisdiction has none.
- **SC-002**: The smoke test passes on the preview with the new stores.
