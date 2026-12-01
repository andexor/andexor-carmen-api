# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""Service proposals: the list, and the job on the queue. See specs/025-service-proposals/spec.md.
"""

import json
import time
import uuid
from typing import Any, cast

from fastapi import Query, Request
from fastapi.responses import JSONResponse

import ai
import contract
import notify
from core import LATEST_FACTS, NOW, StepFailed, app, db, error, failed, insert, job_request, log_error, logger
from outbox import notification
from records import whole_setting
from roles import MANAGE, READ, action
from runs import RUN_SELECT, apply_scoring, process_run
from scoring import Row

# ---- Service proposals ---------------------------------------------------------------------------

# specs/025-service-proposals/spec.md. The list is read from the stored scores, for the Company
# screen at any time. The job, run from the queue when a one-time agreement is completed, first makes
# those scores fresh and then sends the list as an email.

# A service is worth proposing from the Need score below which a company is skipped.
PROPOSAL_MIN_NEED = "COALESCE((SELECT CAST(value AS INTEGER) FROM setting WHERE key = 'score.skip.max_need'), 30)"


# Offered services the company does not already have, the best match first. ?2 is an agreement whose
# services are left out too: the one that was just completed, in the email.
PROPOSED_SERVICES = (
    "SELECT s.id AS service_id, s.name, s.category, cs.need_score, cs.confidence FROM company_service cs"
    " JOIN service s ON s.id = cs.service_id WHERE cs.company_id = ?1 AND s.offered = 1 AND s.active = 1"
    f" AND cs.need_score >= {PROPOSAL_MIN_NEED}"
    " AND NOT EXISTS (SELECT 1 FROM agreement_service x JOIN agreement a ON a.id = x.agreement_id"
    " WHERE x.service_id = s.id AND a.company_id = ?1 AND (a.status = 'ACTIVE' OR a.id = ?2))"
    " ORDER BY cs.need_score DESC, cs.confidence DESC, s.sort_order, s.id"
)


# The scoring behind a service: the company's answers to its Need questions, with the model's reason.
PROPOSAL_ANSWERS = (
    "SELECT c.service_id, c.id AS criterion_id, c.prompt, c.enrichment_key, ra.value, ra.points, ra.source, x.rationale"
    " FROM rubric_answer ra JOIN rubric_criterion c ON c.id = ra.criterion_id"
    " LEFT JOIN ai_run_answer x ON x.ai_run_id = ra.ai_run_id AND x.criterion_id = ra.criterion_id"
    " WHERE ra.company_id = ? AND c.section = 'NEED' AND c.active = 1 ORDER BY c.sort_order, c.id"
)


def proposal_log(agreement_id: str, step: str, detail: str) -> None:
    logger.info(json.dumps({"event": "carmen_proposals", "agreement_id": agreement_id, "step": step, "detail": detail[:300]}))


async def proposals_of(database: Any, company_id: str, agreement_id: str | None = None) -> Row | None:
    """The services worth proposing to a company, the best match between a need and a service first,
    each with the answers and the facts behind its score. None when there is no such company."""
    company, services, answers, facts = await database.batch(
        [
            database.prepare("SELECT scored_at FROM company WHERE id = ?").bind(company_id),
            database.prepare(PROPOSED_SERVICES).bind(company_id, agreement_id),
            database.prepare(PROPOSAL_ANSWERS).bind(company_id),
            database.prepare(LATEST_FACTS).bind(company_id),
        ]
    )
    if not company["results"]:
        return None
    known = {fact["key"]: fact["value"] for fact in facts["results"]}
    items: list[Row] = []
    for service in services["results"]:
        own = [answer for answer in answers["results"] if answer["service_id"] == service["service_id"]]
        keys = dict.fromkeys(answer["enrichment_key"] for answer in own if answer["enrichment_key"] in known)
        shown = ("criterion_id", "prompt", "value", "points", "source", "rationale")
        items.append(
            {
                **service,
                "answers": [{key: answer[key] for key in shown} for answer in own],
                "facts": [{"key": key, "value": known[key]} for key in keys],  # the research behind the answers
            }
        )
    return {"scored_at": company["results"][0]["scored_at"], "items": items}


@app.get("/api/v1/companies/{company_id}/proposals", response_model=contract.Proposals)
@action(READ)
async def list_proposals(request: Request, company_id: str) -> JSONResponse:
    try:
        found = await proposals_of(db(request), company_id)
    except Exception as e:
        return failed(request, "list_proposals", e)
    return error(request, 404) if found is None else JSONResponse(found)


PROPOSAL_REUSE = 60  # minutes; the fallback for a missing setting proposal.reuse_minutes


async def queue_proposals(env: Any, agreement_id: str, fresh: bool = False) -> str:
    """Put the proposals job of an agreement on the queue. Never raises. Answers QUEUED; RECENT when a
    job of the agreement was started within proposal.reuse_minutes and no fresh job is asked for; or FAILED.

    The start is recorded on the agreement first (specs/036-proposals-once/spec.md), so a second start
    soon after pays for no model and sends no second email.
    """
    try:
        database = env.DB
        found = await database.prepare("SELECT value FROM setting WHERE key = 'proposal.reuse_minutes'").first()
        minutes = whole_setting(found and found["value"], PROPOSAL_REUSE)
        # One statement, so of two starts at the same moment only one gets the agreement.
        sql = (
            f"UPDATE agreement SET proposals_started_at = {NOW} WHERE id = ? AND (? = 1 OR proposals_started_at IS NULL"
            " OR proposals_started_at <= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)) RETURNING id"
        )
        if not await database.prepare(sql).bind(agreement_id, 1 if fresh else 0, f"-{minutes} minutes").first():
            proposal_log(agreement_id, "recent", f"a job was started in the last {minutes} minutes, so none is started")
            return "RECENT"
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_proposals", "agreement_id": agreement_id, "step": "record_start", "error": type(e).__name__}))
        return "FAILED"
    try:
        await env.RUNS.send({"proposal_agreement_id": agreement_id, "fresh": fresh})
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_proposals", "agreement_id": agreement_id, "step": "queue", "error": type(e).__name__}))
        try:
            # No job was started, so the next start must not be refused.
            await database.prepare("UPDATE agreement SET proposals_started_at = NULL WHERE id = ?").bind(agreement_id).run()
        except Exception as e:
            logger.error(json.dumps({"event": "carmen_proposals", "agreement_id": agreement_id, "step": "clear_start", "error": type(e).__name__}))
        return "FAILED"
    return "QUEUED"


FRESH_OPTION = (
    "A testing option. A second start within the setting proposal.reuse_minutes of the last one is otherwise refused with 409 (the answer"
    " has started_at and finished_at). With true the job starts all the same, uses no earlier run again, and sends its email. It pays for"
    " new research and scoring and sends a real email, except for an agreement that carries pipeline_test. Default false."
    " With or without it, a job never uses a comparison or any other run that was asked for: it uses again only a run that a proposals"
    " job made."
)


# The same job a completed one-time agreement starts, for an administrator and for the smoke test.
@app.post("/api/v1/agreements/{agreement_id}/proposals", response_model=contract.Queued, status_code=202)
@action(MANAGE)
async def start_proposals(request: Request, agreement_id: str, fresh: bool = Query(False, description=FRESH_OPTION)) -> JSONResponse:
    """Start the proposals job of an agreement: research, scoring, and one email with the services worth proposing. It uses real models,
    which cost money, and sends a real email, in the preview as in production. Only an agreement that carries pipeline_test uses the stub
    and sends nothing."""
    try:
        found = await db(request).prepare("SELECT id FROM agreement WHERE id = ?").bind(agreement_id).first()
    except Exception as e:
        return failed(request, "load_agreement", e)
    if not found:
        return error(request, 404)
    outcome = await queue_proposals(request.scope["env"], agreement_id, fresh)
    if outcome == "RECENT":
        # When the job was started, and when its email was stored: none yet means it is still working.
        started: Row | None = None
        try:
            sql = (
                "SELECT a.proposals_started_at AS started_at, (SELECT max(n.created_at) FROM notification n"
                " WHERE n.agreement_id = a.id AND n.kind = 'SERVICE_PROPOSALS' AND n.created_at >= a.proposals_started_at) AS finished_at"
                " FROM agreement a WHERE a.id = ?"
            )
            started = await db(request).prepare(sql).bind(agreement_id).first()
        except Exception as e:
            log_error(request, "load_proposals_start", e)
        times = {"started_at": started["started_at"] if started else None, "finished_at": started["finished_at"] if started else None}
        return JSONResponse({"ok": False, "error": "CONFLICT", "request_id": request.state.request_id, **times}, status_code=409)
    if outcome != "QUEUED":
        return error(request, 500)
    return JSONResponse({"queued": True}, status_code=202)


async def proposal_run(env: Any, company_id: str, kind: str, model: Row, input_run_id: str | None, most_seconds: int) -> Row:
    """Carry out one run inside the job, and return it as it was stored."""
    run: Row = {
        "id": str(uuid.uuid4()),
        "company_id": company_id,
        "kind": kind,
        "ai_model_id": model["id"],
        "model_id_used": model["model_id"],
        "input_run_id": input_run_id,
        "by_proposals": 1,  # the mark that lets a later job use this run again (recent_run)
    }
    await insert(env.DB, "ai_run", run).run()
    await process_run(env, run["id"], most_seconds)  # never raises: a failure is on the run
    return await env.DB.prepare(f"{RUN_SELECT} WHERE r.id = ?").bind(run["id"]).first()


# The time all the runs of one job share: a queue delivery ends after 15 minutes, and the rest is for applying the scores and
# sending the email. No count limits the models a job tries; this time does.
JOB_SECONDS = 720
SCORING_SECONDS = 180  # of that time, what research leaves for scoring
SHORTEST_TRY = 60  # with less time than this left, no further model is tried


async def proposal_models(database: Any, default_id: str, capability: str) -> list[Row]:
    """Every enabled model that can do a part (can_research or can_score): the default first, then the
    others in catalog order. For scoring, the models that only score come before all that also
    research, the default among them. The stub is never one of them."""
    first = "can_research, " if capability == "can_score" else ""
    sql = f"SELECT * FROM ai_model WHERE active = 1 AND {capability} = 1 ORDER BY {first}id = ? DESC, sort_order, id"
    found = await database.prepare(sql).bind(default_id).all()
    return [model for model in found["results"] if not ai.model_problem(model) and model["provider"] != "STUB"]


async def first_success(
    env: Any, agreement_id: str, company_id: str, kind: str, models: list[Row], runs: list[Row], ends: float, input_run_id: str | None = None
) -> Row | None:
    """Try the models in order until a run succeeds. Each try is a run of its own, with its own model,
    so runs stay comparable per model. Every run is logged and added to runs. ends is the moment, on
    time.monotonic, by which the job's runs must be over."""
    for model in models:
        left = int(ends - time.monotonic())
        if left < SHORTEST_TRY:
            proposal_log(agreement_id, "out_of_time", f"{kind}: {left} seconds left, so {model['label']} and any after it were not tried")
            return None
        run = await proposal_run(env, company_id, kind, model, input_run_id, left)
        runs.append(run)
        proposal_log(agreement_id, "run", f"{kind} with {run['model_label']}: {run['status']} {run['error'] or ''}")
        if run["status"] == "SUCCEEDED":
            return run
    return None


async def recent_run(database: Any, company_id: str, kind: str, models: list[Row], minutes: int, input_run_id: str | None = None) -> Row | None:
    """The newest run that a proposals job made for the company, with one of the models, and finished in
    the last minutes, or None. Never a run that was asked for: that one may be a comparison
    (specs/075-proposals-own-runs/spec.md). An empty requested_by does not tell them apart. A
    scoring run must have read the given research run. Such a run is used again and marked reused,
    so a job that is started twice, or delivered twice by the queue, pays once."""
    if minutes <= 0 or not models:
        return None
    # The ids are one JSON value: a statement takes at most 100 bound values, and the catalog has no limit.
    sql = (
        f"{RUN_SELECT} WHERE r.company_id = ? AND r.by_proposals = 1 AND r.kind = ? AND r.status = 'SUCCEEDED' AND r.ai_model_id IN (SELECT value FROM json_each(?))"
        " AND r.finished_at > strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?) AND (? IS NULL OR r.input_run_id = ?)"
        " ORDER BY r.finished_at DESC, r.id LIMIT 1"
    )
    ids = json.dumps([model["id"] for model in models])
    row = await database.prepare(sql).bind(company_id, kind, ids, f"-{minutes} minutes", input_run_id, input_run_id).first()
    return {**row, "reused": True} if row else None


async def fresh_scores(
    env: Any, agreement_id: str, company_id: str, settings: dict[str, str], stub: bool, fresh: bool = False
) -> tuple[str | None, list[Row]]:
    """Research the company, score it, and apply the scores. Returns why it failed, in words that are
    safe to show, or None; and every run that was made or used again. When a run fails, the next model
    that can do the part is tried, and the failure stays on its own run.

    A run that one of the job's models finished within proposal.reuse_minutes is used again, unless
    the job is a fresh one (specs/036-proposals-once/spec.md).

    The models are the real ones, in every environment. stub is for an agreement that the pipeline
    created, which pays nothing (specs/074-prev-like-prod/spec.md).
    """
    database = env.DB
    runs: list[Row] = []
    ends = time.monotonic() + JOB_SECONDS
    if not stub:
        researchers = await proposal_models(database, settings.get("ai.default_research_model", ""), "can_research")
        scorers = await proposal_models(database, settings.get("ai.default_scoring_model", ""), "can_score")
    else:
        found = await database.prepare("SELECT * FROM ai_model WHERE provider = 'STUB' ORDER BY sort_order LIMIT 1").all()
        researchers = scorers = cast(list[Row], found["results"])
    minutes = 0 if fresh else whole_setting(settings.get("proposal.reuse_minutes"), PROPOSAL_REUSE)
    research = await recent_run(database, company_id, "RESEARCH", researchers, minutes)
    scoring = await recent_run(database, company_id, "SCORING", scorers, minutes, research["id"]) if research else None
    for run in (research, scoring):
        if run:
            runs.append(run)
            proposal_log(agreement_id, "reused", f"{run['kind']} with {run['model_label']}, finished {run['finished_at']}")
    research = research or await first_success(env, agreement_id, company_id, "RESEARCH", researchers, runs, ends - SCORING_SECONDS)
    if not research:
        return "No model could do the research", runs
    scoring = scoring or await first_success(env, agreement_id, company_id, "SCORING", scorers, runs, ends, research["id"])
    if not scoring:
        return "No model could do the scoring", runs
    if scoring.get("reused") and scoring["applied_at"]:
        return None, runs  # its answers are the company's answers already
    try:
        await apply_scoring(job_request(env, "proposals"), scoring)
    except StepFailed as e:
        logger.error(json.dumps({"event": "carmen_error", "step": e.step, "error": type(e.cause).__name__, "description": str(e.cause)}))
        return "The new scores could not be stored", runs
    return None, runs


async def process_proposals(env: Any, agreement_id: str, fresh: bool = False) -> None:
    """The proposals job of one agreement: fresh research and scoring, then one email with the other
    services worth proposing. Never raises. With real, a person asked for the default models and real
    email, whatever the environment says. With fresh, a person asked for a job that uses no earlier
    run again. Any other job that the queue delivers a second time sends no second email."""
    try:
        database = env.DB
        sql = (
            "SELECT a.id, a.title, a.type, a.company_id, a.proposals_started_at, a.pipeline_test, c.name AS company_name FROM agreement a"
            " JOIN company c ON c.id = a.company_id WHERE a.id = ?"
        )
        agreement = await database.prepare(sql).bind(agreement_id).first()
        if not agreement:
            return proposal_log(agreement_id, "skipped", "no such agreement")
        found = await database.prepare("SELECT key, value FROM setting WHERE key IN ('digest.recipient', 'proposal.reuse_minutes') OR key LIKE 'ai.default_%'").all()
        settings: dict[str, str] = {row["key"]: row["value"] for row in found["results"]}
        recipient = settings.get("digest.recipient", "")
        if not recipient:
            return proposal_log(agreement_id, "skipped", "the setting digest.recipient is missing, so nothing is sent")

        if not fresh and agreement["proposals_started_at"]:
            sql = "SELECT created_at FROM notification WHERE agreement_id = ? AND kind = 'SERVICE_PROPOSALS' AND created_at >= ? LIMIT 1"
            sent = await database.prepare(sql).bind(agreement_id, agreement["proposals_started_at"]).first()
            if sent:
                return proposal_log(agreement_id, "skipped", f"the email of this start was stored at {sent['created_at']}")

        pipeline = bool(agreement["pipeline_test"])
        problem, runs = await fresh_scores(env, agreement_id, agreement["company_id"], settings, pipeline, fresh)
        proposals = await proposals_of(database, agreement["company_id"], agreement_id)
        if proposals is None:
            return proposal_log(agreement_id, "skipped", "the company is gone")
        note = ""
        if problem:
            proposal_log(agreement_id, "not_fresh", problem)
            age = f"This list comes from the scores of {proposals['scored_at']}." if proposals["scored_at"] else "No earlier scores are stored."
            note = f"Fresh research and scoring failed. {problem}. {age}\n\n"
        subject, body = notify.render(
            "proposals",
            company=str(agreement["company_name"]),
            title=str(agreement["title"] or agreement["type"]),
            note=note,
            runs=notify.run_lines(runs),
            sections=notify.proposal_sections(proposals["items"]) or notify.NO_PROPOSALS,
        )
        provider = notify.PROVIDERS["STUB"] if pipeline else notify.provider(getattr(env, "EMAIL_PROVIDER", None))
        # A second delivery of this start that got this far at the same moment sends no second email.
        since = None if fresh else agreement["proposals_started_at"]
        stored = await notification(env, provider, "SERVICE_PROPOSALS", recipient, subject, body, agreement_id, since)
        proposal_log(agreement_id, "finished", f"{len(runs)} runs, {len(proposals['items'])} services, email {stored['status'] if stored else 'already recorded'}")
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_proposals", "agreement_id": agreement_id, "step": "error", "error": type(e).__name__, "detail": str(e)[:300]}))
