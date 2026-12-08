-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: termination_date_triggers.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Only a terminated agreement holds a termination date (specs/115-audit7/spec.md, FR-016). Dates stored
-- before the code held the rule are cleared first.
UPDATE agreement SET terminated_at = NULL WHERE status <> 'TERMINATED' AND terminated_at IS NOT NULL;

CREATE TRIGGER agreement_terminated_at_ins BEFORE INSERT ON agreement
WHEN NEW.terminated_at IS NOT NULL AND NEW.status IS NOT 'TERMINATED'
BEGIN SELECT RAISE(ABORT, 'termination date on an agreement that is not terminated'); END;

CREATE TRIGGER agreement_terminated_at_upd BEFORE UPDATE OF status, terminated_at ON agreement
WHEN NEW.terminated_at IS NOT NULL AND NEW.status IS NOT 'TERMINATED'
BEGIN SELECT RAISE(ABORT, 'termination date on an agreement that is not terminated'); END;
