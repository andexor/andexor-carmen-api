-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: jev_us_endpoint.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- specs/121-jev-us-endpoint/spec.md. Jev is called at the U.S. endpoint, api.us.typesafe.ai, which
-- charges 1.1 times the list price: $0.042 becomes $0.0462 for one million input tokens. Output is free.
UPDATE ai_model SET input_usd_per_mtok = 0.0462, output_usd_per_mtok = 0
 WHERE provider = 'TYPESAFE' AND model_id = 'jev-1.14.0';
