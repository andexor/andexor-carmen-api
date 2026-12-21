# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""Pending work of a company (specs/127-pending-data/spec.md): work that Carmen has started, or will start by itself,
whose data has not arrived yet, so that a person can tell what is still coming. Nothing stores it: each kind is the
condition of the job that does the work, read from the runs, the properties, and the agreements when it is asked for.
Its codes are the SRT domains PENDING_KIND, PENDING_REASON, PENDING_FIELD, and PENDING_STATE (the company list's filter)."""

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

import auto_runs
import budget
import contract
from core import app, db, error, failed
from logos import LOGO_IS_DUE
from roles import READ, action
from scoring import Row
from uptime import MEASURED, UPTIME_SETTINGS, uptime_setting

# The window of the uptime checker in SQL: the setting, which setting_problem holds to a whole number, or its fallback.
WINDOW = f"COALESCE((SELECT CAST(value AS INTEGER) FROM setting WHERE key = 'uptime.window_days'), {UPTIME_SETTINGS['uptime.window_days']})"

# Each kind: the FROM and WHERE of its rows, on the company {company}. A row is one pending item.
# A run whose result changes the company: one applied by itself, or one of a proposals job. A comparison changes nothing.
RUNS = (
    "FROM ai_run r JOIN property p ON p.id = r.property_id WHERE p.company_id = {company}"
    " AND r.status IN ('QUEUED', 'RUNNING', 'HELD') AND (r.auto_apply = 1 OR r.proposals_start IS NOT NULL)"
)
# A research run whose found sites were not checked yet (found_sites.DUE, without its wait).
FOUND_SITES = (
    "FROM ai_run r JOIN property p ON p.id = r.property_id WHERE p.company_id = {company}"
    " AND r.kind = 'RESEARCH' AND r.status = 'SUCCEEDED' AND r.auto_apply = 1 AND r.sites_checked_at IS NULL"
)
FIRST_SCORE = f"FROM property p JOIN company c ON c.id = p.company_id WHERE p.company_id = {{company}} AND {auto_runs.WAITING}"
LOGO = f"FROM property p JOIN company c ON c.id = p.company_id WHERE p.company_id = {{company}} AND {LOGO_IS_DUE}"
UPTIME = (
    f"FROM property p JOIN company c ON c.id = p.company_id WHERE p.company_id = {{company}} AND {MEASURED}"
    f" AND (SELECT COUNT(*) FROM uptime_check u WHERE u.property_id = p.id) < {WINDOW}"
)
# A proposals job that waits to be queued by the scheduler (scheduler.PROPOSALS_DUE, without its wait).
PROPOSALS = (
    "FROM agreement a JOIN property p ON p.id = a.property_id WHERE p.company_id = {company}"
    " AND a.proposals_due_at IS NOT NULL AND a.status = 'COMPLETED'"
)
KINDS = (RUNS, FOUND_SITES, FIRST_SCORE, LOGO, UPTIME, PROPOSALS)


def count_of(company: str) -> str:
    """How many items of pending work the company has, in SQL; company is the SQL of its id."""
    return "(" + " + ".join(f"(SELECT COUNT(*) {kind.format(company=company)})" for kind in KINDS) + ")"


# The list's column and filter (src/app.py, COMPANY_FILTERS): a code of the SRT domain PENDING_STATE.
PENDING_COUNT = count_of("company.id")
STATE = f"(CASE WHEN {PENDING_COUNT} > 0 THEN 'PENDING' ELSE 'NOT_PENDING' END)"

# The rows of one company. Binds: its id, as ?1.
COMMON = "p.id AS property_id, p.website, p.is_primary"
READS = (
    f"SELECT {COMMON}, r.id AS run_id, r.kind, r.status, r.created_at, r.proposals_start, {budget.counted('r')} AS counted,"
    " (SELECT i.status FROM ai_run i WHERE i.id = r.input_run_id) AS input_status " + RUNS.format(company="?1") + " ORDER BY r.created_at DESC, r.id",
    f"SELECT {COMMON}, r.id AS run_id, r.finished_at " + FOUND_SITES.format(company="?1") + " ORDER BY r.finished_at DESC, r.id",
    f"SELECT {COMMON} " + FIRST_SCORE.format(company="?1"),
    f"SELECT {COMMON} " + LOGO.format(company="?1"),
    f"SELECT {COMMON}, (SELECT COUNT(*) FROM uptime_check u WHERE u.property_id = p.id) AS checks,"
    f" (SELECT MAX(u.checked_at) FROM uptime_check u WHERE u.property_id = p.id) AS last_check, {WINDOW} AS window_days " + UPTIME.format(company="?1"),
    f"SELECT {COMMON}, a.id AS agreement_id, a.proposals_due_at " + PROPOSALS.format(company="?1") + " ORDER BY a.proposals_due_at DESC, a.id",
)
COMPANY = "SELECT id FROM company WHERE id = ?"
UPTIME_WAIT = "SELECT value FROM setting WHERE key = 'uptime.hours_between_checks'"
# The automatic research runs that began today, for the reason of a held run. Binds: the start of the day.
COUNTED_TODAY = f"SELECT COUNT(*) AS n FROM ai_run c WHERE {budget.counted('c')} AND c.started_at >= ?"

# What each kind fills: codes of the SRT domain PENDING_FIELD. Research also finds the company's sites.
FILLS = {
    "RESEARCH_RUN": ["FACTS", "PROPERTIES"],
    "SCORING_RUN": ["ANSWERS", "SCORES"],
    "FIRST_SCORE": ["FACTS", "PROPERTIES", "ANSWERS", "SCORES"],
    "FOUND_SITES": ["PROPERTIES"],
    "LOGO": ["LOGO"],
    "UPTIME": ["UPTIME"],
    "PROPOSALS": ["PROPOSALS"],
}
KIND_ORDER = list(FILLS)
STAMP = "%Y-%m-%dT%H:%M:%SZ"
PROPOSALS_WAIT = timedelta(minutes=60)  # scheduler.PROPOSALS_DUE queues a job this long after it became due


def parse(moment: str) -> datetime:
    """A stored time in UTC, ISO 8601 with or without milliseconds."""
    return datetime.fromisoformat(moment.replace("Z", "+00:00")).astimezone(UTC)


def next_run(after: datetime) -> datetime:
    """The first run of the hourly scheduler at or after a moment: it runs at the start of every hour."""
    hour = after.replace(minute=0, second=0, microsecond=0)
    return hour if hour == after else hour + timedelta(hours=1)


def stamp(moment: datetime) -> str:
    return moment.strftime(STAMP)


def item(row: Row, kind: str, reason: str, at: str | None = None, **more: Any) -> Row:
    """One pending item: its kind, the property it is about, why it waits, and the fields it fills."""
    return {
        "kind": kind,
        "property_id": row["property_id"],
        "website": row["website"],
        "reason": reason,
        "at": at,
        "fills": list(FILLS[kind]) + (["PROPOSALS"] if more.get("proposals") else []),
        "run_id": more.get("run_id"),
        "agreement_id": more.get("agreement_id"),
        "checks": more.get("checks"),
        "window_days": more.get("window_days"),
    }


def run_item(row: Row, cap_reached: bool, resume: str) -> Row:
    """A run that is not finished, and why: running, on the queue, waiting for its research, or held by the daily cap
    (an automatic research run on a day whose cap is reached) or else by the daily AI budget."""
    kind = "RESEARCH_RUN" if row["kind"] == "RESEARCH" else "SCORING_RUN"
    run_id, proposals = row["run_id"], row["proposals_start"] is not None
    if row["status"] == "HELD":
        return item(row, kind, "DAILY_CAP" if row["counted"] and cap_reached else "DAILY_BUDGET", resume, run_id=run_id, proposals=proposals)
    if row["status"] == "QUEUED" and row["input_status"] in ("QUEUED", "RUNNING", "HELD"):
        return item(row, kind, "AFTER_RESEARCH", run_id=run_id, proposals=proposals)
    return item(row, kind, row["status"], run_id=run_id, proposals=proposals)


async def pending_of(database: Any, company_id: str, now: datetime | None = None) -> list[Row]:
    """The pending items of a company, primary property first, then by kind in the order of PENDING_KIND."""
    moment = now or datetime.now(UTC)
    runs, found, first, logos, uptime, proposals = await database.batch([database.prepare(sql).bind(company_id) for sql in READS])
    items: list[Row] = []
    if runs["results"]:
        today = (await database.prepare(COUNTED_TODAY).bind(budget.day_start(moment)).first()) or {"n": 0}
        cap_reached = int(today["n"]) >= await budget.cap(database)
        items += [run_item(row, cap_reached, budget.resume_at(moment)) for row in runs["results"]]
    items += [item(row, "FOUND_SITES", "QUEUED", run_id=row["run_id"]) for row in found["results"]]
    if first["results"]:
        reason = await auto_runs.waiting_reason(database)
        times: dict[str, str] = {"DAILY_CAP": budget.resume_at(moment), "DAILY_BUDGET": budget.resume_at(moment), "NEXT_SCHEDULER_RUN": stamp(next_run(moment))}
        at = times.get(reason)
        items += [item(row, "FIRST_SCORE", reason, at) for row in first["results"]]
    items += [item(row, "LOGO", "NEXT_SCHEDULER_RUN", stamp(next_run(moment))) for row in logos["results"]]
    if uptime["results"]:
        wait = await database.prepare(UPTIME_WAIT).first()
        hours = uptime_setting({"uptime.hours_between_checks": wait["value"]} if wait else {}, "uptime.hours_between_checks")
        for row in uptime["results"]:
            due = parse(row["last_check"]) + timedelta(hours=hours) if row["last_check"] else moment
            at = stamp(next_run(max(due, moment)))
            items.append(item(row, "UPTIME", "NEXT_CHECK", at, checks=row["checks"], window_days=row["window_days"]))
    for row in proposals["results"]:
        at = stamp(next_run(max(parse(row["proposals_due_at"]) + PROPOSALS_WAIT, moment)))
        items.append(item(row, "PROPOSALS", "NEXT_SCHEDULER_RUN", at, agreement_id=row["agreement_id"]))
    primary = {row["property_id"] for result in (runs, found, first, logos, uptime, proposals) for row in result["results"] if row["is_primary"]}
    # A stable sort: within a property and a kind, the order of the read (the newest run first).
    return sorted(items, key=lambda one: (one["property_id"] not in primary, one["property_id"], KIND_ORDER.index(one["kind"])))


@app.get("/api/v1/companies/{company_id}/pending", response_model=contract.PendingList)
@action(READ)
async def list_pending(request: Request, company_id: str) -> JSONResponse:
    """The work Carmen has started or will start by itself whose data has not arrived yet, so that a screen can show
    "Pending" beside each field it fills: unfinished runs whose result is applied, a first score not yet started, the
    check of the sites research found, a logo not yet looked for, the daily uptime checks, and a proposals job that
    waits. Each item says why it waits and, when that has a time, the earliest time it is done or starts. Computed when
    read; nothing stores it. An empty list means nothing is on its way."""
    database = db(request)
    try:
        if not await database.prepare(COMPANY).bind(company_id).first():
            return error(request, 404)
        items = await pending_of(database, company_id)
    except Exception as e:
        return failed(request, "read_pending", e)
    return JSONResponse({"items": items, "total": len(items)})
