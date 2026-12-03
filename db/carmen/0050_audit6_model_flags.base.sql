-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: audit6_model_flags.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- A model has only the capabilities its adapter has (specs/078-audit6-patterns/spec.md, FR-014). The
-- API accepted these two flags before, where they did nothing. Under the rule such a row could not run
-- at all, so the rows are brought to the rule.
UPDATE ai_model SET web_search = 0 WHERE provider = 'WORKERS_AI' AND web_search = 1;
UPDATE ai_model SET can_research = 0 WHERE provider = 'TYPESAFE' AND can_research = 1;
