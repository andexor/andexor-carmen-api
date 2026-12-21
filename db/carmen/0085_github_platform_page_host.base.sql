-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: github_platform_page_host.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- A profile page on github.com (github.com/acme) is a platform page, as a page on linkedin.com is: research found
-- github.com/cloudflare on the preview, which without this rule would make github.com a property of one company.
INSERT INTO screen_rule (id, purpose, subject, match_type, value, effect, active, built_in, note) VALUES
  (lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' || substr(hex(randomblob(2)), 2) || '-a' || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))), 'PLATFORM_PAGE_HOST', 'DOMAIN', 'UNDER', 'github.com', 'BLOCK', 1, 0, 'A page here does not say which business it is, so each page is a property of its own');
