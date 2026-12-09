-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: new_question_weights.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- #286, specs/119-seed-offerings/spec.md. Ed, 2026-12-09: the 13 questions that 0070 added all weigh 5, on the scale
-- of 1 to 10, until he has reviewed them.
UPDATE rubric_criterion SET weight = 5 WHERE id IN (
  '00000000-0000-4000-8000-000000000219',
  '00000000-0000-4000-8000-000000000220',
  '00000000-0000-4000-8000-000000000221',
  '00000000-0000-4000-8000-000000000222',
  '00000000-0000-4000-8000-000000000223',
  '00000000-0000-4000-8000-000000000224',
  '00000000-0000-4000-8000-000000000225',
  '00000000-0000-4000-8000-000000000226',
  '00000000-0000-4000-8000-000000000227',
  '00000000-0000-4000-8000-000000000228',
  '00000000-0000-4000-8000-000000000229',
  '00000000-0000-4000-8000-000000000230',
  '00000000-0000-4000-8000-000000000231');

-- Every score follows from the weights, so every company is scored again (what rescore_mark writes).
UPDATE setting SET value = CASE key WHEN 'rescore.requested' THEN strftime('%Y-%m-%dT%H:%M:%SZ', 'now') || ' weights71' ELSE '0' END,
       updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
 WHERE key IN ('rescore.requested', 'rescore.failures');
