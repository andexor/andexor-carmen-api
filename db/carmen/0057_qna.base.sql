-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: qna.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Issue #233, specs/107-questions/spec.md. A question about a company, and its answers. Carmen asks
-- one by itself when a scoring run that is applied gives another recommendation than the run applied
-- before it; a person asks any number. Nothing here is deleted by a person: all of it goes with the company.

INSERT INTO srt (domain, code, label, description, sort_order) VALUES
  ('QNA_KIND', 'RECOMMENDATION_CHANGE', 'Recommendation change', 'Asked by Carmen: two reports in a row gave different recommendations', 1),
  ('QNA_KIND', 'ASKED', 'Asked', 'Asked by a person, about a report or about the company', 2);

-- A question names its company and its report together, so the database refuses a report of another company.
CREATE UNIQUE INDEX ai_run_company_id_id_uq ON ai_run(company_id, id);

-- ---------------------------------------------------------------------------
-- qna: a question. A report is a scoring run that was applied to the company.
-- A question is open while it has no answer.
-- ---------------------------------------------------------------------------
CREATE TABLE qna (
    id                  TEXT PRIMARY KEY CHECK (id = lower(id)),
    company_id          TEXT NOT NULL REFERENCES company(id) ON DELETE CASCADE,
    kind                TEXT NOT NULL,  -- SRT domain: QNA_KIND
    ai_run_id           TEXT,           -- the report it is about; none: about the company
    previous_run_id     TEXT,           -- RECOMMENDATION_CHANGE: the report before it
    from_recommendation TEXT,  -- SRT domain: RECOMMENDATION
    to_recommendation   TEXT,  -- SRT domain: RECOMMENDATION
    -- ASKED: the words of the person. An automatic question stores none: its words are built from its reports.
    question            TEXT CHECK (length(question) BETWEEN 1 AND 1000),
    created_by          TEXT REFERENCES app_user(id),
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    FOREIGN KEY (company_id, ai_run_id) REFERENCES ai_run(company_id, id),
    FOREIGN KEY (company_id, previous_run_id) REFERENCES ai_run(company_id, id),
    CHECK (kind <> 'RECOMMENDATION_CHANGE' OR (ai_run_id IS NOT NULL AND previous_run_id IS NOT NULL AND ai_run_id <> previous_run_id
        AND from_recommendation IS NOT NULL AND to_recommendation IS NOT NULL AND from_recommendation <> to_recommendation AND question IS NULL)),
    CHECK (kind <> 'ASKED' OR (question IS NOT NULL AND previous_run_id IS NULL AND from_recommendation IS NULL AND to_recommendation IS NULL))
);
CREATE INDEX qna_company_id_created_at_idx ON qna(company_id, created_at);
CREATE INDEX qna_created_at_idx ON qna(created_at);
-- One automatic question for each pair of reports in a row, also when two scores finish at the same
-- moment. A person's questions have no limit.
CREATE UNIQUE INDEX qna_previous_run_id_ai_run_id_change_uq ON qna(previous_run_id, ai_run_id) WHERE kind = 'RECOMMENDATION_CHANGE';

-- ---------------------------------------------------------------------------
-- qna_answer: one entry of one person. Two people who answer at the same
-- moment make two entries. Only its author edits an entry, and the edit
-- names the version it read.
-- ---------------------------------------------------------------------------
CREATE TABLE qna_answer (
    id          TEXT PRIMARY KEY CHECK (id = lower(id)),
    qna_id      TEXT NOT NULL REFERENCES qna(id) ON DELETE CASCADE,
    body        TEXT NOT NULL CHECK (length(body) BETWEEN 1 AND 4000),
    version     INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_by  TEXT REFERENCES app_user(id),
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX qna_answer_qna_id_created_at_idx ON qna_answer(qna_id, created_at);
