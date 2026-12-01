-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: answer_basis.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Issue #165, specs/072-add-ai-models/spec.md. What each answer of a run rests on, and the question
-- as it was asked. A row from before these columns has none of them. This only adds, and rewords
-- the descriptions of two codes so that each says what it means.

INSERT INTO srt (domain, code, label, description, sort_order) VALUES
  ('ANSWER_BASIS', 'STRONG', 'Strong evidence', 'The model was asked whether there was enough information to answer the question, and its score reached the threshold that Carmen sets', 1),
  ('ANSWER_BASIS', 'WEAK', 'Weak evidence', 'The model gave an answer, but its score for having enough information to answer the question was below the threshold that Carmen sets, or it gave no score. Weak is the rule of Carmen, not a word of the model', 2),
  ('ANSWER_BASIS', 'FACT', 'From a fact', 'Code took the answer from a stored or researched fact. No model judged it. It is only as good as the fact', 3),
  ('ANSWER_BASIS', 'NOT_RATED', 'Evidence not rated', 'The model gives no score for its evidence, so how strong the evidence is, is not known', 4);

ALTER TABLE ai_run_answer ADD COLUMN basis TEXT;  -- SRT domain: ANSWER_BASIS
ALTER TABLE ai_run_answer ADD COLUMN evidence REAL CHECK (evidence BETWEEN 0 AND 1);  -- the score of "is there enough information"; NULL when the model gave none
ALTER TABLE ai_run_answer ADD COLUMN evidence_needed REAL CHECK (evidence_needed BETWEEN 0 AND 1);  -- the threshold when the run was made
ALTER TABLE ai_run_answer ADD COLUMN question TEXT;  -- the question as it was asked

UPDATE srt SET description = 'The model leaned to an answer, but its score for having enough information to answer the question was below the threshold that Carmen sets, or it gave no score. Weak is the rule of Carmen, not a word of the model'
 WHERE domain = 'UNKNOWN_REASON' AND code = 'WEAK_EVIDENCE';
UPDATE srt SET description = 'The probability of yes was between the two thresholds that Carmen sets for YES and for NO, so the model did not lean far enough to either'
 WHERE domain = 'UNKNOWN_REASON' AND code = 'NOT_SURE';
