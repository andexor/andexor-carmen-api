-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: agreement_pipeline_test.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- An agreement that the pipeline's smoke test created. Its proposals job uses the stub model, and its
-- proposals email and renewal alert are stubbed, also when the hourly trigger acts on it long after
-- the pipeline has ended (specs/074-prev-like-prod/spec.md).
ALTER TABLE agreement ADD COLUMN pipeline_test INTEGER NOT NULL DEFAULT 0 CHECK (pipeline_test IN (0, 1));

-- The agreements that earlier pipeline runs left in the preview, by the only titles the smoke test
-- has used. Production has none: the smoke test never runs there.
UPDATE agreement SET pipeline_test = 1
WHERE title = 'Smoke MSA' OR title GLOB 'Renewing sched[0-9]*' OR title GLOB 'Ended sched[0-9]*' OR title GLOB 'Project sched[0-9]*';
