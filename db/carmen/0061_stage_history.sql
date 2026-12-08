-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: stage_history.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Issue #243, specs/111-stage-history/spec.md (specs/101-service-scores/spec.md, FR-020 to FR-023).
-- Every change of a company's stage is kept, with who or what made it, why, and the company's scores
-- at that moment. The database writes the rows itself, in the statement that changes the stage, so a
-- change is recorded whoever makes it. This only adds, so the code that is running keeps working: a
-- stage it changes is recorded as AUTOMATIC until the new code is live. Nothing is filled in for the
-- companies that exist (FR-022): Carmen is not live, and a company's history starts with its next change.

INSERT INTO srt (domain, code, label, description, sort_order) VALUES
  ('STAGE_CHANGE_SOURCE', 'PERSON', 'Person', 'A person changed the stage', 1),
  ('STAGE_CHANGE_SOURCE', 'AUTOMATIC', 'Automatic', 'Carmen set the stage: a new company, a first deal, an agreement that became active, or the end of the last active agreement', 2);

-- ---------------------------------------------------------------------------
-- The hand-off: what the writer of a stage tells the trigger below. The API sets
-- the three in the same statement that changes the stage, and the trigger empties
-- them again in that statement's transaction. So they are empty in every row that
-- is read. A stage that changes with none of them set is recorded as AUTOMATIC.
-- ---------------------------------------------------------------------------
ALTER TABLE company ADD COLUMN stage_change_source TEXT;  -- SRT domain: STAGE_CHANGE_SOURCE
ALTER TABLE company ADD COLUMN stage_changed_by TEXT REFERENCES app_user(id);
ALTER TABLE company ADD COLUMN stage_change_reason TEXT CHECK (length(stage_change_reason) <= 2000);

-- ---------------------------------------------------------------------------
-- company_stage_history: one row for each stage a company came to. Rows are
-- only added, and only by the triggers below. They go with their company.
-- ---------------------------------------------------------------------------
CREATE TABLE company_stage_history (
    id              TEXT PRIMARY KEY CHECK (id = lower(id)),
    company_id      TEXT NOT NULL REFERENCES company(id) ON DELETE CASCADE,
    -- Copies of company.stage, which holds only codes of COMPANY_STAGE. They carry no SRT check of
    -- their own: a stage that is retired later must not stop a company from leaving it.
    from_stage      TEXT,           -- none: the company was created with to_stage
    to_stage        TEXT NOT NULL,
    source          TEXT NOT NULL,  -- SRT domain: STAGE_CHANGE_SOURCE
    -- A user id alone is no mark of a person: a service token has none. So the source says it.
    changed_by      TEXT REFERENCES app_user(id),
    reason          TEXT CHECK (length(reason) <= 2000),
    -- The company's own numbers at that moment, which are those of its lead service.
    recommendation  TEXT,
    fit_score       INTEGER,
    need_score      INTEGER,
    lead_service_id TEXT REFERENCES service(id),
    changed_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    CHECK (source = 'PERSON' OR changed_by IS NULL)
);
CREATE INDEX company_stage_history_company_id_changed_at_idx ON company_stage_history(company_id, changed_at);
CREATE INDEX company_stage_history_changed_at_idx ON company_stage_history(changed_at);

-- The first row of a company: the stage it was created with.
CREATE TRIGGER company_stage_history_first AFTER INSERT ON company
BEGIN
    INSERT INTO company_stage_history (id, company_id, from_stage, to_stage, source, changed_by, reason, recommendation, fit_score, need_score, lead_service_id)
    VALUES (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))),
            NEW.id, NULL, NEW.stage, COALESCE(NEW.stage_change_source, 'AUTOMATIC'),
            CASE WHEN NEW.stage_change_source = 'PERSON' THEN NEW.stage_changed_by END,
            substr(COALESCE(NEW.stage_change_reason, CASE WHEN NEW.stage = 'DISQUALIFIED' THEN NEW.disqualified_reason END), 1, 2000),
            NEW.recommendation, NEW.fit_score, NEW.need_score, NEW.lead_service_id);
    UPDATE company SET stage_change_source = NULL, stage_changed_by = NULL, stage_change_reason = NULL
     WHERE id = NEW.id AND (stage_change_source IS NOT NULL OR stage_changed_by IS NOT NULL OR stage_change_reason IS NOT NULL);
END;

-- A row for each real change. SQLite runs an OF stage trigger for every update that names the stage,
-- so the condition is needed: a stage set to the value it has writes nothing. OLD.stage is what this
-- statement replaced, so two changes at the same moment leave a chain that reads from one to the next.
CREATE TRIGGER company_stage_history_change AFTER UPDATE OF stage ON company
WHEN OLD.stage IS NOT NEW.stage
BEGIN
    INSERT INTO company_stage_history (id, company_id, from_stage, to_stage, source, changed_by, reason, recommendation, fit_score, need_score, lead_service_id)
    VALUES (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))),
            NEW.id, OLD.stage, NEW.stage, COALESCE(NEW.stage_change_source, 'AUTOMATIC'),
            CASE WHEN NEW.stage_change_source = 'PERSON' THEN NEW.stage_changed_by END,
            substr(COALESCE(NEW.stage_change_reason, CASE WHEN NEW.stage = 'DISQUALIFIED' THEN NEW.disqualified_reason END), 1, 2000),
            NEW.recommendation, NEW.fit_score, NEW.need_score, NEW.lead_service_id);
    -- This update names no stage, so it does not run this trigger again, and it leaves updated_at alone.
    UPDATE company SET stage_change_source = NULL, stage_changed_by = NULL, stage_change_reason = NULL
     WHERE id = NEW.id AND (stage_change_source IS NOT NULL OR stage_changed_by IS NOT NULL OR stage_change_reason IS NOT NULL);
END;

-- A hand-off that came with no change of stage is emptied at once. Otherwise it would wait for the
-- next change, which may be an automatic one, and name a person who did not make it.
CREATE TRIGGER company_stage_handoff_unused AFTER UPDATE OF stage_change_source, stage_changed_by, stage_change_reason ON company
WHEN OLD.stage IS NEW.stage AND (NEW.stage_change_source IS NOT NULL OR NEW.stage_changed_by IS NOT NULL OR NEW.stage_change_reason IS NOT NULL)
BEGIN
    UPDATE company SET stage_change_source = NULL, stage_changed_by = NULL, stage_change_reason = NULL WHERE id = NEW.id;
END;

-- Nobody changes a row, and nobody deletes one. The one exception is the delete of the company itself:
-- the foreign key removes the rows after the company's row is gone, so the trigger finds no company.
CREATE TRIGGER company_stage_history_no_update BEFORE UPDATE ON company_stage_history
BEGIN
    SELECT RAISE(ABORT, 'company_stage_history is append-only: a row is never changed');
END;
CREATE TRIGGER company_stage_history_no_delete BEFORE DELETE ON company_stage_history
WHEN EXISTS (SELECT 1 FROM company WHERE id = OLD.company_id)
BEGIN
    SELECT RAISE(ABORT, 'company_stage_history is append-only: a row goes only with its company');
END;

-- ---------------------------------------------------------------------------
-- SRT enforcement triggers (generated by tools/build_schema.py from the
-- "-- SRT domain:" comments in this file; never edit by hand).
-- ---------------------------------------------------------------------------

CREATE TRIGGER srt_company_stage_change_source_ins BEFORE INSERT ON company
WHEN NEW.stage_change_source IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='STAGE_CHANGE_SOURCE' AND code=NEW.stage_change_source AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: company.stage_change_source value ' || quote(NEW.stage_change_source) || ' is not in STAGE_CHANGE_SOURCE'); END;
CREATE TRIGGER srt_company_stage_change_source_upd BEFORE UPDATE OF stage_change_source ON company
WHEN NEW.stage_change_source IS NOT NULL AND NEW.stage_change_source IS NOT OLD.stage_change_source AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='STAGE_CHANGE_SOURCE' AND code=NEW.stage_change_source AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: company.stage_change_source value ' || quote(NEW.stage_change_source) || ' is not in STAGE_CHANGE_SOURCE'); END;

CREATE TRIGGER srt_company_stage_history_source_ins BEFORE INSERT ON company_stage_history
WHEN NEW.source IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='STAGE_CHANGE_SOURCE' AND code=NEW.source AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: company_stage_history.source value ' || quote(NEW.source) || ' is not in STAGE_CHANGE_SOURCE'); END;
CREATE TRIGGER srt_company_stage_history_source_upd BEFORE UPDATE OF source ON company_stage_history
WHEN NEW.source IS NOT NULL AND NEW.source IS NOT OLD.source AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='STAGE_CHANGE_SOURCE' AND code=NEW.source AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: company_stage_history.source value ' || quote(NEW.source) || ' is not in STAGE_CHANGE_SOURCE'); END;
