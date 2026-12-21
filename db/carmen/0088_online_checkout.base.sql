-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: online_checkout.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- #318, specs/128-online-checkout/spec.md. Research looks for a way to buy or pay online on the researched property's own
-- pages, and code answers the question from the fact (scoring.fact_answer): no model is asked it when the fact is there.
-- A shop on another site of the company is another property, found by research (company_site), with a fact of its own.
INSERT INTO enrichment_key (key, label, value_type, description, sort_order) VALUES
  ('online_checkout', 'Buy or pay online', 'YES_NO',
   'Answers: Can customers buy or pay online? YES when the dossier shows a cart, a buy button, or a payment page that works on the researched site''s own pages. A shop on another site, even one the company runs, is not it: that site is a company_site fact. NO only when the dossier says outright that customers cannot buy or pay online there. Nothing found is no fact', 21);

-- A question about the business as a whole, not about one of its sites (Ed, 2026-12-21): the company's answer is the
-- best answer of its properties that count, and names the property it is from (scoring.company_answers).
ALTER TABLE rubric_criterion ADD COLUMN company_wide INTEGER NOT NULL DEFAULT 0 CHECK (company_wide IN (0, 1));

-- The question is about the business, so it names no website (Ed, 2026-12-21).
UPDATE rubric_criterion SET prompt = 'Can customers buy or pay online?', enrichment_key = 'online_checkout', company_wide = 1
 WHERE id = '00000000-0000-4000-8000-000000000220';

-- The answer is taken from the fact, and the company's scores read the question company-wide, so the scores follow.
UPDATE setting SET value = CASE key WHEN 'rescore.requested' THEN strftime('%Y-%m-%dT%H:%M:%SZ', 'now') || ' checkout88' ELSE '0' END,
       updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
 WHERE key IN ('rescore.requested', 'rescore.failures');
