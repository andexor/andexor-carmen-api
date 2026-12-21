# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""The stage of a property (specs/111-stage-history/spec.md, specs/126-properties/spec.md): the one place that changes
it, and the history of its changes. The database writes a row of property_stage_history for every change, in the
statement that makes it; set_stage tells it who or what made the change and why. Nobody changes or deletes a row, and
the rows go with their property. A company has no stage of its own: it shows the combined stage of its properties
(core.stage_of), which is never stored."""

import uuid
from typing import Annotated, Any

from fastapi import Query, Request
from fastapi.responses import JSONResponse

import contract
from contract import Page
from core import NOW, Cursor, Row, app, db, error, failed, log_change, page, read_page
from records import BadBody, iso_timestamp
from roles import READ, action

MAX_REASON = 2000  # the database holds the same limit
PERSON, AUTOMATIC = "PERSON", "AUTOMATIC"  # the codes of the SRT domain STAGE_CHANGE_SOURCE
# A property is a customer while one of its own agreements is active: another property's agreement does not count.
STILL_ACTIVE = "EXISTS (SELECT 1 FROM agreement WHERE property_id = property.id AND status = 'ACTIVE')"
LOGGED_ROWS = 200  # the most rows of a deleted property's history that go to the Worker log, the newest
ROWS_A_LINE = 50  # a line of the log has a size limit, and a row can hold a reason of 2000 characters


def set_stage(database: Any, property_id: str, new: str, source: str, by: str | None, reason: str | None, still: str = "") -> list[Any]:
    """The statement that changes the stage of a property. Nothing else writes property.stage: a unit test reads the
    source for any other writer, and core.update refuses it.

    The same statement hands the trigger what the history row says: the source (PERSON or AUTOMATIC),
    the person (none for AUTOMATIC, and for a caller with no user), and the reason. The trigger empties
    the three again. The statement changes nothing while the property already has the stage, so a
    hand-off never waits for a later change. still is a condition in SQL on the property's row, with no
    values to bind, for a change that holds only in some state.
    """
    sql = (
        f"UPDATE property SET stage = ?1, stage_change_source = ?2, stage_changed_by = ?3, stage_change_reason = ?4, updated_at = {NOW}"
        " WHERE id = ?5 AND stage IS NOT ?1" + (f" AND {still}" if still else "")
    )
    return [database.prepare(sql).bind(new, source, by if source == PERSON else None, reason, property_id)]


def reason_of(body: dict[str, Any]) -> str | None:
    """The reason a person gives for a change of stage, from the body of an edit. Raises BadBody for
    one that is no text, is too long, or comes with no stage."""
    given: object = body.get("stage_change_reason")
    if given is None:
        return None
    if not isinstance(given, str):
        raise BadBody("stage_change_reason is text")
    reason = given.strip()
    if len(reason) > MAX_REASON:
        raise BadBody(f"stage_change_reason is at most {MAX_REASON} characters")
    if reason and "stage" not in body:
        raise BadBody("stage_change_reason comes with the stage it explains")
    return reason or None


def property_label(property_: Row) -> str:
    """How a sentence names a property: its domain, else its website, else that it has none (NO_WEBSITE)."""
    return f"the property {property_.get('domain') or property_.get('website') or 'with no website'}"


# The words of a property in SQL, as property_label gives them.
LABEL_SQL = "'the property ' || COALESCE(domain, website, 'with no website')"


def property_stage_move(request: Request, company_id: str, property_id: str, old: str, new: str, why: str, sure: bool = True) -> list[Any]:
    """The statements for a stage change of one property that follows from a fact (a deal, an agreement): the Worker
    log first, then the company's timeline. No other property of the company moves (specs/126-properties/spec.md,
    decision 4).

    The change is decided where it is written (specs/057-audit2-remaining/spec.md): both statements
    apply only while the property still has the stage old, and a move to FORMER only while none of its
    agreements is active. They go after the agreement's own write in the same batch, so two people
    who end or start agreements at the same moment leave the right stage and one entry. sure is
    false when the read before the batch saw another active agreement: the move happens only if
    that one ended too, and the log line says so.
    """
    moved = f"The stage of a property of this company has changed from {old} to {new}, because {why}."
    unsure = "if no other agreement of the property is still active" if new == "FORMER" else "unless it is a customer already"
    log_change(request, moved if sure else f"{moved[:-1]}, {unsure}.", company_id, {"property_id": property_id})
    # A move to CUSTOMER holds for any stage but CUSTOMER, not only the one that was read: a first deal
    # in the same moment must not leave a property with an active agreement a prospect. The entry
    # therefore takes the old stage from the row itself. A move to PROSPECT holds for a lead alone.
    if new == "FORMER":
        still = f"stage = 'CUSTOMER' AND NOT {STILL_ACTIVE}"
    elif new == "PROSPECT":
        still = "stage = 'LEAD'"
    else:
        still = "stage != 'CUSTOMER'"
    entry = (
        "INSERT INTO activity (id, company_id, kind, body, created_by)"
        f" SELECT ?, company_id, 'STAGE_CHANGE', 'The stage of ' || {LABEL_SQL} || ' has changed from ' || stage || ?, ?"
        " FROM property WHERE id = ? AND "
    )
    database = db(request)
    return [
        database.prepare(entry + still).bind(str(uuid.uuid4()), f" to {new}, because {why}.", request.state.identity["id"], property_id),
        *set_stage(database, property_id, new, AUTOMATIC, None, f"{why[:1].upper()}{why[1:]}.", still),
    ]


async def log_history(request: Request, company_id: str, label: str, property_id: str | None = None) -> None:
    """Write the stage history of a company's properties, or of one property, to the Worker log before it is deleted:
    the rows go with it, and the log is then their only record (specs/018-change-log/spec.md)."""
    sql = (
        "SELECT h.* FROM property_stage_history h JOIN property p ON p.id = h.property_id"
        " WHERE p.company_id = ?1 AND (?2 IS NULL OR p.id = ?2) ORDER BY h.changed_at DESC, h.rowid DESC"
    )
    found = await read_page(db(request), sql, [company_id, property_id], LOGGED_ROWS, 0)
    rows: list[Row] = found["results"][:LOGGED_ROWS]
    kept = "all of them" if found["total"] <= LOGGED_ROWS else f"the newest {LOGGED_ROWS}"
    for start in range(0, len(rows), ROWS_A_LINE):
        part = rows[start : start + ROWS_A_LINE]
        change = f"The stage history of {label} goes with it: {found['total']} rows, {kept} in the log, {len(part)} from row {start + 1} in this line."
        log_change(request, change, company_id, {"stage_history": part})


# ---- The lists -----------------------------------------------------------------------------------

# A row with the names a person reads, as they are now: a name is never stored beside the row.
STAGE_CHANGES = (
    "SELECT h.*, p.company_id, p.website, p.domain, c.name AS company_name,"
    " (SELECT name FROM service WHERE id = h.lead_service_id) AS lead_service_name,"
    " (SELECT COALESCE(display_name, email) FROM app_user WHERE id = h.changed_by) AS changed_by_name"
    " FROM property_stage_history h JOIN property p ON p.id = h.property_id JOIN company c ON c.id = p.company_id"
)
# Newest first. Two changes of one second keep the order in which they were written.
NEWEST = " ORDER BY h.changed_at DESC, h.rowid DESC"

FromStage = Annotated[str | None, Query(max_length=40, description="Only the changes from this stage, a code of the SRT domain PROPERTY_STAGE.")]
ToStage = Annotated[str | None, Query(max_length=40, description="Only the changes to this stage, a code of the SRT domain PROPERTY_STAGE.")]
Source = Annotated[str | None, Query(max_length=40, description="Only the changes with this code of the SRT domain STAGE_CHANGE_SOURCE: PERSON or AUTOMATIC.")]
Since = Annotated[str | None, Query(max_length=40, description="Only the changes at or after this moment, in ISO 8601 form. A date alone is the start of that day in UTC.")]
Until = Annotated[str | None, Query(max_length=40, description="Only the changes before this moment, in ISO 8601 form. A date alone is the start of that day in UTC.")]
OfCompany = Annotated[str | None, Query(max_length=40, description="Only the changes of the properties of this company.")]
OfProperty = Annotated[str | None, Query(max_length=40, description="Only the changes of this property.")]
Limit = Annotated[int, Query(ge=1, le=200)]


def conditions(company_id: str | None, property_id: str | None, from_stage: str | None, to_stage: str | None, source: str | None, since: str | None, until: str | None) -> tuple[str, list[Any]]:
    """The WHERE clause of a list of stage changes, with its values. Raises BadBody for a moment that is not understood."""
    where: list[str] = []
    values: list[Any] = []
    for condition, value in (
        ("p.company_id = ?", company_id),
        ("h.property_id = ?", property_id),
        ("h.from_stage = ?", from_stage),
        ("h.to_stage = ?", to_stage),
        ("h.source = ?", source),
        ("h.changed_at >= ?", iso_timestamp(since) if since else None),
        ("h.changed_at < ?", iso_timestamp(until) if until else None),
    ):
        if value:
            where.append(condition)
            values.append(value)
    return (" WHERE " + " AND ".join(where) if where else ""), values


@app.get("/api/v1/stage-changes", response_model=Page[contract.StageChange])
@action(READ)
async def list_stage_changes(
    request: Request,
    company_id: OfCompany = None,
    property_id: OfProperty = None,
    from_stage: FromStage = None,
    to_stage: ToStage = None,
    source: Source = None,
    since: Since = None,
    until: Until = None,
    limit: Limit = 50,
    cursor: Cursor = 0,
) -> JSONResponse:
    """How the stages of the properties moved, newest first: to look for a pattern, for example every
    property that went from DISQUALIFIED to LEAD. Each row names its property and company, so their runs can be read."""
    try:
        where, values = conditions(company_id, property_id, from_stage, to_stage, source, since, until)
    except BadBody as e:
        return failed(request, "read_stage_changes", e)
    try:
        result = await read_page(db(request), STAGE_CHANGES + where + NEWEST, values, limit, cursor)
    except Exception as e:
        return failed(request, "list_stage_changes", e)
    return page(result, limit, cursor)


@app.get("/api/v1/companies/{company_id}/stage-changes", response_model=Page[contract.StageChange])
@action(READ)
async def company_stage_changes(
    request: Request,
    company_id: str,
    property_id: OfProperty = None,
    from_stage: FromStage = None,
    to_stage: ToStage = None,
    source: Source = None,
    since: Since = None,
    until: Until = None,
    limit: Limit = 50,
    cursor: Cursor = 0,
) -> JSONResponse:
    """How the stages of the properties of one company moved, newest first. The first row of a property is its
    creation, with no stage before."""
    try:
        where, values = conditions(company_id, property_id, from_stage, to_stage, source, since, until)
    except BadBody as e:
        return failed(request, "read_stage_changes", e)
    try:
        company = await db(request).prepare("SELECT id FROM company WHERE id = ?").bind(company_id).first()
        result = await read_page(db(request), STAGE_CHANGES + where + NEWEST, values, limit, cursor)
    except Exception as e:
        return failed(request, "list_company_stage_changes", e)
    if not company:
        return error(request, 404)
    return page(result, limit, cursor)
