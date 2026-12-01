-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: remove_test_data.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- Every record that testing made before the moment below is removed, in the preview and in
-- production (Ed, 2026-12-01; specs/074-prev-like-prod/spec.md, FR-012). Carmen is not live.
-- What is made after that moment is kept, also under production, which this reaches at the merge.
-- Kept: users, settings, the rubric, the services, the fact keys, the code lists, and the AI models
-- in use. Stored files are not in the database and are removed apart from this.
-- The order is what the foreign keys allow.

DELETE FROM notification WHERE created_at < '2026-12-01T07:17:03Z';
DELETE FROM task WHERE company_id IN (SELECT id FROM company WHERE created_at < '2026-12-01T07:17:03Z')
    OR (company_id IS NULL AND created_at < '2026-12-01T07:17:03Z');
DELETE FROM activity WHERE company_id IN (SELECT id FROM company WHERE created_at < '2026-12-01T07:17:03Z');
DELETE FROM document WHERE company_id IN (SELECT id FROM company WHERE created_at < '2026-12-01T07:17:03Z');
UPDATE agreement SET parent_agreement_id = NULL WHERE company_id IN (SELECT id FROM company WHERE created_at < '2026-12-01T07:17:03Z');
DELETE FROM agreement WHERE company_id IN (SELECT id FROM company WHERE created_at < '2026-12-01T07:17:03Z');
DELETE FROM ai_run WHERE company_id IN (SELECT id FROM company WHERE created_at < '2026-12-01T07:17:03Z');
DELETE FROM company WHERE created_at < '2026-12-01T07:17:03Z';
DELETE FROM import_batch WHERE created_at < '2026-12-01T07:17:03Z'
    AND NOT EXISTS (SELECT 1 FROM company WHERE company.import_batch_id = import_batch.id);

-- The models that were tried and not kept, which stayed only because runs named them.
DELETE FROM ai_model WHERE active = 0
    AND model_id IN ('@cf/cloudflare/clef', '@cf/cloudflare/clef-flash', '@cf/qwen/qwen3.8-27b', '@cf/google/gemma-4-26b-a4b-it', '@cf/zai-org/glm-4.7-flash')
    AND NOT EXISTS (SELECT 1 FROM ai_run WHERE ai_run.ai_model_id = ai_model.id);
