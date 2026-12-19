# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""The first score of a company (specs/112-first-scores/spec.md): a company with no score is
researched and scored by Carmen itself, once, so that it is on the Fit and Need grid soon after it
was made or given a website (specs/124-first-score-on-website/spec.md). Real models cost money, so a setting caps the starts of a day, the daily AI budget holds them
(specs/123-daily-ai-budget/spec.md), and another setting switches them off. A company that a test made is left alone, and the pipeline's own start uses the stub."""

import json
import uuid
from typing import Any

import budget
from core import logger
from records import whole_setting
from runs import automatic_scorers, fail_unqueued, now_ms, scoring_order

AUTO, CAP, PER_RUN = "first_score.auto", "first_score.daily_cap", "first_score.per_run"
DEFAULT_CAP, DEFAULT_PER_RUN = 25, 5  # used only when the settings are missing
NO_CAP = 10**9  # the stub costs nothing

# A company that Carmen scores by itself: it has no score, nobody put it aside, and no run was ever made
# for it, by a person or by Carmen. So a company is started once, and a failed run is not started again.
# It needs a website or a domain (specs/124-first-score-on-website/spec.md): with neither there is nothing to research,
# so the company waits until one of them gets a value, and is started then.
# Names that belong to nobody (RFC 2606 and RFC 6761): a test or a form filled with nonsense uses them, and
# research of one finds nothing. A company at such a name is never started by itself, with or without the
# pipeline mark (Ed, 2026-12-08). The names are the setting first_score.blocked_names; these are its fallback.
BLOCKED_KEY = "first_score.blocked_names"
BLOCKED_NAMES = "example,invalid,test,localhost,local,example.com,example.net,example.org"
# A domain is blocked when it is one of the names or lies under one, and always when it is an address in numbers,
# which is no site that research can read about. The names are bound as one JSON list, never as a pattern.
BLOCKED = (
    "c.domain NOT GLOB '*[^0-9.]*'"
    " OR EXISTS (SELECT 1 FROM json_each(?) b WHERE c.domain = b.value OR substr(c.domain, -length(b.value) - 1) = '.' || b.value)"
)
# Binds: 1 for the companies of the pipeline and 0 for all others, then the blocked names.
ELIGIBLE = (
    "c.archived_at IS NULL AND c.stage <> 'DISQUALIFIED' AND c.fit_score IS NULL AND c.need_score IS NULL"
    " AND c.pipeline_test = ? AND (c.website IS NOT NULL OR c.domain IS NOT NULL)"
    f" AND (c.pipeline_test = 1 OR c.domain IS NULL OR NOT ({BLOCKED}))"
    " AND NOT EXISTS (SELECT 1 FROM ai_run r WHERE r.company_id = c.id)"
)
# The starts of today (from 00:00 UTC) are under the cap. Binds: the pipeline mark, the start of the day, the cap.
UNDER_CAP = (
    "(SELECT COUNT(*) FROM ai_run r JOIN company o ON o.id = r.company_id"
    " WHERE r.by_first_score = 1 AND o.pipeline_test = ? AND r.created_at >= ?) < ?"
)
# The research and its scoring fit in today's AI budget after every queued run (specs/123-daily-ai-budget/spec.md).
# The stub's start is not held: it costs nothing. Binds: 1 for the pipeline's start, the start of the day, what the
# two runs are estimated to cost, the budget.
UNDER_BUDGET = f"(? = 1 OR {budget.ROOM})"
# The newest first: a company that was just made is on the grid soon, and the older ones follow.
CANDIDATES = f"SELECT c.id FROM company c WHERE {ELIGIBLE}{{only}} ORDER BY c.created_at DESC, c.id LIMIT ?"
# Each start decides in its own statement that the company is still eligible and the cap still holds:
# two starts at the same moment, or a person's run in between, leave one run. The unique index
# ai_run_company_id_first_uq is the last line.
# Binds: the run's id, the model's id and name, the moment, the company, ELIGIBLE, UNDER_CAP, UNDER_BUDGET.
START_RESEARCH = (
    "INSERT OR IGNORE INTO ai_run (id, company_id, kind, ai_model_id, model_id_used, auto_apply, by_first_score, created_at)"
    f" SELECT ?, c.id, 'RESEARCH', ?, ?, 1, 1, ? FROM company c WHERE c.id = ? AND {ELIGIBLE} AND {UNDER_CAP} AND {UNDER_BUDGET}"
)
# The scoring run that waits for the research, and the timeline entry: both only when the research run was made.
START_SCORING = (
    "INSERT INTO ai_run (id, company_id, kind, ai_model_id, model_id_used, input_run_id, auto_apply, created_at)"
    " SELECT ?, company_id, 'SCORING', ?, ?, id, 1, ? FROM ai_run WHERE id = ?"
)
ENTRY = "INSERT INTO activity (id, company_id, kind, body) SELECT ?, company_id, 'SYSTEM', ? FROM ai_run WHERE id = ?"
STARTED = "SELECT id FROM ai_run WHERE id IN (SELECT value FROM json_each(?))"
STUB_RESEARCH = "SELECT * FROM ai_model WHERE provider = 'STUB' AND active = 1 AND can_research = 1 ORDER BY sort_order, id LIMIT 1"


def first_score_log(step: str, detail: str) -> None:
    logger.info(json.dumps({"event": "carmen_first_score", "step": step, "detail": detail}))


def blocked_names(value: str | None) -> list[str]:
    """The blocked names of the setting, lowercase, or the fallback when the setting is missing or holds none."""
    names = [name.strip().lower().strip(".") for name in (value or "").split(",")]
    found: list[str] = [name for name in names if name]
    return found or [str(name) for name in BLOCKED_NAMES.split(",")]


async def start(env: Any, pipeline: bool = False, only: str | None = None) -> int:
    """Start research and scoring for companies with no score, and answer how many were started.

    With only, for that one company (when it was just made); else for the newest that wait, at most the
    setting first_score.per_run. Nothing is started while the switch is OFF, the cap of the day is reached,
    or today's AI budget has no room: those companies wait, and the scheduler's next run looks again. pipeline is the
    smoke test's own start: only a company with the pipeline mark, with the stub, which costs nothing
    and is not counted. Raises when the database fails; a caller logs it and goes on.
    """
    database = env.DB
    sql = f"SELECT key, value FROM setting WHERE key IN ('{AUTO}', '{CAP}', '{PER_RUN}', '{BLOCKED_KEY}', 'ai.default_research_model')"
    found = await database.prepare(sql).all()
    settings: dict[str, str] = {row["key"]: row["value"] for row in found["results"]}
    if not pipeline and settings.get(AUTO) == "OFF":
        return 0
    cap = NO_CAP if pipeline else whole_setting(settings.get(CAP), DEFAULT_CAP, 0)
    most = 1 if only else whole_setting(settings.get(PER_RUN), DEFAULT_PER_RUN, 1)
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
        first_score_log("no_model", "no enabled model can research, or none can score, so nothing was started")
        return 0

    mark, blocked = (1 if pipeline else 0), json.dumps(blocked_names(settings.get(BLOCKED_KEY)))
    chosen = await database.prepare(CANDIDATES.format(only=" AND c.id = ?" if only else "")).bind(mark, blocked, *([only] if only else []), most).all()
    companies: list[str] = [row["id"] for row in chosen["results"]]
    if not companies:
        return 0

    # What the research and its scoring are estimated to cost: 0 for the stub.
    cost = await budget.estimate_of(database, researcher["id"], "RESEARCH") + await budget.estimate_of(database, scorer["id"], "SCORING")
    amount = await budget.amount(database)
    moment, today = now_ms(), budget.day_start()
    note = f"Carmen started research by {researcher['label']} and scoring by {scorer['label']} by itself, because the company has no score."
    statements: list[Any] = []
    research_ids: list[str] = []
    for company_id in companies:
        research_id = str(uuid.uuid4())
        research_ids.append(research_id)
        statements += [
            database.prepare(START_RESEARCH).bind(research_id, researcher["id"], researcher["model_id"], moment, company_id, mark, blocked, mark, today, cap, mark, today, cost, amount),
            database.prepare(START_SCORING).bind(str(uuid.uuid4()), scorer["id"], scorer["model_id"], moment, research_id),
            database.prepare(ENTRY).bind(str(uuid.uuid4()), note, research_id),
        ]
    # One transaction, and then what it really made: a count comes from the write, never from the read before it.
    results = await database.batch([*statements, database.prepare(STARTED).bind(json.dumps(research_ids))])
    made = {row["id"] for row in results[-1]["results"]}
    started = [run_id for run_id in research_ids if run_id in made]  # in the order of the companies, the newest first
    if not started:
        room = pipeline or await budget.has_room(database, cost)
        first_score_log("held", f"{len(companies)} companies wait: " + (f"the day's cap of {cap} is reached, or another start took them" if room else "today's AI budget has no room"))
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
        first_score_log("queue_failed", f"{type(e).__name__}: {e}; {sent} of {len(started)} runs were sent, and the others are marked failed")
        await fail_unqueued(database, started[sent:])
        raise
    first_score_log("started", f"{len(started)} of {len(companies)} companies, research runs {', '.join(started)}")
    return len(started)


async def after_write(env: Any, company_id: str, pipeline: bool = False) -> None:
    """Start the first score of a company that was just made, or that was just given a website. Never raises:
    the company is stored, and the scheduler starts what this call could not."""
    try:
        await start(env, pipeline, company_id)
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_error", "step": "first_score", "error": type(e).__name__, "description": str(e), "company_id": company_id}))
