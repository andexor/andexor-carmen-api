# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""Andexor Carmen API: the FastAPI application.

Every request except the health check is identified first (identify), then the route's declared
action is checked against the caller's role (authorize). See specs/001-skeleton-and-pipeline/spec.md.
Companies, contacts, and the reference codes: specs/002-companies-and-contacts/spec.md.
The timeline and tasks: specs/003-activities-and-tasks/spec.md.
Services, the rubric, and scores: specs/004-services-rubric-and-scoring/spec.md.
Enrichment facts: specs/005-enrichment-facts/spec.md.
The Today view: specs/006-today/spec.md.
Deals: specs/007-deals/spec.md.
Agreements and documents: specs/008-agreements-and-documents/spec.md.
AI models and runs: specs/009-ai-runs/spec.md.
CSV import: specs/013-csv-import/spec.md.
Machine methods: specs/014-machine-methods/spec.md.
The scheduler and notifications: specs/015-scheduler-and-notifications/spec.md.
Settings: specs/016-settings/spec.md.
The renewal policy of an agreement: specs/024-renewal-policy/spec.md.
Cross-Origin Resource Sharing (CORS): specs/017-cors/spec.md.

This module holds the routes of the records. The others are in core.py (the application object, the
caller, and the shared helpers), outbox.py, scores.py, runs.py, csv_import.py, uptime.py,
reports.py, proposals.py, and scheduler.py (specs/071-audit-quality-fixes/spec.md).

Error handling rule (constitution, Principle VIII): every step that can raise is inside its own
inline try/except, which logs the step, the error, and the line. Detail stays in the log.
"""


import hashlib
import json
import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated, Any, Literal, cast

from fastapi import Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

import access
import ai
import contract
import models
import csv_import
import auto_runs
import properties
import logos
import ownership  # noqa: F401  # pyright: ignore[reportUnusedImport]  # registers its routes
import notes  # noqa: F401  # pyright: ignore[reportUnusedImport]  # registers its routes
import pending
import questions
import preferences  # noqa: F401  # pyright: ignore[reportUnusedImport]  # registers its routes
import reports  # noqa: F401  # pyright: ignore[reportUnusedImport]  # registers its routes
import scheduler
import stages
import uptime
from contract import Items, Page, takes
from core import (
    ListQuery,
    read_lists,
    read_page,
    Cursor,
    FACT_COLUMNS,
    FACT_COMPANY,
    MOVED,
    CHECKER_FACTS,
    COMPANY_ROW,
    stage_of,
    held_by,
    OWN_FACTS,
    NEWEST_FACT,
    ForProperty,
    PROPERTY_OF,
    current_facts,
    named_property,
    property_of,
    move_score_mark,
    pipeline_mark,
    NOW,
    RUBRIC_FROM,
    RUBRIC_OFFERINGS,
    RUBRIC_SERVICES,
    RUBRIC_ORDER,
    answer_property,
    StepFailed,
    TODAY_LEADS,
    TODAY_RENEWING,
    TODAY_TASKS,
    TODAY_UNSCORED,
    agreement_label,
    answer_subject,
    app,
    audit,
    bucket,
    company_label,
    db,
    db_status,
    duplicate,
    edit_guard,
    error,
    failed,
    held,
    insert,
    log_change,
    log_error,
    logger,
    may_delete,
    page,
    reread,
    platform_page_rules,
    takes_over,
    unknown_code,
    update,
    with_links,
    utc_now,
    failed_delete,
)
from proposals import queue_proposals
from records import (
    ACTIVITY_CODES,
    ACTIVITY_FIELDS,
    AGREEMENT_CODES,
    AGREEMENT_FIELDS,
    AUTOMATIC_KINDS,
    BadBody,
    COMPANY_CODES,
    COMPANY_COLUMNS,
    COMPANY_FIELDS,
    ON_PRIMARY_PROPERTY,
    CONTACT_CODES,
    CONTACT_FIELDS,
    CRITERION_CODES,
    CRITERION_FIELDS,
    OFFERING_FIELDS,
    DEAL_CODES,
    DEAL_FIELDS,
    FACT_FIELDS,
    MODEL_CODES,
    MODEL_FIELDS,
    MODEL_PRICES,
    RENEWAL_COLUMNS,
    RESERVED_SOURCES,
    SCREEN_FIELDS,
    SERVICE_CODES,
    SERVICE_FIELDS,
    TASK_CODES,
    TASK_FIELDS,
    Values,
    add_months,
    clean,
    derive_domain,
    download_header,
    fact_key,
    owned_fact,
    fact_value,
    file_name_of,
    id_list,
    iso_date,
    local_date,
    new_service_id,
    price_problem,
    primary_change,
    renewal_problem,
    screen_rule_problem,
    setting_problem,
    whole_setting,
)
from roles import DELETE, MACHINE, MANAGE, READ, WRITE, action
from scores import (
    COMPANY_ANSWERS,
    SCORED_PROPERTIES,
    answers_by_property,
    RESCORE,
    RESCORE_AUTO,
    RESCORE_FAILURES,
    SCORED_COMPANY,
    SCORE_TRIES,
    SERVICE_SCORES_OF,
    queue_rescore,
    read_for_scoring,
    rescore_after,
    rescore_mark,
    score_writes,
    scores_body,
    scores_moved,
)
from runs import RUN_COUNTS, by_the_facts, decided_facts
from stages import property_stage_move
from scoring import DEFAULT_THRESHOLDS, Row, about, effect, in_use as questions_in_use, need_reason, points, quick_reason, score_company, valid_config

# ---- Reference codes -----------------------------------------------------------------------------

@app.get("/api/v1/srt", response_model=Items[models.Srt])
@action(READ)
async def list_srt(request: Request) -> JSONResponse:
    sql = "SELECT domain, code, label, description, sort_order FROM srt WHERE active = 1 ORDER BY domain, sort_order, code"
    try:
        result = await db(request).prepare(sql).all()
    except Exception as e:
        return failed(request, "list_srt", e)
    return JSONResponse({"items": result["results"]})


# ---- Users ---------------------------------------------------------------------------------------

@app.get("/api/v1/users", response_model=Items[models.AppUser])
@action(READ)
async def list_users(request: Request) -> JSONResponse:
    sql = "SELECT id, email, display_name, role, active, created_at FROM app_user ORDER BY display_name COLLATE NOCASE NULLS LAST, email"
    try:
        result = await db(request).prepare(sql).all()
    except Exception as e:
        return failed(request, "list_users", e)
    return JSONResponse({"items": result["results"]})


# ---- Companies -----------------------------------------------------------------------------------

MAX_VALUES = 20  # values of one filter in one request
# The values of one filter are bound as one JSON list. D1 takes at most 100 bound values in a statement,
# and seven filters of 20 values with a search would pass that if each value were bound by itself.
ANY_OF = "IN (SELECT value FROM json_each(?))"
FACET_MOST = 100  # options of an open filter (a place, a ZIP code) in one answer; the total says how many there are

# City with state, as one value: "Atlanta, GA". A company with only one of the two has that one.
PLACE = "NULLIF(trim(COALESCE(city, '') || CASE WHEN city IS NOT NULL AND region IS NOT NULL THEN ', ' ELSE '' END || COALESCE(region, '')), '')"

# The filters that take several values: the name of each, and what its values are compared with
# (specs/106-company-list-filters/spec.md). Any value of one filter matches; the filters together narrow.
COMPANY_FILTERS = {
    "stage": stage_of("company"),  # the combined stage of its properties (specs/126-properties/spec.md, decision 5)
    "source": "source",
    "recommendation": "recommendation",
    "geographic_scale": "geographic_scale",
    "place": PLACE,
    "postal_code": "postal_code",
    "pending": pending.STATE,  # whether work is on its way (specs/127-pending-data/spec.md)
}
# The filters whose value can be missing. Each has one more option, UNKNOWN, for the companies with no
# value: no recommendation yet, no city and state, no ZIP code. (A geographic scale is never missing:
# UNKNOWN is one of its codes.)
UNKNOWN = "UNKNOWN"
UNKNOWN_OPTION = ("recommendation", "place", "postal_code")

# The filters whose options are the codes of an SRT domain: every code is an option, also one that matches nothing.
CODED_FILTERS = {"stage": "PROPERTY_STAGE", "source": "LEAD_SOURCE", "recommendation": "RECOMMENDATION", "geographic_scale": "GEOGRAPHIC_SCALE", "pending": "PENDING_STATE"}


def needs_service(which: str) -> str:
    """Whether a company needs a service: its Need for it is at or above the threshold that makes a Reach
    out (specs/089-need-service-filter/spec.md). which names the service or services in SQL."""
    return (
        "EXISTS (SELECT 1 FROM company_service cs JOIN service needed ON needed.id = cs.service_id"
        f" WHERE cs.company_id = company.id AND cs.service_id {which} AND needed.active = 1 AND cs.need_score >="
        " COALESCE((SELECT CAST(value AS REAL) FROM setting WHERE key = 'score.reach_out.min_need'), 60))"
    )


TASK_ORDER = "due_date IS NULL, due_date, created_at, id"  # soonest first, undated last


# The open task that is due first, and the latest entry of any kind that is not dated ahead (specs/088-company-next-task/spec.md).
LIST_EXTRAS = (
    "(SELECT json_object('id', id, 'title', title, 'due_date', due_date) FROM task"
    f" WHERE company_id = company.id AND status = 'OPEN' ORDER BY {TASK_ORDER} LIMIT 1) AS next_task,"
    " (SELECT MAX(occurred_at) FROM activity WHERE company_id = company.id"
    " AND julianday(occurred_at) <= julianday('now')) AS last_activity_at,"
    # The oldest open question: a screen shows it as the next task when no open task has a due date.
    f" {questions.NEXT_QUESTION},"
    # The service whose scores are the company's, by the name it has now (specs/110-service-scores/spec.md).
    " (SELECT json_object('id', id, 'name', name) FROM service WHERE id = company.lead_service_id) AS lead_service,"
    # The items of work whose data has not arrived yet (specs/127-pending-data/spec.md).
    f" {pending.PENDING_COUNT} AS pending"
)


# What the list can be sorted by: the expression, and the direction when none is asked for. A stage is
# in the order of its codes. A recommendation is ranked, so that descending puts Reach out first.
SORTS: dict[str, tuple[str, str]] = {
    "name": ("name COLLATE NOCASE", "asc"),
    "created": ("created_at", "desc"),
    "fit": ("fit_score", "desc"),
    "need": ("need_score", "desc"),
    "place": (f"{PLACE} COLLATE NOCASE", "asc"),
    "postal_code": ("postal_code", "asc"),
    "stage": (f"(SELECT sort_order FROM srt WHERE domain = 'PROPERTY_STAGE' AND code = {stage_of('company')})", "asc"),
    "recommendation": ("(SELECT -sort_order FROM srt WHERE domain = 'RECOMMENDATION' AND code = company.recommendation)", "desc"),
    "next_task": (f"(SELECT due_date FROM task WHERE company_id = company.id AND status = 'OPEN' ORDER BY {TASK_ORDER} LIMIT 1)", "asc"),
    "last_activity": ("(SELECT MAX(occurred_at) FROM activity WHERE company_id = company.id AND julianday(occurred_at) <= julianday('now'))", "desc"),
}


def order_by(sort: str, order: str | None) -> str:
    """The ORDER BY of the company list. An empty value comes last in either direction, and companies
    that are equal are in the order of their names."""
    expression, usual = SORTS[sort]
    return f"({expression}) IS NULL, {expression} {(order or usual).upper()}, name COLLATE NOCASE, id"


def company_where(chosen: dict[str, list[str]], needs: list[str], owner_id: str | None, archived: bool, q: str | None, leave: str | None = None) -> tuple[str, list[Any]]:
    """The conditions of the company list and the values they bind. leave names one filter that is left
    out: the count of a filter's option is made with every other filter applied."""
    where = ["archived_at IS NOT NULL" if archived else "archived_at IS NULL"]
    params: list[Any] = []
    for name, values in chosen.items():
        if values and name != leave:
            known = f"{COMPANY_FILTERS[name]} {ANY_OF}"
            where.append(f"({known} OR {COMPANY_FILTERS[name]} IS NULL)" if name in UNKNOWN_OPTION and UNKNOWN in values else known)
            params.append(json.dumps(values))
    if owner_id is not None:
        where.append("owner_id = ?")
        params.append(owner_id)
    if needs and leave != "need_service_id":
        where.append(needs_service(ANY_OF))
        params.append(json.dumps(needs))
    if q:
        digits = phone_digits(q)
        where.append(
            # Not LIKE: D1 refuses a LIKE pattern over 50 bytes. The database lowercases both sides.
            "(instr(lower(name), lower(?))"
            " OR EXISTS (SELECT 1 FROM property WHERE property.company_id = company.id AND instr(lower(property.domain), lower(?)))"
            f" OR {phone_match('company.phone')}"
            f" OR EXISTS (SELECT 1 FROM contact WHERE contact.company_id = company.id AND {CONTACT_MATCH}))"
        )
        params += [q, q, digits, digits, q, q, digits, digits]
    return " AND ".join(where), params


def nested(row: Row, column: str) -> Row:
    """A row whose column was built as JSON by the database, with that JSON read."""
    return {**row, column: json.loads(row[column]) if row[column] else None}


# A search that looks like a phone number also matches phones, digits against digits
# (specs/097-phone-search/spec.md).
PHONE_TEXT = re.compile(r"[0-9 ()+./-]+")


def phone_digits(text: str) -> str:
    """The digits to look for in a stored phone, or "" when the search is no phone number. The leading 1
    of a North American number is dropped, so a number typed with it finds one stored without it."""
    digits = re.sub(r"[^0-9]", "", text) if PHONE_TEXT.fullmatch(text) else ""
    if len(digits) == 11 and digits.startswith("1"):
        return digits[1:]
    return digits if len(digits) >= 3 else ""


def phone_match(column: str) -> str:
    """Whether a stored phone holds the digits. Binds: the digits twice. The empty test matters: instr finds "" in everything."""
    stripped = column
    for mark in ("' '", "'-'", "'('", "')'", "'.'", "'+'", "'/'", "char(160)"):
        stripped = f"replace({stripped}, {mark}, '')"
    return f"(? <> '' AND instr({stripped}, ?))"


# The contacts a search matched, by name, email, or phone (specs/092-matched-contacts/spec.md).
# Binds: the text twice, then the digits twice.
CONTACT_MATCH = f"(instr(lower(contact.name), lower(?)) OR instr(lower(contact.email), lower(?)) OR {phone_match('contact.phone')})"
MATCHED_CONTACTS = (
    "(SELECT json_group_array(json_object('id', id, 'name', name, 'email', email, 'phone', phone)) FROM contact"
    f" WHERE company_id = company.id AND {CONTACT_MATCH}) AS matched_contacts"
)


def with_matches(row: Row) -> Row:
    """A company of the list, with the contacts the database gathered as JSON, in the order of their names."""
    found: list[Row] = json.loads(row["matched_contacts"])
    return {**row, "matched_contacts": sorted(found, key=lambda one: ((one["name"] or "").lower(), one["id"]))}


MANY = " Give the parameter more than once for several values: a company with any of them matches. At most 20."


def several(description: str) -> Any:
    return Query(max_length=MAX_VALUES, description=description + MANY)


# Declared in the annotation, so that the default is a plain value and a handler can be called by a test.
Stages = Annotated[list[str] | None, several("Only companies in this combined stage, a code of the SRT domain PROPERTY_STAGE: DISQUALIFIED when any property is, else the most advanced stage of its properties.")]
Sources = Annotated[list[str] | None, several("Only companies from this source, a code of the SRT domain LEAD_SOURCE.")]
Recommendations = Annotated[list[str] | None, several("Only companies with this code of the SRT domain RECOMMENDATION. UNKNOWN is the companies with none yet.")]
Scales = Annotated[list[str] | None, several("Only companies with this code of the SRT domain GEOGRAPHIC_SCALE: LOCAL, REGIONAL, NATIONAL, INTERNATIONAL, or UNKNOWN.")]
Places = Annotated[list[str] | None, several('Only companies in this city and state, written as the facets give it, such as "Atlanta, GA". UNKNOWN is the companies with neither.')]
PostalCodes = Annotated[list[str] | None, several("Only companies with this ZIP or postal code, exactly as stored. UNKNOWN is the companies with none.")]
Pendings = Annotated[list[str] | None, several("Only companies in this state, a code of the SRT domain PENDING_STATE: PENDING for those with work whose data has not arrived yet (GET /api/v1/companies/{id}/pending), NOT_PENDING for the others.")]
Needed = Annotated[list[str] | None, several("Only companies whose Need for this service is at or above the setting score.reach_out.min_need.")]
Archived = Annotated[bool, Query(description="With true, the list holds only archived companies. Default false: only those that are not archived.")]
CompanySort = Annotated[
    Literal["name", "created", "fit", "need", "place", "postal_code", "stage", "recommendation", "next_task", "last_activity"],
    Query(description="What the list is sorted by. Companies with no value for it come last in either direction."),
]
SortOrder = Annotated[
    Literal["asc", "desc"] | None,
    Query(description="asc or desc. Default: asc for name, place, postal_code, stage, and next_task; desc for created, fit, need, recommendation (Reach out first), and last_activity."),
]

# The website of the property whose answer a row holds (a), when it is another property than the one read: the company's
# answer to a company-wide question (specs/128-online-checkout/spec.md, FR-009).
FROM_SITE = "(SELECT COALESCE(w.domain, w.website) FROM property w WHERE w.id = a.property_id)"

# The answers that a quick reason is made from: those of the questions that are in the scores of the
# company's lead service, of the property those scores are from (specs/106-company-list-filters/spec.md,
# specs/110-service-scores/spec.md, specs/126-properties/spec.md).
# Binds: the ids of the companies, as one JSON list.
# The property the company's scores are from, else its primary property (specs/126-properties/spec.md).
_REASON_PROPERTY = (
    "COALESCE((SELECT property_id FROM company_service WHERE company_id = o.id AND service_id = o.lead_service_id),"
    " (SELECT id FROM property WHERE company_id = o.id AND is_primary = 1))"
)
REASON_ANSWERS = (
    "SELECT o.id AS company_id, a.value, a.points, c.id, c.section, c.prompt, c.answer_type, c.weight, c.sort_order, c.config_json,"
    f" CASE WHEN a.property_id <> {_REASON_PROPERTY} THEN {FROM_SITE} END AS from_site"
    " FROM company o JOIN rubric_answer a JOIN rubric_criterion c ON c.id = a.criterion_id"
    " WHERE o.id IN (SELECT value FROM json_each(?)) AND c.active = 1 AND c.scored = 1"
    # the answers of the property the company's scores are from, and the company's answer to a company-wide question
    # (specs/128-online-checkout/spec.md, FR-009)
    f" AND a.property_id = {answer_property(_REASON_PROPERTY, 'o.id')}"
    # as scoring.about for the lead service: a general FIT question, or a question that names it while it is active
    " AND ((c.section = 'FIT' AND NOT EXISTS (SELECT 1 FROM rubric_criterion_service WHERE criterion_id = c.id)) OR EXISTS (SELECT 1 FROM rubric_criterion_service l"
    " JOIN service s ON s.id = l.service_id WHERE l.criterion_id = c.id AND l.service_id = o.lead_service_id AND s.active = 1))"
)
SKIP_LIMITS = "SELECT key, value FROM setting WHERE key IN ('score.skip.max_fit', 'score.skip.max_need')"


def skip_limits(settings: list[Row]) -> dict[str, float]:
    """The limits below which a service is a Skip, which a quick reason is told. A missing or damaged setting is the default."""
    limits = dict(DEFAULT_THRESHOLDS)
    for setting in settings:
        limits[setting["key"]] = whole_setting(setting["value"], int(limits[setting["key"]]), 0)
    return limits


async def add_reasons(database: Any, rows: list[Row]) -> None:
    """Give each company of a page its quick reason: one line for a Skip or a Reach out of its lead
    service, else none. One read for the whole page. Nothing is stored: a reason follows the answers
    that are in effect."""
    ids = [row["id"] for row in rows if row["recommendation"] in ("SKIP", "REACH_OUT")]
    answers: dict[str, list[Row]] = {}
    limits = dict(DEFAULT_THRESHOLDS)
    if ids:
        found, settings = await database.batch([database.prepare(REASON_ANSWERS).bind(json.dumps(ids)), database.prepare(SKIP_LIMITS)])
        for answer in found["results"]:
            answers.setdefault(answer["company_id"], []).append(answer)
        limits = skip_limits(settings["results"])
    for row in rows:
        row["reason"] = quick_reason(row["recommendation"], row["fit_score"], row["need_score"], limits, answers.get(row["id"], []))


@app.get("/api/v1/companies", response_model=Page[contract.CompanyListItem])
@action(READ)
async def list_companies(
    request: Request,
    stage: Stages = None,
    source: Sources = None,
    recommendation: Recommendations = None,
    geographic_scale: Scales = None,
    place: Places = None,
    postal_code: PostalCodes = None,
    pending: Pendings = None,
    need_service_id: Needed = None,
    owner_id: str | None = None,
    archived: Archived = False,
    q: str | None = None,
    sort: CompanySort = "name",
    order: SortOrder = None,
    limit: int = Query(50, ge=1, le=200),
    cursor: Cursor = 0,
) -> JSONResponse:
    chosen = {"stage": stage or [], "source": source or [], "recommendation": recommendation or [], "geographic_scale": geographic_scale or [], "place": place or [], "postal_code": postal_code or [], "pending": pending or []}
    where, params = company_where(chosen, need_service_id or [], owner_id, archived, q)
    contact_binds: list[str] = [q, q, phone_digits(q), phone_digits(q)] if q else []
    matched = MATCHED_CONTACTS if q else "'[]' AS matched_contacts"
    sql = f"SELECT {COMPANY_ROW}, {LIST_EXTRAS}, {matched} FROM company WHERE {where} ORDER BY {order_by(sort, order)}"
    try:
        # The columns come before the conditions in the statement, and so do their values.
        result = await read_page(db(request), sql, [*contact_binds, *params], limit, cursor)
        result["results"] = [with_matches(nested(nested(nested(row, "next_task"), "next_question"), "lead_service")) for row in result["results"]]
    except Exception as e:
        return failed(request, "list_companies", e)
    try:
        await add_reasons(db(request), result["results"])
    except Exception as e:
        return failed(request, "read_reasons", e)
    return page(result, limit, cursor)


# For each filter, its options with the number of companies each would match, with every other filter
# and the search applied (specs/106-company-list-filters/spec.md). Declared before the route of one
# company, which would otherwise read "facets" as an id.
@app.get("/api/v1/companies/facets", response_model=contract.CompanyFacets)
@action(READ)
async def company_facets(
    request: Request,
    stage: Stages = None,
    source: Sources = None,
    recommendation: Recommendations = None,
    geographic_scale: Scales = None,
    place: Places = None,
    postal_code: PostalCodes = None,
    pending: Pendings = None,
    need_service_id: Needed = None,
    owner_id: str | None = None,
    archived: Archived = False,
    q: str | None = None,
) -> JSONResponse:
    database = db(request)
    chosen = {"stage": stage or [], "source": source or [], "recommendation": recommendation or [], "geographic_scale": geographic_scale or [], "place": place or [], "postal_code": postal_code or [], "pending": pending or []}
    needs = need_service_id or []
    statements: list[Any] = []
    for name, domain in CODED_FILTERS.items():
        where, params = company_where(chosen, needs, owner_id, archived, q, leave=name)
        sql = (
            f"SELECT o.code AS value, o.label, (SELECT COUNT(*) FROM company WHERE {where} AND {COMPANY_FILTERS[name]} = o.code) AS count"
            " FROM srt o WHERE o.domain = ? AND o.active = 1 ORDER BY o.sort_order, o.code"
        )
        statements.append(database.prepare(sql).bind(*params, domain))
    where, params = company_where(chosen, needs, owner_id, archived, q, leave="need_service_id")
    sql = (
        f"SELECT o.id AS value, o.name AS label, (SELECT COUNT(*) FROM company WHERE {where} AND {needs_service('= o.id')}) AS count"
        " FROM service o WHERE o.active = 1 ORDER BY o.sort_order, o.name, o.id"
    )
    statements.append(database.prepare(sql).bind(*params))
    for name in UNKNOWN_OPTION:
        where, params = company_where(chosen, needs, owner_id, archived, q, leave=name)
        statements.append(database.prepare(f"SELECT COUNT(*) AS count FROM company WHERE {where} AND {COMPANY_FILTERS[name]} IS NULL").bind(*params))
    # A place and a ZIP code have as many options as the companies have values: the ticked ones first, then
    # the ones with the most companies, cut at FACET_MOST with the total beside them.
    lists: list[ListQuery] = []
    for name in ("place", "postal_code"):
        where, params = company_where(chosen, needs, owner_id, archived, q, leave=name)
        value = COMPANY_FILTERS[name]
        sql = f"SELECT {value} AS value, {value} AS label, COUNT(*) AS count FROM company WHERE {where} AND {value} IS NOT NULL GROUP BY 1 ORDER BY value {ANY_OF} DESC, count DESC, value"
        lists.append((sql, [*params, json.dumps(chosen[name])], FACET_MOST))
    try:
        coded = await database.batch(statements)
    except Exception as e:
        return failed(request, "count_codes", e)
    try:
        opened = await read_lists(database, lists)
    except Exception as e:
        return failed(request, "count_places", e)
    answer: Row = {name: {"items": found["results"], "total": len(found["results"])} for name, found in zip([*CODED_FILTERS, "need_service_id"], coded)}
    for name, found in zip(("place", "postal_code"), opened):
        # A ticked value that matches nothing under the other filters is still an option, with 0: the
        # ticked ones come first, so every ticked value with a company is among the rows that were read.
        seen = {row["value"] for row in found["results"]}
        gone: list[Row] = [{"value": value, "label": value, "count": 0} for value in dict.fromkeys(chosen[name]) if value not in seen and value != UNKNOWN]
        answer[name] = {"items": [*gone, *found["results"]], "total": found["total"] + len(gone)}
    # The companies with no value are the last option of each filter that can have none, also with 0.
    for name, found in zip(UNKNOWN_OPTION, coded[len(CODED_FILTERS) + 1 :]):
        answer[name]["items"].append({"value": UNKNOWN, "label": "Unknown", "count": found["results"][0]["count"]})
        answer[name]["total"] += 1
    return JSONResponse(answer)


# The company that holds the site, archived or not: a property with the domain or, for a platform page, the page itself
# (specs/126-properties/spec.md, FR-007). Binds: the domain, or the page when it has none.
HOLDS_SITE = "id IN (SELECT company_id FROM property WHERE domain = ?1 OR (kind = 'PLATFORM_PAGE' AND website = ?1))"
# The company from the same record of the same source, which the unique index company_source_source_ref_active_uq holds
# to one among the unarchived. Binds: [source, source_ref] as one JSON list.
SAME_SOURCE = "source_ref IS NOT NULL AND source = json_extract(?1, '$[0]') AND source_ref = json_extract(?1, '$[1]')"


@app.post("/api/v1/companies", response_model=contract.CompanyOut, status_code=201)
@action(WRITE)
@takes(contract.CompanyCreateBody)
async def create_company(request: Request, body: dict[str, Any]) -> JSONResponse:
    env = request.scope["env"]
    try:
        values = clean(body, COMPANY_FIELDS)
        if not (values.get("name") or values.get("website")):
            raise BadBody("name or website is required")
        # A company of the pipeline is not researched by itself, unless the test asks for it, with the stub.
        test, try_auto = pipeline_mark(env, body), pipeline_mark(env, body, "pipeline_auto_run")
        if try_auto and not test:
            raise BadBody("pipeline_auto_run comes with pipeline_test")
    except BadBody as e:
        return failed(request, "read_company", e)
    values["id"] = str(uuid.uuid4())
    # The website, the stage, and its reason are the primary property's, which every company has, of kind NO_WEBSITE
    # while its website is not known (specs/126-properties/spec.md, decisions 5 and 28).
    website, stage, reason = values.pop("website", None), values.pop("stage", None), values.pop("disqualified_reason", None)
    try:
        found = await properties.match(db(request), website) if website else None
    except Exception as e:
        return failed(request, "match_property", e)
    if found and (other := properties.other_company(found, None)):
        return held_by(request, other)
    if test:
        values["pipeline_test"] = 1
    if values.get("geographic_scale"):
        values["geographic_scale_by_person"] = 1  # research never replaces it (specs/104-geographic-scale/spec.md)

    try:
        column = await unknown_code(db(request), {**values, "stage": stage}, COMPANY_CODES)
    except Exception as e:
        return failed(request, "check_company_codes", e)
    if column:
        return error(request, 400)

    try:
        database = db(request)
        made = properties.primary_writes(database, values["id"], found.site if found else None, request.state.identity["id"], properties.entered_by(request.state.identity), stage, reason)
        results = await database.batch([insert(database, "company", values), *made, database.prepare(f"SELECT {COMPANY_ROW} FROM company WHERE id = ?").bind(values["id"])])
        row = results[-1]["results"][0]
    except Exception as e:
        if db_status(e) == 409:
            if found:
                return await duplicate(request, HOLDS_SITE, found.site.domain or website, archived_too=True)
            return await duplicate(request, SAME_SOURCE, json.dumps([values.get("source") or "MANUAL", values.get("source_ref")]))
        return failed(request, "insert_company", e)
    # A new property has no score: Carmen researches and scores it by itself (specs/125-run-rules/spec.md, FR-014).
    # The company is stored whatever happens here; the scheduler starts what this could not.
    if try_auto or not test:
        await auto_runs.after_write(env, values["id"], pipeline=test)
    return JSONResponse(row, status_code=201)


@app.get("/api/v1/companies/{company_id}", response_model=contract.CompanyDetail)
@action(READ)
async def get_company(request: Request, company_id: str) -> JSONResponse:
    try:
        row = await db(request).prepare(f"SELECT {COMPANY_ROW} FROM company WHERE id = ?").bind(company_id).first()
        owned = await db(request).prepare(properties.OF_COMPANY).bind(company_id).all()
        contacts = await db(request).prepare(CONTACTS_OF).bind(company_id).all()
        tasks = await db(request).prepare(OPEN_TASKS_OF).bind(company_id).all()
        services = await db(request).prepare(SERVICE_SCORES_OF).bind(company_id).all()
        deals = await db(request).prepare(OPEN_DEALS_OF).bind(company_id).all()
        agreements = await db(request).prepare(ACTIVE_AGREEMENTS_OF).bind(company_id).all()
    except Exception as e:
        return failed(request, "load_company", e)
    if not row:
        return error(request, 404)
    return JSONResponse(
        {
            **row,
            "properties": owned["results"],
            "contacts": contacts["results"],
            "open_tasks": tasks["results"],
            "services": services["results"],
            "open_deals": [with_services(deal) for deal in deals["results"]],
            "active_agreements": [with_services(agreement) for agreement in agreements["results"]],
        }
    )


@app.patch("/api/v1/companies/{company_id}", response_model=contract.CompanyOut)
@action(WRITE)
@takes(contract.CompanyEdit)
@reread
async def update_company(request: Request, company_id: str, body: dict[str, Any]) -> JSONResponse:
    try:
        values = clean(body, COMPANY_FIELDS)
        reason = stages.reason_of(body)  # why the stage changes, for its history (specs/111-stage-history/spec.md)
    except BadBody as e:
        return failed(request, "read_company", e)
    # The website, the stage, and its reason are the primary property's (specs/126-properties/spec.md, FR-014): the
    # company has none of its own. Another property's are changed on the property.
    door = {column: values.pop(column) for column in ON_PRIMARY_PROPERTY if column in values}
    database = db(request)
    try:
        current = await database.prepare(f"SELECT {COMPANY_ROW} FROM company WHERE id = ?").bind(company_id).first()
        primary = await database.prepare("SELECT * FROM property WHERE company_id = ? AND is_primary = 1").bind(company_id).first()
        found = await properties.match(database, door["website"]) if door.get("website") else None
    except Exception as e:
        return failed(request, "load_company", e)
    if not current or not primary:
        return error(request, 404)
    if not values and not door:
        return JSONResponse(current)

    # Only a changed code is checked, so a company that holds a retired code can still be edited.
    changed = {column: value for column, value in values.items() if value != current[column]}
    moved = {column: value for column, value in door.items() if value != primary[column]}
    try:
        column = await unknown_code(database, {**changed, **moved}, COMPANY_CODES)
    except Exception as e:
        return failed(request, "check_company_codes", e)
    if column:
        return error(request, 400)
    if found and moved.get("website") and (other := properties.other_company(found, company_id)):
        return held_by(request, other)
    if found and moved.get("website") and found.property_id and found.property_id != primary["id"]:
        return held_by(request, company_id, found.property_id)  # another property of this company is that site

    # A scale a person names is theirs from then on: research never replaces it (specs/104-geographic-scale/spec.md).
    # That holds also for the value the company already has: naming UNKNOWN says "do not guess".
    mark = {"geographic_scale_by_person": 1} if "geographic_scale" in values else {}
    confirmed = bool(mark) and "geographic_scale" not in changed and not current["geographic_scale_by_person"]
    if not changed and not confirmed and not moved:
        return JSONResponse(current)

    # Every edit is recorded: the Worker log first, then the timeline entry with the change, in one transaction.
    statements = await audit(request, company_label(current), company_id, current, changed, guard=("company", company_id)) if changed else []
    if confirmed:
        # No value changes, so audit has nothing to say. The entry holds only while the scale is still the one read.
        kept = f"The geographic scale of {company_label(current)} was confirmed as {current['geographic_scale']}. Research no longer changes it."
        log_change(request, kept, company_id)
        entry = {"id": str(uuid.uuid4()), "company_id": company_id, "kind": "SYSTEM", "body": kept, "created_by": request.state.identity["id"]}
        statements += [edit_guard(database, "company", company_id, current, {"geographic_scale": None}), insert(database, "activity", entry)]
    # Only what changed is written (specs/063-audit3-edits/spec.md): a field the body repeats with the
    # value that was read must not undo a change another writer made since.
    # The mark is no field of the entry, so it is added after audit read the change.
    if changed or mark:
        statements.append(update(database, "company", {**changed, **mark}, company_id))
    site = {"website": found.site.website, "domain": found.site.domain} if found else {"website": None, "domain": None}
    edits = {**({"disqualified_reason": moved["disqualified_reason"]} if "disqualified_reason" in moved else {}), **(site if "website" in moved else {})}
    if edits:
        statements += await audit(request, stages.property_label(primary), company_id, primary, edits, guard=("property", primary["id"]))
    if "disqualified_reason" in moved:
        statements.append(update(database, "property", {"disqualified_reason": moved["disqualified_reason"]}, primary["id"]))
    if "stage" in moved:
        # Its own guard, entry, and statement, which also tells the history who changed it and why.
        statements += properties.stage_statements(request, primary, moved["stage"], reason)
    if "website" in moved:
        # The website is the primary property's (specs/126-properties/spec.md), NO_WEBSITE when it is cleared.
        statements += properties.primary_writes(database, company_id, found.site if found else None, request.state.identity["id"], properties.entered_by(request.state.identity))
    # Read in the same batch, after the triggers: a stage's hand-off columns are empty again by then.
    statements.append(database.prepare(f"SELECT {COMPANY_ROW} FROM company WHERE id = ?").bind(company_id))
    try:
        results = await database.batch(statements)
        row = results[-1]["results"][0]
    except Exception as e:
        if db_status(e) == 409 and moved.get("website"):
            again = await properties.match(database, moved["website"])
            return held_by(request, again.company_id or company_id, again.property_id)
        return failed(request, "update_company", e)
    # A property that waited for a website is started the moment it gets one (specs/125-run-rules/spec.md, FR-014).
    # start decides in its own statement whether it still may: a property with a score or a run is left alone.
    if moved.get("website"):
        await auto_runs.after_write(request.scope["env"], company_id)  # never raises: the edit is stored
    return JSONResponse(row)


@app.delete("/api/v1/companies/{company_id}", status_code=204)
@action(DELETE)
@reread
async def delete_company(request: Request, company_id: str) -> Response:
    sql = (
        f"SELECT {COMPANY_ROW}, (SELECT COUNT(*) FROM agreement a JOIN property p ON p.id = a.property_id WHERE p.company_id = ?1)"
        " + (SELECT COUNT(*) FROM document WHERE company_id = ?1) AS blocked FROM company WHERE id = ?1"
    )
    try:
        row = await db(request).prepare(sql).bind(company_id).first()
    except Exception as e:
        return failed(request, "load_company", e)
    if not row:
        return error(request, 404)
    if row["blocked"]:
        return error(request, 409)

    try:
        await stages.log_history(request, company_id, company_label(row))  # the rows go with the company
    except Exception as e:
        return failed(request, "load_stage_history", e)
    try:
        # The timeline is deleted with the company, so the Worker log is the only record of this delete.
        # audit names the owner and keeps the stored values in the line; with no company it gives only the guard, so
        # the delete is written only while the company still holds all of that.
        guard = await audit(request, company_label(row), None, {"id": company_id, **held(row, COMPANY_COLUMNS)}, None, guard=("company", company_id))
        # Everything else under the company goes with it: the foreign keys cascade. The icon is named by the row as it
        # is deleted: the logo job may have stored a new one since the read.
        # The icons of its properties go with them, named in the same transaction.
        results = await db(request).batch(
            [
                *guard,
                db(request).prepare("SELECT logo_key FROM property WHERE company_id = ? AND logo_key IS NOT NULL").bind(company_id),
                db(request).prepare("DELETE FROM company WHERE id = ? RETURNING id").bind(company_id),
            ]
        )
        gone: list[Row] = results[-2]["results"] if results[-1]["results"] else []
    except Exception as e:
        return failed_delete(request, "delete_company", e)
    await logos.remove(request.scope["env"], [row["logo_key"] for row in gone])  # the row first, then the object; never raises
    return Response(status_code=204)


async def set_archived(request: Request, company_id: str, archive: bool) -> JSONResponse:
    try:
        current = await db(request).prepare(f"SELECT {COMPANY_ROW} FROM company WHERE id = ?").bind(company_id).first()
    except Exception as e:
        return failed(request, "load_company", e)
    if not current:
        return error(request, 404)
    if archive == (current["archived_at"] is not None):
        return JSONResponse(current)  # already so: nothing to change, nothing to record

    sql = f"UPDATE company SET archived_at = {NOW if archive else 'NULL'}, updated_at = {NOW} WHERE id = ? RETURNING id"
    try:
        label = company_label(current)
        change = f"{label[:1].upper()}{label[1:]} has been {'archived' if archive else 'taken out of the archive'}."
        log_change(request, change, company_id)
        entry = {
            "id": str(uuid.uuid4()),
            "company_id": company_id,
            "kind": "SYSTEM",
            "body": change,
            "created_by": request.state.identity["id"],
        }
        # Written only while the archive mark is still as it was read: two calls leave one entry.
        still = edit_guard(db(request), "company", company_id, current, {"archived_at": None})
        read = db(request).prepare(f"SELECT {COMPANY_ROW} FROM company WHERE id = ?").bind(company_id)
        statements = [still, insert(db(request), "activity", entry), db(request).prepare(sql).bind(company_id), read]
        results = await db(request).batch(statements)
        row = results[-1]["results"][0]
    except Exception as e:
        if db_status(e) == 409:
            return await duplicate(request, SAME_SOURCE, json.dumps([current["source"], current["source_ref"]]))
        return failed(request, "archive_company", e)
    return JSONResponse(row)


@app.post("/api/v1/companies/{company_id}/archive", response_model=contract.CompanyOut)
@action(WRITE)
@reread
async def archive_company(request: Request, company_id: str) -> JSONResponse:
    return await set_archived(request, company_id, True)


@app.post("/api/v1/companies/{company_id}/unarchive", response_model=contract.CompanyOut)
@action(WRITE)
@reread
async def unarchive_company(request: Request, company_id: str) -> JSONResponse:
    return await set_archived(request, company_id, False)


# ---- Contacts ------------------------------------------------------------------------------------

CONTACTS_OF = "SELECT * FROM contact WHERE company_id = ? ORDER BY is_primary DESC, name COLLATE NOCASE, id"


# A company has at most one primary contact, so the others are cleared in the same transaction.
# Fails, like edit_guard, unless the company's other primary contact is still the one that was read (or still none).
PRIMARY_STILL = (
    "SELECT CASE WHEN (SELECT id FROM contact WHERE company_id = ? AND is_primary = 1 AND id != ?) IS ?"
    " THEN 1 ELSE abs(-9223372036854775808) END"
)


CLEAR_PRIMARY = f"UPDATE contact SET is_primary = 0, updated_at = {NOW} WHERE company_id = ? AND is_primary = 1 AND id != ?"


# The company's name, and the primary contact that is not the given one (name and email are NULL when there is none).
PRIMARY_BEFORE = (
    "SELECT c.name AS company, p.id, p.name, p.email FROM company c"
    " LEFT JOIN contact p ON p.company_id = c.id AND p.is_primary = 1 AND p.id != ? WHERE c.id = ?"
)


def primary_entry(request: Request, company_id: str, company: str | None, old: str | None, new: str | None) -> list[Any]:
    """Record a change of the primary contact in plain words: the Worker log first, then the timeline.

    It stands for the entries of both contacts, the one that gets the mark and the one that loses it
    (specs/043-primary-contact-entry/spec.md).
    """
    body = primary_change(company, old, new)
    log_change(request, body, company_id)
    entry = {"id": str(uuid.uuid4()), "company_id": company_id, "kind": "SYSTEM", "body": body, "created_by": request.state.identity["id"]}
    return [insert(db(request), "activity", entry)]


@app.get("/api/v1/companies/{company_id}/contacts", response_model=Items[models.Contact])
@action(READ)
async def list_contacts(request: Request, company_id: str) -> JSONResponse:
    try:
        company = await db(request).prepare("SELECT id FROM company WHERE id = ?").bind(company_id).first()
        contacts = await db(request).prepare(CONTACTS_OF).bind(company_id).all()
    except Exception as e:
        return failed(request, "list_contacts", e)
    if not company:
        return error(request, 404)
    return JSONResponse({"items": contacts["results"]})


@app.post("/api/v1/companies/{company_id}/contacts", response_model=models.Contact, status_code=201)
@action(WRITE)
@takes(models.ContactBody)
@reread
async def create_contact(request: Request, company_id: str, body: dict[str, Any]) -> JSONResponse:
    try:
        values = clean(body, CONTACT_FIELDS)
        if not (values.get("name") or values.get("email")):
            raise BadBody("name or email is required")
    except BadBody as e:
        return failed(request, "read_contact", e)
    values["id"] = str(uuid.uuid4())
    values["company_id"] = company_id

    try:
        company = await db(request).prepare(PRIMARY_BEFORE).bind(values["id"], company_id).first()
        column = await unknown_code(db(request), values, CONTACT_CODES)
    except Exception as e:
        return failed(request, "check_contact", e)
    if not company:
        return error(request, 404)
    if column:
        return error(request, 400)

    statements = [insert(db(request), "contact", values)]
    if values.get("is_primary"):
        statements.insert(0, db(request).prepare(CLEAR_PRIMARY).bind(company_id, values["id"]))
        # As in update_contact: written only while the primary contact is still the one that was read.
        statements.insert(0, db(request).prepare(PRIMARY_STILL).bind(company_id, values["id"], company["id"]))
        replaced = company["name"] or company["email"]
        if replaced:
            # A new contact is not recorded, but the contact it replaces as primary is edited, so that is.
            new = values.get("name") or values.get("email")
            statements = primary_entry(request, company_id, company["company"], replaced, new) + statements
    try:
        results = await db(request).batch(statements)
        row = results[-1]["results"][0]
    except Exception as e:
        return failed(request, "insert_contact", e)
    return JSONResponse(row, status_code=201)


@app.patch("/api/v1/contacts/{contact_id}", response_model=models.Contact)
@action(WRITE)
@takes(models.ContactBody)
@reread
async def update_contact(request: Request, contact_id: str, body: dict[str, Any]) -> JSONResponse:
    try:
        values = clean(body, CONTACT_FIELDS)
    except BadBody as e:
        return failed(request, "read_contact", e)

    try:
        current = await db(request).prepare("SELECT * FROM contact WHERE id = ?").bind(contact_id).first()
    except Exception as e:
        return failed(request, "load_contact", e)
    if not current:
        return error(request, 404)
    if not values:
        return JSONResponse(current)

    changed = {column: value for column, value in values.items() if value != current[column]}
    try:
        column = await unknown_code(db(request), changed, CONTACT_CODES)
    except Exception as e:
        return failed(request, "check_contact", e)
    if column:
        return error(request, 400)

    if not changed:
        return JSONResponse(current)

    company_id = current["company_id"]
    before: Row | None = None
    if "is_primary" in changed:
        try:
            before = await db(request).prepare(PRIMARY_BEFORE).bind(contact_id, company_id).first()
        except Exception as e:
            return failed(request, "load_primary", e)

    statements = [update(db(request), "contact", changed, contact_id)]  # only what changed is written
    if changed.get("is_primary"):
        statements.insert(0, db(request).prepare(CLEAR_PRIMARY).bind(company_id, contact_id))
    # The primary mark gets its own sentence, which names both contacts; the other fields are recorded as always.
    other = {column: value for column, value in changed.items() if column != "is_primary"}
    if other:
        statements = await audit(request, contact_label(current), company_id, current, other, guard=("contact", contact_id)) + statements
    if before:
        after = {**current, **changed}
        this = after["name"] or after["email"]
        replaced = before["name"] or before["email"]
        names = (replaced, this) if changed["is_primary"] else (this, None)
        # The sentence names the contact that is replaced, so it is written only while that contact is
        # still the primary one and this contact's mark is still as it was read.
        guards = [
            db(request).prepare(PRIMARY_STILL).bind(company_id, contact_id, before["id"]),
            edit_guard(db(request), "contact", contact_id, current, {"is_primary": changed["is_primary"]}),
        ]
        statements = guards + primary_entry(request, company_id, before["company"], *names) + statements
    try:
        results = await db(request).batch(statements)
        row = results[-1]["results"][0]
    except Exception as e:
        return failed(request, "update_contact", e)
    return JSONResponse(row)


def contact_label(contact: Row) -> str:
    return f"the contact {contact['name'] or contact['email']}"


@app.delete("/api/v1/contacts/{contact_id}", status_code=204)
@action(DELETE)
@reread
async def delete_contact(request: Request, contact_id: str) -> Response:
    try:
        current = await db(request).prepare("SELECT * FROM contact WHERE id = ?").bind(contact_id).first()
    except Exception as e:
        return failed(request, "load_contact", e)
    if not current:
        return error(request, 404)

    try:
        statements = [
            *await audit(request, contact_label(current), current["company_id"], held(current, CONTACT_FIELDS), None, guard=("contact", contact_id)),
            db(request).prepare("DELETE FROM contact WHERE id = ?").bind(contact_id),
        ]
        await db(request).batch(statements)
    except Exception as e:
        return failed(request, "delete_contact", e)
    return Response(status_code=204)


# ---- Timeline ------------------------------------------------------------------------------------

# What a timeline entry may point to. Each must be a record of the entry's own company.
ACTIVITY_LINKS = {"contact_id": "contact", "deal_id": "deal"}


async def outside_company(database: Any, values: Values, company_id: str) -> str | None:
    """The first link whose record is not under the company, or None."""
    for column, table in ACTIVITY_LINKS.items():
        if values.get(column) is not None:
            sql = UNDER_COMPANY[table] if table in UNDER_COMPANY else f"SELECT 1 AS found FROM {table} WHERE id = ? AND company_id = ?"
            if not await database.prepare(sql).bind(values[column], company_id).first():
                return column
    return None


@app.get("/api/v1/companies/{company_id}/activities", response_model=Page[models.Activity])
@action(READ)
async def list_activities(
    request: Request,
    company_id: str,
    kind: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    cursor: Cursor = 0,
) -> JSONResponse:
    params: list[Any] = [company_id] if kind is None else [company_id, kind]
    sql = (
        f"SELECT * FROM activity WHERE company_id = ?{'' if kind is None else ' AND kind = ?'}"
        " ORDER BY occurred_at DESC, created_at DESC, id"
    )
    try:
        company = await db(request).prepare("SELECT id FROM company WHERE id = ?").bind(company_id).first()
        result = await read_page(db(request), sql, [*params], limit, cursor)
    except Exception as e:
        return failed(request, "list_activities", e)
    if not company:
        return error(request, 404)
    return page(result, limit, cursor)


@app.post("/api/v1/companies/{company_id}/activities", response_model=models.Activity, status_code=201)
@action(WRITE)
@takes(models.ActivityBody)
async def create_activity(request: Request, company_id: str, body: dict[str, Any]) -> JSONResponse:
    try:
        values = clean(body, ACTIVITY_FIELDS)
        if not values.get("kind"):
            # The kind NOTE, which an entry with no kind used to get, is retired: a note is a company_note
            # (specs/105-company-notes/spec.md).
            raise BadBody("kind is required: what happened, such as CALL, MEETING, or EMAIL")
        if values.get("kind") in AUTOMATIC_KINDS:
            raise BadBody("an automatic kind cannot be logged by hand")
    except BadBody as e:
        return failed(request, "read_activity", e)
    values["id"] = str(uuid.uuid4())
    values["company_id"] = company_id
    values["created_by"] = request.state.identity["id"]

    try:
        company = await db(request).prepare("SELECT id FROM company WHERE id = ?").bind(company_id).first()
        column = await unknown_code(db(request), values, ACTIVITY_CODES)
        column = column or await outside_company(db(request), values, company_id)
    except Exception as e:
        return failed(request, "check_activity", e)
    if not company:
        return error(request, 404)
    if column:
        return error(request, 400)

    try:
        row = await insert(db(request), "activity", values).first()
    except Exception as e:
        return failed(request, "insert_activity", e)
    return JSONResponse(row, status_code=201)


@app.patch("/api/v1/activities/{activity_id}", response_model=models.Activity)
@action(WRITE)
@takes(models.ActivityBody)
@reread
async def update_activity(request: Request, activity_id: str, body: dict[str, Any]) -> JSONResponse:
    try:
        values = clean(body, ACTIVITY_FIELDS)
        if values.get("kind") in AUTOMATIC_KINDS:
            raise BadBody("an entry cannot be made automatic")
    except BadBody as e:
        return failed(request, "read_activity", e)

    try:
        current = await db(request).prepare("SELECT * FROM activity WHERE id = ?").bind(activity_id).first()
    except Exception as e:
        return failed(request, "load_activity", e)
    if not current:
        return error(request, 404)
    if current["kind"] in AUTOMATIC_KINDS:
        return error(request, 409)  # automatic entries are permanent
    if not values:
        return JSONResponse(current)

    changed = {column: value for column, value in values.items() if value != current[column]}
    try:
        column = await unknown_code(db(request), changed, ACTIVITY_CODES)
        column = column or await outside_company(db(request), changed, current["company_id"])
    except Exception as e:
        return failed(request, "check_activity", e)
    if column:
        return error(request, 400)

    if not changed:
        return JSONResponse(current)
    try:
        statements = [
            *await audit(request, f"the {current['kind'].lower().replace('_', ' ')} entry", current["company_id"], current, changed, guard=("activity", activity_id)),
            update(db(request), "activity", changed, activity_id, stamp=False),
        ]
        results = await db(request).batch(statements)
        row = results[-1]["results"][0]
    except Exception as e:
        return failed(request, "update_activity", e)
    return JSONResponse(row)


# WRITE, not DELETE: a MEMBER may delete an entry they logged. may_delete decides.
@app.delete("/api/v1/activities/{activity_id}", status_code=204)
@action(WRITE)
@reread
async def delete_activity(request: Request, activity_id: str) -> Response:
    sql = "SELECT * FROM activity WHERE id = ?"
    try:
        current = await db(request).prepare(sql).bind(activity_id).first()
    except Exception as e:
        return failed(request, "load_activity", e)
    if not current:
        return error(request, 404)
    if not may_delete(request, current["created_by"]):
        return error(request, 403)
    if current["kind"] in AUTOMATIC_KINDS:
        return error(request, 409)  # automatic entries are permanent

    try:
        statements = [
            *await audit(request, f"the {current['kind'].lower().replace('_', ' ')} entry", current["company_id"], held(current, ACTIVITY_FIELDS), None, guard=("activity", activity_id)),
            db(request).prepare("DELETE FROM activity WHERE id = ?").bind(activity_id),
        ]
        await db(request).batch(statements)
    except Exception as e:
        return failed(request, "delete_activity", e)
    return Response(status_code=204)


# ---- Tasks ---------------------------------------------------------------------------------------

OPEN_TASKS_OF = f"SELECT * FROM task WHERE company_id = ? AND status = 'OPEN' ORDER BY {TASK_ORDER}"


# What a task may point to. Each must be a record of the task's own company (specs/042-task-links/spec.md).
TASK_LINKS = {"deal_id": "deal", "agreement_id": "agreement"}


async def linked_company(database: Any, task: Values) -> str | None:
    """The company of a whole task. A task with no company takes the company of its deal or agreement.

    Raises BadBody when a link is unknown or is under another company. The triggers task_links_ins and
    task_links_upd hold the same rule in the database.
    """
    company_id = task.get("company_id")
    for column, table in TASK_LINKS.items():
        if task.get(column) is None:
            continue
        sql = f"SELECT p.company_id FROM {table} t JOIN property p ON p.id = t.property_id WHERE t.id = ?"
        row = await database.prepare(sql).bind(task[column]).first()
        if not row:
            raise BadBody(f"{column} is unknown")
        company_id = company_id or row["company_id"]
        if row["company_id"] != company_id:
            raise BadBody(f"{column} is under another company")
    return company_id


@app.get("/api/v1/tasks", response_model=Page[models.Task])
@action(READ)
async def list_tasks(
    request: Request,
    status: Annotated[
        str,
        Query(description="OPEN, the default: only the open tasks. ALL: every task. Or one code of TASK_STATUS, for example DONE."),
    ] = "OPEN",
    company_id: str | None = None,
    owner_id: str | None = None,
    due_before: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    cursor: Cursor = 0,
) -> JSONResponse:
    try:
        due_before = iso_date(due_before) if due_before else None
    except BadBody as e:
        return failed(request, "read_due_before", e)
    where = ["1 = 1"]
    params: list[Any] = []
    filters = {"status = ?": None if status == "ALL" else status, "company_id = ?": company_id, "owner_id = ?": owner_id, "due_date < ?": due_before}
    for condition, value in filters.items():
        if value is not None:
            where.append(condition)
            params.append(value)
    sql = f"SELECT * FROM task WHERE {' AND '.join(where)} ORDER BY {TASK_ORDER}"
    try:
        result = await read_page(db(request), sql, [*params], limit, cursor)
    except Exception as e:
        return failed(request, "list_tasks", e)
    return page(result, limit, cursor)


@app.post("/api/v1/tasks", response_model=models.Task, status_code=201)
@action(WRITE)
@takes(models.TaskBody)
async def create_task(request: Request, body: dict[str, Any]) -> JSONResponse:
    try:
        values = clean(body, TASK_FIELDS)
        if not values.get("title"):
            raise BadBody("title is required")
    except BadBody as e:
        return failed(request, "read_task", e)
    values["id"] = str(uuid.uuid4())
    values.setdefault("owner_id", request.state.identity["id"])  # the creator owns it unless the body says otherwise
    if values.get("status") == "DONE":
        values["completed_at"] = utc_now()

    try:
        column = await unknown_code(db(request), values, TASK_CODES)
        values["company_id"] = await linked_company(db(request), values)
        if values["company_id"] is None:
            # specs/066-audit4-writes/spec.md: a task belongs to a company from the start.
            raise BadBody("company_id is required, or a deal or an agreement, which gives the task its company")
    except Exception as e:
        return failed(request, "check_task", e)
    if column:
        return error(request, 400)

    try:
        row = await insert(db(request), "task", values).first()
    except Exception as e:
        return failed(request, "insert_task", e)
    return JSONResponse(row, status_code=201)


@app.patch("/api/v1/tasks/{task_id}", response_model=models.Task)
@action(WRITE)
@takes(models.TaskBody)
@reread
async def update_task(request: Request, task_id: str, body: dict[str, Any]) -> JSONResponse:
    try:
        values = clean(body, TASK_FIELDS)
    except BadBody as e:
        return failed(request, "read_task", e)

    try:
        current = await db(request).prepare("SELECT * FROM task WHERE id = ?").bind(task_id).first()
    except Exception as e:
        return failed(request, "load_task", e)
    if not current:
        return error(request, 404)
    if not values:
        return JSONResponse(current)

    changed = {column: value for column, value in values.items() if value != current[column]}
    if takes_over(request, changed, current["owner_id"]):
        return error(request, 403)
    try:
        column = await unknown_code(db(request), changed, TASK_CODES)
        # The whole task is checked, not only what changed: a new company must fit the deal it keeps.
        company_id = await linked_company(db(request), {**current, **changed})
        if current["company_id"] is not None and company_id != current["company_id"]:
            # A task stays with its company. Only a task from before that rule, with none, can be given one.
            raise BadBody("a task stays with its company: company_id cannot be changed")
    except Exception as e:
        return failed(request, "check_task", e)
    if column:
        return error(request, 400)
    if company_id != current["company_id"]:
        values["company_id"] = changed["company_id"] = company_id
    else:
        # Taking the company away from a task that has a deal changes nothing: the deal gives it back.
        values.pop("company_id", None)
        changed.pop("company_id", None)
    if "status" in changed:
        # Done records when; any other status clears it.
        values["completed_at"] = utc_now() if changed["status"] == "DONE" else None

    if not changed:
        return JSONResponse(current)
    # Only what changed is written, and the time of completion with a changed status.
    write: Values = {**changed, **({"completed_at": values["completed_at"]} if "status" in changed else {})}
    try:
        # The entry goes to the task's company, which for a task that had none is the one it is given now.
        statements = [
            *await audit(request, f"the task {current['title']}", company_id, current, changed, guard=("task", task_id)),
            update(db(request), "task", write, task_id, stamp=False),
        ]
        results = await db(request).batch(statements)
        row = results[-1]["results"][0]
    except Exception as e:
        return failed(request, "update_task", e)
    return JSONResponse(row)


# WRITE, not DELETE: a MEMBER may delete a task they own. may_delete decides.
@app.delete("/api/v1/tasks/{task_id}", status_code=204)
@action(WRITE)
@reread
async def delete_task(request: Request, task_id: str) -> Response:
    try:
        current = await db(request).prepare("SELECT * FROM task WHERE id = ?").bind(task_id).first()
    except Exception as e:
        return failed(request, "load_task", e)
    if not current:
        return error(request, 404)
    if not may_delete(request, current["owner_id"]):
        return error(request, 403)

    try:
        statements = [
            *await audit(request, f"the task {current['title']}", current["company_id"], held(current, TASK_FIELDS), None, guard=("task", task_id)),
            db(request).prepare("DELETE FROM task WHERE id = ?").bind(task_id),
        ]
        await db(request).batch(statements)
    except Exception as e:
        return failed(request, "delete_task", e)
    return Response(status_code=204)


# ---- Services ------------------------------------------------------------------------------------

@app.get("/api/v1/services", response_model=Items[models.Service])
@action(READ)
async def list_services(request: Request) -> JSONResponse:
    try:
        result = await db(request).prepare("SELECT * FROM service ORDER BY sort_order, name, id").all()
    except Exception as e:
        return failed(request, "list_services", e)
    return JSONResponse({"items": result["results"]})


@app.get("/api/v1/services/{service_id}/offerings", response_model=contract.Counted[models.ServiceOffering])
@action(READ)
async def list_offerings(request: Request, service_id: str) -> JSONResponse:
    """Every offering of one service, in the order of the offerings, also one that is retired (active 0)."""
    database = db(request)
    try:
        service, found = await database.batch(
            [
                database.prepare("SELECT id FROM service WHERE id = ?").bind(service_id),
                database.prepare("SELECT * FROM service_offering WHERE service_id = ? ORDER BY sort_order, name, id").bind(service_id),
            ]
        )
    except Exception as e:
        return failed(request, "list_offerings", e)
    if not service["results"]:
        return error(request, 404)
    return JSONResponse({"items": found["results"], "total": len(found["results"])})


@app.post("/api/v1/services/{service_id}/offerings", response_model=models.ServiceOffering, status_code=201)
@action(MANAGE)
@takes(models.OfferingBody)
async def create_offering(request: Request, service_id: str, body: dict[str, Any]) -> JSONResponse:
    """A new offering of a service. Its name is its own among all offerings."""
    try:
        values = clean(body, OFFERING_FIELDS)
        if not values.get("name"):
            raise BadBody("name is required")
    except BadBody as e:
        return failed(request, "read_offering", e)

    database = db(request)
    try:
        service = await database.prepare("SELECT id FROM service WHERE id = ?").bind(service_id).first()
    except Exception as e:
        return failed(request, "load_service", e)
    if not service:
        return error(request, 404)

    try:
        # No question is about a new offering, so no score changes.
        row = await insert(database, "service_offering", {**values, "id": str(uuid.uuid4()), "service_id": service_id}).first()
    except Exception as e:
        return failed(request, "insert_offering", e)
    return JSONResponse(row, status_code=201)


@app.patch("/api/v1/offerings/{offering_id}", response_model=models.ServiceOffering)
@action(MANAGE)
@takes(models.OfferingBody)
@reread
async def update_offering(request: Request, offering_id: str, body: dict[str, Any]) -> JSONResponse:
    """An offering is retired with active 0, never deleted, and stays under its service."""
    try:
        values = clean(body, OFFERING_FIELDS)
    except BadBody as e:
        return failed(request, "read_offering", e)

    database = db(request)
    try:
        current = await database.prepare("SELECT * FROM service_offering WHERE id = ?").bind(offering_id).first()
    except Exception as e:
        return failed(request, "load_offering", e)
    if not current:
        return error(request, 404)
    changed = {column: value for column, value in values.items() if value != current[column]}
    if not changed:
        return JSONResponse(current)

    rescore = "active" in changed  # the one field of an offering that its Need rests on
    try:
        await audit(request, f"the offering {current['name']}", None, current, changed)  # no company: the Worker log only
        statements = [edit_guard(database, "service_offering", offering_id, current, changed), update(database, "service_offering", changed, offering_id, stamp=False)]
        results = await database.batch(statements + ([rescore_mark(database)] if rescore else []))
        row = results[1]["results"][0]
    except Exception as e:
        return failed(request, "update_offering", e)

    if rescore:
        try:
            await rescore_after(request)
        except Exception as e:
            return failed(request, "rescore_after_offering", e)
    return JSONResponse(row)


# ---- Screening rules (specs/125-run-rules/spec.md) -------------------------------------------------

SCREEN_ORDER = "ORDER BY purpose, subject, match_type, value, id"


@app.get("/api/v1/screen-rules", response_model=Page[models.ScreenRule])
@action(READ)
async def list_screen_rules(
    request: Request,
    purpose: Annotated[str | None, Query(description="Only the rules of this purpose (SRT SCREEN_PURPOSE)", max_length=40)] = None,
    active: Annotated[bool | None, Query(description="Only the active rules (true) or only those turned off (false)")] = None,
    limit: int = Query(100, ge=1, le=200),
    cursor: Cursor = 0,
) -> JSONResponse:
    """The screening rules: what blocks a value for a purpose (every paid run, uptime and logo checks, email checks, shared
    and platform hosts), and what allows it. A value is blocked when an active BLOCK rule of the purpose matches it and
    no active ALLOW rule of the purpose does."""
    where, params = ["1 = 1"], list[Any]()
    if purpose is not None:
        where.append("purpose = ?")
        params.append(purpose)
    if active is not None:
        where.append("active = ?")
        params.append(int(active))
    try:
        result = await read_page(db(request), f"SELECT * FROM screen_rule WHERE {' AND '.join(where)} {SCREEN_ORDER}", params, limit, cursor)
    except Exception as e:
        return failed(request, "list_screen_rules", e)
    return page(result, limit, cursor)


def screen_label(rule: Row) -> str:
    return f"the screening rule {rule['effect']} {rule['purpose']} {rule['subject']} {rule['match_type']} {rule['value'] or ''}".rstrip()


@app.post("/api/v1/screen-rules", response_model=models.ScreenRule, status_code=201)
@action(MANAGE)
@takes(models.ScreenBody)
async def create_screen_rule(request: Request, body: dict[str, Any]) -> JSONResponse:
    """A new rule. Its value is compared without case and without a final dot: give it in lowercase. A rule of the same
    purpose, subject, match, and value exists once (409)."""
    try:
        values = clean(body, SCREEN_FIELDS)
        values["value"] = values.get("value") or ""  # an IP_ADDRESS rule has an empty value, which clean reads as none
        if problem := screen_rule_problem(values):
            raise BadBody(problem)
    except BadBody as e:
        return failed(request, "read_screen_rule", e)
    values.update(id=str(uuid.uuid4()), built_in=0, created_by=request.state.identity["id"])
    values["active"] = 1 if values.get("active", True) else 0
    try:
        row = await insert(db(request), "screen_rule", values).first()
    except Exception as e:
        return failed(request, "insert_screen_rule", e)
    log_change(request, f"{screen_label(row)[:1].upper()}{screen_label(row)[1:]} was added.", None)
    return JSONResponse(row, status_code=201)


@app.patch("/api/v1/screen-rules/{rule_id}", response_model=models.ScreenRule)
@action(MANAGE)
@takes(models.ScreenBody)
@reread
async def update_screen_rule(request: Request, rule_id: str, body: dict[str, Any]) -> JSONResponse:
    """A rule is turned off with active false, never deleted. A built-in rule takes active alone."""
    try:
        values = clean(body, SCREEN_FIELDS)
    except BadBody as e:
        return failed(request, "read_screen_rule", e)
    if "value" in values:
        values["value"] = values["value"] or ""  # as for a new rule

    database = db(request)
    try:
        current = await database.prepare("SELECT * FROM screen_rule WHERE id = ?").bind(rule_id).first()
    except Exception as e:
        return failed(request, "load_screen_rule", e)
    if not current:
        return error(request, 404)
    if "active" in values:
        values["active"] = 1 if values["active"] else 0
    changed = {column: value for column, value in values.items() if value != current[column]}
    try:
        if current["built_in"] and set(changed) - {"active"}:
            raise BadBody("a built-in rule takes active alone")
        if problem := screen_rule_problem({**current, **changed}):
            raise BadBody(problem)
    except BadBody as e:
        return failed(request, "read_screen_rule", e)
    if not changed:
        return JSONResponse(current)

    try:
        await audit(request, screen_label(current), None, current, changed)  # no company: the Worker log only
        results = await database.batch([edit_guard(database, "screen_rule", rule_id, current, changed), update(database, "screen_rule", changed, rule_id)])
        row = results[1]["results"][0]
    except Exception as e:
        return failed(request, "update_screen_rule", e)
    return JSONResponse(row)


@app.post("/api/v1/services", response_model=models.Service, status_code=201)
@action(MANAGE)
@takes(models.ServiceBody)
async def create_service(request: Request, body: dict[str, Any]) -> JSONResponse:
    try:
        values = clean(body, SERVICE_FIELDS)
        if not values.get("name"):
            raise BadBody("name is required")
        values["id"] = new_service_id(values.get("id"), values["name"])
    except BadBody as e:
        return failed(request, "read_service", e)

    try:
        column = await unknown_code(db(request), values, SERVICE_CODES)
    except Exception as e:
        return failed(request, "check_service", e)
    if column:
        return error(request, 400)

    try:
        # A new service has no criteria yet, so no score changes.
        row = await insert(db(request), "service", values).first()
    except Exception as e:
        return failed(request, "insert_service", e)
    return JSONResponse(row, status_code=201)


@app.patch("/api/v1/services/{service_id}", response_model=models.Service)
@action(MANAGE)
@takes(models.ServiceBody)
async def update_service(request: Request, service_id: str, body: dict[str, Any]) -> JSONResponse:
    try:
        values = clean(body, SERVICE_FIELDS)
    except BadBody as e:
        return failed(request, "read_service", e)
    values.pop("id", None)  # the id is in other tables and in page names; it does not change

    try:
        current = await db(request).prepare("SELECT * FROM service WHERE id = ?").bind(service_id).first()
    except Exception as e:
        return failed(request, "load_service", e)
    if not current:
        return error(request, 404)
    if not values:
        return JSONResponse(current)

    changed = {column: value for column, value in values.items() if value != current[column]}
    try:
        column = await unknown_code(db(request), changed, SERVICE_CODES)
    except Exception as e:
        return failed(request, "check_service", e)
    if column:
        return error(request, 400)

    if not changed:
        return JSONResponse(current)
    # The order of the services is the last thing that decides a lead service (specs/110-service-scores/spec.md).
    rescore = bool({"offered", "active", "sort_order"} & set(changed))
    try:
        await audit(request, f"the service {current['name']}", None, current, changed)  # no company: the Worker log only
        statements = [update(db(request), "service", changed, service_id, stamp=False)]
        results = await db(request).batch(statements + ([rescore_mark(db(request))] if rescore else []))
        row = results[0]["results"][0]
    except Exception as e:
        return failed(request, "update_service", e)

    if rescore:  # the request is recorded with the change; this only puts the rescore job on the queue
        try:
            await rescore_after(request)
        except Exception as e:
            return failed(request, "rescore_after_service", e)
    return JSONResponse(row)


# ---- Rubric --------------------------------------------------------------------------------------

# A change to one of these changes scores.
SCORING_COLUMNS = {"section", "answer_type", "weight", "config_json", "active", "scored", "company_wide"}
MAX_SERVICES = 20  # of one question; the catalog holds fewer
MAX_OFFERINGS = 40  # of one question: the names of the old and the new are read with one bound value each, and D1 takes 100
CRITERION = f"SELECT c.*, {RUBRIC_SERVICES}, {RUBRIC_OFFERINGS} FROM rubric_criterion c WHERE c.id = ?"


def criterion_links(database: Any, criterion_id: str, service_ids: list[str]) -> tuple[Any, Any]:
    """(add, remove): the statements that make these the services of a question. Run add before the
    question's own update and remove after it: the database never lets a NEED question be without a
    service, and never lets a question become NEED without one. An unknown service fails add."""
    listed = json.dumps(service_ids)  # one bound value, whatever the number of services
    add = "INSERT OR IGNORE INTO rubric_criterion_service (criterion_id, service_id) SELECT ?1, value FROM json_each(?2)"
    remove = "DELETE FROM rubric_criterion_service WHERE criterion_id = ?1 AND service_id NOT IN (SELECT value FROM json_each(?2))"
    return database.prepare(add).bind(criterion_id, listed), database.prepare(remove).bind(criterion_id, listed)


def offering_links(database: Any, criterion_id: str, offering_ids: list[str]) -> list[Any]:
    """The statements that make these the offerings of a question. Run them after its services are as they will
    be: the database takes a new link only for an offering of a service the question is about. A link the
    question has already is left alone, also one that waits for its service to come back."""
    listed = json.dumps(offering_ids)
    # The rows that are there are left out by the SELECT: OR IGNORE would run the trigger for them all the same.
    add = (
        "INSERT INTO rubric_criterion_offering (criterion_id, offering_id) SELECT ?1, value FROM json_each(?2)"
        " WHERE value NOT IN (SELECT offering_id FROM rubric_criterion_offering WHERE criterion_id = ?1)"
    )
    remove = "DELETE FROM rubric_criterion_offering WHERE criterion_id = ?1 AND offering_id NOT IN (SELECT value FROM json_each(?2))"
    return [database.prepare(add).bind(criterion_id, listed), database.prepare(remove).bind(criterion_id, listed)]


def question_offerings(body: dict[str, Any]) -> list[str] | None:
    """The offerings a body names for a question, or None when it names none. Raises BadBody for too many."""
    offerings = id_list(body, "offering_ids")
    if offerings is not None and len(offerings) > MAX_OFFERINGS:
        raise BadBody(f"offering_ids holds at most {MAX_OFFERINGS} offerings")
    return offerings


def question_services(body: dict[str, Any]) -> list[str] | None:
    """The services a body names for a question, or None when it names none. Raises BadBody for too many."""
    services = id_list(body, "service_ids")
    if services is not None and len(services) > MAX_SERVICES:
        raise BadBody(f"service_ids holds at most {MAX_SERVICES} services")
    return services


@app.get("/api/v1/rubric", response_model=Items[contract.RubricQuestion])
@action(READ)
async def list_rubric(request: Request) -> JSONResponse:
    try:
        result = await db(request).prepare(f"SELECT c.*, {RUBRIC_SERVICES}, {RUBRIC_OFFERINGS} {RUBRIC_FROM} {RUBRIC_ORDER}").all()
        items = with_links(result["results"])
    except Exception as e:
        return failed(request, "list_rubric", e)
    return JSONResponse({"items": items})


@app.post("/api/v1/rubric/recompute", response_model=contract.Recomputed, status_code=202)
@action(WRITE)
async def recompute_scores(request: Request) -> JSONResponse:
    # The request is recorded and the rescoring runs on the queue, whatever the switch says: a person
    # asked (specs/052-recompute-on-queue/spec.md). The answer is how many companies will be rescored.
    database = db(request)
    try:
        counting = database.prepare("SELECT COUNT(DISTINCT p.company_id) AS companies FROM rubric_answer a JOIN property p ON p.id = a.property_id")
        results = await database.batch([rescore_mark(database), counting])
        count = results[1]["results"][0]["companies"]
    except Exception as e:
        return failed(request, "request_rescore", e)
    if not await queue_rescore(request.scope["env"], force=True):
        # With the switch OFF nothing else would start this job, so the caller is told and asks again.
        return failed(request, "queue_rescore", RuntimeError("the rescore job could not be queued"))
    return JSONResponse({"companies": count}, status_code=202)


@app.post("/api/v1/rubric", response_model=contract.RubricQuestion, status_code=201)
@action(MANAGE)
@takes(contract.CriterionBody)
async def create_criterion(request: Request, body: dict[str, Any]) -> JSONResponse:
    try:
        values = clean(body, CRITERION_FIELDS)
        services = question_services(body) or []
        offerings = question_offerings(body) or []
        # A question about services is a Need question unless it says FIT; any other is a Fit question.
        values["section"] = values.get("section") or ("NEED" if services else "FIT")
        if values["section"] == "NEED" and not services:
            raise BadBody("need_requires_service: a NEED question names at least one service in service_ids")
        if not values.get("prompt"):
            raise BadBody("prompt is required")
        if not valid_config(values.get("answer_type") or "YES_NO", values.get("config_json")):
            raise BadBody("the configuration does not suit the answer type")
    except BadBody as e:
        return failed(request, "read_criterion", e)
    values["id"] = str(uuid.uuid4())

    database = db(request)
    try:
        column = await unknown_code(database, values, CRITERION_CODES)
    except Exception as e:
        return failed(request, "check_criterion", e)
    if column:
        return error(request, 400)

    try:
        # The question and its services are one batch. An unknown service fails it (service_unknown): 400, nothing stored.
        add, _ = criterion_links(database, values["id"], services)
        links = offering_links(database, values["id"], offerings)
        results = await database.batch([insert(database, "rubric_criterion", values), add, *links, rescore_mark(database), database.prepare(CRITERION).bind(values["id"])])
        row = with_links(results[-1]["results"])[0]
    except Exception as e:
        return failed(request, "insert_criterion", e)

    try:
        # A new criterion is unanswered everywhere, which lowers confidence.
        await rescore_after(request)
    except Exception as e:
        return failed(request, "rescore_after_criterion", e)
    return JSONResponse(row, status_code=201)


@app.patch("/api/v1/rubric/{criterion_id}", response_model=contract.RubricQuestion)
@action(MANAGE)
@takes(contract.CriterionBody)
@reread
async def update_criterion(request: Request, criterion_id: str, body: dict[str, Any]) -> JSONResponse:
    try:
        values = clean(body, CRITERION_FIELDS)
        services = question_services(body)
        offerings = question_offerings(body)
    except BadBody as e:
        return failed(request, "read_criterion", e)

    database = db(request)
    try:
        found = await database.prepare(CRITERION).bind(criterion_id).all()
        rows = with_links(found["results"])
    except Exception as e:
        return failed(request, "load_criterion", e)
    if not rows:
        return error(request, 404)
    current = rows[0]

    changed = {column: value for column, value in values.items() if value != current[column]}
    if services == current["service_ids"]:
        services = None
    if offerings == current["offering_ids"]:
        offerings = None
    merged = {**current, **values}
    try:
        column = await unknown_code(database, changed, CRITERION_CODES)
    except Exception as e:
        return failed(request, "check_criterion", e)
    if column or not valid_config(merged["answer_type"], merged["config_json"]):
        return error(request, 400)
    if merged["section"] == "NEED" and not (current["service_ids"] if services is None else services):
        return failed(request, "read_criterion", BadBody("need_requires_service: a NEED question names at least one service in service_ids"))

    if not changed and services is None and offerings is None:
        return JSONResponse(current)
    rescore = bool(SCORING_COLUMNS & set(changed)) or services is not None or offerings is not None
    try:
        edits = {**changed, **{key: ids for key, ids in (("service_ids", services), ("offering_ids", offerings)) if ids is not None}}
        await audit(request, f"the rubric question {current['prompt']}", None, current, edits)  # no company: the Worker log only
        statements: list[Any] = []
        if {"answer_type", "config_json"} & set(changed):
            # The two were checked against each other, so both must still be as read.
            read = {column: current[column] for column in ("answer_type", "config_json")}
            statements.append(edit_guard(database, "rubric_criterion", criterion_id, current, read))
        # New services first, then the question, then the services that go. The rule that a NEED question has a
        # service was checked on a read; the database holds it in this batch (the triggers of migration 0058),
        # so a change that arrived in between fails the batch and nothing is written.
        add, remove = criterion_links(database, criterion_id, services) if services is not None else (None, None)
        statements += [add] if add else []
        statements += [update(database, "rubric_criterion", changed, criterion_id, stamp=False)] if changed else []
        statements += [remove] if remove else []
        statements += offering_links(database, criterion_id, offerings) if offerings is not None else []
        statements += [rescore_mark(database)] if rescore else []
        statements.append(database.prepare(CRITERION).bind(criterion_id))
        results = await database.batch(statements)
        after = with_links(results[-1]["results"])
    except Exception as e:
        return failed(request, "update_criterion", e)
    if not after:
        return error(request, 404)  # deleted meanwhile: the question is not written
    row = after[0]

    if rescore:
        try:
            await rescore_after(request)
        except Exception as e:
            return failed(request, "rescore_after_criterion", e)
    return JSONResponse(row)


# ---- Answers -------------------------------------------------------------------------------------

# Every active question, with a property's answer beside it (specs/126-properties/spec.md). An unanswered one has a null
# value. {properties} joins the properties p whose answers are read: ANSWERS_OF reads one, the property ?1 (none, and
# every question with no answer, when ?1 is null), and COMPANY_ANSWERS_OF every property of the company ?1, each
# question once for each.
#
# {answer} is the property whose answer is taken: p's own, or in the company's combined view the company's answer to a
# company-wide question (core.answer_property, specs/128-online-checkout/spec.md, FR-009). from_property_id names it,
# and from_site gives its website when it is another property than p.
_ANSWERS = (
    f"SELECT c.*, {RUBRIC_SERVICES}, p.id AS property_id, a.value, a.points, a.source, a.ai_run_id, a.answered_by, a.answered_at, x.cleared_by, x.cleared_at,"
    f" a.property_id AS from_property_id, CASE WHEN a.property_id <> p.id THEN {{from_site}} END AS from_site"
    f" {RUBRIC_FROM} {{properties}} LEFT JOIN rubric_answer a ON a.criterion_id = c.id AND a.property_id = {{answer}}"
    " LEFT JOIN rubric_cleared x ON x.criterion_id = c.id AND x.property_id = p.id"
    f" WHERE c.active = 1 {RUBRIC_ORDER}"
)
ANSWERS_OF = _ANSWERS.format(properties="LEFT JOIN property p ON p.id = ?1", answer="p.id", from_site=FROM_SITE)
COMPANY_ANSWERS_OF = _ANSWERS.format(properties="JOIN property p ON p.company_id = ?1", answer=answer_property("p.id", "?1"), from_site=FROM_SITE)
# The answers behind one service's scores: of the property named (?2), else of the property the company's combined
# scores of the service ?3 are from, else of its primary property. Without ?2 it is the combined view.
SERVICE_ANSWERS_OF = _ANSWERS.format(
    properties="LEFT JOIN property p ON p.company_id = ?1 AND p.id = COALESCE(?2, (SELECT property_id FROM company_service"
    " WHERE company_id = ?1 AND service_id = ?3), (SELECT id FROM property WHERE company_id = ?1 AND is_primary = 1))",
    answer=f"CASE WHEN ?2 IS NULL THEN {answer_property('p.id', '?1')} ELSE p.id END",
    from_site=FROM_SITE,
)


@app.get("/api/v1/companies/{company_id}/answers", response_model=Items[contract.Answer])
@action(READ)
async def list_answers(request: Request, company_id: str, property_id: ForProperty = None) -> JSONResponse:
    """Every active question with the answer of one property of the company (specs/126-properties/spec.md)."""
    try:
        company, own = await property_of(db(request), company_id, property_id)
        result = await db(request).prepare(ANSWERS_OF).bind(own).all()
    except Exception as e:
        return failed(request, "list_answers", e)
    if not company:
        return error(request, 404)
    try:
        items = with_links(result["results"])
    except Exception as e:
        return failed(request, "read_answers", e)
    return JSONResponse({"items": items})


# ---- The scores of each service (specs/110-service-scores/spec.md) -------------------------------


# What company_services reads, for the company's combined scores or for one property's (specs/126-properties/spec.md).
# Binds: the company, and for one property's scores the property too.
SCORES_OF = {
    False: (
        "SELECT id, lead_service_id FROM company WHERE id = ?1",
        "SELECT * FROM company_service WHERE company_id = ?1",
        "SELECT * FROM company_offering WHERE company_id = ?1",
    ),
    True: (
        "SELECT c.id, p.lead_service_id FROM company c JOIN property p ON p.company_id = c.id AND p.id = ?2 WHERE c.id = ?1",
        "SELECT service_id, fit_score, need_score, confidence, recommendation, property_id FROM property_service WHERE property_id = ?2",
        "SELECT offering_id, need_score, confidence, property_id FROM property_offering WHERE property_id = ?2",
    ),
}


@app.get("/api/v1/companies/{company_id}/services", response_model=contract.Counted[contract.CompanyService])
@action(READ)
async def company_services(request: Request, company_id: str, property_id: Annotated[str | None, Query(max_length=40, description="One property of the company: its own scores. Default: the company's combined scores, each from the property with the highest Need for the service.")] = None) -> JSONResponse:
    """Every active service with the company's stored scores for it, in the order of the services, also one with no
    score yet. The scores are the company's combined ones, each from one of its properties, or one property's with
    property_id (specs/126-properties/spec.md). The reason of each is made now, as in the list, from the answers in
    effect of the property the scores are from."""
    database = db(request)
    own = property_id is not None
    head, service_sql, offering_sql = SCORES_OF[own]
    binds = (company_id, property_id) if own else (company_id,)
    try:
        # One batch, so the scores, the lead service, and the answers are of one moment.
        company, services, stored, found, settings, offerings, needed, links = await database.batch(
            [
                database.prepare(head).bind(*binds),
                database.prepare("SELECT * FROM service WHERE active = 1 ORDER BY sort_order, name, id"),
                database.prepare(service_sql).bind(*binds),
                database.prepare(ANSWERS_OF).bind(property_id) if own else database.prepare(COMPANY_ANSWERS_OF).bind(company_id),
                database.prepare(SKIP_LIMITS),
                # The offerings (specs/114-offerings/spec.md): all that are active, the Need of each, and their questions.
                database.prepare("SELECT * FROM service_offering WHERE active = 1 ORDER BY sort_order, name, id"),
                database.prepare(offering_sql).bind(*binds),
                database.prepare("SELECT criterion_id, offering_id FROM rubric_criterion_offering"),
            ]
        )
    except Exception as e:
        return failed(request, "load_company_services", e)
    if not company["results"]:
        return error(request, 404)
    try:
        in_effect = [row for row in questions_in_use(with_links(found["results"]), services["results"]) if row["scored"]]
        limits = skip_limits(settings["results"])
    except Exception as e:
        return failed(request, "read_company_services", e)
    scores: dict[str, Row] = {row["service_id"]: row for row in stored["results"]}
    needs: dict[str, Row] = {row["offering_id"]: row for row in needed["results"]}
    asked: dict[str, set[str]] = {}  # the questions of each offering
    for link in links["results"]:
        asked.setdefault(link["offering_id"], set()).add(link["criterion_id"])
    items: list[Row] = []
    for service in services["results"]:
        held: Row = scores.get(service["id"], {})
        numbers: Row = {key: held.get(key) for key in ("fit_score", "need_score", "confidence", "recommendation")}
        # The answers of the property these scores are from (one property's own: all that were read are its).
        source = held.get("property_id")
        answers = in_effect if own else [row for row in in_effect if row["property_id"] == source]
        about_it = [row for row in answers if about(row, service["id"])]
        under: list[Row] = [offering for offering in offerings["results"] if offering["service_id"] == service["id"]]
        with_need: list[Row] = [
            {
                "offering_id": offering["id"],
                **{key: offering[key] for key in ("name", "description", "offered")},
                **{key: needs[offering["id"]][key] for key in ("need_score", "confidence")},
                # From the answers of the property the offering's Need is from, which can be another than the service's.
                "reason": need_reason(
                    [
                        row
                        for row in in_effect
                        if (own or row["property_id"] == needs[offering["id"]]["property_id"])
                        and row["id"] in asked.get(offering["id"], set())
                        and service["id"] in row["service_ids"]
                    ]
                ),
            }
            for offering in under
            if offering["id"] in needs
        ]
        with_need.sort(key=lambda row: -row["need_score"])  # the highest Need first; equal ones keep the order of the offerings
        items.append(
            {
                "service_id": service["id"],
                **{key: service[key] for key in ("name", "category", "offered", "sort_order")},
                "scored": bool(held),
                "lead": service["id"] == company["results"][0]["lead_service_id"],
                "property_id": source,
                **numbers,
                "reason": quick_reason(numbers["recommendation"], numbers["fit_score"], numbers["need_score"], limits, about_it),
                "offerings": with_need,
                "other_offerings": len(under) - len(with_need),
            }
        )
    return JSONResponse({"items": items, "total": len(items)})


@app.get("/api/v1/companies/{company_id}/services/{service_id}/reasons", response_model=contract.Counted[contract.ServiceReason])
@action(READ)
async def service_reasons(request: Request, company_id: str, service_id: str, property_id: Annotated[str | None, Query(max_length=40, description="One property of the company: its answers. Default: the answers of the property the company's scores of the service are from, else of its primary property.")] = None) -> JSONResponse:
    """Every question that counts for one service, answered or not: the general FIT questions and those
    that name the service, with the answers of one property (specs/126-properties/spec.md). A retired service has
    none: it is not scored."""
    database = db(request)
    try:
        company, services, found, named = await database.batch(
            [
                database.prepare("SELECT id FROM company WHERE id = ?").bind(company_id),
                database.prepare("SELECT * FROM service"),
                database.prepare(SERVICE_ANSWERS_OF).bind(company_id, property_id, service_id),
                database.prepare("SELECT id FROM property WHERE id = ? AND company_id = ?").bind(property_id, company_id),
            ]
        )
    except Exception as e:
        return failed(request, "load_service_reasons", e)
    service = next((row for row in services["results"] if row["id"] == service_id), None)
    if not company["results"] or not service:
        return error(request, 404)
    if property_id is not None and not named["results"]:
        return failed(request, "read_service_reasons", BadBody("property_id names no property of the company"))
    try:
        used = questions_in_use(with_links(found["results"]), services["results"]) if service["active"] else []
    except Exception as e:
        return failed(request, "read_service_reasons", e)
    items = [{**row, "effect": effect(row)} for row in used if about(row, service_id)]
    return JSONResponse({"items": items, "total": len(items)})


# For each question, the answer of the applied run with the latest moment: what a hand-back puts in place.
APPLIED_ANSWERS = (
    "SELECT criterion_id, value, basis, ai_run_id FROM (SELECT a.criterion_id, a.value, a.basis, a.ai_run_id, ROW_NUMBER() OVER (PARTITION BY a.criterion_id"
    " ORDER BY julianday(COALESCE(i.created_at, r.created_at)) DESC, julianday(r.created_at) DESC, r.id DESC) AS place"
    " FROM ai_run_answer a JOIN ai_run r ON r.id = a.ai_run_id LEFT JOIN ai_run i ON i.id = r.input_run_id"
    " WHERE r.property_id = ? AND r.applied_at IS NOT NULL) WHERE place = 1"
)


@app.put("/api/v1/companies/{company_id}/answers", response_model=contract.Scores)
@action(WRITE)
@takes(contract.AnswersBody)
async def set_answers(request: Request, company_id: str, body: dict[str, Any]) -> JSONResponse:
    """Set, change, or clear the answers of one property, or hand questions back to automation. What a person sets, changes, or clears
    stays: no run replaces or refills it, until it is handed back with automatic. The answer is the company's combined scores
    (specs/126-properties/spec.md)."""
    entries: Any = body.get("answers")
    if not isinstance(entries, list) or not entries:
        return error(request, 400)

    database = db(request)
    try:
        exists, property_id = await property_of(database, company_id, named_property(body))
    except BadBody as e:
        return failed(request, "read_answers", e)
    except Exception as e:
        return failed(request, "load_property", e)
    if not exists:
        return error(request, 404)
    if not property_id:
        log_error(request, "read_answers", RuntimeError("the company has no primary property, which every company has (decision 28)"))
        return error(request, 409)
    for attempt in range(SCORE_TRIES):
        try:
            # One read, so the answers, the rubric, and the company's mark are of one moment.
            criteria, services, thresholds, (found, stored, empty, applied, own_rows, gone_rows, key_rows, every, holdings) = await read_for_scoring(
                database,
                database.prepare(f"{SCORED_COMPANY} WHERE id = ?").bind(company_id),
                database.prepare("SELECT criterion_id, value, source FROM rubric_answer WHERE property_id = ?").bind(property_id),
                database.prepare("SELECT criterion_id FROM rubric_cleared WHERE property_id = ?").bind(property_id),
                database.prepare(APPLIED_ANSWERS).bind(property_id),
                database.prepare(OWN_FACTS).bind(property_id),
                database.prepare("SELECT key FROM fact_cleared WHERE property_id = ?").bind(property_id),
                database.prepare("SELECT key, value_type FROM enrichment_key"),
                # The answers of the company's properties, and its properties: the company's scores combine them all.
                database.prepare(COMPANY_ANSWERS).bind(company_id),
                database.prepare(f"{SCORED_PROPERTIES} WHERE company_id = ?").bind(company_id),
            )
        except Exception as e:
            return failed(request, "load_answers", e)
        if not found:
            return error(request, 404)
        company = found[0]

        in_use = {criterion["id"]: criterion for criterion in criteria if criterion["active"]}
        answers: Row = {row["criterion_id"]: row["value"] for row in stored}
        sources: Row = {row["criterion_id"]: row["source"] for row in stored}
        cleared = {row["criterion_id"] for row in empty}
        from_runs: dict[str, Row] = {row["criterion_id"]: row for row in applied}
        before: Row = {}
        after: Values = {}
        statements: list[Any] = []
        facts_held = decided_facts(own_rows, gone_rows, key_rows)
        notes: list[str] = []  # changes of who holds a question, which a change of its value does not show
        named_once: set[str] = set()
        try:
            for entry in cast(list[Any], entries):
                given: Row = cast(Row, entry) if isinstance(entry, dict) else {}
                named = given.get("criterion_id")
                criterion = in_use.get(named) if isinstance(named, str) else None  # a list or an object cannot be looked up
                if criterion is None:
                    raise BadBody("an answer names no criterion in use")
                if criterion["id"] in named_once:
                    raise BadBody("a criterion is answered twice")  # the second would be recorded against the first
                named_once.add(criterion["id"])
                value = given.get("value")
                clear, automatic = given.get("clear"), given.get("automatic")
                if any(switch is not None and not isinstance(switch, bool) for switch in (clear, automatic)):
                    raise BadBody("clear and automatic are true or false")
                blank = value is None or value == ""
                if (clear and not blank) or (automatic and (not blank or clear)):
                    raise BadBody("an entry gives a value, clears, or hands the question back")
                cid = criterion["id"]
                forget = database.prepare("DELETE FROM rubric_cleared WHERE property_id = ? AND criterion_id = ?").bind(property_id, cid)
                drop = database.prepare("DELETE FROM rubric_answer WHERE property_id = ? AND criterion_id = ?").bind(property_id, cid)
                caller = request.state.identity["id"]
                if automatic:
                    if cid not in cleared and sources.get(cid) != "MANUAL":
                        continue  # nothing a person holds
                    statements += [forget, drop]
                    old = answers.pop(cid, None)
                    given_back = from_runs.get(cid)
                    # The facts a person decided hold here as in every apply.
                    value_back = by_the_facts(criterion, given_back["value"], given_back["basis"], *facts_held)[0] if given_back else None
                    earned = points(criterion, value_back) if value_back is not None else None
                    if given_back and value_back is not None and earned is not None:
                        answers[cid] = value_back
                        sql = (
                            "INSERT INTO rubric_answer (property_id, criterion_id, value, points, source, ai_run_id, answered_by)"
                            " VALUES (?, ?, ?, ?, 'AI', ?, ?)"
                        )
                        statements.append(database.prepare(sql).bind(property_id, cid, value_back, earned, given_back["ai_run_id"], caller))
                    if old is not None and old != answers.get(cid):
                        before[cid], after[cid] = old, answers.get(cid)
                    notes.append(f"The question {criterion['prompt']} was handed back to automation.")
                    continue
                if blank:
                    # Removing an answer is a decision, which is remembered. A blank for an unanswered question does
                    # nothing, so that saving a whole form clears nothing; clear keeps such a question empty.
                    if cid in answers:
                        before[cid], after[cid] = answers.pop(cid), None
                        statements.append(drop)
                    elif not clear or cid in cleared:
                        continue
                    else:
                        notes.append(f"The question {criterion['prompt']} is to stay unanswered.")
                    remember = "INSERT OR IGNORE INTO rubric_cleared (property_id, criterion_id, cleared_by) VALUES (?, ?, ?)"
                    statements.append(database.prepare(remember).bind(property_id, cid, caller))
                    continue
                if cid in cleared:
                    statements.append(forget)
                text = str(value).strip()
                text = text.upper() if criterion["answer_type"] == "YES_NO" else text
                earned = None if isinstance(value, bool) else points(criterion, text)
                if earned is None:
                    raise BadBody("a value does not suit its criterion")
                if answers.get(criterion["id"]) == text:
                    # Unchanged, so it is not written: its source, its run, the person, and the time stay
                    # as they were. A screen may send the whole form (specs/041-unchanged-answers/spec.md).
                    continue
                if answers.get(criterion["id"], text) != text:
                    before[criterion["id"]], after[criterion["id"]] = answers[criterion["id"]], text
                answers[criterion["id"]] = text
                sql = (
                    "INSERT INTO rubric_answer (property_id, criterion_id, value, points, source, answered_by)"
                    " VALUES (?, ?, ?, ?, 'MANUAL', ?) ON CONFLICT (property_id, criterion_id) DO UPDATE SET"
                    " value = excluded.value, points = excluded.points, source = 'MANUAL', ai_run_id = NULL,"
                    f" answered_by = excluded.answered_by, answered_at = {NOW}"
                )
                caller = request.state.identity["id"]
                statements.append(database.prepare(sql).bind(property_id, criterion["id"], text, earned, caller))
            scores = score_company(criteria, {**answers_by_property(every), property_id: answers}, services, thresholds, holdings)
        except BadBody as e:
            return failed(request, "read_answers", e)

        try:
            # A changed or cleared answer is recorded first. The answers and their scores are one transaction.
            prompts = {criterion["id"]: criterion["prompt"] for criterion in criteria}
            record = await audit(request, "the answers", company_id, before, after, answer_subject(prompts)) if after else []
            for note in notes:
                log_change(request, note, company_id)
                entry = {"id": str(uuid.uuid4()), "company_id": company_id, "kind": "SYSTEM", "body": note, "created_by": request.state.identity["id"]}
                record.append(insert(database, "activity", entry))
            await database.batch(record + statements + score_writes(request, company, scores))
        except Exception as e:
            if attempt + 1 < SCORE_TRIES and await scores_moved(database, [company]):
                # Another writer was first: read again, and put these answers on what is stored now.
                logger.info(json.dumps({"event": "carmen_scores_again", "step": "store_answers", "company_id": company_id}))
                continue
            return failed(request, "store_answers", e)
        return JSONResponse(scores_body(scores, services))
    return error(request, 500)  # not reached: the last try answers


# ---- Enrichment facts ----------------------------------------------------------------------------

def fact_fields(entry: object) -> Values:
    """The writable keys of one fact in a request. Raises BadBody for a wrong type."""
    fact: Row = dict(cast(Row, entry)) if isinstance(entry, dict) else {}
    if isinstance(fact.get("value"), (int, float)) and not isinstance(fact["value"], bool):
        fact["value"] = str(fact["value"])  # a number is stored as text, like every value
    return clean(fact, FACT_FIELDS)


# For auto-complete: the well-known keys, then any other key already in use. The keys in use are
# found by stepping through the index enrichment_fact_key_idx from one key to the next, one row
# read for each key (specs/069-fact-names-by-index/spec.md). SELECT DISTINCT read every fact.
FACT_KEYS = (
    "WITH RECURSIVE used(key) AS (SELECT MIN(key) FROM enrichment_fact"
    " UNION ALL SELECT (SELECT MIN(key) FROM enrichment_fact WHERE key > used.key) FROM used WHERE used.key IS NOT NULL)"
    " SELECT * FROM (SELECT key, label, value_type, description, sort_order FROM enrichment_key WHERE active = 1"
    " UNION ALL SELECT key, NULL, 'TEXT', NULL, NULL FROM used"
    " WHERE key IS NOT NULL AND key NOT IN (SELECT key FROM enrichment_key)) ORDER BY sort_order IS NULL, sort_order, key"
)


@app.get("/api/v1/facts/keys", response_model=Items[contract.FactKey])
@action(READ)
async def list_fact_keys(request: Request) -> JSONResponse:
    try:
        result = await db(request).prepare(FACT_KEYS).all()
    except Exception as e:
        return failed(request, "list_fact_keys", e)
    return JSONResponse({"items": result["results"]})


# The sources that a service may not name: those Carmen writes alone, and a person's.
MACHINE_REFUSED = (*RESERVED_SOURCES, "MANUAL")


@app.get("/api/v1/companies/{company_id}/facts", response_model=Page[models.EnrichmentFact])
@action(READ)
async def list_facts(
    request: Request,
    company_id: str,
    latest: bool = Query(False, description="With true, the list holds the current fact of each key: a person's before any other, and none from automation for a key a person deleted. Default false: every fact, newest first."),
    limit: int = Query(50, ge=1, le=200),
    cursor: Cursor = 0,
    property_id: ForProperty = None,
) -> JSONResponse:
    """The facts of one property of the company (specs/126-properties/spec.md)."""
    if latest:
        # The current fact of each key, by key.
        sql = current_facts(FACT_COLUMNS) + " ORDER BY key"
    else:
        sql = f"SELECT {FACT_COLUMNS} FROM enrichment_fact WHERE property_id = ? ORDER BY {NEWEST_FACT}"
    try:
        company, own = await property_of(db(request), company_id, property_id)
        result = await read_page(db(request), sql, [own], limit, cursor)
    except Exception as e:
        return failed(request, "list_facts", e)
    if not company:
        return error(request, 404)
    return page(result, limit, cursor)


def remember_delete(request: Request, fact: Row, key: str, fact_id: str) -> list[Any]:
    """The statement that remembers that a person took away the current fact of a key of the fact's property, so that no
    fact from automation takes its place. The statement itself decides whether the fact is the current one, so it comes
    before the write that takes it away. None for a key the uptime checker owns."""
    sql = (
        "INSERT OR IGNORE INTO fact_cleared (property_id, key, cleared_by) SELECT ?, ?, ?"
        f" WHERE ? = (SELECT id FROM ({current_facts('id', 'property_id = ? AND key = ?')}))"
    )
    if key in CHECKER_FACTS:
        return []
    caller = request.state.identity["id"]
    return [db(request).prepare(sql).bind(fact["property_id"], key, caller, fact_id, fact["property_id"], key)]


def fact_inserts(database: Any, property_id: str, given: object, source: str, types: dict[str, str]) -> list[Any]:
    """One INSERT for each fact of a request, for the property. types holds the value type of each well-known key.
    Raises BadBody for anything but a list of facts that each have a key and a value."""
    if not isinstance(given, list) or not given:
        raise BadBody("facts must be a list with at least one fact")
    statements: list[Any] = []
    for entry in cast(list[Any], given):
        values = fact_fields(entry)
        values["key"] = fact_key(values.get("key") or "")
        if not values["key"] or not values.get("value"):
            raise BadBody("a fact needs a key and a value")
        owned_fact(values["key"])
        values["value"] = fact_value(values["value"], types.get(values["key"]))
        values.update(id=str(uuid.uuid4()), property_id=property_id, source=source)
        statements.append(insert(database, "enrichment_fact", values))
    return statements


@app.post("/api/v1/companies/{company_id}/facts", response_model=Items[models.EnrichmentFact], status_code=201)
@action(WRITE)
@takes(contract.FactsBody)
async def create_facts(request: Request, company_id: str, body: dict[str, Any]) -> JSONResponse:
    """Add facts to one property of the company (specs/126-properties/spec.md)."""
    try:
        company, property_id = await property_of(db(request), company_id, named_property(body))
        known = await db(request).prepare("SELECT key, value_type FROM enrichment_key").all()
    except BadBody as e:
        return failed(request, "read_facts", e)
    except Exception as e:
        return failed(request, "load_fact_keys", e)
    types: dict[str, str] = {row["key"]: row["value_type"] for row in known["results"]}

    try:
        # Many facts under "facts", or the body is one fact.
        listed: Any = body.get("facts", [{key: value for key, value in body.items() if key != "property_id"}])
        statements = fact_inserts(db(request), property_id or "", listed, "MANUAL", types)
    except BadBody as e:
        return failed(request, "read_facts", e)
    if not company or not property_id:
        return error(request, 404)

    try:
        # All of them or none: one transaction. A key a person enters is theirs again, so its remembered delete goes.
        keys = json.dumps([fact_key(str(entry.get("key") or "")) for entry in cast(list[Row], listed)])
        forget = db(request).prepare("DELETE FROM fact_cleared WHERE property_id = ? AND key IN (SELECT value FROM json_each(?))").bind(property_id, keys)
        results = await db(request).batch([*statements, forget, move_score_mark(db(request), company_id)])
        rows = [result["results"][0] for result in results[: len(statements)]]
    except Exception as e:
        return failed(request, "insert_facts", e)
    return JSONResponse({"items": rows}, status_code=201)


@app.patch("/api/v1/facts/{fact_id}", response_model=models.EnrichmentFact)
@action(WRITE)
@takes(contract.FactIn)
@reread
async def update_fact(request: Request, fact_id: str, body: dict[str, Any]) -> JSONResponse:
    try:
        values = fact_fields(body)
        if "key" in values:
            values["key"] = fact_key(values["key"] or "")
        if ("key" in values and not values["key"]) or ("value" in values and not values["value"]):
            raise BadBody("a fact needs a key and a value")
    except BadBody as e:
        return failed(request, "read_fact", e)

    try:
        current = await db(request).prepare(f"SELECT {FACT_COLUMNS}, {FACT_COMPANY} FROM enrichment_fact WHERE id = ?").bind(fact_id).first()
    except Exception as e:
        return failed(request, "load_fact", e)
    if not current:
        return error(request, 404)
    try:
        for name in (current["key"], values.get("key") or ""):
            owned_fact(name)
    except BadBody as e:
        return failed(request, "read_fact", e)

    judged = bool({"key", "value"} & values.keys())
    if judged:
        # The value is checked against the key the fact will have, also when only one of the two is sent.
        key = values.get("key", current["key"])
        try:
            known = await db(request).prepare("SELECT value_type FROM enrichment_key WHERE key = ?").bind(key).first()
            values["value"] = fact_value(values.get("value", current["value"]), known["value_type"] if known else None)
        except Exception as e:
            return failed(request, "check_fact", e)
    changed = {column: value for column, value in values.items() if value != current[column]}
    if not changed:
        return JSONResponse({column: value for column, value in current.items() if column != "company_id"})  # a fact is answered as stored

    try:
        # The record of the old values is written first, in the same transaction as the edit.
        renamed = "key" in changed
        statements = [
            *await audit(request, f"the fact {current['key']}", current["company_id"], current, changed, guard=("enrichment_fact", fact_id)),
            *(remember_delete(request, current, current["key"], fact_id) if renamed else []),
            # A value that a person changes is theirs from then on (specs/072-add-ai-models/spec.md).
            update(db(request), "enrichment_fact", {**changed, "source": "MANUAL"} if {"key", "value"} & changed.keys() else changed, fact_id, stamp=False),
        ]
        if judged:
            statements.insert(0, edit_guard(db(request), "enrichment_fact", fact_id, current, {"key": None, "value": None}))
        written = len(statements) - 1  # the update
        if {"key", "value"} & changed.keys():
            sql = "DELETE FROM fact_cleared WHERE property_id = ? AND key = ?"
            statements.append(db(request).prepare(sql).bind(current["property_id"], changed.get("key", current["key"])))
        statements.append(move_score_mark(db(request), current["company_id"]))
        results = await db(request).batch(statements)
        row = {column: value for column, value in results[written]["results"][0].items()}
    except Exception as e:
        return failed(request, "update_fact", e)
    return JSONResponse(row)


@app.delete("/api/v1/facts/{fact_id}", status_code=204)
@action(WRITE)
@reread
async def delete_fact(request: Request, fact_id: str) -> Response:
    sql = f"SELECT {FACT_COMPANY}, property_id, key, value, source, source_detail, notes, observed_at FROM enrichment_fact WHERE id = ?"
    try:
        current = await db(request).prepare(sql).bind(fact_id).first()
    except Exception as e:
        return failed(request, "load_fact", e)
    if not current:
        return error(request, 404)

    try:
        # The record of what is deleted is written first, in the same transaction as the delete.
        kept = {column: value for column, value in current.items() if column not in ("company_id", "key")}
        # Deleting the current fact of a key is a decision: no fact from automation takes its place. The statement
        # itself decides whether it is the current one, before the delete.
        company_id, key = current["company_id"], current["key"]
        statements = [
            edit_guard(db(request), "enrichment_fact", fact_id, {"key": key}, {"key": key}),  # the sentence names it
            *await audit(request, f"the fact {key}", company_id, kept, None, guard=("enrichment_fact", fact_id)),
            *remember_delete(request, current, key, fact_id),
            db(request).prepare("DELETE FROM enrichment_fact WHERE id = ?").bind(fact_id),
            move_score_mark(db(request), company_id),
        ]
        await db(request).batch(statements)
    except Exception as e:
        return failed(request, "delete_fact", e)
    return Response(status_code=204)


@app.get("/api/v1/companies/{company_id}/facts/cleared", response_model=Items[models.FactCleared])
@action(READ)
async def list_cleared_facts(request: Request, company_id: str, property_id: ForProperty = None) -> JSONResponse:
    """The fact keys of one property whose current fact a person deleted, which automation does not fill."""
    try:
        company, own = await property_of(db(request), company_id, property_id)
        result = await db(request).prepare("SELECT * FROM fact_cleared WHERE property_id = ? ORDER BY key").bind(own).all()
    except Exception as e:
        return failed(request, "list_cleared_facts", e)
    if not company:
        return error(request, 404)
    return JSONResponse({"items": result["results"]})


# Fails, like edit_guard, unless the person's facts of the key are still the ones that were read, with their values.
SAME_OWN_FACTS = (
    "SELECT CASE WHEN (SELECT COUNT(*) FROM enrichment_fact WHERE property_id = ?1 AND key = ?2 AND source = 'MANUAL') = ?4"
    " AND (SELECT COUNT(*) FROM json_each(?3) j JOIN enrichment_fact e ON e.id = json_extract(j.value, '$[0]')"
    " AND e.value = json_extract(j.value, '$[1]') AND e.source = 'MANUAL') = ?4 THEN 1 ELSE abs(-9223372036854775808) END"
)


@app.post("/api/v1/companies/{company_id}/facts/automatic", response_model=Items[models.EnrichmentFact])
@action(WRITE)
@takes(contract.FactKeyBody)
@reread
async def hand_back_fact(request: Request, company_id: str, body: dict[str, Any]) -> JSONResponse:
    """Hand a fact key back to automation. It removes the remembered delete and every fact of the key that a person entered or changed;
    their values stay in the timeline. The newest remaining fact is then current, and is the answer. The key is one property's
    (specs/126-properties/spec.md)."""
    key = fact_key(str(body.get("key") or ""))
    if not key or key in CHECKER_FACTS:
        return error(request, 400)
    database = db(request)
    try:
        exists, property_id = await property_of(database, company_id, named_property(body))
        own, gone = await database.batch(
            [
                database.prepare("SELECT id, value FROM enrichment_fact WHERE property_id = ? AND key = ? AND source = 'MANUAL' ORDER BY id").bind(property_id, key),
                database.prepare("SELECT key FROM fact_cleared WHERE property_id = ? AND key = ?").bind(property_id, key),
            ]
        )
    except BadBody as e:
        return failed(request, "read_fact_hand_back", e)
    except Exception as e:
        return failed(request, "load_fact_hand_back", e)
    if not exists:
        return error(request, 404)
    mine: list[Row] = own["results"]
    if mine or gone["results"]:
        removed = ", ".join(f'"{row["value"]}"' for row in mine)
        note = f"The fact {key} was handed back to automation." + (f" Removed what a person had entered: {removed}." if removed else "")
        try:
            log_change(request, note, company_id)
            entry = {"id": str(uuid.uuid4()), "company_id": company_id, "kind": "SYSTEM", "body": note, "created_by": request.state.identity["id"]}
            pairs = json.dumps([[row["id"], row["value"]] for row in mine])
            await database.batch(
                [
                    database.prepare(SAME_OWN_FACTS).bind(property_id, key, pairs, len(mine)),
                    insert(database, "activity", entry),
                    database.prepare("DELETE FROM enrichment_fact WHERE property_id = ? AND key = ? AND source = 'MANUAL'").bind(property_id, key),
                    database.prepare("DELETE FROM fact_cleared WHERE property_id = ? AND key = ?").bind(property_id, key),
                    move_score_mark(database, company_id),
                ]
            )
        except Exception as e:
            return failed(request, "hand_back_fact", e)
    try:
        result = await database.prepare(current_facts(FACT_COLUMNS, "property_id = ? AND key = ?")).bind(property_id, key).all()
    except Exception as e:
        return failed(request, "load_current_fact", e)
    return JSONResponse({"items": result["results"]})


# ---- Today ---------------------------------------------------------------------------------------

# The company's lead service, with its Need (specs/087-today-need-service/spec.md). It was the offered
# service with the highest Need, and is the lead service since specs/110-service-scores/spec.md.
NEED_SERVICE = (
    "(SELECT json_object('service_id', s.id, 'name', s.name, 'need_score', cs.need_score)"
    " FROM company_service cs JOIN service s ON s.id = cs.service_id"
    " WHERE cs.company_id = company.id AND cs.service_id = company.lead_service_id) AS need_service"
)


@app.get("/api/v1/today", response_model=contract.Today)
@action(READ)
async def today(request: Request, limit: int = Query(50, ge=1, le=200), cursor: Cursor = 0) -> JSONResponse:
    database = db(request)
    sql = "SELECT key, value FROM setting WHERE key IN ('digest.time_zone', 'renewal.default_notice_days')"
    try:
        found = await database.prepare(sql).all()
        settings: dict[str, str] = {row["key"]: row["value"] for row in found["results"]}
        notice_days = whole_setting(settings.get("renewal.default_notice_days"), 30)
    except Exception as e:
        return failed(request, "load_today_settings", e)

    # The answer says which zone was used: an unknown name falls back to UTC.
    date, zone = local_date(settings.get("digest.time_zone"))

    # Each list with the values it binds. limit and cursor cut every list alike; a screen that pages one list reads that one.
    queries: dict[str, tuple[str, list[Any]]] = {
        "tasks_overdue": (TODAY_TASKS.format("<"), [date]),
        "tasks_due": (TODAY_TASKS.format("="), [date]),
        # Leads waiting for a first score, newest first.
        "leads_unscored": (TODAY_UNSCORED, []),
        # Reach out before Maybe, then the highest scores.
        "top_leads": (
            TODAY_LEADS.format(
                "recommendation IN ('REACH_OUT', 'MAYBE') ORDER BY recommendation = 'REACH_OUT' DESC,"
                " COALESCE(fit_score, 0) + COALESCE(need_score, 0) DESC, id"
            ).replace(f"SELECT {COMPANY_ROW}", f"SELECT {COMPANY_ROW}, {NEED_SERVICE}", 1),
            [],
        ),
        # Open deals with nothing planned, the one touched last first, as every list by date.
        "deals_without_task": (
            "SELECT d.*, p.company_id, c.name AS company_name FROM deal d JOIN property p ON p.id = d.property_id"
            " JOIN company c ON c.id = p.company_id WHERE d.stage NOT IN ('WON', 'LOST') AND NOT EXISTS"
            " (SELECT 1 FROM task t WHERE t.deal_id = d.id AND t.status = 'OPEN') ORDER BY d.updated_at DESC, d.id",
            [],
        ),
        "agreements_renewing": (TODAY_RENEWING, [notice_days, notice_days, date]),
        # The dossier is left out: it can be long.
        "runs_in_progress": (
            "SELECT r.id, p.company_id, r.property_id, c.name AS company_name, r.kind, r.ai_model_id, r.status, r.created_at,"
            " r.started_at FROM ai_run r JOIN property p ON p.id = r.property_id JOIN company c ON c.id = p.company_id"
            " WHERE r.status IN ('QUEUED', 'RUNNING', 'HELD') ORDER BY r.created_at DESC, r.id",
            [],
        ),
    }
    try:
        results = await read_lists(database, [(sql, params, limit) for sql, params in queries.values()], cursor)
        lists: dict[str, Any] = {name: result["results"] for name, result in zip(queries, results, strict=True)}
        lists["top_leads"] = [nested(row, "need_service") for row in lists["top_leads"]]
        lists["totals"] = {name: result["total"] for name, result in zip(queries, results, strict=True)}
    except Exception as e:
        return failed(request, "load_today", e)
    return JSONResponse({"date": date, "time_zone": zone, **lists})


# ---- Deals ---------------------------------------------------------------------------------------

DEAL_SELECT = (
    "SELECT d.*, p.company_id, c.name AS company_name,"
    " (SELECT group_concat(service_id) FROM deal_service ds WHERE ds.deal_id = d.id) AS service_ids,"
    # The latest stage entry of the deal, which is permanent; a deal that never moved entered its stage
    # when it was made (specs/090-deal-stage-entered/spec.md).
    " COALESCE((SELECT MAX(a.created_at) FROM activity a WHERE a.deal_id = d.id AND a.kind = 'STAGE_CHANGE'), d.created_at)"
    " AS stage_entered_at"
    " FROM deal d JOIN property p ON p.id = d.property_id JOIN company c ON c.id = p.company_id"
)


OPEN_DEALS_OF = f"{DEAL_SELECT} WHERE p.company_id = ? AND d.stage NOT IN ('WON', 'LOST') ORDER BY d.created_at DESC, d.id"


def with_services(row: Row) -> Row:
    """A deal or an agreement as returned to a caller: the services it covers are a list."""
    return {**row, "service_ids": sorted(row["service_ids"].split(",")) if row["service_ids"] else []}


def service_links(database: Any, record: str, record_id: str, service_ids: list[str]) -> list[Any]:
    """The statements that link services to a record. record is "deal" or "agreement", never from a caller."""
    sql = f"INSERT INTO {record}_service ({record}_id, service_id) VALUES (?, ?)"
    return [database.prepare(sql).bind(record_id, service_id) for service_id in service_ids]


async def contact_outside(database: Any, values: Values, company_id: str) -> bool:
    """True when the deal's primary contact or its property is not one of the deal's company."""
    for column, table in (("primary_contact_id", "contact"), ("property_id", "property")):
        if values.get(column) is not None:
            sql = f"SELECT 1 AS found FROM {table} WHERE id = ? AND company_id = ?"
            if not await database.prepare(sql).bind(values[column], company_id).first():
                return True
    return False


@app.get("/api/v1/deals", response_model=Page[contract.DealOut])
@action(READ)
async def list_deals(
    request: Request,
    stage: str | None = None,
    company_id: str | None = None,
    owner_id: str | None = None,
    open: bool = Query(False, description="With true, the list holds only deals that are not won or lost. Default false: every deal."),
    limit: int = Query(50, ge=1, le=200),
    cursor: Cursor = 0,
) -> JSONResponse:
    where = ["d.stage NOT IN ('WON', 'LOST')" if open else "1 = 1"]
    params: list[Any] = []
    for condition, value in {"d.stage = ?": stage, "p.company_id = ?": company_id, "d.owner_id = ?": owner_id}.items():
        if value is not None:
            where.append(condition)
            params.append(value)
    sql = f"{DEAL_SELECT} WHERE {' AND '.join(where)} ORDER BY d.created_at DESC, d.id"
    try:
        result = await read_page(db(request), sql, [*params], limit, cursor)
    except Exception as e:
        return failed(request, "list_deals", e)
    result["results"] = [with_services(row) for row in result["results"]]
    return page(result, limit, cursor)


@app.post("/api/v1/deals", response_model=contract.DealOut, status_code=201)
@action(WRITE)
@takes(contract.DealBody)
async def create_deal(request: Request, body: dict[str, Any]) -> JSONResponse:
    try:
        values = clean(body, DEAL_FIELDS)
        services = id_list(body, "service_ids") or []
        if not values.get("company_id"):
            raise BadBody("company_id is required")
    except BadBody as e:
        return failed(request, "read_deal", e)
    company_id = values.pop("company_id")  # a deal is a property's (decision 11), so the company names its property

    database = db(request)
    try:
        company = await database.prepare(f"SELECT {COMPANY_ROW} FROM company WHERE id = ?").bind(company_id).first()
        column = await unknown_code(database, values, DEAL_CODES)
        outside = await contact_outside(database, values, company_id)
        # A deal is for one property (specs/126-properties/spec.md, decision 11): the one named, or the company's only one.
        values["property_id"] = await properties.property_for(database, company_id, values.get("property_id")) if company else None
        target = await database.prepare("SELECT * FROM property WHERE id = ? AND company_id = ?").bind(values["property_id"], company_id).first() if values["property_id"] else None
    except BadBody as e:
        return failed(request, "read_deal", e)
    except Exception as e:
        return failed(request, "check_deal", e)
    if not company or column or outside or not target:
        return error(request, 400)

    values["id"] = str(uuid.uuid4())
    values["name"] = values.get("name") or f"{company['name'] or company['domain'] or 'New'} deal"
    values.setdefault("owner_id", request.state.identity["id"])  # the creator owns it unless the body says otherwise
    statements = [insert(database, "deal", values), *service_links(database, "deal", values["id"], services)]
    # The first deal means the property is in conversation. The change is on the timeline. Always added: the
    # statements apply only to a lead, and the stage that was read may be old. No other property moves (decision 4).
    statements += property_stage_move(request, company_id, target["id"], target["stage"], "PROSPECT", "a deal was created", sure=target["stage"] == "LEAD")
    try:
        await database.batch(statements)
        # Read back: the database sets closed_at for a deal created as WON or LOST.
        row = await database.prepare(f"{DEAL_SELECT} WHERE d.id = ?").bind(values["id"]).first()
    except Exception as e:
        return failed(request, "insert_deal", e)
    return JSONResponse(with_services(row), status_code=201)


@app.get("/api/v1/deals/{deal_id}", response_model=contract.DealOut)
@action(READ)
async def get_deal(request: Request, deal_id: str) -> JSONResponse:
    try:
        row = await db(request).prepare(f"{DEAL_SELECT} WHERE d.id = ?").bind(deal_id).first()
    except Exception as e:
        return failed(request, "load_deal", e)
    return JSONResponse(with_services(row)) if row else error(request, 404)


@app.patch("/api/v1/deals/{deal_id}", response_model=contract.DealOut)
@action(WRITE)
@takes(contract.DealBody)
@reread
async def update_deal(request: Request, deal_id: str, body: dict[str, Any]) -> JSONResponse:
    try:
        values = clean(body, DEAL_FIELDS)
        services = id_list(body, "service_ids")
    except BadBody as e:
        return failed(request, "read_deal", e)
    values.pop("company_id", None)  # a deal stays with its company

    database = db(request)
    try:
        found = await database.prepare(f"{DEAL_SELECT} WHERE d.id = ?").bind(deal_id).first()
    except Exception as e:
        return failed(request, "load_deal", e)
    if not found:
        return error(request, 404)
    current = with_services(found)

    changed = {column: value for column, value in values.items() if value != current[column]}
    if services is not None and services == current["service_ids"]:
        services = None
    if not changed and services is None:
        return JSONResponse(current)
    if takes_over(request, changed, current["owner_id"]):
        return error(request, 403)
    try:
        column = await unknown_code(database, changed, DEAL_CODES)
        outside = await contact_outside(database, changed, current["company_id"])
    except Exception as e:
        return failed(request, "check_deal", e)
    if column or outside:
        return error(request, 400)

    statements: list[Any] = []
    edits: Values = {column: value for column, value in changed.items() if column != "stage"}
    if services is not None:
        edits["service_ids"] = services
    try:
        if edits:
            # The record of the old values comes first, in the same transaction as the edit.
            statements += await audit(request, f"the deal {current['name']}", current["company_id"], current, edits, guard=("deal", deal_id))
        if "stage" in changed:
            # The stage has its own entry, so it has its own guard: the entry names the stage it replaced.
            statements.append(edit_guard(database, "deal", deal_id, current, {"stage": changed["stage"]}))
            moved = f"The stage of the deal {current['name']} has changed from {current['stage']} to {changed['stage']}."
            log_change(request, moved, current["company_id"])  # the Worker log first, then the timeline
            entry = {
                "id": str(uuid.uuid4()),
                "company_id": current["company_id"],
                "deal_id": deal_id,
                "kind": "STAGE_CHANGE",
                "body": moved,
                "created_by": request.state.identity["id"],
            }
            statements.append(insert(database, "activity", entry))
        if changed:
            statements.append(update(database, "deal", changed, deal_id))
        if services is not None:
            statements.append(database.prepare(f"UPDATE deal SET updated_at = {NOW} WHERE id = ?").bind(deal_id))
            statements.append(database.prepare("DELETE FROM deal_service WHERE deal_id = ?").bind(deal_id))
            statements += service_links(database, "deal", deal_id, services)
        await database.batch(statements)
        # Read back: the database sets closed_at when a deal closes and clears it when it reopens.
        row = await database.prepare(f"{DEAL_SELECT} WHERE d.id = ?").bind(deal_id).first()
    except Exception as e:
        return failed(request, "update_deal", e)
    return JSONResponse(with_services(row))


# WRITE, not DELETE: a MEMBER may delete a deal they own. may_delete decides.
@app.delete("/api/v1/deals/{deal_id}", status_code=204)
@action(WRITE)
@reread
async def delete_deal(request: Request, deal_id: str) -> Response:
    database = db(request)
    try:
        found = await database.prepare(f"{DEAL_SELECT} WHERE d.id = ?").bind(deal_id).first()
    except Exception as e:
        return failed(request, "load_deal", e)
    if not found:
        return error(request, 404)
    if not may_delete(request, found["owner_id"]):
        return error(request, 403)

    current = with_services(found)
    # Every column the deal holds: what is deleted is recorded, and is still so (specs/078-audit6-patterns/spec.md).
    was = {column: value for column, value in held(current, DEAL_FIELDS).items() if column != "company_id"}
    was.update(closed_at=current["closed_at"], service_ids=current["service_ids"])
    try:
        # The record of what is deleted comes first, in the same transaction as the delete.
        statements = [
            *await audit(request, f"the deal {current['name']}", current["company_id"], was, None, guard=("deal", deal_id)),
            database.prepare("DELETE FROM deal WHERE id = ?").bind(deal_id),
        ]
        await database.batch(statements)
    except Exception as e:
        return failed(request, "delete_deal", e)
    return Response(status_code=204)


# ---- Agreements ----------------------------------------------------------------------------------

AGREEMENT_SELECT = (
    "SELECT a.*, p.company_id, c.name AS company_name,"
    " (SELECT group_concat(service_id) FROM agreement_service s WHERE s.agreement_id = a.id) AS service_ids"
    " FROM agreement a JOIN property p ON p.id = a.property_id JOIN company c ON c.id = p.company_id"
)


ACTIVE_AGREEMENTS_OF = f"{AGREEMENT_SELECT} WHERE p.company_id = ? AND a.status = 'ACTIVE' ORDER BY a.end_date IS NULL, a.end_date, a.id"


# What an agreement may point to. Each must be a record of the agreement's own company: the property itself, or the
# property of a deal or an agreement.
AGREEMENT_LINKS = {"parent_agreement_id": "agreement", "deal_id": "deal", "property_id": "property"}
UNDER_COMPANY = {
    "agreement": "SELECT 1 AS found FROM agreement t JOIN property p ON p.id = t.property_id WHERE t.id = ? AND p.company_id = ?",
    "deal": "SELECT 1 AS found FROM deal t JOIN property p ON p.id = t.property_id WHERE t.id = ? AND p.company_id = ?",
    "property": "SELECT 1 AS found FROM property WHERE id = ? AND company_id = ?",
}


DOCUMENT_COLUMNS = "id, company_id, agreement_id, file_name, content_type, size_bytes, sha256, uploaded_by, uploaded_at"


# The open tasks that renewal alerts made for an agreement.
RENEWAL_TASKS = "FROM task WHERE agreement_id = ? AND status = 'OPEN' AND title LIKE 'Renewal:%'"


async def link_outside(database: Any, values: Values, company_id: str) -> str | None:
    """The first link (parent agreement, deal, property) whose record is not under the company, or None."""
    for column, table in AGREEMENT_LINKS.items():
        if values.get(column) is not None:
            if not await database.prepare(UNDER_COMPANY[table]).bind(values[column], company_id).first():
                return column
    return None


@app.get("/api/v1/agreements", response_model=Page[contract.AgreementOut])
@action(READ)
async def list_agreements(
    request: Request,
    company_id: str | None = None,
    type: str | None = None,
    status: str | None = None,
    engagement_model: str | None = None,
    renewing_within_days: int | None = Query(None, ge=0, le=3650),
    limit: int = Query(50, ge=1, le=200),
    cursor: Cursor = 0,
) -> JSONResponse:
    where = ["1 = 1"]
    params: list[Any] = []
    filters = {"p.company_id = ?": company_id, "a.type = ?": type, "a.status = ?": status, "a.engagement_model = ?": engagement_model}
    for condition, value in filters.items():
        if value is not None:
            where.append(condition)
            params.append(value)
    try:
        if renewing_within_days is not None:
            # Active agreements that end within the window, counted from today where the business is.
            sql = "SELECT value FROM setting WHERE key = 'digest.time_zone'"
            zone = await db(request).prepare(sql).first()
            where.append("a.status = 'ACTIVE' AND a.end_date IS NOT NULL AND a.end_date <= date(?, ?)")
            params += [local_date(zone["value"] if zone else None)[0], f"+{renewing_within_days} days"]
        sql = (
            f"{AGREEMENT_SELECT} WHERE {' AND '.join(where)}"
            " ORDER BY a.end_date IS NULL, a.end_date, a.created_at DESC, a.id"
        )
        result = await read_page(db(request), sql, [*params], limit, cursor)
    except Exception as e:
        return failed(request, "list_agreements", e)
    result["results"] = [with_services(row) for row in result["results"]]
    return page(result, limit, cursor)


@app.post("/api/v1/agreements", response_model=contract.AgreementOut, status_code=201)
@action(WRITE)
@takes(contract.AgreementCreateBody)
async def create_agreement(request: Request, body: dict[str, Any]) -> JSONResponse:
    try:
        values = clean(body, AGREEMENT_FIELDS)
        services = id_list(body, "service_ids") or []
        if not values.get("company_id") or not values.get("type"):
            raise BadBody("company_id and type are required")
        if problem := renewal_problem(values):
            raise BadBody(problem)
        if pipeline_mark(request.scope["env"], body):
            values["pipeline_test"] = 1
    except BadBody as e:
        return failed(request, "read_agreement", e)
    company_id = values.pop("company_id")  # an agreement is a property's (decision 11), so the company names its property

    database = db(request)
    try:
        company = await database.prepare("SELECT id FROM company WHERE id = ?").bind(company_id).first()
        column = await unknown_code(database, values, AGREEMENT_CODES)
        column = column or await link_outside(database, values, company_id)
        # An agreement is for one property (specs/126-properties/spec.md, decision 11): the one named, else its deal's,
        # else the company's only one.
        if company and not values.get("property_id") and values.get("deal_id"):
            deal = await database.prepare("SELECT property_id FROM deal WHERE id = ?").bind(values["deal_id"]).first()
            values["property_id"] = deal["property_id"] if deal else None
        values["property_id"] = await properties.property_for(database, company_id, values.get("property_id")) if company else None
        target = await database.prepare("SELECT * FROM property WHERE id = ? AND company_id = ?").bind(values["property_id"], company_id).first() if values["property_id"] else None
    except BadBody as e:
        return failed(request, "read_agreement", e)
    except Exception as e:
        return failed(request, "check_agreement", e)
    if not company or column or not target:
        return error(request, 400)

    values["id"] = str(uuid.uuid4())
    values.setdefault("owner_id", request.state.identity["id"])  # the creator owns it unless the body says otherwise
    if values.get("status") != "TERMINATED":
        values.pop("terminated_at", None)  # only a terminated agreement holds a termination date
    elif not values.get("terminated_at"):
        values["terminated_at"] = utc_now()
    statements = [insert(database, "agreement", values), *service_links(database, "agreement", values["id"], services)]
    if values.get("status") == "ACTIVE":
        # Always added: the statements do nothing for a customer, and the stage that was read may be old. Only the
        # agreement's property moves (decision 4).
        statements += property_stage_move(
            request, company_id, target["id"], target["stage"], "CUSTOMER", "an agreement became active", sure=target["stage"] != "CUSTOMER"
        )
    try:
        await database.batch(statements)
        row = await database.prepare(f"{AGREEMENT_SELECT} WHERE a.id = ?").bind(values["id"]).first()
    except Exception as e:
        return failed(request, "insert_agreement", e)
    return JSONResponse(with_services(row), status_code=201)


@app.get("/api/v1/agreements/{agreement_id}", response_model=contract.AgreementDetail)
@action(READ)
async def get_agreement(request: Request, agreement_id: str) -> JSONResponse:
    database = db(request)
    try:
        row = await database.prepare(f"{AGREEMENT_SELECT} WHERE a.id = ?").bind(agreement_id).first()
        sql = f"{AGREEMENT_SELECT} WHERE a.parent_agreement_id = ? ORDER BY a.created_at DESC, a.id"
        children = await database.prepare(sql).bind(agreement_id).all()
        sql = f"SELECT {DOCUMENT_COLUMNS} FROM document WHERE agreement_id = ? ORDER BY uploaded_at DESC, id"
        documents = await database.prepare(sql).bind(agreement_id).all()
    except Exception as e:
        return failed(request, "load_agreement", e)
    if not row:
        return error(request, 404)
    return JSONResponse(
        {
            **with_services(row),
            "children": [with_services(child) for child in children["results"]],
            "documents": documents["results"],
        }
    )


@app.patch("/api/v1/agreements/{agreement_id}", response_model=contract.AgreementOut)
@action(WRITE)
@takes(contract.AgreementBody)
@reread
async def update_agreement(request: Request, agreement_id: str, body: dict[str, Any]) -> JSONResponse:
    try:
        values = clean(body, AGREEMENT_FIELDS)
        services = id_list(body, "service_ids")
    except BadBody as e:
        return failed(request, "read_agreement", e)
    values.pop("company_id", None)  # an agreement stays with its company

    database = db(request)
    try:
        found = await database.prepare(f"{AGREEMENT_SELECT} WHERE a.id = ?").bind(agreement_id).first()
    except Exception as e:
        return failed(request, "load_agreement", e)
    if not found:
        return error(request, 404)
    current = with_services(found)
    company_id = current["company_id"]

    changed = {column: value for column, value in values.items() if value != current[column]}
    if services is not None and services == current["service_ids"]:
        services = None
    if not changed and services is None:
        return JSONResponse(current)
    if takes_over(request, changed, current["owner_id"]):
        return error(request, 403)
    if "status" in changed or "terminated_at" in changed:
        # A terminated agreement always says when, and no other holds such a date. The rule is the same
        # on create (specs/078-audit6-patterns/spec.md, specs/115-audit7/spec.md).
        if changed.get("status", current["status"]) == "TERMINATED":
            if not changed.get("terminated_at"):
                changed["terminated_at"] = current["terminated_at"] or utc_now()
        else:
            changed["terminated_at"] = None
        if "terminated_at" in changed and changed["terminated_at"] == current["terminated_at"]:
            del changed["terminated_at"]
        if not changed and services is None:
            return JSONResponse(current)
    if problem := renewal_problem({**current, **changed}):
        return failed(request, "check_renewal_policy", BadBody(problem))
    try:
        column = await unknown_code(database, changed, AGREEMENT_CODES)
        column = column or await link_outside(database, changed, company_id)
        # The stage moves of an agreement are its property's (specs/126-properties/spec.md): the property after this edit.
        property_id = changed.get("property_id", current.get("property_id"))
        sql = (
            "SELECT id, stage, (SELECT COUNT(*) FROM agreement WHERE property_id = p.id AND status = 'ACTIVE' AND id != ?)"
            " AS other_active FROM property p WHERE p.id = ? AND p.company_id = ?"
        )
        target = await database.prepare(sql).bind(agreement_id, property_id, company_id).first() if property_id else None
    except Exception as e:
        return failed(request, "check_agreement", e)
    if column:
        return error(request, 400)

    edits: Values = dict(changed)
    if services is not None:
        edits["service_ids"] = services
    try:
        # The record of the old values comes first, in the same transaction as the edit.
        statements = await audit(request, agreement_label(current), company_id, current, edits, guard=("agreement", agreement_id))
        if set(RENEWAL_COLUMNS) & set(changed) or "terminated_at" in changed:  # the date was judged by the status
            # The renewal rule was checked on the whole agreement, so all it read must still be so.
            read = {column: current[column] for column in RENEWAL_COLUMNS}
            statements.insert(0, edit_guard(database, "agreement", agreement_id, current, read))
        if changed:
            # An end date set by hand starts the renewals from its own day: the kept day is emptied.
            forget: Values = {"renewal_day": None} if "end_date" in changed else {}
            statements.append(update(database, "agreement", {**changed, **forget}, agreement_id))
        if services is not None:
            statements.append(database.prepare(f"UPDATE agreement SET updated_at = {NOW} WHERE id = ?").bind(agreement_id))
            statements.append(database.prepare("DELETE FROM agreement_service WHERE agreement_id = ?").bind(agreement_id))
            statements += service_links(database, "agreement", agreement_id, services)
        if changed.get("status") == "ACTIVE" and target:
            # Always added: the statements do nothing for a customer, and the stage that was read may be old.
            statements += property_stage_move(
                request, company_id, target["id"], target["stage"], "CUSTOMER", "an agreement became active", sure=target["stage"] != "CUSTOMER"
            )
        if changed.get("status") == "COMPLETED":
            # The proposals job is due, in the same transaction: the scheduler queues it if this request stops here.
            sql = f"UPDATE agreement SET proposals_due_at = {NOW} WHERE id = ? AND status = 'COMPLETED' AND renewal_policy = 'ONE_TIME'"
            statements.append(database.prepare(sql).bind(agreement_id))
        ended = "status" in changed and current["status"] == "ACTIVE"
        if ended and target:
            # Always added: the statements decide, and the stage that was read may be old.
            sure = target["stage"] == "CUSTOMER" and not target["other_active"]
            statements += property_stage_move(request, company_id, target["id"], "CUSTOMER", "FORMER", "the last active agreement of the property ended", sure=sure)
        await database.batch(statements)
        row = await database.prepare(f"{AGREEMENT_SELECT} WHERE a.id = ?").bind(agreement_id).first()
    except Exception as e:
        return failed(request, "update_agreement", e)
    if changed.get("status") == "COMPLETED" and row["renewal_policy"] == "ONE_TIME":
        await queue_proposals(request.scope["env"], agreement_id)  # logs a failure itself; the edit stands
    return JSONResponse(with_services(row))


# Approving a renewal is its own action, not an edit of the end date: the end moves forward by the
# agreement's term, and the timeline says who approved it. See specs/024-renewal-policy/spec.md.
@app.post("/api/v1/agreements/{agreement_id}/renewal", response_model=contract.AgreementOut)
@action(WRITE)
@takes(contract.RenewalBody)
async def approve_renewal(request: Request, agreement_id: str, body: dict[str, Any]) -> JSONResponse:
    # The approval names the end date it is for, so that it is given once: a second click, or a second
    # person acting on the same alert, names a date that the agreement no longer has.
    try:
        seen = body.get("end_date")
        if not isinstance(seen, str) or not seen.strip():
            raise BadBody("end_date is required: the end date that the approval is for")
        seen = iso_date(seen.strip())
    except BadBody as e:
        return failed(request, "read_renewal", e)
    database = db(request)
    try:
        found = await database.prepare(f"{AGREEMENT_SELECT} WHERE a.id = ?").bind(agreement_id).first()
    except Exception as e:
        return failed(request, "load_agreement", e)
    if not found:
        return error(request, 404)
    renewable = found["status"] == "ACTIVE" and found["renewal_policy"] == "APPROVAL"
    if not (renewable and found["end_date"] and found["term_months"]):
        return error(request, 409)  # only an active agreement that renews on approval, with its end and its term
    if found["end_date"] != seen:
        return error(request, 409)  # the approval is for another end date: this term was already decided

    try:
        # The term ends on the agreement's own day of the month (specs/061-renewal-day/spec.md): the day
        # that is kept, or at the first approval the day of the end date, which is then kept.
        day = int(found.get("renewal_day") or str(found["end_date"])[8:10])
        end_date = add_months(str(found["end_date"]), int(found["term_months"]), day)
        change = f"The renewal of {agreement_label(found)} has been approved for {found['term_months']} months."
        change = f"{change} The end date has changed from {found['end_date']} to {end_date}."
        log_change(request, change, found["company_id"])
        entry = {
            "id": str(uuid.uuid4()),
            "company_id": found["company_id"],
            "kind": "SYSTEM",
            "body": change,
            "created_by": request.state.identity["id"],
        }
        # Both writes hold only while the agreement still ends on the date that was read, so that two
        # approvals at the same moment add one term and one entry.
        as_read = "end_date = ? AND status = 'ACTIVE' AND renewal_policy = 'APPROVAL' AND term_months = ?"
        still = f"EXISTS (SELECT 1 FROM agreement WHERE id = ? AND {as_read})"
        term = found["term_months"]
        marks = ", ".join("?" * len(entry))
        statements = [
            # Whether the sentence about the task is true is decided by the write, not by an earlier read.
            database.prepare(f"INSERT INTO activity ({', '.join(entry)}) SELECT {marks} WHERE {still}").bind(*entry.values(), agreement_id, seen, term),
            database.prepare(
                "UPDATE activity SET body = body || ' The renewal task was closed.'"
                f" WHERE id = ? AND EXISTS (SELECT 1 {RENEWAL_TASKS})"
            ).bind(entry["id"], agreement_id),
            database.prepare(
                f"UPDATE agreement SET end_date = ?, renewal_day = COALESCE(renewal_day, ?), updated_at = {NOW}"
                f" WHERE id = ? AND {as_read} RETURNING id"
            ).bind(end_date, day, agreement_id, seen, term),
            # The task that the alert made is done: the renewal it asked for was decided. Closed only
            # when the statement above took effect, so a refused approval leaves the task open.
            database.prepare(
                f"UPDATE task SET status = 'DONE', completed_at = {NOW} WHERE id IN (SELECT id {RENEWAL_TASKS})"
                " AND EXISTS (SELECT 1 FROM agreement WHERE id = ? AND end_date = ? AND status = 'ACTIVE')"
            ).bind(agreement_id, agreement_id, end_date),
        ]
        results = await database.batch(statements)
        row = await database.prepare(f"{AGREEMENT_SELECT} WHERE a.id = ?").bind(agreement_id).first()
    except Exception as e:
        return failed(request, "approve_renewal", e)
    if not results[2]["results"]:
        # Another approval got there first, or the agreement is no longer active. The line above was
        # written before that could be known, so this one says that nothing was changed.
        log_change(request, f"The renewal of {agreement_label(found)} was not approved after all: another change came first.", found["company_id"])
        return error(request, 409)
    return JSONResponse(with_services(row))


# WRITE, not DELETE: a MEMBER may delete an agreement they own. may_delete decides.
@app.delete("/api/v1/agreements/{agreement_id}", status_code=204)
@action(WRITE)
@reread
async def delete_agreement(request: Request, agreement_id: str) -> Response:
    database = db(request)
    try:
        sql = (
            f"SELECT *, (SELECT COUNT(*) FROM agreement k WHERE k.parent_agreement_id = x.id) AS children"
            f" FROM ({AGREEMENT_SELECT}) x WHERE x.id = ?"
        )
        found = await database.prepare(sql).bind(agreement_id).first()
    except Exception as e:
        return failed(request, "load_agreement", e)
    if not found:
        return error(request, 404)
    if not may_delete(request, found["owner_id"]):
        return error(request, 403)
    if found["status"] != "DRAFT" or found["children"]:
        return error(request, 409)  # only a draft with no children can be deleted

    current = with_services(found)
    was = {**{column: value for column, value in held(current, AGREEMENT_FIELDS).items() if column != "company_id"}, "service_ids": current["service_ids"]}
    try:
        statements = [
            *await audit(request, agreement_label(current), current["company_id"], was, None, guard=("agreement", agreement_id)),
            database.prepare("DELETE FROM agreement WHERE id = ?").bind(agreement_id),
        ]
        await database.batch(statements)
    except Exception as e:
        return failed_delete(request, "delete_agreement", e)
    return Response(status_code=204)


# ---- Documents -----------------------------------------------------------------------------------

@app.get("/api/v1/companies/{company_id}/documents", response_model=Items[models.Document])
@action(READ)
async def list_documents(request: Request, company_id: str) -> JSONResponse:
    sql = f"SELECT {DOCUMENT_COLUMNS} FROM document WHERE company_id = ? ORDER BY uploaded_at DESC, id"
    try:
        company = await db(request).prepare("SELECT id FROM company WHERE id = ?").bind(company_id).first()
        result = await db(request).prepare(sql).bind(company_id).all()
    except Exception as e:
        return failed(request, "list_documents", e)
    if not company:
        return error(request, 404)
    return JSONResponse({"items": result["results"]})


@app.post(
    "/api/v1/companies/{company_id}/documents",
    response_model=models.Document,
    status_code=201,
    # The body is the file itself, read as a stream, so FastAPI cannot see it.
    openapi_extra={"requestBody": {"required": True, "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}},
)
@action(WRITE)
async def upload_document(
    request: Request, company_id: str, file_name: str | None = None, agreement_id: str | None = None
) -> JSONResponse:
    database = db(request)
    try:
        company = await database.prepare("SELECT id FROM company WHERE id = ?").bind(company_id).first()
        limit = await database.prepare("SELECT value FROM setting WHERE key = 'document.max_size_bytes'").first()
        max_size = whole_setting(limit and limit["value"], 26214400)
        attached = True
        if agreement_id is not None:
            attached = bool(await database.prepare(UNDER_COMPANY["agreement"]).bind(agreement_id, company_id).first())
    except Exception as e:
        return failed(request, "check_document", e)
    if not company:
        return error(request, 404)
    if not attached:
        return error(request, 400)  # the agreement is not one of this company's

    try:
        # The body is the file itself. It is read in pieces, so only one full copy is held here.
        data = bytearray()
        digest = hashlib.sha256()
        async for piece in request.stream():
            data += piece
            digest.update(piece)
            if len(data) > max_size:
                return error(request, 413)
    except Exception as e:
        return failed(request, "read_document", e)
    if not data:
        return error(request, 400)

    document = {
        "id": str(uuid.uuid4()),
        "company_id": company_id,
        "agreement_id": agreement_id,
        "file_name": file_name_of(file_name),
        "content_type": request.headers.get("content-type") or "application/octet-stream",
        "size_bytes": len(data),
        "sha256": digest.hexdigest(),
        "uploaded_by": request.state.identity["id"],
    }
    document["r2_key"] = f"{company_id}/{document['id']}"
    try:
        from pyodide.ffi import to_js

        js = access.js_module()
        # The bucket checks the checksum it is given and refuses a body that does not match it.
        options = {"httpMetadata": {"contentType": document["content_type"]}, "sha256": document["sha256"]}
        # The body is handed over as an ArrayBuffer. A byte array would be walked one byte at a time by the
        # Workers Python layer, which checks every value given to a binding: about 4 seconds per MiB.
        body = to_js(data).buffer
        await bucket(request).put(document["r2_key"], body, to_js(options, dict_converter=js.Object.fromEntries))
    except Exception as e:
        return failed(request, "store_document", e)

    try:
        row = await insert(database, "document", document).first()
    except Exception as e:
        log_error(request, "insert_document", e)
        try:
            # No row points to the object, so it is removed again.
            await bucket(request).delete(document["r2_key"])
        except Exception as cleanup:
            log_error(request, "remove_orphan_document", cleanup)
        return error(request, db_status(e))
    return JSONResponse({column: row[column] for column in DOCUMENT_COLUMNS.split(", ")}, status_code=201)


@app.get("/api/v1/documents/{document_id}", response_model=models.Document)
@action(READ)
async def get_document(request: Request, document_id: str) -> JSONResponse:
    sql = f"SELECT {DOCUMENT_COLUMNS} FROM document WHERE id = ?"
    try:
        row = await db(request).prepare(sql).bind(document_id).first()
    except Exception as e:
        return failed(request, "load_document", e)
    return JSONResponse(row) if row else error(request, 404)


@app.get(
    "/api/v1/documents/{document_id}/content",
    response_class=Response,
    responses={200: {"description": "The file", "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}},
)
@action(READ)
async def download_document(request: Request, document_id: str) -> Response:
    try:
        row = await db(request).prepare("SELECT * FROM document WHERE id = ?").bind(document_id).first()
    except Exception as e:
        return failed(request, "load_document", e)
    if not row:
        return error(request, 404)

    try:
        stored = await bucket(request).get(row["r2_key"])
    except Exception as e:
        return failed(request, "fetch_document", e)
    if not stored:
        log_error(request, "fetch_document", LookupError(f"no object at {row['r2_key']}"))
        return error(request, 404)

    async def pieces() -> AsyncIterator[bytes]:
        # Streamed: the file is passed on piece by piece and never held whole.
        async for piece in stored.body:
            yield piece.to_bytes()

    # The type is sent exactly as it was stored: set as a header, the framework adds no character set to it.
    headers = {
        "Content-Type": row["content_type"],
        "Content-Length": str(row["size_bytes"]),
        "Content-Disposition": download_header(row["file_name"]),
    }
    return StreamingResponse(pieces(), headers=headers)


# WRITE, not DELETE: a MEMBER may delete a document they uploaded. may_delete decides.
@app.delete("/api/v1/documents/{document_id}", status_code=204)
@action(WRITE)
@reread
async def delete_document(request: Request, document_id: str) -> Response:
    database = db(request)
    try:
        row = await database.prepare("SELECT * FROM document WHERE id = ?").bind(document_id).first()
    except Exception as e:
        return failed(request, "load_document", e)
    if not row:
        return error(request, 404)
    if not may_delete(request, row["uploaded_by"]):
        return error(request, 403)

    was = {column: row[column] for column in ("content_type", "size_bytes", "sha256", "agreement_id")}
    try:
        statements = [
            *await audit(request, f"the document {row['file_name']}", row["company_id"], was, None, guard=("document", document_id)),
            database.prepare("DELETE FROM document WHERE id = ?").bind(document_id),
        ]
        await database.batch(statements)
    except Exception as e:
        return failed(request, "delete_document", e)

    try:
        # The row is gone first, so a failure here leaves an object nobody can reach, never a row with no file.
        await bucket(request).delete(row["r2_key"])
    except Exception as e:
        log_error(request, "remove_document_object", e)
    return Response(status_code=204)


# ---- AI models -----------------------------------------------------------------------------------

@app.get("/api/v1/ai/models", response_model=Items[contract.ModelOut])
@action(READ)
async def list_models(
    request: Request, can_research: bool | None = None, can_score: bool | None = None, active: bool | None = None
) -> JSONResponse:
    where = ["1 = 1"]
    params: list[Any] = []
    for column, value in {"can_research": can_research, "can_score": can_score, "active": active}.items():
        if value is not None:
            where.append(f"{column} = ?")
            params.append(int(value))
    sql = f"SELECT * FROM ai_model WHERE {' AND '.join(where)} ORDER BY sort_order, label, id"
    try:
        result = await db(request).prepare(sql).bind(*params).all()
    except Exception as e:
        return failed(request, "list_models", e)
    # runnable says whether this version of the API can run the model.
    return JSONResponse({"items": [{**row, "runnable": ai.model_problem(row) is None} for row in result["results"]]})


# Over every run of a model: how many questions ended in each way (runs.RUN_COUNTS).
MODEL_COUNTS = "".join(
    f", (SELECT COUNT(*) FROM {table} n JOIN ai_run x ON x.id = n.ai_run_id WHERE x.ai_model_id = m.id AND x.kind = r.kind"
    f" AND n.{column} = '{code}') AS {name}"
    for name, table, column, code in RUN_COUNTS
)


@app.get("/api/v1/ai/models/stats", response_model=Items[contract.ModelStats])
@action(READ)
async def model_stats(request: Request) -> JSONResponse:
    # agreement_rate: of a model's answers, the share that equal the property's answer where a person set it. An
    # answer that was applied by itself is mostly the applied model's own, and would rate it as nearly always right.
    sql = (
        "SELECT m.id AS ai_model_id, m.label, m.provider, r.kind, COUNT(*) AS runs,"
        " SUM(r.status = 'FAILED') AS failures, AVG(r.user_rating) AS average_rating,"
        " AVG(r.duration_ms) AS average_duration_ms, AVG(r.input_tokens + r.output_tokens) AS average_tokens,"
        " (SELECT AVG(a.value = e.value) FROM ai_run_answer a JOIN ai_run x ON x.id = a.ai_run_id"
        " JOIN rubric_answer e ON e.property_id = x.property_id AND e.criterion_id = a.criterion_id"
        " WHERE x.ai_model_id = m.id AND x.kind = r.kind AND e.source = 'MANUAL') AS agreement_rate"
        f"{MODEL_COUNTS}"
        " FROM ai_run r JOIN ai_model m ON m.id = r.ai_model_id GROUP BY m.id, r.kind"
        " ORDER BY m.sort_order, m.label, r.kind"
    )
    try:
        result = await db(request).prepare(sql).all()
    except Exception as e:
        return failed(request, "model_stats", e)
    return JSONResponse({"items": result["results"]})


@app.post("/api/v1/ai/models", response_model=models.AiModel, status_code=201)
@action(MANAGE)
@takes(models.ModelBody)
async def create_model(request: Request, body: dict[str, Any]) -> JSONResponse:
    try:
        values = clean(body, MODEL_FIELDS)
        if not (values.get("provider") and values.get("model_id") and values.get("label")):
            raise BadBody("provider, model_id, and label are required")
        if problem := ai.model_problem(values) or price_problem(values):
            raise BadBody(problem)
    except BadBody as e:
        return failed(request, "read_model", e)
    values["id"] = str(uuid.uuid4())

    try:
        column = await unknown_code(db(request), values, MODEL_CODES)
    except Exception as e:
        return failed(request, "check_model", e)
    if column:
        return error(request, 400)

    try:
        row = await insert(db(request), "ai_model", values).first()
    except Exception as e:
        return failed(request, "insert_model", e)
    return JSONResponse(row, status_code=201)


@app.patch("/api/v1/ai/models/{model_id}", response_model=models.AiModel)
@action(MANAGE)
@takes(models.ModelBody)
@reread
async def update_model(request: Request, model_id: str, body: dict[str, Any]) -> JSONResponse:
    try:
        values = clean(body, MODEL_FIELDS)
        if problem := price_problem(values):
            raise BadBody(problem)
    except BadBody as e:
        return failed(request, "read_model", e)

    try:
        current = await db(request).prepare("SELECT * FROM ai_model WHERE id = ?").bind(model_id).first()
    except Exception as e:
        return failed(request, "load_model", e)
    if not current:
        return error(request, 404)
    changed = {column: value for column, value in values.items() if value != current[column]}
    if not changed:
        return JSONResponse(current)
    renamed = "provider" in changed or "model_id" in changed
    after = {**current, **changed}
    # A model that is switched on, or becomes another model or gains a capability, must be one this code can run.
    # A disabled one can still be edited.
    if renamed or any(changed.get(column) == 1 for column in ("active", "can_research", "web_search")):
        if ai.model_problem(after):
            return error(request, 400)
    if renamed:
        # The stored price was another model's. It is emptied unless this edit gives the new one.
        # Always, also when the price that was read was empty: another edit may have set one since, and the guard then holds it.
        for column in MODEL_PRICES:
            if column not in values:
                changed[column] = None

    try:
        database = db(request)
        await audit(request, f"the AI model {current['label']}", None, current, changed)  # no company: the Worker log only
        # The check above read the provider and the model id, so the write holds only while they are the same.
        held = edit_guard(database, "ai_model", model_id, current, {**changed, "provider": None, "model_id": None})
        results = await database.batch([held, update(database, "ai_model", changed, model_id, stamp=False)])
        row = results[1]["results"][0]
    except Exception as e:
        return failed(request, "update_model", e)
    return JSONResponse(row)


# ---- Machine methods -----------------------------------------------------------------------------

# specs/014-machine-methods/spec.md. Another Andexor service sends a lead, or facts about a company.
# create_lead and add_facts are written once, here, with no request. Each has two doors onto it: a
# method on the Worker entry point (src/worker.py) for a Worker that calls over a Service Binding,
# and an endpoint for a caller with a Cloudflare Access service token.

LEAD_FIELDS: dict[str, type] = dict.fromkeys(("source", "name", "website", "source_ref", "note"), str)


LEAD_CONTACT_FIELDS: dict[str, type] = {field: kind for field, kind in CONTACT_FIELDS.items() if field != "is_primary"}


async def fact_types(database: Any, source: str) -> tuple[dict[str, str], str]:
    """The value type of each well-known fact key, and the fact source for a lead source: the same
    code when facts may carry it, and API otherwise."""
    try:
        known = await database.prepare("SELECT key, value_type FROM enrichment_key").all()
        sql = "SELECT 1 AS found FROM srt WHERE domain = 'ENRICHMENT_SOURCE' AND code = ? AND active = 1"
        same = await database.prepare(sql).bind(source).first()
    except Exception as e:
        raise StepFailed("load_fact_keys", e) from e
    return {row["key"]: row["value_type"] for row in known["results"]}, source if same and source not in MACHINE_REFUSED else "API"


# The company whose property is the site: by its domain, or for a platform page by the page (specs/126-properties/spec.md).
# A site is one company's, archived or not, so a lead never makes a second company for it (decision 16). Binds: the domain, the website.
async def find_lead(database: Any, website: str | None, source: str, source_ref: str | None) -> tuple[Row | None, properties.Site | None]:
    """The company a lead belongs to, and what its website is: the company whose property is the site (property_id) or
    holds its registrable domain (properties.match), archived or not, or else the one this source sent before."""
    try:
        company: Row | None = None
        site: properties.Site | None = None
        if website:
            found = await properties.match(database, website)
            site = found.site
            company = {"id": found.company_id, "property_id": found.property_id} if found.company_id else None
        if not company and source_ref:
            sql = "SELECT id FROM company WHERE source = ? AND source_ref = ? ORDER BY archived_at IS NOT NULL, created_at LIMIT 1"
            company = await database.prepare(sql).bind(source, source_ref).first()
    except Exception as e:
        raise StepFailed("find_lead", e) from e
    return company or None, site


async def create_lead(env: Any, body: Row) -> Row:
    """Create a company from a lead, or add the lead's contact, note, and facts to the company it matches.
    A new company's property is then researched and scored by Carmen itself (specs/125-run-rules/spec.md).
    Raises BadBody for a lead that cannot be read, and StepFailed when the database fails."""
    database = env.DB
    lead = clean(body, LEAD_FIELDS)
    test = pipeline_mark(env, body)
    given: object = body.get("contact")
    if given is not None and not isinstance(given, dict):
        raise BadBody("contact must be an object")
    contact = clean(cast(Row, given or {}), LEAD_CONTACT_FIELDS)
    source: str | None = lead.get("source")
    if not source:
        raise BadBody("source is required")
    try:
        # Checked here, not only by the insert of a new company: a lead that matches one inserts none.
        unknown = await unknown_code(database, {"source": source}, {"source": "LEAD_SOURCE"})
    except Exception as e:
        raise StepFailed("check_lead_source", e) from e
    if unknown:
        raise BadBody("source is not a lead source")
    if contact and not (contact.get("name") or contact.get("email")):
        raise BadBody("a contact needs a name or an email")
    # A form may give only a person. Then the company is named after them until someone learns more.
    name: str | None = lead.get("name") or (None if lead.get("website") else contact.get("name") or contact.get("email"))
    if not (name or lead.get("website")):
        raise BadBody("a lead needs a name, a website, or a contact")
    types, fact_source = await fact_types(database, source)

    for attempt in (1, 2):
        company, site = await find_lead(database, lead.get("website"), source, lead.get("source_ref"))
        company_id: str = company["id"] if company else str(uuid.uuid4())
        statements: list[Any] = []
        known: list[Row] = []
        if company:
            try:
                found = await database.prepare("SELECT name, email, is_primary FROM contact WHERE company_id = ?").bind(company_id).all()
                known = found["results"]
            except Exception as e:
                raise StepFailed("load_contacts", e) from e
        else:
            values = {"id": company_id, "name": name}
            statements.append(insert(database, "company", {**values, "source": source, "source_ref": lead.get("source_ref"), "pipeline_test": 1 if test else None}))
            # Its primary property, NO_WEBSITE when the lead gave no website, and then the facts, which are its own.
            new_property = str(uuid.uuid4())
            statements += properties.primary_writes(database, company_id, site, None, properties.GIVEN_WITH_LEAD, property_id=new_property)
            if body.get("facts"):
                statements += fact_inserts(database, new_property, body["facts"], fact_source, types)

        # The same person is not added twice: matched on the email, or on the name when there is no email.
        who = "email" if contact.get("email") else "name"
        contact_id: str | None = None
        if contact and not any((row[who] or "").lower() == contact[who].lower() for row in known):
            contact_id = str(uuid.uuid4())
            primary = 0 if any(row["is_primary"] for row in known) else 1
            if company:
                # The contacts were read before this batch, so it fails if the person is on the company by now.
                sql = f"SELECT CASE WHEN EXISTS (SELECT 1 FROM contact WHERE company_id = ? AND lower({who}) = lower(?)) THEN abs(-9223372036854775808) ELSE 1 END"
                statements.append(database.prepare(sql).bind(company_id, contact[who]))
            statements.append(insert(database, "contact", {**contact, "id": contact_id, "company_id": company_id, "is_primary": primary}))
        if lead.get("note"):
            # What came with the lead is an event and stays as it was sent: an automatic entry is permanent.
            # It is no company_note, which is a person's own and can be edited.
            entry = {"id": str(uuid.uuid4()), "company_id": company_id, "contact_id": contact_id, "kind": "SYSTEM", "body": f"A message came with the lead: {lead['note']}"}
            statements.append(insert(database, "activity", entry))
        if company and body.get("facts"):
            # The facts are the property's that is the lead's site, else the company's primary property's.
            try:
                own = company.get("property_id") or (await property_of(database, company_id, None))[1]
            except Exception as e:
                raise StepFailed("load_property", e) from e
            statements += fact_inserts(database, own or "", body["facts"], fact_source, types)

        try:
            if statements:
                await database.batch(statements)  # all of it or none: one transaction
            if not company and not test:
                await auto_runs.after_write(env, company_id)  # never raises: the lead is stored
            return {"company_id": company_id, "created": not company}
        except Exception as e:
            if attempt == 1 and (db_status(e) == 409 or MOVED in str(e)):
                # Another call was first: it made the company with this domain or this source_ref, put
                # this person on it, or gave an existing company its primary contact. Read again, match it, and add to it.
                continue
            raise StepFailed("store_lead", e) from e
    raise StepFailed("store_lead", RuntimeError("the lead matched no company and could not be created"))


async def add_facts(env: Any, body: Row) -> Row:
    """Add facts to the company with an id, on its primary property, or to the property with a domain of an unarchived
    company (specs/126-properties/spec.md). Raises BadBody, LookupError for no such company, and StepFailed when the
    database fails."""
    database = env.DB
    wanted = clean(body, dict.fromkeys(("company_id", "domain", "source"), str))
    if not wanted.get("source"):
        raise BadBody("source is required")
    try:
        if wanted.get("company_id"):
            company = await database.prepare(PROPERTY_OF).bind(wanted["company_id"], None).first()
        elif domain := derive_domain(wanted.get("domain"), await platform_page_rules(database)):
            sql = "SELECT c.id, p.id AS property_id FROM property p JOIN company c ON c.id = p.company_id WHERE p.domain = ? AND c.archived_at IS NULL"
            company = await database.prepare(sql).bind(domain).first()
        else:
            raise BadBody("company_id or domain is required")
    except BadBody:
        raise
    except Exception as e:
        raise StepFailed("find_company", e) from e
    if not company:
        raise LookupError("no such company")
    types, _ = await fact_types(database, wanted["source"])
    source: str = "API" if wanted["source"] in MACHINE_REFUSED else wanted["source"]
    statements = fact_inserts(database, company["property_id"], body.get("facts"), source, types)
    try:
        await database.batch(statements)
    except Exception as e:
        raise StepFailed("store_facts", e) from e
    return {"added": len(statements)}


MachineMethod = Callable[[Any, Row], Awaitable[Row]]


async def machine_call(env: Any, method: MachineMethod, given: Any) -> Row:
    """The Service Binding door. It never raises: an error that crosses a Service Binding arrives with a
    whole traceback (measured 2026-11-24), so a refusal is an answer instead: ok false, an error code
    as on the endpoints, and a message that is safe to show."""

    def refused(code: str, message: str) -> Row:
        return {"ok": False, "error": code, "message": message}

    try:
        body: Any = given.to_py() if hasattr(given, "to_py") else given  # a JavaScript object, or already a dict
        if not isinstance(body, dict):
            return refused("BAD_REQUEST", "The argument must be an object")
        return {"ok": True, **(await method(env, cast(Row, body)))}
    except BadBody as e:
        return refused("BAD_REQUEST", str(e))
    except LookupError:
        return refused("NOT_FOUND", "No such company")
    except Exception as e:
        cause = e.cause if isinstance(e, StepFailed) else e
        step = e.step if isinstance(e, StepFailed) else "machine_call"
        logger.error(json.dumps({"event": "carmen_error", "step": step, "error": type(cause).__name__, "description": str(cause)}))
        if db_status(cause) == 400:
            return refused("BAD_REQUEST", "The database refused a value, such as a code it does not know")
        return refused("INTERNAL", "Carmen could not store it")


async def machine_answer(request: Request, method: MachineMethod, body: Row) -> JSONResponse:
    """The endpoint door."""
    try:
        result = await method(request.scope["env"], body)
    except BadBody as e:
        return failed(request, "read_machine_call", e)
    except LookupError:
        return error(request, 404)
    except StepFailed as e:
        return failed(request, e.step, e.cause)
    return JSONResponse(result, status_code=201 if result.get("created") else 200)


@app.post("/api/v1/machine/leads", response_model=contract.LeadResult, responses={201: {"model": contract.LeadResult, "description": "A new company was made"}})
@action(MACHINE)
@takes(contract.LeadBody)
async def machine_lead(request: Request, body: dict[str, Any]) -> JSONResponse:
    return await machine_answer(request, create_lead, body)


@app.post("/api/v1/machine/facts", response_model=contract.FactsAdded)
@action(MACHINE)
@takes(contract.MachineFactsBody)
async def machine_facts(request: Request, body: dict[str, Any]) -> JSONResponse:
    return await machine_answer(request, add_facts, body)


# ---- Settings ------------------------------------------------------------------------------------

# Tunable values that code reads on every use. A setting is created by a migration, never here.
# See specs/016-settings/spec.md.


@app.get("/api/v1/settings", response_model=Items[models.Setting])
@action(READ)
async def list_settings(request: Request) -> JSONResponse:
    try:
        result = await db(request).prepare("SELECT * FROM setting ORDER BY key").all()
    except Exception as e:
        return failed(request, "list_settings", e)
    return JSONResponse({"items": result["results"]})


# The settings that hold state, not a choice: a value written by hand would skip what the code does with the
# write (a rescore request puts the failure count back to 0 and is queued).
CODE_SETTINGS = (RESCORE, RESCORE_FAILURES)


@app.patch("/api/v1/settings", response_model=Items[models.Setting])
@action(MANAGE)
@takes(contract.SettingsBody)
async def update_settings(request: Request, body: dict[str, Any]) -> JSONResponse:
    database = db(request)
    try:
        stored = await database.prepare("SELECT key, value FROM setting").all()
        current: dict[str, str] = {row["key"]: row["value"] for row in stored["results"]}
    except Exception as e:
        return failed(request, "load_settings", e)
    try:
        changed: dict[str, str] = {}
        for key, value in body.items():
            if key not in current:
                raise BadBody(f"there is no setting {key}")
            if key in CODE_SETTINGS:
                raise BadBody(f"{key} is written by Carmen alone")
            if problem := setting_problem(key, value):
                raise BadBody(problem)
            if str(value).strip() != current[key]:
                changed[key] = str(value).strip()
        for key in ("ai.default_research_model", "ai.default_scoring_model"):
            if key in changed and not await database.prepare("SELECT 1 AS found FROM ai_model WHERE id = ?").bind(changed[key]).first():
                raise BadBody(f"{key} must be the id of an AI model")
    except Exception as e:
        return failed(request, "check_settings", e)

    if changed:
        rescore = any(key.startswith("score.") for key in changed)
        try:
            # A setting belongs to no company, so the Worker log is the record of the change. It is written first.
            for key, value in changed.items():
                await audit(request, f"the setting {key}", None, {"value": current[key]}, {"value": value})
            sql = f"UPDATE setting SET value = ?, updated_at = {NOW} WHERE key = ?"
            statements = [database.prepare(sql).bind(value, key) for key, value in changed.items()]
            if changed.get(RESCORE_AUTO) == "ON":
                # The switch is ON again: a rescoring that was stopped after it failed may be tried again.
                statements.append(database.prepare(f"UPDATE setting SET value = '0', updated_at = {NOW} WHERE key = ?").bind(RESCORE_FAILURES))
            await database.batch(statements + ([rescore_mark(database)] if rescore else []))
        except Exception as e:
            return failed(request, "update_settings", e)
        # A threshold moved, so stored recommendations may be out of date. Or the switch is ON again
        # with a rescoring waiting: this is the one rescoring for everything changed while it was OFF.
        if rescore or (changed.get(RESCORE_AUTO) == "ON" and current.get(RESCORE)):
            try:
                await rescore_after(request)
            except Exception as e:
                return failed(request, "rescore_after_settings", e)
    return await list_settings(request)


# Importing these modules adds their routes to the application.
JOB_MODULES = (csv_import, scheduler, uptime)
