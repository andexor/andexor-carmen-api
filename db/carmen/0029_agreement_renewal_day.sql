-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: agreement_renewal_day.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- A renewal adds the term to the end date. After a short month the date slid to an earlier day
-- and stayed there: January 31, February 28, March 28. renewal_day keeps the day of the month
-- the term ended on when its first renewal was approved, and every later renewal ends on that
-- day, shortened only when a month has fewer days: January 31, February 28, March 31.
-- andexor-carmen-api writes it at the first approval and empties it when a person changes the
-- end date by hand. It is empty for an agreement whose renewal was never approved. Issue #87.

ALTER TABLE agreement ADD COLUMN renewal_day INTEGER CHECK (renewal_day BETWEEN 1 AND 31);
