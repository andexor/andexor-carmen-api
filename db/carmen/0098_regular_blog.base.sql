-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: regular_blog.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- #326, specs/138-regular-blog/spec.md. Research looks for a blog that is kept up, and code answers the question from
-- the fact (scoring.fact_answer): no model is asked it when the fact is there. For this key alone, that research looked
-- for a blog and found none is a NO (Ed, 2026-12-22), so research_may_say_no stays 1 and the description says so: the
-- facts prompt follows a key's own description where it differs from the rule that nothing found is never a NO.
INSERT INTO enrichment_key (key, label, value_type, description, sort_order) VALUES
  ('regular_blog', 'Regular blog', 'YES_NO',
   'Answers: Do they publish articles regularly? A blog here is a blog, a news section, or articles that the company publishes on a site of its own, or on a page that it runs on Medium, Substack, or LinkedIn. YES when the dossier shows at least three dated posts from the last 12 months, the newest from the last six. NO when the dossier shows the dates of the posts and they are too few or too old for a YES, when the company says that it has no blog, or when the dossier says that a blog was looked for and none was found: for this key alone, none found is a NO. No fact when the posts show no dates, when a blog is there but its posts could not be read, or when the dossier says nothing about a blog. Short posts on social media are not articles, and neither are articles about the company on the site of another business. When a blog was found, source_url is the address of the blog, and notes say where it is (its own site, Medium, Substack, or LinkedIn) and the date of the newest post, for a YES and for a NO', 27);

-- The question is about the business, not one of its sites, so it is company-wide, as 220 and 224 to 228 are, and it no
-- longer says "on their site", because a page on Medium, Substack, or LinkedIn counts too. When research gives no fact,
-- a model judges the question from the dossier, and help goes to it with the question (ai.criteria_text,
-- ai.question_text), so it is held to the rule of the fact.
UPDATE rubric_criterion SET prompt = 'Do they publish articles regularly?', enrichment_key = 'regular_blog', company_wide = 1,
       help = 'A blog, a news section, or articles that the company publishes on a site of its own, or on a page that it runs on Medium, Substack, or LinkedIn. YES when the material shows at least three dated posts from the last 12 months, the newest from the last six. NO when it shows the dates of the posts and they are too few or too old for a YES, when the company says that it has no blog, or when the material says that a blog was looked for and none was found. Unknown when the posts show no dates, when a blog is there but its posts could not be read, or when the material says nothing about a blog. Short posts on social media are not articles. Say where the blog is.'
 WHERE id = '00000000-0000-4000-8000-000000000229';

-- The answer is taken from the fact, and the company's scores read the question company-wide, so the scores follow.
UPDATE setting SET value = CASE key WHEN 'rescore.requested' THEN strftime('%Y-%m-%dT%H:%M:%SZ', 'now') || ' blog98' ELSE '0' END,
       updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
 WHERE key IN ('rescore.requested', 'rescore.failures');
