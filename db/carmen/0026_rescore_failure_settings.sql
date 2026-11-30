-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: rescore_failure_settings.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- A rescoring that fails leaves its request (rescore.requested) set, and the scheduler of
-- andexor-carmen-api tried it again every hour with no end. These settings put a limit on it:
-- rescore.failures counts the failures in a row of the waiting rescoring, and after
-- rescore.max_attempts of them it is not tried again. A new request, and a rescoring that
-- succeeds, put the count back to 0. When the last attempt fails, an email of the kind
-- RESCORE_FAILED tells the recipient of the digest. Issue #81.

INSERT INTO setting (key, value, description) VALUES
  ('rescore.failures', '0', 'How many times in a row the waiting rescoring has failed. Set by Carmen; 0 lets a stopped rescoring be tried again'),
  ('rescore.max_attempts', '2', 'How many times a rescoring is tried before it is stopped and reported: 2 is one retry');

INSERT INTO srt (domain, code, label, description, sort_order) VALUES
  ('NOTIFICATION_KIND', 'RESCORE_FAILED', 'Rescoring failed', 'A rescoring of every company failed and is not tried again', 4);
