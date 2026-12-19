-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: jev_us_price_formula.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- specs/121-jev-us-endpoint/spec.md. Jev's U.S. price is written as what it is, the list price times
-- the U.S. endpoint's multiplier, not as a typed result (Ed, 2026-12-19). Migration 0074 stored the
-- same price as a number and has reached the preview, so it is kept and this one replaces its value.
-- ROUND keeps the price a plain decimal: 0.042 * 1.1 is 0.046200000000000005 in floating point.
UPDATE ai_model SET input_usd_per_mtok = ROUND(0.042 * 1.1, 6), output_usd_per_mtok = 0
 WHERE provider = 'TYPESAFE' AND model_id = 'jev-1.14.0';
