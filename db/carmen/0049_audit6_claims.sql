-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: audit6_claims.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Work from the queue is claimed in one statement, and is named by what it is, not by when it
-- happened (specs/078-audit6-patterns/spec.md). A new table and two added columns, so the code
-- that runs now keeps working.

-- One piece of queued work. holder names the start it belongs to, claimed_at is this holder's own
-- moment, done_at is empty while it is worked on, and asked says that a person asked for the same
-- work meanwhile.
CREATE TABLE job_claim (
    key        TEXT PRIMARY KEY,
    holder     TEXT NOT NULL,
    claimed_at TEXT NOT NULL,
    done_at    TEXT,
    asked      INTEGER NOT NULL DEFAULT 0 CHECK (asked IN (0, 1))
);

-- The start of the proposals job that an email belongs to, and that a run was made for.
ALTER TABLE notification ADD COLUMN start_at TEXT;
ALTER TABLE ai_run ADD COLUMN proposals_start TEXT;

-- An agreement is never its own ancestor: such agreements could not be deleted.
CREATE TRIGGER agreement_parent_cycle
BEFORE UPDATE OF parent_agreement_id ON agreement
WHEN NEW.parent_agreement_id IS NOT NULL
 AND EXISTS (
     WITH RECURSIVE above (id) AS (
         SELECT NEW.parent_agreement_id
         UNION
         SELECT a.parent_agreement_id FROM agreement a JOIN above ON a.id = above.id WHERE a.parent_agreement_id IS NOT NULL
     )
     SELECT 1 FROM above WHERE id = NEW.id
 )
BEGIN
    SELECT RAISE(ABORT, 'CHECK constraint failed: agreement parents form a circle');
END;
