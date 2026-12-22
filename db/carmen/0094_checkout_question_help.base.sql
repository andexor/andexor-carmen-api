-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: checkout_question_help.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- specs/131-research-yes-only/spec.md, FR-005 and FR-007. When research gives no fact, a model judges the question from the
-- dossier, and it saw only the question. In a real run it answered NO for www.cloudflare.com because no checkout was seen.
-- help goes to the model with the question (ai.criteria_text, ai.question_text), so it is held to the rule of the fact.
UPDATE rubric_criterion SET help = 'YES when the material shows a cart, a buy button, or a payment page that works on the company''s researched site. Never NO: that no checkout was found, seen, or mentioned does not show that there is none, and only a person records a NO. Otherwise unknown.'
 WHERE id = '00000000-0000-4000-8000-000000000220';

INSERT INTO srt (domain, code, label, description, sort_order) VALUES
  ('UNKNOWN_REASON', 'PERSON_ONLY', 'NO only from a person', 'The model answered NO to a question whose NO only a person may record, so its answer is not used', 3);
