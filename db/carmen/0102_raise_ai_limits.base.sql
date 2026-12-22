-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: raise_ai_limits.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- specs/141-raise-ai-limits/spec.md. A value that a person changed stays.
UPDATE setting SET value = '10', updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE key = 'ai.daily_budget_usd' AND value = '2';
UPDATE setting SET value = '50', updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE key = 'auto_run.daily_cap' AND value = '25';
