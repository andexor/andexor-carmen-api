-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: property_data.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- Part 2c of specs/126-properties/spec.md: research, facts, answers, and scores are a property's. The code of Part 2c
-- writes property_id on every new row; this gives the rows of today the company's primary property, which is the
-- property whose site they are about (Part 2a made the primary property of every company with a website). A row of a
-- company with no property keeps none, and is read by nothing until Part 3 decides it. The code that runs now does not
-- read property_id on these tables, so it keeps working.
UPDATE ai_run SET property_id = (SELECT id FROM property WHERE company_id = ai_run.company_id AND is_primary = 1) WHERE property_id IS NULL;
UPDATE enrichment_fact SET property_id = (SELECT id FROM property WHERE company_id = enrichment_fact.company_id AND is_primary = 1) WHERE property_id IS NULL;
UPDATE fact_cleared SET property_id = (SELECT id FROM property WHERE company_id = fact_cleared.company_id AND is_primary = 1) WHERE property_id IS NULL;
UPDATE rubric_answer SET property_id = (SELECT id FROM property WHERE company_id = rubric_answer.company_id AND is_primary = 1) WHERE property_id IS NULL;
UPDATE rubric_cleared SET property_id = (SELECT id FROM property WHERE company_id = rubric_cleared.company_id AND is_primary = 1) WHERE property_id IS NULL;

-- A combined score of a company names the property it is from: the property with the highest Need for that service or
-- offering (spec 126, decision 6). A reason is made from that property's answers.
ALTER TABLE company_service ADD COLUMN property_id TEXT REFERENCES property(id) ON DELETE CASCADE;
ALTER TABLE company_offering ADD COLUMN property_id TEXT REFERENCES property(id) ON DELETE CASCADE;

-- The scores of today were made from the answers that are now the primary property's, so they are its scores, and the
-- company's combined scores are from it.
INSERT INTO property_service (property_id, service_id, fit_score, need_score, confidence, recommendation)
SELECT p.id, cs.service_id, cs.fit_score, cs.need_score, cs.confidence, cs.recommendation
FROM company_service cs JOIN property p ON p.company_id = cs.company_id AND p.is_primary = 1
WHERE true ON CONFLICT DO NOTHING;
INSERT INTO property_offering (property_id, offering_id, need_score, confidence)
SELECT p.id, co.offering_id, co.need_score, co.confidence
FROM company_offering co JOIN property p ON p.company_id = co.company_id AND p.is_primary = 1
WHERE true ON CONFLICT DO NOTHING;
UPDATE property SET
    fit_score = (SELECT fit_score FROM company WHERE id = property.company_id),
    need_score = (SELECT need_score FROM company WHERE id = property.company_id),
    confidence = (SELECT confidence FROM company WHERE id = property.company_id),
    recommendation = (SELECT recommendation FROM company WHERE id = property.company_id),
    lead_service_id = (SELECT lead_service_id FROM company WHERE id = property.company_id),
    scored_at = (SELECT scored_at FROM company WHERE id = property.company_id)
WHERE is_primary = 1 AND scored_at IS NULL;
UPDATE company_service SET property_id = (SELECT id FROM property WHERE company_id = company_service.company_id AND is_primary = 1) WHERE property_id IS NULL;
UPDATE company_offering SET property_id = (SELECT id FROM property WHERE company_id = company_offering.company_id AND is_primary = 1) WHERE property_id IS NULL;
