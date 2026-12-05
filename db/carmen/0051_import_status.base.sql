-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: import_status.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Issue #205, specs/091-list-imports/spec.md. The state of an import is stored on its row, so that a
-- list shows it. It was only in the result object in the bucket. This only adds.

INSERT INTO srt (domain, code, label, description, sort_order) VALUES
  ('IMPORT_STATUS', 'RUNNING', 'In progress', 'The import is waiting or running', 1),
  ('IMPORT_STATUS', 'DONE', 'Done', 'Every row of the file was dealt with', 2),
  ('IMPORT_STATUS', 'FAILED', 'Failed', 'The import did not finish', 3);

ALTER TABLE import_batch ADD COLUMN status TEXT NOT NULL DEFAULT 'RUNNING';  -- SRT domain: IMPORT_STATUS

-- A finished import from before this column: it is done when every row was counted.
UPDATE import_batch SET status = CASE WHEN created_count + duplicate_count + error_count = row_count THEN 'DONE' ELSE 'FAILED' END WHERE finished_at IS NOT NULL;

-- A finished import is never left in progress, also one that the code from before this column finishes.
CREATE TRIGGER import_batch_status_finished AFTER UPDATE OF finished_at ON import_batch
WHEN NEW.finished_at IS NOT NULL AND NEW.status = 'RUNNING'
BEGIN
    UPDATE import_batch SET status = CASE WHEN created_count + duplicate_count + error_count = row_count THEN 'DONE' ELSE 'FAILED' END WHERE id = NEW.id;
END;
