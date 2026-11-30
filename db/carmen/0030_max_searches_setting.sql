-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: max_searches_setting.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- A research run by a model that searches the web is billed for each search. andexor-carmen-api
-- has read its limit from this setting since its Claude adapter was built
-- (specs/010-ai-adapter-claude there), with 5 as the fallback, but no migration ever added the
-- setting, so the limit could not be changed. The API accepts 1 to 20. Issue #89.

INSERT INTO setting (key, value, description) VALUES
  ('ai.research.max_searches', '5', 'The most web searches one research run may make. Each search is billed. From 1 to 20');
