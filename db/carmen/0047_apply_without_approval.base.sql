-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: apply_without_approval.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- Research, scoring, and applying need no approval (specs/073-no-approval/spec.md).
-- This migration only adds, so the code that runs now keeps working. No older run has auto_apply 1,
-- so none is ever applied by itself.

INSERT INTO srt (domain, code, label, description, sort_order) VALUES
  ('APPLY_SKIP', 'NEWER_APPLIED', 'A newer result is applied', 'A run with a later moment is already applied to the company, so this older result was not applied by itself', 1),
  ('APPLY_SKIP', 'PERSON_APPLIED', 'A person applied a result', 'A person applied a result after this run was asked for, so this one was not applied by itself', 2),
  ('APPLY_SKIP', 'FAILED', 'Applying failed', 'The result is stored and could not be applied. It is not tried again. A person can apply the run', 3),
  ('KEPT_REASON', 'ENTERED', 'Your value was kept', 'A person entered or changed the value, so it was kept and the result of the run differs from it', 1),
  ('KEPT_REASON', 'CLEARED', 'Kept empty', 'A person cleared or deleted the value, so it was not filled', 2),
  ('KEPT_REASON', 'FACT', 'A fact of yours decided', 'A fact that a person entered, or a key that a person deleted, decided the answer in place of the run', 3),
  ('NOTIFICATION_KIND', 'CHOSEN_PROPOSALS', 'Proposals from a chosen result', 'A proposals email, or an A/B test of one, from a scoring result that a person chose', 5);

ALTER TABLE ai_run ADD COLUMN auto_apply INTEGER NOT NULL DEFAULT 0 CHECK (auto_apply IN (0, 1));
ALTER TABLE ai_run ADD COLUMN applied_manually INTEGER NOT NULL DEFAULT 0 CHECK (applied_manually IN (0, 1));
-- The person who applied it, when there is one: a service token has no user.
ALTER TABLE ai_run ADD COLUMN applied_by TEXT REFERENCES app_user(id);
ALTER TABLE ai_run ADD COLUMN apply_skipped TEXT;  -- SRT domain: APPLY_SKIP

ALTER TABLE ai_run_answer ADD COLUMN kept_reason TEXT;  -- SRT domain: KEPT_REASON
ALTER TABLE ai_run_answer ADD COLUMN kept_value TEXT;
ALTER TABLE ai_run_fact ADD COLUMN kept_reason TEXT;  -- SRT domain: KEPT_REASON
ALTER TABLE ai_run_fact ADD COLUMN kept_value TEXT;

-- A start of the proposals job that names a result is held only against a start that named the same
-- one, so it has a record of its own and never holds back the job of a completed agreement.
ALTER TABLE agreement ADD COLUMN proposals_chosen TEXT;
ALTER TABLE agreement ADD COLUMN proposals_chosen_at TEXT;

-- A question that a person cleared, which automation does not fill.
CREATE TABLE rubric_cleared (
    company_id   TEXT NOT NULL REFERENCES company(id) ON DELETE CASCADE,
    criterion_id TEXT NOT NULL REFERENCES rubric_criterion(id),
    cleared_by   TEXT REFERENCES app_user(id),
    cleared_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    PRIMARY KEY (company_id, criterion_id)
);

-- A fact key whose current fact a person deleted: no fact of another source than MANUAL is current for it.
CREATE TABLE fact_cleared (
    company_id TEXT NOT NULL REFERENCES company(id) ON DELETE CASCADE,
    key        TEXT NOT NULL CHECK (key = lower(key)),
    cleared_by TEXT REFERENCES app_user(id),
    cleared_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    PRIMARY KEY (company_id, key)
);
