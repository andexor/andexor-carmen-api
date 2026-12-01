-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: run_by_proposals.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- 1 for a run that a proposals job made. A job uses again only such a run, so a run made to compare
-- models, or any other run that was asked for, never becomes the base of a proposal
-- (specs/075-proposals-own-runs/spec.md).
ALTER TABLE ai_run ADD COLUMN by_proposals INTEGER NOT NULL DEFAULT 0 CHECK (by_proposals IN (0, 1));
