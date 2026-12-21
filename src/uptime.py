# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""The uptime checker. See specs/026-uptime-checker/spec.md.
"""

import asyncio
import uuid
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

import contract
import pages
import screens
from core import ForProperty, app, audit, db, error, failed, property_of, reread
from records import whole_setting
from roles import READ, WRITE, action
from scoring import Row

# ---- Uptime checker ------------------------------------------------------------------------------

# specs/026-uptime-checker/spec.md, made each property's by specs/126-properties/spec.md (Part 2d). The scheduler checks
# the website of each property that is a lead or a prospect once a day until the property has uptime.window_days checks,
# and keeps the share of successful checks as the property's fact uptime_percent. A scoring run of the property answers
# "Is the site reliably up?" from that fact. A property is checked whether its ownership is confirmed or not: work never
# waits for it.

# The settings of the checker, each with the value that is used when the setting is missing.
UPTIME_SETTINGS = {
    "uptime.window_days": 14,  # checks a property gets, one a day
    "uptime.sites_per_run": 25,  # sites checked in one run of the scheduler; the rest wait for the next hour
    "uptime.hours_between_checks": 23,  # hours before a site is checked again
}


# The due properties are a queue, and the query cannot tell whether a website can be checked: only
# pages.site_url can ("localhost" or an IP address cannot). So one run reads UPTIME_SCAN
# times as many properties as it checks, drops the ones whose website cannot be checked, and checks
# the first sites_per_run of the rest. With 25 sites per run it reads 50.
# shortcut: a property whose website cannot be checked stays at the front of the queue, so when one run reads more than sites_per_run of them, fewer sites are checked per run; leave them out in the query then
UPTIME_SCAN = 2


UPTIME_COUNTS = (
    "SELECT p.id, p.company_id, p.website, p.domain, p.stage, c.archived_at, COUNT(u.id) AS checks, COALESCE(SUM(u.up), 0) AS ups,"
    " (SELECT x.id FROM uptime_check x WHERE x.property_id = p.id ORDER BY x.checked_at DESC, x.id DESC LIMIT 1) AS newest,"
    " (SELECT f.value FROM enrichment_fact f WHERE f.property_id = p.id AND f.key = 'uptime_percent'"
    " ORDER BY f.observed_at DESC, f.created_at DESC LIMIT 1) AS stored"
    " FROM property p JOIN company c ON c.id = p.company_id LEFT JOIN uptime_check u ON u.property_id = p.id"
)


# Due: a property that is a lead or a prospect, whose days are not full and whose last check is about a day old. A
# property that was never checked comes first, the newest first.
# The condition, on a property p of a company c, is also what makes uptime pending while the property's days are not full
# (specs/127-pending-data/spec.md).
MEASURED = (
    "p.stage IN ('LEAD', 'PROSPECT') AND c.archived_at IS NULL AND p.website IS NOT NULL"
    " AND p.domain IS NOT NULL"  # a platform page says nothing about the business, and is not ours to call
    # A site the SITE_CHECK rules block (a reserved name, an IP address) is not called. The pipeline's companies are, so
    # that the smoke test checks a name under .example, which never resolves and costs nothing.
    f" AND (c.pipeline_test = 1 OR NOT {screens.blocked('SITE_CHECK', {'DOMAIN': 'p.domain'})})"
)
UPTIME_DUE = (
    f"{UPTIME_COUNTS} WHERE {MEASURED}"
    " GROUP BY p.id HAVING COUNT(u.id) < ?"
    " AND (MAX(u.checked_at) IS NULL OR MAX(u.checked_at) < strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?))"
    " ORDER BY MAX(u.checked_at) IS NOT NULL, MAX(u.checked_at), p.created_at DESC LIMIT ?"
)


def uptime_setting(settings: dict[str, str], key: str) -> int:
    """A setting of the checker: the stored value first, and the fallback when it is missing or not a whole number of at least 1."""
    return whole_setting(settings.get(key), UPTIME_SETTINGS[key], 1)


# The fact uptime_percent of the property that was checked, computed from its checks that are stored when it is
# written, in the form "100" or "92.9". Stored only when the check of this batch was stored and the value differs from
# the latest fact of the property. Binds: the fact's id, the check's id, and the property's id.
UPTIME_FACT = (
    "INSERT INTO enrichment_fact (id, property_id, key, value, source, source_detail, notes)"
    " SELECT ?1, property_id, 'uptime_percent', value, 'UPTIME_CHECK',"
    " 'Carmen uptime checker', ups || ' of ' || checks || ' daily checks succeeded'"
    " FROM (SELECT property_id, SUM(up) AS ups, COUNT(*) AS checks, printf('%g', round(100.0 * SUM(up) / COUNT(*), 1)) AS value"
    " FROM uptime_check WHERE EXISTS (SELECT 1 FROM uptime_check WHERE id = ?2) AND property_id = ?3 GROUP BY property_id)"
    " WHERE value IS NOT (SELECT value FROM enrichment_fact WHERE property_id = ?3 AND key = 'uptime_percent'"
    " ORDER BY observed_at DESC, created_at DESC LIMIT 1)"
)


# A scheduled check holds in its own insert everything that made the property due: it is still there, still to be
# measured, with the website that was checked, under a company that is not archived, with days left, and not checked
# lately.
STILL_DUE = (
    "EXISTS (SELECT 1 FROM property p JOIN company c ON c.id = p.company_id WHERE p.id = ? AND p.website IS ?"
    " AND c.archived_at IS NULL AND p.stage IN ('LEAD', 'PROSPECT'))"
    " AND (SELECT COUNT(*) FROM uptime_check WHERE property_id = ?) < ?"
    " AND NOT EXISTS (SELECT 1 FROM uptime_check WHERE property_id = ? AND checked_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?))"
)


def uptime_writes(database: Any, site: Row, check: Row, due: tuple[int, str] | None = None) -> list[Any]:
    """The statements that store one check of a property, and the fact uptime_percent when the share of
    successful checks changed. due, for a scheduled check, is the window in days and the wait between
    checks (such as "-23 hours"); a check that is no longer due stores nothing."""
    check_id, property_id = str(uuid.uuid4()), site["id"]
    row = {"id": check_id, "property_id": property_id, **check}
    values = [value for value in row.values() if value is not None]
    columns = [column for column, value in row.items() if value is not None]
    condition, held_by = "1 = 1", ()
    if due:
        condition, held_by = STILL_DUE, (property_id, site["website"], property_id, due[0], property_id, due[1])
    sql = f"INSERT INTO uptime_check ({', '.join(columns)}) SELECT {', '.join('?' * len(columns))} WHERE {condition} RETURNING id"
    return [
        database.prepare(sql).bind(*values, *held_by),
        database.prepare(UPTIME_FACT).bind(str(uuid.uuid4()), check_id, property_id),
    ]


FETCHES_AT_ONCE = pages.FETCHES_AT_ONCE


async def uptime_checks(env: Any, settings: dict[str, str]) -> int:
    """The scheduler's step: check every site that is due, and store the checks in one batch.
    Returns how many sites were checked."""
    database = env.DB
    days, sites = uptime_setting(settings, "uptime.window_days"), uptime_setting(settings, "uptime.sites_per_run")
    wait = f"-{uptime_setting(settings, 'uptime.hours_between_checks')} hours"
    found = await database.prepare(UPTIME_DUE).bind(days, wait, sites * UPTIME_SCAN).all()
    due = [(site, url) for site in found["results"] if (url := pages.site_url(site["website"]))][:sites]
    if not due:
        return 0
    # A Worker sends only so many requests at once and queues the rest, whose time limit would already
    # be running: a healthy site would count as down behind dead ones (specs/078-audit6-patterns/spec.md).
    free = asyncio.Semaphore(FETCHES_AT_ONCE)

    async def measure(url: str) -> Row:
        async with free:
            return await pages.check_site(url)  # never raises

    checks = await asyncio.gather(*(measure(url) for _, url in due))
    statements: list[Any] = []
    for (site, _), check in zip(due, checks):
        statements += uptime_writes(database, site, check, (days, wait))
    results = await database.batch(statements)
    return sum(1 for insert_check in results[::2] if insert_check["results"])  # what was stored, not what was due


async def uptime_site(request: Request, company_id: str, property_id: str | None) -> tuple[bool, Row | None]:
    """(whether the company exists, the counts of the property the request is about or None)."""
    found, chosen = await property_of(db(request), company_id, property_id)
    if not chosen:
        return found, None
    site = await db(request).prepare(f"{UPTIME_COUNTS} WHERE p.id = ? GROUP BY p.id").bind(chosen).first()
    return found, site or None


def may_measure(site: Row) -> bool:
    return (
        site["stage"] in ("LEAD", "PROSPECT")
        and not site["archived_at"]
        and bool(site.get("domain"))  # not a platform page
        and pages.site_url(site["website"]) is not None
    )


def no_checks(days: int) -> Row:
    """The answer when the property named is not the company's: nothing is measured."""
    return {"percent": None, "checks": 0, "up": 0, "window_days": days, "measuring": False, "items": []}


@app.get("/api/v1/companies/{company_id}/uptime", response_model=contract.Uptime)
@action(READ)
async def read_uptime(request: Request, company_id: str, property_id: ForProperty = None) -> JSONResponse:
    database = db(request)
    try:
        found, site = await uptime_site(request, company_id, property_id)
        if not found:
            return error(request, 404)
        setting, checks = await database.batch(
            [
                database.prepare("SELECT value FROM setting WHERE key = 'uptime.window_days'"),
                database.prepare("SELECT * FROM uptime_check WHERE property_id = ? ORDER BY checked_at DESC, id").bind(site["id"] if site else None),
            ]
        )
    except Exception as e:
        return failed(request, "read_uptime", e)
    days = uptime_setting({"uptime.window_days": row["value"] for row in setting["results"]}, "uptime.window_days")
    if not site:
        return JSONResponse(no_checks(days))
    count, ups = int(site["checks"]), int(site["ups"])
    answer: Row = {
        "percent": pages.percent_up(ups, count) if count else None,
        "checks": count,
        "up": ups,
        "window_days": days,
        "measuring": may_measure(site) and count < days,  # the scheduler will check this site again
        "items": checks["results"],
    }
    return JSONResponse(answer)


# A new measurement of a property: its earlier checks are deleted, the first check is made now, and the scheduler
# makes the others, one a day. For a person who wants the answer measured again.
@app.post("/api/v1/companies/{company_id}/uptime", response_model=contract.Uptime)
@action(WRITE)
@reread
async def start_uptime(request: Request, company_id: str, property_id: ForProperty = None) -> JSONResponse:
    database = db(request)
    try:
        found, site = await uptime_site(request, company_id, property_id)
    except Exception as e:
        return failed(request, "load_property", e)
    if not found:
        return error(request, 404)
    if not site or not may_measure(site):
        return error(request, 409)  # no website, not a lead or a prospect, archived, or no public website
    check = await pages.check_site(str(pages.site_url(site["website"])))  # never raises
    try:
        # Written only while the property and its checks are as read: the newest check names which they are.
        same = (
            "SELECT CASE WHEN (SELECT COUNT(*) FROM uptime_check WHERE property_id = ?1) = ?2 AND (SELECT id FROM uptime_check"
            " WHERE property_id = ?1 ORDER BY checked_at DESC, id DESC LIMIT 1) IS ?3 THEN 1 ELSE abs(-9223372036854775808) END"
        )
        held = (
            "SELECT CASE WHEN EXISTS (SELECT 1 FROM property p JOIN company c ON c.id = p.company_id WHERE p.id = ?1 AND p.company_id = ?2"
            " AND p.website IS ?3 AND p.stage IS ?4 AND c.archived_at IS ?5) THEN 1 ELSE abs(-9223372036854775808) END"
        )
        statements: list[Any] = [
            database.prepare(held).bind(site["id"], company_id, site["website"], site["stage"], site["archived_at"]),
            database.prepare(same).bind(site["id"], site["checks"], site["newest"]),
        ]
        if site["checks"]:
            before: Row = {"checks": site["checks"], "uptime_percent": site["stored"]}
            statements += await audit(request, f"the uptime record of {site['website']}", company_id, before, None)
            statements.append(database.prepare("DELETE FROM uptime_check WHERE property_id = ?").bind(site["id"]))
        statements += uptime_writes(database, site, check)
        await database.batch(statements)
    except Exception as e:
        return failed(request, "start_uptime", e)
    return await read_uptime(request, company_id, site["id"])
