-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: unshown_yes.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- specs/140-published-evidence/spec.md, FR-015. In every real run up to 2026-12-22 a model took a link to a social media page for
-- activity there, and a link to Google Maps for a claimed profile. Neither question had help or a fact key, so nothing told the
-- model what shows a YES, and code could not check one. Now both have help, and a key that code checks a YES by (ai.yes_lacks).
--
-- Research records these facts when a report happens to hold them. That research looks for them is to be implemented later:
-- issue #388 (code reads the posts, and the question becomes company-wide) and issue #319 (the listing on Google Maps).
INSERT INTO enrichment_key (key, label, value_type, description, sort_order) VALUES
  ('social_media_active', 'Social media activity', 'YES_NO', 'Answers: Are they active on social media? YES when the dossier shows a post by the company on a social media page of its own that is dated in the last three months. A link to a page, an icon, or a number of followers is not a YES. NO when it shows the date of the newest post on the company''s pages and that is older, or when the company says that it does not use social media. Nothing found is no fact', 29),
  ('google_business_profile', 'Claimed Google Maps profile', 'YES_NO', 'Answers: Is the business listed on Google Maps with a claimed profile? YES when the dossier shows a listing of the business on Google Maps and a sign that the business runs it: the listing is said to be claimed or verified, or the owner replies to reviews there. A link to Google Maps or a map on a page is not a YES, and neither are hours, photos, or reviews in the listing, which Google and its users add too. NO when the listing asks "Own this business?" or is said to be unclaimed. Nothing found is no fact', 30);

UPDATE rubric_criterion SET enrichment_key = 'social_media_active', help = 'YES when the material shows a post by the company on a social media page of its own that is dated in the last three months. A link to a page, an icon, or a number of followers is not a YES. NO when it shows the date of the newest post on the company''s pages and that is older, or when the company says that it does not use social media. That none was found is not a NO. Otherwise unknown.'
 WHERE id = '00000000-0000-4000-8000-000000000230';
UPDATE rubric_criterion SET enrichment_key = 'google_business_profile', help = 'YES when the material shows a listing of the business on Google Maps and a sign that the business runs it: the listing is said to be claimed or verified, or the owner replies to reviews there. A link to Google Maps or a map on a page is not a YES, and neither are hours, photos, or reviews in the listing, which Google and its users add too. NO when the listing asks "Own this business?" or is said to be unclaimed. That none was found is not a NO. Otherwise unknown.'
 WHERE id = '00000000-0000-4000-8000-000000000221';
