-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: phone_question_help.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- #321, specs/132-phone-answered/spec.md, FR-010. When research gives no fact, a model judges the question from the dossier,
-- and it saw only the question. In a real run it answered YES for Cloudflare's hotline "only for enterprise customers".
-- help goes to the model with the question (ai.criteria_text, ai.question_text), so it is held to the rule of the fact.
UPDATE rubric_criterion SET help = 'The caller is anyone, also a person who is not yet a customer. YES when such a caller is answered 24 hours a day or after hours by staff, an answering service, a call center, or an AI assistant, also on a line for emergencies only that anyone may call. A line for existing, paying, or enterprise customers only is never a YES, and voicemail is not an answer. NO when phone hours, opening hours, or a voicemail notice show that such a caller is answered only at limited hours. Otherwise unknown.'
 WHERE id = '00000000-0000-4000-8000-000000000224';
