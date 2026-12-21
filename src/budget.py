# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""The daily AI budget (specs/123-daily-ai-budget/spec.md): one amount in US dollars for every paid run of a day,
which starts at 00:00 UTC. A run that a person starts always runs, and counts. Every other run starts only while the
day has room for what it is estimated to cost; one that does not fit waits as HELD and is started again, oldest
first, when a day has room. The first time on a day that anything waits, one email says what waits.

What was spent is computed from the runs alone (runs.RUN_COST, defined here), so the screen and the limit agree.
"""

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

import contract
import notify
from core import app, db, failed, logger
from outbox import notification
from records import dollar_setting, whole_setting
from roles import READ, action
from scoring import Row

SETTING = "ai.daily_budget_usd"
DEFAULT_BUDGET = 2.0  # used only when the setting is missing

# What a run cost in US dollars, from its stored tokens and searches and the list price of its model. This is
# the one place a cost is computed; r is ai_run and m is ai_model. Empty when it cannot be known: no tokens are
# stored, a price is missing, or the model's row has since become another model.
# shortcut: one price for each model, so a prompt over a model's long-context limit is priced as a short one;
# add the higher price as data when such a model does the research.
RUN_COST = (
    "(CASE WHEN r.model_id_used IS m.model_id THEN round((r.input_tokens * m.input_usd_per_mtok + r.output_tokens * m.output_usd_per_mtok) / 1000000.0"
    " + CASE WHEN COALESCE(r.search_count, 0) = 0 THEN 0 ELSE r.search_count * m.search_usd_per_thousand / 1000.0 END, 6) END)"
)

# What a run is taken to cost while its cost is not known, when no earlier run of its model says
# (specs/118-first-score-budget/spec.md, FR-004).
ESTIMATES = {"RESEARCH": 0.35, "SCORING": 0.02}
RECENT_RUNS = 20  # the successful runs of a model and kind whose average is its estimate

# The estimate of each model and kind: the average cost of its last successful runs. Every statement below starts with it.
ESTIMATE_TABLE = (
    "WITH recent AS (SELECT r.ai_model_id, r.kind, " + RUN_COST + " AS cost,"
    " ROW_NUMBER() OVER (PARTITION BY r.ai_model_id, r.kind ORDER BY r.created_at DESC, r.id) AS n"
    " FROM ai_run r JOIN ai_model m ON m.id = r.ai_model_id WHERE r.status = 'SUCCEEDED'),"
    f" estimate AS (SELECT ai_model_id, kind, AVG(cost) AS cost FROM recent WHERE n <= {RECENT_RUNS} GROUP BY ai_model_id, kind)"
)


def paid(run: str) -> str:
    """True for a run whose model is not the stub, which costs nothing."""
    return f"((SELECT provider FROM ai_model WHERE id = {run}.ai_model_id) <> 'STUB')"


def estimate(run: str) -> str:
    """What a run is taken to cost before its cost is known: 0 for the stub."""
    fallback = f"CASE {run}.kind WHEN 'RESEARCH' THEN {ESTIMATES['RESEARCH']} ELSE {ESTIMATES['SCORING']} END"
    known = f"(SELECT cost FROM estimate e WHERE e.ai_model_id = {run}.ai_model_id AND e.kind = {run}.kind)"
    return f"(CASE WHEN {paid(run)} THEN COALESCE({known}, {fallback}) ELSE 0 END)"


def need(run: str) -> str:
    """What starting a run commits: its own estimate, and those of the scoring runs that wait for it and always finish."""
    return f"({estimate(run)} + COALESCE((SELECT SUM({estimate('w')}) FROM ai_run w WHERE w.input_run_id = {run}.id AND w.status = 'QUEUED'), 0))"


# What the runs that began today cost, or are estimated to cost while it is not known. Binds: the start of the day.
STARTED_TODAY = (
    f"(SELECT COALESCE(SUM(CASE WHEN m.provider = 'STUB' THEN 0 ELSE COALESCE({RUN_COST}, {estimate('r')}) END), 0)"
    " FROM ai_run r JOIN ai_model m ON m.id = r.ai_model_id WHERE r.started_at >= ?)"
)


def queued(ahead: str) -> str:
    """What the queued runs that come first commit. A scoring run that waits for research that has not begun is
    counted with that research, or not at all while the research is held."""
    return (
        f"(SELECT COALESCE(SUM({need('q')}), 0) FROM ai_run q WHERE q.status = 'QUEUED' AND {ahead}"
        " AND NOT EXISTS (SELECT 1 FROM ai_run i WHERE i.id = q.input_run_id AND i.status IN ('QUEUED', 'HELD')))"
    )


AHEAD_OF_X = "(q.created_at < x.created_at OR (q.created_at = x.created_at AND q.id < x.id))"

# The automatic-run policy (specs/125-run-rules/spec.md, FR-012 and FR-013): the research runs that Carmen and service
# tokens start in a day, from 00:00 UTC, are capped. A person's runs are not counted, and the stub's cost nothing.
CAP, PER_RUN, SWITCH = "auto_run.daily_cap", "auto_run.per_run", "auto_run.switch"
DEFAULT_CAP, DEFAULT_PER_RUN = 25, 5  # used only when the settings are missing
COUNTED = "('SERVICE', 'FIRST_SCORE', 'AGREEMENT_COMPLETED')"


def counted(run: str) -> str:
    """True for a paid research run that counts in auto_run.daily_cap."""
    return f"({run}.kind = 'RESEARCH' AND {run}.run_trigger IS NOT NULL AND {run}.run_trigger IN {COUNTED} AND {paid(run)})"


# The counted runs that began today and the queued ones before x are under the cap, or x is not counted.
# Binds: the start of the day, the cap.
UNDER_CAP = (
    f"(NOT {counted('x')} OR (SELECT COUNT(*) FROM ai_run c WHERE {counted('c')}"
    f" AND (c.started_at >= ? OR (c.status = 'QUEUED' AND {AHEAD_OF_X.replace('q.', 'c.')}))) < ?)"
)
# New counted research runs fit under the cap after every queued one. Binds: the start of the day, how many, the cap.
CAP_ROOM = f"((SELECT COUNT(*) FROM ai_run c WHERE {counted('c')} AND (c.started_at >= ? OR c.status = 'QUEUED')) + ? <= ?)"

# A run x fits when what began today, the queued runs before it, and what it commits are within the budget, and a
# counted run is under the cap. Binds: the start of the day, the budget, the start of the day, the cap.
FITS = f"(({ESTIMATE_TABLE} SELECT {STARTED_TODAY} + {queued(AHEAD_OF_X)} + {need('x')} <= ?) AND {UNDER_CAP})"

# A new run fits after every queued run. Binds: the start of the day, what the new runs are estimated to cost, the budget.
ROOM = f"({ESTIMATE_TABLE} SELECT {STARTED_TODAY} + {queued('1 = 1')} + ? <= ?)"

# A run x never waits for the budget or the cap, and still counts in the budget: the stub's, a person's (MANUAL), and a
# scoring run that was made before its research began, which waits for research that has passed the check with it
# counted (Ed, 2026-12-19).
EXEMPT = (
    f"(NOT {paid('x')} OR x.run_trigger IS 'MANUAL' OR (x.kind = 'SCORING'"
    " AND EXISTS (SELECT 1 FROM ai_run i WHERE i.id = x.input_run_id AND i.started_at >= x.created_at)))"
)

# Holds a queued run that does not fit now. Binds: the moment, the run, the start of the day, the budget, the start of
# the day, the cap.
HOLD = f"UPDATE ai_run AS x SET status = 'HELD', held_at = ? WHERE x.id = ? AND x.status = 'QUEUED' AND NOT {EXEMPT} AND NOT {FITS} RETURNING id"

# The held runs in the order they start again: what a person asked for first, then the oldest.
HELD = "SELECT id FROM ai_run WHERE status = 'HELD' ORDER BY run_trigger IS NOT 'MANUAL', created_at, id LIMIT ?"
RELEASE_AT_ONCE = 25  # held runs that one run of the scheduler looks at

# Puts a held run back on the queue while it fits after the queued ones. Binds: the run, then those of FITS.
RELEASE = f"UPDATE ai_run AS x SET status = 'QUEUED' WHERE x.id = ? AND x.status = 'HELD' AND {FITS} RETURNING id"
REHOLD = "UPDATE ai_run SET status = 'HELD' WHERE id = ? AND status = 'QUEUED'"

# The properties that wait for their first score: none of their own, and no run ever (auto_runs.ELIGIBLE, without the
# screening rules, which a count for an email does not need).
# Binds: the start of the day, for the counted runs that began today.
WAITING_PROPERTIES = (
    f"SELECT (SELECT COUNT(*) FROM ai_run c WHERE {counted('c')} AND c.started_at >= ?) AS counted, COUNT(*) AS n FROM property p JOIN company o ON o.id = p.company_id WHERE o.archived_at IS NULL AND o.pipeline_test = 0"
    " AND p.kind != 'NO_WEBSITE' AND p.fit_score IS NULL AND p.need_score IS NULL AND NOT EXISTS (SELECT 1 FROM ai_run r WHERE r.property_id = p.id)"
)
# A proposals job that waits for room, or for its next try (specs/025-service-proposals/spec.md).
WAITING_PROPOSALS = "(SELECT COUNT(*) FROM agreement WHERE proposals_due_at IS NOT NULL AND status = 'COMPLETED' AND pipeline_test = 0)"


def budget_log(step: str, detail: str) -> None:
    logger.info(json.dumps({"event": "carmen_budget", "step": step, "detail": detail[:300]}))


def day_start(now: datetime | None = None) -> str:
    """00:00 UTC of today, as a run's started_at is stored."""
    moment = now or datetime.now(UTC)
    return moment.strftime("%Y-%m-%dT00:00:00.000Z")


def resume_at(now: datetime | None = None) -> str:
    """When the next day of the budget begins."""
    moment = (now or datetime.now(UTC)) + timedelta(days=1)
    return moment.strftime("%Y-%m-%dT00:00:00Z")


async def amount(database: Any) -> float:
    """The budget of a day in US dollars: the setting, or the fallback when it is missing or has no usable value."""
    found = await database.prepare("SELECT value FROM setting WHERE key = ?").bind(SETTING).first()
    return dollar_setting(found["value"] if found else None, DEFAULT_BUDGET)


async def cap(database: Any) -> int:
    """The most counted research runs of a day (auto_run.daily_cap), or the fallback when the setting is missing."""
    found = await database.prepare("SELECT value FROM setting WHERE key = ?").bind(CAP).first()
    return whole_setting(found["value"] if found else None, DEFAULT_CAP, 0)


async def fits_bindings(database: Any) -> tuple[str, float, str, int]:
    """The binds of FITS after the run: the start of the day, the budget, the start of the day, the cap."""
    today = day_start()
    return today, await amount(database), today, await cap(database)


async def cap_room(database: Any, runs: int) -> bool:
    """Whether this many new counted research runs fit under today's cap after every queued one."""
    found = await database.prepare(f"SELECT {CAP_ROOM} AS fits").bind(day_start(), runs, await cap(database)).first()
    return bool(found and found["fits"])


async def estimate_of(database: Any, model_id: str, kind: str) -> float:
    """What a new run of a model and kind is taken to cost: 0 for the stub."""
    sql = f"{ESTIMATE_TABLE} SELECT (SELECT provider FROM ai_model WHERE id = ?1) AS provider, (SELECT cost FROM estimate WHERE ai_model_id = ?1 AND kind = ?2) AS cost"
    found = await database.prepare(sql).bind(model_id, kind).first()
    if found and found["provider"] == "STUB":
        return 0.0
    return float(found["cost"]) if found and found["cost"] is not None else ESTIMATES.get(kind, ESTIMATES["RESEARCH"])


async def has_room(database: Any, cost: float) -> bool:
    """Whether new runs that are estimated to cost this fit in today's budget after every queued run."""
    found = await database.prepare(f"SELECT {ROOM} AS fits").bind(day_start(), cost, await amount(database)).first()
    return bool(found and found["fits"])


async def hold_if_over(env: Any, run_id: str) -> bool:
    """Hold a queued run that may wait and does not fit now. True when it was held. Raises when the database fails."""
    database = env.DB
    fits = await fits_bindings(database)
    held = await database.prepare(HOLD).bind(now_ms(), run_id, *fits).first()
    if held:
        budget_log("held", f"run {run_id} waits for a day with room")
        await reached(env)
    return bool(held)


def now_ms() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


async def spent(database: Any) -> Row:
    """Today's figures: the budget, what the runs that began today cost, and what waits."""
    sql = (
        f"{ESTIMATE_TABLE} SELECT {STARTED_TODAY} AS spent,"
        " (SELECT COUNT(*) FROM ai_run WHERE status = 'HELD') AS held,"
        f" {WAITING_PROPOSALS} AS proposals"
    )
    found = await database.prepare(sql).bind(day_start()).first()
    budget = await amount(database)
    used = round(float(found["spent"]), 2) if found else 0.0
    return {
        "date": day_start()[:10],
        "budget_usd": budget,
        "spent_usd": used,
        "reached": used >= budget,
        "held_runs": int(found["held"]) if found else 0,
        "waiting_proposals": int(found["proposals"]) if found else 0,
        "resume_at": resume_at(),
    }


async def reached(env: Any) -> None:
    """The first time on a day that anything waits for the budget, one email says so with what waits, so that a
    rising count over the days is seen (Ed, 2026-12-19). Never raises: the run waits all the same."""
    try:
        database = env.DB
        found = await database.prepare("SELECT value FROM setting WHERE key = 'digest.recipient'").first()
        recipient = str(found["value"]) if found else ""
        if not recipient:
            return budget_log("not_sent", "the setting digest.recipient is missing, so the budget email is not sent")
        figures = await spent(database)
        properties = await database.prepare(WAITING_PROPERTIES).bind(day_start()).first()
        subject, body = notify.render(
            "budget",
            date=str(figures["date"]),
            budget=f"{figures['budget_usd']:.2f}",
            spent=f"{figures['spent_usd']:.2f}",
            held=str(figures["held_runs"]),
            proposals=str(figures["waiting_proposals"]),
            properties=str(properties["n"] if properties else 0),
            counted=str(properties["counted"] if properties else 0),
            cap=str(await cap(database)),
            resume=str(figures["resume_at"]),
        )
        # One a day: a second message of the day has the same subject, which notification does not send again.
        await notification(env, notify.provider(getattr(env, "EMAIL_PROVIDER", None)), "BUDGET_REACHED", recipient, subject, body, since=day_start())
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_error", "step": "budget_email", "error": type(e).__name__, "description": str(e)[:300]}))


async def release_held(env: Any) -> int:
    """The scheduler's step: put held runs back on the queue, a person's first and then the oldest, while each fits.
    It stops at the first that does not, so the order holds. Returns how many were put back. Raises when the database fails."""
    database = env.DB
    fits = await fits_bindings(database)
    found = await database.prepare(HELD).bind(RELEASE_AT_ONCE).all()
    released = 0
    for row in found["results"]:
        if not await database.prepare(RELEASE).bind(row["id"], *fits).first():
            break
        try:
            await env.RUNS.send({"run_id": row["id"]})
        except Exception as e:
            budget_log("send_failed", f"run {row['id']}: {type(e).__name__}; it waits again")
            await database.prepare(REHOLD).bind(row["id"]).run()
            break
        released += 1
    if released:
        budget_log("released", f"{released} held runs were put back on the queue")
    return released


@app.get("/api/v1/ai/budget", response_model=contract.Budget)
@action(READ)
async def get_budget(request: Request) -> JSONResponse:
    """Today's AI budget: the setting ai.daily_budget_usd, what the runs that began today (from 00:00 UTC) cost, the runs
    that wait for a day with room, and when the next day begins. The same sum decides whether a run may start, so the
    screen and the limit agree. A run a person starts always runs, and counts."""
    try:
        figures = await spent(db(request))
    except Exception as e:
        return failed(request, "read_budget", e)
    return JSONResponse(figures)
