-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: online_booking.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- #322, specs/133-online-booking/spec.md. Research looks for a way to book an appointment online, and code answers the
-- question from the fact (scoring.fact_answer): no model is asked it when the fact is there. Research may record NO for
-- this key (research_may_say_no stays 1): "call to schedule" is evidence that was found, not something that was not found.
INSERT INTO enrichment_key (key, label, value_type, description, sort_order) VALUES
  ('online_booking', 'Online booking', 'YES_NO',
   'Answers: Can customers book an appointment online? YES when the dossier shows that a customer picks a date and time and books it, on the company''s own pages or in a scheduling tool that they link to or embed (Calendly, Booksy, OpenTable, and the like); a table, a call, or a demo at a chosen time is an appointment too. Booking that only existing customers can reach, as behind a customer login, is not a YES and says nothing about others. A form that asks for an appointment, whose time the company sets later, is not a YES. NO when the dossier shows that the company tells customers to call, email, or send a request form for an appointment, or says that it takes none online, and shows no online booking. A phone number or a contact form that says nothing about appointments is no fact. Nothing found is no fact', 23);

-- The question is about the business, not one of its sites (Ed, 2026-12-21), so it is company-wide, as 220 and 224 are.
-- When research gives no fact, a model judges the question from the dossier, and help goes to it with the question
-- (ai.criteria_text, ai.question_text), so it is held to the rule of the fact, as migration 0092 does for the phone.
UPDATE rubric_criterion SET enrichment_key = 'online_booking', company_wide = 1,
       help = 'The customer is anyone, also a person who is not yet a customer. YES when such a customer picks a date and time and books it, on the company''s own pages or in a scheduling tool that they link to or embed. A form that only asks for an appointment is not a YES, and booking that only existing customers can reach is never a YES. NO when the company tells customers to call, email, or send a request form for an appointment, or says that it takes none online, and no online booking is shown. That none was found is not a NO. Otherwise unknown.'
 WHERE id = '00000000-0000-4000-8000-000000000225';

-- The answer is taken from the fact, and the company's scores read the question company-wide, so the scores follow.
UPDATE setting SET value = CASE key WHEN 'rescore.requested' THEN strftime('%Y-%m-%dT%H:%M:%SZ', 'now') || ' booking93' ELSE '0' END,
       updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
 WHERE key IN ('rescore.requested', 'rescore.failures');
