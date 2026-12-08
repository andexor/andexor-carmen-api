-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: agreement_checks.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- #311, specs/115-audit7/spec.md FR-016, specs/024-renewal-policy/spec.md. A rule about one row of
-- agreement is a CHECK of the table: the termination date (which replaces the two triggers of 0066)
-- and what an active agreement needs. SQLite adds a CHECK only by making the table again.
-- Dropping the table would delete the rows of agreement_service and empty agreement_id in document,
-- task, and notification, so both are put aside first and restored after. The task triggers name
-- agreement and are made again too.
-- Unused since #306: a termination date on an agreement that is not terminated

PRAGMA defer_foreign_keys = ON;

DROP TRIGGER task_links_ins;
DROP TRIGGER task_links_upd;
CREATE TABLE agreement_before AS SELECT * FROM agreement;
CREATE TABLE agreement_service_before AS SELECT * FROM agreement_service;
CREATE TABLE document_before AS SELECT id, agreement_id FROM document WHERE agreement_id IS NOT NULL;
CREATE TABLE task_before AS SELECT id, agreement_id FROM task WHERE agreement_id IS NOT NULL;
CREATE TABLE notification_before AS SELECT id, agreement_id FROM notification WHERE agreement_id IS NOT NULL;
DELETE FROM agreement_service;
UPDATE document SET agreement_id = NULL WHERE agreement_id IS NOT NULL;
UPDATE task SET agreement_id = NULL WHERE agreement_id IS NOT NULL;
UPDATE notification SET agreement_id = NULL WHERE agreement_id IS NOT NULL;
UPDATE agreement SET parent_agreement_id = NULL WHERE parent_agreement_id IS NOT NULL;  -- RESTRICT is not deferred
DROP TABLE agreement;  -- its indexes and triggers go with it; the SRT triggers are generated again below

CREATE TABLE agreement (
    id                  TEXT PRIMARY KEY CHECK (id = lower(id)),
    company_id          TEXT NOT NULL REFERENCES company(id) ON DELETE RESTRICT,
    deal_id             TEXT REFERENCES deal(id) ON DELETE SET NULL,
    parent_agreement_id TEXT REFERENCES agreement(id) ON DELETE RESTRICT,
    type                TEXT NOT NULL,  -- SRT domain: AGREEMENT_TYPE
    title               TEXT,
    status              TEXT NOT NULL DEFAULT 'DRAFT',  -- SRT domain: AGREEMENT_STATUS
    engagement_model    TEXT,  -- SRT domain: ENGAGEMENT_MODEL
    amount_cents        INTEGER CHECK (amount_cents >= 0),
    amount_period       TEXT,  -- SRT domain: AMOUNT_PERIOD
    setup_fee_cents     INTEGER CHECK (setup_fee_cents >= 0),
    performance_terms   TEXT,                -- how results are measured and paid
    currency            TEXT NOT NULL DEFAULT 'USD',
    signed_date         TEXT,
    effective_date      TEXT,
    end_date            TEXT,
    renewal_notice_days INTEGER CHECK (renewal_notice_days >= 0),
    terminated_at       TEXT,
    notes               TEXT,
    owner_id            TEXT REFERENCES app_user(id),
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    renewal_policy      TEXT,  -- SRT domain: RENEWAL_POLICY
    end_basis           TEXT,  -- SRT domain: END_BASIS
    end_basis_reason    TEXT,
    term_months         INTEGER CHECK (term_months > 0),
    proposals_started_at TEXT,
    renewal_day         INTEGER CHECK (renewal_day BETWEEN 1 AND 31),
    pipeline_test       INTEGER NOT NULL DEFAULT 0 CHECK (pipeline_test IN (0, 1)),
    proposals_chosen    TEXT,
    proposals_chosen_at TEXT,
    proposals_due_at    TEXT,
    CHECK (parent_agreement_id IS NULL OR parent_agreement_id <> id),
    CHECK (terminated_at IS NULL OR status = 'TERMINATED'),
    -- The rules of records.renewal_problem. IS NOT, so that an empty value never passes by being unknown.
    CHECK (status <> 'ACTIVE' OR (renewal_policy IS NOT NULL AND end_basis IS NOT NULL)),
    CHECK (status <> 'ACTIVE' OR end_basis IS NOT 'INTERNAL_DECISION' OR trim(coalesce(end_basis_reason, '')) <> ''),
    CHECK (status <> 'ACTIVE' OR renewal_policy IS NOT 'AUTO_RENEW' OR end_date IS NULL),
    CHECK (status <> 'ACTIVE' OR renewal_policy IS NOT 'APPROVAL' OR (end_date IS NOT NULL AND term_months IS NOT NULL))
);
INSERT INTO agreement (
    id, company_id, deal_id, parent_agreement_id, type, title,
    status, engagement_model, amount_cents, amount_period, setup_fee_cents, performance_terms,
    currency, signed_date, effective_date, end_date, renewal_notice_days, terminated_at,
    notes, owner_id, created_at, updated_at, renewal_policy, end_basis,
    end_basis_reason, term_months, proposals_started_at, renewal_day, pipeline_test, proposals_chosen,
    proposals_chosen_at, proposals_due_at)
SELECT
    id, company_id, deal_id, parent_agreement_id, type, title,
    status, engagement_model, amount_cents, amount_period, setup_fee_cents, performance_terms,
    currency, signed_date, effective_date, end_date, renewal_notice_days, terminated_at,
    notes, owner_id, created_at, updated_at, renewal_policy, end_basis,
    end_basis_reason, term_months, proposals_started_at, renewal_day, pipeline_test, proposals_chosen,
    proposals_chosen_at, proposals_due_at
FROM agreement_before;

INSERT INTO agreement_service SELECT * FROM agreement_service_before;
UPDATE document SET agreement_id = b.agreement_id FROM document_before b WHERE b.id = document.id;
UPDATE task SET agreement_id = b.agreement_id FROM task_before b WHERE b.id = task.id;
UPDATE notification SET agreement_id = b.agreement_id FROM notification_before b WHERE b.id = notification.id;
DROP TABLE agreement_before;
DROP TABLE agreement_service_before;
DROP TABLE document_before;
DROP TABLE task_before;
DROP TABLE notification_before;

CREATE INDEX agreement_company_id_idx ON agreement(company_id);
CREATE INDEX agreement_status_end_date_idx ON agreement(status, end_date);
CREATE INDEX agreement_parent_agreement_id_idx ON agreement(parent_agreement_id);

CREATE TRIGGER agreement_parent_cycle
BEFORE UPDATE OF parent_agreement_id ON agreement
WHEN NEW.parent_agreement_id IS NOT NULL
 AND EXISTS (
     WITH RECURSIVE above (id) AS (
         SELECT NEW.parent_agreement_id
         UNION
         SELECT a.parent_agreement_id FROM agreement a JOIN above ON a.id = above.id WHERE a.parent_agreement_id IS NOT NULL
     )
     SELECT 1 FROM above WHERE id = NEW.id
 )
BEGIN
    SELECT RAISE(ABORT, 'CHECK constraint failed: agreement parents form a circle');
END;

CREATE TRIGGER task_links_ins BEFORE INSERT ON task
WHEN (NEW.deal_id IS NOT NULL
      AND NEW.company_id IS NOT (SELECT company_id FROM deal WHERE id = NEW.deal_id))
  OR (NEW.agreement_id IS NOT NULL
      AND NEW.company_id IS NOT (SELECT company_id FROM agreement WHERE id = NEW.agreement_id))
BEGIN SELECT RAISE(ABORT, 'task link outside its company'); END;

CREATE TRIGGER task_links_upd BEFORE UPDATE OF company_id, deal_id, agreement_id ON task
WHEN (NEW.deal_id IS NOT NULL
      AND NEW.company_id IS NOT (SELECT company_id FROM deal WHERE id = NEW.deal_id))
  OR (NEW.agreement_id IS NOT NULL
      AND NEW.company_id IS NOT (SELECT company_id FROM agreement WHERE id = NEW.agreement_id))
BEGIN SELECT RAISE(ABORT, 'task link outside its company'); END;

-- ---------------------------------------------------------------------------
-- SRT enforcement triggers (generated by tools/build_schema.py from the
-- "-- SRT domain:" comments in this file; never edit by hand).
-- ---------------------------------------------------------------------------

CREATE TRIGGER srt_agreement_type_ins BEFORE INSERT ON agreement
WHEN NEW.type IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='AGREEMENT_TYPE' AND code=NEW.type AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: agreement.type value ' || quote(NEW.type) || ' is not in AGREEMENT_TYPE'); END;
CREATE TRIGGER srt_agreement_type_upd BEFORE UPDATE OF type ON agreement
WHEN NEW.type IS NOT NULL AND NEW.type IS NOT OLD.type AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='AGREEMENT_TYPE' AND code=NEW.type AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: agreement.type value ' || quote(NEW.type) || ' is not in AGREEMENT_TYPE'); END;

CREATE TRIGGER srt_agreement_status_ins BEFORE INSERT ON agreement
WHEN NEW.status IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='AGREEMENT_STATUS' AND code=NEW.status AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: agreement.status value ' || quote(NEW.status) || ' is not in AGREEMENT_STATUS'); END;
CREATE TRIGGER srt_agreement_status_upd BEFORE UPDATE OF status ON agreement
WHEN NEW.status IS NOT NULL AND NEW.status IS NOT OLD.status AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='AGREEMENT_STATUS' AND code=NEW.status AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: agreement.status value ' || quote(NEW.status) || ' is not in AGREEMENT_STATUS'); END;

CREATE TRIGGER srt_agreement_engagement_model_ins BEFORE INSERT ON agreement
WHEN NEW.engagement_model IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='ENGAGEMENT_MODEL' AND code=NEW.engagement_model AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: agreement.engagement_model value ' || quote(NEW.engagement_model) || ' is not in ENGAGEMENT_MODEL'); END;
CREATE TRIGGER srt_agreement_engagement_model_upd BEFORE UPDATE OF engagement_model ON agreement
WHEN NEW.engagement_model IS NOT NULL AND NEW.engagement_model IS NOT OLD.engagement_model AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='ENGAGEMENT_MODEL' AND code=NEW.engagement_model AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: agreement.engagement_model value ' || quote(NEW.engagement_model) || ' is not in ENGAGEMENT_MODEL'); END;

CREATE TRIGGER srt_agreement_amount_period_ins BEFORE INSERT ON agreement
WHEN NEW.amount_period IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='AMOUNT_PERIOD' AND code=NEW.amount_period AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: agreement.amount_period value ' || quote(NEW.amount_period) || ' is not in AMOUNT_PERIOD'); END;
CREATE TRIGGER srt_agreement_amount_period_upd BEFORE UPDATE OF amount_period ON agreement
WHEN NEW.amount_period IS NOT NULL AND NEW.amount_period IS NOT OLD.amount_period AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='AMOUNT_PERIOD' AND code=NEW.amount_period AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: agreement.amount_period value ' || quote(NEW.amount_period) || ' is not in AMOUNT_PERIOD'); END;

CREATE TRIGGER srt_agreement_renewal_policy_ins BEFORE INSERT ON agreement
WHEN NEW.renewal_policy IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RENEWAL_POLICY' AND code=NEW.renewal_policy AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: agreement.renewal_policy value ' || quote(NEW.renewal_policy) || ' is not in RENEWAL_POLICY'); END;
CREATE TRIGGER srt_agreement_renewal_policy_upd BEFORE UPDATE OF renewal_policy ON agreement
WHEN NEW.renewal_policy IS NOT NULL AND NEW.renewal_policy IS NOT OLD.renewal_policy AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RENEWAL_POLICY' AND code=NEW.renewal_policy AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: agreement.renewal_policy value ' || quote(NEW.renewal_policy) || ' is not in RENEWAL_POLICY'); END;

CREATE TRIGGER srt_agreement_end_basis_ins BEFORE INSERT ON agreement
WHEN NEW.end_basis IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='END_BASIS' AND code=NEW.end_basis AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: agreement.end_basis value ' || quote(NEW.end_basis) || ' is not in END_BASIS'); END;
CREATE TRIGGER srt_agreement_end_basis_upd BEFORE UPDATE OF end_basis ON agreement
WHEN NEW.end_basis IS NOT NULL AND NEW.end_basis IS NOT OLD.end_basis AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='END_BASIS' AND code=NEW.end_basis AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: agreement.end_basis value ' || quote(NEW.end_basis) || ' is not in END_BASIS'); END;
