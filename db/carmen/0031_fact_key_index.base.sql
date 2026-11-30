-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: fact_key_index.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- The names of the facts in use are listed for auto-complete (GET /api/v1/facts/keys in
-- andexor-carmen-api). The only index on enrichment_fact starts with company_id, so that list read
-- every fact that is stored. With this index the API reads one row for each distinct key.
-- Measured on 150,000 facts: 56 ms without it, 0.2 ms with it and the changed query. Issue #91.

CREATE INDEX enrichment_key_idx ON enrichment_fact(key);
