-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: model_prices_in_dollars.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Issue #165, specs/072-add-ai-models/spec.md. A list price is in US dollars for one million tokens,
-- as prices are published: 2 is $2, and 0.042 is $0.042. NULL is not known, and 0 is free. The prices
-- are for a person to read when ranking models; no money is calculated from them.
-- Replaces the two columns of migration 0036, which no code that is live in production knows.

ALTER TABLE ai_model ADD COLUMN input_usd_per_mtok REAL CHECK (input_usd_per_mtok >= 0);
ALTER TABLE ai_model ADD COLUMN output_usd_per_mtok REAL CHECK (output_usd_per_mtok >= 0);

UPDATE ai_model SET input_usd_per_mtok = input_microusd_per_mtok / 1000000.0,
       output_usd_per_mtok = output_microusd_per_mtok / 1000000.0;

ALTER TABLE ai_model DROP COLUMN input_microusd_per_mtok;
ALTER TABLE ai_model DROP COLUMN output_microusd_per_mtok;
