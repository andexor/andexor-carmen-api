-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: geographic_scale_wording.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Issue #239, specs/104-geographic-scale/spec.md. A real research run (Claude Haiku 5.5, a company
-- that says it serves "businesses in all geographies") gave no scale: the wording of 0054 read as
-- if only a list of customer locations were evidence. What the business says about whom and where
-- it serves is evidence too. A correction is one more migration: 0054 has reached the preview.

UPDATE enrichment_key
   SET description = 'How far the customers of the business reach: LOCAL (one city or metro area), REGIONAL (several metro areas, one state, or a few neighboring states), NATIONAL (across one country), or INTERNATIONAL (more than one country). Evidence is what the business says about whom and where it serves (for example "serving metro Atlanta" or "customers in over 100 countries"), service-area pages, the number and spread of locations, shipping, languages, a store locator, and listings. Leave it out only when nothing shows where its customers are: never guess'
 WHERE key = 'geographic_scale';
