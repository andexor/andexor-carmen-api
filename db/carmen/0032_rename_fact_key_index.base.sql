-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: rename_fact_key_index.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- An index is named with the full name of its table and its columns (constitution 2.2.0, principle V).
-- Migration 0031 named the index on enrichment_fact(key) "enrichment_key_idx", which leaves out half
-- of the table's name. 0031 was already applied to both databases, so the name is corrected here
-- and not by editing that file. Issue #91.

DROP INDEX enrichment_key_idx;
CREATE INDEX enrichment_fact_key_idx ON enrichment_fact(key);
