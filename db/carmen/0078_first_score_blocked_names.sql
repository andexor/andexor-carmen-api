-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: first_score_blocked_names.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.



-- specs/124-first-score-on-website/spec.md (issue #334). A company is researched and scored by Carmen itself as soon
-- as it has a website or a domain that is not a blocked name. The blocked names were constants of the code; they
-- are a setting now, so Ed can add one without a deploy. The code keeps the same list as its fallback.
INSERT INTO setting (key, value, description) VALUES
  ('first_score.blocked_names', 'example,invalid,test,localhost,local,example.com,example.net,example.org',
   'Names that belong to nobody, separated by commas. A company whose domain is one of them, or ends with a dot and one of them, is never researched and scored by Carmen itself. An address in numbers is never started either');
UPDATE setting SET description = 'ON: a company with no score is researched and scored by Carmen itself, once, as soon as it has a website or a domain that is not a blocked name. OFF: nothing is started, and the companies wait until this is ON again'
  WHERE key = 'first_score.auto';
