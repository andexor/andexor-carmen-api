-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: index_names.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- Constitution 2.2.0, principle V: an index is named with the full name of its table, then its
-- columns in order, then _idx, or _uq when it is unique. An index with a condition (WHERE) adds
-- one word for the condition before that ending. These 25 indexes were made before that
-- rule. Each is dropped and made again under its new name, with the same table, the same columns,
-- and the same condition; nothing else changes. The other 6 indexes already follow the rule.
-- Issue #93.

DROP INDEX activity_company_idx;
CREATE INDEX activity_company_id_occurred_at_idx ON activity(company_id, occurred_at);

DROP INDEX activity_contact_idx;
CREATE INDEX activity_contact_id_idx ON activity(contact_id);

DROP INDEX activity_deal_idx;
CREATE INDEX activity_deal_id_idx ON activity(deal_id);

DROP INDEX agreement_company_idx;
CREATE INDEX agreement_company_id_idx ON agreement(company_id);

DROP INDEX agreement_end_idx;
CREATE INDEX agreement_status_end_date_idx ON agreement(status, end_date);

DROP INDEX agreement_parent_idx;
CREATE INDEX agreement_parent_agreement_id_idx ON agreement(parent_agreement_id);

DROP INDEX ai_run_company_idx;
CREATE INDEX ai_run_company_id_kind_created_at_idx ON ai_run(company_id, kind, created_at);

DROP INDEX ai_run_model_idx;
CREATE INDEX ai_run_ai_model_id_kind_idx ON ai_run(ai_model_id, kind);

DROP INDEX ai_run_fact_idx;
CREATE INDEX ai_run_fact_ai_run_id_idx ON ai_run_fact(ai_run_id);

DROP INDEX company_domain_uq;
CREATE UNIQUE INDEX company_domain_active_uq ON company(domain) WHERE domain IS NOT NULL AND archived_at IS NULL;

DROP INDEX company_scores_idx;
CREATE INDEX company_fit_score_need_score_idx ON company(fit_score, need_score);

DROP INDEX contact_company_idx;
CREATE INDEX contact_company_id_idx ON contact(company_id);

DROP INDEX contact_primary_uq;
CREATE UNIQUE INDEX contact_company_id_primary_uq ON contact(company_id) WHERE is_primary = 1;

DROP INDEX deal_company_idx;
CREATE INDEX deal_company_id_idx ON deal(company_id);

DROP INDEX document_agreement_idx;
CREATE INDEX document_agreement_id_idx ON document(agreement_id);

DROP INDEX document_company_idx;
CREATE INDEX document_company_id_idx ON document(company_id);

DROP INDEX enrichment_ai_run_idx;
CREATE INDEX enrichment_fact_ai_run_id_idx ON enrichment_fact(ai_run_id);

DROP INDEX enrichment_company_idx;
CREATE INDEX enrichment_fact_company_id_key_observed_at_idx ON enrichment_fact(company_id, key, observed_at);

DROP INDEX notification_created_idx;
CREATE INDEX notification_kind_created_at_idx ON notification(kind, created_at);

DROP INDEX rubric_answer_run_idx;
CREATE INDEX rubric_answer_ai_run_id_idx ON rubric_answer(ai_run_id);

DROP INDEX rubric_criterion_idx;
CREATE INDEX rubric_criterion_section_service_id_sort_order_idx ON rubric_criterion(section, service_id, sort_order);

DROP INDEX srt_domain_idx;
CREATE INDEX srt_domain_sort_order_idx ON srt(domain, sort_order);

DROP INDEX task_company_idx;
CREATE INDEX task_company_id_idx ON task(company_id);

DROP INDEX task_due_idx;
CREATE INDEX task_status_due_date_idx ON task(status, due_date);

DROP INDEX uptime_check_company_idx;
CREATE INDEX uptime_check_company_id_checked_at_idx ON uptime_check(company_id, checked_at);
