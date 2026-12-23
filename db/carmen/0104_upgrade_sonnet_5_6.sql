-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: upgrade_sonnet_5_6.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- Issue #433, specs/145-upgrade-sonnet-5-6/spec.md, Ed, 2026-12-22. The row of Claude Sonnet becomes the new
-- version, as migration 0076 did for Jev, so the default models keep naming it and no row names Sonnet 5.5 any
-- more. Runs already stored keep the version that answered them (ai_run.model_id_used). The list prices are the same.
UPDATE ai_model
   SET model_id = 'claude-sonnet-5-6'
 WHERE id = '00000000-0000-4000-8000-000000000001' AND model_id = 'claude-sonnet-5-5';
