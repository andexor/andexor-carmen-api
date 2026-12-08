-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: rubric_criterion_service.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Issue #244, specs/101-service-scores/spec.md (FR-001 to FR-004), specs/109-question-services/spec.md.
-- A question names the services it is about in a table of its own, rubric_criterion_service, and
-- rubric_criterion.service_id goes. A question can be kept out of every score (scored).
--
-- DROP COLUMN cannot remove service_id: a table check and a foreign key use it. So the table is made
-- again. rubric_answer, ai_run_answer, rubric_cleared, and ai_run_unknown point at it, so the foreign
-- keys are checked at the end of this transaction, not at each statement. The order matters: the
-- rows are put back by INSERT into a table of the same name, which is what settles those foreign
-- keys. Making a new table and renaming it does not, and fails at the commit (proven on SQLite 3.53
-- and on D1).

PRAGMA defer_foreign_keys = ON;

CREATE TABLE rubric_criterion_before AS SELECT * FROM rubric_criterion;
DROP TABLE rubric_criterion;  -- its index and its SRT triggers go with it; the triggers are generated again below

-- ---------------------------------------------------------------------------
-- rubric_criterion: a question of the rubric. Its services are in
-- rubric_criterion_service. A FIT question with no service is general.
-- ---------------------------------------------------------------------------
CREATE TABLE rubric_criterion (
    id             TEXT PRIMARY KEY CHECK (id = lower(id)),
    section        TEXT NOT NULL,  -- SRT domain: RUBRIC_SECTION
    prompt         TEXT NOT NULL,
    help           TEXT,
    answer_type    TEXT NOT NULL DEFAULT 'YES_NO',  -- SRT domain: ANSWER_TYPE
    weight         INTEGER NOT NULL DEFAULT 1 CHECK (weight BETWEEN 1 AND 10),
    config_json    TEXT,
    enrichment_key TEXT,                     -- fact that usually answers this; hint for AI and UI
    sort_order     INTEGER NOT NULL DEFAULT 0,
    active         INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
    scored         INTEGER NOT NULL DEFAULT 1 CHECK (scored IN (0,1))  -- 0: asked, stored, and shown, and in no score
);
INSERT INTO rubric_criterion (id, section, prompt, help, answer_type, weight, config_json, enrichment_key, sort_order, active)
SELECT id, section, prompt, help, answer_type, weight, config_json, enrichment_key, sort_order, active FROM rubric_criterion_before;
CREATE INDEX rubric_criterion_section_sort_order_idx ON rubric_criterion(section, sort_order);

-- ---------------------------------------------------------------------------
-- rubric_criterion_service: the services a question is about. A NEED question
-- has at least one. A link is added or removed, never changed. A question
-- with services cannot be deleted; a question is retired with active = 0.
-- ---------------------------------------------------------------------------
CREATE TABLE rubric_criterion_service (
    criterion_id TEXT NOT NULL REFERENCES rubric_criterion(id),  -- no cascade: a question that is replaced keeps its services
    service_id   TEXT NOT NULL REFERENCES service(id),
    PRIMARY KEY (criterion_id, service_id)
);
CREATE INDEX rubric_criterion_service_service_id_idx ON rubric_criterion_service(service_id);

INSERT INTO rubric_criterion_service (criterion_id, service_id)
SELECT id, service_id FROM rubric_criterion_before WHERE service_id IS NOT NULL;
DROP TABLE rubric_criterion_before;

-- The last service of a NEED question stays, for every writer. To replace the services, add the new
-- ones first.
CREATE TRIGGER rubric_criterion_service_last_del BEFORE DELETE ON rubric_criterion_service
WHEN (SELECT section FROM rubric_criterion WHERE id = OLD.criterion_id) = 'NEED'
  AND NOT EXISTS (SELECT 1 FROM rubric_criterion_service WHERE criterion_id = OLD.criterion_id AND service_id <> OLD.service_id)
BEGIN SELECT RAISE(ABORT, 'a NEED question keeps one service'); END;

CREATE TRIGGER rubric_criterion_service_upd BEFORE UPDATE ON rubric_criterion_service
BEGIN SELECT RAISE(ABORT, 'a service of a question is added or removed, never changed'); END;

CREATE TRIGGER rubric_criterion_need_upd BEFORE UPDATE OF section ON rubric_criterion
WHEN NEW.section = 'NEED' AND NOT EXISTS (SELECT 1 FROM rubric_criterion_service WHERE criterion_id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'a NEED question keeps one service'); END;
