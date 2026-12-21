# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""Service proposals: the list, and the job on the queue. See specs/025-service-proposals/spec.md.
"""

import json
import time
import uuid
from collections.abc import Callable
from typing import Any, cast

from fastapi import Query, Request
from fastapi.responses import JSONResponse

import budget
import contract
import notify
import screening
import screens
from core import LATEST_FACTS, OWN_FACTS, ForProperty, StepFailed, app, property_of, claim_job, db, error, failed, finish_job, insert, job_request, log_error, logger, move_score_mark
from outbox import notification
from records import BadBody, whole_setting
from roles import MANAGE, READ, action
from runs import (
    RUN_SELECT,
    SKIPS,
    accept_statements,
    apply_scoring,
    fact_differences_entry,
    now_ms,
    plan_apply,
    process_run,
    read_to_apply,
    record_skip,
    scoring_order,
    undisputed,
)
from scoring import Row, linked, score

# ---- Service proposals ---------------------------------------------------------------------------

# specs/025-service-proposals/spec.md. The list is read from the stored scores, for the Company
# screen at any time. The job, run from the queue when a one-time agreement is completed, first makes
# those scores fresh and then sends the list as an email.

# A service is worth proposing from the Need score below which a company is skipped.
PROPOSAL_MIN_NEED = "COALESCE((SELECT CAST(value AS INTEGER) FROM setting WHERE key = 'score.skip.max_need'), 30)"


# Offered services that one property ?1 does not already have, the best match first, by the property's own scores: a
# deal is for one property (specs/126-properties/spec.md). ?2 is an agreement whose services are left out too: the one
# that was just completed, in the email. A service that is a Skip by its own numbers is not proposed, however high its
# Need (Ed, 2026-12-08, specs/110-service-scores/spec.md).
PROPOSED_SERVICES = (
    "SELECT s.id AS service_id, s.name, s.category, cs.need_score, cs.confidence FROM property_service cs"
    " JOIN service s ON s.id = cs.service_id WHERE cs.property_id = ?1 AND s.offered = 1 AND s.active = 1"
    f" AND cs.need_score >= {PROPOSAL_MIN_NEED} AND cs.recommendation IS NOT 'SKIP'"
    " AND NOT EXISTS (SELECT 1 FROM agreement_service x JOIN agreement a ON a.id = x.agreement_id"
    " WHERE x.service_id = s.id AND a.property_id = ?1 AND (a.status = 'ACTIVE' OR a.id = ?2))"
    " ORDER BY cs.need_score DESC, cs.confidence DESC, s.sort_order, s.id"
)


# The scoring behind a service: the property's answers to its Need questions, with the model's reason.
PROPOSAL_ANSWERS = (
    "SELECT l.service_id, c.id AS criterion_id, c.prompt, c.enrichment_key, ra.value, ra.points, ra.source, x.rationale"
    " FROM rubric_answer ra JOIN rubric_criterion c ON c.id = ra.criterion_id JOIN rubric_criterion_service l ON l.criterion_id = c.id"
    " LEFT JOIN ai_run_answer x ON x.ai_run_id = ra.ai_run_id AND x.criterion_id = ra.criterion_id"
    " WHERE ra.property_id = ? AND c.section = 'NEED' AND c.active = 1 AND c.scored = 1 ORDER BY c.sort_order, c.id"
)


def proposal_log(agreement_id: str, step: str, detail: str) -> None:
    logger.info(json.dumps({"event": "carmen_proposals", "agreement_id": agreement_id, "step": step, "detail": detail[:300]}))


# The company of the property of a row of an agreement or a run, under the alias {0}, as company_id.
OF_PROPERTY = "(SELECT x.company_id FROM property x WHERE x.id = {0}.property_id) AS company_id"


async def proposals_of(database: Any, company_id: str, property_id: str | None, agreement_id: str | None = None) -> Row | None:
    """The services worth proposing for one property of a company, the best match between a need and a service first,
    each with the answers and the facts behind its score. None when there is no such company."""
    company, scored, services, answers, facts = await database.batch(
        [
            database.prepare("SELECT id FROM company WHERE id = ?").bind(company_id),
            database.prepare("SELECT scored_at FROM property WHERE id = ? AND company_id = ?").bind(property_id, company_id),
            database.prepare(PROPOSED_SERVICES).bind(property_id, agreement_id),
            database.prepare(PROPOSAL_ANSWERS).bind(property_id),
            database.prepare(LATEST_FACTS).bind(property_id),
        ]
    )
    if not company["results"]:
        return None
    items = proposal_items(services["results"], answers["results"], facts["results"])
    return {"property_id": property_id, "scored_at": scored["results"][0]["scored_at"] if scored["results"] else None, "items": items}


def proposal_items(services: list[Row], answers: list[Row], facts: list[Row]) -> list[Row]:
    """Each service with the answers and the facts behind its score. Pure."""
    known = {fact["key"]: fact["value"] for fact in facts}
    items: list[Row] = []
    for service in services:
        own = [answer for answer in answers if answer["service_id"] == service["service_id"]]
        keys = dict.fromkeys(answer["enrichment_key"] for answer in own if answer["enrichment_key"] in known)
        shown = ("criterion_id", "prompt", "value", "points", "source", "rationale")
        items.append(
            {
                **service,
                "answers": [{key: answer[key] for key in shown} for answer in own],
                "facts": [{"key": key, "value": known[key]} for key in keys],  # the research behind the answers
            }
        )
    return items


async def proposals_if_applied(database: Any, agreement_id: str, run: Row) -> list[Row]:
    """The list of services as it would be if the run were applied, worked out in code. Nothing is written: this is
    an A/B test (specs/073-no-approval/spec.md). The same planning as an apply decides what a person's choices keep."""
    criteria, services, thresholds, rows = await read_to_apply(database, run)
    stored, new, final, _ = plan_apply(criteria, rows)
    scores = score(criteria, final, services, thresholds)
    held, floor, shown, why, facts = await database.batch(
        [
            database.prepare(
                "SELECT x.service_id FROM agreement_service x JOIN agreement a ON a.id = x.agreement_id"
                " WHERE a.property_id = ?1 AND (a.status = 'ACTIVE' OR a.id = ?2)"
            ).bind(run["property_id"], agreement_id),
            database.prepare(f"SELECT {PROPOSAL_MIN_NEED} AS floor"),
            database.prepare(PROPOSAL_ANSWERS).bind(run["property_id"]),
            database.prepare("SELECT criterion_id, rationale FROM ai_run_answer WHERE ai_run_id = ?").bind(run["id"]),
            database.prepare(LATEST_FACTS).bind(run["property_id"]),
        ]
    )
    taken = {row["service_id"] for row in held["results"]}
    minimum = floor["results"][0]["floor"]
    wanted: list[Row] = [
        {"service_id": service["id"], "name": service["name"], "category": service.get("category"), **{key: scores["services"][service["id"]][key] for key in ("need_score", "confidence")}}
        for service in sorted(services, key=lambda row: (row.get("sort_order") or 0, row["id"]))
        if service["id"] in scores["services"] and service["offered"] and service.get("active", 1) and service["id"] not in taken
        and scores["services"][service["id"]]["recommendation"] != "SKIP"  # as PROPOSED_SERVICES
    ]
    # A service that is scored by its Fit alone has no Need, and is not proposed.
    wanted = sorted((row for row in wanted if row["need_score"] is not None and row["need_score"] >= minimum), key=lambda row: (-row["need_score"], -(row["confidence"] or 0)))
    reasons = {row["criterion_id"]: row["rationale"] for row in why["results"]}
    now: dict[str, Row] = {row["criterion_id"]: row for row in shown["results"]}
    answers: list[Row] = []
    for criterion in sorted(criteria, key=lambda row: (row.get("sort_order") or 0, row["id"])):
        key = criterion["id"]
        if criterion["section"] != "NEED" or not criterion.get("active", 1) or not criterion.get("scored", 1) or key not in final:
            continue
        if key in new and (key not in stored or stored[key] != new[key][0] or key not in now):
            own: Row = {"value": new[key][0], "points": new[key][1], "source": "AI", "rationale": reasons.get(key)}
        else:
            own = now[key]
        shown = {**own, "criterion_id": key, "prompt": criterion["prompt"], "enrichment_key": criterion.get("enrichment_key")}
        answers += [{**shown, "service_id": service_id} for service_id in linked(criterion)]  # under each service it is about
    known = {row["key"]: row["value"] for row in facts["results"]}
    if run["input_run_id"]:
        # The real send accepts the research facts first, so the test shows them, except where a person decided.
        offered = await database.prepare("SELECT id, key, value FROM ai_run_fact WHERE ai_run_id = ? AND decision = 'PROPOSED'").bind(run["input_run_id"]).all()
        mine = await database.prepare(OWN_FACTS).bind(run["property_id"]).all()
        gone = await database.prepare("SELECT key FROM fact_cleared WHERE property_id = ?").bind(run["property_id"]).all()
        decided = {row["key"] for row in [*mine["results"], *gone["results"]]}
        accepted = set(undisputed(offered["results"]))
        known.update({row["key"]: row["value"] for row in offered["results"] if row["id"] in accepted and row["key"] not in decided})
    return proposal_items(wanted, answers, [{"key": key, "value": value} for key, value in known.items()])


@app.get("/api/v1/companies/{company_id}/proposals", response_model=contract.Proposals)
@action(READ)
async def list_proposals(request: Request, company_id: str, property_id: ForProperty = None) -> JSONResponse:
    """The services worth proposing for one property of the company, by its own scores (specs/126-properties/spec.md)."""
    try:
        _, own = await property_of(db(request), company_id, property_id)
        found = await proposals_of(db(request), company_id, own)
    except BadBody as e:
        return failed(request, "read_proposals", e)
    except Exception as e:
        return failed(request, "list_proposals", e)
    return error(request, 404) if found is None else JSONResponse(found)


PROPOSAL_REUSE = 60  # minutes; the fallback for a missing setting proposal.reuse_minutes


def choice_path(chosen: Row) -> str:
    """Where one choice, a run with its test value, stands in agreement.proposals_chosen."""
    return f'$."{chosen["run_id"]}:{int(bool(chosen["test"]))}"'


async def queue_proposals(env: Any, agreement_id: str, fresh: bool = False, chosen: Row | None = None) -> str:
    """Put the proposals job of an agreement on the queue. Never raises. Answers QUEUED; RECENT when a
    job of the agreement was started within proposal.reuse_minutes and no fresh job is asked for; or FAILED.

    The start is recorded on the agreement first (specs/036-proposals-once/spec.md), so a second start
    soon after pays for no model and sends no second email.
    """
    try:
        database = env.DB
        found = await database.prepare("SELECT value FROM setting WHERE key = 'proposal.reuse_minutes'").first()
        minutes = whole_setting(found and found["value"], PROPOSAL_REUSE)
        window = f"-{minutes} minutes"
        # A start that names a run has a record of its own: it is held only against a start of the same run and
        # test value, and never holds back the job of a completed agreement (specs/073-no-approval/spec.md).
        path = choice_path(chosen) if chosen else None
        moment = now_ms()
        # proposals_chosen holds the moment of each choice's last start, as JSON, so one choice never frees another.
        chosen_sql = (
            "UPDATE agreement SET proposals_chosen = json_set(COALESCE(proposals_chosen, '{}'), ?1, ?2), proposals_chosen_at = ?2"
            " WHERE id = ?3 AND (?4 = 1 OR json_extract(COALESCE(proposals_chosen, '{}'), ?1) IS NULL"
            " OR julianday(json_extract(proposals_chosen, ?1)) <= julianday('now', ?5)) RETURNING id"
        )
        # One statement, so of two starts at the same moment only one gets the agreement.
        sql = (
            f"UPDATE agreement SET proposals_started_at = {NOW_MS} WHERE id = ? AND (? = 1 OR proposals_started_at IS NULL"
            " OR proposals_started_at <= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)) RETURNING proposals_started_at"
        )
        # What the record held, to put back when no job can be queued.
        read = "SELECT proposals_started_at, json_extract(proposals_chosen, ?) AS choice FROM agreement WHERE id = ?"
        before = await database.prepare(read).bind(path or "$", agreement_id).first()
        if chosen:
            statement = database.prepare(chosen_sql).bind(path, moment, agreement_id, 1 if fresh else 0, window)
        else:
            statement = database.prepare(sql).bind(agreement_id, 1 if fresh else 0, window)
        claimed = await statement.first()
        if not claimed:
            proposal_log(agreement_id, "recent", f"a job was started in the last {minutes} minutes, so none is started")
            return "RECENT"
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_proposals", "agreement_id": agreement_id, "step": "record_start", "error": type(e).__name__}))
        return "FAILED"
    try:
        # at says which start this is, so a delivery that comes a second time is told from a new start.
        message: Row = {"proposal_agreement_id": agreement_id, "fresh": fresh, "at": moment}
        if chosen:
            message.update(chosen_run_id=chosen["run_id"], test=bool(chosen["test"]), by=chosen["by"])
        await env.RUNS.send(message)
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_proposals", "agreement_id": agreement_id, "step": "queue", "error": type(e).__name__}))
        try:
            # No job was started, so the next start must not be refused.
            # Only while the record still holds this start: an earlier or later start keeps its own.
            if chosen:
                earlier = before and before["choice"]
                restore = "json_set(proposals_chosen, ?1, ?2)" if earlier else "json_remove(proposals_chosen, ?1, ?2)"
                sql = f"UPDATE agreement SET proposals_chosen = {restore} WHERE id = ?3 AND json_extract(proposals_chosen, ?1) = ?4"
                await database.prepare(sql).bind(path, earlier or "$.none", agreement_id, moment).run()
            else:
                sql = "UPDATE agreement SET proposals_started_at = ? WHERE id = ? AND proposals_started_at IS ?"
                await database.prepare(sql).bind(before and before["proposals_started_at"], agreement_id, claimed["proposals_started_at"]).run()
        except Exception as e:
            logger.error(json.dumps({"event": "carmen_proposals", "agreement_id": agreement_id, "step": "clear_start", "error": type(e).__name__}))
        return "FAILED"
    return "QUEUED"


FRESH_OPTION = (
    "A testing option. A second start within the setting proposal.reuse_minutes of the last one is otherwise refused with 409 (the answer"
    " has started_at and finished_at). With true the job starts all the same and sends its email. Without run_id it also uses no earlier run"
    " again, so it pays for new research and scoring. With run_id it uses that run and pays nothing. It sends a real email, except for an"
    " agreement that carries pipeline_test. Default false. With or without it, a job by itself never uses a comparison or any other run that"
    " was asked for: it uses again only a run that a proposals job made."
)
RUN_ID_OPTION = (
    "Use this finished scoring run of the agreement's company, and the research it scored, whatever their age and also from a comparison. No new"
    " run is made, so no model is paid. Naming it selects it: it is applied to the company, its research facts are accepted, and the email is"
    " built from what is then stored; what a person decided stays. It does not wait after other starts, only after one that named the same run"
    " with the same test value. It sends a real email, except for an agreement that carries pipeline_test. 400 for a run of another company,"
    " 409 for a run that is not a finished scoring run."
)
TEST_OPTION = (
    "An A/B test of the run named by run_id, which it needs (400 without it). Nothing on the company is changed and no fact is accepted. The email"
    " is real, except for an agreement that carries pipeline_test: its subject has TEST: and its first line says it is not a proposal to send."
    " It costs nothing. Default false."
)


# The same job a completed one-time agreement starts, for an administrator and for the smoke test.
@app.post("/api/v1/agreements/{agreement_id}/proposals", response_model=contract.Queued, status_code=202)
@action(MANAGE)
async def start_proposals(
    request: Request,
    agreement_id: str,
    fresh: bool = Query(False, description=FRESH_OPTION),
    run_id: str | None = Query(None, description=RUN_ID_OPTION),
    test: bool = Query(False, description=TEST_OPTION),
) -> JSONResponse:
    """Start the proposals job of an agreement: research, scoring, and one email with the services worth proposing. Without run_id it uses
    real models, which cost money. It sends a real email, in the preview as in production. Only an agreement that carries pipeline_test
    uses the stub and sends nothing."""
    if (test and not run_id) or run_id == "":
        return error(request, 400)
    try:
        found = await db(request).prepare(f"SELECT {OF_PROPERTY.format('a')} FROM agreement a WHERE a.id = ?").bind(agreement_id).first()
        run = await db(request).prepare(f"SELECT {OF_PROPERTY.format('r')}, r.kind, r.status FROM ai_run r WHERE r.id = ?").bind(run_id).first() if run_id else None
    except Exception as e:
        return failed(request, "load_agreement", e)
    if not found:
        return error(request, 404)
    if run_id and (not run or run["company_id"] != found["company_id"]):
        return error(request, 400)
    if run and (run["kind"] != "SCORING" or run["status"] != "SUCCEEDED"):
        return error(request, 409)
    chosen: Row | None = {"run_id": run_id, "test": test, "by": request.state.identity["id"]} if run_id else None
    outcome = await queue_proposals(request.scope["env"], agreement_id, fresh, chosen)
    if outcome == "RECENT":
        # When the job was started, and when its email was stored: none yet means it is still working.
        started: Row | None = None
        try:
            column, kind = ("json_extract(a.proposals_chosen, ?2)", "CHOSEN_PROPOSALS") if chosen else ("a.proposals_started_at", "SERVICE_PROPOSALS")
            sql = (
                f"SELECT {column} AS started_at, (SELECT max(n.created_at) FROM notification n"
                f" WHERE n.agreement_id = a.id AND n.kind = '{kind}' AND julianday(n.created_at) >= julianday({column}) - 1.0 / 86400) AS finished_at"
                " FROM agreement a WHERE a.id = ?1"
            )
            values = (agreement_id, choice_path(chosen)) if chosen else (agreement_id,)
            started = await db(request).prepare(sql).bind(*values).first()
        except Exception as e:
            log_error(request, "load_proposals_start", e)
        times = {"started_at": started["started_at"] if started else None, "finished_at": started["finished_at"] if started else None}
        return JSONResponse({"ok": False, "error": "CONFLICT", "request_id": request.state.request_id, **times}, status_code=409)
    if outcome != "QUEUED":
        return error(request, 500)
    return JSONResponse({"queued": True}, status_code=202)


NOW_MS = "strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"  # two starts in the same second are still two
PROPOSALS_MINUTES = 16  # longer than a queue delivery may run


class BudgetWait(Exception):
    """The job's next run may not start now: today's AI budget or auto_run.daily_cap has no room, or auto_run.switch is
    OFF (specs/125-run-rules/spec.md, FR-013). The job waits, and the scheduler queues it again."""


class Screened(Exception):
    """A screening rule blocks paid research of the company's property (specs/125-run-rules/spec.md, FR-011)."""


BUDGET_FAILURE = "Not run: daily budget reached"
# The property whose run this is, and the policy of automatic runs. Binds: the property, the switch's key.
RUN_PROPERTY = "SELECT p.id, p.domain, p.stage, (SELECT value FROM setting WHERE key = ?2) AS switch FROM property p WHERE p.id = ?1"


async def proposal_run(
    env: Any, company_id: str, property_id: str, kind: str, model: Row, input_run_id: str | None, most_seconds: int, start: str | None, also: float = 0.0
) -> Row:
    """Carry out one run inside the job, and return it as it was stored. also is what the run commits after it: the
    scoring of research. Raises BudgetWait, and makes no run, when auto_run.switch is OFF or today's AI budget or cap has no
    room for both, and Screened when a RESEARCH rule blocks the property. The stub is exempt from all of them."""
    database = env.DB
    found = await database.prepare(RUN_PROPERTY).bind(property_id, budget.SWITCH).first()
    property_: Row = dict(found) if found else {}
    if model["provider"] != "STUB":
        rule = screening.blocking("RESEARCH", {"DOMAIN": property_.get("domain"), "PROPERTY_STAGE": property_.get("stage")}, await screens.rules(database, "RESEARCH"))
        if rule:
            raise Screened(f"the screening rule {rule['id']} blocks research of {property_.get('domain') or 'the property'}")
        if kind == "RESEARCH" and property_.get("switch") == "OFF":
            raise BudgetWait(f"{kind}: auto_run.switch is OFF")
        cost = await budget.estimate_of(database, model["id"], kind) + also
        if not await budget.has_room(database, cost) or (kind == "RESEARCH" and not await budget.cap_room(database, 1)):
            await budget.reached(env)  # never raises
            raise BudgetWait(f"{kind}: today's AI budget or auto_run.daily_cap has no room")
    run: Row = {
        "id": str(uuid.uuid4()),
        "property_id": property_.get("id"),
        "run_trigger": "AGREEMENT_COMPLETED",  # the mark that lets a later job use this run again (recent_run)
        "kind": kind,
        "ai_model_id": model["id"],
        "model_id_used": model["model_id"],
        "input_run_id": input_run_id,
        "proposals_start": start,  # the start it was made for: a fresh job uses only its own
        "created_at": now_ms(),  # a run's moment orders the results (apply_scoring)
    }
    await insert(env.DB, "ai_run", run).run()
    await process_run(env, run["id"], most_seconds)  # never raises: a failure is on the run
    # Another start took the room between the check above and the claim, and the run was held. The job waits as a
    # whole, so the run is ended: started again by itself, it would pay for research that no job uses.
    ended = "UPDATE ai_run SET status = 'FAILED', error = ?, finished_at = ? WHERE id = ? AND status = 'HELD' RETURNING id"
    if await env.DB.prepare(ended).bind(BUDGET_FAILURE, now_ms(), run["id"]).first():
        raise BudgetWait(kind)
    return await env.DB.prepare(f"{RUN_SELECT} WHERE r.id = ?").bind(run["id"]).first()


# The time all the runs of one job share: a queue delivery ends after 15 minutes, and the rest is for applying the scores and
# sending the email. No count limits the models a job tries; this time does.
JOB_SECONDS = 720
SCORING_SECONDS = 180  # of that time, what research leaves for scoring
SHORTEST_TRY = 60  # with less time than this left, no further model is tried


async def first_success(
    env: Any,
    agreement_id: str,
    company_id: str,
    property_id: str,
    kind: str,
    models: list[Row],
    runs: list[Row],
    ends: float,
    input_run_id: str | None = None,
    start: str | None = None,
    also: float = 0.0,
) -> Row | None:
    """Try the models in order until a run succeeds. Each try is a run of its own, with its own model,
    so runs stay comparable per model. Every run is logged and added to runs. ends is the moment, on
    time.monotonic, by which the job's runs must be over."""
    for model in models:
        left = int(ends - time.monotonic())
        if left < SHORTEST_TRY:
            proposal_log(agreement_id, "out_of_time", f"{kind}: {left} seconds left, so {model['label']} and any after it were not tried")
            return None
        run = await proposal_run(env, company_id, property_id, kind, model, input_run_id, left, start, also)
        runs.append(run)
        proposal_log(agreement_id, "run", f"{kind} with {run['model_label']}: {run['status']} {run['error'] or ''}")
        if run["status"] == "SUCCEEDED":
            return run
    return None


async def recent_run(
    database: Any, property_id: str, kind: str, models: list[Row], minutes: int, input_run_id: str | None = None, own: str | None = None
) -> Row | None:
    """The newest run that a proposals job made for the property, with one of the models, and finished in
    the last minutes, or None. Never a run that was asked for: that one may be a comparison
    (specs/075-proposals-own-runs/spec.md). An empty requested_by does not tell them apart. A
    scoring run must have read the given research run. Such a run is used again and marked reused,
    so a job that is started twice, or delivered twice by the queue, pays once."""
    if minutes <= 0 or not models:
        return None
    # The ids are one JSON value: a statement takes at most 100 bound values, and the catalog has no limit.
    sql = (
        f"{RUN_SELECT} WHERE r.property_id = ? AND r.run_trigger = 'AGREEMENT_COMPLETED' AND r.kind = ? AND r.status = 'SUCCEEDED' AND r.ai_model_id IN (SELECT value FROM json_each(?))"
        " AND r.finished_at > strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?) AND (? IS NULL OR r.input_run_id = ?) AND (? IS NULL OR r.proposals_start = ?)"
        " ORDER BY r.finished_at DESC, r.id LIMIT 1"
    )
    ids = json.dumps([model["id"] for model in models])
    row = await database.prepare(sql).bind(property_id, kind, ids, f"-{minutes} minutes", input_run_id, input_run_id, own, own).first()
    return {**row, "reused": True} if row else None


async def fresh_scores(
    env: Any, agreement_id: str, company_id: str, property_id: str | None, settings: dict[str, str], stub: bool, fresh: bool = False, start: str | None = None
) -> tuple[str | None, list[Row], bool]:
    """Research one property of the company, score it, accept the research facts, and apply the scores. Returns why it failed, in words
    that are safe to show, or None; every run that was made or used again; and whether another applied result is kept, so
    that the stored scores are not these runs' alone. When a run fails, the next model
    that can do the part is tried, and the failure stays on its own run.

    A run that one of the job's models finished within proposal.reuse_minutes is used again, unless
    the job is a fresh one (specs/036-proposals-once/spec.md).

    The models are the real ones, in every environment. stub is for an agreement that the pipeline
    created, which pays nothing (specs/074-prev-like-prod/spec.md).
    """
    database = env.DB
    runs: list[Row] = []
    if not property_id:
        return "The agreement names no property, so there is nothing to research", runs, False
    ends = time.monotonic() + JOB_SECONDS
    if not stub:
        researchers = await scoring_order(database, settings.get("ai.default_research_model", ""), "can_research")
        scorers = await scoring_order(database, settings.get("ai.default_scoring_model", ""), "can_score")
    else:
        found = await database.prepare("SELECT * FROM ai_model WHERE provider = 'STUB' ORDER BY sort_order LIMIT 1").all()
        researchers = scorers = cast(list[Row], found["results"])
    # A fresh job uses no earlier run, only what an earlier delivery of its own start made.
    own = start if fresh else None
    minutes = (10**5 if own else 0) if fresh else whole_setting(settings.get("proposal.reuse_minutes"), PROPOSAL_REUSE)
    research = await recent_run(database, property_id, "RESEARCH", researchers, minutes, own=own)
    scoring = await recent_run(database, property_id, "SCORING", scorers, minutes, research["id"], own) if research else None
    for run in (research, scoring):
        if run:
            runs.append(run)
            proposal_log(agreement_id, "reused", f"{run['kind']} with {run['model_label']}, finished {run['finished_at']}")
    # Research commits its scoring too, which then always finishes (specs/123-daily-ai-budget/spec.md).
    scoring_cost = await budget.estimate_of(database, scorers[0]["id"], "SCORING") if scorers and not scoring else 0.0
    research = research or await first_success(env, agreement_id, company_id, property_id, "RESEARCH", researchers, runs, ends - SCORING_SECONDS, start=start, also=scoring_cost)
    if not research:
        return "No model could do the research", runs, False
    scoring = scoring or await first_success(env, agreement_id, company_id, property_id, "SCORING", scorers, runs, ends, research["id"], start)
    if not scoring:
        return "No model could do the scoring", runs, False
    if scoring.get("reused") and scoring["applied_at"]:
        # Applied already. When another result was applied after it, the list is not this run's, and the email says so.
        sql = "SELECT 1 AS found FROM ai_run WHERE property_id = ? AND id <> ? AND julianday(applied_at) > julianday(?) LIMIT 1"
        since = await database.prepare(sql).bind(property_id, scoring["id"], scoring["applied_at"]).first()
        return None, runs, bool(since)
    try:
        accept = await research_acceptance(database, research)
        # The job's apply is automatic: an older result never replaces a newer one, or a person's later decision.
        _, _, skipped = await apply_scoring(job_request(env, "proposals"), scoring, also=accept)
        if skipped in SKIPS:
            await record_skip(env, scoring, skipped)
            # The facts are accepted all the same: their time keeps them behind newer ones.
            await database.batch([*accept(), move_score_mark(database, company_id)])  # never empty: the mark moves
            return None, runs, True
    except Exception as e:
        cause = e.cause if isinstance(e, StepFailed) else e
        step = e.step if isinstance(e, StepFailed) else "accept_facts"
        logger.error(json.dumps({"event": "carmen_error", "step": step, "error": type(cause).__name__, "description": str(cause), "agreement_id": agreement_id}))
        return "The new scores could not be stored", runs, False
    return None, runs, False


async def research_acceptance(database: Any, research: Row) -> Callable[[], list[Any]]:
    """The statements, made when asked for, that accept the facts of a research run."""
    sql = "SELECT id, key, value, decision, kept_reason FROM ai_run_fact WHERE ai_run_id = ?"
    found = await database.prepare(sql).bind(research["id"]).all()
    usable = set(undisputed(found["results"]))
    ids = [row["id"] for row in found["results"] if row["id"] in usable and row["decision"] == "PROPOSED" and not row["kept_reason"]]
    if not ids:
        return lambda: []
    return lambda: [*accept_statements(database, research["property_id"], ids), fact_differences_entry(database, research)]


async def chosen_job(env: Any, agreement: Row, recipient: str, run_id: str, test: bool, by: str | None, chosen_at: str) -> None:
    """The proposals email of a scoring run that a person chose. With test it changes nothing. Pays no model."""
    database, agreement_id, company_id = env.DB, agreement["id"], agreement["company_id"]
    run = await database.prepare(f"{RUN_SELECT} WHERE r.id = ?").bind(run_id).first()
    if not run or run["company_id"] != company_id or run["kind"] != "SCORING" or run["status"] != "SUCCEEDED":
        return proposal_log(agreement_id, "skipped", f"the chosen run {run_id} is not a finished scoring run of the company")
    tag = f"(from {run['model_label']}, {run['finished_at']})"
    # A message delivered again finds its own email, and does nothing twice.
    start = f"{chosen_at} {run_id} {int(test)}"
    sql = "SELECT 1 AS found FROM notification WHERE agreement_id = ? AND kind = 'CHOSEN_PROPOSALS' AND start_at = ?"
    if await database.prepare(sql).bind(agreement_id, start).first():
        return proposal_log(agreement_id, "skipped", "the email of this start is stored")
    research = await database.prepare(f"{RUN_SELECT} WHERE r.id = ?").bind(run["input_run_id"]).first() if run["input_run_id"] else None
    runs = [{**used, "reused": True} for used in (research, run) if used]
    note = ""
    planned: list[Row] | None = None
    if test:
        planned = await proposals_if_applied(database, agreement_id, run)
        note = "This is a test, not a proposal to send. Nothing on the company was changed."
    else:
        request = job_request(env, "proposals")
        request.state.identity["id"] = by  # the person who chose it applies it
        try:
            accept = await research_acceptance(database, research) if research else None
            # Not when a person has applied a result since this choice was made: this start's own apply, delivered
            # again, or a later decision, which a message delivered again must not undo.
            skipped = (await apply_scoring(request, run, manual=True, also=accept, unless_since=chosen_at))[2]
            if skipped:
                own = "SELECT 1 AS found FROM ai_run WHERE id = ? AND julianday(applied_at) >= julianday(?)"
                if not await database.prepare(own).bind(run_id, chosen_at).first():  # not this start's own apply
                    note = "Another result has been applied to the company and is kept. This list comes from the scores that are stored."
        except StepFailed as e:
            logger.error(json.dumps({"event": "carmen_error", "step": e.step, "error": type(e.cause).__name__, "description": str(e.cause), "agreement_id": agreement_id, "run_id": run_id}))
            note = "The chosen result could not be applied, so this list comes from the scores that are stored."
    if planned is None:
        stored_list = await proposals_of(database, company_id, run["property_id"], agreement_id)
        if stored_list is None:
            return proposal_log(agreement_id, "skipped", "the company is gone")
        planned = cast(list[Row], stored_list["items"])
    items = planned
    await send_proposals(env, agreement, recipient, runs, items, note, start, "CHOSEN_PROPOSALS", f"{'TEST: ' if test else ''}", f" {tag}")


async def send_proposals(
    env: Any, agreement: Row, recipient: str, runs: list[Row], items: list[Row], note: str, start: str | None, kind: str, before: str = "", after: str = ""
) -> None:
    subject, body = notify.render(
        "proposals",
        company=str(agreement["company_name"]),
        title=str(agreement["title"] or agreement["type"]),
        note=notify.block([note, "", ""]) if note else "",  # its own paragraph, when there is one
        runs=notify.run_lines(runs),
        sections=notify.proposal_sections(items) or notify.NO_PROPOSALS,
    )
    provider = notify.PROVIDERS["STUB"] if agreement["pipeline_test"] else notify.provider(getattr(env, "EMAIL_PROVIDER", None))
    stored = await notification(env, provider, kind, recipient, f"{before}{subject}{after}", body, agreement["id"], start=start)
    proposal_log(agreement["id"], "finished", f"{len(runs)} runs, {len(items)} services, email {stored['status'] if stored else 'already recorded'}")


async def process_proposals(
    env: Any, agreement_id: str, fresh: bool = False, chosen: Row | None = None, at: str | None = None, redelivered: bool = False
) -> None:
    """The proposals job of one agreement: fresh research and scoring, then one email with the other
    services worth proposing. Never raises. With real, a person asked for the default models and real
    email, whatever the environment says. With fresh, a person asked for a job that uses no earlier
    run again; at is the moment of that start. A job that the queue delivers a second time sends no
    second email, and uses again what its first delivery made. One delivery at a time works on a start
    (specs/078-audit6-patterns/spec.md)."""
    # A fresh or a chosen start is carried out once. Any other job of the agreement may run again later.
    moment = str((chosen.get("at") if chosen else at) or now_ms())
    key = f"proposals:{agreement_id}" + (f":{chosen['run_id']}:{int(bool(chosen['test']))}:{moment}" if chosen else f":{moment}" if fresh else "")
    mine = ""
    try:
        database = env.DB
        sql = (
            "SELECT a.id, a.title, a.type, p.company_id, a.proposals_started_at, a.pipeline_test, c.name AS company_name,"
            # The agreement's property is researched.
            " a.property_id FROM agreement a JOIN property p ON p.id = a.property_id JOIN company c ON c.id = p.company_id WHERE a.id = ?"
        )
        agreement = await database.prepare(sql).bind(agreement_id).first()
        if not agreement:
            return proposal_log(agreement_id, "skipped", "no such agreement")
        found = await database.prepare("SELECT key, value FROM setting WHERE key IN ('digest.recipient', 'proposal.reuse_minutes') OR key LIKE 'ai.default_%'").all()
        settings: dict[str, str] = {row["key"]: row["value"] for row in found["results"]}
        recipient = settings.get("digest.recipient", "")
        if not recipient:
            return proposal_log(agreement_id, "skipped", "the setting digest.recipient is missing, so nothing is sent")

        outcome, claimed = await claim_job(database, key, moment, PROPOSALS_MINUTES, once=bool(chosen) or fresh, redelivered=redelivered)
        if outcome in ("BUSY", "DONE"):
            return proposal_log(agreement_id, "skipped", "another delivery works on it" if outcome == "BUSY" else "this start was carried out")
        mine = claimed

        if chosen:
            return await chosen_job(env, agreement, recipient, chosen["run_id"], bool(chosen["test"]), chosen.get("by"), moment)

        # The job is under way, so it is no longer waiting to be queued (the scheduler's queue_due_proposals).
        await database.prepare("UPDATE agreement SET proposals_due_at = NULL WHERE id = ?").bind(agreement_id).run()

        # A fresh job is its own start, any other belongs to the last start of the agreement.
        started = moment if fresh else agreement["proposals_started_at"]
        if started:
            sql = "SELECT created_at FROM notification WHERE agreement_id = ? AND kind = 'SERVICE_PROPOSALS' AND start_at = ? LIMIT 1"
            sent = await database.prepare(sql).bind(agreement_id, started).first()
            if sent:
                return proposal_log(agreement_id, "skipped", f"the email of this start was stored at {sent['created_at']}")

        pipeline = bool(agreement["pipeline_test"])
        # The mark that queues this job is cleared above, so a failure here must not end it: the email goes out from the
        # stored scores. Keeping the mark instead would pay for research again every hour.
        try:
            problem, runs, kept_newer = await fresh_scores(env, agreement_id, agreement["company_id"], agreement["property_id"], settings, pipeline, fresh, started)
        except BudgetWait as e:
            # The job waits for a day with room: the scheduler queues it again (queue_due_proposals), and no email is sent now.
            await database.prepare(f"UPDATE agreement SET proposals_due_at = {NOW_MS} WHERE id = ?").bind(agreement_id).run()
            return proposal_log(agreement_id, "waits", f"its {e} run waits")
        except Exception as e:
            proposal_log(agreement_id, "fresh_scores", f"company {agreement['company_id']}: {type(e).__name__}: {e}"[:300])
            problem, runs, kept_newer = "The research and scoring could not be finished", list[Row](), False
        proposals = await proposals_of(database, agreement["company_id"], agreement["property_id"], agreement_id)
        if proposals is None:
            return proposal_log(agreement_id, "skipped", "the company is gone")
        note = ""
        if problem:
            proposal_log(agreement_id, "not_fresh", problem)
            age = f"This list comes from the scores of {proposals['scored_at']}." if proposals["scored_at"] else "No earlier scores are stored."
            note = f"Fresh research and scoring failed. {problem}. {age}"
        elif kept_newer:
            note = "Another result has been applied to the company and is kept. This list comes from the scores that are stored, not only from the runs below."
        # The record of the email holds the start, so a start never sends two.
        await send_proposals(env, agreement, recipient, runs, proposals["items"], note, started, "SERVICE_PROPOSALS")
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_proposals", "agreement_id": agreement_id, "step": "error", "error": type(e).__name__, "detail": str(e)[:300]}))
    finally:
        if mine:
            try:
                await finish_job(env.DB, key, mine)
            except Exception as e:
                logger.error(json.dumps({"event": "carmen_proposals", "agreement_id": agreement_id, "step": "finish_claim", "error": type(e).__name__, "detail": str(e)[:300]}))
