# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""Reports on the models with no company named. The counts are
specs/094-model-report-counts/spec.md, and the findings one by one specs/095-model-report-findings/spec.md."""

import json
import re
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import Query, Request
from fastapi.responses import JSONResponse

import contract
from contract import Items, Page
from core import Cursor, app, db, failed, page, read_page
from roles import READ, action
from scoring import Row

Finding = Literal["STRONG", "WEAK", "NOT_SURE", "NOT_RATED", "NO_EVIDENCE"]

# One row for each question that a model judged in a scoring run. An answer that code took from a fact (basis FACT)
# is no model's finding, and an older run with no basis or reason says nothing.
FINDINGS = (
    "(SELECT ai_run_id, criterion_id, basis AS finding, 1 AS counted, value AS said, probability, evidence,"
    " evidence_needed, rationale AS words, question AS asked FROM ai_run_answer WHERE basis IN ('STRONG', 'WEAK', 'NOT_RATED')"
    " UNION ALL SELECT ai_run_id, criterion_id, CASE reason WHEN 'WEAK_EVIDENCE' THEN 'WEAK' ELSE reason END, 0,"
    " leaning, leaning_probability, evidence, evidence_needed, note, question FROM ai_run_unknown"
    " WHERE reason IN ('WEAK_EVIDENCE', 'NOT_SURE', 'NO_EVIDENCE'))"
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
        f"SELECT {FINDING_COLUMNS}, {ANSWER} AS answer, COUNT(*) AS findings, COUNT(DISTINCT (SELECT x.company_id FROM property x WHERE x.id = r.property_id)) AS companies"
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


# ---- The findings one by one, with their words ---------------------------------------------------

REMOVED = "[removed]"
# Shapes that point to somebody, whoever's they are: an address on the web, an email address, a domain, a telephone number.
SHAPES = re.compile(
    r"https?://[^\s\"'<>)\]]+|\bwww\.[^\s\"'<>)\]]+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+"
    r"|\b(?:[a-z0-9-]+\.)+(?:com|net|org|biz|info|us|co|io|example)\b(?:/[^\s\"'<>)\]]*)?"
    r"|(?<!\w)(?:\+?1[ .-]?)?(?:\(\d{3}\)[ .-]?|\d{3}[ .-])\d{3}[ .-]\d{4}(?!\d)",
    re.IGNORECASE,
)
LEGAL_ENDING = re.compile(r"[\s,]+(?:llc|l\.l\.c\.|inc|incorporated|co|company|corp|corporation|ltd|pllc|pc|pa|llp)\.?$", re.IGNORECASE)
# The keys of free text whose value names a product and not a company.
PLAIN_KEYS = {"cms"}
NUMBER_LIKE = re.compile(r"[0-9.-]+")
# Only free text points to a company: the value of a well-known key of any other type is an ordinary word,
# number, or date, and removing it would spoil the explanation. A key nobody knows is treated as free text.
FREE_TEXT = "NOT IN (SELECT key FROM enrichment_key WHERE value_type != 'TEXT')"
# What is known to point to a company, for the companies of one page. The ids are one JSON value, because the
# database takes at most 100 bound values in a statement.
IDENTIFIERS = (
    "WITH asked AS (SELECT value AS id FROM json_each(?))"
    " SELECT c.id AS company_id, 'COMPANY' AS kind, j.key AS key, j.value AS value FROM company c,"
    " json_each(json_object('name', c.name, 'email', c.email, 'phone', c.phone,"
    " 'street', c.street, 'city', c.city, 'postal_code', c.postal_code)) j WHERE c.id IN (SELECT id FROM asked)"
    # The sites of every property of the company (specs/126-properties/spec.md).
    " UNION ALL SELECT p.company_id, 'COMPANY', j.key, j.value FROM property p,"
    " json_each(json_object('website', p.website, 'domain', p.domain)) j WHERE p.company_id IN (SELECT id FROM asked)"
    " UNION ALL SELECT p.company_id, 'CONTACT', j.key, j.value FROM contact p,"
    " json_each(json_object('name', p.name, 'email', p.email, 'phone', p.phone)) j WHERE p.company_id IN (SELECT id FROM asked)"
    " UNION ALL SELECT p.company_id, 'FACT', f.key, f.value FROM enrichment_fact f JOIN property p ON p.id = f.property_id"
    f" WHERE p.company_id IN (SELECT id FROM asked) AND f.key {FREE_TEXT}"
    " UNION ALL SELECT p.company_id, 'FACT', n.key, n.value FROM ai_run_fact n JOIN ai_run x ON x.id = n.ai_run_id JOIN property p ON p.id = x.property_id"
    f" WHERE p.company_id IN (SELECT id FROM asked) AND n.key {FREE_TEXT}"
)


def identifiers(rows: list[Row]) -> tuple[set[str], set[str]]:
    """The words to remove for one company: those removed in any case, and the parts of a contact's name,
    which are removed only as they are written, so that a name such as May leaves the word may."""
    whole: set[str] = set()
    parts: set[str] = set()
    for row in rows:
        value = str(row["value"] or "").strip()
        if row["kind"] == "FACT" and (row["key"] in PLAIN_KEYS or value.upper() == "YES" or NUMBER_LIKE.fullmatch(value)):
            continue
        if len(value) < 3:
            continue
        whole.add(value)
        if row["key"] == "name" and row["kind"] == "COMPANY":
            whole.add(LEGAL_ENDING.sub("", value))
        if row["key"] == "name" and row["kind"] == "CONTACT":
            parts.update(part for part in re.split(r"[\s,]+", value) if len(part) >= 3)
    return {word for word in whole if len(word) >= 3}, parts


def redact(text: str | None, words: tuple[set[str], set[str]]) -> str | None:
    """The text without what is known to point to the company. This lowers the chance that a company is
    recognized; it cannot remove it, because free text can describe a company in any words."""
    if text is None:
        return None
    text = SHAPES.sub(REMOVED, text)
    for found, flags in zip(words, (re.IGNORECASE, 0)):
        if found:
            longest = "|".join(re.escape(word) for word in sorted(found, key=len, reverse=True))
            text = re.sub(rf"(?<!\w)(?:{longest})(?!\w)", REMOVED, text, flags=flags)
    return text


@app.get("/api/v1/reports/models/findings", response_model=Page[contract.ModelFinding])
@action(READ)
async def model_findings(
    request: Request,
    ai_model_id: ModelId = None,
    criterion_id: CriterionId = None,
    finding: FindingKind = None,
    since: Since = None,
    until: Until = None,
    limit: int = Query(50, ge=1, le=100),
    cursor: Cursor = 0,
) -> JSONResponse:
    database = db(request)
    where, params = chosen(ai_model_id, criterion_id, finding, since, until)
    sql = (
        f"SELECT {FINDING_COLUMNS}, {ANSWER} AS answer, f.asked AS question_asked, f.probability, f.evidence, f.evidence_needed,"
        " f.words AS explanation, substr(r.created_at, 1, 10) AS run_date, r.user_rating AS run_rating, (SELECT x.company_id FROM property x WHERE x.id = r.property_id) AS company_id"
        f"{FINDINGS_FROM}{where} ORDER BY r.created_at DESC, r.id, c.section, c.sort_order, c.id"
    )
    try:
        result = await read_page(database, sql, [*params], limit, cursor)
    except Exception as e:
        return failed(request, "model_findings", e)
    rows: list[Row] = result["results"]
    # Without the words to remove, no explanation is given: a failure here fails the request.
    try:
        companies = sorted({row["company_id"] for row in rows})
        found = await database.prepare(IDENTIFIERS).bind(json.dumps(companies)).all()
        known: dict[str, list[Row]] = {company: [] for company in companies}
        for row in found["results"]:
            known[row["company_id"]].append(row)
        words = {company: identifiers(its) for company, its in known.items()}
        items = [
            {
                **{key: value for key, value in row.items() if key != "company_id"},
                "counted": bool(row["counted"]),
                "question_asked": redact(row["question_asked"], words[row["company_id"]]),
                "explanation": redact(row["explanation"], words[row["company_id"]]),
            }
            for row in rows
        ]
    except Exception as e:
        return failed(request, "redact_findings", e)
    return page({"results": items, "total": result["total"]}, limit, cursor)
