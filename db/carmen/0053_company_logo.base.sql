-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: company_logo.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Issue #238, specs/102-company-logo/spec.md. The icon of a company's website is fetched once for
-- each website and kept in the bucket LOGOS under a key that starts with the company's id. This only adds.

-- The website whose icon was looked for. A company is due while it differs from website, so a
-- company with a new website is looked at again, by whichever code changed the website.
ALTER TABLE company ADD COLUMN logo_website TEXT;
-- When the icon in the bucket was stored. Empty: the company has no logo, and its initials are shown.
ALTER TABLE company ADD COLUMN logo_at TEXT;
-- The key of that icon in the bucket: <company id>/<a random id>. Every icon that is stored gets a key
-- of its own, so the row never names an object that another writer replaced or deleted.
ALTER TABLE company ADD COLUMN logo_key TEXT;

INSERT INTO setting (key, value, description) VALUES
  ('logo.max_bytes', '262144', 'Largest icon of a website that is stored as a company''s logo, in bytes'),
  ('logo.sites_per_run', '10', 'Most websites one run of the scheduler looks at for an icon; the rest wait for the next run');
