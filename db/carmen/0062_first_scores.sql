-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: first_scores.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Issue #232, specs/112-first-scores/spec.md. A company with no score is researched and scored by
-- Carmen itself, once, under a cap for each day. This only adds, so the code that is running keeps working.

-- 1 for a company that the pipeline's smoke test or another test made (specs/074-prev-like-prod/spec.md).
-- Carmen starts no paid run for it by itself. The mark is set when the company is created, in the
-- preview alone, and never changes.
ALTER TABLE company ADD COLUMN pipeline_test INTEGER NOT NULL DEFAULT 0 CHECK (pipeline_test IN (0,1));
-- An import hands its mark to every company it makes.
ALTER TABLE import_batch ADD COLUMN pipeline_test INTEGER NOT NULL DEFAULT 0 CHECK (pipeline_test IN (0,1));

-- The companies that exist are test data: production holds none, and the preview holds what tests and
-- the smoke test made, which cannot be told apart. They are left alone, so that nothing is paid for
-- them. A company made from now on is scored by itself.
UPDATE company SET pipeline_test = 1;

-- 1 for the research run that Carmen started by itself for a company with no score. A mark of its own:
-- a run with no user is not enough, because a service token has none either. A company gets one such
-- run in its life, which the index holds; a failed one is not started again.
ALTER TABLE ai_run ADD COLUMN by_first_score INTEGER NOT NULL DEFAULT 0 CHECK (by_first_score IN (0,1));
CREATE UNIQUE INDEX ai_run_company_id_first_uq ON ai_run(company_id) WHERE by_first_score = 1;
-- The count of a day's starts reads the newest such runs.
CREATE INDEX ai_run_created_at_first_idx ON ai_run(created_at) WHERE by_first_score = 1;

INSERT INTO setting (key, value, description) VALUES
  ('first_score.auto', 'ON', 'ON: a company with no score is researched and scored by Carmen itself, once. OFF: nothing is started, and the companies wait until this is ON again'),
  ('first_score.daily_cap', '25', 'Most companies that Carmen researches and scores by itself in any 24 hours. Each one is a paid research run and a paid scoring run. The rest wait'),
  ('first_score.per_run', '5', 'Most companies that one hourly run of the scheduler starts by itself; the rest wait for the next run');
