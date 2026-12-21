-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: every_company_has_a_property.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- Part 3 of specs/125-run-rules/spec.md and specs/126-properties/spec.md, in one pull request with its code, as Ed
-- decided on 2026-12-21:
--   * Every company has a primary property, always. A company with no website has one of the kind NO_WEBSITE, which
--     its website fills later (decision 28).
--   * What is a property's names its property alone: deal, agreement, ai_run, enrichment_fact, fact_cleared,
--     rubric_answer, rubric_cleared, and uptime_check lose company_id, and property_id is required (decision 27).
--   * The columns of company that moved to property (website, domain, stage, disqualified_reason, logo_*, and the
--     hand-off columns of a stage change), company_stage_history, property_removed, property.score_token,
--     ai_run.by_first_score and ai_run.by_proposals, the settings first_score.* and company.shared_hosts, and the SRT
--     domain COMPANY_STAGE are removed. A run without run_trigger is refused.
-- The tables are made again with no rows: Ed chose (2026-12-21) to empty both databases first, as for migration 0084
-- (MANUAL-TASKS.md). A database that still holds a company stops here, and nothing is changed.
CREATE TABLE every_company_has_a_property_guard (companies INTEGER CHECK (companies = 0));
INSERT INTO every_company_has_a_property_guard SELECT COUNT(*) FROM company;
DROP TABLE every_company_has_a_property_guard;

PRAGMA defer_foreign_keys = ON;

INSERT INTO srt (domain, code, label, description, sort_order) VALUES
  ('PROPERTY_KIND', 'NO_WEBSITE', 'No website', 'The property of a business whose website is not known yet; the website fills it later', 5);

-- Unused since #352: company.stage and company_stage_history, no longer written (a stage is a property's).
-- Unused since #367: company.logo_website, logo_at, and logo_key (a company shows its primary property's logo).
-- Unused since #350: ai_run.by_first_score and ai_run.by_proposals (ai_run.run_trigger says what started a run).
-- Unused since #364: property_removed (property_not_related took its place in migration 0084).
-- Unused since #352: property.score_token (one company mark guards every score of the company).
-- Unused since this pull request: company.website, company.domain, company.disqualified_reason, and company_id on the
-- eight tables of a property, which the code of this pull request no longer reads.
DROP TRIGGER company_stage_handoff_unused;
DROP TRIGGER company_stage_history_change;
DROP TRIGGER company_stage_history_first;
DROP TRIGGER property_stage_history_first;
DROP TRIGGER property_stage_history_change;
DROP TRIGGER property_stage_handoff_unused;
DROP TRIGGER property_ownership_history_first;
DROP TRIGGER property_ownership_history_change;
DROP TRIGGER property_ownership_history_hold;
DROP TRIGGER property_ownership_handoff_unused;
DROP TRIGGER task_links_ins;
DROP TRIGGER task_links_upd;
-- SQLite compiles the implicit delete of a dropped table with every table that its foreign keys reach, so a table goes
-- only while each table that refers to it still finds all its other parents. The tables that refer to two of the
-- tables made again (company_service, company_offering, ownership_conflict, task, document, activity) are made again
-- too, unchanged, and go first with qna; then deal and agreement, whose children refer to company; then the rest,
-- property after every table that refers to it.
DROP TABLE company_service;
DROP TABLE company_offering;
DROP TABLE ownership_conflict;
DROP TABLE task;
DROP TABLE document;
DROP TABLE activity;
DROP TABLE qna;
DROP TABLE deal;
DROP TABLE agreement;
DROP TABLE company;
DROP TABLE ai_run;
DROP TABLE enrichment_fact;
DROP TABLE fact_cleared;
DROP TABLE rubric_answer;
DROP TABLE rubric_cleared;
DROP TABLE uptime_check;
DROP TABLE property;
DROP TABLE company_stage_history;
DROP TABLE property_removed;
DELETE FROM setting WHERE key IN ('first_score.auto', 'first_score.blocked_names', 'first_score.daily_cap', 'first_score.per_run', 'company.shared_hosts');
DELETE FROM srt WHERE domain = 'COMPANY_STAGE';

-- A company: who the business is. Its sites, and its stage, are its properties' (specs/126-properties/spec.md); the
-- scores here are the company's combined scores (decision 6), under the company's mark score_token.
CREATE TABLE company (
    id                         TEXT PRIMARY KEY CHECK (id = lower(id)),
    name                       TEXT,
    source                     TEXT NOT NULL DEFAULT 'MANUAL',  -- SRT domain: LEAD_SOURCE
    source_ref                 TEXT,                                 -- e.g. contact_us row id, Grass Spider id
    import_batch_id            TEXT REFERENCES import_batch(id),
    phone                      TEXT,
    email                      TEXT,
    street                     TEXT,
    city                       TEXT,
    region                     TEXT,
    postal_code                TEXT,
    country                    TEXT,
    industry                   TEXT,
    naics_code                 TEXT,
    employee_count             INTEGER,
    meeting_mode               TEXT,  -- SRT domain: MEETING_MODE
    summary                    TEXT,
    fit_score                  INTEGER CHECK (fit_score BETWEEN 0 AND 100),
    need_score                 INTEGER CHECK (need_score BETWEEN 0 AND 100),
    confidence                 INTEGER CHECK (confidence BETWEEN 0 AND 100),
    recommendation             TEXT,  -- SRT domain: RECOMMENDATION
    lead_service_id            TEXT REFERENCES service(id),
    scored_at                  TEXT,
    score_token                TEXT,
    owner_id                   TEXT REFERENCES app_user(id),
    geographic_scale           TEXT NOT NULL DEFAULT 'UNKNOWN',  -- SRT domain: GEOGRAPHIC_SCALE
    geographic_scale_by_person INTEGER NOT NULL DEFAULT 0 CHECK (geographic_scale_by_person IN (0, 1)),
    pipeline_test              INTEGER NOT NULL DEFAULT 0 CHECK (pipeline_test IN (0, 1)),
    created_at                 TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at                 TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    archived_at                TEXT
);
CREATE INDEX company_fit_score_need_score_idx ON company(fit_score, need_score);
CREATE INDEX company_name_idx ON company(name);
-- One company for a lead of a source: its website, when it has one, is held by property_domain_uq.
CREATE UNIQUE INDEX company_source_source_ref_active_uq ON company(source, source_ref) WHERE source_ref IS NOT NULL AND archived_at IS NULL;

-- A property: one site of a company, or, of kind NO_WEBSITE, the place of a company whose website is not known yet.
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
    logo_website            TEXT,
    logo_at                 TEXT,
    logo_key                TEXT,
    stage_change_source     TEXT,  -- SRT domain: STAGE_CHANGE_SOURCE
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
    -- A property of kind NO_WEBSITE has neither a website nor a domain; every other has a website, and a domain unless
    -- it is a platform page.
    CHECK ((kind = 'NO_WEBSITE') = (website IS NULL)),
    CHECK ((kind IN ('PLATFORM_PAGE', 'NO_WEBSITE')) = (domain IS NULL))
);
CREATE INDEX property_company_id_idx ON property(company_id);
CREATE UNIQUE INDEX property_domain_uq ON property(domain);
CREATE UNIQUE INDEX property_website_page_uq ON property(website) WHERE kind = 'PLATFORM_PAGE';
CREATE UNIQUE INDEX property_company_id_primary_uq ON property(company_id) WHERE is_primary = 1;
CREATE INDEX property_created_at_unconfirmed_idx ON property(created_at) WHERE ownership = 'UNCONFIRMED';

CREATE TABLE deal (
    id                    TEXT PRIMARY KEY CHECK (id = lower(id)),
    property_id           TEXT NOT NULL REFERENCES property(id) ON DELETE CASCADE,
    name                  TEXT NOT NULL,
    stage                 TEXT NOT NULL DEFAULT 'QUALIFYING',  -- SRT domain: DEAL_STAGE
    engagement_model      TEXT,  -- SRT domain: ENGAGEMENT_MODEL
    primary_contact_id    TEXT REFERENCES contact(id) ON DELETE SET NULL,
    one_time_value_cents  INTEGER CHECK (one_time_value_cents >= 0),
    monthly_value_cents   INTEGER CHECK (monthly_value_cents >= 0),
    currency              TEXT NOT NULL DEFAULT 'USD',
    expected_close_date   TEXT,
    closed_at             TEXT,
    total_deal_time       INTEGER,  -- seconds from created_at to closed_at; set by trigger when stage becomes WON or LOST, never by code
    lost_reason           TEXT,
    notes                 TEXT,
    owner_id              TEXT REFERENCES app_user(id),
    created_at            TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at            TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX deal_property_id_idx ON deal(property_id);
CREATE INDEX deal_stage_idx ON deal(stage);
CREATE TRIGGER deal_reopen_upd AFTER UPDATE OF stage ON deal
WHEN NEW.stage NOT IN ('WON', 'LOST') AND (NEW.closed_at IS NOT NULL OR NEW.total_deal_time IS NOT NULL)
BEGIN
    UPDATE deal SET closed_at = NULL, total_deal_time = NULL WHERE id = NEW.id;
END;
CREATE TRIGGER deal_total_time_ins AFTER INSERT ON deal
WHEN NEW.stage IN ('WON', 'LOST')
BEGIN
    UPDATE deal
       SET closed_at = COALESCE(closed_at, strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
           total_deal_time = CAST(ROUND((julianday(COALESCE(closed_at, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))) - julianday(created_at)) * 86400) AS INTEGER)
     WHERE id = NEW.id;
END;
CREATE TRIGGER deal_total_time_upd AFTER UPDATE OF stage ON deal
WHEN NEW.stage IN ('WON', 'LOST')
BEGIN
    UPDATE deal
       SET closed_at = COALESCE(closed_at, strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
           total_deal_time = CAST(ROUND((julianday(COALESCE(closed_at, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))) - julianday(created_at)) * 86400) AS INTEGER)
     WHERE id = NEW.id;
END;

CREATE TABLE agreement (
    id                  TEXT PRIMARY KEY CHECK (id = lower(id)),
    property_id         TEXT NOT NULL REFERENCES property(id) ON DELETE RESTRICT,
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
CREATE INDEX agreement_property_id_idx ON agreement(property_id);
CREATE INDEX agreement_parent_agreement_id_idx ON agreement(parent_agreement_id);
CREATE INDEX agreement_status_end_date_idx ON agreement(status, end_date);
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

CREATE TABLE ai_run (
    id               TEXT PRIMARY KEY CHECK (id = lower(id)),
    property_id      TEXT NOT NULL REFERENCES property(id) ON DELETE CASCADE,
    kind             TEXT NOT NULL,  -- SRT domain: AI_RUN_KIND
    run_trigger      TEXT NOT NULL,  -- SRT domain: RUN_TRIGGER
    ai_model_id      TEXT NOT NULL REFERENCES ai_model(id),
    model_id_used    TEXT,                     -- copy of ai_model.model_id at run time
    input_run_id     TEXT REFERENCES ai_run(id) ON DELETE SET NULL,
    status           TEXT NOT NULL DEFAULT 'QUEUED',  -- SRT domain: RUN_STATUS
    dossier          TEXT,                     -- RESEARCH: the written findings
    fit_score        INTEGER CHECK (fit_score BETWEEN 0 AND 100),
    need_score       INTEGER CHECK (need_score BETWEEN 0 AND 100),
    confidence       INTEGER CHECK (confidence BETWEEN 0 AND 100),
    recommendation   TEXT,  -- SRT domain: RECOMMENDATION
    lead_service_id  TEXT REFERENCES service(id),
    input_tokens     INTEGER,
    output_tokens    INTEGER,
    search_count     INTEGER CHECK (search_count >= 0),  -- web searches the run made (billed per search); NULL when the model has no web search
    duration_ms      INTEGER,  -- end to end, started_at to finished_at, in ms; set by trigger, never by code
    model_ms         INTEGER CHECK (model_ms >= 0),  -- ms spent waiting on the model; set by code, NULL when unknown
    user_rating      INTEGER CHECK (user_rating BETWEEN 1 AND 5),  -- how good was this run
    user_note        TEXT,
    auto_apply       INTEGER NOT NULL DEFAULT 0 CHECK (auto_apply IN (0, 1)),
    applied_at       TEXT,                     -- SCORING: when its answers became the property's answers
    applied_manually INTEGER NOT NULL DEFAULT 0 CHECK (applied_manually IN (0, 1)),
    applied_by       TEXT REFERENCES app_user(id),
    apply_skipped    TEXT,  -- SRT domain: APPLY_SKIP
    proposals_start  TEXT,
    sites_checked_at TEXT,
    held_at          TEXT,
    requested_by     TEXT REFERENCES app_user(id),
    error            TEXT,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    started_at       TEXT,
    finished_at      TEXT,
    CHECK (input_run_id IS NULL OR kind = 'SCORING')
);
CREATE INDEX ai_run_property_id_kind_created_at_idx ON ai_run(property_id, kind, created_at);
CREATE INDEX ai_run_ai_model_id_kind_idx ON ai_run(ai_model_id, kind);
CREATE INDEX ai_run_input_run_id_idx ON ai_run(input_run_id);
CREATE INDEX ai_run_started_at_idx ON ai_run(started_at);
CREATE INDEX ai_run_status_created_at_idx ON ai_run(status, created_at);
CREATE INDEX ai_run_created_at_counted_idx ON ai_run(created_at) WHERE run_trigger IN ('SERVICE', 'FIRST_SCORE', 'AGREEMENT_COMPLETED');
CREATE UNIQUE INDEX ai_run_property_id_first_uq ON ai_run(property_id) WHERE run_trigger = 'FIRST_SCORE' AND kind = 'RESEARCH';
CREATE TRIGGER ai_run_duration_ins AFTER INSERT ON ai_run
WHEN NEW.started_at IS NOT NULL AND NEW.finished_at IS NOT NULL
BEGIN
    UPDATE ai_run
       SET duration_ms = CAST(ROUND((julianday(NEW.finished_at) - julianday(NEW.started_at)) * 86400000) AS INTEGER)
     WHERE id = NEW.id;
END;
CREATE TRIGGER ai_run_duration_upd AFTER UPDATE OF started_at, finished_at ON ai_run
BEGIN
    UPDATE ai_run
       SET duration_ms = CASE WHEN NEW.started_at IS NOT NULL AND NEW.finished_at IS NOT NULL
               THEN CAST(ROUND((julianday(NEW.finished_at) - julianday(NEW.started_at)) * 86400000) AS INTEGER) END
     WHERE id = NEW.id;
END;

CREATE TABLE enrichment_fact (
    id            TEXT PRIMARY KEY CHECK (id = lower(id)),
    property_id   TEXT NOT NULL REFERENCES property(id) ON DELETE CASCADE,
    key           TEXT NOT NULL CHECK (key = lower(key)),
    value         TEXT NOT NULL,
    source        TEXT NOT NULL DEFAULT 'MANUAL',  -- SRT domain: ENRICHMENT_SOURCE
    source_detail TEXT,                      -- where it came from: URL or tool name
    notes         TEXT,                      -- optional note on this fact
    ai_run_id     TEXT REFERENCES ai_run(id) ON DELETE SET NULL,
    observed_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX enrichment_fact_property_id_key_observed_at_idx ON enrichment_fact(property_id, key, observed_at);
CREATE INDEX enrichment_fact_ai_run_id_idx ON enrichment_fact(ai_run_id);
CREATE INDEX enrichment_fact_key_idx ON enrichment_fact(key);

-- specs/104-geographic-scale/spec.md: the newest geographic_scale of automation among the facts of all the company's
-- properties is the company's, unless a person set it.
CREATE TRIGGER company_geographic_scale_fact AFTER INSERT ON enrichment_fact
WHEN NEW.key = 'geographic_scale' AND NEW.source <> 'MANUAL'
BEGIN
    INSERT INTO activity (id, company_id, kind, body)
    SELECT lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))),
           c.id, 'SYSTEM', 'The geographic scale of this company has changed from ' || c.geographic_scale || ' to ' || f.scale || ', found by research.'
      FROM company c,
           (SELECT upper(x.value) AS scale FROM enrichment_fact x JOIN property xp ON xp.id = x.property_id
             WHERE xp.company_id = (SELECT company_id FROM property WHERE id = NEW.property_id) AND x.key = 'geographic_scale' AND x.source <> 'MANUAL'
               AND upper(x.value) IN ('LOCAL', 'REGIONAL', 'NATIONAL', 'INTERNATIONAL')
             ORDER BY julianday(x.observed_at) DESC, julianday(x.created_at) DESC, x.id LIMIT 1) f
     WHERE c.id = (SELECT company_id FROM property WHERE id = NEW.property_id) AND c.geographic_scale_by_person = 0 AND c.geographic_scale <> f.scale
       AND NEW.source <> 'CSV';
    UPDATE company
       SET geographic_scale = (SELECT upper(x.value) FROM enrichment_fact x JOIN property xp ON xp.id = x.property_id
             WHERE xp.company_id = company.id AND x.key = 'geographic_scale' AND x.source <> 'MANUAL'
               AND upper(x.value) IN ('LOCAL', 'REGIONAL', 'NATIONAL', 'INTERNATIONAL')
             ORDER BY julianday(x.observed_at) DESC, julianday(x.created_at) DESC, x.id LIMIT 1)
     WHERE id = (SELECT company_id FROM property WHERE id = NEW.property_id) AND geographic_scale_by_person = 0
       AND EXISTS (SELECT 1 FROM enrichment_fact x JOIN property xp ON xp.id = x.property_id
             WHERE xp.company_id = company.id AND x.key = 'geographic_scale' AND x.source <> 'MANUAL'
               AND upper(x.value) IN ('LOCAL', 'REGIONAL', 'NATIONAL', 'INTERNATIONAL'));
END;

CREATE TABLE fact_cleared (
    property_id TEXT NOT NULL REFERENCES property(id) ON DELETE CASCADE,
    key         TEXT NOT NULL CHECK (key = lower(key)),
    cleared_by  TEXT REFERENCES app_user(id),
    cleared_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    PRIMARY KEY (property_id, key)
);

CREATE TABLE rubric_answer (
    property_id  TEXT NOT NULL REFERENCES property(id) ON DELETE CASCADE,
    criterion_id TEXT NOT NULL REFERENCES rubric_criterion(id),
    value        TEXT NOT NULL,               -- YES / NO, 0-5, a number, or a choice code
    points       REAL NOT NULL CHECK (points BETWEEN 0 AND 1),
    source       TEXT NOT NULL DEFAULT 'MANUAL',  -- SRT domain: ANSWER_SOURCE
    ai_run_id    TEXT REFERENCES ai_run(id) ON DELETE SET NULL,
    answered_by  TEXT REFERENCES app_user(id),
    answered_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    PRIMARY KEY (property_id, criterion_id)
);
CREATE INDEX rubric_answer_ai_run_id_idx ON rubric_answer(ai_run_id);

CREATE TABLE rubric_cleared (
    property_id  TEXT NOT NULL REFERENCES property(id) ON DELETE CASCADE,
    criterion_id TEXT NOT NULL REFERENCES rubric_criterion(id),
    cleared_by   TEXT REFERENCES app_user(id),
    cleared_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    PRIMARY KEY (property_id, criterion_id)
);

CREATE TABLE uptime_check (
    id          TEXT PRIMARY KEY CHECK (id = lower(id)),
    property_id TEXT NOT NULL REFERENCES property(id) ON DELETE CASCADE,
    up          INTEGER NOT NULL CHECK (up IN (0,1)),  -- 1: the site answered below 500
    status      INTEGER,                   -- the HTTP status; NULL when there was no answer
    duration_ms INTEGER,
    detail      TEXT,                      -- why it counts as down, in words safe to show
    checked_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX uptime_check_property_id_checked_at_idx ON uptime_check(property_id, checked_at);

-- A question about a company (specs/107-questions/spec.md). Its reports are runs of the company's properties, which
-- the triggers below hold, as the foreign keys by company did before.
CREATE TABLE qna (
    id                  TEXT PRIMARY KEY CHECK (id = lower(id)),
    company_id          TEXT NOT NULL REFERENCES company(id) ON DELETE CASCADE,
    kind                TEXT NOT NULL,  -- SRT domain: QNA_KIND
    ai_run_id           TEXT REFERENCES ai_run(id),  -- the report it is about; none: about the company
    previous_run_id     TEXT REFERENCES ai_run(id),  -- RECOMMENDATION_CHANGE: the report before it
    from_recommendation TEXT,  -- SRT domain: RECOMMENDATION
    to_recommendation   TEXT,  -- SRT domain: RECOMMENDATION
    -- ASKED: the words of the person. An automatic question stores none: its words are built from its reports.
    question            TEXT CHECK (length(question) BETWEEN 1 AND 1000),
    created_by          TEXT REFERENCES app_user(id),
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    CHECK (kind <> 'RECOMMENDATION_CHANGE' OR (ai_run_id IS NOT NULL AND previous_run_id IS NOT NULL AND ai_run_id <> previous_run_id
        AND from_recommendation IS NOT NULL AND to_recommendation IS NOT NULL AND from_recommendation <> to_recommendation AND question IS NULL)),
    CHECK (kind <> 'ASKED' OR (question IS NOT NULL AND previous_run_id IS NULL AND from_recommendation IS NULL AND to_recommendation IS NULL))
);
CREATE INDEX qna_company_id_created_at_idx ON qna(company_id, created_at);
CREATE INDEX qna_created_at_idx ON qna(created_at);
CREATE INDEX qna_ai_run_id_idx ON qna(ai_run_id);
CREATE INDEX qna_previous_run_id_idx ON qna(previous_run_id);
CREATE UNIQUE INDEX qna_previous_run_id_ai_run_id_change_uq ON qna(previous_run_id, ai_run_id) WHERE kind = 'RECOMMENDATION_CHANGE';
CREATE TRIGGER qna_runs_ins BEFORE INSERT ON qna
WHEN (NEW.ai_run_id IS NOT NULL AND NEW.company_id IS NOT (SELECT p.company_id FROM ai_run r JOIN property p ON p.id = r.property_id WHERE r.id = NEW.ai_run_id))
  OR (NEW.previous_run_id IS NOT NULL AND NEW.company_id IS NOT (SELECT p.company_id FROM ai_run r JOIN property p ON p.id = r.property_id WHERE r.id = NEW.previous_run_id))
BEGIN
    SELECT RAISE(ABORT, 'FOREIGN KEY constraint failed: a report of a question is a run of the question''s company');
END;
CREATE TRIGGER qna_runs_upd BEFORE UPDATE OF company_id, ai_run_id, previous_run_id ON qna
WHEN (NEW.ai_run_id IS NOT NULL AND NEW.company_id IS NOT (SELECT p.company_id FROM ai_run r JOIN property p ON p.id = r.property_id WHERE r.id = NEW.ai_run_id))
  OR (NEW.previous_run_id IS NOT NULL AND NEW.company_id IS NOT (SELECT p.company_id FROM ai_run r JOIN property p ON p.id = r.property_id WHERE r.id = NEW.previous_run_id))
BEGIN
    SELECT RAISE(ABORT, 'FOREIGN KEY constraint failed: a report of a question is a run of the question''s company');
END;

-- The histories of a property, as migration 0084 made them.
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

-- Made again unchanged, because they refer to two of the tables above.
CREATE TABLE company_service (
    company_id     TEXT NOT NULL REFERENCES company(id) ON DELETE CASCADE,
    service_id     TEXT NOT NULL REFERENCES service(id),
    property_id    TEXT REFERENCES property(id) ON DELETE CASCADE,  -- the property whose score this is (decision 6)
    fit_score      INTEGER CHECK (fit_score BETWEEN 0 AND 100),
    need_score     INTEGER CHECK (need_score BETWEEN 0 AND 100),
    confidence     INTEGER CHECK (confidence BETWEEN 0 AND 100),
    recommendation TEXT,  -- SRT domain: RECOMMENDATION
    PRIMARY KEY (company_id, service_id)
);

CREATE TABLE company_offering (
    company_id  TEXT NOT NULL REFERENCES company(id) ON DELETE CASCADE,
    offering_id TEXT NOT NULL REFERENCES service_offering(id),
    property_id TEXT REFERENCES property(id) ON DELETE CASCADE,  -- the property whose Need this is (decision 6)
    need_score  INTEGER NOT NULL CHECK (need_score BETWEEN 0 AND 100),
    confidence  INTEGER NOT NULL CHECK (confidence BETWEEN 0 AND 100),
    PRIMARY KEY (company_id, offering_id)
);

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

CREATE TABLE task (
    id           TEXT PRIMARY KEY CHECK (id = lower(id)),
    title        TEXT NOT NULL,
    company_id   TEXT REFERENCES company(id) ON DELETE CASCADE,
    deal_id      TEXT REFERENCES deal(id) ON DELETE SET NULL,
    agreement_id TEXT REFERENCES agreement(id) ON DELETE SET NULL,
    due_date     TEXT,
    status       TEXT NOT NULL DEFAULT 'OPEN',  -- SRT domain: TASK_STATUS
    completed_at TEXT,
    owner_id     TEXT REFERENCES app_user(id),
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    CHECK (status <> 'DONE' OR completed_at IS NOT NULL)
);
CREATE INDEX task_company_id_idx ON task(company_id);
CREATE INDEX task_status_due_date_idx ON task(status, due_date);

CREATE TABLE document (
    id           TEXT PRIMARY KEY CHECK (id = lower(id)),
    company_id   TEXT NOT NULL REFERENCES company(id) ON DELETE RESTRICT,
    agreement_id TEXT REFERENCES agreement(id) ON DELETE SET NULL,
    file_name    TEXT NOT NULL,
    content_type TEXT NOT NULL,
    size_bytes   INTEGER NOT NULL CHECK (size_bytes >= 0),
    sha256       TEXT NOT NULL CHECK (sha256 = lower(sha256)),
    r2_key       TEXT NOT NULL UNIQUE,
    uploaded_by  TEXT REFERENCES app_user(id),
    uploaded_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX document_agreement_id_idx ON document(agreement_id);
CREATE INDEX document_company_id_idx ON document(company_id);

CREATE TABLE activity (
    id          TEXT PRIMARY KEY CHECK (id = lower(id)),
    company_id  TEXT NOT NULL REFERENCES company(id) ON DELETE CASCADE,
    deal_id     TEXT REFERENCES deal(id) ON DELETE SET NULL,
    contact_id  TEXT REFERENCES contact(id) ON DELETE SET NULL,
    kind        TEXT NOT NULL DEFAULT 'NOTE',  -- SRT domain: ACTIVITY_KIND
    body        TEXT,
    occurred_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    created_by  TEXT REFERENCES app_user(id),
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX activity_company_id_occurred_at_idx ON activity(company_id, occurred_at);
CREATE INDEX activity_contact_id_idx ON activity(contact_id);
CREATE INDEX activity_deal_id_idx ON activity(deal_id);

-- A task's deal and agreement are under the task's own company (specs/042-task-links/spec.md), through their property.
CREATE TRIGGER task_links_ins BEFORE INSERT ON task
WHEN (NEW.deal_id IS NOT NULL
      AND NEW.company_id IS NOT (SELECT p.company_id FROM deal d JOIN property p ON p.id = d.property_id WHERE d.id = NEW.deal_id))
  OR (NEW.agreement_id IS NOT NULL
      AND NEW.company_id IS NOT (SELECT p.company_id FROM agreement a JOIN property p ON p.id = a.property_id WHERE a.id = NEW.agreement_id))
BEGIN SELECT RAISE(ABORT, 'task link outside its company'); END;
CREATE TRIGGER task_links_upd BEFORE UPDATE OF company_id, deal_id, agreement_id ON task
WHEN (NEW.deal_id IS NOT NULL
      AND NEW.company_id IS NOT (SELECT p.company_id FROM deal d JOIN property p ON p.id = d.property_id WHERE d.id = NEW.deal_id))
  OR (NEW.agreement_id IS NOT NULL
      AND NEW.company_id IS NOT (SELECT p.company_id FROM agreement a JOIN property p ON p.id = a.property_id WHERE a.id = NEW.agreement_id))
BEGIN SELECT RAISE(ABORT, 'task link outside its company'); END;

-- ---------------------------------------------------------------------------
-- SRT enforcement triggers (generated by tools/build_schema.py from the
-- "-- SRT domain:" comments in this file; never edit by hand).
-- ---------------------------------------------------------------------------

CREATE TRIGGER srt_company_source_ins BEFORE INSERT ON company
WHEN NEW.source IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='LEAD_SOURCE' AND code=NEW.source AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: company.source value ' || quote(NEW.source) || ' is not in LEAD_SOURCE'); END;
CREATE TRIGGER srt_company_source_upd BEFORE UPDATE OF source ON company
WHEN NEW.source IS NOT NULL AND NEW.source IS NOT OLD.source AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='LEAD_SOURCE' AND code=NEW.source AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: company.source value ' || quote(NEW.source) || ' is not in LEAD_SOURCE'); END;

CREATE TRIGGER srt_company_meeting_mode_ins BEFORE INSERT ON company
WHEN NEW.meeting_mode IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='MEETING_MODE' AND code=NEW.meeting_mode AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: company.meeting_mode value ' || quote(NEW.meeting_mode) || ' is not in MEETING_MODE'); END;
CREATE TRIGGER srt_company_meeting_mode_upd BEFORE UPDATE OF meeting_mode ON company
WHEN NEW.meeting_mode IS NOT NULL AND NEW.meeting_mode IS NOT OLD.meeting_mode AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='MEETING_MODE' AND code=NEW.meeting_mode AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: company.meeting_mode value ' || quote(NEW.meeting_mode) || ' is not in MEETING_MODE'); END;

CREATE TRIGGER srt_company_recommendation_ins BEFORE INSERT ON company
WHEN NEW.recommendation IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RECOMMENDATION' AND code=NEW.recommendation AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: company.recommendation value ' || quote(NEW.recommendation) || ' is not in RECOMMENDATION'); END;
CREATE TRIGGER srt_company_recommendation_upd BEFORE UPDATE OF recommendation ON company
WHEN NEW.recommendation IS NOT NULL AND NEW.recommendation IS NOT OLD.recommendation AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RECOMMENDATION' AND code=NEW.recommendation AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: company.recommendation value ' || quote(NEW.recommendation) || ' is not in RECOMMENDATION'); END;

CREATE TRIGGER srt_company_geographic_scale_ins BEFORE INSERT ON company
WHEN NEW.geographic_scale IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='GEOGRAPHIC_SCALE' AND code=NEW.geographic_scale AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: company.geographic_scale value ' || quote(NEW.geographic_scale) || ' is not in GEOGRAPHIC_SCALE'); END;
CREATE TRIGGER srt_company_geographic_scale_upd BEFORE UPDATE OF geographic_scale ON company
WHEN NEW.geographic_scale IS NOT NULL AND NEW.geographic_scale IS NOT OLD.geographic_scale AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='GEOGRAPHIC_SCALE' AND code=NEW.geographic_scale AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: company.geographic_scale value ' || quote(NEW.geographic_scale) || ' is not in GEOGRAPHIC_SCALE'); END;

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

CREATE TRIGGER srt_property_stage_change_source_ins BEFORE INSERT ON property
WHEN NEW.stage_change_source IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='STAGE_CHANGE_SOURCE' AND code=NEW.stage_change_source AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: property.stage_change_source value ' || quote(NEW.stage_change_source) || ' is not in STAGE_CHANGE_SOURCE'); END;
CREATE TRIGGER srt_property_stage_change_source_upd BEFORE UPDATE OF stage_change_source ON property
WHEN NEW.stage_change_source IS NOT NULL AND NEW.stage_change_source IS NOT OLD.stage_change_source AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='STAGE_CHANGE_SOURCE' AND code=NEW.stage_change_source AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: property.stage_change_source value ' || quote(NEW.stage_change_source) || ' is not in STAGE_CHANGE_SOURCE'); END;

CREATE TRIGGER srt_property_ownership_ins BEFORE INSERT ON property
WHEN NEW.ownership IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='PROPERTY_OWNERSHIP' AND code=NEW.ownership AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: property.ownership value ' || quote(NEW.ownership) || ' is not in PROPERTY_OWNERSHIP'); END;
CREATE TRIGGER srt_property_ownership_upd BEFORE UPDATE OF ownership ON property
WHEN NEW.ownership IS NOT NULL AND NEW.ownership IS NOT OLD.ownership AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='PROPERTY_OWNERSHIP' AND code=NEW.ownership AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: property.ownership value ' || quote(NEW.ownership) || ' is not in PROPERTY_OWNERSHIP'); END;

CREATE TRIGGER srt_deal_stage_ins BEFORE INSERT ON deal
WHEN NEW.stage IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='DEAL_STAGE' AND code=NEW.stage AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: deal.stage value ' || quote(NEW.stage) || ' is not in DEAL_STAGE'); END;
CREATE TRIGGER srt_deal_stage_upd BEFORE UPDATE OF stage ON deal
WHEN NEW.stage IS NOT NULL AND NEW.stage IS NOT OLD.stage AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='DEAL_STAGE' AND code=NEW.stage AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: deal.stage value ' || quote(NEW.stage) || ' is not in DEAL_STAGE'); END;

CREATE TRIGGER srt_deal_engagement_model_ins BEFORE INSERT ON deal
WHEN NEW.engagement_model IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='ENGAGEMENT_MODEL' AND code=NEW.engagement_model AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: deal.engagement_model value ' || quote(NEW.engagement_model) || ' is not in ENGAGEMENT_MODEL'); END;
CREATE TRIGGER srt_deal_engagement_model_upd BEFORE UPDATE OF engagement_model ON deal
WHEN NEW.engagement_model IS NOT NULL AND NEW.engagement_model IS NOT OLD.engagement_model AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='ENGAGEMENT_MODEL' AND code=NEW.engagement_model AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: deal.engagement_model value ' || quote(NEW.engagement_model) || ' is not in ENGAGEMENT_MODEL'); END;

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

CREATE TRIGGER srt_ai_run_kind_ins BEFORE INSERT ON ai_run
WHEN NEW.kind IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='AI_RUN_KIND' AND code=NEW.kind AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: ai_run.kind value ' || quote(NEW.kind) || ' is not in AI_RUN_KIND'); END;
CREATE TRIGGER srt_ai_run_kind_upd BEFORE UPDATE OF kind ON ai_run
WHEN NEW.kind IS NOT NULL AND NEW.kind IS NOT OLD.kind AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='AI_RUN_KIND' AND code=NEW.kind AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: ai_run.kind value ' || quote(NEW.kind) || ' is not in AI_RUN_KIND'); END;

CREATE TRIGGER srt_ai_run_run_trigger_ins BEFORE INSERT ON ai_run
WHEN NEW.run_trigger IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RUN_TRIGGER' AND code=NEW.run_trigger AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: ai_run.run_trigger value ' || quote(NEW.run_trigger) || ' is not in RUN_TRIGGER'); END;
CREATE TRIGGER srt_ai_run_run_trigger_upd BEFORE UPDATE OF run_trigger ON ai_run
WHEN NEW.run_trigger IS NOT NULL AND NEW.run_trigger IS NOT OLD.run_trigger AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RUN_TRIGGER' AND code=NEW.run_trigger AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: ai_run.run_trigger value ' || quote(NEW.run_trigger) || ' is not in RUN_TRIGGER'); END;

CREATE TRIGGER srt_ai_run_status_ins BEFORE INSERT ON ai_run
WHEN NEW.status IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RUN_STATUS' AND code=NEW.status AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: ai_run.status value ' || quote(NEW.status) || ' is not in RUN_STATUS'); END;
CREATE TRIGGER srt_ai_run_status_upd BEFORE UPDATE OF status ON ai_run
WHEN NEW.status IS NOT NULL AND NEW.status IS NOT OLD.status AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RUN_STATUS' AND code=NEW.status AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: ai_run.status value ' || quote(NEW.status) || ' is not in RUN_STATUS'); END;

CREATE TRIGGER srt_ai_run_recommendation_ins BEFORE INSERT ON ai_run
WHEN NEW.recommendation IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RECOMMENDATION' AND code=NEW.recommendation AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: ai_run.recommendation value ' || quote(NEW.recommendation) || ' is not in RECOMMENDATION'); END;
CREATE TRIGGER srt_ai_run_recommendation_upd BEFORE UPDATE OF recommendation ON ai_run
WHEN NEW.recommendation IS NOT NULL AND NEW.recommendation IS NOT OLD.recommendation AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RECOMMENDATION' AND code=NEW.recommendation AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: ai_run.recommendation value ' || quote(NEW.recommendation) || ' is not in RECOMMENDATION'); END;

CREATE TRIGGER srt_ai_run_apply_skipped_ins BEFORE INSERT ON ai_run
WHEN NEW.apply_skipped IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='APPLY_SKIP' AND code=NEW.apply_skipped AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: ai_run.apply_skipped value ' || quote(NEW.apply_skipped) || ' is not in APPLY_SKIP'); END;
CREATE TRIGGER srt_ai_run_apply_skipped_upd BEFORE UPDATE OF apply_skipped ON ai_run
WHEN NEW.apply_skipped IS NOT NULL AND NEW.apply_skipped IS NOT OLD.apply_skipped AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='APPLY_SKIP' AND code=NEW.apply_skipped AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: ai_run.apply_skipped value ' || quote(NEW.apply_skipped) || ' is not in APPLY_SKIP'); END;

CREATE TRIGGER srt_enrichment_fact_source_ins BEFORE INSERT ON enrichment_fact
WHEN NEW.source IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='ENRICHMENT_SOURCE' AND code=NEW.source AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: enrichment_fact.source value ' || quote(NEW.source) || ' is not in ENRICHMENT_SOURCE'); END;
CREATE TRIGGER srt_enrichment_fact_source_upd BEFORE UPDATE OF source ON enrichment_fact
WHEN NEW.source IS NOT NULL AND NEW.source IS NOT OLD.source AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='ENRICHMENT_SOURCE' AND code=NEW.source AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: enrichment_fact.source value ' || quote(NEW.source) || ' is not in ENRICHMENT_SOURCE'); END;

CREATE TRIGGER srt_rubric_answer_source_ins BEFORE INSERT ON rubric_answer
WHEN NEW.source IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='ANSWER_SOURCE' AND code=NEW.source AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: rubric_answer.source value ' || quote(NEW.source) || ' is not in ANSWER_SOURCE'); END;
CREATE TRIGGER srt_rubric_answer_source_upd BEFORE UPDATE OF source ON rubric_answer
WHEN NEW.source IS NOT NULL AND NEW.source IS NOT OLD.source AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='ANSWER_SOURCE' AND code=NEW.source AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: rubric_answer.source value ' || quote(NEW.source) || ' is not in ANSWER_SOURCE'); END;

CREATE TRIGGER srt_qna_kind_ins BEFORE INSERT ON qna
WHEN NEW.kind IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='QNA_KIND' AND code=NEW.kind AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: qna.kind value ' || quote(NEW.kind) || ' is not in QNA_KIND'); END;
CREATE TRIGGER srt_qna_kind_upd BEFORE UPDATE OF kind ON qna
WHEN NEW.kind IS NOT NULL AND NEW.kind IS NOT OLD.kind AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='QNA_KIND' AND code=NEW.kind AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: qna.kind value ' || quote(NEW.kind) || ' is not in QNA_KIND'); END;

CREATE TRIGGER srt_qna_from_recommendation_ins BEFORE INSERT ON qna
WHEN NEW.from_recommendation IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RECOMMENDATION' AND code=NEW.from_recommendation AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: qna.from_recommendation value ' || quote(NEW.from_recommendation) || ' is not in RECOMMENDATION'); END;
CREATE TRIGGER srt_qna_from_recommendation_upd BEFORE UPDATE OF from_recommendation ON qna
WHEN NEW.from_recommendation IS NOT NULL AND NEW.from_recommendation IS NOT OLD.from_recommendation AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RECOMMENDATION' AND code=NEW.from_recommendation AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: qna.from_recommendation value ' || quote(NEW.from_recommendation) || ' is not in RECOMMENDATION'); END;

CREATE TRIGGER srt_qna_to_recommendation_ins BEFORE INSERT ON qna
WHEN NEW.to_recommendation IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RECOMMENDATION' AND code=NEW.to_recommendation AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: qna.to_recommendation value ' || quote(NEW.to_recommendation) || ' is not in RECOMMENDATION'); END;
CREATE TRIGGER srt_qna_to_recommendation_upd BEFORE UPDATE OF to_recommendation ON qna
WHEN NEW.to_recommendation IS NOT NULL AND NEW.to_recommendation IS NOT OLD.to_recommendation AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RECOMMENDATION' AND code=NEW.to_recommendation AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: qna.to_recommendation value ' || quote(NEW.to_recommendation) || ' is not in RECOMMENDATION'); END;

CREATE TRIGGER srt_company_service_recommendation_ins BEFORE INSERT ON company_service
WHEN NEW.recommendation IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RECOMMENDATION' AND code=NEW.recommendation AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: company_service.recommendation value ' || quote(NEW.recommendation) || ' is not in RECOMMENDATION'); END;
CREATE TRIGGER srt_company_service_recommendation_upd BEFORE UPDATE OF recommendation ON company_service
WHEN NEW.recommendation IS NOT NULL AND NEW.recommendation IS NOT OLD.recommendation AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='RECOMMENDATION' AND code=NEW.recommendation AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: company_service.recommendation value ' || quote(NEW.recommendation) || ' is not in RECOMMENDATION'); END;

CREATE TRIGGER srt_task_status_ins BEFORE INSERT ON task
WHEN NEW.status IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='TASK_STATUS' AND code=NEW.status AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: task.status value ' || quote(NEW.status) || ' is not in TASK_STATUS'); END;
CREATE TRIGGER srt_task_status_upd BEFORE UPDATE OF status ON task
WHEN NEW.status IS NOT NULL AND NEW.status IS NOT OLD.status AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='TASK_STATUS' AND code=NEW.status AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: task.status value ' || quote(NEW.status) || ' is not in TASK_STATUS'); END;

CREATE TRIGGER srt_activity_kind_ins BEFORE INSERT ON activity
WHEN NEW.kind IS NOT NULL AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='ACTIVITY_KIND' AND code=NEW.kind AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: activity.kind value ' || quote(NEW.kind) || ' is not in ACTIVITY_KIND'); END;
CREATE TRIGGER srt_activity_kind_upd BEFORE UPDATE OF kind ON activity
WHEN NEW.kind IS NOT NULL AND NEW.kind IS NOT OLD.kind AND NOT EXISTS (SELECT 1 FROM srt WHERE domain='ACTIVITY_KIND' AND code=NEW.kind AND active=1)
BEGIN SELECT RAISE(ABORT, 'SRT violation: activity.kind value ' || quote(NEW.kind) || ' is not in ACTIVITY_KIND'); END;
