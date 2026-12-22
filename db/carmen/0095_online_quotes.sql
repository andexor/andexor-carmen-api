-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: online_quotes.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- #323, specs/135-online-quotes/spec.md. Research looks for a price or a quote that a customer gets online, and code
-- answers the question from the fact (scoring.fact_answer): no model is asked it when the fact is there. Research may
-- record NO for this key (research_may_say_no stays 1): "call for a free estimate" is evidence that was found, not
-- something that was not found.
INSERT INTO enrichment_key (key, label, value_type, description, sort_order) VALUES
  ('online_quotes', 'Online prices or quotes', 'YES_NO',
   'Answers: Can customers get a price or a quote online without waiting? YES when the dossier shows that the company publishes a price for something it sells, on its own pages or in a shop or a tool that they link to or embed: a price list, a price on a product or a service, a menu with prices, a plan with its price, a starting price ("from $99"), a price range, or a typical cost; one is enough, also when other things it sells are quoted by staff. YES also for a calculator or a form that gives a price at once. A form whose price or estimate staff send later is not a YES, and neither is a discount, a coupon, or a "free estimate" with no price. Prices that only existing customers can see, as behind a customer login, are not a YES and say nothing about others. NO when the dossier shows that the company tells customers to call, email, visit, or send a form for a price, a quote, or an estimate, or says that it gives none online, and shows no published price and no tool that gives one. A phone number or a contact form that says nothing about prices is no fact. Nothing found is no fact', 24);

-- The question is about the business, not one of its sites, so it is company-wide, as 220, 224, and 225 are.
-- When research gives no fact, a model judges the question from the dossier, and help goes to it with the question
-- (ai.criteria_text, ai.question_text), so it is held to the rule of the fact, as migrations 0092 and 0093 do.
UPDATE rubric_criterion SET enrichment_key = 'online_quotes', company_wide = 1,
       help = 'The customer is anyone, also a person who is not yet a customer. YES when the company publishes any price for something it sells, on its own pages or in a shop or a tool that they link to or embed: a price list, a starting price ("from $99"), a price range, or a typical cost; or when a calculator or a form there gives a price at once. A form whose price staff send later is not a YES, and neither is a discount or a "free estimate" with no price. Prices that only existing customers can see are never a YES. NO when the company tells customers to call, email, visit, or send a form for a price, a quote, or an estimate, or says that it gives none online, and no published price is shown. That none was found is not a NO. Otherwise unknown.'
 WHERE id = '00000000-0000-4000-8000-000000000226';

-- The answer is taken from the fact, and the company's scores read the question company-wide, so the scores follow.
UPDATE setting SET value = CASE key WHEN 'rescore.requested' THEN strftime('%Y-%m-%dT%H:%M:%SZ', 'now') || ' quotes95' ELSE '0' END,
       updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
 WHERE key IN ('rescore.requested', 'rescore.failures');
