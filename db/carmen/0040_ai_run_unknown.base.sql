-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: ai_run_unknown.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Issue #165, specs/072-add-ai-models/spec.md. A question that a scoring run left unknown for a
-- reason a person should see: Jev said NO on weak evidence. It is no answer: it has no value and no
-- points, it counts in no score, and applying the run does not read it. This only adds.

CREATE TABLE ai_run_unknown (
    ai_run_id    TEXT NOT NULL REFERENCES ai_run(id) ON DELETE CASCADE,
    criterion_id TEXT NOT NULL REFERENCES rubric_criterion(id),
    note         TEXT NOT NULL,
    PRIMARY KEY (ai_run_id, criterion_id)
);
