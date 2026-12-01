-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: add_ai_models.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- Issue #165, specs/072-add-ai-models/spec.md. This only adds, so the code that is running while
-- production is migrated keeps working: it shows the two decision models as not runnable.

INSERT INTO srt (domain, code, label, description, sort_order) VALUES
  ('AI_PROVIDER', 'WORKERS_AI_DECISION', 'Cloudflare decision models', 'Decision models such as Clef, through the AI binding; scoring only', 5);

-- Every sort order is after the older models, so the models the proposals job tries by default do
-- not change. A row somebody already added for the same provider and model id is left as it is.
INSERT INTO ai_model (id, provider, model_id, label, can_research, can_score, web_search, active, sort_order, notes) VALUES
  ('00000000-0000-4000-8000-000000000007', 'CLAUDE', 'claude-haiku-5-5', 'Claude Haiku 5.5', 1, 1, 1, 1, 7,
     'Research uses web search. A low-cost Claude model.'),
  ('00000000-0000-4000-8000-000000000008', 'WORKERS_AI', '@cf/deepseek-ai/deepseek-v4.1-flash-1017', 'DeepSeek V4.1 Flash', 1, 1, 0, 1, 8,
     'No web search: reads fetched pages. Needs the Workers Paid plan.'),
  ('00000000-0000-4000-8000-000000000010', 'WORKERS_AI', '@cf/google/gemma-4-26b-a4b-it', 'Gemma 4 26B', 1, 1, 0, 1, 9,
     'No web search: reads fetched pages.'),
  ('00000000-0000-4000-8000-000000000011', 'WORKERS_AI', '@cf/zai-org/glm-4.7-flash', 'GLM-4.7-Flash', 1, 1, 0, 1, 10,
     'No web search: reads fetched pages.'),
  ('00000000-0000-4000-8000-000000000012', 'WORKERS_AI', '@cf/qwen/qwen3.8-27b', 'Qwen 3.8 27B', 1, 1, 0, 1, 11,
     'No web search: reads fetched pages.'),
  ('00000000-0000-4000-8000-000000000013', 'WORKERS_AI_DECISION', '@cf/cloudflare/clef', 'Clef', 0, 1, 0, 1, 12,
     'Scoring only. Uses the thresholds set for Jev, which are not yet compared for this model.'),
  ('00000000-0000-4000-8000-000000000014', 'WORKERS_AI_DECISION', '@cf/cloudflare/clef-flash', 'Clef-flash', 0, 1, 0, 1, 13,
     'Scoring only. A small context window: long material is refused. Uses the thresholds set for Jev.')
ON CONFLICT (provider, model_id) DO NOTHING;
