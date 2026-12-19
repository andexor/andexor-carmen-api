-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: upgrade_jev_1_16.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- specs/122-upgrade-jev-1-16/spec.md, Ed, 2026-12-19. Jev 1.16 (jev-1.16.0, released 2026-12-16) is the
-- newest numbered version and the first LTSafe model: supported until at least 2028-12-16 (24
-- months), with 12 months' notice before retirement. The row of Jev becomes the new version, as
-- migration 0017 pinned the old one; runs already stored keep the version that answered them.
-- The price is the list price, $0.042 for one million input tokens, times 1.1 for the U.S. endpoint
-- (specs/121-jev-us-endpoint/spec.md). TypeSafe's half price until 2026-12-31 is not stored, so costs
-- are overstated until then, never understated.
UPDATE ai_model
   SET model_id = 'jev-1.16.0',
       input_usd_per_mtok = ROUND(0.042 * 1.1, 6),
       output_usd_per_mtok = 0
 WHERE id = '00000000-0000-4000-8000-000000000006' AND model_id = 'jev-1.14.0';
