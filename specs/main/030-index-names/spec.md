<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Rename the indexes to the naming rule

**Feature Branch**: `93-index-names`

**Created**: 2026-11-29

**Status**: Written and checked. The migration is applied to the preview and the production database after this is merged, as Ed asked on 2026-11-29.

**Input**: Issue #93. Constitution 2.2.0 added the rule that an index is named with the full name of its table, then its columns in order, then `_idx`, or `_uq` when it is unique, and left older indexes as they were. Ed asked on 2026-11-29 that every index in place be reviewed and renamed where its name does not follow the rule.

## User Scenarios and Testing

### User Story 1 - An index's name says what it covers (Priority: P3)

**Independent Test**: `python3 tools/check_schemas.py` prints `[PASS] every index is named by its table and its columns`.

**Acceptance Scenarios**:

1. **Given** the schema after every migration,\
   **When** the names of its indexes are compared with their tables and columns,\
   **Then** every one follows the rule.
2. **Given** a later migration that adds an index under another kind of name,\
   **When** `tools/check_schemas.py` runs,\
   **Then** it fails and names the index and the name it should have.

## Requirements

- **FR-001**: The migration `0033_index_names` drops each of the 25 indexes below and makes it again under its new name, with the same table, the same columns, and the same condition.
- **FR-002**: The 6 indexes that already follow the rule are not touched: `company_name_idx`, `company_stage_idx`, `contact_email_idx`, `contact_phone_idx`, `deal_stage_idx`, and `enrichment_fact_key_idx`.
- **FR-003**: `tools/check_schemas.py` checks the name of every index against the rule.
- **FR-007**: An index with a condition (`WHERE`) adds one word for that condition before the ending, and an index with no condition adds none (Ed, 2026-11-30). A name built from the columns alone would say something false: `contact_company_id_uq` reads as one contact for each company, where the index allows one primary contact. The two conditional indexes are `contact_company_id_primary_uq` and `company_domain_active_uq`. The checker holds that the word is there, or is not; it cannot judge the word.
- **FR-004**: The constitution, principle V, no longer exempts an index made before version 2.2.0, and says that the checker fails for a name that breaks the rule. Its version is 2.3.0 (MINOR: the rule now covers every index).
- **FR-005**: No table, column, or stored value changes. `andexor-carmen-api` names no index in its code.
- **FR-006**: The migration is applied to the preview database first and then to the production database, after this is merged.

## The names

| Old name | New name |
|---|---|
| `activity_company_idx` | `activity_company_id_occurred_at_idx` |
| `activity_contact_idx` | `activity_contact_id_idx` |
| `activity_deal_idx` | `activity_deal_id_idx` |
| `agreement_company_idx` | `agreement_company_id_idx` |
| `agreement_end_idx` | `agreement_status_end_date_idx` |
| `agreement_parent_idx` | `agreement_parent_agreement_id_idx` |
| `ai_run_company_idx` | `ai_run_company_id_kind_created_at_idx` |
| `ai_run_model_idx` | `ai_run_ai_model_id_kind_idx` |
| `ai_run_fact_idx` | `ai_run_fact_ai_run_id_idx` |
| `company_domain_uq` | `company_domain_active_uq` |
| `company_scores_idx` | `company_fit_score_need_score_idx` |
| `contact_company_idx` | `contact_company_id_idx` |
| `contact_primary_uq` | `contact_company_id_primary_uq` |
| `deal_company_idx` | `deal_company_id_idx` |
| `document_agreement_idx` | `document_agreement_id_idx` |
| `document_company_idx` | `document_company_id_idx` |
| `enrichment_ai_run_idx` | `enrichment_fact_ai_run_id_idx` |
| `enrichment_company_idx` | `enrichment_fact_company_id_key_observed_at_idx` |
| `notification_created_idx` | `notification_kind_created_at_idx` |
| `rubric_answer_run_idx` | `rubric_answer_ai_run_id_idx` |
| `rubric_criterion_idx` | `rubric_criterion_section_service_id_sort_order_idx` |
| `srt_domain_idx` | `srt_domain_sort_order_idx` |
| `task_company_idx` | `task_company_id_idx` |
| `task_due_idx` | `task_status_due_date_idx` |
| `uptime_check_company_idx` | `uptime_check_company_id_checked_at_idx` |

## Success Criteria

- **SC-001**: `./tools/build_schema.sh && python3 tools/check_schemas.py` prints ALL PASS.
- **SC-002**: After the merge, both databases are at schema version 33, and neither holds an index under an old name.
