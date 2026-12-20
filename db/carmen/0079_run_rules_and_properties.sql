-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: run_rules_and_properties.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- specs/125-run-rules/spec.md and specs/126-properties/spec.md, Part 1 of 4: this migration only adds, so the code
-- on main keeps working and the smoke test of this pull request passes. Part 2 is the code, with no migration.
-- Part 3 removes what the code no longer reads (first_score.*, ai_run.by_first_score, ai_run.by_proposals,
-- company.shared_hosts, the columns of company that move to property, and company_stage_history).

-- ============================================================================================================
-- Screening rules (spec 125, FR-001 to FR-008)
-- ============================================================================================================

INSERT INTO srt (domain, code, label, description, sort_order) VALUES
  ('SCREEN_PURPOSE', 'RESEARCH', 'Research', 'Every paid AI run of a property', 1),
  ('SCREEN_PURPOSE', 'SITE_CHECK', 'Site check', 'The uptime check and the logo check of a property''s site', 2),
  ('SCREEN_PURPOSE', 'EMAIL_CHECK', 'Email check', 'Every email verification provider', 3),
  ('SCREEN_PURPOSE', 'SHARED_HOST', 'Shared host', 'A host whose pages do not say which business they are: each page is a property of its own', 4),
  ('SCREEN_PURPOSE', 'PLATFORM_HOST', 'Hosting platform', 'A platform that hosts its customers'' sites under its own name and is missing from the private section of the Public Suffix List: each site is a property of its own', 5),
  ('SCREEN_SUBJECT', 'DOMAIN', 'Domain', 'The domain of a property', 1),
  ('SCREEN_SUBJECT', 'PROPERTY_STAGE', 'Property stage', 'The stage of a property', 2),
  ('SCREEN_SUBJECT', 'EMAIL', 'Email address', 'A whole email address', 3),
  ('SCREEN_SUBJECT', 'EMAIL_DOMAIN', 'Email domain', 'The domain of an email address', 4),
  ('SCREEN_MATCH', 'EXACT', 'Exact', 'The value is the rule''s value', 1),
  ('SCREEN_MATCH', 'UNDER', 'Under', 'The value is the rule''s value or a name below it', 2),
  ('SCREEN_MATCH', 'IP_ADDRESS', 'IP address', 'The value is an IPv4 or an IPv6 address; the rule has no value', 3),
  ('SCREEN_EFFECT', 'BLOCK', 'Block', 'A match stops the job for the value, unless an ALLOW rule of the same purpose matches it', 1),
  ('SCREEN_EFFECT', 'ALLOW', 'Allow', 'A match wins over every BLOCK rule of the same purpose', 2);

-- A rule is never deleted: it is turned off, so its history stays (decision 7). A built-in rule can be turned off and
-- on again, and nothing else of it changes. The value of a rule on a name or an address is lowercase, with no final dot.
CREATE TABLE screen_rule (
    id          TEXT PRIMARY KEY CHECK (id = lower(id)),
    purpose     TEXT NOT NULL,  -- SRT domain: SCREEN_PURPOSE
    subject     TEXT NOT NULL,  -- SRT domain: SCREEN_SUBJECT
    match_type  TEXT NOT NULL,  -- SRT domain: SCREEN_MATCH
    value       TEXT NOT NULL DEFAULT '' CHECK (length(value) <= 253),
    effect      TEXT NOT NULL DEFAULT 'BLOCK',  -- SRT domain: SCREEN_EFFECT
    active      INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
    built_in    INTEGER NOT NULL DEFAULT 0 CHECK (built_in IN (0,1)),
    note        TEXT CHECK (length(note) <= 2000),
    created_by  TEXT REFERENCES app_user(id),
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    CHECK ((match_type = 'IP_ADDRESS') = (value = '')),
    CHECK (subject = 'PROPERTY_STAGE' OR (value = lower(value) AND substr(value, -1) <> '.'))
);
CREATE UNIQUE INDEX screen_rule_purpose_subject_match_type_value_uq ON screen_rule(purpose, subject, match_type, value);

CREATE TRIGGER screen_rule_built_in_unchanged BEFORE UPDATE OF purpose, subject, match_type, value, effect, built_in, note ON screen_rule
WHEN OLD.built_in = 1
BEGIN
    SELECT RAISE(ABORT, 'a built-in screening rule can be turned off or on, and nothing else of it changes');
END;

CREATE TRIGGER screen_rule_no_delete BEFORE DELETE ON screen_rule
BEGIN
    SELECT RAISE(ABORT, 'a screening rule is never deleted: turn it off, so its history stays');
END;

-- The domain names reserved by internet standards (RFC 2606 and RFC 6761): no one can register them, and tests and
-- examples use them. Research and site checks skip them.
INSERT INTO screen_rule (id, purpose, subject, match_type, value, effect, active, built_in, note) VALUES
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'RESEARCH', 'DOMAIN', 'UNDER', 'example', 'BLOCK', 1, 1, 'A domain name reserved by RFC 2606 or RFC 6761: no one can register it'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'RESEARCH', 'DOMAIN', 'UNDER', 'invalid', 'BLOCK', 1, 1, 'A domain name reserved by RFC 2606 or RFC 6761: no one can register it'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'RESEARCH', 'DOMAIN', 'UNDER', 'test', 'BLOCK', 1, 1, 'A domain name reserved by RFC 2606 or RFC 6761: no one can register it'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'RESEARCH', 'DOMAIN', 'UNDER', 'localhost', 'BLOCK', 1, 1, 'A domain name reserved by RFC 2606 or RFC 6761: no one can register it'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'RESEARCH', 'DOMAIN', 'UNDER', 'local', 'BLOCK', 1, 1, 'A domain name reserved by RFC 2606 or RFC 6761: no one can register it'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'RESEARCH', 'DOMAIN', 'UNDER', 'example.com', 'BLOCK', 1, 1, 'A domain name reserved by RFC 2606 or RFC 6761: no one can register it'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'RESEARCH', 'DOMAIN', 'UNDER', 'example.net', 'BLOCK', 1, 1, 'A domain name reserved by RFC 2606 or RFC 6761: no one can register it'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'RESEARCH', 'DOMAIN', 'UNDER', 'example.org', 'BLOCK', 1, 1, 'A domain name reserved by RFC 2606 or RFC 6761: no one can register it'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'RESEARCH', 'DOMAIN', 'IP_ADDRESS', '', 'BLOCK', 1, 1, 'An IP address names no business: there is nothing to research or to check'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'SITE_CHECK', 'DOMAIN', 'UNDER', 'example', 'BLOCK', 1, 1, 'A domain name reserved by RFC 2606 or RFC 6761: no one can register it'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'SITE_CHECK', 'DOMAIN', 'UNDER', 'invalid', 'BLOCK', 1, 1, 'A domain name reserved by RFC 2606 or RFC 6761: no one can register it'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'SITE_CHECK', 'DOMAIN', 'UNDER', 'test', 'BLOCK', 1, 1, 'A domain name reserved by RFC 2606 or RFC 6761: no one can register it'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'SITE_CHECK', 'DOMAIN', 'UNDER', 'localhost', 'BLOCK', 1, 1, 'A domain name reserved by RFC 2606 or RFC 6761: no one can register it'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'SITE_CHECK', 'DOMAIN', 'UNDER', 'local', 'BLOCK', 1, 1, 'A domain name reserved by RFC 2606 or RFC 6761: no one can register it'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'SITE_CHECK', 'DOMAIN', 'UNDER', 'example.com', 'BLOCK', 1, 1, 'A domain name reserved by RFC 2606 or RFC 6761: no one can register it'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'SITE_CHECK', 'DOMAIN', 'UNDER', 'example.net', 'BLOCK', 1, 1, 'A domain name reserved by RFC 2606 or RFC 6761: no one can register it'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'SITE_CHECK', 'DOMAIN', 'UNDER', 'example.org', 'BLOCK', 1, 1, 'A domain name reserved by RFC 2606 or RFC 6761: no one can register it'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'SITE_CHECK', 'DOMAIN', 'IP_ADDRESS', '', 'BLOCK', 1, 1, 'An IP address names no business: there is nothing to research or to check'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'RESEARCH', 'PROPERTY_STAGE', 'EXACT', 'DISQUALIFIED', 'BLOCK', 1, 1, 'A property that research or a person disqualified gets no further paid run; the company''s other properties are not affected');

-- Implemented later: issue #342. The email verification providers read these rules, and the issue turns them on.
INSERT INTO screen_rule (id, purpose, subject, match_type, value, effect, active, built_in, note) VALUES
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'EMAIL_CHECK', 'EMAIL_DOMAIN', 'UNDER', 'example', 'BLOCK', 0, 1, 'A domain name reserved by RFC 2606 or RFC 6761 receives no mail. Implemented later: issue #342'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'EMAIL_CHECK', 'EMAIL_DOMAIN', 'UNDER', 'invalid', 'BLOCK', 0, 1, 'A domain name reserved by RFC 2606 or RFC 6761 receives no mail. Implemented later: issue #342'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'EMAIL_CHECK', 'EMAIL_DOMAIN', 'UNDER', 'test', 'BLOCK', 0, 1, 'A domain name reserved by RFC 2606 or RFC 6761 receives no mail. Implemented later: issue #342'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'EMAIL_CHECK', 'EMAIL_DOMAIN', 'UNDER', 'localhost', 'BLOCK', 0, 1, 'A domain name reserved by RFC 2606 or RFC 6761 receives no mail. Implemented later: issue #342'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'EMAIL_CHECK', 'EMAIL_DOMAIN', 'UNDER', 'local', 'BLOCK', 0, 1, 'A domain name reserved by RFC 2606 or RFC 6761 receives no mail. Implemented later: issue #342'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'EMAIL_CHECK', 'EMAIL_DOMAIN', 'UNDER', 'example.com', 'BLOCK', 0, 1, 'A domain name reserved by RFC 2606 or RFC 6761 receives no mail. Implemented later: issue #342'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'EMAIL_CHECK', 'EMAIL_DOMAIN', 'UNDER', 'example.net', 'BLOCK', 0, 1, 'A domain name reserved by RFC 2606 or RFC 6761 receives no mail. Implemented later: issue #342'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'EMAIL_CHECK', 'EMAIL_DOMAIN', 'UNDER', 'example.org', 'BLOCK', 0, 1, 'A domain name reserved by RFC 2606 or RFC 6761 receives no mail. Implemented later: issue #342'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'EMAIL_CHECK', 'EMAIL_DOMAIN', 'IP_ADDRESS', '', 'BLOCK', 0, 1, 'An address at an IP address is not sent to a provider. Implemented later: issue #342');

-- The shared hosts, from the setting company.shared_hosts (removed in Part 3), and the hosting platforms that the
-- private section of the Public Suffix List does not name. A person can turn them off; a new one is a migration.
INSERT INTO screen_rule (id, purpose, subject, match_type, value, effect, active, built_in, note)
SELECT lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'SHARED_HOST', 'DOMAIN', 'UNDER', lower(trim(trim(h.value), '.')), 'BLOCK', 1, 0,
       'A page here does not say which business it is, so each page is a property of its own'
  FROM setting s, json_each('["' || replace(s.value, ',', '","') || '"]') h
 WHERE s.key = 'company.shared_hosts' AND trim(h.value) <> '';
INSERT INTO screen_rule (id, purpose, subject, match_type, value, effect, active, built_in, note) VALUES
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'PLATFORM_HOST', 'DOMAIN', 'UNDER', 'wordpress.com', 'BLOCK', 1, 0, 'A hosting platform missing from the private section of the Public Suffix List: each customer''s site is a property of its own'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'PLATFORM_HOST', 'DOMAIN', 'UNDER', 'weebly.com', 'BLOCK', 1, 0, 'A hosting platform missing from the private section of the Public Suffix List: each customer''s site is a property of its own'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'PLATFORM_HOST', 'DOMAIN', 'UNDER', 'squarespace.com', 'BLOCK', 1, 0, 'A hosting platform missing from the private section of the Public Suffix List: each customer''s site is a property of its own'),
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'PLATFORM_HOST', 'DOMAIN', 'UNDER', 'godaddysites.com', 'BLOCK', 1, 0, 'A hosting platform missing from the private section of the Public Suffix List: each customer''s site is a property of its own');

-- ============================================================================================================
-- Run triggers and the automatic-run policy (spec 125, FR-009 to FR-015)
-- ============================================================================================================

INSERT INTO srt (domain, code, label, description, sort_order) VALUES
  ('RUN_TRIGGER', 'MANUAL', 'Manual', 'A person started the run, with a button in the UI', 1),
  ('RUN_TRIGGER', 'SERVICE', 'Service', 'A service token asked for the run: test-ai.sh or another Worker', 2),
  ('RUN_TRIGGER', 'FIRST_SCORE', 'First score', 'Carmen started the run by itself, because the property has no score', 3),
  ('RUN_TRIGGER', 'AGREEMENT_COMPLETED', 'Agreement completed', 'Carmen started the run by itself for the proposals job, because a one-time agreement was completed', 4);

-- What started a run. Set when the run is made and never changed. The code on main does not set it yet, so the
-- column takes none until Part 2; Part 3 adds the trigger that refuses a run without it.
ALTER TABLE ai_run ADD COLUMN run_trigger TEXT;  -- SRT domain: RUN_TRIGGER
UPDATE ai_run SET run_trigger = CASE
    WHEN by_first_score = 1 THEN 'FIRST_SCORE'
    WHEN by_proposals = 1 THEN 'AGREEMENT_COMPLETED'
    WHEN requested_by IS NOT NULL THEN 'MANUAL'
    ELSE 'SERVICE' END;
-- The runs that Carmen and service tokens started today are counted from the newest.
CREATE INDEX ai_run_created_at_counted_idx ON ai_run(created_at) WHERE run_trigger IN ('SERVICE', 'FIRST_SCORE', 'AGREEMENT_COMPLETED');

-- The settings of the policy take the values of the first_score.* settings they replace (removed in Part 3).
INSERT INTO setting (key, value, description)
SELECT 'auto_run.switch', COALESCE((SELECT value FROM setting WHERE key = 'first_score.auto'), 'ON'),
       'ON: Carmen starts runs by itself (FIRST_SCORE, AGREEMENT_COMPLETED). OFF: it starts none, and they wait until this is ON again. A person''s runs and a service token''s are not stopped';
INSERT INTO setting (key, value, description)
SELECT 'auto_run.daily_cap', COALESCE((SELECT value FROM setting WHERE key = 'first_score.daily_cap'), '25'),
       'Most research runs that Carmen and service tokens start in a day, from 00:00 UTC. Each one is a paid research run and a paid scoring run. The rest wait';
INSERT INTO setting (key, value, description)
SELECT 'auto_run.per_run', COALESCE((SELECT value FROM setting WHERE key = 'first_score.per_run'), '5'),
       'Most research runs that one scheduler run, one import, or one service token request starts; the rest wait for the next';

-- ============================================================================================================
-- Properties (spec 126)
-- ============================================================================================================

INSERT INTO srt (domain, code, label, description, sort_order) VALUES
  ('PROPERTY_KIND', 'DOMAIN', 'Domain', 'A registrable domain, such as acme.com', 1),
  ('PROPERTY_KIND', 'SUBDOMAIN', 'Subdomain', 'A name under a registrable domain of the same company, such as shop.acme.com', 2),
  ('PROPERTY_KIND', 'HOSTED', 'Hosted site', 'A site on a hosting platform, such as acme.myshopify.com', 3),
  ('PROPERTY_KIND', 'SHARED_PAGE', 'Shared page', 'A page on a shared host, such as facebook.com/acme; it has no domain', 4);
-- The stages of a property are the stages a company has today; COMPANY_STAGE goes in Part 3.
INSERT INTO srt (domain, code, label, description, sort_order, active)
SELECT 'PROPERTY_STAGE', code, label, description, sort_order, active FROM srt WHERE domain = 'COMPANY_STAGE';

-- A company has zero or more properties, and everything about a site is about its property (spec 126, FR-001).
-- The three hand-off columns work as those of company (specs/111-stage-history/spec.md): stages.set_stage fills
-- them, the triggers write the history and empty them.
CREATE TABLE property (
    id                  TEXT PRIMARY KEY CHECK (id = lower(id)),
    company_id          TEXT NOT NULL REFERENCES company(id) ON DELETE CASCADE,
    website             TEXT,
    domain              TEXT CHECK (domain = lower(domain)),
    kind                TEXT NOT NULL,  -- SRT domain: PROPERTY_KIND
    stage               TEXT NOT NULL DEFAULT 'LEAD',  -- SRT domain: PROPERTY_STAGE
    disqualified_reason TEXT CHECK (length(disqualified_reason) <= 2000),
    is_primary          INTEGER NOT NULL DEFAULT 0 CHECK (is_primary IN (0,1)),
    fit_score           INTEGER CHECK (fit_score BETWEEN 0 AND 100),
    need_score          INTEGER CHECK (need_score BETWEEN 0 AND 100),
    confidence          INTEGER CHECK (confidence BETWEEN 0 AND 100),
    recommendation      TEXT,  -- SRT domain: RECOMMENDATION
    lead_service_id     TEXT REFERENCES service(id),
    scored_at           TEXT,
    score_token         TEXT,
    logo_website        TEXT,
    logo_at             TEXT,
    logo_key            TEXT,
    stage_change_source TEXT,
    stage_changed_by    TEXT REFERENCES app_user(id),
    stage_change_reason TEXT CHECK (length(stage_change_reason) <= 2000),
    created_by          TEXT REFERENCES app_user(id),
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    CHECK (website IS NOT NULL OR domain IS NOT NULL),
    CHECK ((kind = 'SHARED_PAGE') = (domain IS NULL))
);
CREATE INDEX property_company_id_idx ON property(company_id);
CREATE UNIQUE INDEX property_domain_uq ON property(domain);
CREATE UNIQUE INDEX property_website_shared_uq ON property(website) WHERE kind = 'SHARED_PAGE';
CREATE UNIQUE INDEX property_company_id_primary_uq ON property(company_id) WHERE is_primary = 1;

-- A host that a person removed from a company: automation never adds it to that company again (decision 9).
CREATE TABLE property_removed (
    company_id  TEXT NOT NULL REFERENCES company(id) ON DELETE CASCADE,
    host        TEXT NOT NULL CHECK (host = lower(host)),
    removed_by  TEXT REFERENCES app_user(id),
    removed_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    PRIMARY KEY (company_id, host)
);

-- The stage history of a property, as company_stage_history is of a company today (specs/111-stage-history/spec.md).
CREATE TABLE property_stage_history (
    id              TEXT PRIMARY KEY CHECK (id = lower(id)),
    property_id     TEXT NOT NULL REFERENCES property(id) ON DELETE CASCADE,
    -- Copies of property.stage. They carry no SRT check of their own: a stage that is retired later must not stop a
    -- property from leaving it.
    from_stage      TEXT,
    to_stage        TEXT NOT NULL,
    source          TEXT NOT NULL CHECK (source IN ('PERSON', 'AUTOMATIC')),
    changed_by      TEXT REFERENCES app_user(id),
    reason          TEXT CHECK (length(reason) <= 2000),
    recommendation  TEXT,
    fit_score       INTEGER,
    need_score      INTEGER,
    lead_service_id TEXT REFERENCES service(id),
    changed_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    CHECK (source = 'PERSON' OR changed_by IS NULL)
);
CREATE INDEX property_stage_history_property_id_changed_at_idx ON property_stage_history(property_id, changed_at);
CREATE INDEX property_stage_history_changed_at_idx ON property_stage_history(changed_at);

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

CREATE TRIGGER property_stage_history_no_update BEFORE UPDATE ON property_stage_history
BEGIN
    SELECT RAISE(ABORT, 'property_stage_history is append-only: a row is never changed');
END;

CREATE TRIGGER property_stage_history_no_delete BEFORE DELETE ON property_stage_history
WHEN EXISTS (SELECT 1 FROM property WHERE id = OLD.property_id)
BEGIN
    SELECT RAISE(ABORT, 'property_stage_history is append-only: a row goes only with its property');
END;

-- The scores of one property for each service and each offering. score_writes alone writes them, under the
-- property's score_token. company_service and company_offering hold the company's combined scores (decision 6).
CREATE TABLE property_service (
    property_id    TEXT NOT NULL REFERENCES property(id) ON DELETE CASCADE,
    service_id     TEXT NOT NULL REFERENCES service(id),
    fit_score      INTEGER CHECK (fit_score BETWEEN 0 AND 100),
    need_score     INTEGER CHECK (need_score BETWEEN 0 AND 100),
    confidence     INTEGER CHECK (confidence BETWEEN 0 AND 100),
    recommendation TEXT,  -- SRT domain: RECOMMENDATION
    PRIMARY KEY (property_id, service_id)
);
CREATE TABLE property_offering (
    property_id TEXT NOT NULL REFERENCES property(id) ON DELETE CASCADE,
    offering_id TEXT NOT NULL REFERENCES service_offering(id),
    need_score  INTEGER NOT NULL CHECK (need_score BETWEEN 0 AND 100),
    confidence  INTEGER NOT NULL CHECK (confidence BETWEEN 0 AND 100),
    PRIMARY KEY (property_id, offering_id)
);

-- Everything about a site names its property (spec 126, FR-004). The column takes none until Part 2 writes it; Part 3
-- removes company_id from these tables where the property names the company. Until then a trigger holds that the
-- property is one of the row's company.
ALTER TABLE deal ADD COLUMN property_id TEXT REFERENCES property(id) ON DELETE RESTRICT;
ALTER TABLE agreement ADD COLUMN property_id TEXT REFERENCES property(id) ON DELETE RESTRICT;
ALTER TABLE ai_run ADD COLUMN property_id TEXT REFERENCES property(id) ON DELETE CASCADE;
ALTER TABLE enrichment_fact ADD COLUMN property_id TEXT REFERENCES property(id) ON DELETE CASCADE;
ALTER TABLE fact_cleared ADD COLUMN property_id TEXT REFERENCES property(id) ON DELETE CASCADE;
ALTER TABLE rubric_answer ADD COLUMN property_id TEXT REFERENCES property(id) ON DELETE CASCADE;
ALTER TABLE rubric_cleared ADD COLUMN property_id TEXT REFERENCES property(id) ON DELETE CASCADE;
ALTER TABLE uptime_check ADD COLUMN property_id TEXT REFERENCES property(id) ON DELETE CASCADE;
CREATE INDEX deal_property_id_idx ON deal(property_id);
CREATE INDEX agreement_property_id_idx ON agreement(property_id);
CREATE INDEX ai_run_property_id_idx ON ai_run(property_id);
CREATE INDEX enrichment_fact_property_id_idx ON enrichment_fact(property_id);
CREATE INDEX fact_cleared_property_id_idx ON fact_cleared(property_id);
CREATE INDEX rubric_answer_property_id_idx ON rubric_answer(property_id);
CREATE INDEX rubric_cleared_property_id_idx ON rubric_cleared(property_id);
CREATE INDEX uptime_check_property_id_idx ON uptime_check(property_id);
CREATE UNIQUE INDEX rubric_answer_property_id_criterion_id_uq ON rubric_answer(property_id, criterion_id);
CREATE UNIQUE INDEX rubric_cleared_property_id_criterion_id_uq ON rubric_cleared(property_id, criterion_id);
CREATE UNIQUE INDEX fact_cleared_property_id_key_uq ON fact_cleared(property_id, key);
CREATE UNIQUE INDEX ai_run_property_id_first_uq ON ai_run(property_id) WHERE run_trigger = 'FIRST_SCORE' AND kind = 'RESEARCH';

CREATE TRIGGER deal_property_company_ins BEFORE INSERT ON deal
WHEN NEW.property_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM property p WHERE p.id = NEW.property_id AND p.company_id = NEW.company_id)
BEGIN
    SELECT RAISE(ABORT, 'deal.property_id names a property of another company');
END;

CREATE TRIGGER deal_property_company_upd BEFORE UPDATE OF property_id, company_id ON deal
WHEN NEW.property_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM property p WHERE p.id = NEW.property_id AND p.company_id = NEW.company_id)
BEGIN
    SELECT RAISE(ABORT, 'deal.property_id names a property of another company');
END;

CREATE TRIGGER agreement_property_company_ins BEFORE INSERT ON agreement
WHEN NEW.property_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM property p WHERE p.id = NEW.property_id AND p.company_id = NEW.company_id)
BEGIN
    SELECT RAISE(ABORT, 'agreement.property_id names a property of another company');
END;

CREATE TRIGGER agreement_property_company_upd BEFORE UPDATE OF property_id, company_id ON agreement
WHEN NEW.property_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM property p WHERE p.id = NEW.property_id AND p.company_id = NEW.company_id)
BEGIN
    SELECT RAISE(ABORT, 'agreement.property_id names a property of another company');
END;

CREATE TRIGGER ai_run_property_company_ins BEFORE INSERT ON ai_run
WHEN NEW.property_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM property p WHERE p.id = NEW.property_id AND p.company_id = NEW.company_id)
BEGIN
    SELECT RAISE(ABORT, 'ai_run.property_id names a property of another company');
END;

CREATE TRIGGER ai_run_property_company_upd BEFORE UPDATE OF property_id, company_id ON ai_run
WHEN NEW.property_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM property p WHERE p.id = NEW.property_id AND p.company_id = NEW.company_id)
BEGIN
    SELECT RAISE(ABORT, 'ai_run.property_id names a property of another company');
END;

CREATE TRIGGER enrichment_fact_property_company_ins BEFORE INSERT ON enrichment_fact
WHEN NEW.property_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM property p WHERE p.id = NEW.property_id AND p.company_id = NEW.company_id)
BEGIN
    SELECT RAISE(ABORT, 'enrichment_fact.property_id names a property of another company');
END;

CREATE TRIGGER enrichment_fact_property_company_upd BEFORE UPDATE OF property_id, company_id ON enrichment_fact
WHEN NEW.property_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM property p WHERE p.id = NEW.property_id AND p.company_id = NEW.company_id)
BEGIN
    SELECT RAISE(ABORT, 'enrichment_fact.property_id names a property of another company');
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

CREATE TRIGGER uptime_check_property_company_ins BEFORE INSERT ON uptime_check
WHEN NEW.property_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM property p WHERE p.id = NEW.property_id AND p.company_id = NEW.company_id)
BEGIN
    SELECT RAISE(ABORT, 'uptime_check.property_id names a property of another company');
END;

CREATE TRIGGER uptime_check_property_company_upd BEFORE UPDATE OF property_id, company_id ON uptime_check
WHEN NEW.property_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM property p WHERE p.id = NEW.property_id AND p.company_id = NEW.company_id)
BEGIN
    SELECT RAISE(ABORT, 'uptime_check.property_id names a property of another company');
END;

-- The test data on the preview, and whatever a company holds today, goes to the company's first property: every
-- company with a website or a domain gets one, primary, with its stage, scores, and logo. The kind is DOMAIN for a
-- domain and SHARED_PAGE without one; this SQL cannot read the Public Suffix List, and the data is test data.
INSERT INTO property (id, company_id, website, domain, kind, stage, disqualified_reason, is_primary, fit_score, need_score,
                      confidence, recommendation, lead_service_id, scored_at, score_token, logo_website, logo_at, logo_key, created_at, updated_at)
SELECT lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), c.id, c.website, c.domain, CASE WHEN c.domain IS NULL THEN 'SHARED_PAGE' ELSE 'DOMAIN' END, c.stage,
       c.disqualified_reason, 1, c.fit_score, c.need_score, c.confidence, c.recommendation, c.lead_service_id, c.scored_at,
       c.score_token, c.logo_website, c.logo_at, c.logo_key, c.created_at, c.updated_at
  FROM company c
 WHERE (c.website IS NOT NULL OR c.domain IS NOT NULL)
   AND (c.domain IS NULL OR c.id = (SELECT MIN(d.id) FROM company d WHERE d.domain = c.domain))
   AND (c.domain IS NOT NULL OR c.id = (SELECT MIN(d.id) FROM company d WHERE d.domain IS NULL AND d.website = c.website));
INSERT INTO property_service (property_id, service_id, fit_score, need_score, confidence, recommendation)
SELECT p.id, s.service_id, s.fit_score, s.need_score, s.confidence, s.recommendation
  FROM company_service s JOIN property p ON p.company_id = s.company_id AND p.is_primary = 1;
INSERT INTO property_offering (property_id, offering_id, need_score, confidence)
SELECT p.id, o.offering_id, o.need_score, o.confidence
  FROM company_offering o JOIN property p ON p.company_id = o.company_id AND p.is_primary = 1;
UPDATE deal SET property_id = (SELECT p.id FROM property p WHERE p.company_id = deal.company_id AND p.is_primary = 1) WHERE property_id IS NULL;
UPDATE agreement SET property_id = (SELECT p.id FROM property p WHERE p.company_id = agreement.company_id AND p.is_primary = 1) WHERE property_id IS NULL;
UPDATE ai_run SET property_id = (SELECT p.id FROM property p WHERE p.company_id = ai_run.company_id AND p.is_primary = 1) WHERE property_id IS NULL;
UPDATE enrichment_fact SET property_id = (SELECT p.id FROM property p WHERE p.company_id = enrichment_fact.company_id AND p.is_primary = 1) WHERE property_id IS NULL;
UPDATE fact_cleared SET property_id = (SELECT p.id FROM property p WHERE p.company_id = fact_cleared.company_id AND p.is_primary = 1) WHERE property_id IS NULL;
UPDATE rubric_answer SET property_id = (SELECT p.id FROM property p WHERE p.company_id = rubric_answer.company_id AND p.is_primary = 1) WHERE property_id IS NULL;
UPDATE rubric_cleared SET property_id = (SELECT p.id FROM property p WHERE p.company_id = rubric_cleared.company_id AND p.is_primary = 1) WHERE property_id IS NULL;
UPDATE uptime_check SET property_id = (SELECT p.id FROM property p WHERE p.company_id = uptime_check.company_id AND p.is_primary = 1) WHERE property_id IS NULL;

-- ---------------------------------------------------------------------------
-- SRT enforcement triggers (generated by tools/build_schema.py from the
-- "-- SRT domain:" comments in this file; never edit by hand).
-- ---------------------------------------------------------------------------

CREATE TRIGGER srt_screen_rule_purpose_ins BEFORE INSERT ON screen_rule
WHEN NEW.purpose IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='SCREEN_PURPOSE' AND code=NEW.purpose AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: screen_rule.purpose value ' || quote(NEW.purpose) || ' is not in SCREEN_PURPOSE'); END;
CREATE TRIGGER srt_screen_rule_purpose_upd BEFORE UPDATE OF purpose ON screen_rule
WHEN NEW.purpose IS NOT NULL AND NEW.purpose IS NOT OLD.purpose AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='SCREEN_PURPOSE' AND code=NEW.purpose AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: screen_rule.purpose value ' || quote(NEW.purpose) || ' is not in SCREEN_PURPOSE'); END;

CREATE TRIGGER srt_screen_rule_subject_ins BEFORE INSERT ON screen_rule
WHEN NEW.subject IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='SCREEN_SUBJECT' AND code=NEW.subject AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: screen_rule.subject value ' || quote(NEW.subject) || ' is not in SCREEN_SUBJECT'); END;
CREATE TRIGGER srt_screen_rule_subject_upd BEFORE UPDATE OF subject ON screen_rule
WHEN NEW.subject IS NOT NULL AND NEW.subject IS NOT OLD.subject AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='SCREEN_SUBJECT' AND code=NEW.subject AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: screen_rule.subject value ' || quote(NEW.subject) || ' is not in SCREEN_SUBJECT'); END;

CREATE TRIGGER srt_screen_rule_match_type_ins BEFORE INSERT ON screen_rule
WHEN NEW.match_type IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='SCREEN_MATCH' AND code=NEW.match_type AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: screen_rule.match_type value ' || quote(NEW.match_type) || ' is not in SCREEN_MATCH'); END;
CREATE TRIGGER srt_screen_rule_match_type_upd BEFORE UPDATE OF match_type ON screen_rule
WHEN NEW.match_type IS NOT NULL AND NEW.match_type IS NOT OLD.match_type AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='SCREEN_MATCH' AND code=NEW.match_type AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: screen_rule.match_type value ' || quote(NEW.match_type) || ' is not in SCREEN_MATCH'); END;

CREATE TRIGGER srt_screen_rule_effect_ins BEFORE INSERT ON screen_rule
WHEN NEW.effect IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='SCREEN_EFFECT' AND code=NEW.effect AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: screen_rule.effect value ' || quote(NEW.effect) || ' is not in SCREEN_EFFECT'); END;
CREATE TRIGGER srt_screen_rule_effect_upd BEFORE UPDATE OF effect ON screen_rule
WHEN NEW.effect IS NOT NULL AND NEW.effect IS NOT OLD.effect AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='SCREEN_EFFECT' AND code=NEW.effect AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: screen_rule.effect value ' || quote(NEW.effect) || ' is not in SCREEN_EFFECT'); END;

CREATE TRIGGER srt_ai_run_run_trigger_ins BEFORE INSERT ON ai_run
WHEN NEW.run_trigger IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RUN_TRIGGER' AND code=NEW.run_trigger AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: ai_run.run_trigger value ' || quote(NEW.run_trigger) || ' is not in RUN_TRIGGER'); END;
CREATE TRIGGER srt_ai_run_run_trigger_upd BEFORE UPDATE OF run_trigger ON ai_run
WHEN NEW.run_trigger IS NOT NULL AND NEW.run_trigger IS NOT OLD.run_trigger AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RUN_TRIGGER' AND code=NEW.run_trigger AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: ai_run.run_trigger value ' || quote(NEW.run_trigger) || ' is not in RUN_TRIGGER'); END;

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

CREATE TRIGGER srt_property_service_recommendation_ins BEFORE INSERT ON property_service
WHEN NEW.recommendation IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RECOMMENDATION' AND code=NEW.recommendation AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: property_service.recommendation value ' || quote(NEW.recommendation) || ' is not in RECOMMENDATION'); END;
CREATE TRIGGER srt_property_service_recommendation_upd BEFORE UPDATE OF recommendation ON property_service
WHEN NEW.recommendation IS NOT NULL AND NEW.recommendation IS NOT OLD.recommendation AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RECOMMENDATION' AND code=NEW.recommendation AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: property_service.recommendation value ' || quote(NEW.recommendation) || ' is not in RECOMMENDATION'); END;
