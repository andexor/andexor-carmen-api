-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: user_preference.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- Issue #223, specs/098-user-preferences/spec.md. How each person likes to see each view. This only adds.

-- user_id NULL: a service token that acts as a person, which only the preview's test token does.
CREATE TABLE user_preference (
    user_id    TEXT REFERENCES app_user(id) ON DELETE CASCADE,
    view       TEXT NOT NULL CHECK (view = lower(view) AND length(view) BETWEEN 1 AND 64),
    settings   TEXT NOT NULL CHECK (json_valid(settings) AND json_type(settings) = 'object' AND length(settings) <= 4000),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE UNIQUE INDEX user_preference_user_id_view_uq ON user_preference(user_id, view);
-- NULL is never equal to NULL in a unique index, so the rows with no user have their own.
CREATE UNIQUE INDEX user_preference_view_token_uq ON user_preference(view) WHERE user_id IS NULL;
