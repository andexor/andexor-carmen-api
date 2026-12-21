# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""Who holds a property (specs/126-properties/spec.md, decisions 19 to 26): a person confirms or unconfirms a property,
holds it for review with a note, moves it to another company, keeps a conflicting site with the company that holds
it, and reconsiders a host that was decided not to be related. "Ownership to review" lists what waits for a person.

The history of every decision is written by the triggers of property_ownership_history from the hand-off columns
(ownership_change_source, ownership_changed_by, ownership_change_reason), as the stage history is."""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import Query, Request
from fastapi.responses import JSONResponse

import contract
import models
import scores
import stages
from contract import Page, takes
from core import (
    CURRENT_FACT_FILTER,
    CURRENT_FACT_ORDER,
    NOW,
    Cursor,
    app,
    company_label,
    db,
    edit_guard,
    error,
    failed,
    failed_delete,
    insert,
    log_change,
    page,
    read_page,
    reread,
)
from properties import BLOCKERS, CONFIRMED, NO_SITE, NO_WEBSITE, PRIMARY_INSERT, PROPERTY, UNCONFIRMED
from records import BadBody
from roles import READ, WRITE, action
from scoring import Row

OWNERSHIP_CODES = (CONFIRMED, UNCONFIRMED)
OWNERSHIP_ENTRY = "OWNERSHIP_CHANGE"  # the ACTIVITY_KIND of a timeline entry about who holds a property
FAILS = "abs(-9223372036854775808)"  # what a guard statement computes when its condition no longer holds (core.MOVED)

# A property's rows (runs, facts, answers, uptime checks) name only the property, so they go with it on a move. A question
# about a report (qna) names its company, so it moves with its run.


def text_of(body: dict[str, Any], name: str, required: bool = False) -> str | None:
    """A reason or a note of a body: text of 1 to stages.MAX_REASON characters, trimmed. None when it is not given and
    not required. Raises BadBody otherwise."""
    given: object = body.get(name)
    if given is None and not required:
        return None
    if not isinstance(given, str) or not given.strip() or len(given.strip()) > stages.MAX_REASON:
        raise BadBody(f"{name} is text of 1 to {stages.MAX_REASON} characters")
    return given.strip()


def entry(request: Request, company_id: str, body: str) -> dict[str, Any]:
    log_change(request, body, company_id)
    return {"id": str(uuid.uuid4()), "company_id": company_id, "kind": OWNERSHIP_ENTRY, "body": body, "created_by": request.state.identity["id"]}


def capital(text: str) -> str:
    return f"{text[:1].upper()}{text[1:]}"


def host_of(row: Row) -> str:
    """The host of a property as property_not_related names it, as delete_property writes it."""
    return str(row["domain"] or row["website"] or "").lower()


# ---- Confirm, unconfirm, and hold ------------------------------------------------------------------


@app.post("/api/v1/properties/{property_id}/ownership", response_model=models.Property)
@action(WRITE)
@takes(contract.OwnershipBody)
@reread
async def set_ownership(request: Request, property_id: str, body: dict[str, Any]) -> JSONResponse:
    """Confirm or unconfirm a property (decisions 19 and 23), with an optional reason. Confirming ends a hold. The
    company is rescored: an UNCONFIRMED property's scores do not count in its combined scores (decision 22)."""
    try:
        ownership = body.get("ownership")
        if ownership not in OWNERSHIP_CODES:
            raise BadBody(f"ownership is one of {', '.join(OWNERSHIP_CODES)}")
        reason = text_of(body, "reason")
    except BadBody as e:
        return failed(request, "read_ownership", e)
    database = db(request)
    try:
        current = await database.prepare(PROPERTY).bind(property_id).first()
    except Exception as e:
        return failed(request, "load_property", e)
    if not current:
        return error(request, 404)
    if current["ownership"] == ownership:
        return JSONResponse(current)
    company_id: str = current["company_id"]
    label = stages.property_label(current)
    said = f"The ownership of {label} has changed from {current['ownership']} to {ownership}."
    held_at = None if ownership == CONFIRMED else current["ownership_held_at"]
    change = (
        f"UPDATE property SET ownership = ?2, ownership_held_at = ?3, ownership_change_source = '{stages.PERSON}',"
        f" ownership_changed_by = ?4, ownership_change_reason = ?5, updated_at = {NOW} WHERE id = ?1"
    )
    try:
        results = await database.batch(
            [
                edit_guard(database, "property", property_id, current, {"ownership": ownership, "company_id": company_id}),
                insert(database, "activity", entry(request, company_id, said)),
                database.prepare(change).bind(property_id, ownership, held_at, request.state.identity["id"], reason),
                database.prepare(PROPERTY).bind(property_id),
            ]
        )
        row = results[-1]["results"][0]
    except Exception as e:
        return failed(request, "set_ownership", e)
    await scores.rescore_company(request, company_id)  # never raises
    return JSONResponse(row)


@app.post("/api/v1/properties/{property_id}/hold", response_model=models.Property)
@action(WRITE)
@takes(contract.HoldBody)
@reread
async def hold_property(request: Request, property_id: str, body: dict[str, Any]) -> JSONResponse:
    """Hold an UNCONFIRMED property in Ownership to review with a note (decision 24). The note is the reason of the
    hold's row of history. A CONFIRMED property is not held: 409."""
    try:
        note = text_of(body, "note", required=True)
    except BadBody as e:
        return failed(request, "read_hold", e)
    database = db(request)
    try:
        current = await database.prepare(PROPERTY).bind(property_id).first()
    except Exception as e:
        return failed(request, "load_property", e)
    if not current:
        return error(request, 404)
    if current["ownership"] != UNCONFIRMED:
        return error(request, 409)
    said = f"{capital(stages.property_label(current))} is held for review of its ownership."
    # A new hold of a held property writes a new time, so that the trigger writes its row with the new note.
    hold = (
        f"UPDATE property SET ownership_held_at = strftime('%Y-%m-%dT%H:%M:%fZ','now'), ownership_change_source = '{stages.PERSON}',"
        f" ownership_changed_by = ?2, ownership_change_reason = ?3, updated_at = {NOW} WHERE id = ?1"
    )
    try:
        results = await database.batch(
            [
                edit_guard(database, "property", property_id, current, {"ownership": None, "company_id": None, "ownership_held_at": None}),
                insert(database, "activity", entry(request, current["company_id"], said)),
                database.prepare(hold).bind(property_id, request.state.identity["id"], note),
                database.prepare(PROPERTY).bind(property_id),
            ]
        )
    except Exception as e:
        return failed(request, "hold_property", e)
    return JSONResponse(results[-1]["results"][0])


# ---- Moving a property ----------------------------------------------------------------------------


# The old company's primary property, when the moved one was it: its oldest other property. Binds: the old company.
SUCCESSOR = (
    f"UPDATE property SET is_primary = 1, updated_at = {NOW} WHERE id = (SELECT id FROM property WHERE company_id = ?1 ORDER BY created_at, id LIMIT 1)"
    " AND NOT EXISTS (SELECT 1 FROM property WHERE company_id = ?1 AND is_primary = 1)"
)
# A company whose primary property has no website gives that place to the property that moves to it (decision 28):
# the property with no website stops being primary, and is deleted when it holds nothing. Binds: the new company.
GIVES_WAY = (
    f"UPDATE property SET is_primary = 0, updated_at = {NOW} WHERE company_id = ? AND is_primary = 1 AND kind = '{NO_WEBSITE}'"
)
# What a property with no website can hold; one that holds none of it is deleted when it gives way.
HOLDING = ("deal", "agreement", "enrichment_fact", "rubric_answer", "fact_cleared", "rubric_cleared")
HOLDS_NOTHING = " AND ".join(f"NOT EXISTS (SELECT 1 FROM {table} WHERE property_id = {{0}})" for table in HOLDING)
EMPTY_NO_WEBSITE = f"SELECT id FROM property p WHERE company_id = ? AND kind = '{NO_WEBSITE}' AND is_primary = 1 AND {HOLDS_NOTHING.format('p.id')}"
DROP_EMPTY = f"DELETE FROM property WHERE id = ?1 AND kind = '{NO_WEBSITE}' AND is_primary = 0 AND {HOLDS_NOTHING.format('?1')}"
# The move itself: the property is CONFIRMED for the new company (a person decided), its hold ends, and it is the new
# company's primary property when that company has none. Binds: the property, the new company, the caller, the reason.
MOVE = (
    "UPDATE property SET company_id = ?2, is_primary = NOT EXISTS (SELECT 1 FROM property WHERE company_id = ?2 AND is_primary = 1),"
    f" ownership = '{CONFIRMED}', ownership_held_at = NULL, ownership_change_source = '{stages.PERSON}', ownership_changed_by = ?3,"
    f" ownership_change_reason = ?4, updated_at = {NOW} WHERE id = ?1"
)


@app.post("/api/v1/properties/{property_id}/move", response_model=models.Property)
@action(WRITE)
@takes(contract.MoveBody)
@reread
async def move_property(request: Request, property_id: str, body: dict[str, Any]) -> JSONResponse:
    """Move a property to another company (decision 25). It takes all of its data: its runs, facts, answers, cleared
    facts and questions, uptime checks, questions about its reports, scores, and stage and ownership histories. It is
    CONFIRMED for the new company, the move is in its ownership history and in the timelines of both companies, and
    both companies are rescored. The old company keeps its host as not related, so research does not find it for that
    company again; a host the new company had as not related is taken off its list. Refused with 409 while a deal or an
    agreement names the property. A new company whose primary property has no website gets the moved property as its
    primary one, and the property with no website is deleted when it holds nothing (decision 28). Companies are never
    merged."""
    try:
        target = body.get("company_id")
        if not isinstance(target, str) or not target:
            raise BadBody("company_id is the id of a company")
        reason = text_of(body, "reason")
    except BadBody as e:
        return failed(request, "read_move", e)
    database = db(request)
    try:
        current = await database.prepare(f"SELECT *, {BLOCKERS} AS blocked FROM property WHERE id = ?1").bind(property_id).first()
        found = await database.prepare("SELECT id, name FROM company WHERE id IN (?1, ?2)").bind(target, current["company_id"] if current else None).all()
        empty = await database.prepare(EMPTY_NO_WEBSITE).bind(target).first()
    except Exception as e:
        return failed(request, "load_move", e)
    if not current:
        return error(request, 404)
    names: dict[str, Row] = {row["id"]: row for row in found["results"]}
    if target not in names:
        return failed(request, "read_move", BadBody("company_id names no company"))
    source: str = current["company_id"]
    if target == source:
        return failed(request, "read_move", BadBody("the property is already this company's"))
    if current["blocked"]:
        return error(request, 409)
    label = stages.property_label(current)
    gone = f"{capital(label)} was moved to {company_label(names[target])}."
    came = f"{capital(label)} was moved here from {company_label(names[source])}."
    host = host_of(current)
    by = request.state.identity["id"]
    not_related = "INSERT OR IGNORE INTO property_not_related (company_id, host, decided_by, note) VALUES (?1, ?2, ?3, ?4)"
    statements = [
        edit_guard(database, "property", property_id, current, {"company_id": None, "is_primary": None}),
        database.prepare(f"SELECT CASE WHEN {BLOCKERS} = 0 THEN 1 ELSE {FAILS} END").bind(property_id),
        insert(database, "activity", entry(request, source, gone)),
        insert(database, "activity", entry(request, target, came)),
        database.prepare(GIVES_WAY).bind(target),
        database.prepare(MOVE).bind(property_id, target, by, reason),
        *([database.prepare(DROP_EMPTY).bind(empty["id"])] if empty else []),
        database.prepare("UPDATE qna SET company_id = ?2 WHERE ai_run_id IN (SELECT id FROM ai_run WHERE property_id = ?1)").bind(property_id, target),
        # The old company's combined scores from this property go; its rescoring makes them from its other properties.
        database.prepare("DELETE FROM company_service WHERE property_id = ?").bind(property_id),
        database.prepare("DELETE FROM company_offering WHERE property_id = ?").bind(property_id),
        database.prepare(SUCCESSOR).bind(source),
        # A company always has a primary property (decision 28): one left with none gets one of kind NO_WEBSITE.
        database.prepare(PRIMARY_INSERT).bind(str(uuid.uuid4()), NO_SITE.website, NO_SITE.domain, NO_SITE.kind, by, source, "LEAD", None, f"Left with no site when {host} moved"),
        # A conflict of the new company about this property is decided by the move.
        database.prepare(f"UPDATE ownership_conflict SET resolved_by = ?3, resolved_at = {NOW}, note = COALESCE(?4, 'Moved to this company')"
                         " WHERE property_id = ?1 AND company_id = ?2 AND resolved_at IS NULL").bind(property_id, target, by, reason),
        database.prepare(not_related).bind(source, host, by, f"Moved to {names[target]['name']}"),
        database.prepare("DELETE FROM property_not_related WHERE company_id = ?1 AND host = ?2").bind(target, host),
        *(database.prepare("UPDATE company SET score_token = ? WHERE id = ?").bind(str(uuid.uuid4()), one) for one in (source, target)),
        database.prepare(PROPERTY).bind(property_id),
    ]
    if empty:
        try:
            await stages.log_history(request, target, "the property with no website", empty["id"])  # the rows go with it
        except Exception as e:
            return failed(request, "load_stage_history", e)
    try:
        results = await database.batch(statements)
        row = results[-1]["results"][0]
    except Exception as e:
        return failed(request, "move_property", e)
    for one in (source, target):
        await scores.rescore_company(request, one)  # never raises
    return JSONResponse(row)


# ---- The history of a property's ownership --------------------------------------------------------

HISTORY = (
    "SELECT h.*, c.name AS company_name, f.name AS from_company_name, u.display_name AS changed_by_name"
    " FROM property_ownership_history h LEFT JOIN company c ON c.id = h.company_id LEFT JOIN company f ON f.id = h.from_company_id"
    " LEFT JOIN app_user u ON u.id = h.changed_by WHERE h.property_id = ? ORDER BY h.changed_at DESC, h.rowid DESC"
)


@app.get("/api/v1/properties/{property_id}/ownership-history", response_model=Page[contract.OwnershipChange])
@action(READ)
async def ownership_history(request: Request, property_id: str, limit: int = Query(50, ge=1, le=200), cursor: Cursor = 0) -> JSONResponse:
    """Every decision about who holds the property, newest first: confirmations, holds, and moves (decision 23)."""
    try:
        exists = await db(request).prepare("SELECT id FROM property WHERE id = ?").bind(property_id).first()
        result = await read_page(db(request), HISTORY, [property_id], limit, cursor)
    except Exception as e:
        return failed(request, "list_ownership_history", e)
    return page(result, limit, cursor) if exists else error(request, 404)


# ---- Hosts that are not related -------------------------------------------------------------------

NOT_RELATED = "SELECT * FROM property_not_related WHERE company_id = ? ORDER BY decided_at DESC, host"


@app.get("/api/v1/companies/{company_id}/not-related", response_model=Page[models.PropertyNotRelated])
@action(READ)
async def list_not_related(request: Request, company_id: str, limit: int = Query(50, ge=1, le=200), cursor: Cursor = 0) -> JSONResponse:
    """The hosts that a person decided are not related to the company, newest first (decision 26). Automation never
    adds one of them to the company again."""
    try:
        company = await db(request).prepare("SELECT id FROM company WHERE id = ?").bind(company_id).first()
        result = await read_page(db(request), NOT_RELATED, [company_id], limit, cursor)
    except Exception as e:
        return failed(request, "list_not_related", e)
    return page(result, limit, cursor) if company else error(request, 404)


@app.post("/api/v1/companies/{company_id}/not-related/reconsider", response_model=models.PropertyNotRelated)
@action(WRITE)
@takes(contract.ReconsiderBody)
async def reconsider_not_related(request: Request, company_id: str, body: dict[str, Any]) -> JSONResponse:
    """Take a host off the company's list of hosts that are not related (decision 26), with a timeline entry. Research
    may then find it for the company again. Answers the row as it was; 404 when the list does not hold it."""
    host = body.get("host")
    if not isinstance(host, str) or not host.strip():
        return failed(request, "read_reconsider", BadBody("host is the host as the list names it"))
    host = host.strip().lower()
    database = db(request)
    said = f"The site {host} is no longer marked as not related to this company."
    made = entry(request, company_id, said)
    # The entry is written only while the row is there, in the batch that deletes it.
    add_entry = (
        "INSERT INTO activity (id, company_id, kind, body, created_by) SELECT ?1, ?2, ?3, ?4, ?5"
        " WHERE EXISTS (SELECT 1 FROM property_not_related WHERE company_id = ?2 AND host = ?6)"
    )
    try:
        results = await database.batch(
            [
                database.prepare(add_entry).bind(made["id"], company_id, OWNERSHIP_ENTRY, said, made["created_by"], host),
                database.prepare("DELETE FROM property_not_related WHERE company_id = ? AND host = ? RETURNING *").bind(company_id, host),
            ]
        )
    except Exception as e:
        return failed_delete(request, "reconsider_not_related", e)
    gone: list[Row] = results[-1]["results"]
    return JSONResponse(gone[0]) if gone else error(request, 404)


# ---- Conflicts and the review list ----------------------------------------------------------------


@app.post("/api/v1/ownership-conflicts/{conflict_id}/resolve", response_model=models.OwnershipConflict)
@action(WRITE)
@takes(contract.ConflictResolveBody)
async def resolve_conflict(request: Request, conflict_id: str, body: dict[str, Any]) -> JSONResponse:
    """Keep the property with the company that holds it, and close the conflict (decision 24), with an optional note
    and a timeline entry of the company research found the site for. To give the property to that company instead,
    move it; to delete it as a duplicate, delete it. A conflict that is already closed answers 409."""
    try:
        note = text_of(body, "note")
    except BadBody as e:
        return failed(request, "read_resolve", e)
    database = db(request)
    try:
        conflict = await database.prepare(
            "SELECT o.*, c.name AS holder_name FROM ownership_conflict o JOIN property p ON p.id = o.property_id JOIN company c ON c.id = p.company_id WHERE o.id = ?"
        ).bind(conflict_id).first()
    except Exception as e:
        return failed(request, "load_conflict", e)
    if not conflict:
        return error(request, 404)
    if conflict["resolved_at"]:
        return error(request, 409)
    said = f"The site {conflict['website']} stays with {company_label({'name': conflict['holder_name']})}: it is not this company's."
    made = entry(request, conflict["company_id"], said)
    add_entry = (
        "INSERT INTO activity (id, company_id, kind, body, created_by) SELECT ?1, ?2, ?3, ?4, ?5"
        " WHERE EXISTS (SELECT 1 FROM ownership_conflict WHERE id = ?6 AND resolved_at IS NULL)"
    )
    close = f"UPDATE ownership_conflict SET resolved_by = ?2, resolved_at = {NOW}, note = ?3 WHERE id = ?1 AND resolved_at IS NULL RETURNING *"
    try:
        results = await database.batch(
            [
                database.prepare(add_entry).bind(made["id"], conflict["company_id"], OWNERSHIP_ENTRY, said, made["created_by"], conflict_id),
                database.prepare(close).bind(conflict_id, request.state.identity["id"], note),
            ]
        )
    except Exception as e:
        return failed(request, "resolve_conflict", e)
    closed: list[Row] = results[-1]["results"]
    return JSONResponse(closed[0]) if closed else error(request, 409)


SITE_OWNER_KEYS = ("site_owner_name", "site_owner_email", "site_owner_phone", "site_owner_address")
_KEYS_SQL = ", ".join(f"'{key}'" for key in SITE_OWNER_KEYS)
# What waits for a person in Ownership to review (decision 24), newest first: every UNCONFIRMED property, and every
# open conflict. Who runs an unconfirmed site is read for the page alone (site_owner).
REVIEW = (
    "SELECT * FROM ("
    " SELECT 'UNCONFIRMED' AS item, NULL AS conflict_id, p.id AS property_id, p.company_id, c.name AS company_name, p.website,"
    " p.domain, p.kind, NULL AS holder_company_id, NULL AS holder_company_name, NULL AS ai_run_id, p.created_at AS found_at,"
    " p.ownership_held_at AS held_at, (SELECT reason FROM property_ownership_history WHERE property_id = p.id AND held = 1"
    " ORDER BY changed_at DESC, rowid DESC LIMIT 1) AS held_note"
    " FROM property p JOIN company c ON c.id = p.company_id WHERE p.ownership = 'UNCONFIRMED'"
    " UNION ALL"
    " SELECT 'CONFLICT', o.id, o.property_id, o.company_id, c.name, o.website, p.domain, p.kind, p.company_id, h.name, o.ai_run_id,"
    " o.found_at, NULL, NULL"
    " FROM ownership_conflict o JOIN company c ON c.id = o.company_id JOIN property p ON p.id = o.property_id"
    " JOIN company h ON h.id = p.company_id WHERE o.resolved_at IS NULL"
    ") ORDER BY found_at DESC, property_id, item"
)
SITE_OWNERS = (
    "SELECT property_id, key, value FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY property_id, key ORDER BY "
    "{order}) AS place FROM enrichment_fact WHERE property_id IN (SELECT value FROM json_each(?)) AND key IN ({keys}) AND {filter})"
    " WHERE place = 1"
)


async def with_site_owners(database: Any, items: list[Row]) -> list[Row]:
    """The items of a page, each with who runs its site as research found it (decision 21), read in one query."""
    ids = sorted({item["property_id"] for item in items if item["item"] == UNCONFIRMED})
    owners: dict[str, dict[str, str]] = {}
    if ids:
        sql = SITE_OWNERS.format(order=CURRENT_FACT_ORDER, keys=_KEYS_SQL, filter=CURRENT_FACT_FILTER)
        found = await database.prepare(sql).bind(json.dumps(ids)).all()
        for row in found["results"]:
            owners.setdefault(row["property_id"], {})[row["key"]] = row["value"]
    return [{**item, "site_owner": owners.get(item["property_id"], {}) if item["item"] == UNCONFIRMED else {}} for item in items]


@app.get("/api/v1/ownership-review", response_model=Page[contract.OwnershipReviewItem])
@action(READ)
async def ownership_review(request: Request, limit: int = Query(50, ge=1, le=200), cursor: Cursor = 0) -> JSONResponse:
    """Ownership to review (decision 24): the UNCONFIRMED properties and the open conflicts, newest first, with their
    total. A person confirms a property (POST /properties/{id}/ownership), assigns it to another company (POST
    /properties/{id}/move), deletes it as a duplicate (DELETE /properties/{id}), or holds it with a note (POST
    /properties/{id}/hold); a conflict is closed by a move, by a delete, or by keeping the property where it is (POST
    /ownership-conflicts/{id}/resolve). Research and scoring do not wait for any of it."""
    database = db(request)
    try:
        result = await read_page(database, REVIEW, [], limit, cursor)
        result["results"] = await with_site_owners(database, result["results"])
    except Exception as e:
        return failed(request, "ownership_review", e)
    return page(result, limit, cursor)
