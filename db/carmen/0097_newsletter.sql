-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: newsletter.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- #325, specs/137-newsletter/spec.md. Research looks for a newsletter, and code answers the question from the fact
-- (scoring.fact_answer): no model is asked it when the fact is there. Research may record only YES for this key
-- (research_may_say_no is 0, specs/131-research-yes-only/spec.md): companies rarely say that they send none, and that
-- none was found is no evidence. Code drops a research run's NO (ai.clean_facts) and a scoring model's
-- (runs.without_person_only).
INSERT INTO enrichment_key (key, label, value_type, description, sort_order, research_may_say_no) VALUES
  ('newsletter', 'Newsletter', 'YES_NO',
   'Answers: Do they send a newsletter? YES when the dossier shows one of these: a sign-up where anyone can ask to get the company''s newsletter, news, offers, or updates by email, whatever it is called and also when nothing shows that one was sent; an archive of issues with one from the last 12 months; or a statement by the company that it sends a newsletter. A newsletter that only existing customers can get is not a YES. A sign-up for an account, a waiting list, or text messages alone is not one, and neither is a blog, a contact form, a link to follow it on social media, or a newsletter of another business. Research never records NO for this key: that none was found is no fact, and only a person records a NO', 26, 0);

-- The question is about the business, not one of its sites, so it is company-wide, as 220 and 224 to 227 are.
-- When research gives no fact, a model judges the question from the dossier, and help goes to it with the question
-- (ai.criteria_text, ai.question_text), so it is held to the rule of the fact, as migration 0094 does for checkout.
UPDATE rubric_criterion SET enrichment_key = 'newsletter', company_wide = 1,
       help = 'YES when the material shows a sign-up where anyone can ask to get the company''s newsletter, news, offers, or updates by email, whatever it is called; an archive of issues with one from the last 12 months; or a statement by the company that it sends a newsletter. A newsletter that only existing customers can get is not a YES, and neither is a sign-up for an account or for text messages alone, a blog, or a contact form. Never NO: that no newsletter was found, seen, or mentioned does not show that there is none, and only a person records a NO. Otherwise unknown.'
 WHERE id = '00000000-0000-4000-8000-000000000228';

-- The answer is taken from the fact, and the company's scores read the question company-wide, so the scores follow.
UPDATE setting SET value = CASE key WHEN 'rescore.requested' THEN strftime('%Y-%m-%dT%H:%M:%SZ', 'now') || ' newsletter97' ELSE '0' END,
       updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
 WHERE key IN ('rescore.requested', 'rescore.failures');
