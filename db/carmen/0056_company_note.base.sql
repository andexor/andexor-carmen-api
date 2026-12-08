-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: company_note.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Issue #240, specs/105-company-notes/spec.md. A company has any number of notes, apart from its
-- timeline, and a note can be edited. The timeline kind NOTE is retired.

-- ---------------------------------------------------------------------------
-- company_note: what a person wants to remember about a company. No note is
-- deleted by a person; the notes go with the company.
-- ---------------------------------------------------------------------------
CREATE TABLE company_note (
    id          TEXT PRIMARY KEY CHECK (id = lower(id)),
    company_id  TEXT NOT NULL REFERENCES company(id) ON DELETE CASCADE,
    body        TEXT NOT NULL CHECK (length(body) BETWEEN 1 AND 4000),
    -- Counts the edits, from 1. An edit names the version it read and is refused when the note has moved on.
    version     INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_by  TEXT REFERENCES app_user(id),
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX company_note_company_id_created_at_idx ON company_note(company_id, created_at);

-- A note is no timeline entry any more, so the timeline kind NOTE is retired (Ed, 2026-12-07: the
-- databases are new and Carmen is not live, so nothing has to keep it). A retired code is refused for
-- a new entry by the SRT trigger and by the API, and stays readable on an entry that holds it. The
-- column's default is still NOTE, which SQLite cannot change without rebuilding the table: an entry
-- with no kind is therefore refused, and the API asks for the kind.
UPDATE srt SET active = 0 WHERE domain = 'ACTIVITY_KIND' AND code = 'NOTE';
