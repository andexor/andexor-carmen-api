-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: audit5_marks.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Two marks (specs/077-audit5-classes/spec.md). Both are added columns, so the code that runs now
-- keeps working.

-- The import that wrote a contact. Undo of an import deletes a company only when every contact under
-- it carries the import's own mark.
ALTER TABLE contact ADD COLUMN import_batch_id TEXT REFERENCES import_batch(id);

-- When an agreement's completion made a proposals job due. The job empties it when it starts.
ALTER TABLE agreement ADD COLUMN proposals_due_at TEXT;
