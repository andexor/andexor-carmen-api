-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: ai_run_unknown_reason.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Issue #165, specs/072-add-ai-models/spec.md. Why a question was left unknown, in parts that a
-- screen can show, sort, and filter, beside the note in words. This only adds. A row from before
-- these columns has none of them.

INSERT INTO srt (domain, code, label, description, sort_order) VALUES
  ('UNKNOWN_REASON', 'WEAK_EVIDENCE', 'Weak evidence', 'The model leaned to an answer, but did not find enough information to use it', 1),
  ('UNKNOWN_REASON', 'NOT_SURE', 'Not sure', 'The model did not lean far enough to yes or to no', 2);

ALTER TABLE ai_run_unknown ADD COLUMN reason TEXT;  -- SRT domain: UNKNOWN_REASON
ALTER TABLE ai_run_unknown ADD COLUMN leaning TEXT;  -- the answer the model leaned to: YES, NO, a rating, or a choice code; NULL when it leaned to none
ALTER TABLE ai_run_unknown ADD COLUMN leaning_probability REAL CHECK (leaning_probability BETWEEN 0 AND 1);  -- for NOT_SURE: the probability of yes
ALTER TABLE ai_run_unknown ADD COLUMN evidence REAL CHECK (evidence BETWEEN 0 AND 1);  -- the score of "is there enough information"; NULL when the model gave none
ALTER TABLE ai_run_unknown ADD COLUMN evidence_needed REAL CHECK (evidence_needed BETWEEN 0 AND 1);  -- the threshold when the run was made
ALTER TABLE ai_run_unknown ADD COLUMN question TEXT;  -- the question as it was asked, so that a later change of wording does not rewrite it
