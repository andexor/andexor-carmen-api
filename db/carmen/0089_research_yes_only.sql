-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: research_yes_only.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.



-- Ed, 2026-12-21: research may not record NO for some facts. Pages that were read, or searches that were made, never
-- show that something is absent, and a source that says so outright is extremely rare. For such a key, code drops a
-- NO that a research run proposes (ai.clean_facts); a NO comes only from a person. Nothing found is no fact.
ALTER TABLE enrichment_key ADD COLUMN research_may_say_no INTEGER NOT NULL DEFAULT 1 CHECK (research_may_say_no IN (0, 1));

-- online_checkout is the first such key (gpt-oss-120b gave a NO for www.cloudflare.com, whose checkout is on another site).
UPDATE enrichment_key SET research_may_say_no = 0,
       description = 'Answers: Can customers buy or pay online? YES when the dossier shows a cart, a buy button, or a payment page that works on the researched site''s own pages. A shop on another site, even one the company runs, is not it: that site is a company_site fact. Research records only YES; a NO comes only from a person. Nothing found is no fact'
 WHERE key = 'online_checkout';
