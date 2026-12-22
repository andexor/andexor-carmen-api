# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""AI runs: starting them, doing the work on the queue, and reading and applying them.
See specs/009-ai-runs/spec.md.
"""

import asyncio
import json
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, cast

from fastapi import Query, Request
from fastapi.responses import JSONResponse

import ai
import budget
import contract
import models
import pages as site
import screening
import screens
from contract import Items, Page, takes
from core import (
    read_page,
    Cursor,
    CHECKER_FACTS,
    LATEST_FACTS,
    OWN_FACTS,
    MOVED,
    FIRST_SERVICE,
    RUBRIC_FROM,
    RUBRIC_SERVICES,
    RUBRIC_ORDER,
    StepFailed,
    answer_subject,
    app,
    audit,
    db,
    error,
    failed,
    insert,
    job_request,
    log_error,
    logger,
    move_score_mark,
    named_property,
    page,
    reread,
    screened,
    still_proposed,
    update,
    with_links,
)
from budget import RUN_COST
from evidence import stated
from records import BadBody, RUN_FIELDS, clean, id_list, whole_setting
from roles import READ, WRITE, action
from scores import COMPANY_ANSWERS, SCORED_COMPANY, SCORED_PROPERTIES, SCORE_TRIES, answers_by_property, load_rubric, read_for_scoring, score_writes, scores_body, scores_moved
from scoring import Row, fact_answer, from_fact, measured, points, score, score_company, in_use as scoring_in_use

# ---- AI runs: starting them ----------------------------------------------------------------------

# A request only records the runs and puts them on the RUNS queue. The work is done by process_run,
# called from the queue handler in worker.py: work started after a response is cut off at about
# 30 seconds, and research can take longer (discovery D2).

# What a run said about each question, for a person to read: its answers, and the questions it left unknown with a
# note, which have no value. Applying a run and the statistics read ai_run_answer alone.
RUN_ANSWERS = (
    "(SELECT ai_run_id, criterion_id, value, points, probability, rationale, basis, research_value, kept_reason, kept_value,"
    " NULL AS reason, NULL AS leaning, NULL AS leaning_probability, evidence, evidence_needed, question FROM ai_run_answer"
    " UNION ALL SELECT ai_run_id, criterion_id, NULL, NULL, NULL, note, NULL, NULL, NULL, NULL, reason, leaning, leaning_probability,"
    " evidence, evidence_needed, question FROM ai_run_unknown)"
)
DETAIL_COLUMNS = ("basis", "research_value", "kept_reason", "kept_value", "reason", "leaning", "leaning_probability", "evidence", "evidence_needed", "question")


BASIS_WORDS = (("STRONG", "on strong evidence"), ("WEAK", "on weak evidence"), ("FACT", "from facts"), ("NOT_RATED", "with evidence not rated"))
# The numbers of a scoring run, by what became of each question. They are counted from the stored rows, so they cannot
# disagree with them. (name, table, column, code)
RUN_COUNTS = (
    ("answers_strong", "ai_run_answer", "basis", "STRONG"),
    ("answers_weak", "ai_run_answer", "basis", "WEAK"),
    ("answers_fact", "ai_run_answer", "basis", "FACT"),
    ("answers_not_rated", "ai_run_answer", "basis", "NOT_RATED"),
    ("unknown_weak", "ai_run_unknown", "reason", "WEAK_EVIDENCE"),
    ("unknown_not_sure", "ai_run_unknown", "reason", "NOT_SURE"),
    ("unknown_no_evidence", "ai_run_unknown", "reason", "NO_EVIDENCE"),
)
RUN_COUNT_COLUMNS = "".join(f" (SELECT COUNT(*) FROM {table} n WHERE n.ai_run_id = r.id AND n.{column} = '{code}') AS {name}," for name, table, column, code in RUN_COUNTS)


# The company of a run's property, beside the run's columns: a run is a property's (specs/126-properties/spec.md).
RUN_COMPANY_ID = "(SELECT x.company_id FROM property x WHERE x.id = r.property_id) AS company_id"


RUN_SELECT = (
    f"SELECT{RUN_COUNT_COLUMNS} {RUN_COST} AS cost_usd, r.id, {RUN_COMPANY_ID}, r.kind, r.ai_model_id, m.label AS model_label, m.provider, r.model_id_used,"
    " r.input_run_id, r.status, r.fit_score, r.need_score, r.confidence, r.recommendation, r.lead_service_id,"
    # The service whose scores are the run's, by the name it has now (specs/110-service-scores/spec.md).
    " (SELECT name FROM service WHERE id = r.lead_service_id) AS lead_service_name, r.input_tokens,"
    " r.output_tokens, r.search_count, r.duration_ms, r.model_ms, r.user_rating, r.user_note, r.applied_at,"
    " r.requested_by, r.run_trigger, r.property_id, r.proposals_start, r.auto_apply, r.applied_manually, r.applied_by, r.apply_skipped, r.error, r.created_at, r.started_at, r.finished_at, r.held_at, r.sites_checked_at"
    " FROM ai_run r JOIN ai_model m ON m.id = r.ai_model_id"
)


RUN_FACT_COLUMNS = "id, key, value, source_url, notes, decision, kept_reason, kept_value"


def now_ms() -> str:
    """The current moment in UTC with milliseconds, as a run's started_at and finished_at are stored."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


MAX_IDS = 20  # the most ids one request may name; D1 takes at most 100 bound values in a statement


async def usable_models(database: Any, model_ids: list[str], capability: str) -> list[Row] | None:
    """The models, in the order given, or None unless every one exists, is enabled, has the
    capability (can_research or can_score), and belongs to a provider that has an adapter."""
    if not model_ids or len(model_ids) > MAX_IDS:
        return None
    marks = ", ".join("?" * len(model_ids))
    found = await database.prepare(f"SELECT * FROM ai_model WHERE id IN ({marks})").bind(*model_ids).all()
    by_id = {row["id"]: row for row in found["results"]}
    models = [by_id.get(model_id) for model_id in model_ids]
    for model in models:
        if model is None or not model["active"] or not model[capability] or ai.model_problem(model):
            return None
    return cast(list[Row], models)


async def scoring_order(database: Any, default_id: str, capability: str) -> list[Row]:
    """Every enabled model that can do a part (can_research or can_score): the default first, then the
    others in catalog order. For scoring, the models that only score come before all that also
    research, the default among them. The stub is never one of them."""
    first = "can_research, " if capability == "can_score" else ""
    sql = f"SELECT * FROM ai_model WHERE active = 1 AND {capability} = 1 ORDER BY {first}id = ? DESC, sort_order, id"
    found = await database.prepare(sql).bind(default_id).all()
    return [model for model in found["results"] if not ai.model_problem(model) and model["provider"] != "STUB"]


async def automatic_scorers(database: Any) -> tuple[Row | None, Row | None]:
    """(the model that scores real research by itself, the stub that scores the stub's research). The stub
    is never mixed with a real model, so a test that uses it pays nothing (specs/073-no-approval/spec.md)."""
    found = await database.prepare("SELECT value FROM setting WHERE key = 'ai.default_scoring_model'").first()
    real = await scoring_order(database, found["value"] if found else "", "can_score")
    sql = "SELECT * FROM ai_model WHERE provider = 'STUB' AND active = 1 AND can_score = 1 ORDER BY sort_order, id LIMIT 1"
    stub = await database.prepare(sql).first()
    return (real[0] if real else None), (stub or None)


def wants_apply(body: dict[str, Any]) -> bool:
    given = body.get("apply", True)
    if given is not None and not isinstance(given, bool):
        raise BadBody("apply is true or false")
    return given is not False


# The company of a run that a caller asks for, with the property the run is of: the one named (?2), else the primary
# one. The screening rules read its domain and stage. Binds: the company, and the property named or None.
RUN_COMPANY = (
    "SELECT c.id, p.id AS property_id, p.domain, p.stage, p.kind FROM company c"
    " LEFT JOIN property p ON p.company_id = c.id AND (p.id = ?2 OR (?2 IS NULL AND p.is_primary = 1)) WHERE c.id = ?1"
)


# What a run reads of its company: the company, with the website and the domain of the run's property
# (specs/126-properties/spec.md).
RUN_SUBJECT = (
    "SELECT c.*, p.website AS website, p.domain AS domain, p.ownership AS property_ownership FROM ai_run r"
    " JOIN property p ON p.id = r.property_id JOIN company c ON c.id = p.company_id WHERE r.id = ?"
)


def run_property_problem(request: Request, company: Row | None, body: dict[str, Any]) -> JSONResponse | None:
    """The answer for a run that has no property to be of, or None. A run is the run of one property: one that the
    body names (property_id) must be the company's, and a property of kind NO_WEBSITE has no run until it has a website:
    research by the company's name is to be implemented later (specs/126-properties/spec.md, decisions 25 and 28)."""
    if not company:
        return error(request, 404)
    if body.get("property_id") is not None and not company["property_id"]:
        return failed(request, "read_runs", BadBody("property_id names no property of the company"))
    if not company["property_id"] or company["kind"] == "NO_WEBSITE":
        log_error(request, "read_runs", RuntimeError("the property has no website, so there is nothing to research yet"))
        return error(request, 409)
    return None



def screening_rule(company: Row, models: list[Row], rules: list[screening.Rule]) -> screening.Rule | None:
    """The RESEARCH rule that blocks a paid run of the company's property, or None. The stub's runs are exempt, so the
    pipeline stays free (specs/125-run-rules/spec.md, FR-011)."""
    if all(model["provider"] == "STUB" for model in models):
        return None
    return screening.blocking("RESEARCH", {"DOMAIN": company["domain"], "PROPERTY_STAGE": company["stage"]}, rules)


async def over_per_run(request: Request, research_runs: int) -> bool:
    """A service token starts at most auto_run.per_run research runs in one request (FR-013); a person is not held."""
    if request.state.identity["id"] or research_runs <= 1:
        return False
    found = await db(request).prepare("SELECT value FROM setting WHERE key = ?").bind(budget.PER_RUN).first()
    return research_runs > whole_setting(found["value"] if found else None, budget.DEFAULT_PER_RUN, 1)


def trigger_of(request: Request) -> str:
    """What starts a run that a caller asks for (specs/125-run-rules/spec.md, FR-009): MANUAL for a person, SERVICE for a
    service token, which has no user."""
    return "MANUAL" if request.state.identity["id"] else "SERVICE"


def new_run(request: Request, company: Row, kind: str, model: Row, input_run_id: str | None, auto_apply: bool = False) -> Row:
    """A run that a caller asks for, of the property that RUN_COMPANY found."""
    return {
        "id": str(uuid.uuid4()),
        "property_id": company["property_id"],
        "run_trigger": trigger_of(request),
        "kind": kind,
        "ai_model_id": model["id"],
        "model_id_used": model["model_id"],  # kept, so a later change to the model does not rewrite history
        "input_run_id": input_run_id,
        "requested_by": request.state.identity["id"],
        "auto_apply": 1 if auto_apply else 0,
        "created_at": now_ms(),  # with milliseconds: a run's moment orders the results (apply_scoring)
    }


# The runs that did not reach the queue, and the runs that wait for them. Binds: their ids as one JSON list, and the moment.
UNQUEUED = (
    "UPDATE ai_run SET status = 'FAILED', error = 'The run could not be queued', finished_at = ?2"
    " WHERE status = 'QUEUED' AND (id IN (SELECT value FROM json_each(?1)) OR input_run_id IN (SELECT value FROM json_each(?1)))"
)


async def fail_unqueued(database: Any, run_ids: list[str]) -> None:
    """Fail the runs whose message the queue did not take, with the runs that wait for them: they would
    stay QUEUED until the scheduler stops them. A run that was sent before the failure is left to its
    delivery: its work may be under way and paid for."""
    await database.prepare(UNQUEUED).bind(json.dumps(run_ids), now_ms()).run()


async def store_and_queue(request: Request, runs: list[Row], queue_now: list[Row], notes: list[Row] | None = None) -> JSONResponse:
    """Store the runs as QUEUED, put queue_now on the queue, and answer 202 with every run id. A run that a person did
    not start and that does not fit in today's AI budget waits as HELD instead of being queued (specs/123-daily-ai-budget/spec.md)."""
    database = db(request)
    try:
        await database.batch([insert(database, "ai_run", run) for run in runs] + [insert(database, "activity", note) for note in notes or []])
    except Exception as e:
        return failed(request, "insert_runs", e)
    held: list[str] = []
    try:
        for run in queue_now:
            if run["run_trigger"] != "MANUAL" and await budget.hold_if_over(request.scope["env"], run["id"]):
                held.append(run["id"])
    except Exception as e:
        log_error(request, "hold_runs", e)  # the claim of each run checks the budget again
    sent = 0
    to_send = [run for run in queue_now if run["id"] not in held]
    try:
        for run in to_send:
            await request.scope["env"].RUNS.send({"run_id": run["id"]})
            sent += 1
    except Exception as e:
        log_error(request, "queue_runs", e)
        try:
            # Only the runs the queue did not take, and the runs that wait for those (specs/112-first-scores/spec.md).
            await fail_unqueued(database, [run["id"] for run in to_send[sent:]])
        except Exception as inner:
            log_error(request, "fail_unqueued_runs", inner)
        return error(request, 500)
    answer: Row = {"run_ids": [run["id"] for run in runs], "held_run_ids": held, "resume_at": budget.resume_at() if held else None}
    return JSONResponse(answer, status_code=202)


@app.post("/api/v1/companies/{company_id}/runs", response_model=contract.RunIds, status_code=202)
@action(WRITE)
@takes(contract.StartRunsBody)
async def start_runs(request: Request, company_id: str, body: dict[str, Any]) -> JSONResponse:
    """Start research or scoring runs. Research with one model is scored by itself, and its facts and scores are applied to the company
    with no approval. Several models are a comparison, which changes nothing. Real models cost money; the stub costs nothing."""
    kind, input_run_id = body.get("kind"), body.get("input_run_id")
    try:
        apply = wants_apply(body)
        model_ids = id_list(body, "ai_model_ids")
        if kind not in ("RESEARCH", "SCORING") or not model_ids:
            raise BadBody("kind and ai_model_ids are required")
        if input_run_id is not None and (kind != "SCORING" or not isinstance(input_run_id, str)):
            raise BadBody("input_run_id is for a scoring run")
        property_id = named_property(body)
    except BadBody as e:
        return failed(request, "read_runs", e)

    database = db(request)
    try:
        company = await database.prepare(RUN_COMPANY).bind(company_id, property_id).first()
        rules = await screens.rules(database, "RESEARCH")
        models = await usable_models(database, model_ids, "can_research" if kind == "RESEARCH" else "can_score")
        input_ok = True
        if input_run_id is not None:
            # Only a finished research run of the same property can be scored.
            sql = (
                "SELECT m.provider FROM ai_run r JOIN ai_model m ON m.id = r.ai_model_id"
                " WHERE r.id = ? AND r.property_id IS ? AND r.kind = 'RESEARCH' AND r.status = 'SUCCEEDED'"
            )
            source = await database.prepare(sql).bind(input_run_id, company["property_id"] if company else None).first()
            # The stub is never mixed with a real model, in either direction.
            input_ok = bool(source) and all((model["provider"] == "STUB") == (source["provider"] == "STUB") for model in models or [])
        real_scorer, stub_scorer = await automatic_scorers(database) if kind == "RESEARCH" else (None, None)
    except Exception as e:
        return failed(request, "check_runs", e)
    if problem := run_property_problem(request, company, body):
        return problem
    if models is None or not input_ok:
        return error(request, 400)
    if rule := screening_rule(company, models, rules):
        return screened(request, rule)
    try:
        if kind == "RESEARCH" and await over_per_run(request, len(models)):
            raise BadBody(f"a service token starts at most {budget.PER_RUN} research runs in one request")
    except BadBody as e:
        return failed(request, "read_runs", e)
    except Exception as e:
        return failed(request, "read_per_run", e)

    # One model is a result to apply; several are a comparison, which applies nothing.
    auto = apply and len(models) == 1
    if kind == "SCORING" and input_run_id is None and models[0]["provider"] == "STUB":
        auto = False  # canned answers over a company's own facts never replace its answers by themselves
    runs = [new_run(request, company, kind, model, input_run_id, auto) for model in models]
    if kind == "SCORING":
        return await store_and_queue(request, runs, runs)
    # Every research run gets its scoring run now, which waits for it. Only the research is queued.
    scoring: list[Row] = []
    notes: list[Row] = []
    for research, model in zip(runs, models):
        scorer = stub_scorer if model["provider"] == "STUB" else real_scorer
        if scorer:
            scoring.append(new_run(request, company, "SCORING", scorer, research["id"], auto))
        else:
            notes.append(run_entry(research, f"Research by {model['label']} was started. No enabled model can score it, so it will not be scored."))
    return await store_and_queue(request, [*runs, *scoring], runs, notes)


@app.post("/api/v1/companies/{company_id}/runs/research-and-score", response_model=contract.RunIds, status_code=202)
@action(WRITE)
@takes(contract.ResearchAndScoreBody)
async def research_and_score(request: Request, company_id: str, body: dict[str, Any]) -> JSONResponse:
    """Research with one model, then score the research with each model named. With one scoring model, the facts and scores are applied to
    the company with no approval. Several are a comparison, which changes nothing. Real models cost money; the stub costs nothing."""
    research_id = body.get("research_model_id")
    try:
        apply = wants_apply(body)
        scoring_ids = id_list(body, "scoring_model_ids")
        if not isinstance(research_id, str) or not scoring_ids:
            raise BadBody("research_model_id and scoring_model_ids are required")
        property_id = named_property(body)
    except BadBody as e:
        return failed(request, "read_runs", e)

    database = db(request)
    try:
        company = await database.prepare(RUN_COMPANY).bind(company_id, property_id).first()
        rules = await screens.rules(database, "RESEARCH")
        researchers = await usable_models(database, [research_id], "can_research")
        scorers = await usable_models(database, scoring_ids, "can_score")
    except Exception as e:
        return failed(request, "check_runs", e)
    if problem := run_property_problem(request, company, body):
        return problem
    if researchers is None or scorers is None:
        return error(request, 400)
    if len({model["provider"] == "STUB" for model in [*researchers, *scorers]}) > 1:
        return error(request, 400)  # the stub is never mixed with a real model
    if rule := screening_rule(company, researchers, rules):
        return screened(request, rule)

    # Only the research run is queued now. When it succeeds, process_run queues the scoring runs that wait for it.
    auto = apply and len(scorers) == 1
    research = new_run(request, company, "RESEARCH", researchers[0], None, auto)
    scoring = [new_run(request, company, "SCORING", model, research["id"], auto) for model in scorers]
    return await store_and_queue(request, [research, *scoring], [research])


# ---- AI runs: doing the work ---------------------------------------------------------------------

# Called from the queue, with no request. A run records what the model proposed, and a timeline entry that it
# finished. A run with auto_apply then changes the company: research has its facts accepted in the same batch,
# and scoring is applied after its result is stored (specs/073-no-approval/spec.md).


def run_log(run_id: str, step: str, detail: str) -> None:
    logger.info(json.dumps({"event": "carmen_run", "run_id": run_id, "step": step, "detail": detail}))


def run_entry(run: Row, body: str) -> Row:
    return {
        "id": str(uuid.uuid4()),
        "company_id": run["company_id"],
        "kind": "SYSTEM",
        "body": body,
        "created_by": run["requested_by"],
    }


# A fact a run proposed becomes its property's fact only while it is still PROPOSED, and by automation not for a key
# whose delete a person made. It is as old as its run, so research that finishes late does not become current. Each
# rule is in the statements themselves, which one batch holds.
_CLEARED = "EXISTS (SELECT 1 FROM fact_cleared x WHERE x.property_id = ? AND x.key = ai_run_fact.key)"
_MINE = (
    "(SELECT e.value FROM enrichment_fact e WHERE e.property_id = ? AND e.key = ai_run_fact.key AND e.source = 'MANUAL'"
    " ORDER BY julianday(e.observed_at) DESC, julianday(e.created_at) DESC, e.id LIMIT 1)"
)


def accept_statements(database: Any, property_id: str, fact_ids: list[str]) -> list[Any]:
    """The statements that accept these proposed facts of one run, of the property property_id, and record where each
    differs from what a person decided."""
    statements: list[Any] = []
    for fact_id in fact_ids:
        copy = (
            "INSERT INTO enrichment_fact (id, property_id, key, value, source, source_detail, notes, ai_run_id, observed_at)"
            " SELECT ?, r.property_id, ai_run_fact.key, ai_run_fact.value, 'AI', ai_run_fact.source_url, ai_run_fact.notes, r.id, r.created_at"
            " FROM ai_run_fact JOIN ai_run r ON r.id = ai_run_fact.ai_run_id"
            f" WHERE ai_run_fact.id = ? AND ai_run_fact.decision = 'PROPOSED' AND NOT {_CLEARED}"
        )
        mark = (
            f"UPDATE ai_run_fact SET kept_reason = CASE WHEN {_CLEARED} THEN 'CLEARED' WHEN upper({_MINE}) <> upper(value) THEN 'ENTERED' END,"
            f" kept_value = CASE WHEN NOT {_CLEARED} AND upper({_MINE}) <> upper(value) THEN {_MINE} END,"
            f" decision = CASE WHEN {_CLEARED} THEN 'PROPOSED' ELSE 'ACCEPTED' END WHERE id = ? AND decision = 'PROPOSED'"
        )
        statements.append(database.prepare(copy).bind(str(uuid.uuid4()), fact_id, property_id))
        statements.append(database.prepare(mark).bind(*[property_id] * 6, fact_id))
    return statements


def fact_differences_entry(database: Any, run: Row) -> Any:
    """A timeline entry that names each fact of the run that differs from what a person decided. None is written when none does."""
    sql = (
        "INSERT INTO activity (id, company_id, kind, body, created_by) SELECT ?, ?, 'SYSTEM', 'Research facts that differ from what a person decided: '"
        " || group_concat(CASE kept_reason WHEN 'CLEARED' THEN key || ' (deleted by a person, so not accepted; the research says ' || value || ')'"
        " ELSE key || ' (the entered fact ' || kept_value || ', the research ' || value || ')' END, '; ') || '.', ?"
        " FROM ai_run_fact WHERE ai_run_id = ? AND kept_reason IS NOT NULL HAVING COUNT(*) > 0"
    )
    return database.prepare(sql).bind(str(uuid.uuid4()), run["company_id"], run.get("requested_by"), run["id"])


def undisputed(facts: list[Row]) -> list[str]:
    """The ids of the facts whose key the run gives one value for. A key with two is left for a person."""
    values: dict[str, set[str]] = {}
    for fact in facts:
        values.setdefault(fact["key"], set()).add(str(fact["value"]))
    return [fact["id"] for fact in facts if len(values[fact["key"]]) == 1]


async def call_twice(run: Row, call: Callable[[], Awaitable[Row]]) -> Row:
    """Ask the model. Output that cannot be read is asked for once more, then the run fails."""
    try:
        return await call()
    except ai.BadOutput as e:
        run_log(run["id"], "retry", str(e))
        first = e.usage
    try:
        output = await call()
    except ai.Spent as e:
        message = "The model's output could not be read, twice" if isinstance(e, ai.BadOutput) else str(e)
        raise ai.RunError(message, ai.add_usage(first, e.usage)) from e
    except asyncio.CancelledError as e:  # the time limit: the first asking was paid for all the same
        raise ai.Stopped(ai.add_usage(first, e.usage if isinstance(e, ai.Stopped) else {})) from e
    return {**output, **ai.add_usage(first, output)}  # the asking that could not be read was paid for too


async def research_statements(env: Any, run: Row, model: Row) -> tuple[list[Any], Row, str]:
    database = env.DB
    company = await database.prepare(RUN_SUBJECT).bind(run["id"]).first()
    known = await database.prepare("SELECT key, value_type FROM enrichment_key").all()
    output = await call_twice(run, lambda: ai.ADAPTERS[model["provider"]].research(env, model, company))
    facts = ai.clean_facts(
        output.get("facts"),
        {row["key"]: row["value_type"] for row in known["results"]},
        output.get("dossier"),
    )
    # A fact that only the checker measures is not proposed, so it cannot be accepted and then answer
    # the measured question in place of the measurement.
    facts = [fact for fact in facts if fact["key"] not in CHECKER_FACTS]
    dossier = str(output.get("dossier") or "").strip()[:200000] or None
    if not facts:
        # A research run with no fact is a failure, so that a job tries the next model.
        raise ai.RunError("The research found no facts about the company", ai.add_usage({}, output))
    rows = [{"id": str(uuid.uuid4()), "ai_run_id": run["id"], **fact} for fact in facts]
    statements = [insert(database, "ai_run_fact", row) for row in rows]
    said = f"{len(facts)} facts proposed"
    if run.get("auto_apply"):
        accepted = undisputed(rows)
        statements += accept_statements(database, run["property_id"], accepted)
        statements.append(fact_differences_entry(database, run))
        left = len(rows) - len(accepted)
        said = f"{len(facts)} facts, accepted by themselves" + (f" but {left} whose keys have two values" if left else "")
    return statements, {**output, "dossier": dossier}, said + ai.skipped_note(output)


def facts_for_measuring(stored: list[Row], of_run: list[Row], own: list[Row] | None = None) -> dict[str, str]:
    """The facts that code answers a question from: the company's stored facts, with the facts of
    the research run that is being scored laid over them, and over those the facts that a person
    entered (own). A fact that only the checker measures is taken from the stored facts alone,
    whatever a research run proposes for it."""
    over = [fact for fact in [*of_run, *(own or [])] if fact["key"] not in CHECKER_FACTS]
    return {fact["key"]: fact["value"] for fact in [*stored, *over]}


def research_words(source: Row | None) -> str:
    """Who wrote the research that is being scored, and how it looked."""
    if not source:
        return "The research that was to be scored could not be found."
    if not source["web_search"]:
        how = "which cannot search the web and reads pages of the company's website"
    else:
        count = source["search_count"]
        how = "with web search; the number of searches was not recorded" if count is None else f"with {count} web {'search' if count == 1 else 'searches'}"
    return f"The research was by {source['label']}, {how}."


def what_carmen_knows(criterion: Row, research: str, facts: list[Row]) -> str:
    """What Carmen knows about one finding, for its note: the research, and the fact that the
    question is tied to, when it is tied to one. facts are those that the model was given."""
    key = criterion.get("enrichment_key")
    if not key:
        return research
    found = [str(fact["value"]) for fact in facts if fact["key"] == key]
    tied = f'This question is tied to the fact {key}, which was given as "{found[-1][:200]}".' if found else f"This question is tied to the fact {key}, which was not among the facts."
    return f"{research} {tied}"


def fact_detail(fact: Row, website: object) -> str:
    """What an answer taken from a fact says about it: the fact's notes and its source, so that a person reads where a
    blog was found and not only that there is one (specs/138-regular-blog/spec.md, FR-008). Code says whose site the source
    is, because a model may leave that out. Empty when it has neither."""
    notes, source = str(fact.get("notes") or "").strip()[:500], str(fact.get("source_url") or "").strip()[:500]
    told = [notes if notes.endswith((".", "!", "?")) else f"{notes}."] if notes else []
    return " ".join([*told, *([f"Source: {site.place(source, website)}{source}"] if source else [])])


def without_unshown(answers: list[Row], output: Row, asked: list[Row], material: str) -> tuple[list[Row], list[Row]]:
    """(a model's answers without those that nothing published shows, the questions this leaves unknown).

    That nothing was found is never a NO, for any yes-or-no question (specs/140-published-evidence/spec.md, FR-005). A NO is
    kept when the words that the model quoted for it stand in the material and say more than that something is missing. A
    decision model quotes nothing: its adapter has asked it for the evidence (ai.NO_SHOWN) and marked the NOs it kept. A YES about
    recent posts, of any model, is kept when the material states a recent date for one (FR-013).
    """
    questions = {criterion["id"]: criterion for criterion in asked if criterion["answer_type"] == "YES_NO"}
    marks: dict[str, Row] = output.get("marks") or {}
    read = stated(material)
    kept: list[Row] = []
    unknown: list[Row] = []
    for answer in answers:
        quote = answer.pop("quote", None)
        criterion = questions.get(answer["criterion_id"])
        if criterion and ai.yes_is_too_old(criterion.get("enrichment_key"), answer["value"], material):
            months = ai.RECENT_YES[criterion["enrichment_key"]]
            unknown.append(
                {
                    "criterion_id": criterion["id"],
                    "note": f"The model answered YES, but the material names no post or news item dated in the last {months} months, so this is left unknown.",
                    "leaning": "YES",
                    "leaning_probability": answer["probability"],
                    "question": ai.question_text(criterion),
                }
            )
            continue
        if criterion is None or answer["value"] != "NO" or criterion["id"] in marks:
            kept.append(answer)
            continue
        if ai.no_is_shown(criterion.get("enrichment_key"), quote, answer["rationale"], read):
            kept.append({**answer, "rationale": ai.quoted(answer["rationale"], quote)})
            continue
        said = f"The model said: {answer['rationale']}" if answer["rationale"] else "The model gave no reason."
        unknown.append(
            {
                "criterion_id": criterion["id"],
                "note": f"The model answered NO, but it named nothing published that shows it, so this is left unknown: that nothing was found is never a NO. {said}",
                "reason": "NO_EVIDENCE",
                "leaning": "NO",
                "leaning_probability": answer["probability"],
                "question": ai.question_text(criterion),
            }
        )
    return kept, unknown


async def scoring_statements(env: Any, run: Row, model: Row) -> tuple[list[Any], Row, str]:
    database = env.DB
    company = await database.prepare(RUN_SUBJECT).bind(run["id"]).first()
    own_facts: list[Row] = []
    if run["input_run_id"]:
        # The dossier of one research run and all of its facts, accepted or not.
        sql = (
            "SELECT r.dossier, r.search_count, m.label, m.web_search FROM ai_run r JOIN ai_model m ON m.id = r.ai_model_id WHERE r.id = ?"
        )
        source = await database.prepare(sql).bind(run["input_run_id"]).first()
        sql = "SELECT key, value, source_url, notes FROM ai_run_fact WHERE ai_run_id = ? ORDER BY key, id"
        facts = await database.prepare(sql).bind(run["input_run_id"]).all()
        text = ai.material(company, facts["results"], source["dossier"] if source else None)
        research, given = research_words(source), facts["results"]
        # A measured question is answered from a stored fact that no research run holds (uptime_percent
        # is written by the checker), so the company's own facts are read as well.
        stored = await database.prepare(LATEST_FACTS).bind(run["property_id"]).all()
        entered = await database.prepare(OWN_FACTS).bind(run["property_id"]).all()
        own_facts = entered["results"]
        known = facts_for_measuring(stored["results"], facts["results"], own_facts)
        of_run = [fact for fact in facts["results"] if fact["key"] not in CHECKER_FACTS]
    else:
        # The property's latest fact for each key.
        facts = stored = await database.prepare(LATEST_FACTS).bind(run["property_id"]).all()
        text = ai.material(company, facts["results"])
        research, given = "No research report was scored, only the company's own facts.", facts["results"]
        known = facts_for_measuring(facts["results"], [])
        of_run = []
    keys = await database.prepare("SELECT key, value_type FROM enrichment_key").all()
    key_types = {row["key"]: row["value_type"] for row in keys["results"]}
    criteria, services, thresholds = await load_rubric(database)
    in_use = scoring_in_use(criteria, services)
    # A measured criterion is answered by code from its fact, and no model is asked it: a model that
    # reads text cannot measure. With no such fact it stays unknown.
    # So is a judged question whose fact states the answer. A key that the research gives two values for states none.
    disputed = {fact["key"] for fact in of_run if len({other["value"] for other in of_run if other["key"] == fact["key"]}) > 1}
    owned = {fact["key"] for fact in own_facts if fact["key"] not in CHECKER_FACTS}
    # A key whose delete a person made states nothing either, unless a person has entered it again.
    gone = await database.prepare("SELECT key FROM fact_cleared WHERE property_id = ?").bind(run["property_id"]).all()
    deleted = {row["key"] for row in gone["results"]} - owned
    known = {key: value for key, value in known.items() if key not in deleted}
    usable = {key: value for key, value in known.items() if key not in disputed - owned}
    told = [answer for answer in (fact_answer(criterion, usable, key_types) for criterion in in_use) if answer]
    found = {answer["criterion_id"] for answer in told}
    from_run = {fact["key"] for fact in of_run}
    keyed = {criterion["id"]: criterion.get("enrichment_key") for criterion in in_use}
    # The run's own fact comes before the stored one of the same key, as in facts_for_measuring.
    details = {fact["key"]: fact_detail(fact, company["website"]) for fact in reversed([*of_run, *(stored["results"])])}
    for answer in told:
        key = keyed[answer["criterion_id"]]
        if key in owned:
            origin = "It is a fact that a person entered."
        else:
            origin = f"It is from the research that was scored. {research}" if key in from_run else "It is from the company's stored facts."
            origin = f"{details.get(key, '')} {origin}".strip()
        answer["rationale"] = f"{answer['rationale']} {origin}"
    asked = [criterion for criterion in in_use if not measured(criterion) and criterion["id"] not in found]
    output: Row = {"answers": []}
    if asked:
        output = await call_twice(run, lambda: ai.ADAPTERS[model["provider"]].score(env, model, asked, text))
    answers, dropped = ai.clean_answers(output.get("answers"), asked)
    if dropped:
        run_log(run["id"], "answers_dropped", str(dropped))
    # Answers that are all unusable are a failure. No answer at all is not one: a model is told to leave
    # out what the material does not support, and failing it would favor a model that guesses.
    if dropped and not answers:
        raise ai.RunError("None of the model's answers could be used", ai.add_usage({}, output))
    answers, unshown = without_unshown(answers, output, asked, text)
    answers += ai.clean_answers([*told, *(from_fact(criterion, usable) for criterion in in_use)], in_use)[0]
    # The run's own scores, from the same engine as the company's. Nothing is applied to the company.
    scores = score(criteria, {answer["criterion_id"]: answer["value"] for answer in answers}, services, thresholds)
    # What each answer rests on. Code that took it from a fact says FACT; a decision model's adapter says how strong its
    # evidence was; any other model rates none.
    by_id = {criterion["id"]: criterion for criterion in in_use}
    marks: dict[str, Row] = output.get("marks") or {}
    for answer in answers:
        own = {"basis": "FACT"} if measured(by_id[answer["criterion_id"]]) or answer["criterion_id"] in found else marks.get(answer["criterion_id"], {"basis": "NOT_RATED"})
        answer.update(own, question=ai.question_text(by_id[answer["criterion_id"]]))
    # Where a person's fact answered and the research says otherwise, the answer keeps what the research said.
    differ: list[str] = []
    for answer in answers:
        key = str(by_id[answer["criterion_id"]].get("enrichment_key") or "")
        if answer["basis"] != "FACT" or key not in owned:
            continue
        mine = str(known[key])
        other = ", ".join(sorted({str(fact["value"]) for fact in of_run if fact["key"] == key and str(fact["value"]).upper() != mine.upper()}))
        if other:
            answer["research_value"] = other[:2000]
            answer["rationale"] = f'{answer["rationale"]} The research that was scored says "{other[:200]}", which differs.'
            differ.append(f"{by_id[answer['criterion_id']]['prompt']} (the entered fact {mine[:100]}, the research {other[:100]})")
    # A finding that rests on little carries what Carmen knows about it, which the model that judged it does not.
    for answer in answers:
        if answer.get("basis") == "WEAK":
            answer["rationale"] = f"{answer.get('rationale') or ''} {what_carmen_knows(by_id[answer['criterion_id']], research, given)}".strip()
    statements = [insert(database, "ai_run_answer", {"ai_run_id": run["id"], **answer}) for answer in answers]
    statements += [
        insert(database, "ai_run_service", {"ai_run_id": run["id"], "service_id": service_id, **own})
        for service_id, own in scores["services"].items()
    ]
    # What the adapter left unknown with a note. A measured question that code answered is not unknown.
    answered = {answer["criterion_id"] for answer in answers}
    open_asked = {criterion["id"] for criterion in asked} - answered
    left: list[Row] = [*(output.get("unknown") or []), *unshown]
    unknown = [item for item in left if item["criterion_id"] in open_asked]
    for item in unknown:
        about = what_carmen_knows(by_id[item["criterion_id"]], research, given)
        statements.append(insert(database, "ai_run_unknown", {"ai_run_id": run["id"], **item, "note": f"{item['note']} {about}"}))
    counted = [answer["basis"] for answer in answers]
    reasons = [item.get("reason") for item in unknown]
    parts = [(counted.count(code), words) for code, words in BASIS_WORDS]
    used = ", ".join(f"{count} {words}" for count, words in parts if count)
    noted = f" ({used})" if used else ""
    if unknown:
        noted += f"; {len(unknown)} left unknown, each with a note on the run ({reasons.count('WEAK_EVIDENCE')} weak evidence, {reasons.count('NOT_SURE')} not sure"
        noted += f", {reasons.count('NO_EVIDENCE')} NO with nothing published that shows it)" if "NO_EVIDENCE" in reasons else ")"
    if differ:
        noted += f"; the research differs from a fact that a person entered for {len(differ)}: {'; '.join(differ)}"
    said = (
        f"{len(answers)} answers{noted}; Fit {scores['fit_score']}, Need {scores['need_score']},"
        f" recommendation {scores['recommendation']}"
    )
    return statements, {**output, **scores}, said


async def fail_run(env: Any, run: Row, message: str, usage: Row | None = None) -> bool:
    """Mark the run FAILED, and with it every run that was waiting to score its dossier.

    All three statements hold only while the run is still QUEUED or RUNNING, the run's own update
    last, so a run that finished or was failed a moment ago gets no second entry and loses no
    waiting run (specs/064-audit3-scheduler-runs/spec.md). True when this call failed the run.
    """
    database, now = env.DB, now_ms()
    run_log(run["id"], "failed", message)
    open_still = "EXISTS (SELECT 1 FROM ai_run WHERE id = ? AND status IN ('QUEUED', 'RUNNING'))"
    entry = run_entry(run, f"{run['kind'].capitalize()} run by {run['label']} failed: {message}")
    marks = ", ".join("?" * len(entry))
    waiting = f"UPDATE ai_run SET status = 'FAILED', error = ?, finished_at = ? WHERE input_run_id = ? AND status = 'QUEUED' AND {open_still}"
    statements = [
        database.prepare(f"INSERT INTO activity ({', '.join(entry)}) SELECT {marks} WHERE {open_still}").bind(*entry.values(), run["id"]),
        database.prepare(waiting).bind("The research run it was to score failed", now, run["id"], run["id"]),
        # What was paid for stays with the run: the tokens and searches of the replies that came, where there were any.
        database.prepare("UPDATE ai_run SET status = 'FAILED', error = ?, finished_at = ?, input_tokens = ?, output_tokens = ?, search_count = ? WHERE id = ? AND status IN ('QUEUED', 'RUNNING') RETURNING id").bind(
            message, now, *((usage or {}).get(key) for key in ai.USAGE_KEYS), run["id"]
        ),
    ]
    return bool((await database.batch(statements))[-1]["results"])


UNREAD_RUN = "The run could not be read from the database and was stopped; see the Worker log"


# The fallback for the setting ai.run.stuck_minutes: a queue consumer cannot work this long, so such a
# run was cut off or its message was lost.
STUCK_RUN_SETTING = "ai.run.stuck_minutes"


STUCK_RUN_MINUTES = 30


STUCK_RUN_FLOOR = 20  # above the longest a queue consumer may work


STUCK_RUN = "The run did not finish and was stopped"


# A scoring run that waits for research is made with it, so its age says nothing while the research is at work, and
# for the same time after: its own message is only then sent.
STUCK_RUNS = (
    f"SELECT r.*, {RUN_COMPANY_ID}, m.label, m.provider FROM ai_run r JOIN ai_model m ON m.id = r.ai_model_id"
    " WHERE (r.status = 'QUEUED' AND r.created_at < strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)"
    " AND NOT EXISTS (SELECT 1 FROM ai_run i WHERE i.id = r.input_run_id AND (i.status IN ('QUEUED', 'RUNNING', 'HELD')"
    " OR i.finished_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?))))"
    " OR (r.status = 'RUNNING' AND r.started_at < strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?))"
    " ORDER BY r.created_at LIMIT 25"
)


async def fail_unread_run(env: Any, run_id: str) -> None:
    """End a run whose row could not be read, by its id alone, with the scoring runs that wait for it
    and a timeline entry (specs/058-audit2-stuck-runs/spec.md). The work is not tried again. It never
    raises: a run that cannot be ended here is ended by the scheduler (stop_stuck_runs)."""
    database, now = env.DB, now_ms()
    queued = "(SELECT status FROM ai_run WHERE id = ?) = 'QUEUED'"
    entry = (
        "INSERT INTO activity (id, company_id, kind, body, created_by)"
        " SELECT ?, (SELECT x.company_id FROM property x WHERE x.id = r.property_id), 'SYSTEM', upper(substr(r.kind, 1, 1)) || lower(substr(r.kind, 2)) || ' run by ' || m.label || ' failed: ' || ?,"
        " r.requested_by FROM ai_run r JOIN ai_model m ON m.id = r.ai_model_id WHERE r.id = ? AND r.status = 'QUEUED'"
    )
    waiting = f"UPDATE ai_run SET status = 'FAILED', error = ?, finished_at = ? WHERE input_run_id = ? AND status = 'QUEUED' AND {queued}"
    own = "UPDATE ai_run SET status = 'FAILED', error = ?, finished_at = ? WHERE id = ? AND status = 'QUEUED'"
    try:
        run_log(run_id, "failed", UNREAD_RUN)
        await database.batch(
            [
                database.prepare(entry).bind(str(uuid.uuid4()), UNREAD_RUN, run_id),
                database.prepare(waiting).bind("The research run it was to score failed", now, run_id, run_id),
                database.prepare(own).bind(UNREAD_RUN, now, run_id),  # last: the two above look at its status
            ]
        )
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_run", "run_id": run_id, "step": "fail_unread_run", "error": type(e).__name__}))


async def stop_stuck_runs(env: Any, settings: dict[str, str]) -> int:
    """The scheduler's step for runs that nothing works on any more: every run that has been QUEUED
    or RUNNING longer than the setting ai.run.stuck_minutes is marked FAILED, with a log line and a
    timeline entry (fail_run). Returns how many. No run is started again."""
    # Never under STUCK_RUN_FLOOR: a run may work for some minutes, and one that is stopped while it works is lost.
    age = f"-{whole_setting(settings.get(STUCK_RUN_SETTING), STUCK_RUN_MINUTES, STUCK_RUN_FLOOR)} minutes"
    found = await env.DB.prepare(STUCK_RUNS).bind(age, age, age).all()
    stopped = 0
    for run in found["results"]:
        stopped += await fail_run(env, run, STUCK_RUN)
    return stopped


async def start_waiting(env: Any, run_id: str) -> None:
    """Queue the scoring runs that waited for this research run's dossier. The research is stored by
    now, so a failure here fails only the run that could not be started, never the research run."""
    database = env.DB
    fail = "UPDATE ai_run SET status = 'FAILED', error = 'The run could not be started', finished_at = ? WHERE status = 'QUEUED' AND "
    try:
        waiting = await database.prepare("SELECT id FROM ai_run WHERE input_run_id = ? AND status = 'QUEUED'").bind(run_id).all()
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_run", "run_id": run_id, "step": "find_waiting", "error": type(e).__name__}))
        await database.prepare(fail + "input_run_id = ?").bind(now_ms(), run_id).run()
        return
    for row in waiting["results"]:
        try:
            await env.RUNS.send({"run_id": row["id"]})
        except Exception as e:
            logger.error(json.dumps({"event": "carmen_run", "run_id": row["id"], "step": "send_waiting", "error": type(e).__name__}))
            await database.prepare(fail + "id = ?").bind(now_ms(), row["id"]).run()


async def queue_found_sites(env: Any, run_id: str) -> None:
    """Queue the check of the sites a research run found (specs/126-properties/spec.md, decision 15), in src/found_sites.py.
    Only a run whose result is the company's is checked: a comparison changes nothing. Never raises: the scheduler's step
    found_sites queues a run whose message was not sent."""
    try:
        await env.RUNS.send({"found_sites": run_id})
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_run", "run_id": run_id, "step": "queue_found_sites", "error": type(e).__name__}))


# The longest one run may take: the fallback for the setting ai.run.timeout_seconds. A queue delivery
# ends after 15 minutes, and a run that is cut off with it records nothing.
TIMEOUT_SETTING = "ai.run.timeout_seconds"
RUN_SECONDS = 300


async def run_seconds(database: Any, run_id: str) -> int:
    """How long a run may take. Never raises: a setting that cannot be read gives the fallback."""
    try:
        found = await database.prepare("SELECT value FROM setting WHERE key = ?").bind(TIMEOUT_SETTING).first()
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_run", "run_id": run_id, "step": "read_timeout", "error": type(e).__name__}))
        return RUN_SECONDS
    return min(600, whole_setting(found["value"] if found else None, RUN_SECONDS, 30))


CLAIM = (
    "UPDATE ai_run AS x SET status = 'RUNNING', started_at = ? WHERE x.id = ? AND x.status = 'QUEUED'"
    f" AND ({budget.EXEMPT} OR {budget.FITS}) RETURNING id"
)


async def process_run(env: Any, run_id: str, most_seconds: int | None = None, redelivered: bool = False) -> bool:
    """Carry out one queued run. Never raises: a failure is recorded on the run. False when the failure
    could not be recorded, so that the queue delivers the message again and the run is then marked
    as interrupted, not left RUNNING."""
    database = env.DB
    run: Row | None = None
    stored = False  # the run's result is in the database
    try:
        sql = f"SELECT r.*, {RUN_COMPANY_ID}, m.label, m.provider FROM ai_run r JOIN ai_model m ON m.id = r.ai_model_id WHERE r.id = ?"
        run = await database.prepare(sql).bind(run_id).first()
        if not run:
            run_log(run_id, "skipped", "no such run")
            return True
        if run["status"] == "RUNNING":
            if not redelivered:
                # Another message for a run that is being worked on. One that nothing finishes is ended
                # by stop_stuck_runs (specs/078-audit6-patterns/spec.md).
                run_log(run_id, "skipped", "another delivery has the run")
                return True
            # Delivered a second time: the first attempt was cut off before it could finish.
            await fail_run(env, run, "The run was interrupted and did not finish")
            return True
        if run["status"] != "QUEUED":
            run_log(run_id, "skipped", f"status {run['status']}")
            if run["status"] == "SUCCEEDED" and run["kind"] == "RESEARCH":
                stored = True
                await start_waiting(env, run_id)  # a cut-off delivery may have left them; a second message skips a claimed run
            return True
        if run["provider"] not in ai.ADAPTERS:
            await fail_run(env, run, "The model's provider has no adapter")
            return True

        started = now_ms()
        # The claim: only one delivery of a message gets the run, so a paid model is not called twice. The same statement
        # decides that the run fits in today's AI budget, or never waits for it (specs/123-daily-ai-budget/spec.md).
        fits = await budget.fits_bindings(database)
        if not await database.prepare(CLAIM).bind(started, run_id, *fits).first():
            if await budget.hold_if_over(env, run_id):
                run_log(run_id, "held", "it does not fit in today's AI budget or under auto_run.daily_cap, so it waits for a day with room")
            else:
                run_log(run_id, "skipped", "another delivery has the run")
            return True
        model = await database.prepare("SELECT * FROM ai_model WHERE id = ?").bind(run["ai_model_id"]).first()
        if problem := ai.model_problem(model):
            raise ai.RunError(f"The model cannot run: {problem}")
        seconds = await run_seconds(database, run_id)
        if most_seconds is not None:
            seconds = min(seconds, most_seconds)
        work = research_statements if run["kind"] == "RESEARCH" else scoring_statements
        clock = time.monotonic()
        try:
            statements, output, said = await asyncio.wait_for(work(env, run, model), seconds)
        except TimeoutError as e:
            # The replies that came before the limit were paid for; what was still being written is not known.
            paid = e.__cause__.usage if isinstance(e.__cause__, ai.Stopped) else None
            raise ai.RunError(f"The model did not finish within {seconds} seconds", paid) from e
        model_ms = int((time.monotonic() - clock) * 1000)

        tokens_in, tokens_out = ai.token_counts(output)
        finish = (
            "UPDATE ai_run SET status = 'SUCCEEDED', finished_at = ?, dossier = ?, fit_score = ?, need_score = ?,"
            " confidence = ?, recommendation = ?, lead_service_id = ?, input_tokens = ?, output_tokens = ?, search_count = ?, model_ms = ?,"
            " model_id_used = COALESCE(?, model_id_used)"
            " WHERE id = ? AND status = 'RUNNING'"  # a run the scheduler stopped meanwhile stays stopped
        )
        results = [output.get(key) for key in ("dossier", "fit_score", "need_score", "confidence", "recommendation", "lead_service_id")]
        searches = output.get("search_count") if isinstance(output.get("search_count"), int) else None
        # An alias can move, so the version that answered replaces the name that was asked for.
        used = output.get("model_id_used") if isinstance(output.get("model_id_used"), str) else None
        # First: nothing of the result is stored unless the run is still RUNNING. One that was failed
        # meanwhile keeps no facts, no answers, and no "finished" entry.
        still = "SELECT CASE WHEN EXISTS (SELECT 1 FROM ai_run WHERE id = ? AND status = 'RUNNING') THEN 1 ELSE abs(-9223372036854775808) END"
        statements.insert(0, database.prepare(still).bind(run_id))
        statements.append(database.prepare(finish).bind(now_ms(), *results, tokens_in, tokens_out, searches, model_ms, used, run_id))
        statements.append(
            insert(database, "activity", run_entry(run, f"{run['kind'].capitalize()} run by {run['label']} finished: {said}"))
        )
        await database.batch(statements)
        stored = True
        run_log(run_id, "succeeded", said)

        if run["kind"] == "RESEARCH":
            await start_waiting(env, run_id)
            if run["auto_apply"]:
                await queue_found_sites(env, run_id)
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_run", "run_id": run_id, "step": "error", "error": type(e).__name__, "detail": str(e)}))
        if run is None:
            # The first read failed, so nothing is known of the run but its id. It is ended by that id
            # and the message is settled: delivering it again would start the work a second time.
            await fail_unread_run(env, run_id)
            return True
        if MOVED in str(e):
            run_log(run_id, "skipped", "the run was ended while it worked, so its result is not stored")
            return True
        try:
            if run and not stored:  # a run whose result is stored stays SUCCEEDED
                # Our own messages are safe to show. Anything else stays in the log.
                shown = str(e) if isinstance(e, ai.RunError) else f"The run failed unexpectedly ({type(e).__name__}); see the Worker log"
                await fail_run(env, run, shown, e.usage if isinstance(e, ai.Spent) else None)
        except Exception as inner:
            logger.error(json.dumps({"event": "carmen_run", "run_id": run_id, "step": "fail_run", "error": type(inner).__name__}))
            return False
    # Outside the handling above: the result is stored, and nothing that happens to applying it fails the run.
    if stored and run and run["kind"] == "SCORING" and run["auto_apply"]:
        await apply_automatically(env, run_id)  # never raises
    return True


# ---- AI runs: reading and deciding ---------------------------------------------------------------

@app.get("/api/v1/companies/{company_id}/runs", response_model=Page[contract.RunOut])
@action(READ)
async def list_runs(
    request: Request, company_id: str, limit: int = Query(50, ge=1, le=200), cursor: Cursor = 0
) -> JSONResponse:
    sql = f"{RUN_SELECT} WHERE r.property_id IN (SELECT id FROM property WHERE company_id = ?) ORDER BY r.created_at DESC, r.id"
    try:
        company = await db(request).prepare("SELECT id FROM company WHERE id = ?").bind(company_id).first()
        result = await read_page(db(request), sql, [company_id], limit, cursor)
    except Exception as e:
        return failed(request, "list_runs", e)
    if not company:
        return error(request, 404)
    return page(result, limit, cursor)


@app.get("/api/v1/companies/{company_id}/runs/compare", response_model=contract.Comparison)
@action(READ)
async def compare_runs(request: Request, company_id: str, run_ids: str) -> JSONResponse:
    wanted = [run_id for run_id in run_ids.split(",") if run_id]
    if not wanted or len(wanted) > MAX_IDS:
        return error(request, 400)
    database, marks = db(request), ", ".join("?" * len(wanted))
    try:
        sql = f"{RUN_SELECT} WHERE r.property_id IN (SELECT id FROM property WHERE company_id = ?) AND r.kind = 'SCORING' AND r.id IN ({marks})"
        runs = await database.prepare(sql).bind(company_id, *wanted).all()
        sql = f"SELECT * FROM {RUN_ANSWERS} WHERE ai_run_id IN ({marks})"
        answers = await database.prepare(sql).bind(*wanted).all()
        # The answers in effect of the properties of the runs (specs/126-properties/spec.md).
        sql = f"SELECT criterion_id, value, points, source, ai_run_id FROM rubric_answer WHERE property_id IN (SELECT property_id FROM ai_run WHERE id IN ({marks}))"
        effect = await database.prepare(sql).bind(*wanted).all()
        criteria = await database.prepare(f"SELECT c.*, {RUBRIC_SERVICES} {RUBRIC_FROM} {RUBRIC_ORDER}").all()
        criteria["results"] = with_links(criteria["results"])
    except Exception as e:
        return failed(request, "compare_runs", e)
    found: list[Row] = runs["results"]
    if len(found) != len(set(wanted)):
        return error(request, 400)  # every id must be a scoring run of this company

    by_run: dict[str, dict[str, Row]] = {run_id: {} for run_id in wanted}
    for answer in answers["results"]:
        own = {column: answer[column] for column in ("value", "points", "probability", "rationale", *DETAIL_COLUMNS)}
        by_run[answer["ai_run_id"]][answer["criterion_id"]] = own
    in_effect = {row["criterion_id"]: row for row in effect["results"]}
    return JSONResponse({"runs": found, "items": ai.compare(criteria["results"], in_effect, by_run)})


@app.get("/api/v1/runs/{run_id}", response_model=contract.RunDetail)
@action(READ)
async def get_run(request: Request, run_id: str) -> JSONResponse:
    database = db(request)
    try:
        run = await database.prepare(f"{RUN_SELECT} WHERE r.id = ?").bind(run_id).first()
        if not run:
            return error(request, 404)
        if run["kind"] == "RESEARCH":
            dossier = await database.prepare("SELECT dossier FROM ai_run WHERE id = ?").bind(run_id).first()
            sql = f"SELECT {RUN_FACT_COLUMNS} FROM ai_run_fact WHERE ai_run_id = ? ORDER BY key, id"
            facts = await database.prepare(sql).bind(run_id).all()
            return JSONResponse({**run, "dossier": dossier["dossier"], "facts": facts["results"]})
        sql = (
            f"SELECT a.criterion_id, c.section, {RUBRIC_SERVICES}, c.prompt, c.answer_type, a.value, a.points, a.probability,"
            f" a.rationale, {', '.join(f'a.{column}' for column in DETAIL_COLUMNS)} FROM {RUN_ANSWERS} a JOIN rubric_criterion c ON c.id = a.criterion_id"
            f" {FIRST_SERVICE} WHERE a.ai_run_id = ? {RUBRIC_ORDER}"
        )
        answers = await database.prepare(sql).bind(run_id).all()
        answers["results"] = with_links(answers["results"])
        sql = (
            "SELECT x.service_id, s.name, s.offered, x.fit_score, x.need_score, x.confidence, x.recommendation FROM ai_run_service x"
            " JOIN service s ON s.id = x.service_id WHERE x.ai_run_id = ? ORDER BY x.need_score DESC, s.sort_order, s.id"
        )
        services = await database.prepare(sql).bind(run_id).all()
    except Exception as e:
        return failed(request, "load_run", e)
    return JSONResponse({**run, "answers": answers["results"], "services": services["results"]})


@app.patch("/api/v1/runs/{run_id}", response_model=contract.RunOut)
@action(WRITE)
@takes(models.RunBody)
@reread
async def rate_run(request: Request, run_id: str, body: dict[str, Any]) -> JSONResponse:
    try:
        values = clean(body, RUN_FIELDS)
    except BadBody as e:
        return failed(request, "read_run", e)

    database = db(request)
    try:
        current = await database.prepare(f"{RUN_SELECT} WHERE r.id = ?").bind(run_id).first()
    except Exception as e:
        return failed(request, "load_run", e)
    if not current:
        return error(request, 404)
    changed = {column: value for column, value in values.items() if value != current[column]}
    if not changed:
        return JSONResponse(current)

    try:
        what = f"the {current['kind'].lower()} run by {current['model_label']}"
        statements = [
            *await audit(request, what, current["company_id"], current, changed, guard=("ai_run", run_id)),
            update(database, "ai_run", changed, run_id, stamp=False),
        ]
        await database.batch(statements)
        row = await database.prepare(f"{RUN_SELECT} WHERE r.id = ?").bind(run_id).first()
    except Exception as e:
        return failed(request, "update_run", e)
    return JSONResponse(row)


def proposal_subject(facts: dict[str, Row], model: str) -> Callable[[str], str]:
    """The start of the sentence for a decision on a proposed fact: its key and its value."""
    return lambda fact_id: f'The fact {facts[fact_id]["key"]} "{facts[fact_id]["value"]}", proposed by the run by {model},'


@app.post("/api/v1/runs/{run_id}/facts/decide", response_model=Items[models.AiRunFact])
@action(WRITE)
@takes(contract.DecideBody)
@reread
async def decide_facts(request: Request, run_id: str, body: dict[str, Any]) -> JSONResponse:
    database = db(request)
    try:
        run = await database.prepare(f"{RUN_SELECT} WHERE r.id = ?").bind(run_id).first()
        proposed = await database.prepare("SELECT * FROM ai_run_fact WHERE ai_run_id = ? AND decision = 'PROPOSED'").bind(run_id).all()
    except Exception as e:
        return failed(request, "load_run_facts", e)
    if not run:
        return error(request, 404)
    open_facts: dict[str, Row] = {row["id"]: row for row in proposed["results"]}

    # Either one decision for every fact still proposed, or a list of decisions by fact id.
    everything: Any = body.get("all")
    listed: Any = body.get("decisions")
    decisions: dict[str, Any] = {}
    if everything is not None:
        decisions = {fact_id: everything for fact_id in open_facts}
    elif isinstance(listed, list):
        for item in cast(list[Any], listed):
            entry: Row = cast(Row, item) if isinstance(item, dict) else {}
            decisions[str(entry.get("id"))] = entry.get("decision")
    allowed_decisions = ("ACCEPTED", "REJECTED")
    if everything is None and not decisions:
        return error(request, 400)
    if (everything is not None and everything not in allowed_decisions) or any(
        decision not in allowed_decisions for decision in decisions.values()
    ):
        return error(request, 400)
    if any(fact_id not in open_facts for fact_id in decisions):
        return error(request, 409)  # not a fact of this run, or already decided

    try:
        statements: list[Any] = []
        if decisions:
            # First: nothing is written unless every one of these facts is still proposed.
            statements.append(still_proposed(database, list(decisions)))
            # By id: two proposals may have one key, and each decision gets its own sentence.
            before = dict.fromkeys(decisions, "PROPOSED")
            statements += await audit(request, "the proposed facts", run["company_id"], before, decisions, proposal_subject(open_facts, run["model_label"]))
        accepted = [fact_id for fact_id, decision in decisions.items() if decision == "ACCEPTED"]
        # A person who accepts a fact of a key they had deleted wants the key filled again.
        for fact_id in accepted:
            sql = "DELETE FROM fact_cleared WHERE property_id = ? AND key = ?"
            statements.append(database.prepare(sql).bind(run["property_id"], open_facts[fact_id]["key"]))
        statements += accept_statements(database, run["property_id"], accepted)
        if accepted:
            statements.append(move_score_mark(database, run["company_id"]))
        for fact_id, decision in decisions.items():
            if decision == "ACCEPTED":
                continue
            statements.append(database.prepare("UPDATE ai_run_fact SET decision = ? WHERE id = ?").bind(decision, fact_id))
        if statements:
            await database.batch(statements)
        sql = f"SELECT {RUN_FACT_COLUMNS} FROM ai_run_fact WHERE ai_run_id = ? ORDER BY key, id"
        facts = await database.prepare(sql).bind(run_id).all()
    except Exception as e:
        return failed(request, "decide_facts", e)
    return JSONResponse({"items": facts["results"]})


# ---- Applying ------------------------------------------------------------------------------------

# A run's moment: when the research it scored was asked for (its own time when it scored stored facts), then its own
# time, then its id. {0} is the alias of the run. Compared as moments, because other times are in whole seconds.
MOMENT = (
    "julianday(COALESCE((SELECT i.created_at FROM ai_run i WHERE i.id = {0}.input_run_id), {0}.created_at)),"
    " julianday({0}.created_at), {0}.id"
)
# Why an automatic apply of the run ?1 is skipped, as conditions on the database as it is. Each is part of the write.
NEWER_APPLIED = (
    "EXISTS (SELECT 1 FROM ai_run me JOIN ai_run o ON o.property_id = me.property_id AND o.id <> me.id AND o.applied_at IS NOT NULL"
    f" WHERE me.id = ?1 AND ({MOMENT.format('o')}) > ({MOMENT.format('me')}))"
)
PERSON_APPLIED = (
    "EXISTS (SELECT 1 FROM ai_run me JOIN ai_run o ON o.property_id = me.property_id AND o.applied_manually = 1"
    " WHERE me.id = ?1 AND julianday(o.applied_at) > julianday(CASE WHEN me.run_trigger = 'AGREEMENT_COMPLETED'"
    # A proposals job makes its scoring run only after its research, so it was asked for when the research was.
    " THEN COALESCE((SELECT i.created_at FROM ai_run i WHERE i.id = me.input_run_id), me.created_at) ELSE me.created_at END))"
)
# A guard of a chosen result's apply: it fails when a person has applied a result to the property at or after the moment
# of the choice, so that a message delivered again never undoes what was applied since.
NOT_APPLIED_SINCE = "NOT EXISTS (SELECT 1 FROM ai_run WHERE property_id = ?1 AND applied_manually = 1 AND julianday(applied_at) >= julianday(?2))"
SKIPS = {"NEWER_APPLIED": NEWER_APPLIED, "PERSON_APPLIED": PERSON_APPLIED}
SKIP_WORDS = {
    "NEWER_APPLIED": "a newer result is already applied",
    "PERSON_APPLIED": "a person applied a result after it was asked for",
    "FAILED": "applying it failed; a person can apply it, and the Worker log says why",
}
# A guard of an automatic apply's own batch: it fails the batch when the run is applied already or is to be skipped.
STILL_TO_APPLY = (
    "SELECT json_extract(CASE WHEN EXISTS (SELECT 1 FROM ai_run WHERE id = ?1 AND applied_at IS NULL)"
    f" AND NOT {NEWER_APPLIED} AND NOT {PERSON_APPLIED} THEN '{{}}' ELSE '{{' END, '$')"
)


async def skip_reason(database: Any, run_id: str) -> tuple[bool, str | None]:
    """(whether the run is applied already, why an automatic apply of it is skipped)."""
    sql = f"SELECT applied_at IS NOT NULL AS applied, {NEWER_APPLIED} AS newer, {PERSON_APPLIED} AS person FROM ai_run WHERE id = ?1"
    found = await database.prepare(sql).bind(run_id).first()
    if not found:
        return False, None
    return bool(found["applied"]), "PERSON_APPLIED" if found["person"] else "NEWER_APPLIED" if found["newer"] else None


async def record_skip(env: Any, run: Row, code: str) -> None:
    """Store why the run was not applied, with a timeline entry, only while it is neither applied nor recorded, and
    for a skip only while its reason holds. So the loser of a race writes nothing about the run the winner applied."""
    database = env.DB
    open_still = "EXISTS (SELECT 1 FROM ai_run WHERE id = ?1 AND applied_at IS NULL AND apply_skipped IS NULL)"
    holds = f"{open_still} AND {SKIPS[code]}" if code in SKIPS else open_still
    entry = f"INSERT INTO activity (id, company_id, kind, body, created_by) SELECT ?2, ?3, 'SYSTEM', ?4, ?5 WHERE {holds}"
    body = f"Scoring run by {run['model_label']} was not applied: {SKIP_WORDS[code]}."
    mark = f"UPDATE ai_run SET apply_skipped = ?2 WHERE id = ?1 AND {holds}"
    await database.batch(
        [
            database.prepare(entry).bind(run["id"], str(uuid.uuid4()), run["company_id"], body, run["requested_by"]),
            database.prepare(mark).bind(run["id"], code),
        ]
    )
    run_log(run["id"], "not_applied", code)


async def read_to_apply(database: Any, run: Row) -> tuple[list[Row], list[Row], dict[str, float], list[list[Row]]]:
    """Everything an apply decides from, in one batch, which is one moment of the database."""
    company_id, property_id, run_id = run["company_id"], run["property_id"], run["id"]
    if not property_id:
        raise RuntimeError("the run names no property, so its answers have nowhere to go")
    return await read_for_scoring(
        database,
        database.prepare(f"{SCORED_COMPANY} WHERE id = ?").bind(company_id),
        database.prepare("SELECT criterion_id, value, source FROM rubric_answer WHERE property_id = ?").bind(property_id),
        database.prepare("SELECT criterion_id, value, basis FROM ai_run_answer WHERE ai_run_id = ?").bind(run_id),
        database.prepare("SELECT criterion_id FROM rubric_cleared WHERE property_id = ?").bind(property_id),
        database.prepare(OWN_FACTS).bind(property_id),
        database.prepare("SELECT key FROM fact_cleared WHERE property_id = ?").bind(property_id),
        database.prepare("SELECT key, value_type FROM enrichment_key"),
        # The answers of the company's other properties, and its properties: the company's scores combine them all.
        database.prepare(COMPANY_ANSWERS).bind(company_id),
        database.prepare(f"{SCORED_PROPERTIES} WHERE company_id = ?").bind(company_id),
    )


def by_the_facts(
    criterion: Row, value: str, basis: str | None, own: dict[str, str], gone: set[str], key_types: dict[str, str]
) -> tuple[str | None, str | None]:
    """What the facts a person decided make of a run's answer: (the value to store, or None to store none; and, when
    that is not the run's answer, what is stored in its place, or None when the run's answer stands). Pure."""
    key = str(criterion.get("enrichment_key") or "")
    if key in own:
        stated = from_fact(criterion, own) if measured(criterion) else fact_answer(criterion, own, key_types)
        if stated and str(stated["value"]) != str(value):
            return str(stated["value"]), str(stated["value"])
    elif key in gone and basis == "FACT":
        return None, ""  # the answer rested on a fact whose key a person deleted
    return value, None


def decided_facts(own_rows: list[Row], gone_rows: list[Row], key_rows: list[Row]) -> tuple[dict[str, str], set[str], dict[str, str]]:
    """(the person's current facts, the keys they deleted, the type of each well-known key), from rows."""
    own = {row["key"]: row["value"] for row in own_rows if row["key"] not in CHECKER_FACTS}
    return own, {row["key"] for row in gone_rows} - set(own), {row["key"]: row["value_type"] for row in key_rows}


def plan_apply(criteria: list[Row], rows: list[list[Row]]) -> tuple[Row, Row, Row, dict[str, tuple[str, str]]]:
    """What applying a run would do, from the rows of read_to_apply after the company: (the answers now, the answers the
    run would store, each with its points, the answers afterwards, and each question where the run's answer is not
    what is stored, with the reason and the stored value). Pure.

    What a person decided stays: an answer they gave, a question they cleared, and what a fact of theirs states."""
    stored, given, cleared_rows, own_rows, gone_rows, key_rows = rows[1:7]
    by_id = {criterion["id"]: criterion for criterion in criteria}
    now: Row = {row["criterion_id"]: row["value"] for row in stored}
    entered = {row["criterion_id"] for row in stored if row["source"] == "MANUAL"}
    cleared = {row["criterion_id"] for row in cleared_rows}
    own, gone, key_types = decided_facts(own_rows, gone_rows, key_rows)
    new: Row = {}
    kept: dict[str, tuple[str, str]] = {}
    for row in given:
        criterion_id = row["criterion_id"]
        criterion, value = by_id[criterion_id], row["value"]
        if criterion_id in cleared:
            kept[criterion_id] = ("CLEARED", "")
            continue
        if criterion_id in entered:
            if str(now[criterion_id]) != str(value):
                kept[criterion_id] = ("ENTERED", str(now[criterion_id]))
            continue
        stored_value, instead = by_the_facts(criterion, value, row["basis"], own, gone, key_types)
        if stored_value is None:
            kept[criterion_id] = ("FACT", str(now.get(criterion_id, "")))
            continue
        if instead is not None:
            kept[criterion_id] = ("FACT", instead)
            value = stored_value
        # Points are computed again, in case the rubric changed since the run.
        earned = points(criterion, value)
        if earned is not None:
            new[criterion_id] = (value, earned)
    return now, new, {**now, **{key: value for key, (value, _) in new.items()}}, kept


# The automatic question (specs/107-questions/spec.md): a report is an applied scoring run, and this one gives
# another recommendation than the last one applied before it that gave one. It decides in SQL, after the apply's own write in
# the same batch, and the unique index keeps one question for a pair of reports. Binds: a new id, the run.
CHANGE_QUESTION = (
    "INSERT INTO qna (id, company_id, kind, ai_run_id, previous_run_id, from_recommendation, to_recommendation)"
    " SELECT ?1, (SELECT x.company_id FROM property x WHERE x.id = me.property_id), 'RECOMMENDATION_CHANGE', me.id, p.id, p.recommendation, me.recommendation FROM ai_run me"
    " JOIN ai_run p ON p.id = (SELECT id FROM ai_run WHERE property_id = me.property_id AND id <> me.id AND kind = 'SCORING'"
    " AND applied_at IS NOT NULL AND recommendation IS NOT NULL ORDER BY julianday(applied_at) DESC, id LIMIT 1)"
    " WHERE me.id = ?2 AND me.applied_at IS NOT NULL AND p.recommendation <> me.recommendation ON CONFLICT DO NOTHING"
)


async def applied_since(database: Any, property_id: str, moment: str) -> bool:
    found = await database.prepare(f"SELECT {NOT_APPLIED_SINCE} AS none").bind(property_id, moment).first()
    return bool(found) and not found["none"]


async def apply_scoring(
    request: Request, run: Row, manual: bool = False, also: Callable[[], list[Any]] | None = None, unless_since: str | None = None
) -> tuple[Row, list[Row], str | None]:
    """Make a finished scoring run's answers the company's answers, and store the scores that follow.
    Returns the scores, the services, and why an automatic apply was skipped, or None. Raises StepFailed.

    Written once: a person applies a run through apply_run (manual), and automation applies a run with
    auto_apply, or the proposals job its own (specs/073-no-approval/spec.md). also gives statements that
    belong to the same batch. An automatic apply that is skipped writes nothing here: see record_skip."""
    database, run_id, company_id = db(request), run["id"], run["company_id"]
    for attempt in range(SCORE_TRIES):
        try:
            criteria, services, thresholds, rows = await read_to_apply(database, run)
            company = rows[0][0]
            if not manual:
                applied, reason = await skip_reason(database, run_id)
                if applied or reason:
                    return scores_unchanged(criteria, rows, services, thresholds), services, reason or "APPLIED"
            if unless_since and await applied_since(database, run["property_id"], unless_since):
                return scores_unchanged(criteria, rows, services, thresholds), services, "APPLIED"
        except Exception as e:
            raise StepFailed("load_run", e) from e

        by_id = {criterion["id"]: criterion for criterion in criteria}
        try:
            old, new, final, kept = plan_apply(criteria, rows)
            sql = (
                "INSERT INTO rubric_answer (property_id, criterion_id, value, points, source, ai_run_id, answered_by)"
                " VALUES (?, ?, ?, ?, 'AI', ?, ?)"
            )
            caller = request.state.identity["id"]
            # An answer that changes is an edit, and is recorded first. A first answer is not.
            before = {key: value for key, value in old.items() if final[key] != value}
            after = {key: final[key] for key in before}
            scores = property_scores(criteria, rows, services, thresholds, run["property_id"], final)
            prompts = {key: by_id[key]["prompt"] for key in before}
            statements: list[Any] = [] if manual else [database.prepare(STILL_TO_APPLY).bind(run_id)]
            if unless_since:
                guard = f"SELECT json_extract(CASE WHEN {NOT_APPLIED_SINCE} THEN '{{}}' ELSE '{{' END, '$')"
                statements.append(database.prepare(guard).bind(run["property_id"], unless_since))
            statements += await audit(request, "the answers", company_id, before, after, answer_subject(prompts, run["model_label"])) if after else []
            # The write holds the rule itself: it removes only the answers that this run replaces.
            removed = "DELETE FROM rubric_answer WHERE property_id = ? AND criterion_id IN (SELECT value FROM json_each(?))"
            statements.append(database.prepare(removed).bind(run["property_id"], json.dumps(list(new))))
            statements += [database.prepare(sql).bind(run["property_id"], key, value, earned, run_id, caller) for key, (value, earned) in new.items()]
            statements += score_writes(request, company, scores)
            # Every apply writes the findings afresh, so that none stays after a question is handed back.
            statements.append(database.prepare("UPDATE ai_run_answer SET kept_reason = NULL, kept_value = NULL WHERE ai_run_id = ?").bind(run_id))
            mark = "UPDATE ai_run_answer SET kept_reason = ?, kept_value = ? WHERE ai_run_id = ? AND criterion_id = ?"
            statements += [database.prepare(mark).bind(reason, value, run_id, key) for key, (reason, value) in kept.items()]
            words = {"ENTERED": "yours is kept", "CLEARED": "you cleared it, so it stays empty", "FACT": "a fact you decided gives"}
            differs = [f"{by_id[key]['prompt']} ({words[reason]}{' ' + value if value else ''})" for key, (reason, value) in kept.items()]
            how = "by a person" if manual else "by itself"
            said = f"Scoring run by {run['model_label']} was applied {how}."
            if differs:
                said += f" It differs from what a person decided for {len(differs)}: {'; '.join(differs)}."
            statements.append(insert(database, "activity", run_entry({**run, "requested_by": caller}, said)))
            applied_sql = "UPDATE ai_run SET applied_at = ?, applied_manually = ?, applied_by = ?, apply_skipped = NULL WHERE id = ?"
            statements.append(database.prepare(applied_sql).bind(now_ms(), 1 if manual else 0, caller if manual else None, run_id))
            statements.append(database.prepare(CHANGE_QUESTION).bind(str(uuid.uuid4()), run_id))
            statements += also() if also else []
            await database.batch(statements)
        except Exception as e:
            # After any abort, read why. A skip or a lost race is never a failure, on the last try either.
            try:
                if not manual:
                    applied, reason = await skip_reason(database, run_id)
                    if applied or reason:
                        return scores_unchanged(criteria, rows, services, thresholds), services, reason or "APPLIED"
                if unless_since and await applied_since(database, run["property_id"], unless_since):
                    return scores_unchanged(criteria, rows, services, thresholds), services, "APPLIED"
            except Exception as inner:
                raise StepFailed("apply_run", inner) from e
            if attempt + 1 < SCORE_TRIES and await scores_moved(database, [company]):
                # Another writer was first: read again, and apply the run to what is stored now.
                logger.info(json.dumps({"event": "carmen_scores_again", "step": "apply_run", "company_id": company_id}))
                continue
            raise StepFailed("apply_run", e) from e
        return scores, services, None
    raise StepFailed("apply_run", RuntimeError("the scores kept changing"))  # not reached: the last try raises


def scores_unchanged(criteria: list[Row], rows: list[list[Row]], services: list[Row], thresholds: dict[str, float]) -> Row:
    return score_company(criteria, answers_by_property(rows[7]), services, thresholds, rows[8])


def property_scores(criteria: list[Row], rows: list[list[Row]], services: list[Row], thresholds: dict[str, float], property_id: str, answers: Row) -> Row:
    """The company's scores once one property has these answers, from what read_to_apply read (rows)."""
    return score_company(criteria, {**answers_by_property(rows[7]), property_id: answers}, services, thresholds, rows[8])


async def apply_automatically(env: Any, run_id: str) -> str:
    """Apply a scoring run with auto_apply, or record why not. Never raises. Answers APPLIED, SKIPPED, FAILED, or
    DONE when there was nothing to do. A failure is not tried again; a person can apply the run."""
    run: Row | None = None
    try:
        run = await env.DB.prepare(f"{RUN_SELECT} WHERE r.id = ?").bind(run_id).first()
        if not run or run["kind"] != "SCORING" or run["status"] != "SUCCEEDED" or not run["auto_apply"] or run["applied_at"] or run["apply_skipped"]:
            return "DONE"
        _, _, skipped = await apply_scoring(job_request(env, "auto apply"), run)
        if skipped in SKIPS:
            await record_skip(env, run, skipped)
            return "SKIPPED"
        return "DONE" if skipped else "APPLIED"
    except Exception as e:
        cause = e.cause if isinstance(e, StepFailed) else e
        logger.error(json.dumps({"event": "carmen_run", "run_id": run_id, "company_id": run["company_id"] if run else None, "step": "auto_apply", "error": type(cause).__name__, "detail": str(cause)[:300]}))
        try:
            if run:
                await record_skip(env, run, "FAILED")
        except Exception as inner:
            logger.error(json.dumps({"event": "carmen_run", "run_id": run_id, "step": "record_apply_failure", "error": type(inner).__name__}))
        return "FAILED"


# A run that was to be applied and has neither been applied nor recorded: its delivery was cut off in between.
PENDING_APPLIES = (
    "SELECT id FROM ai_run WHERE kind = 'SCORING' AND status = 'SUCCEEDED' AND auto_apply = 1 AND applied_at IS NULL"
    " AND apply_skipped IS NULL AND julianday(finished_at) < julianday('now', '-10 minutes') ORDER BY finished_at LIMIT 50"
)


async def apply_pending(env: Any) -> int:
    """The scheduler's step for applies that a cut-off delivery left. Returns how many were applied."""
    found = await env.DB.prepare(PENDING_APPLIES).all()
    results = [await apply_automatically(env, run["id"]) for run in found["results"]]
    return results.count("APPLIED")


@app.post("/api/v1/runs/{run_id}/apply", response_model=contract.Scores)
@action(WRITE)
async def apply_run(request: Request, run_id: str) -> JSONResponse:
    """Apply any finished scoring run, old or new: how a person goes back to an earlier result. It replaces only the questions the run
    answers, so it does not restore an earlier state exactly. What a person entered, cleared, or deleted stays. It accepts no facts."""
    try:
        run = await db(request).prepare(f"{RUN_SELECT} WHERE r.id = ?").bind(run_id).first()
    except Exception as e:
        return failed(request, "load_run", e)
    if not run:
        return error(request, 404)
    if run["kind"] != "SCORING" or run["status"] != "SUCCEEDED":
        return error(request, 409)  # only a finished scoring run can be applied
    if not run["property_id"]:  # a run from before properties, of a company that had none: its answers have nowhere to go
        log_error(request, "apply_run", RuntimeError("the run names no property, so its answers have nowhere to go"))
        return error(request, 409)
    try:
        scores, services, _ = await apply_scoring(request, run, manual=True)
    except StepFailed as e:
        return failed(request, e.step, e.cause)
    return JSONResponse(scores_body(scores, services))
