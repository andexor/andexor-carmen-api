-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: rescore_one_attempt.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- The rescore job is tried once and not again. On 2026-11-29 Ed decided to remove the retry that
-- 0026 allowed: until the kinds of failure are known from real cases, a second attempt is as
-- likely to fail as the first, and with many companies it costs twice. The first failure is
-- written to the Worker log and the timeline, an email is sent, automatic rescoring is switched
-- off, and the job is aborted. The setting stays, so a retry can be allowed again by a change of
-- its value. Issue #83.

UPDATE setting
   SET value = '1',
       description = 'How many times the rescore job is tried before it is stopped and reported: 1 is no retry',
       updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
 WHERE key = 'rescore.max_attempts';
