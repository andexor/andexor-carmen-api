-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: offerings.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Issue #284, specs/114-offerings/spec.md (specs/101-service-scores/spec.md, FR-024 and FR-025). An
-- offering is one thing that is sold under a service. It has a Need of its own for a company, from
-- the questions that are about it; its Fit is the Fit of its service. This only adds, and adds no
-- offering: they come from the service pages, as a seed in a later migration.

-- ---------------------------------------------------------------------------
-- service_offering: one offering under one service. It stays under that service.
-- ---------------------------------------------------------------------------
CREATE TABLE service_offering (
    id          TEXT PRIMARY KEY CHECK (id = lower(id)),
    service_id  TEXT NOT NULL REFERENCES service(id),
    name        TEXT NOT NULL UNIQUE,
    description TEXT,
    offered     INTEGER NOT NULL DEFAULT 1 CHECK (offered IN (0,1)),
    sort_order  INTEGER NOT NULL DEFAULT 0,
    active      INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1))
);
CREATE INDEX service_offering_service_id_idx ON service_offering(service_id);

CREATE TRIGGER service_offering_service_upd BEFORE UPDATE OF service_id ON service_offering
WHEN NEW.service_id IS NOT OLD.service_id
BEGIN SELECT RAISE(ABORT, 'an offering stays under its service'); END;
-- The same for an offering that is written again under another service (INSERT OR REPLACE), which is no update.
CREATE TRIGGER service_offering_service_ins BEFORE INSERT ON service_offering
WHEN EXISTS (SELECT 1 FROM service_offering WHERE id = NEW.id AND service_id IS NOT NEW.service_id)
BEGIN SELECT RAISE(ABORT, 'an offering stays under its service'); END;

-- ---------------------------------------------------------------------------
-- rubric_criterion_offering: which questions are about an offering. A link is
-- made only for a question that is about the offering's service. It counts only
-- while the question is about that service, which the scoring code decides: a
-- question that loses the service keeps the link, so that putting the service
-- back brings the offering back, and nothing is lost by a mistake in between.
-- ---------------------------------------------------------------------------
CREATE TABLE rubric_criterion_offering (
    criterion_id TEXT NOT NULL REFERENCES rubric_criterion(id),
    offering_id  TEXT NOT NULL REFERENCES service_offering(id),
    PRIMARY KEY (criterion_id, offering_id)
);
CREATE INDEX rubric_criterion_offering_offering_id_idx ON rubric_criterion_offering(offering_id);

CREATE TRIGGER rubric_criterion_offering_ins BEFORE INSERT ON rubric_criterion_offering
WHEN NOT EXISTS (SELECT 1 FROM rubric_criterion_service l JOIN service_offering o ON o.service_id = l.service_id
                  WHERE l.criterion_id = NEW.criterion_id AND o.id = NEW.offering_id)
BEGIN SELECT RAISE(ABORT, 'a question is about an offering only when it is about its service'); END;

CREATE TRIGGER rubric_criterion_offering_upd BEFORE UPDATE ON rubric_criterion_offering
BEGIN SELECT RAISE(ABORT, 'an offering of a question is added or removed, never changed'); END;

-- ---------------------------------------------------------------------------
-- company_offering: how much a company needs one offering. Written with the
-- company's scores, under score_token, by the API alone.
-- ---------------------------------------------------------------------------
CREATE TABLE company_offering (
    company_id  TEXT NOT NULL REFERENCES company(id) ON DELETE CASCADE,
    offering_id TEXT NOT NULL REFERENCES service_offering(id),
    need_score  INTEGER NOT NULL CHECK (need_score BETWEEN 0 AND 100),
    confidence  INTEGER NOT NULL CHECK (confidence BETWEEN 0 AND 100),
    PRIMARY KEY (company_id, offering_id)
);
