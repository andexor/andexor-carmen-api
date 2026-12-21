-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: phone_answered_any_hour.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- #321, specs/132-phone-answered/spec.md. Research looks for when the business answers its phone, and code answers the
-- question from the fact (scoring.fact_answer): no model is asked it when the fact is there. Research may record NO for
-- this key (research_may_say_no stays 1): stated hours are evidence that was found, not something that was not found.
INSERT INTO enrichment_key (key, label, value_type, description, sort_order) VALUES
  ('phone_answered_any_hour', 'Phone answered at any hour', 'YES_NO',
   'Answers: Is their phone answered at any hour? YES when the dossier shows that calls are answered 24 hours a day, 7 days a week, or after hours: by staff, an answering service, a call center, or an AI assistant, also when the line is for emergencies only. Voicemail is not an answer. NO when the dossier gives limited phone hours, says that callers leave a voicemail after hours, or gives limited opening hours, and nothing shows that calls are answered outside them. Being open 24 hours says nothing about the phone. No hours and no statement found is no fact', 22);

-- The question is about the business, not one of its sites (Ed, 2026-12-21), so it is company-wide, as question 220 is.
UPDATE rubric_criterion SET enrichment_key = 'phone_answered_any_hour', company_wide = 1
 WHERE id = '00000000-0000-4000-8000-000000000224';

-- The answer is taken from the fact, and the company's scores read the question company-wide, so the scores follow.
UPDATE setting SET value = CASE key WHEN 'rescore.requested' THEN strftime('%Y-%m-%dT%H:%M:%SZ', 'now') || ' phone90' ELSE '0' END,
       updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
 WHERE key IN ('rescore.requested', 'rescore.failures');

-- Research looks for more things with each issue from #317 to #328, and they share this limit (Ed, 2026-12-21). A value
-- that a person has already changed stays.
UPDATE setting SET value = '16', updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
 WHERE key = 'ai.research.max_searches' AND value = '5';
