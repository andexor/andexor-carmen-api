-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: stuck_run_setting.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- An AI run whose message was lost, or that was cut off, stayed QUEUED or RUNNING for good. The
-- scheduler of andexor-carmen-api now marks such a run FAILED once it is older than this many
-- minutes (specs/058-audit2-stuck-runs and specs/059-audit2-smaller there). The code keeps 60 as
-- the fallback for a missing setting. Issue #85.

INSERT INTO setting (key, value, description) VALUES
  ('ai.run.stuck_minutes', '60', 'After this many minutes a run that is still queued or running is marked failed by the scheduler. A run is never started again');
