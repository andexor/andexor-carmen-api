# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""The properties of a company (specs/126-properties/spec.md): its own domains and subdomains, its sites on platforms, and
its pages on platforms, each with its own stage, research, facts, and scores.

Every company has a primary property from the moment it is made (decision 28), written with the company: its website
when it is made with one (a person, a lead, an import), else a property of the kind NO_WEBSITE, which the website that
an edit or a new property gives it later fills. One function, match, tells which property a website is (FR-006), for every door that writes
one. Nothing here writes company columns."""

import json
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from fastapi import Query, Request
from fastapi.responses import JSONResponse, Response

import auto_runs
import contract
import logos
import models
import screening
import scores
import screens
import stages
from contract import Page, takes
from core import (
    COMPANY_ROW,
    NOW,
    Cursor,
    app,
    audit,
    company_label,
    db,
    db_status,
    edit_guard,
    error,
    failed,
    failed_delete,
    held,
    held_by,
    insert,
    log_change,
    page,
    read_page,
    reread,
    unknown_code,
    update,
)
from records import PROPERTY_CODES, PROPERTY_FIELDS, BadBody, clean, derive_domain
from roles import DELETE, READ, WRITE, action
from scoring import Row

# The kinds of a property: the codes of the SRT domain PROPERTY_KIND.
OWN_DOMAIN, OWN_SUBDOMAIN, PLATFORM_SITE, PLATFORM_PAGE, NO_WEBSITE = "OWN_DOMAIN", "OWN_SUBDOMAIN", "PLATFORM_SITE", "PLATFORM_PAGE", "NO_WEBSITE"
FIRST_STAGE = "LEAD"  # a new property's stage, unless a person names another

# ---- Matching a website to a property (FR-006) ------------------------------------------------------


@dataclass(frozen=True)
class Site:
    """What a website is, before any property is read: its kind, its domain (its host; none for a page of a shared
    site), and the registrable domain under which a property of the same company becomes an OWN_SUBDOMAIN (none for a
    PLATFORM_SITE and a PLATFORM_PAGE, which are matched by themselves alone)."""

    website: str | None
    kind: str
    domain: str | None
    registrable: str | None


@dataclass(frozen=True)
class Match:
    """The site, and the property that already is it (property_id) or the company that holds its registrable domain
    (company_id). Both are none for a site that no property holds."""

    site: Site
    property_id: str | None = None
    company_id: str | None = None


def site_of(website: str | None, rules: Iterable[screening.Rule], suffixes: Mapping[str, int]) -> Site:
    """The kind and the domain of a website, by the steps of FR-006. rules holds the PLATFORM_PAGE_HOST and PLATFORM_SITE_HOST
    screening rules, suffixes the rows of the Public Suffix List for the host (screens.suffixes). Pure."""
    rules = list(rules)
    domain = derive_domain(website, [rule for rule in rules if rule["purpose"] == "PLATFORM_PAGE_HOST"])
    if domain is None:
        return Site(website, PLATFORM_PAGE, None, None)
    found, private = screening.registrable(domain, suffixes)
    if (private and found == domain) or screening.blocked("PLATFORM_SITE_HOST", {"DOMAIN": domain}, rules):
        return Site(website, PLATFORM_SITE, domain, None)
    registrable = found or domain
    return Site(website, OWN_DOMAIN if domain == registrable else OWN_SUBDOMAIN, domain, registrable)


def under(domain: str | None, registrable: str) -> bool:
    """Whether a domain is the registrable domain or a name below it."""
    return domain is not None and (domain == registrable or domain.endswith("." + registrable))


def holder(site: Site, rows: Iterable[Row]) -> Match:
    """Which of the properties in rows the site is, or which company holds its registrable domain. Pure; rows need
    only hold the candidates (HOLDERS), primary properties and older ones first."""
    rows = list(rows)
    if site.kind == PLATFORM_PAGE:
        same = [row for row in rows if row["kind"] == PLATFORM_PAGE and row["website"] == site.website]
    else:
        same = [row for row in rows if row["domain"] == site.domain]
    if same:
        return Match(site, same[0]["id"], same[0]["company_id"])
    if site.registrable:
        near = [row for row in rows if row["kind"] != PLATFORM_SITE and under(row["domain"], site.registrable)]
        if near:
            return Match(site, None, near[0]["company_id"])
    return Match(site, None, None)


# The properties that could hold one of the sites: the same domain, a domain under one of the registrable domains, or the
# same platform page. Binds: the domains, the registrable domains, the pages, each one JSON list.
HOLDERS = (
    "SELECT id, company_id, website, domain, kind FROM property WHERE domain IN (SELECT value FROM json_each(?1))"
    " OR EXISTS (SELECT 1 FROM json_each(?2) r WHERE domain = r.value OR substr(domain, -length(r.value) - 1) = '.' || r.value)"
    " OR (kind = 'PLATFORM_PAGE' AND website IN (SELECT value FROM json_each(?3)))"
    " ORDER BY is_primary DESC, created_at, id"
)


async def matcher(database: Any, websites: Iterable[str | None]) -> Callable[[str | None], Match]:
    """match for many websites with three reads: the rules, the Public Suffix List rows of their hosts, and the
    properties that could hold them. For an import, and through match for one website. Raises when the database fails."""
    websites = [website for website in websites if website]
    rules = await screens.rules(database, "PLATFORM_PAGE_HOST", "PLATFORM_SITE_HOST")
    shared = [rule for rule in rules if rule["purpose"] == "PLATFORM_PAGE_HOST"]
    hosts = [host for host in (derive_domain(website, shared) for website in websites) if host]
    suffixes = await screens.suffixes(database, hosts)
    sites = {website: site_of(website, rules, suffixes) for website in websites}
    domains = sorted({site.domain for site in sites.values() if site.domain})
    registrables = sorted({site.registrable for site in sites.values() if site.registrable})
    pages = sorted({website for website, site in sites.items() if site.kind == PLATFORM_PAGE})
    rows: list[Row] = []
    if sites:
        found = await database.prepare(HOLDERS).bind(json.dumps(domains), json.dumps(registrables), json.dumps(pages)).all()
        rows = found["results"]

    def match_one(website: str | None) -> Match:
        site = sites.get(website) if website else None
        return holder(site, rows) if site else Match(Site(website, PLATFORM_PAGE, None, None))

    return match_one


async def match(database: Any, website: str | None) -> Match:
    """Which property a website is (specs/126-properties/spec.md, FR-006): the property that is the site, or the
    company whose property holds its registrable domain, or neither. Raises when the database fails."""
    return (await matcher(database, [website]))(website)


def other_company(found: Match, company_id: str | None) -> str | None:
    """The company that holds the site when it is not the one being written: the write is refused with 409 naming it,
    and that is the end of it, because two companies are never merged (decision 8)."""
    return found.company_id if found.company_id and found.company_id != company_id else None


# ---- The primary property ---------------------------------------------------------------------------

# A company always has its primary property (specs/126-properties/spec.md, decision 28): it is made with the company,
# of kind NO_WEBSITE while the company's website is not known, and the website fills it later. Nothing is made when the
# company already has its primary property. Binds: the property, the website, the domain, the kind, the caller (none
# for automation), the company, the stage, its reason, and the reason it is confirmed. A person's property starts its
# histories as theirs. A site that a person entered, an import brought, or a lead gave is CONFIRMED, whatever its kind
# (decision 19), and so is the property of a company with no website.
PRIMARY_INSERT = (
    "INSERT INTO property (id, company_id, website, domain, kind, stage, disqualified_reason, is_primary,"
    " stage_change_source, stage_changed_by, ownership, ownership_change_source, ownership_changed_by, ownership_change_reason, created_by)"
    " SELECT ?1, c.id, ?2, ?3, ?4, ?7, ?8, 1,"
    " CASE WHEN ?5 IS NOT NULL THEN 'PERSON' ELSE 'AUTOMATIC' END, ?5, 'CONFIRMED',"
    " CASE WHEN ?5 IS NOT NULL THEN 'PERSON' ELSE 'AUTOMATIC' END, ?5, ?9, ?5 FROM company c"
    " WHERE c.id = ?6 AND NOT EXISTS (SELECT 1 FROM property p WHERE p.company_id = c.id AND p.is_primary = 1)"
)
# A new website of a company is its primary property's, and a company whose website is cleared keeps its primary
# property as NO_WEBSITE. Binds: the company, the website, the domain, the kind.
PRIMARY_UPDATE = (
    f"UPDATE property SET website = ?2, domain = ?3, kind = ?4, updated_at = {NOW}"
    " WHERE company_id = ?1 AND is_primary = 1 AND (website IS NOT ?2 OR domain IS NOT ?3 OR kind IS NOT ?4)"
)
# The primary property of a company, in SQL. Binds: the company, as ?1.
PRIMARY = "(SELECT id FROM property WHERE company_id = ?1 AND is_primary = 1)"
# What a company with no website is: a property of kind NO_WEBSITE.
NO_SITE = Site(None, NO_WEBSITE, None, None)


CONFIRMED, UNCONFIRMED = "CONFIRMED", "UNCONFIRMED"  # the codes of the SRT domain PROPERTY_OWNERSHIP
GIVEN_WITH_LEAD = "Given with the lead"


def entered_by(identity: Mapping[str, Any]) -> str:
    """The reason a site a person entered is confirmed (decision 19): "Entered by" and their name. A service token has
    no name."""
    name = identity.get("display_name") or identity.get("email")
    return f"Entered by {name}" if name else "Entered through the API"


def imported_from(file_name: str | None) -> str:
    """The reason a site an import brought is confirmed (decision 19)."""
    return f"Imported from {file_name}" if file_name else "Imported from a CSV file"


def primary_writes(
    database: Any,
    company_id: str,
    site: Site | None,
    by: str | None,
    confirmed: str,
    stage: str | None = None,
    reason: str | None = None,
    property_id: str | None = None,
) -> list[Any]:
    """The statements that make the company's primary property, or give it a new website (NO_WEBSITE for none). Each goes
    in the batch of the company's own write, after it, and before anything that names the property. A site that another
    company's property holds fails the batch with a unique index, also when the read that matched it is old: companies
    are never merged (decision 8). stage and reason are the new property's (LEAD unless a person named another); a
    property that exists keeps its own. confirmed is the reason a new property is CONFIRMED (entered_by, imported_from,
    GIVEN_WITH_LEAD). property_id is the id of a new property, when the caller needs it."""
    site = site if site and (site.website or site.domain) else NO_SITE
    return [
        database.prepare(PRIMARY_UPDATE).bind(company_id, site.website, site.domain, site.kind),
        database.prepare(PRIMARY_INSERT).bind(property_id or str(uuid.uuid4()), site.website, site.domain, site.kind, by, company_id, stage or FIRST_STAGE, reason, confirmed),
    ]


# The property a deal or an agreement is for (decision 11): the one named, or the company's only property. Binds: the
# company. A company with several properties names one.
PROPERTIES_OF_COMPANY = "SELECT id FROM property WHERE company_id = ? ORDER BY is_primary DESC, created_at, id LIMIT 2"


async def property_for(database: Any, company_id: str, given: str | None) -> str | None:
    """The property a deal or an agreement of the company is for, None for no such company. Raises BadBody when the
    company has more than one property and none is named, and for a property of another company."""
    if given:
        named = await database.prepare("SELECT 1 AS found FROM property WHERE id = ? AND company_id = ?").bind(given, company_id).first()
        if not named:
            raise BadBody("property_id names no property of the company")
        return given
    found = await database.prepare(PROPERTIES_OF_COMPANY).bind(company_id).all()
    rows: list[Row] = found["results"]
    if len(rows) > 1:
        raise BadBody("property_id is required: the company has more than one property")
    return rows[0]["id"] if rows else None


# ---- The routes (FR-010, FR-013) --------------------------------------------------------------------

PROPERTY = "SELECT * FROM property WHERE id = ?"
OF_COMPANY = "SELECT * FROM property WHERE company_id = ? ORDER BY is_primary DESC, created_at DESC, id"
COMPANY_OF = f"SELECT {COMPANY_ROW} FROM company WHERE id = ?"
# A property is a customer, or was one, while it has an agreement: it is then not deleted. A deal holds it too, and so
# does being the company's only property: a company always has one (decision 28).
BLOCKERS = "(SELECT COUNT(*) FROM deal WHERE property_id = ?1) + (SELECT COUNT(*) FROM agreement WHERE property_id = ?1)"
# The same for a delete, read FROM property: the company's only property is not deleted either.
DELETE_BLOCKERS = f"{BLOCKERS} + NOT EXISTS (SELECT 1 FROM property o WHERE o.company_id = property.company_id AND o.id != ?1)"
# Fails a batch that would leave a company with no property. Binds: the company.
KEEPS_A_PROPERTY = "SELECT CASE WHEN NOT EXISTS (SELECT 1 FROM property WHERE company_id = ?) THEN abs(-9223372036854775808) END"


def primary_moves(database: Any, property_id: str, company_id: str, chosen: bool) -> list[Any]:
    """Make the property the company's primary one: when chosen, the old primary property gives way first, because the
    unique index of one primary property is checked at every row; otherwise only when the company has none."""
    give_way = f"UPDATE property SET is_primary = 0, updated_at = {NOW} WHERE company_id = ?2 AND is_primary = 1 AND id != ?1"
    take = f"UPDATE property SET is_primary = 1, updated_at = {NOW} WHERE id = ?1 AND NOT EXISTS (SELECT 1 FROM property WHERE company_id = ?2 AND is_primary = 1)"
    return [*([database.prepare(give_way).bind(property_id, company_id)] if chosen else []), database.prepare(take).bind(property_id, company_id)]


@app.get("/api/v1/companies/{company_id}/properties", response_model=Page[models.Property])
@action(READ)
async def list_properties(request: Request, company_id: str, limit: int = Query(50, ge=1, le=200), cursor: Cursor = 0) -> JSONResponse:
    """The properties of a company, its primary property first and then the newest."""
    try:
        company = await db(request).prepare("SELECT id FROM company WHERE id = ?").bind(company_id).first()
        result = await read_page(db(request), OF_COMPANY, [company_id], limit, cursor)
    except Exception as e:
        return failed(request, "list_properties", e)
    if not company:
        return error(request, 404)
    return page(result, limit, cursor)


@app.post("/api/v1/companies/{company_id}/properties", response_model=models.Property, status_code=201)
@action(WRITE)
@takes(contract.PropertyCreateBody)
async def create_property(request: Request, company_id: str, body: dict[str, Any]) -> JSONResponse:
    """Add a site to a company. A site that another company holds, or whose registrable domain another company holds,
    is refused with 409 naming that company. A company's first property is its primary property."""
    try:
        values = clean(body, PROPERTY_FIELDS)
        if not values.get("website"):
            raise BadBody("website is required")
        if not values.get("is_primary"):
            values.pop("is_primary", None)
        reason = stages.reason_of(body)
    except BadBody as e:
        return failed(request, "read_property", e)
    database = db(request)
    try:
        company = await database.prepare(COMPANY_OF).bind(company_id).first()
        waiting = await database.prepare(WAITING).bind(company_id).first()
        column = await unknown_code(database, values, PROPERTY_CODES)
        found = await match(database, values["website"])
    except Exception as e:
        return failed(request, "check_property", e)
    if not company:
        return error(request, 404)
    if column:
        return error(request, 400)
    if other := other_company(found, company_id):
        return held_by(request, other)
    if found.property_id:
        return held_by(request, company_id, found.property_id)
    if waiting:
        # The company's first site fills its primary property of kind NO_WEBSITE, which keeps all it holds (decision 28).
        return await fill_waiting(request, waiting, values, found.site, reason)
    site = found.site
    new_id = str(uuid.uuid4())
    row = {
        "id": new_id,
        "company_id": company_id,
        "website": site.website,
        "domain": site.domain,
        "kind": site.kind,
        "stage": values.get("stage") or FIRST_STAGE,
        "disqualified_reason": values.get("disqualified_reason"),
        "stage_change_source": stages.PERSON,
        "stage_changed_by": request.state.identity["id"],
        "stage_change_reason": reason,
        "ownership": CONFIRMED,
        "ownership_change_source": stages.PERSON,
        "ownership_changed_by": request.state.identity["id"],
        "ownership_change_reason": entered_by(request.state.identity),
        "created_by": request.state.identity["id"],
    }
    added = f"{stages.property_label(row)[:1].upper()}{stages.property_label(row)[1:]} was added to {company_label(company)}."
    log_change(request, added, company_id)
    entry = {"id": str(uuid.uuid4()), "company_id": company_id, "kind": "SYSTEM", "body": added, "created_by": request.state.identity["id"]}
    # The first property of a company is its primary one; a person may name a new one as primary, and the old one then
    # gives way in the same batch.
    primary = primary_moves(database, new_id, company_id, bool(values.get("is_primary")))
    try:
        results = await database.batch(
            [
                insert(database, "activity", entry),
                insert(database, "property", row),
                *primary,
                database.prepare(PROPERTY).bind(new_id),
            ]
        )
        made = results[-1]["results"][0]
    except Exception as e:
        if db_status(e) == 409:
            again = await match(database, values["website"])
            return held_by(request, again.company_id or company_id, again.property_id)
        return failed(request, "insert_property", e)
    await auto_runs.after_write(request.scope["env"], company_id)  # a property with no score is started; never raises
    return JSONResponse(made, status_code=201)


# The primary property of a company that waits for its website. Binds: the company.
WAITING = "SELECT * FROM property WHERE company_id = ? AND is_primary = 1 AND kind = 'NO_WEBSITE'"


async def fill_waiting(request: Request, current: Row, values: Row, site: Site, reason: str | None) -> JSONResponse:
    """Give the company's primary property of kind NO_WEBSITE its first website, and the stage and reason the body names:
    the answer of a create, 201 with the property."""
    database = db(request)
    company_id: str = current["company_id"]
    edits: Row = {"website": site.website, "domain": site.domain, "kind": site.kind}
    if "disqualified_reason" in values and values["disqualified_reason"] != current["disqualified_reason"]:
        edits["disqualified_reason"] = values["disqualified_reason"]
    statements = await audit(request, stages.property_label(current), company_id, current, edits, guard=("property", current["id"]))
    statements.append(update(database, "property", edits, current["id"]))
    if values.get("stage") and values["stage"] != current["stage"]:
        statements += stage_statements(request, current, values["stage"], reason)
    statements.append(database.prepare(PROPERTY).bind(current["id"]))
    try:
        results = await database.batch(statements)
        made = results[-1]["results"][0]
    except Exception as e:
        if db_status(e) == 409:
            again = await match(database, site.website)
            return held_by(request, again.company_id or company_id, again.property_id)
        return failed(request, "fill_property", e)
    await auto_runs.after_write(request.scope["env"], company_id)  # a property with no score is started; never raises
    return JSONResponse(made, status_code=201)


@app.get("/api/v1/properties/{property_id}", response_model=models.Property)
@action(READ)
async def get_property(request: Request, property_id: str) -> JSONResponse:
    try:
        row = await db(request).prepare(PROPERTY).bind(property_id).first()
    except Exception as e:
        return failed(request, "load_property", e)
    return JSONResponse(row) if row else error(request, 404)


@app.patch("/api/v1/properties/{property_id}", response_model=models.Property)
@action(WRITE)
@takes(contract.PropertyEdit)
@reread
async def update_property(request: Request, property_id: str, body: dict[str, Any]) -> JSONResponse:
    """Change a property's website, its stage (DISQUALIFIED with a reason disqualifies this property alone, FR-010), its
    reason, or make it the primary property. Only what changed is written."""
    try:
        values = clean(body, PROPERTY_FIELDS)
        reason = stages.reason_of(body)
    except BadBody as e:
        return failed(request, "read_property", e)
    database = db(request)
    try:
        current = await database.prepare(PROPERTY).bind(property_id).first()
        column = await unknown_code(database, values, PROPERTY_CODES)
    except Exception as e:
        return failed(request, "load_property", e)
    if not current:
        return error(request, 404)
    if column:
        return error(request, 400)
    if "is_primary" in values and not values["is_primary"] and current["is_primary"]:
        return failed(request, "read_property", BadBody("a company keeps a primary property: make another one primary instead"))
    changed = {column: value for column, value in values.items() if value != current[column] and not (column == "is_primary" and bool(value) == bool(current[column]))}
    if not changed:
        return JSONResponse(current)
    company_id: str = current["company_id"]
    if "website" in changed and not changed["website"]:
        # Only the primary property can lose its website: it then waits for one, as NO_WEBSITE (decision 28).
        if not current["is_primary"]:
            return failed(request, "read_property", BadBody("only the primary property can be without a website: delete this one instead"))
        changed.update({"website": None, "domain": None, "kind": NO_WEBSITE})
    elif "website" in changed:
        try:
            found = await match(database, changed["website"])
        except Exception as e:
            return failed(request, "match_property", e)
        if other := other_company(found, company_id):
            return held_by(request, other)
        if found.property_id and found.property_id != property_id:
            return held_by(request, company_id, found.property_id)
        changed.update({"domain": found.site.domain, "kind": found.site.kind})
    label = stages.property_label(current)
    edits = {column: value for column, value in changed.items() if column not in ("stage", "is_primary")}
    statements = await audit(request, label, company_id, current, edits, guard=("property", property_id)) if edits else []
    if edits:
        statements.append(update(database, "property", edits, property_id))
    if "is_primary" in changed:
        statements.append(edit_guard(database, "property", property_id, current, {"is_primary": None}))
        made = f"{label[:1].upper()}{label[1:]} is now the primary property of this company."
        log_change(request, made, company_id)
        statements += [
            insert(database, "activity", {"id": str(uuid.uuid4()), "company_id": company_id, "kind": "SYSTEM", "body": made, "created_by": request.state.identity["id"]}),
            *primary_moves(database, property_id, company_id, True),
        ]
    if "stage" in changed:
        statements += stage_statements(request, current, changed["stage"], reason)
    statements.append(database.prepare(PROPERTY).bind(property_id))
    try:
        results = await database.batch(statements)
        row = results[-1]["results"][0]
    except Exception as e:
        if db_status(e) == 409 and "website" in changed:
            again = await match(database, changed["website"])
            return held_by(request, again.company_id or company_id, again.property_id)
        return failed(request, "update_property", e)
    if changed.get("website"):
        await auto_runs.after_write(request.scope["env"], company_id)  # never raises: the edit is stored
    return JSONResponse(row)


def stage_statements(request: Request, current: Row, new: str, reason: str | None) -> list[Any]:
    """A person's change of one property's stage: a guard on the stage that was read, the timeline entry, and set_stage.
    No other property of the company moves (decision 4)."""
    database = db(request)
    label = stages.property_label(current)
    moved = f"The stage of {label} has changed from {current['stage']} to {new}."
    log_change(request, moved, current["company_id"])
    entry = {"id": str(uuid.uuid4()), "company_id": current["company_id"], "kind": "STAGE_CHANGE", "body": moved, "created_by": request.state.identity["id"]}
    return [
        edit_guard(database, "property", current["id"], current, {"stage": new}),
        insert(database, "activity", entry),
        *stages.set_stage(database, current["id"], new, stages.PERSON, request.state.identity["id"], reason),
    ]


@app.delete("/api/v1/properties/{property_id}", status_code=204)
@action(DELETE)
@reread
async def delete_property(request: Request, property_id: str) -> Response:
    """Delete a property and everything about it: its runs, facts, answers, scores, uptime checks, and stage history. The
    company's combined scores are then made again from its other properties.
    Refused with 409 while a deal or an agreement names it, and for the company's only property. Its host goes to property_not_related, so automation never
    adds it to the company again (decision 26). A company's primary property goes to its oldest other property."""
    database = db(request)
    try:
        row = await database.prepare(f"SELECT *, {DELETE_BLOCKERS} AS blocked FROM property WHERE id = ?1").bind(property_id).first()
    except Exception as e:
        return failed(request, "load_property", e)
    if not row:
        return error(request, 404)
    if row["blocked"]:
        return error(request, 409)
    company_id: str = row["company_id"]
    label = stages.property_label(row)
    try:
        await stages.log_history(request, company_id, label, property_id)  # the rows go with the property
    except Exception as e:
        return failed(request, "load_stage_history", e)
    fields = {**PROPERTY_FIELDS, "domain": str, "kind": str}
    host = row["domain"] or row["website"]
    removed = "INSERT OR IGNORE INTO property_not_related (company_id, host, decided_by) SELECT company_id, ?2, ?3 FROM property WHERE id = ?1 AND ?2 != ''"
    successor = (
        f"UPDATE property SET is_primary = 1, updated_at = {NOW} WHERE id = (SELECT id FROM property WHERE company_id = ?1 ORDER BY created_at, id LIMIT 1)"
        " AND NOT EXISTS (SELECT 1 FROM property WHERE company_id = ?1 AND is_primary = 1)"
    )
    try:
        guard = await audit(request, label, company_id, {"id": property_id, **held(row, fields)}, None, guard=("property", property_id))
        results = await database.batch(
            [
                *guard,
                database.prepare(removed).bind(property_id, (host or "").lower(), request.state.identity["id"]),
                database.prepare("DELETE FROM property WHERE id = ? RETURNING logo_key").bind(property_id),
                database.prepare(successor).bind(company_id),
                database.prepare(KEEPS_A_PROPERTY).bind(company_id),
            ]
        )
        gone: list[Row] = results[-3]["results"]
    except Exception as e:
        return failed_delete(request, "delete_property", e)
    await logos.remove(request.scope["env"], [one["logo_key"] for one in gone])  # the row first, then the object; never raises
    # The company's combined scores lose what was this property's (decision 6). Never raises.
    await scores.rescore_company(request, company_id)
    return Response(status_code=204)


@app.post("/api/v1/companies/{company_id}/disqualify", response_model=Page[models.Property])
@action(WRITE)
@takes(contract.DisqualifyBody)
@reread
async def disqualify_company(request: Request, company_id: str, body: dict[str, Any]) -> JSONResponse:
    """Disqualify a whole business at once (FR-010, decision 12): every property of the company becomes DISQUALIFIED,
    with the same reason, in one batch. A property that is already disqualified keeps its own reason."""
    given: object = body.get("reason")
    if not isinstance(given, str) or not given.strip() or len(given.strip()) > stages.MAX_REASON:
        return failed(request, "read_disqualify", BadBody(f"reason is text of 1 to {stages.MAX_REASON} characters"))
    reason = given.strip()
    database = db(request)
    try:
        company = await database.prepare(COMPANY_OF).bind(company_id).first()
        found = await database.prepare(OF_COMPANY).bind(company_id).all()
    except Exception as e:
        return failed(request, "load_properties", e)
    if not company:
        return error(request, 404)
    statements: list[Any] = []
    for current in found["results"]:
        if current["stage"] == "DISQUALIFIED":
            continue
        statements += [
            *stage_statements(request, current, "DISQUALIFIED", reason),
            database.prepare(f"UPDATE property SET disqualified_reason = ?, updated_at = {NOW} WHERE id = ? AND stage = 'DISQUALIFIED'").bind(reason, current["id"]),
        ]
    statements.append(database.prepare(OF_COMPANY).bind(company_id))
    try:
        results = await database.batch(statements)
    except Exception as e:
        return failed(request, "disqualify_company", e)
    rows: list[Row] = results[-1]["results"]
    return JSONResponse({"items": rows, "next_cursor": None, "total": len(rows)})  # every property of the company, on one page
