-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: property_kinds.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Part 2e of found sites and ownership (specs/126-properties/spec.md, decision 17): the kinds of a property and the
-- screening purposes that tell them apart get their new names. The check of property that a platform page has no
-- domain names its kind, and SQLite changes a check only by making the table again, which would delete every row that
-- refers to a property. Ed chose (2026-12-20) to empty both databases first and build them again from the migrations,
-- as in Part 0 (MANUAL-TASKS.md), so property is made again with no rows. A database that still holds a property
-- stops here, and nothing is changed.
CREATE TABLE property_kinds_guard (properties INTEGER CHECK (properties = 0));
INSERT INTO property_kinds_guard SELECT COUNT(*) FROM property;
DROP TABLE property_kinds_guard;

PRAGMA defer_foreign_keys = ON;

DROP TRIGGER property_stage_history_first;
DROP TRIGGER property_stage_history_change;
DROP TRIGGER property_stage_handoff_unused;
DROP TRIGGER property_ownership_history_first;
DROP TRIGGER property_ownership_history_change;
DROP TRIGGER property_ownership_history_hold;
DROP TRIGGER property_ownership_handoff_unused;

-- Unused since #362: property, made again in place with the renamed kinds; the databases hold no property.
DROP TABLE property;

CREATE TABLE property (
    id                      TEXT PRIMARY KEY CHECK (id = lower(id)),
    company_id              TEXT NOT NULL REFERENCES company(id) ON DELETE CASCADE,
    website                 TEXT,
    domain                  TEXT CHECK (domain = lower(domain)),
    kind                    TEXT NOT NULL,  -- SRT domain: PROPERTY_KIND
    stage                   TEXT NOT NULL DEFAULT 'LEAD',  -- SRT domain: PROPERTY_STAGE
    disqualified_reason     TEXT CHECK (length(disqualified_reason) <= 2000),
    is_primary              INTEGER NOT NULL DEFAULT 0 CHECK (is_primary IN (0,1)),
    fit_score               INTEGER CHECK (fit_score BETWEEN 0 AND 100),
    need_score              INTEGER CHECK (need_score BETWEEN 0 AND 100),
    confidence              INTEGER CHECK (confidence BETWEEN 0 AND 100),
    recommendation          TEXT,  -- SRT domain: RECOMMENDATION
    lead_service_id         TEXT REFERENCES service(id),
    scored_at               TEXT,
    score_token             TEXT,
    logo_website            TEXT,
    logo_at                 TEXT,
    logo_key                TEXT,
    stage_change_source     TEXT,
    stage_changed_by        TEXT REFERENCES app_user(id),
    stage_change_reason     TEXT CHECK (length(stage_change_reason) <= 2000),
    ownership               TEXT NOT NULL DEFAULT 'UNCONFIRMED',  -- SRT domain: PROPERTY_OWNERSHIP
    ownership_held_at       TEXT,
    ownership_change_source TEXT,
    ownership_changed_by    TEXT REFERENCES app_user(id),
    ownership_change_reason TEXT CHECK (length(ownership_change_reason) <= 2000),
    created_by              TEXT REFERENCES app_user(id),
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    CHECK (website IS NOT NULL OR domain IS NOT NULL),
    CHECK ((kind = 'PLATFORM_PAGE') = (domain IS NULL))
);
CREATE INDEX property_company_id_idx ON property(company_id);
CREATE UNIQUE INDEX property_domain_uq ON property(domain);
CREATE UNIQUE INDEX property_website_page_uq ON property(website) WHERE kind = 'PLATFORM_PAGE';
CREATE UNIQUE INDEX property_company_id_primary_uq ON property(company_id) WHERE is_primary = 1;
CREATE INDEX property_created_at_unconfirmed_idx ON property(created_at) WHERE ownership = 'UNCONFIRMED';

CREATE TRIGGER property_stage_history_first AFTER INSERT ON property
BEGIN
    INSERT INTO property_stage_history (id, property_id, from_stage, to_stage, source, changed_by, reason, recommendation, fit_score, need_score, lead_service_id)
    VALUES (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))),
            NEW.id, NULL, NEW.stage, COALESCE(NEW.stage_change_source, 'AUTOMATIC'),
            CASE WHEN NEW.stage_change_source = 'PERSON' THEN NEW.stage_changed_by END,
            substr(COALESCE(NEW.stage_change_reason, CASE WHEN NEW.stage = 'DISQUALIFIED' THEN NEW.disqualified_reason END), 1, 2000),
            NEW.recommendation, NEW.fit_score, NEW.need_score, NEW.lead_service_id);
    UPDATE property SET stage_change_source = NULL, stage_changed_by = NULL, stage_change_reason = NULL
     WHERE id = NEW.id AND (stage_change_source IS NOT NULL OR stage_changed_by IS NOT NULL OR stage_change_reason IS NOT NULL);
END;

CREATE TRIGGER property_stage_history_change AFTER UPDATE OF stage ON property
WHEN OLD.stage IS NOT NEW.stage
BEGIN
    INSERT INTO property_stage_history (id, property_id, from_stage, to_stage, source, changed_by, reason, recommendation, fit_score, need_score, lead_service_id)
    VALUES (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))),
            NEW.id, OLD.stage, NEW.stage, COALESCE(NEW.stage_change_source, 'AUTOMATIC'),
            CASE WHEN NEW.stage_change_source = 'PERSON' THEN NEW.stage_changed_by END,
            substr(COALESCE(NEW.stage_change_reason, CASE WHEN NEW.stage = 'DISQUALIFIED' THEN NEW.disqualified_reason END), 1, 2000),
            NEW.recommendation, NEW.fit_score, NEW.need_score, NEW.lead_service_id);
    UPDATE property SET stage_change_source = NULL, stage_changed_by = NULL, stage_change_reason = NULL
     WHERE id = NEW.id AND (stage_change_source IS NOT NULL OR stage_changed_by IS NOT NULL OR stage_change_reason IS NOT NULL);
END;

CREATE TRIGGER property_stage_handoff_unused AFTER UPDATE OF stage_change_source, stage_changed_by, stage_change_reason ON property
WHEN OLD.stage IS NEW.stage AND (NEW.stage_change_source IS NOT NULL OR NEW.stage_changed_by IS NOT NULL OR NEW.stage_change_reason IS NOT NULL)
BEGIN
    UPDATE property SET stage_change_source = NULL, stage_changed_by = NULL, stage_change_reason = NULL WHERE id = NEW.id;
END;

CREATE TRIGGER property_ownership_history_first AFTER INSERT ON property
BEGIN
    INSERT INTO property_ownership_history (id, property_id, company_id, from_ownership, to_ownership, source, changed_by, reason)
    VALUES (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))),
            NEW.id, NEW.company_id, NULL, NEW.ownership, COALESCE(NEW.ownership_change_source, 'AUTOMATIC'),
            CASE WHEN NEW.ownership_change_source = 'PERSON' THEN NEW.ownership_changed_by END, NEW.ownership_change_reason);
    UPDATE property SET ownership_change_source = NULL, ownership_changed_by = NULL, ownership_change_reason = NULL
     WHERE id = NEW.id AND (ownership_change_source IS NOT NULL OR ownership_changed_by IS NOT NULL OR ownership_change_reason IS NOT NULL);
END;

CREATE TRIGGER property_ownership_history_change AFTER UPDATE OF ownership, company_id ON property
WHEN OLD.ownership IS NOT NEW.ownership OR OLD.company_id IS NOT NEW.company_id
BEGIN
    INSERT INTO property_ownership_history (id, property_id, company_id, from_company_id, from_ownership, to_ownership, source, changed_by, reason)
    VALUES (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))),
            NEW.id, NEW.company_id, CASE WHEN OLD.company_id IS NOT NEW.company_id THEN OLD.company_id END,
            OLD.ownership, NEW.ownership, COALESCE(NEW.ownership_change_source, 'AUTOMATIC'),
            CASE WHEN NEW.ownership_change_source = 'PERSON' THEN NEW.ownership_changed_by END, NEW.ownership_change_reason);
    UPDATE property SET ownership_change_source = NULL, ownership_changed_by = NULL, ownership_change_reason = NULL
     WHERE id = NEW.id AND (ownership_change_source IS NOT NULL OR ownership_changed_by IS NOT NULL OR ownership_change_reason IS NOT NULL);
END;

CREATE TRIGGER property_ownership_history_hold AFTER UPDATE OF ownership_held_at ON property
WHEN NEW.ownership_held_at IS NOT NULL AND OLD.ownership_held_at IS NOT NEW.ownership_held_at
 AND OLD.ownership IS NEW.ownership AND OLD.company_id IS NEW.company_id
BEGIN
    INSERT INTO property_ownership_history (id, property_id, company_id, from_ownership, to_ownership, held, source, changed_by, reason)
    VALUES (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))),
            NEW.id, NEW.company_id, OLD.ownership, NEW.ownership, 1, COALESCE(NEW.ownership_change_source, 'AUTOMATIC'),
            CASE WHEN NEW.ownership_change_source = 'PERSON' THEN NEW.ownership_changed_by END, NEW.ownership_change_reason);
    UPDATE property SET ownership_change_source = NULL, ownership_changed_by = NULL, ownership_change_reason = NULL
     WHERE id = NEW.id AND (ownership_change_source IS NOT NULL OR ownership_changed_by IS NOT NULL OR ownership_change_reason IS NOT NULL);
END;

CREATE TRIGGER property_ownership_handoff_unused AFTER UPDATE OF ownership_change_source, ownership_changed_by, ownership_change_reason ON property
WHEN OLD.ownership IS NEW.ownership AND OLD.company_id IS NEW.company_id AND OLD.ownership_held_at IS NEW.ownership_held_at
 AND (NEW.ownership_change_source IS NOT NULL OR NEW.ownership_changed_by IS NOT NULL OR NEW.ownership_change_reason IS NOT NULL)
BEGIN
    UPDATE property SET ownership_change_source = NULL, ownership_changed_by = NULL, ownership_change_reason = NULL WHERE id = NEW.id;
END;

-- The rules move to the new purposes, and the old codes go: no row holds them.
UPDATE screen_rule SET purpose = 'PLATFORM_PAGE_HOST' WHERE purpose = 'SHARED_HOST';
UPDATE screen_rule SET purpose = 'PLATFORM_SITE_HOST' WHERE purpose = 'PLATFORM_HOST';
DELETE FROM srt WHERE domain = 'SCREEN_PURPOSE' AND code IN ('SHARED_HOST', 'PLATFORM_HOST');
DELETE FROM srt WHERE domain = 'PROPERTY_KIND' AND code IN ('DOMAIN', 'SUBDOMAIN', 'HOSTED', 'SHARED_PAGE');
UPDATE srt SET sort_order = sort_order - 4 WHERE domain = 'PROPERTY_KIND';
UPDATE srt SET sort_order = sort_order - 2 WHERE domain = 'SCREEN_PURPOSE' AND code IN ('PLATFORM_PAGE_HOST', 'PLATFORM_SITE_HOST');

-- The hosts a person removed since migration 0083 copied them; property_removed goes in Part 3.
INSERT OR IGNORE INTO property_not_related (company_id, host, decided_by, decided_at)
SELECT company_id, host, removed_by, removed_at FROM property_removed;

-- ---------------------------------------------------------------------------
-- SRT enforcement triggers (generated by tools/build_schema.py from the
-- "-- SRT domain:" comments in this file; never edit by hand).
-- ---------------------------------------------------------------------------

CREATE TRIGGER srt_property_kind_ins BEFORE INSERT ON property
WHEN NEW.kind IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='PROPERTY_KIND' AND code=NEW.kind AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: property.kind value ' || quote(NEW.kind) || ' is not in PROPERTY_KIND'); END;
CREATE TRIGGER srt_property_kind_upd BEFORE UPDATE OF kind ON property
WHEN NEW.kind IS NOT NULL AND NEW.kind IS NOT OLD.kind AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='PROPERTY_KIND' AND code=NEW.kind AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: property.kind value ' || quote(NEW.kind) || ' is not in PROPERTY_KIND'); END;

CREATE TRIGGER srt_property_stage_ins BEFORE INSERT ON property
WHEN NEW.stage IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='PROPERTY_STAGE' AND code=NEW.stage AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: property.stage value ' || quote(NEW.stage) || ' is not in PROPERTY_STAGE'); END;
CREATE TRIGGER srt_property_stage_upd BEFORE UPDATE OF stage ON property
WHEN NEW.stage IS NOT NULL AND NEW.stage IS NOT OLD.stage AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='PROPERTY_STAGE' AND code=NEW.stage AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: property.stage value ' || quote(NEW.stage) || ' is not in PROPERTY_STAGE'); END;

CREATE TRIGGER srt_property_recommendation_ins BEFORE INSERT ON property
WHEN NEW.recommendation IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RECOMMENDATION' AND code=NEW.recommendation AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: property.recommendation value ' || quote(NEW.recommendation) || ' is not in RECOMMENDATION'); END;
CREATE TRIGGER srt_property_recommendation_upd BEFORE UPDATE OF recommendation ON property
WHEN NEW.recommendation IS NOT NULL AND NEW.recommendation IS NOT OLD.recommendation AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RECOMMENDATION' AND code=NEW.recommendation AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: property.recommendation value ' || quote(NEW.recommendation) || ' is not in RECOMMENDATION'); END;

CREATE TRIGGER srt_property_ownership_ins BEFORE INSERT ON property
WHEN NEW.ownership IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='PROPERTY_OWNERSHIP' AND code=NEW.ownership AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: property.ownership value ' || quote(NEW.ownership) || ' is not in PROPERTY_OWNERSHIP'); END;
CREATE TRIGGER srt_property_ownership_upd BEFORE UPDATE OF ownership ON property
WHEN NEW.ownership IS NOT NULL AND NEW.ownership IS NOT OLD.ownership AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='PROPERTY_OWNERSHIP' AND code=NEW.ownership AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: property.ownership value ' || quote(NEW.ownership) || ' is not in PROPERTY_OWNERSHIP'); END;
