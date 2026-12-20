-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: property_keys.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- specs/126-properties/spec.md, "How Part 2c reads what was not asked": answers, cleared questions, and cleared facts
-- are a property's. Their primary keys were the company's (company_id with criterion_id or key), so two properties of
-- one company could not both answer one question or both clear one fact. Each table is made again without that key;
-- the unique indexes by property, made by migration 0079, hold one row for a property and a question or a key. The code
-- of Part 2c (#352) writes and reads them by property alone (ON CONFLICT (property_id, ...)), and nothing points at
-- these tables. company_id stays until Part 3, which also makes property_id required.
-- Unused since #352: the primary key (company_id, criterion_id) of rubric_answer and rubric_cleared
-- Unused since #352: the primary key (company_id, key) of fact_cleared

CREATE TEMP TABLE rubric_answer_aside AS SELECT * FROM rubric_answer;
CREATE TEMP TABLE rubric_cleared_aside AS SELECT * FROM rubric_cleared;
CREATE TEMP TABLE fact_cleared_aside AS SELECT * FROM fact_cleared;

DROP TABLE rubric_answer;
DROP TABLE rubric_cleared;
DROP TABLE fact_cleared;

CREATE TABLE rubric_answer (
    company_id   TEXT NOT NULL REFERENCES company(id) ON DELETE CASCADE,
    property_id  TEXT REFERENCES property(id) ON DELETE CASCADE,
    criterion_id TEXT NOT NULL REFERENCES rubric_criterion(id),
    value        TEXT NOT NULL,               -- YES / NO, 0-5, a number, or a choice code
    points       REAL NOT NULL CHECK (points BETWEEN 0 AND 1),
    source       TEXT NOT NULL DEFAULT 'MANUAL',  -- SRT domain: ANSWER_SOURCE
    ai_run_id    TEXT REFERENCES ai_run(id) ON DELETE SET NULL,
    answered_by  TEXT REFERENCES app_user(id),
    answered_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE TABLE rubric_cleared (
    company_id   TEXT NOT NULL REFERENCES company(id) ON DELETE CASCADE,
    property_id  TEXT REFERENCES property(id) ON DELETE CASCADE,
    criterion_id TEXT NOT NULL REFERENCES rubric_criterion(id),
    cleared_by   TEXT REFERENCES app_user(id),
    cleared_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE TABLE fact_cleared (
    company_id  TEXT NOT NULL REFERENCES company(id) ON DELETE CASCADE,
    property_id TEXT REFERENCES property(id) ON DELETE CASCADE,
    key         TEXT NOT NULL CHECK (key = lower(key)),
    cleared_by  TEXT REFERENCES app_user(id),
    cleared_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

INSERT INTO rubric_answer (company_id, property_id, criterion_id, value, points, source, ai_run_id, answered_by, answered_at)
SELECT company_id, property_id, criterion_id, value, points, source, ai_run_id, answered_by, answered_at FROM rubric_answer_aside;
INSERT INTO rubric_cleared (company_id, property_id, criterion_id, cleared_by, cleared_at)
SELECT company_id, property_id, criterion_id, cleared_by, cleared_at FROM rubric_cleared_aside;
INSERT INTO fact_cleared (company_id, property_id, key, cleared_by, cleared_at)
SELECT company_id, property_id, key, cleared_by, cleared_at FROM fact_cleared_aside;

DROP TABLE rubric_answer_aside;
DROP TABLE rubric_cleared_aside;
DROP TABLE fact_cleared_aside;

CREATE INDEX rubric_answer_ai_run_id_idx ON rubric_answer(ai_run_id);
CREATE INDEX rubric_answer_company_id_idx ON rubric_answer(company_id);
CREATE UNIQUE INDEX rubric_answer_property_id_criterion_id_uq ON rubric_answer(property_id, criterion_id);
CREATE INDEX rubric_cleared_company_id_idx ON rubric_cleared(company_id);
CREATE UNIQUE INDEX rubric_cleared_property_id_criterion_id_uq ON rubric_cleared(property_id, criterion_id);
CREATE INDEX fact_cleared_company_id_idx ON fact_cleared(company_id);
CREATE UNIQUE INDEX fact_cleared_property_id_key_uq ON fact_cleared(property_id, key);

-- A property of the row is one of its company's (migration 0079), until Part 3 drops company_id.
CREATE TRIGGER rubric_answer_property_company_ins BEFORE INSERT ON rubric_answer
WHEN NEW.property_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM property p WHERE p.id = NEW.property_id AND p.company_id = NEW.company_id)
BEGIN
    SELECT RAISE(ABORT, 'rubric_answer.property_id names a property of another company');
END;

CREATE TRIGGER rubric_answer_property_company_upd BEFORE UPDATE OF property_id, company_id ON rubric_answer
WHEN NEW.property_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM property p WHERE p.id = NEW.property_id AND p.company_id = NEW.company_id)
BEGIN
    SELECT RAISE(ABORT, 'rubric_answer.property_id names a property of another company');
END;

CREATE TRIGGER rubric_cleared_property_company_ins BEFORE INSERT ON rubric_cleared
WHEN NEW.property_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM property p WHERE p.id = NEW.property_id AND p.company_id = NEW.company_id)
BEGIN
    SELECT RAISE(ABORT, 'rubric_cleared.property_id names a property of another company');
END;

CREATE TRIGGER rubric_cleared_property_company_upd BEFORE UPDATE OF property_id, company_id ON rubric_cleared
WHEN NEW.property_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM property p WHERE p.id = NEW.property_id AND p.company_id = NEW.company_id)
BEGIN
    SELECT RAISE(ABORT, 'rubric_cleared.property_id names a property of another company');
END;

CREATE TRIGGER fact_cleared_property_company_ins BEFORE INSERT ON fact_cleared
WHEN NEW.property_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM property p WHERE p.id = NEW.property_id AND p.company_id = NEW.company_id)
BEGIN
    SELECT RAISE(ABORT, 'fact_cleared.property_id names a property of another company');
END;

CREATE TRIGGER fact_cleared_property_company_upd BEFORE UPDATE OF property_id, company_id ON fact_cleared
WHEN NEW.property_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM property p WHERE p.id = NEW.property_id AND p.company_id = NEW.company_id)
BEGIN
    SELECT RAISE(ABORT, 'fact_cleared.property_id names a property of another company');
END;

-- ---------------------------------------------------------------------------
-- SRT enforcement triggers (generated by tools/build_schema.py from the
-- "-- SRT domain:" comments in this file; never edit by hand).
-- ---------------------------------------------------------------------------

CREATE TRIGGER srt_rubric_answer_source_ins BEFORE INSERT ON rubric_answer
WHEN NEW.source IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='ANSWER_SOURCE' AND code=NEW.source AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: rubric_answer.source value ' || quote(NEW.source) || ' is not in ANSWER_SOURCE'); END;
CREATE TRIGGER srt_rubric_answer_source_upd BEFORE UPDATE OF source ON rubric_answer
WHEN NEW.source IS NOT NULL AND NEW.source IS NOT OLD.source AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='ANSWER_SOURCE' AND code=NEW.source AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: rubric_answer.source value ' || quote(NEW.source) || ' is not in ANSWER_SOURCE'); END;
