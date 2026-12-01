-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: haiku_search_note.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Issue #165, specs/072-add-ai-models/spec.md. The search failures that the note of 0036 names were
-- those of dynamic filtering, which Carmen no longer uses.

UPDATE ai_model SET notes = 'Research uses web search, which costs $10 for 1,000 searches on top of the token price. Above 100,000 prompt tokens the price is $0.50 in and $2.50 out.'
 WHERE id = '00000000-0000-4000-8000-000000000007';
