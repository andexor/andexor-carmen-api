-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: own_domain_email.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- #324, specs/136-own-domain-email/spec.md. Research looks for the email addresses that a company shows in public, and
-- code answers the question from the fact (scoring.fact_answer): no model is asked it when the fact is there. Research
-- may record NO for this key (research_may_say_no stays 1): a published gmail.com address is evidence that was found,
-- not something that was not found.
INSERT INTO enrichment_key (key, label, value_type, description, sort_order) VALUES
  ('own_domain_email', 'Email at their own domain', 'YES_NO',
   'Answers: Do they use email at their own domain? YES when the dossier shows at least one public email address of the company at a domain that the company runs (info@acme.com for acme.com), also when that domain is not the one of the website in the record, and also when an address at a free service is shown too. NO when the dossier shows one or more public email addresses of the company, all of them at a free email service or an internet provider (gmail.com, outlook.com, yahoo.com, comcast.net, and the like), and none at a domain of its own. An address counts only when the company publishes it, or a listing or a profile shows it as the company''s: an address or a pattern that a contact-data site guesses is no fact. An address of another business (a web designer, a franchisor, a parent company, a booking service) is no fact, and neither is a contact form or a website with no address shown. Nothing found is no fact', 25);

-- The question is about the business, not one of its sites, so it is company-wide, as 220, 224, 225, and 226 are.
-- When research gives no fact, a model judges the question from the dossier, and help goes to it with the question
-- (ai.criteria_text, ai.question_text), so it is held to the rule of the fact, as migrations 0092, 0093, and 0095 do.
UPDATE rubric_criterion SET enrichment_key = 'own_domain_email', company_wide = 1,
       help = 'YES when at least one public email address of the company is at a domain that the company runs (info@acme.com for acme.com), also when an address at a free service is shown too. NO when the company''s public email addresses are all at a free email service or an internet provider (gmail.com, outlook.com, yahoo.com, comcast.net, and the like). An address that a contact-data site guesses does not count, and neither does an address of another business. Having a website or a contact form is not a YES. That none was found is not a NO. Otherwise unknown.'
 WHERE id = '00000000-0000-4000-8000-000000000227';

-- The answer is taken from the fact, and the company's scores read the question company-wide, so the scores follow.
UPDATE setting SET value = CASE key WHEN 'rescore.requested' THEN strftime('%Y-%m-%dT%H:%M:%SZ', 'now') || ' email96' ELSE '0' END,
       updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
 WHERE key IN ('rescore.requested', 'rescore.failures');
