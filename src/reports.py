# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""Reports on the models with no company named. See specs/094-model-report-counts/spec.md."""

from datetime import date
from typing import Annotated, Any, Literal

from fastapi import Query, Request
from fastapi.responses import JSONResponse

import contract
from contract import Items
from core import app, db, failed
from roles import READ, action

Finding = Literal["STRONG", "WEAK", "NOT_SURE", "NOT_RATED"]

# One row for each question that a model judged in a scoring run. An answer that code took from a fact (basis FACT)
# is no model's finding, and an older run with no basis or reason says nothing.
FINDINGS = (
    "(SELECT ai_run_id, criterion_id, basis AS finding, 1 AS counted, value AS said, probability, evidence,"
    " evidence_needed, rationale AS words, question AS asked FROM ai_run_answer WHERE basis IN ('STRONG', 'WEAK', 'NOT_RATED')"
    " UNION ALL SELECT ai_run_id, criterion_id, CASE reason WHEN 'WEAK_EVIDENCE' THEN 'WEAK' ELSE 'NOT_SURE' END, 0,"
    " leaning, leaning_probability, evidence, evidence_needed, note, question FROM ai_run_unknown"
    " WHERE reason IN ('WEAK_EVIDENCE', 'NOT_SURE'))"
)
FINDINGS_FROM = f" FROM {FINDINGS} f JOIN ai_run r ON r.id = f.ai_run_id JOIN ai_model m ON m.id = r.ai_model_id JOIN rubric_criterion c ON c.id = f.criterion_id"
FINDING_COLUMNS = "r.ai_model_id, m.label AS model_label, m.provider, c.id AS criterion_id, c.section, c.prompt AS question, f.finding, f.counted"
# A number, such as a count of employees, can point to one company, so no report gives it.
ANSWER = "CASE WHEN c.answer_type = 'NUMBER' THEN NULL ELSE f.said END"

ModelId = Annotated[str | None, Query(description="Only this model.")]
CriterionId = Annotated[str | None, Query(description="Only this question.")]
FindingKind = Annotated[Finding | None, Query(description="Only this kind of finding.")]
Since = Annotated[date | None, Query(description="Only runs made on this day (UTC) or later, as YYYY-MM-DD.")]
Until = Annotated[date | None, Query(description="Only runs made on this day (UTC) or earlier, as YYYY-MM-DD.")]


def chosen(ai_model_id: str | None, criterion_id: str | None, finding: str | None, since: date | None, until: date | None) -> tuple[str, list[Any]]:
    """The WHERE clause of a report, and its values."""
    asked = (
        ("r.ai_model_id = ?", ai_model_id),
        ("f.criterion_id = ?", criterion_id),
        ("f.finding = ?", finding),
        ("substr(r.created_at, 1, 10) >= ?", since and since.isoformat()),
        ("substr(r.created_at, 1, 10) <= ?", until and until.isoformat()),
    )
    given = [(condition, value) for condition, value in asked if value]
    return " WHERE " + " AND ".join(["1 = 1", *(condition for condition, _ in given)]), [value for _, value in given]


@app.get("/api/v1/reports/models", response_model=Items[contract.ModelReportCount])
@action(READ)
async def model_report(
    request: Request,
    ai_model_id: ModelId = None,
    criterion_id: CriterionId = None,
    finding: FindingKind = None,
    since: Since = None,
    until: Until = None,
) -> JSONResponse:
    where, params = chosen(ai_model_id, criterion_id, finding, since, until)
    sql = (
        f"SELECT {FINDING_COLUMNS}, {ANSWER} AS answer, COUNT(*) AS findings, COUNT(DISTINCT r.company_id) AS companies"
        f"{FINDINGS_FROM}{where}"
        f" GROUP BY r.ai_model_id, c.id, f.finding, f.counted, {ANSWER}"
        " ORDER BY m.sort_order, m.label, m.id, c.section, c.sort_order, c.id, f.finding, f.counted DESC, answer"
    )
    try:
        result = await db(request).prepare(sql).bind(*params).all()
        items = [{**row, "counted": bool(row["counted"])} for row in result["results"]]
    except Exception as e:
        return failed(request, "model_report", e)
    return JSONResponse({"items": items})
