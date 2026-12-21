# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""The scheduler: expiry, renewal alerts, the digest, and the other hourly steps.
See specs/015-scheduler-and-notifications/spec.md.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import Query, Request
from fastapi.responses import JSONResponse

import budget
import contract
import models
import notify
from contract import Page
import auto_runs
import found_sites
import ownership
from stages import property_stage_move
from core import (
    ListQuery,
    read_lists,
    read_page,
    Cursor,
    NOTICE_DATE,
    NOW,
    TODAY_RENEWING,
    TODAY_TASKS,
    TODAY_UNSCORED,
    agreement_label,
    app,
    db,
    error,
    failed,
    job_request,
    logger,
    page,
    pipeline_allowed,
)
from csv_import import IMPORT_STUCK_SETTING, stop_stuck_imports
from logos import logo_checks
from outbox import notification, scheduler_log
from proposals import queue_proposals
from records import describe_change, local_date, whole_setting
from roles import MANAGE, READ, action
from runs import STUCK_RUN_SETTING, apply_pending, stop_stuck_runs
from scores import RESCORE, RESCORE_ATTEMPTS, RESCORE_AUTO, RESCORE_FAILURES, queue_rescore, rescore_due
from scoring import Row
from uptime import uptime_checks

# ---- Scheduler and notifications -----------------------------------------------------------------

# Run every hour by the Cron Trigger (src/worker.py), with no request and no caller: env is used
# directly, and nothing here may raise. See specs/015-scheduler-and-notifications/spec.md.

DIGEST_ROWS = 50  # the most rows of one list in a digest, and the most alerts of one run


# An alert counts for the end date it was made for, which its subject ends with (the template
# renewal.txt): after an approved renewal the new term gets its own alert.
# One alert for an end date, whenever it was made: the notice days may be changed afterwards. So a run that
# found the agreement at the same moment as another makes no second alert either.
EVER = "1970-01-01"

ALERTS_DUE = (
    f"SELECT a.*, p.company_id, c.name AS company_name, {NOTICE_DATE} AS notice_date FROM agreement a"
    " JOIN property p ON p.id = a.property_id JOIN company c ON c.id = p.company_id WHERE a.status = 'ACTIVE' AND a.end_date >= ?"
    f" AND {NOTICE_DATE} <= ? AND NOT EXISTS (SELECT 1 FROM notification n WHERE n.kind = 'RENEWAL_ALERT'"
    f" AND n.agreement_id = a.id AND n.subject LIKE '%ends ' || a.end_date)"
    " AND (? = 0 OR a.pipeline_test = 1) ORDER BY a.end_date, a.id LIMIT ?"
)


# A message that failed, or that was recorded more than an hour ago and never got its result: the
# run was cut off between the record and the send, or after the send. Each one is named in one
# delivered digest, the first made after it: the list starts an hour before the last delivered one.
STAMP = "'%Y-%m-%dT%H:%M:%SZ'"


# Each unsent message is named in one digest only, so this list is not cut like the others.
UNSENT_ROWS = 500
UNSENT = (
    "SELECT kind, subject, status, created_at FROM notification WHERE status IN ('QUEUED', 'FAILED')"
    f" AND created_at <= strftime({STAMP}, 'now', '-1 hour') AND created_at > coalesce((SELECT strftime({STAMP}, max(created_at), '-1 hour')"
    " FROM notification WHERE kind = 'DAILY_DIGEST' AND status IN ('SENT', 'STUBBED')), '') ORDER BY created_at DESC, id"
)


# What an active agreement becomes after its end date, by its renewal policy. One that renews
# automatically has no end date, so it is not here.
ENDED_STATUS = {"ONE_TIME": "COMPLETED", "APPROVAL": "EXPIRED"}


# In an alert and its task: what the alert is about, and what will happen at the end date.
ALERT_WORDS = {
    "ONE_TIME": ("Ending", "It is a one-time agreement: after that date it is marked completed."),
    "APPROVAL": ("Renewal", "Its renewal needs approval: without it, the agreement expires after that date."),
}


async def end_agreements(env: Any, date: str, pipeline: bool = False) -> dict[str, int]:
    """An active agreement past its end date becomes what its renewal policy says: COMPLETED or EXPIRED.
    Returns how many of each. A completed one gets its proposals job (specs/025-service-proposals/spec.md).
    A pipeline's run ends only the agreements that the pipeline created."""
    database = env.DB
    sql = (
        "SELECT a.*, p.company_id FROM agreement a JOIN property p ON p.id = a.property_id WHERE a.status = 'ACTIVE' AND a.end_date < ?"
        " AND a.renewal_policy IN ('ONE_TIME', 'APPROVAL') AND (? = 0 OR a.pipeline_test = 1) LIMIT ?"
    )
    found = await database.prepare(sql).bind(date, 1 if pipeline else 0, DIGEST_ROWS).all()
    statements: list[Any] = []
    places: list[int] = []
    counts = {"COMPLETED": 0, "EXPIRED": 0}
    for agreement in found["results"]:
        status = ENDED_STATUS[agreement["renewal_policy"]]
        change = describe_change(agreement_label(agreement), {"status": "ACTIVE"}, {"status": status})
        change = f"{change} It ended on {agreement['end_date']}."
        # The record of the change: the Worker log first, then the timeline, in one transaction with the change.
        record = {"event": "carmen_audit", "change": change, "company_id": agreement["company_id"], "by": "scheduler"}
        logger.info(json.dumps(record))
        # Both hold only while the agreement is still active and still past its end date, so two runs
        # at the same moment end it once, and a renewal approved in between is left alone.
        # The status it becomes comes from the policy, and the sentence names the end date: both as read.
        still = "status = 'ACTIVE' AND end_date < ? AND end_date = ? AND renewal_policy = ?"
        read = (date, agreement["end_date"], agreement["renewal_policy"])
        entry = f"INSERT INTO activity (id, company_id, kind, body) SELECT ?, ?, 'SYSTEM', ? WHERE EXISTS (SELECT 1 FROM agreement WHERE id = ? AND {still})"
        due = f"proposals_due_at = CASE WHEN renewal_policy = 'ONE_TIME' THEN {NOW} END"
        ending = f"UPDATE agreement SET status = ?, {due}, updated_at = {NOW} WHERE id = ? AND {still} RETURNING id"
        own = [
            database.prepare(entry).bind(str(uuid.uuid4()), agreement["company_id"], change, agreement["id"], *read),
            database.prepare(ending).bind(status, agreement["id"], *read),
            # The last active agreement of a customer property ended: the property is a former customer. The two
            # statements decide that themselves (specs/064-audit3-scheduler-runs/spec.md). No other property moves.
            *(
                property_stage_move(
                    job_request(env, "scheduler"), agreement["company_id"], agreement["property_id"], "CUSTOMER", "FORMER",
                    "the last active agreement of the property ended", sure=False,
                )
                if agreement["property_id"]
                else []
            ),
        ]
        places.append(len(statements) + 1)  # the update is the second statement of each agreement
        statements += own
    results: list[Any] = await database.batch(statements) if statements else []
    # What this run ended, by the rows its updates returned.
    ended = [agreement for place, agreement in zip(places, found["results"]) if results[place]["results"]]
    for agreement in ended:
        status = ENDED_STATUS[agreement["renewal_policy"]]
        counts[status] += 1
        if status == "COMPLETED":
            await queue_proposals(env, agreement["id"])  # logs a failure itself; the agreement stays completed
    return counts


# A proposals job that an agreement's completion made due and that no job has taken up in an hour: the
# queueing was cut off or failed. A job clears the mark when it starts (specs/077-audit5-classes/spec.md).
PROPOSALS_DUE = (
    "SELECT id FROM agreement WHERE proposals_due_at <= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-60 minutes')"
    " AND status = 'COMPLETED' AND (? = 0 OR pipeline_test = 1) ORDER BY proposals_due_at LIMIT 10"
)


async def queue_due_proposals(env: Any, pipeline: bool = False) -> int:
    """Queue the proposals jobs that are due. Returns how many were queued."""
    found = await env.DB.prepare(PROPOSALS_DUE).bind(1 if pipeline else 0).all()
    queued = 0
    for agreement in found["results"]:
        queued += await queue_proposals(env, agreement["id"]) == "QUEUED"  # logs a failure itself
    return queued


async def renewal_alerts(env: Any, provider: notify.Provider, date: str, notice_days: int, recipient: str, pipeline: bool = False) -> int:
    """One alert and one task for each active agreement that has reached its notice date. An agreement
    that renews automatically has no end date, so it gets none. Returns how many alerts this run made.
    The alert of an agreement that the pipeline created is stubbed, whoever makes it."""
    found = await env.DB.prepare(ALERTS_DUE).bind(notice_days, date, notice_days, date, 1 if pipeline else 0, DIGEST_ROWS).all()
    made = 0
    for agreement in found["results"]:
        title = str(agreement["title"] or agreement["type"])
        heading, what_happens = ALERT_WORDS.get(agreement["renewal_policy"], ALERT_WORDS["APPROVAL"])
        subject, body = notify.render(
            "renewal",
            heading=heading,
            title=title,
            company=str(agreement["company_name"]),
            end_date=str(agreement["end_date"]),
            notice_date=str(agreement["notice_date"]),
            what_happens=what_happens,
        )
        task = {
            "id": str(uuid.uuid4()),
            "title": f"{heading}: {title}",
            "company_id": agreement["company_id"],
            "agreement_id": agreement["id"],
            "due_date": agreement["notice_date"],
            "owner_id": agreement["owner_id"],
        }
        # Not for an agreement that was renewed, ended, or changed since it was read.
        holds = (
            "EXISTS (SELECT 1 FROM agreement WHERE id = ? AND status = 'ACTIVE' AND end_date = ? AND renewal_policy IS ?)",
            (agreement["id"], agreement["end_date"], agreement["renewal_policy"]),
        )
        own = notify.PROVIDERS["STUB"] if agreement["pipeline_test"] else provider
        if await notification(env, own, "RENEWAL_ALERT", recipient, subject, body, agreement["id"], EVER, task, holds):
            made += 1
    return made


# The runs that wait for the daily AI budget, held last first (specs/123-daily-ai-budget/spec.md).
RUNS_HELD = (
    "SELECT r.kind, r.held_at, m.label AS model_label, c.name AS company_name FROM ai_run r JOIN ai_model m ON m.id = r.ai_model_id"
    " JOIN property p ON p.id = r.property_id JOIN company c ON c.id = p.company_id WHERE r.status = 'HELD' ORDER BY r.held_at DESC, r.id"
)


async def daily_digest(
    env: Any, provider: notify.Provider, settings: dict[str, str], date: str, notice_days: int, recipient: str, now: bool
) -> str:
    """Send today's digest when its day and hour have come and none was made today. Says what was done.
    With now, the day, the hour, and an earlier digest do not matter: a person asked for it."""
    database = env.DB
    due, began = notify.digest_window(
        settings.get("digest.time_zone"), settings.get("digest.hour_local"), settings.get("digest.days")
    )
    if not now:
        if not due:
            return "NOT_DUE"
        sql = "SELECT 1 AS found FROM notification WHERE kind = 'DAILY_DIGEST' AND created_at >= ?"
        if await database.prepare(sql).bind(began).first():
            return "ALREADY_MADE"
    queries: dict[str, ListQuery] = {
        "tasks_due": (TODAY_TASKS.format("="), [date], DIGEST_ROWS),
        "tasks_overdue": (TODAY_TASKS.format("<"), [date], DIGEST_ROWS),
        "agreements_renewing": (TODAY_RENEWING, [notice_days, notice_days, date], DIGEST_ROWS),
        "leads_unscored": (TODAY_UNSCORED, [], DIGEST_ROWS),
        "unsent": (UNSENT, [], UNSENT_ROWS),
        "runs_held": (RUNS_HELD, [], DIGEST_ROWS),
        "ownership_review": (ownership.REVIEW, [], DIGEST_ROWS),
    }
    found = dict(zip(queries, await read_lists(database, list(queries.values())), strict=True))
    # Every section is in every digest, also an empty one, each with its count (specs/096-list-totals/spec.md).
    lists: dict[str, list[Row]] = {name: result["results"] for name, result in found.items()}
    if settings.get(RESCORE_AUTO) == "OFF" and settings.get(RESCORE):
        lists["rescoring_off"] = [{"requested": settings[RESCORE]}]  # so the switch is not left OFF unnoticed
    sections = notify.digest_sections(lists, {name: result["total"] for name, result in found.items()})
    subject, body = notify.render("digest", date=date, sections=sections)
    # Another run at the same moment may have made today's digest since the check above.
    stored = await notification(env, provider, "DAILY_DIGEST", recipient, subject, body, since=None if now else began)
    return str(stored["status"]) if stored else "ALREADY_MADE"


async def run_scheduler(env: Any, pipeline: bool = False, digest_now: bool = False) -> Row:
    """One run of the scheduler. Never raises: a step that fails is logged and named in the answer,
    and the other steps still run.

    pipeline is the smoke test's run (specs/074-prev-like-prod/spec.md): it ends and alerts only the
    agreements that the pipeline created, and makes no digest, so that nothing it records can make a
    real message count as sent. digest_now is for a person who wants today's digest at once. The
    Cron Trigger sets neither.
    """
    provider = notify.provider(getattr(env, "EMAIL_PROVIDER", None))
    summary: Row = {"completed": 0, "expired": 0, "uptime": 0, "logos": 0, "rescored": 0, "runs_stopped": 0, "runs_released": 0, "imports_stopped": 0, "alerts": 0, "applied": 0, "proposals": 0, "auto_runs": 0, "found_sites": 0, "digest": None, "failed": []}
    sql = (
        "SELECT key, value FROM setting WHERE key LIKE 'digest.%' OR key = 'renewal.default_notice_days'"
        f" OR key LIKE 'uptime.%' OR key LIKE 'logo.%' OR key IN ('{RESCORE}', '{RESCORE_AUTO}', '{RESCORE_FAILURES}', '{RESCORE_ATTEMPTS}', '{STUCK_RUN_SETTING}', '{IMPORT_STUCK_SETTING}')"
    )
    try:
        found = await env.DB.prepare(sql).all()
        settings: dict[str, str] = {row["key"]: row["value"] for row in found["results"]}
    except Exception as e:
        scheduler_log("failed", f"load_settings: {type(e).__name__}: {e}")
        return {**summary, "failed": ["load_settings"]}
    notice_days = whole_setting(settings.get("renewal.default_notice_days"), 30)
    date, _ = local_date(settings.get("digest.time_zone"))
    recipient = settings.get("digest.recipient", "")

    try:
        ended = await end_agreements(env, date, pipeline)
        summary.update(completed=ended["COMPLETED"], expired=ended["EXPIRED"])
    except Exception as e:
        scheduler_log("failed", f"end_agreements: {type(e).__name__}: {e}")
        summary["failed"].append("end_agreements")
    try:
        summary["runs_stopped"] = await stop_stuck_runs(env, settings)
    except Exception as e:
        scheduler_log("failed", f"stop_stuck_runs: {type(e).__name__}: {e}")
        summary["failed"].append("stop_stuck_runs")
    try:
        # Runs that waited for the daily AI budget, while a day has room (specs/123-daily-ai-budget/spec.md).
        summary["runs_released"] = await budget.release_held(env)
    except Exception as e:
        scheduler_log("failed", f"release_held: {type(e).__name__}: {e}")
        summary["failed"].append("release_held")
    try:
        summary["applied"] = await apply_pending(env)  # pays no model and sends nothing
    except Exception as e:
        scheduler_log("failed", f"apply_pending: {type(e).__name__}: {e}")
        summary["failed"].append("apply_pending")
    try:
        summary["proposals"] = await queue_due_proposals(env, pipeline)
    except Exception as e:
        scheduler_log("failed", f"queue_due_proposals: {type(e).__name__}: {e}")
        summary["failed"].append("queue_due_proposals")
    try:
        # Properties with no score, the newest first, under the policy of automatic runs (specs/125-run-rules/spec.md).
        # Not in the pipeline's run: its companies are left alone, and its own start is asked for when a company is created.
        if not pipeline:
            summary["auto_runs"] = await auto_runs.start(env)
    except Exception as e:
        scheduler_log("failed", f"auto_runs: {type(e).__name__}: {e}")
        summary["failed"].append("auto_runs")
    try:
        # The found sites of a research run whose check was cut off or never queued (specs/126-properties/spec.md, decision 15).
        before = (datetime.now(UTC) - timedelta(minutes=found_sites.SCHEDULER_MINUTES)).strftime("%Y-%m-%dT%H:%M:%SZ")
        summary["found_sites"] = await found_sites.found_sites_due(env, before)
    except Exception as e:
        scheduler_log("failed", f"found_sites: {type(e).__name__}: {e}")
        summary["failed"].append("found_sites")
    try:
        summary["imports_stopped"] = await stop_stuck_imports(env, settings)
    except Exception as e:
        scheduler_log("failed", f"stop_stuck_imports: {type(e).__name__}: {e}")
        summary["failed"].append("stop_stuck_imports")
    try:
        summary["uptime"] = await uptime_checks(env, settings)
    except Exception as e:
        scheduler_log("failed", f"uptime_checks: {type(e).__name__}: {e}")
        summary["failed"].append("uptime_checks")
    try:
        summary["logos"] = await logo_checks(env, settings)
    except Exception as e:
        scheduler_log("failed", f"logo_checks: {type(e).__name__}: {e}")
        summary["failed"].append("logo_checks")
    try:
        # A rescore job whose message was lost still waits: its request is set. Not while the switch is OFF.
        # The job runs on the queue, never inside this run: the alerts and the digest below must not
        # depend on a rescoring of every company (specs/056-audit2-rescore-job/spec.md). A job that
        # was stopped after a failure is not queued.
        if rescore_due(settings):
            if await queue_rescore(env):
                summary["rescored"] = 1  # one rescore job was queued
            else:
                summary["failed"].append("rescore")
    except Exception as e:
        scheduler_log("failed", f"rescore: {type(e).__name__}: {e}")
        summary["failed"].append("rescore")
    if not recipient:
        scheduler_log("failed", "the setting digest.recipient is missing, so nothing is sent")
        summary["failed"].append("recipient")
        return summary
    try:
        summary["alerts"] = await renewal_alerts(env, provider, date, notice_days, recipient, pipeline)
    except Exception as e:
        scheduler_log("failed", f"renewal_alerts: {type(e).__name__}: {e}")
        summary["failed"].append("renewal_alerts")
    try:
        summary["digest"] = "SKIPPED" if pipeline else await daily_digest(env, provider, settings, date, notice_days, recipient, digest_now)
    except Exception as e:
        scheduler_log("failed", f"daily_digest: {type(e).__name__}: {e}")
        summary["failed"].append("daily_digest")
    scheduler_log("finished", json.dumps(summary))
    return summary


# For an administrator, and for the smoke test: the same run the Cron Trigger makes, now.
PIPELINE_OPTION = (
    "A testing option for the pipeline's smoke test, accepted in the preview only (400 elsewhere). The run ends and alerts only the"
    " agreements that carry pipeline_test, so it pays no model and sends no email for them, and it makes no digest. Default false: the"
    " run does what the hourly run does, with real email and, for a one-time agreement that ends, real paid models."
)
DIGEST_NOW_OPTION = (
    "A testing option. Makes and sends today's digest now, whatever the day and the hour, even when one was made today. It sends a real"
    " email. The rest of the run is the normal run. Default false. Not used with pipeline."
)


@app.post("/api/v1/scheduler/run", response_model=contract.SchedulerRun)
@action(MANAGE)
async def run_scheduler_now(
    request: Request, pipeline: bool = Query(False, description=PIPELINE_OPTION), digest_now: bool = Query(False, description=DIGEST_NOW_OPTION)
) -> JSONResponse:
    if pipeline and (digest_now or not pipeline_allowed(request.scope["env"])):
        return error(request, 400)
    return JSONResponse(await run_scheduler(request.scope["env"], pipeline, digest_now))


@app.get("/api/v1/notifications", response_model=Page[models.Notification])
@action(READ)
async def list_notifications(
    request: Request,
    kind: str | None = None,
    agreement_id: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    cursor: Cursor = 0,
) -> JSONResponse:
    where = ["1 = 1"]
    params: list[Any] = []
    for condition, value in {"kind = ?": kind, "agreement_id = ?": agreement_id}.items():
        if value is not None:
            where.append(condition)
            params.append(value)
    sql = f"SELECT * FROM notification WHERE {' AND '.join(where)} ORDER BY created_at DESC, id"
    try:
        result = await read_page(db(request), sql, [*params], limit, cursor)
    except Exception as e:
        return failed(request, "list_notifications", e)
    return page(result, limit, cursor)
