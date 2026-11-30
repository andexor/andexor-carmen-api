-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: import_claim_and_lead_ref.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Issue #163, specs/071-audit-quality-fixes/spec.md. Both changes only add, so the code that is
-- running while production is migrated keeps working.

-- An import is claimed by the delivery that carries it out, and marked when its result is stored.
-- The scheduler ends an import that has no finished_at after import.stuck_minutes. An import from
-- before has neither: the scheduler gives it finished_at when its result object exists.
ALTER TABLE import_batch ADD COLUMN started_at TEXT;   -- when a delivery claimed it, or the scheduler began to end it
ALTER TABLE import_batch ADD COLUMN finished_at TEXT;  -- when its result was stored; NULL: not known to be finished

INSERT INTO setting (key, value, description) VALUES
  ('import.stuck_minutes', '60', 'Minutes after which an import that has not finished is stopped; at least 20');

-- A lead with no website is matched on its source and source_ref. The index holds that two calls at
-- the same moment make one company. A company with a domain is held by company_domain_active_uq.
CREATE UNIQUE INDEX company_source_source_ref_nodomain_uq ON company(source, source_ref)
  WHERE source_ref IS NOT NULL AND domain IS NULL AND archived_at IS NULL;
