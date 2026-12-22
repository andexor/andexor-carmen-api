-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: research_may_say_no_removed.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- specs/140-published-evidence/spec.md, FR-011. Every NO needs published evidence, for every fact key, so no key has a rule of
-- its own about who may say NO, and one reason tells why a NO was not used.
-- Unused since #414: enrichment_key.research_may_say_no (evidence.shows_no decides, for every key).
-- Unused since #414: the code PERSON_ONLY of UNKNOWN_REASON (NO_EVIDENCE took its place).
ALTER TABLE enrichment_key DROP COLUMN research_may_say_no;

-- The note of each of these rows stays: it says what the rule was when the run was made.
UPDATE ai_run_unknown SET reason = 'NO_EVIDENCE' WHERE reason = 'PERSON_ONLY';
DELETE FROM srt WHERE domain = 'UNKNOWN_REASON' AND code = 'PERSON_ONLY';
UPDATE srt SET sort_order = 3 WHERE domain = 'UNKNOWN_REASON' AND code = 'NO_EVIDENCE';
