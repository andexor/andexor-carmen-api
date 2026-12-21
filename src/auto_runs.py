# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""Runs that Carmen starts by itself (specs/125-run-rules/spec.md, FR-012 to FR-014). A trigger is a definition: its code
(RUN_TRIGGER), its condition in SQL, and its doors. This module holds FIRST_SCORE: a property with no score that has never
had a run is researched and scored, once, so that it is on the Fit and Need grid soon after it was made or given a
website. AGREEMENT_COMPLETED is the proposals job's (src/proposals.py), under the same policy.

The policy: nothing starts while auto_run.switch is OFF; auto_run.daily_cap caps the counted research runs of a day from
00:00 UTC; auto_run.per_run caps what one start makes; the daily AI budget holds the rest (specs/123-daily-ai-budget/spec.md);
and the RESEARCH screening rules block a property in the statement that makes its run (src/screens.py). A company that a
test made is left alone, and the pipeline's own start uses the stub, which costs nothing and is exempt from the rules."""

import json
import uuid
from typing import Any

import budget
import screens
from core import logger
from records import whole_setting
from runs import automatic_scorers, fail_unqueued, now_ms, scoring_order

TRIGGER = "FIRST_SCORE"
NO_CAP = 10**9  # the stub costs nothing

# The condition of FIRST_SCORE, on a property p of a company c: the property has no score and has never had a run, by
# a person or by Carmen, so it is started once and a failed run is not started again; the company is not archived; and
# no RESEARCH rule blocks the property (its domain, or its stage: DISQUALIFIED is a built-in rule). A property of kind
# NO_WEBSITE waits until it has a website (specs/126-properties/spec.md, decisions 25 and 28).
# Binds: 1 for the properties of the pipeline's companies and 0 for all others. The pipeline's start uses the stub,
# which the rules do not hold: its websites are reserved names.
SCREENED = screens.blocked("RESEARCH", {"DOMAIN": "p.domain", "PROPERTY_STAGE": "p.stage"})


def eligible(mark: str) -> str:
    """The condition, with mark in SQL for the pipeline mark of the companies it is about."""
    return (
        f"c.archived_at IS NULL AND p.kind != 'NO_WEBSITE' AND p.fit_score IS NULL AND p.need_score IS NULL AND c.pipeline_test = {mark}"
        " AND NOT EXISTS (SELECT 1 FROM ai_run r WHERE r.property_id = p.id)"
        f" AND (c.pipeline_test = 1 OR NOT {SCREENED})"
    )


ELIGIBLE = eligible("?")
# A property that waits for its first score: one of a company that a test did not make (specs/127-pending-data/spec.md).
WAITING = eligible("0")
# The research runs of today that count, and the queued ones, leave room under the cap. Binds: the pipeline mark, the
# start of the day, the cap. The stub's start is not capped.
UNDER_CAP = f"(? = 1 OR {budget.CAP_ROOM.replace('+ ? <= ?', '+ 1 <= ?')})"
# The research and its scoring fit in today's AI budget after every queued run. Binds: 1 for the pipeline's start, the
# start of the day, what the two runs are estimated to cost, the budget.
UNDER_BUDGET = f"(? = 1 OR {budget.ROOM})"
# The newest first: a property that was just made is on the grid soon, and the older ones follow.
CANDIDATES = f"SELECT p.id FROM property p JOIN company c ON c.id = p.company_id WHERE {ELIGIBLE}{{only}} ORDER BY p.created_at DESC, p.id LIMIT ?"
# Each start decides in its own statement that the property is still eligible and the cap and the budget still hold:
# two starts at the same moment, or a person's run in between, leave one run. The unique index
# ai_run_property_id_first_uq is the last line.
# Binds: the run's id, the model's id and name, the moment, the property, ELIGIBLE, UNDER_CAP, UNDER_BUDGET.
START_RESEARCH = (
    "INSERT OR IGNORE INTO ai_run (id, property_id, run_trigger, kind, ai_model_id, model_id_used, auto_apply, created_at)"
    f" SELECT ?, p.id, '{TRIGGER}', 'RESEARCH', ?, ?, 1, ? FROM property p JOIN company c ON c.id = p.company_id"
    f" WHERE p.id = ? AND {ELIGIBLE} AND {UNDER_CAP} AND {UNDER_BUDGET}"
)
# The scoring run that waits for the research, with its trigger, and the timeline entry: both only when the research run was made.
START_SCORING = (
    "INSERT INTO ai_run (id, property_id, run_trigger, kind, ai_model_id, model_id_used, input_run_id, auto_apply, created_at)"
    " SELECT ?, property_id, run_trigger, 'SCORING', ?, ?, id, 1, ? FROM ai_run WHERE id = ?"
)
ENTRY = (
    "INSERT INTO activity (id, company_id, kind, body) SELECT ?, p.company_id, 'SYSTEM', ? || COALESCE(p.domain, p.website) || ' has no score.'"
    " FROM ai_run r JOIN property p ON p.id = r.property_id WHERE r.id = ?"
)
STARTED = "SELECT id FROM ai_run WHERE id IN (SELECT value FROM json_each(?))"
STUB_RESEARCH = "SELECT * FROM ai_model WHERE provider = 'STUB' AND active = 1 AND can_research = 1 ORDER BY sort_order, id LIMIT 1"


def auto_run_log(step: str, detail: str) -> None:
    logger.info(json.dumps({"event": "carmen_auto_run", "trigger": TRIGGER, "step": step, "detail": detail}))


async def start(env: Any, pipeline: bool = False, company_id: str | None = None) -> int:
    """Start research and scoring for properties with no score, and answer how many were started.

    With company_id, for the properties of that one company (when it was just made or given a website); else for the
    newest that wait. At most auto_run.per_run either way. Nothing is started while auto_run.switch is OFF, the cap of
    the day is reached, or today's AI budget has no room: those properties wait, and the scheduler's next run looks
    again. pipeline is the smoke test's own start: only a property of a company with the pipeline mark, with the stub,
    which costs nothing and is not counted. Raises when the database fails; a caller logs it and goes on.
    """
    database = env.DB
    keys = (budget.SWITCH, budget.CAP, budget.PER_RUN, "ai.default_research_model")
    found = await database.prepare("SELECT key, value FROM setting WHERE key IN (SELECT value FROM json_each(?))").bind(json.dumps(keys)).all()
    settings: dict[str, str] = {row["key"]: row["value"] for row in found["results"]}
    if not pipeline and settings.get(budget.SWITCH) == "OFF":
        return 0
    cap = NO_CAP if pipeline else whole_setting(settings.get(budget.CAP), budget.DEFAULT_CAP, 0)
    most = whole_setting(settings.get(budget.PER_RUN), budget.DEFAULT_PER_RUN, 1)
    if cap < 1:
        return 0

    real_scorer, stub_scorer = await automatic_scorers(database)
    if pipeline:
        researcher, scorer = await database.prepare(STUB_RESEARCH).first(), stub_scorer
    else:
        # The default model first, as for a person's run. The stub is never one of them.
        researchers = await scoring_order(database, settings.get("ai.default_research_model", ""), "can_research")
        researcher, scorer = (researchers[0] if researchers else None), real_scorer
    if not researcher or not scorer:
        auto_run_log("no_model", "no enabled model can research, or none can score, so nothing was started")
        return 0

    mark = 1 if pipeline else 0
    sql = CANDIDATES.format(only=" AND c.id = ?" if company_id else "")
    chosen = await database.prepare(sql).bind(mark, *([company_id] if company_id else []), most).all()
    properties: list[str] = [row["id"] for row in chosen["results"]]
    if not properties:
        return 0

    # What the research and its scoring are estimated to cost: 0 for the stub.
    cost = await budget.estimate_of(database, researcher["id"], "RESEARCH") + await budget.estimate_of(database, scorer["id"], "SCORING")
    amount = await budget.amount(database)
    moment, today = now_ms(), budget.day_start()
    note = f"Carmen started research by {researcher['label']} and scoring by {scorer['label']} by itself, because the property "
    statements: list[Any] = []
    research_ids: list[str] = []
    for property_id in properties:
        research_id = str(uuid.uuid4())
        research_ids.append(research_id)
        statements += [
            database.prepare(START_RESEARCH).bind(research_id, researcher["id"], researcher["model_id"], moment, property_id, mark, mark, today, cap, mark, today, cost, amount),
            database.prepare(START_SCORING).bind(str(uuid.uuid4()), scorer["id"], scorer["model_id"], moment, research_id),
            database.prepare(ENTRY).bind(str(uuid.uuid4()), note, research_id),
        ]
    # One transaction, and then what it really made: a count comes from the write, never from the read before it.
    results = await database.batch([*statements, database.prepare(STARTED).bind(json.dumps(research_ids))])
    made = {row["id"] for row in results[-1]["results"]}
    started = [run_id for run_id in research_ids if run_id in made]  # in the order of the properties, the newest first
    if not started:
        room = pipeline or await budget.has_room(database, cost)
        auto_run_log("held", f"{len(properties)} properties wait: " + (f"the day's cap of {cap} is reached, or another start took them" if room else "today's AI budget has no room"))
        if not room:
            await budget.reached(env)  # never raises
        return 0
    sent = 0
    try:
        for run_id in started:
            await env.RUNS.send({"run_id": run_id})
            sent += 1
    except Exception as e:
        # Only the runs the queue did not take are failed, with the scoring runs that wait for them. A run
        # that was sent is left to its delivery: its research may be under way and paid for.
        auto_run_log("queue_failed", f"{type(e).__name__}: {e}; {sent} of {len(started)} runs were sent, and the others are marked failed")
        await fail_unqueued(database, started[sent:])
        raise
    auto_run_log("started", f"{len(started)} of {len(properties)} properties, research runs {', '.join(started)}")
    return len(started)


async def after_write(env: Any, company_id: str, pipeline: bool = False) -> None:
    """Start the first score of the properties of a company that was just made, or that was just given a website. Never
    raises: the company is stored, and the scheduler starts what this call could not."""
    try:
        await start(env, pipeline, company_id)
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_error", "step": "auto_run", "trigger": TRIGGER, "error": type(e).__name__, "description": str(e), "company_id": company_id}))


async def waiting_reason(database: Any) -> str:
    """Why a property that waits for its first score has not been started, by the checks of start in their order: a code
    of the SRT domain PENDING_REASON (specs/127-pending-data/spec.md). NEXT_SCHEDULER_RUN when none of them holds it: the
    scheduler's next run starts it, or one after it when more properties than auto_run.per_run wait."""
    keys = (budget.SWITCH, "ai.default_research_model")
    found = await database.prepare("SELECT key, value FROM setting WHERE key IN (SELECT value FROM json_each(?))").bind(json.dumps(keys)).all()
    settings: dict[str, str] = {row["key"]: row["value"] for row in found["results"]}
    if settings.get(budget.SWITCH) == "OFF":
        return "SWITCH_OFF"
    real_scorer, _ = await automatic_scorers(database)
    researchers = await scoring_order(database, settings.get("ai.default_research_model", ""), "can_research")
    if not researchers or not real_scorer:
        return "NO_MODEL"
    if not await budget.cap_room(database, 1):
        return "DAILY_CAP"
    cost = await budget.estimate_of(database, researchers[0]["id"], "RESEARCH") + await budget.estimate_of(database, real_scorer["id"], "SCORING")
    if not await budget.has_room(database, cost):
        return "DAILY_BUDGET"
    return "NEXT_SCHEDULER_RUN"
