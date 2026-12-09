# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""The first score of a company (specs/112-first-scores/spec.md): a company with no score is
researched and scored by Carmen itself, once, so that it is on the Fit and Need grid soon after it
was made. Real models cost money, so a setting caps the starts of any 24 hours and another switches
them off. A company that a test made is left alone, and the pipeline's own start uses the stub."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from core import logger
from records import dollar_setting, whole_setting
from runs import RUN_COST, automatic_scorers, fail_unqueued, now_ms, scoring_order

AUTO, CAP, PER_RUN = "first_score.auto", "first_score.daily_cap", "first_score.per_run"
DEFAULT_CAP, DEFAULT_PER_RUN = 25, 5  # used only when the settings are missing
NO_CAP = 10**9  # the stub costs nothing
BUDGET = "first_score.daily_budget_usd"
DEFAULT_BUDGET = 10.0  # used only when the setting is missing
# What a run is taken to cost while its cost is not known, when no earlier run of its model says.
ESTIMATES = {"RESEARCH": 0.35, "SCORING": 0.02}

# A company that Carmen scores by itself: it has no score, nobody put it aside, and no run was ever made
# for it, by a person or by Carmen. So a company is started once, and a failed run is not started again.
# Names that belong to nobody (RFC 2606 and RFC 6761): a test or a form filled with nonsense uses them, and
# research of one finds nothing. A company at such a name is never started by itself, with or without the
# pipeline mark (Ed, 2026-12-08). Constants of this file, never text from a caller.
RESERVED_ENDINGS = (".example", ".invalid", ".test", ".localhost", ".local")
RESERVED_SITES = ("example.com", "example.net", "example.org")
RESERVED = " OR ".join(
    [f"c.domain LIKE '%{ending}'" for ending in RESERVED_ENDINGS]
    + [f"c.domain = '{site}' OR c.domain LIKE '%.{site}'" for site in RESERVED_SITES]
    + ["c.domain NOT GLOB '*[^0-9.]*'"]  # an address in numbers is no site that research can read about
)
# A company with no website waits while the research model cannot search the web: its run would find nothing
# and spend the company's one start. The pipeline's own start uses the stub, which reads no site, so any name will do.
# Binds: 1 for the companies of the pipeline and 0 for all others, then 1 when the research model searches the web.
ELIGIBLE = (
    "c.archived_at IS NULL AND c.stage <> 'DISQUALIFIED' AND c.fit_score IS NULL AND c.need_score IS NULL"
    " AND c.pipeline_test = ? AND (c.website IS NOT NULL OR ? = 1)"
    f" AND (c.pipeline_test = 1 OR c.domain IS NULL OR NOT ({RESERVED}))"
    " AND NOT EXISTS (SELECT 1 FROM ai_run r WHERE r.company_id = c.id)"
)
# The starts since a moment are under the cap. Binds: the pipeline mark, the moment, the cap.
UNDER_CAP = (
    "(SELECT COUNT(*) FROM ai_run r JOIN company o ON o.id = r.company_id"
    " WHERE r.by_first_score = 1 AND o.pipeline_test = ? AND r.created_at >= ?) < ?"
)
# What the first scores since a moment cost is under the budget (specs/118-first-score-budget/spec.md): the research
# runs and the scoring runs Carmen made with them. A run under way, or one that stopped after it began with no
# tokens stored, counts as the estimate of its kind; one that never began cost nothing.
# Binds: the estimates of research and of scoring, the pipeline mark, the moment, the budget.
UNDER_BUDGET = (
    "(SELECT COALESCE(SUM(CASE WHEN r.finished_at IS NOT NULL AND r.started_at IS NULL THEN 0"
    f" ELSE COALESCE({RUN_COST}, CASE r.kind WHEN 'RESEARCH' THEN ? ELSE ? END) END), 0)"
    " FROM ai_run f JOIN ai_run r ON r.id = f.id OR (r.input_run_id = f.id AND r.requested_by IS NULL)"
    " JOIN ai_model m ON m.id = r.ai_model_id JOIN company o ON o.id = f.company_id"
    " WHERE f.by_first_score = 1 AND o.pipeline_test = ? AND f.created_at >= ?) < ?"
)
RECENT_COST = (
    f"SELECT AVG(cost) AS cost FROM (SELECT {RUN_COST} AS cost FROM ai_run r JOIN ai_model m ON m.id = r.ai_model_id"
    " WHERE r.ai_model_id = ? AND r.kind = ? AND r.status = 'SUCCEEDED' ORDER BY r.created_at DESC LIMIT 20)"
)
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


async def start(env: Any, pipeline: bool = False, only: str | None = None) -> int:
    """Start research and scoring for companies with no score, and answer how many were started.

    With only, for that one company (when it was just made); else for the newest that wait, at most the
    setting first_score.per_run. Nothing is started while the switch is OFF or the cap of the last 24
    hours is reached: those companies wait, and the scheduler's next run looks again. pipeline is the
    smoke test's own start: only a company with the pipeline mark, with the stub, which costs nothing
    and is not counted. Raises when the database fails; a caller logs it and goes on.
    """
    database = env.DB
    sql = f"SELECT key, value FROM setting WHERE key IN ('{AUTO}', '{CAP}', '{BUDGET}', '{PER_RUN}', 'ai.default_research_model')"
    found = await database.prepare(sql).all()
    settings: dict[str, str] = {row["key"]: row["value"] for row in found["results"]}
    if not pipeline and settings.get(AUTO) == "OFF":
        return 0
    cap = NO_CAP if pipeline else whole_setting(settings.get(CAP), DEFAULT_CAP, 0)
    most = 1 if only else whole_setting(settings.get(PER_RUN), DEFAULT_PER_RUN, 1)
    budget = float(NO_CAP) if pipeline else dollar_setting(settings.get(BUDGET), DEFAULT_BUDGET)
    if cap < 1 or budget <= 0:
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

    mark, searches = (1 if pipeline else 0), (1 if researcher["web_search"] or researcher["provider"] == "STUB" else 0)
    chosen = await database.prepare(CANDIDATES.format(only=" AND c.id = ?" if only else "")).bind(mark, searches, *([only] if only else []), most).all()
    companies: list[str] = [row["id"] for row in chosen["results"]]
    if not companies:
        return 0

    estimates: list[float] = []
    for model, kind in ((researcher, "RESEARCH"), (scorer, "SCORING")):
        recent = await database.prepare(RECENT_COST).bind(model["id"], kind).first()
        cost = recent["cost"] if recent else None
        estimates.append(ESTIMATES[kind] if cost is None else float(cost))

    moment = now_ms()
    since = (datetime.now(UTC) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    note = f"Carmen started research by {researcher['label']} and scoring by {scorer['label']} by itself, because the company has no score."
    statements: list[Any] = []
    research_ids: list[str] = []
    for company_id in companies:
        research_id = str(uuid.uuid4())
        research_ids.append(research_id)
        statements += [
            database.prepare(START_RESEARCH).bind(research_id, researcher["id"], researcher["model_id"], moment, company_id, mark, searches, mark, since, cap, *estimates, mark, since, budget),
            database.prepare(START_SCORING).bind(str(uuid.uuid4()), scorer["id"], scorer["model_id"], moment, research_id),
            database.prepare(ENTRY).bind(str(uuid.uuid4()), note, research_id),
        ]
    # One transaction, and then what it really made: a count comes from the write, never from the read before it.
    results = await database.batch([*statements, database.prepare(STARTED).bind(json.dumps(research_ids))])
    made = {row["id"] for row in results[-1]["results"]}
    started = [run_id for run_id in research_ids if run_id in made]  # in the order of the companies, the newest first
    if not started:
        first_score_log("held", f"{len(companies)} companies wait: the day's cap of {cap} or budget of {budget} US dollars is reached, or another start took them")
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


async def after_create(env: Any, company_id: str, pipeline: bool = False) -> None:
    """Start the first score of a company that was just made. Never raises: the company is stored, and
    the scheduler starts what this call could not."""
    try:
        await start(env, pipeline, company_id)
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_error", "step": "first_score", "error": type(e).__name__, "description": str(e), "company_id": company_id}))
