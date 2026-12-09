-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: first_score_budget.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- #280, specs/118-first-score-budget/spec.md. The cost of a run is computed from its stored tokens and searches
-- and the list price of its model. A web search is billed apart from tokens.
ALTER TABLE ai_model ADD COLUMN search_usd_per_thousand REAL CHECK (search_usd_per_thousand >= 0);
UPDATE ai_model SET search_usd_per_thousand = 10 WHERE provider = 'CLAUDE';

-- The scoring runs of a research run are looked up by it.
CREATE INDEX ai_run_input_run_id_idx ON ai_run(input_run_id);

INSERT INTO setting (key, value, description) VALUES
  ('first_score.daily_budget_usd', '10', 'US dollars that the first scores Carmen starts by itself may cost in any 24 hours, from 0 to 1000. No company is started once they cost that much');
