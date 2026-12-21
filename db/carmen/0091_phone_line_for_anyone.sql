-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: phone_line_for_anyone.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- #321, specs/132-phone-answered/spec.md, decision 7 (Ed, 2026-12-21). The caller is anyone, not an enterprise customer: a
-- line for existing or paying customers only is not a YES. In a real run Cloudflare got one for its Enterprise hotline.
UPDATE enrichment_key SET description = 'Answers: Is their phone answered at any hour? YES when the dossier shows that anyone who calls, also a person who is not yet a customer, is answered 24 hours a day, 7 days a week, or after hours: by staff, an answering service, a call center, or an AI assistant, also when the line is for emergencies only. A line for existing, paying, or enterprise customers only is not a YES and says nothing about other callers. Voicemail is not an answer. NO when the dossier gives limited phone hours, says that callers leave a voicemail after hours, or gives limited opening hours, and nothing shows that anyone who calls is answered outside them. Being open 24 hours says nothing about the phone. No hours and no statement found is no fact'
 WHERE key = 'phone_answered_any_hour';
