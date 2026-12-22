-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: recent_announcements.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- #328, specs/139-recent-announcements/spec.md. Research looks for the company's own news of the past year, and code
-- answers the question from the fact (scoring.fact_answer): no model is asked it when the fact is there. Research may
-- record NO for this key (research_may_say_no stays 1): a news page whose newest item is old is evidence that was found.
INSERT INTO enrichment_key (key, label, value_type, description, sort_order) VALUES
  ('recent_announcements', 'Recent announcements', 'YES_NO',
   'Answers: Have they announced news about themselves in the past year? An announcement is a press release or a news post that the company itself published about itself, on its own site or through a press release service (PR Newswire, Business Wire, GlobeNewswire, and the like): an opening, a hire, an award, a new product, a partnership, an event, and the like. A how-to article, a sales promotion, a social media post, and a story that a newspaper or another business wrote are not announcements. YES when the dossier shows an announcement dated in the last 12 months. NO when the dossier shows no such announcement and says that the company has a news or press page whose newest dated item, of any kind, is older than the last 12 months. No fact when there is no news or press page, when its items show no dates or could not be read, or when its recent items are not announcements. A blog of articles is not a news or press page. Nothing found is no fact. source_url is the address of the newest announcement, or of the news or press page for a NO, and notes say what was announced and its date, or the date of the newest item for a NO', 28);

-- The question is about the business, not one of its sites, so it is company-wide, as 220 and 224 to 229 are. When
-- research gives no fact, a model judges the question from the dossier, and help goes to it with the question
-- (ai.criteria_text, ai.question_text), so it is held to the rule of the fact.
UPDATE rubric_criterion SET enrichment_key = 'recent_announcements', company_wide = 1,
       help = 'A press release or a news post that the company itself published about itself, on its own site or through a press release service: an opening, a hire, an award, a new product, a partnership, an event, and the like. A how-to article, a sales promotion, a social media post, and a story that a newspaper or another business wrote do not count. YES when the material shows one dated in the last 12 months. NO when it shows none and says that the company has a news or press page whose newest dated item, of any kind, is older than the last 12 months. That none was found is not a NO. Unknown when there is no news or press page, when its items show no dates or could not be read, or when its recent items are not such news.'
 WHERE id = '00000000-0000-4000-8000-000000000231';

-- The answer is taken from the fact, and the company's scores read the question company-wide, so the scores follow.
UPDATE setting SET value = CASE key WHEN 'rescore.requested' THEN strftime('%Y-%m-%dT%H:%M:%SZ', 'now') || ' announcements99' ELSE '0' END,
       updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
 WHERE key IN ('rescore.requested', 'rescore.failures');
