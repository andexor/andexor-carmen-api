-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: model_prices_and_retirement.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Issue #165, specs/072-add-ai-models/spec.md.
-- A list price is a whole number of millionths of a US dollar for one million tokens (money is a
-- whole number here, and a price such as $0.042 is no whole number of cents). NULL is not known; 0 is free.
-- The prices are the list prices of 2026-11-30.

ALTER TABLE ai_model ADD COLUMN input_microusd_per_mtok INTEGER CHECK (input_microusd_per_mtok >= 0);
ALTER TABLE ai_model ADD COLUMN output_microusd_per_mtok INTEGER CHECK (output_microusd_per_mtok >= 0);

UPDATE ai_model SET input_microusd_per_mtok = 2000000, output_microusd_per_mtok = 10000000 WHERE provider = 'CLAUDE' AND model_id = 'claude-sonnet-5-5';
UPDATE ai_model SET input_microusd_per_mtok = 350000, output_microusd_per_mtok = 750000 WHERE provider = 'WORKERS_AI' AND model_id = '@cf/openai/gpt-oss-120b';
UPDATE ai_model SET input_microusd_per_mtok = 1400000, output_microusd_per_mtok = 4400000 WHERE provider = 'WORKERS_AI' AND model_id = '@cf/zai-org/glm-5.3';
UPDATE ai_model SET input_microusd_per_mtok = 300000, output_microusd_per_mtok = 1200000 WHERE provider = 'WORKERS_AI' AND model_id = '@cf/deepseek-ai/deepseek-v4.1-flash-1017';
UPDATE ai_model SET input_microusd_per_mtok = 42000, output_microusd_per_mtok = 0 WHERE provider = 'TYPESAFE' AND model_id = 'jev-1.14.0';

UPDATE ai_model SET input_microusd_per_mtok = 100000, output_microusd_per_mtok = 500000,
       notes = 'Research uses web search, which costs $10 for 1,000 searches on top of the token price. Above 100,000 prompt tokens the price is $0.50 in and $2.50 out. Its search has failed in some runs, and such a run fails.'
 WHERE id = '00000000-0000-4000-8000-000000000007';

-- Llama 3.3 70B answered no scoring question (specs/011-ai-adapter-workers-ai/spec.md), so it only researches.
UPDATE ai_model SET can_score = 0, input_microusd_per_mtok = 293000, output_microusd_per_mtok = 2253000
 WHERE id = '00000000-0000-4000-8000-000000000004';
UPDATE setting SET value = '00000000-0000-4000-8000-000000000001'
 WHERE key = 'ai.default_scoring_model' AND value = '00000000-0000-4000-8000-000000000004';

-- Models that were tried and are not kept: Hermes, GLM-4.7-Flash,
-- Qwen 3.8, Gemma 4 26B (too slow), Clef, and Clef-flash. A default that names one goes back to Claude Sonnet.
UPDATE setting SET value = '00000000-0000-4000-8000-000000000001'
 WHERE key IN ('ai.default_research_model', 'ai.default_scoring_model') AND value IN (
  '00000000-0000-4000-8000-000000000005',
  '00000000-0000-4000-8000-000000000010', '00000000-0000-4000-8000-000000000011', '00000000-0000-4000-8000-000000000012', '00000000-0000-4000-8000-000000000013',
  '00000000-0000-4000-8000-000000000014');

-- A model with no run is removed.
DELETE FROM ai_model WHERE id IN (
  '00000000-0000-4000-8000-000000000005',
  '00000000-0000-4000-8000-000000000010', '00000000-0000-4000-8000-000000000011', '00000000-0000-4000-8000-000000000012', '00000000-0000-4000-8000-000000000013',
  '00000000-0000-4000-8000-000000000014')
  AND NOT EXISTS (SELECT 1 FROM ai_run WHERE ai_run.ai_model_id = ai_model.id);

-- A model that has runs stays for its history, disabled. A run is never removed.
UPDATE ai_model SET active = 0, notes = 'Retired: see specs/072-add-ai-models/spec.md. Kept because earlier runs name it.'
 WHERE id IN (
  '00000000-0000-4000-8000-000000000005',
  '00000000-0000-4000-8000-000000000010', '00000000-0000-4000-8000-000000000011', '00000000-0000-4000-8000-000000000012', '00000000-0000-4000-8000-000000000013',
  '00000000-0000-4000-8000-000000000014');

UPDATE ai_model SET notes = 'Research uses web search, which costs $10 for 1,000 searches on top of the token price.'
 WHERE id = '00000000-0000-4000-8000-000000000001';

-- No code runs the decision models any more. The code stays, because retired rows name it.
UPDATE srt SET active = 0 WHERE domain = 'AI_PROVIDER' AND code = 'WORKERS_AI_DECISION';

-- The longest one AI run may take (the code's fallback is the same number).
INSERT INTO setting (key, value, description) VALUES
  ('ai.run.timeout_seconds', '300', 'The longest one AI run may take, in seconds, before it fails. From 30 to 600')
ON CONFLICT (key) DO NOTHING;
