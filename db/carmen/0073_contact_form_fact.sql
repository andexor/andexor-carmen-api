-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: contact_form_fact.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- #317, specs/120-research-form/spec.md. Research looks for a form on the company's own site, and code answers
-- the question from the fact (scoring.fact_answer): no model is asked it when the fact is there.
INSERT INTO enrichment_key (key, label, value_type, description, sort_order) VALUES
  ('contact_form_on_site', 'Form on its own site', 'YES_NO',
   'Answers: Can customers send a request or sign up through a form on their own site? YES when the dossier shows a contact, quote, sign-up, or booking form that a customer fills in on the company''s own pages. A link to another site''s form is not it. NO only when the dossier says the pages have none. Nothing found is no fact', 20);
UPDATE rubric_criterion SET enrichment_key = 'contact_form_on_site' WHERE id = '00000000-0000-4000-8000-000000000219';

-- The answer is taken from the fact, so the scores follow from it, for the companies that have the fact.
UPDATE setting SET value = CASE key WHEN 'rescore.requested' THEN strftime('%Y-%m-%dT%H:%M:%SZ', 'now') || ' form73' ELSE '0' END,
       updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
 WHERE key IN ('rescore.requested', 'rescore.failures');
