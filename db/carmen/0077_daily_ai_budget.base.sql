-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: daily_ai_budget.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- specs/123-daily-ai-budget/spec.md (issue #335). One budget in US dollars for every paid AI run of a day, which
-- starts at 00:00 UTC. A run that does not fit waits as HELD and is started again when a day has room for it.
INSERT INTO srt (domain, code, label, description, sort_order) VALUES
  ('RUN_STATUS', 'HELD', 'Held', 'Waiting for room in the daily AI budget; started again when a day has room', 5),
  ('NOTIFICATION_KIND', 'BUDGET_REACHED', 'Daily AI budget reached', 'The first time on a day that a run waits for the daily AI budget, with what waits', 6);

-- When the run was last held. A run that is started again keeps it, so its history shows that it waited.
ALTER TABLE ai_run ADD COLUMN held_at TEXT;

-- What was spent today is read by the moment a run began, and what waits by its status and age.
CREATE INDEX ai_run_started_at_idx ON ai_run(started_at);
CREATE INDEX ai_run_status_created_at_idx ON ai_run(status, created_at);

-- The budget covers every run now, not only the first scores, so it has a name of its own. 2 US dollars (Ed, 2026-12-09).
INSERT INTO setting (key, value, description) VALUES
  ('ai.daily_budget_usd', '2', 'US dollars that the paid AI runs of one day (from 00:00 UTC) may cost, from 0 to 1000. A run a person starts always runs and counts; every other run waits for a day with room');
DELETE FROM setting WHERE key = 'first_score.daily_budget_usd';
UPDATE setting SET description = 'Most companies that Carmen researches and scores by itself in one day, from 00:00 UTC. Each one is a paid research run and a paid scoring run. The rest wait'
  WHERE key = 'first_score.daily_cap';
