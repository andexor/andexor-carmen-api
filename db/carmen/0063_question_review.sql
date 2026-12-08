-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: question_review.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Issue #282, specs/113-question-review/spec.md: the review of the seeded questions, as
-- specs/101-service-scores/spec.md proposed it and Ed decided it (2026-12-08). A question is about
-- services, never about "the company" when it is only true of one kind. Data alone: no table changes.
-- A question that is replaced is retired, not rewritten, so the answers it has stay true to its wording.

-- Where a business is and how it likes to meet are a field and a filter, and what a business says about
-- itself is text, not a fact. These are still asked and stored, and are in no score.
UPDATE rubric_criterion SET scored = 0 WHERE id IN (
  '00000000-0000-4000-8000-000000000101',   -- Is the business in metro Atlanta?
  '00000000-0000-4000-8000-000000000106',   -- Is the business willing to work online?
  '00000000-0000-4000-8000-000000000207',   -- How active is their marketing today? Being active is no measure of need.
  '00000000-0000-4000-8000-000000000209',   -- Do they describe their work as automated?
  '00000000-0000-4000-8000-000000000215');  -- Do they describe their work as reliable?

-- One budget does not pay for every service: no marketing budget says nothing about Technical SEO.
-- So the budget question becomes three, by the budget that pays, and so does "who handles it today".
UPDATE rubric_criterion SET active = 0 WHERE id IN (
  '00000000-0000-4000-8000-000000000104',   -- How well does their likely budget match my pricing?
  '00000000-0000-4000-8000-000000000105');  -- Who handles their web and marketing today?

-- The fact that answered the retired question is retired with it, and each new question has its own.
UPDATE enrichment_key SET active = 0 WHERE key = 'current_provider';
INSERT INTO enrichment_key (key, label, value_type, description, sort_order) VALUES
  ('website_provider', 'Website provider', 'CODE', 'Who handles their website today: NOBODY, OWNER, FREELANCER, AGENCY, or IN_HOUSE', 4),
  ('marketing_provider', 'Marketing provider', 'CODE', 'Who handles their marketing today: NOBODY, OWNER, FREELANCER, AGENCY, or IN_HOUSE', 4);

INSERT INTO rubric_criterion (id, section, prompt, answer_type, weight, config_json, enrichment_key, sort_order) VALUES
  ('00000000-0000-4000-8000-000000000107', 'FIT', 'How well does their likely marketing budget match my pricing?', 'RATING', 3, NULL, NULL, 5),
  ('00000000-0000-4000-8000-000000000108', 'FIT', 'How well does their likely technology budget match my pricing?', 'RATING', 3, NULL, NULL, 6),
  ('00000000-0000-4000-8000-000000000109', 'FIT', 'How well does their likely operations budget match my pricing?', 'RATING', 3, NULL, NULL, 7),
  ('00000000-0000-4000-8000-000000000110', 'FIT', 'Who handles their website today?', 'CHOICE', 2,
     '{"choices":[{"code":"NOBODY","label":"Nobody","points":1.0},{"code":"OWNER","label":"The owner, part time","points":0.9},{"code":"FREELANCER","label":"A freelancer","points":0.6},{"code":"AGENCY","label":"Another agency","points":0.3},{"code":"IN_HOUSE","label":"An in-house team","points":0.2}]}',
     'website_provider', 8),
  ('00000000-0000-4000-8000-000000000111', 'FIT', 'Who handles their marketing today?', 'CHOICE', 2,
     '{"choices":[{"code":"NOBODY","label":"Nobody","points":1.0},{"code":"OWNER","label":"The owner, part time","points":0.9},{"code":"FREELANCER","label":"A freelancer","points":0.6},{"code":"AGENCY","label":"Another agency","points":0.3},{"code":"IN_HOUSE","label":"An in-house team","points":0.2}]}',
     'marketing_provider', 9),
  -- In place of the question about how active the marketing is: what it brings in, worded so that yes is good.
  ('00000000-0000-4000-8000-000000000217', 'NEED', 'Does their marketing bring in customers they can count?', 'YES_NO', 3, NULL, NULL, 2),
  ('00000000-0000-4000-8000-000000000218', 'NEED', 'Do they know where their new customers come from?', 'YES_NO', 3, NULL, NULL, 3);

INSERT INTO rubric_criterion_service (criterion_id, service_id) VALUES
  ('00000000-0000-4000-8000-000000000107', 'growth-marketing'),
  ('00000000-0000-4000-8000-000000000107', 'lead-generation'),
  ('00000000-0000-4000-8000-000000000108', 'web-development'),
  ('00000000-0000-4000-8000-000000000108', 'web-hosting'),
  ('00000000-0000-4000-8000-000000000108', 'technical-seo'),
  ('00000000-0000-4000-8000-000000000108', 'agentic-systems'),
  ('00000000-0000-4000-8000-000000000109', 'cost-reduction'),
  ('00000000-0000-4000-8000-000000000109', 'process-re-engineering'),
  ('00000000-0000-4000-8000-000000000110', 'web-development'),
  ('00000000-0000-4000-8000-000000000110', 'web-hosting'),
  ('00000000-0000-4000-8000-000000000110', 'technical-seo'),
  ('00000000-0000-4000-8000-000000000111', 'growth-marketing'),
  ('00000000-0000-4000-8000-000000000111', 'lead-generation'),
  ('00000000-0000-4000-8000-000000000217', 'growth-marketing'),
  ('00000000-0000-4000-8000-000000000218', 'growth-marketing'),
  -- A question that is true of more than one service counts for each of them.
  ('00000000-0000-4000-8000-000000000201', 'web-hosting'),      -- Does the site pass Core Web Vitals on mobile?
  ('00000000-0000-4000-8000-000000000201', 'web-development'),
  ('00000000-0000-4000-8000-000000000202', 'growth-marketing'), -- How visible are they for their main search terms?
  ('00000000-0000-4000-8000-000000000202', 'lead-generation'),
  ('00000000-0000-4000-8000-000000000204', 'technical-seo'),    -- Is the site easy to use on a phone?
  ('00000000-0000-4000-8000-000000000205', 'web-development'),  -- Is the site fast?
  ('00000000-0000-4000-8000-000000000205', 'technical-seo');

-- Every score follows from the questions, so every company is scored again. This is what rescore_mark
-- writes: the request, and a failure count of 0. The scheduler puts the job on the queue.
UPDATE setting SET value = CASE key WHEN 'rescore.requested' THEN strftime('%Y-%m-%dT%H:%M:%SZ', 'now') || ' review63' ELSE '0' END,
       updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
 WHERE key IN ('rescore.requested', 'rescore.failures');
