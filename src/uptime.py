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
from core import app, audit, db, edit_guard, error, failed, reread
from records import whole_setting
from roles import READ, WRITE, action
from scoring import Row

# ---- Uptime checker ------------------------------------------------------------------------------

# specs/026-uptime-checker/spec.md. The scheduler checks the website of each lead and prospect once
# a day until the company has uptime.window_days checks, and keeps the share of successful checks
# as the fact uptime_percent. A scoring run answers "Is the site reliably up?" from that fact.

# The settings of the checker, each with the value that is used when the setting is missing.
UPTIME_SETTINGS = {
    "uptime.window_days": 14,  # checks a company gets, one a day
    "uptime.sites_per_run": 25,  # sites checked in one run of the scheduler; the rest wait for the next hour
    "uptime.hours_between_checks": 23,  # hours before a site is checked again
}


# The due companies are a queue, and the query cannot tell whether a website can be checked: only
# pages.site_url can ("localhost" or an address in numbers cannot). So one run reads UPTIME_SCAN
# times as many companies as it checks, drops the ones whose website cannot be checked, and checks
# the first sites_per_run of the rest. With 25 sites per run it reads 50.
# shortcut: a company whose website cannot be checked stays at the front of the queue, so when one run reads more than sites_per_run of them, fewer sites are checked per run; leave them out in the query then
UPTIME_SCAN = 2


# The stage is the primary property's, whose site the company's website is (specs/126-properties/spec.md); the checks
# become each property's in Part 2d.
PRIMARY_STAGE = "(SELECT stage FROM property WHERE company_id = c.id AND is_primary = 1)"
UPTIME_COUNTS = (
    f"SELECT c.id, c.website, c.domain, {PRIMARY_STAGE} AS stage, c.archived_at, COUNT(u.id) AS checks, COALESCE(SUM(u.up), 0) AS ups,"
    " (SELECT x.id FROM uptime_check x WHERE x.company_id = c.id ORDER BY x.checked_at DESC, x.id DESC LIMIT 1) AS newest,"
    " (SELECT f.value FROM enrichment_fact f WHERE f.company_id = c.id AND f.key = 'uptime_percent'"
    " ORDER BY f.observed_at DESC, f.created_at DESC LIMIT 1) AS stored"
    " FROM company c LEFT JOIN uptime_check u ON u.company_id = c.id"
)


# Due: a lead or a prospect whose days are not full and whose last check is about a day old. A
# company that was never checked comes first, the newest first.
UPTIME_DUE = (
    f"{UPTIME_COUNTS} WHERE {PRIMARY_STAGE} IN ('LEAD', 'PROSPECT') AND c.archived_at IS NULL AND c.website IS NOT NULL"
    " AND c.domain IS NOT NULL"  # a page on a shared site says nothing about the business, and is not ours to call
    # A site the SITE_CHECK rules block (a reserved name, an IP address) is not called. The pipeline's companies are, so
    # that the smoke test checks a name under .example, which never resolves and costs nothing.
    f" AND (c.pipeline_test = 1 OR NOT {screens.blocked('SITE_CHECK', {'DOMAIN': 'c.domain'})})"
    " GROUP BY c.id HAVING COUNT(u.id) < ?"
    " AND (MAX(u.checked_at) IS NULL OR MAX(u.checked_at) < strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?))"
    " ORDER BY MAX(u.checked_at) IS NOT NULL, MAX(u.checked_at), c.created_at DESC LIMIT ?"
)


def uptime_setting(settings: dict[str, str], key: str) -> int:
    """A setting of the checker: the stored value first, and the fallback when it is missing or not a whole number of at least 1."""
    return whole_setting(settings.get(key), UPTIME_SETTINGS[key], 1)


# The fact uptime_percent, computed from the checks that are stored when it is written, in the form
# "100" or "92.9". Stored only when the check of this batch was stored and the value differs from the
# latest fact of the company's primary property. Binds: the fact's id, the check's id, and the company's id twice.
# The fact is the primary property's, whose site was checked (specs/126-properties/spec.md); Part 2d makes the checks
# each property's.
UPTIME_FACT = (
    "INSERT INTO enrichment_fact (id, company_id, property_id, key, value, source, source_detail, notes)"
    " SELECT ?1, company_id, (SELECT id FROM property WHERE company_id = ?3 AND is_primary = 1), 'uptime_percent', value, 'UPTIME_CHECK',"
    " 'Carmen uptime checker', ups || ' of ' || checks || ' daily checks succeeded'"
    " FROM (SELECT company_id, SUM(up) AS ups, COUNT(*) AS checks, printf('%g', round(100.0 * SUM(up) / COUNT(*), 1)) AS value"
    " FROM uptime_check WHERE EXISTS (SELECT 1 FROM uptime_check WHERE id = ?2) AND company_id = ?3 GROUP BY company_id)"
    " WHERE value IS NOT (SELECT value FROM enrichment_fact WHERE company_id = ?4 AND key = 'uptime_percent'"
    " AND property_id IS (SELECT id FROM property WHERE company_id = ?3 AND is_primary = 1)"
    " ORDER BY observed_at DESC, created_at DESC LIMIT 1)"
)


# A scheduled check holds in its own insert everything that made the company due: it is still there,
# still to be measured, with the website that was checked, with days left, and not checked lately.
STILL_DUE = (
    "EXISTS (SELECT 1 FROM company c WHERE id = ? AND website IS ? AND archived_at IS NULL"
    f" AND {PRIMARY_STAGE} IN ('LEAD', 'PROSPECT'))"
    " AND (SELECT COUNT(*) FROM uptime_check WHERE company_id = ?) < ?"
    " AND NOT EXISTS (SELECT 1 FROM uptime_check WHERE company_id = ? AND checked_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?))"
)


def uptime_writes(database: Any, company: Row, check: Row, due: tuple[int, str] | None = None) -> list[Any]:
    """The statements that store one check of a company, and the fact uptime_percent when the share of
    successful checks changed. due, for a scheduled check, is the window in days and the wait between
    checks (such as "-23 hours"); a check that is no longer due stores nothing."""
    check_id, company_id = str(uuid.uuid4()), company["id"]
    row = {"id": check_id, "company_id": company_id, **check}
    values = [value for value in row.values() if value is not None]
    columns = [column for column, value in row.items() if value is not None]
    condition, held_by = "1 = 1", ()
    if due:
        condition, held_by = STILL_DUE, (company_id, company["website"], company_id, due[0], company_id, due[1])
    sql = f"INSERT INTO uptime_check ({', '.join(columns)}) SELECT {', '.join('?' * len(columns))} WHERE {condition} RETURNING id"
    return [
        database.prepare(sql).bind(*values, *held_by),
        database.prepare(UPTIME_FACT).bind(str(uuid.uuid4()), check_id, company_id, company_id),
    ]


FETCHES_AT_ONCE = pages.FETCHES_AT_ONCE


async def uptime_checks(env: Any, settings: dict[str, str]) -> int:
    """The scheduler's step: check every site that is due, and store the checks in one batch.
    Returns how many sites were checked."""
    database = env.DB
    days, sites = uptime_setting(settings, "uptime.window_days"), uptime_setting(settings, "uptime.sites_per_run")
    wait = f"-{uptime_setting(settings, 'uptime.hours_between_checks')} hours"
    found = await database.prepare(UPTIME_DUE).bind(days, wait, sites * UPTIME_SCAN).all()
    due = [(company, url) for company in found["results"] if (url := pages.site_url(company["website"]))][:sites]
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
    for (company, _), check in zip(due, checks):
        statements += uptime_writes(database, company, check, (days, wait))
    results = await database.batch(statements)
    return sum(1 for insert_check in results[::2] if insert_check["results"])  # what was stored, not what was due


async def uptime_company(request: Request, company_id: str) -> Row | None:
    found = await db(request).prepare(f"{UPTIME_COUNTS} WHERE c.id = ? GROUP BY c.id").bind(company_id).first()
    return found or None


def may_measure(company: Row) -> bool:
    return (
        company["stage"] in ("LEAD", "PROSPECT")
        and not company["archived_at"]
        and bool(company.get("domain"))  # not a page on a shared site
        and pages.site_url(company["website"]) is not None
    )


@app.get("/api/v1/companies/{company_id}/uptime", response_model=contract.Uptime)
@action(READ)
async def read_uptime(request: Request, company_id: str) -> JSONResponse:
    database = db(request)
    try:
        company = await uptime_company(request, company_id)
        if not company:
            return error(request, 404)
        setting, checks = await database.batch(
            [
                database.prepare("SELECT value FROM setting WHERE key = 'uptime.window_days'"),
                database.prepare("SELECT * FROM uptime_check WHERE company_id = ? ORDER BY checked_at DESC, id").bind(company_id),
            ]
        )
    except Exception as e:
        return failed(request, "read_uptime", e)
    days = uptime_setting({"uptime.window_days": row["value"] for row in setting["results"]}, "uptime.window_days")
    count, ups = int(company["checks"]), int(company["ups"])
    answer: Row = {
        "percent": pages.percent_up(ups, count) if count else None,
        "checks": count,
        "up": ups,
        "window_days": days,
        "measuring": may_measure(company) and count < days,  # the scheduler will check this site again
        "items": checks["results"],
    }
    return JSONResponse(answer)


# A new measurement: the earlier checks are deleted, the first check is made now, and the scheduler
# makes the others, one a day. For a person who wants the answer measured again.
@app.post("/api/v1/companies/{company_id}/uptime", response_model=contract.Uptime)
@action(WRITE)
@reread
async def start_uptime(request: Request, company_id: str) -> JSONResponse:
    database = db(request)
    try:
        company = await uptime_company(request, company_id)
    except Exception as e:
        return failed(request, "load_company", e)
    if not company:
        return error(request, 404)
    if not may_measure(company):
        return error(request, 409)  # not a lead or a prospect, archived, or no public website
    check = await pages.check_site(str(pages.site_url(company["website"])))  # never raises
    try:
        # Written only while the company and its checks are as read: the newest check names which they are.
        same = (
            "SELECT CASE WHEN (SELECT COUNT(*) FROM uptime_check WHERE company_id = ?1) = ?2 AND (SELECT id FROM uptime_check"
            " WHERE company_id = ?1 ORDER BY checked_at DESC, id DESC LIMIT 1) IS ?3 THEN 1 ELSE abs(-9223372036854775808) END"
        )
        read = {column: company[column] for column in ("website", "archived_at")}
        stage = f"SELECT CASE WHEN EXISTS (SELECT 1 FROM company c WHERE id = ?1 AND {PRIMARY_STAGE} IS ?2) THEN 1 ELSE abs(-9223372036854775808) END"
        statements: list[Any] = [
            edit_guard(database, "company", company_id, company, read),
            database.prepare(stage).bind(company_id, company["stage"]),
            database.prepare(same).bind(company_id, company["checks"], company["newest"]),
        ]
        if company["checks"]:
            before: Row = {"checks": company["checks"], "uptime_percent": company["stored"]}
            statements += await audit(request, "the uptime record", company_id, before, None)
            statements.append(database.prepare("DELETE FROM uptime_check WHERE company_id = ?").bind(company_id))
        statements += uptime_writes(database, company, check)
        await database.batch(statements)
    except Exception as e:
        return failed(request, "start_uptime", e)
    return await read_uptime(request, company_id)
