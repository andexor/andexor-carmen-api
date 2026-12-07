-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: geographic_scale.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Issue #239, specs/104-geographic-scale/spec.md. How far a company's customers reach is a field of
-- the company, found by research, and in no score. This only adds.

INSERT INTO srt (domain, code, label, description, sort_order) VALUES
  ('GEOGRAPHIC_SCALE', 'LOCAL', 'Local', 'Customers in one city or one metro area', 1),
  ('GEOGRAPHIC_SCALE', 'REGIONAL', 'Regional', 'Customers in several metro areas, one state, or a few neighboring states', 2),
  ('GEOGRAPHIC_SCALE', 'NATIONAL', 'National', 'Customers across one country', 3),
  ('GEOGRAPHIC_SCALE', 'INTERNATIONAL', 'International', 'Customers in more than one country', 4),
  ('GEOGRAPHIC_SCALE', 'UNKNOWN', 'Unknown', 'Not known: nobody said, and research found too little to tell', 5);

ALTER TABLE company ADD COLUMN geographic_scale TEXT NOT NULL DEFAULT 'UNKNOWN';  -- SRT domain: GEOGRAPHIC_SCALE
-- 1 once a person set the scale. Research never replaces it then. A mark of its own: a user id would
-- say nothing for a service token.
ALTER TABLE company ADD COLUMN geographic_scale_by_person INTEGER NOT NULL DEFAULT 0 CHECK (geographic_scale_by_person IN (0, 1));

-- What research is asked for. The wording is data: a model reads it with the other keys.
INSERT INTO enrichment_key (key, label, value_type, description, sort_order) VALUES
  ('geographic_scale', 'Geographic scale', 'CODE',
   'How far the customers of the business reach: LOCAL (one city or metro area), REGIONAL (several metro areas, one state, or a few neighboring states), NATIONAL (across one country), or INTERNATIONAL (more than one country). Judge it from service-area pages, the number and spread of locations, shipping, languages, a store locator, and listings. Leave it out when the evidence is thin: never guess',
   19);

-- A fact that automation stored (research, a service, an import) sets the company's scale: the newest
-- such fact that names one of the four scales, and only while no person set the scale. The rule is here,
-- so that every writer of facts keeps it. A fact a person entered does not move the field: a person
-- changes the scale on the company itself. The timeline entry is written under the same condition,
-- except for a fact from a CSV import: an import is its own record, and its undo deletes only a
-- company with no entry.
CREATE TRIGGER company_geographic_scale_fact AFTER INSERT ON enrichment_fact
WHEN NEW.key = 'geographic_scale' AND NEW.source <> 'MANUAL'
BEGIN
    INSERT INTO activity (id, company_id, kind, body)
    SELECT lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))),
           c.id, 'SYSTEM', 'The geographic scale of this company has changed from ' || c.geographic_scale || ' to ' || f.scale || ', found by research.'
      FROM company c,
           (SELECT upper(value) AS scale FROM enrichment_fact
             WHERE company_id = NEW.company_id AND key = 'geographic_scale' AND source <> 'MANUAL'
               AND upper(value) IN ('LOCAL', 'REGIONAL', 'NATIONAL', 'INTERNATIONAL')
             ORDER BY julianday(observed_at) DESC, julianday(created_at) DESC, id LIMIT 1) f
     WHERE c.id = NEW.company_id AND c.geographic_scale_by_person = 0 AND c.geographic_scale <> f.scale
       AND NEW.source <> 'CSV';
    UPDATE company
       SET geographic_scale = (SELECT upper(value) FROM enrichment_fact
             WHERE company_id = NEW.company_id AND key = 'geographic_scale' AND source <> 'MANUAL'
               AND upper(value) IN ('LOCAL', 'REGIONAL', 'NATIONAL', 'INTERNATIONAL')
             ORDER BY julianday(observed_at) DESC, julianday(created_at) DESC, id LIMIT 1)
     WHERE id = NEW.company_id AND geographic_scale_by_person = 0
       AND EXISTS (SELECT 1 FROM enrichment_fact
             WHERE company_id = NEW.company_id AND key = 'geographic_scale' AND source <> 'MANUAL'
               AND upper(value) IN ('LOCAL', 'REGIONAL', 'NATIONAL', 'INTERNATIONAL'));
END;
