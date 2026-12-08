-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: service_scores.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Issue #256, specs/110-service-scores/spec.md. Every service gets a Fit and a recommendation of its
-- own, and a company names its lead service: the service whose scores are the company's. This only
-- adds, so the code that is running keeps working. Nothing is filled in: the scores follow with the
-- next rescoring, which is arithmetic alone.

ALTER TABLE company_service ADD COLUMN fit_score INTEGER CHECK (fit_score BETWEEN 0 AND 100);
ALTER TABLE company_service ADD COLUMN recommendation TEXT;  -- SRT domain: RECOMMENDATION

-- Written with the scores, under score_token, by the API alone. NULL: no offered service is scored.
ALTER TABLE company ADD COLUMN lead_service_id TEXT REFERENCES service(id);
