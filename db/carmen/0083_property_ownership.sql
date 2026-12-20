-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: property_ownership.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Part 1 of the found sites and ownership of properties (specs/126-properties/spec.md, "Found sites and ownership").
-- It only adds, so the code on main keeps working: the new codes of PROPERTY_KIND and SCREEN_PURPOSE are added here,
-- and the rows move to them in the migration of Part 2e, with the code that reads them. Part 3 removes the old codes
-- and property_removed.

INSERT INTO srt (domain, code, label, description, sort_order) VALUES
  ('PROPERTY_KIND', 'OWN_DOMAIN', 'Own domain', 'A registrable domain that the business holds, such as acme.com', 5),
  ('PROPERTY_KIND', 'OWN_SUBDOMAIN', 'Own subdomain', 'A name under a domain of the same business, such as shop.acme.com', 6),
  ('PROPERTY_KIND', 'PLATFORM_SITE', 'Platform site', 'A site under the name of a platform that hosts it, such as acme.myshopify.com', 7),
  ('PROPERTY_KIND', 'PLATFORM_PAGE', 'Platform page', 'A page on a platform, such as facebook.com/acme; it has no domain', 8),
  ('SCREEN_PURPOSE', 'PLATFORM_PAGE_HOST', 'Platform page host', 'A platform whose pages do not say which business they are, such as facebook.com: each page is a property of its own', 6),
  ('SCREEN_PURPOSE', 'PLATFORM_SITE_HOST', 'Platform site host', 'A platform that hosts its customers'' sites under its own name, such as wordpress.com: each site is a property of its own', 7),
  ('PROPERTY_OWNERSHIP', 'CONFIRMED', 'Confirmed', 'The property is the company''s: a person entered it, an import or a lead brought it, or Carmen checked evidence that it is', 1),
  ('PROPERTY_OWNERSHIP', 'UNCONFIRMED', 'Unconfirmed', 'Research found the property, and nothing checked so far shows that it is the company''s: it is in Ownership to review', 2),
  ('ACTIVITY_KIND', 'OWNERSHIP_CHANGE', 'Ownership change', 'A property was confirmed, unconfirmed, held for review, or moved to the company or from it', 8);

-- Who holds a property (decision 19). The hand-off columns work as those of a stage change: the code that changes the
-- ownership, the company, or the hold fills them, and the triggers below write the history and empty them.
-- ownership_held_at is set when a person holds an unconfirmed property for review with a note.
ALTER TABLE property ADD COLUMN ownership TEXT NOT NULL DEFAULT 'UNCONFIRMED';  -- SRT domain: PROPERTY_OWNERSHIP
ALTER TABLE property ADD COLUMN ownership_held_at TEXT;
ALTER TABLE property ADD COLUMN ownership_change_source TEXT;
ALTER TABLE property ADD COLUMN ownership_changed_by TEXT REFERENCES app_user(id);
ALTER TABLE property ADD COLUMN ownership_change_reason TEXT CHECK (length(ownership_change_reason) <= 2000);
CREATE INDEX property_created_at_unconfirmed_idx ON property(created_at) WHERE ownership = 'UNCONFIRMED';

-- Every property made before ownership was tracked was entered by a person, an import, or a lead.
UPDATE property SET ownership = 'CONFIRMED';

-- Every decision about who holds a property, by a person or by Carmen (decision 23). company_id is the property's
-- company after the change, and from_company_id the one before a move; neither is a foreign key, so the row of a
-- move stays when the company it names is deleted later. held is 1 for a row that holds the property for review.
CREATE TABLE property_ownership_history (
    id              TEXT PRIMARY KEY CHECK (id = lower(id)),
    property_id     TEXT NOT NULL REFERENCES property(id) ON DELETE CASCADE,
    company_id      TEXT NOT NULL,
    from_company_id TEXT,
    -- Copies of property.ownership, with no SRT check of their own, as in property_stage_history.
    from_ownership  TEXT,
    to_ownership    TEXT NOT NULL,
    held            INTEGER NOT NULL DEFAULT 0 CHECK (held IN (0,1)),
    source          TEXT NOT NULL CHECK (source IN ('PERSON', 'AUTOMATIC')),
    changed_by      TEXT REFERENCES app_user(id),
    reason          TEXT CHECK (length(reason) <= 2000),
    changed_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    CHECK (source = 'PERSON' OR changed_by IS NULL)
);
CREATE INDEX property_ownership_history_property_id_changed_at_idx ON property_ownership_history(property_id, changed_at);
CREATE INDEX property_ownership_history_changed_at_idx ON property_ownership_history(changed_at);

INSERT INTO property_ownership_history (id, property_id, company_id, from_ownership, to_ownership, source, reason)
SELECT lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))),
       id, company_id, NULL, 'CONFIRMED', 'AUTOMATIC', 'Entered before ownership was tracked'
  FROM property;

CREATE TRIGGER property_ownership_history_first AFTER INSERT ON property
BEGIN
    INSERT INTO property_ownership_history (id, property_id, company_id, from_ownership, to_ownership, source, changed_by, reason)
    VALUES (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))),
            NEW.id, NEW.company_id, NULL, NEW.ownership, COALESCE(NEW.ownership_change_source, 'AUTOMATIC'),
            CASE WHEN NEW.ownership_change_source = 'PERSON' THEN NEW.ownership_changed_by END, NEW.ownership_change_reason);
    UPDATE property SET ownership_change_source = NULL, ownership_changed_by = NULL, ownership_change_reason = NULL
     WHERE id = NEW.id AND (ownership_change_source IS NOT NULL OR ownership_changed_by IS NOT NULL OR ownership_change_reason IS NOT NULL);
END;

-- A change of the ownership, a move to another company, or both in one statement: one row.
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

-- A hold for review, with the ownership and the company unchanged: one row with held 1 and the note as its reason.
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

CREATE TRIGGER property_ownership_history_no_update BEFORE UPDATE ON property_ownership_history
BEGIN
    SELECT RAISE(ABORT, 'property_ownership_history is append-only: a row is never changed');
END;

CREATE TRIGGER property_ownership_history_no_delete BEFORE DELETE ON property_ownership_history
WHEN EXISTS (SELECT 1 FROM property WHERE id = OLD.property_id)
BEGIN
    SELECT RAISE(ABORT, 'property_ownership_history is append-only: a row goes only with its property');
END;

-- A site that research found for a company and that another company's property holds (decision 24): it is not added,
-- and it is in Ownership to review, naming both companies, until a person decides. One row for a company and a
-- property; resolved_at is set when a person moves the property, keeps it where it is, or deletes it.
CREATE TABLE ownership_conflict (
    id          TEXT PRIMARY KEY CHECK (id = lower(id)),
    company_id  TEXT NOT NULL REFERENCES company(id) ON DELETE CASCADE,
    property_id TEXT NOT NULL REFERENCES property(id) ON DELETE CASCADE,
    website     TEXT NOT NULL,
    ai_run_id   TEXT REFERENCES ai_run(id) ON DELETE SET NULL,
    found_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    resolved_by TEXT REFERENCES app_user(id),
    resolved_at TEXT,
    note        TEXT CHECK (length(note) <= 2000)
);
CREATE UNIQUE INDEX ownership_conflict_company_id_property_id_uq ON ownership_conflict(company_id, property_id);
CREATE INDEX ownership_conflict_property_id_idx ON ownership_conflict(property_id);
CREATE INDEX ownership_conflict_ai_run_id_idx ON ownership_conflict(ai_run_id);
CREATE INDEX ownership_conflict_found_at_open_idx ON ownership_conflict(found_at) WHERE resolved_at IS NULL;

-- A host that a person decided is not related to a company: automation never adds it to that company again. It is
-- hidden, listed on demand, and a person may reconsider it, which deletes the row (decision 26). It replaces
-- property_removed, whose rows are copied here; the migration of Part 2e copies the rows written until then.
CREATE TABLE property_not_related (
    company_id  TEXT NOT NULL REFERENCES company(id) ON DELETE CASCADE,
    host        TEXT NOT NULL CHECK (host = lower(host)),
    decided_by  TEXT REFERENCES app_user(id),
    decided_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    note        TEXT CHECK (length(note) <= 2000),
    PRIMARY KEY (company_id, host)
);
CREATE INDEX property_not_related_decided_by_idx ON property_not_related(decided_by);
INSERT INTO property_not_related (company_id, host, decided_by, decided_at)
SELECT company_id, host, removed_by, removed_at FROM property_removed;

-- The sites a company runs, one fact for each, and who runs a site whose ownership is not confirmed (decisions 14 and
-- 21). A fact's notes say what the site is for, and its source_url where it was found.
INSERT INTO enrichment_key (key, label, value_type, description, sort_order) VALUES
  ('company_site', 'Company site', 'TEXT', 'The address of one site the company runs, other than the one researched: one fact for each site, with what the site is for in its notes', 21),
  ('site_owner_name', 'Site owner name', 'TEXT', 'The business or person the site names as the one who runs it', 22),
  ('site_owner_email', 'Site owner email', 'TEXT', 'The email address the site gives for the business or person who runs it', 23),
  ('site_owner_phone', 'Site owner phone', 'TEXT', 'The phone number the site gives for the business or person who runs it', 24),
  ('site_owner_address', 'Site owner address', 'TEXT', 'The physical address the site gives for the business or person who runs it', 25);

-- When the sites that a research run found were checked (decision 15): set by the job on the RUNS queue, and the
-- scheduler finishes a run that has none.
ALTER TABLE ai_run ADD COLUMN sites_checked_at TEXT;

-- The rules of hosting platforms that the migrations seeded are reworded so that they name no source (decision 18).
UPDATE screen_rule SET note = 'A platform that hosts its customers'' sites under its own name: each site is a property of its own'
 WHERE purpose = 'PLATFORM_HOST' AND instr(note, 'Public Suffix List') > 0;

-- ---------------------------------------------------------------------------
-- SRT enforcement triggers (generated by tools/build_schema.py from the
-- "-- SRT domain:" comments in this file; never edit by hand).
-- ---------------------------------------------------------------------------

CREATE TRIGGER srt_property_ownership_ins BEFORE INSERT ON property
WHEN NEW.ownership IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='PROPERTY_OWNERSHIP' AND code=NEW.ownership AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: property.ownership value ' || quote(NEW.ownership) || ' is not in PROPERTY_OWNERSHIP'); END;
CREATE TRIGGER srt_property_ownership_upd BEFORE UPDATE OF ownership ON property
WHEN NEW.ownership IS NOT NULL AND NEW.ownership IS NOT OLD.ownership AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='PROPERTY_OWNERSHIP' AND code=NEW.ownership AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: property.ownership value ' || quote(NEW.ownership) || ' is not in PROPERTY_OWNERSHIP'); END;
