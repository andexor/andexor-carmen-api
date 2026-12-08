-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: run_service_scores.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Issue #256, specs/110-service-scores/spec.md (Ed, 2026-12-08). A scoring run keeps for each service
-- what the company keeps: its Fit and its recommendation beside its Need, and the run names its lead
-- service. This only adds. A run from before this migration has none of the three.

ALTER TABLE ai_run_service ADD COLUMN fit_score INTEGER CHECK (fit_score BETWEEN 0 AND 100);
ALTER TABLE ai_run_service ADD COLUMN recommendation TEXT;  -- SRT domain: RECOMMENDATION

ALTER TABLE ai_run ADD COLUMN lead_service_id TEXT REFERENCES service(id);
