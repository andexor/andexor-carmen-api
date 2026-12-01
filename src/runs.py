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
import contract
import models
from contract import Items, Page, takes
from core import (
    LATEST_FACTS, OWN_FACTS,
    MOVED,
    NOW,
    RUBRIC_FROM,
    RUBRIC_ORDER,
    StepFailed,
    answer_subject,
    app,
    audit,
    db,
    error,
    failed,
    insert,
    log_error,
    logger,
    page,
    reread,
    still_proposed,
    update,
)
from records import BadBody, RUN_FIELDS, clean, id_list, whole_setting
from roles import READ, WRITE, action
from scores import SCORED_COMPANY, SCORE_TRIES, load_rubric, read_for_scoring, score_writes, scores_body, scores_moved
from scoring import Row, fact_answer, from_fact, measured, points, score, in_use as scoring_in_use

# ---- AI runs: starting them ----------------------------------------------------------------------

# A request only records the runs and puts them on the RUNS queue. The work is done by process_run,
# called from the queue handler in worker.py: work started after a response is cut off at about
# 30 seconds, and research can take longer (discovery D2).

# What a run said about each question, for a person to read: its answers, and the questions it left unknown with a
# note, which have no value. Applying a run and the statistics read ai_run_answer alone.
RUN_ANSWERS = (
    "(SELECT ai_run_id, criterion_id, value, points, probability, rationale, basis, research_value, NULL AS reason, NULL AS leaning,"
    " NULL AS leaning_probability, evidence, evidence_needed, question FROM ai_run_answer"
    " UNION ALL SELECT ai_run_id, criterion_id, NULL, NULL, NULL, note, NULL, NULL, reason, leaning, leaning_probability, evidence,"
    " evidence_needed, question FROM ai_run_unknown)"
)
DETAIL_COLUMNS = ("basis", "research_value", "reason", "leaning", "leaning_probability", "evidence", "evidence_needed", "question")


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
)
RUN_COUNT_COLUMNS = "".join(f" (SELECT COUNT(*) FROM {table} n WHERE n.ai_run_id = r.id AND n.{column} = '{code}') AS {name}," for name, table, column, code in RUN_COUNTS)


RUN_SELECT = (
    f"SELECT{RUN_COUNT_COLUMNS} r.id, r.company_id, r.kind, r.ai_model_id, m.label AS model_label, m.provider, r.model_id_used,"
    " r.input_run_id, r.status, r.fit_score, r.need_score, r.confidence, r.recommendation, r.input_tokens,"
    " r.output_tokens, r.search_count, r.duration_ms, r.model_ms, r.user_rating, r.user_note, r.applied_at,"
    " r.requested_by, r.by_proposals, r.error, r.created_at, r.started_at, r.finished_at"
    " FROM ai_run r JOIN ai_model m ON m.id = r.ai_model_id"
)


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


def new_run(request: Request, company_id: str, kind: str, model: Row, input_run_id: str | None) -> Row:
    return {
        "id": str(uuid.uuid4()),
        "company_id": company_id,
        "kind": kind,
        "ai_model_id": model["id"],
        "model_id_used": model["model_id"],  # kept, so a later change to the model does not rewrite history
        "input_run_id": input_run_id,
        "requested_by": request.state.identity["id"],
    }


async def store_and_queue(request: Request, runs: list[Row], queue_now: list[Row]) -> JSONResponse:
    """Store the runs as QUEUED, put queue_now on the queue, and answer 202 with every run id."""
    database = db(request)
    try:
        await database.batch([insert(database, "ai_run", run) for run in runs])
    except Exception as e:
        return failed(request, "insert_runs", e)
    try:
        for run in queue_now:
            await request.scope["env"].RUNS.send({"run_id": run["id"]})
    except Exception as e:
        log_error(request, "queue_runs", e)
        try:
            # A run that never reached the queue would stay QUEUED forever, so it is failed now.
            marks = ", ".join("?" * len(runs))
            sql = (
                "UPDATE ai_run SET status = 'FAILED', error = 'The run could not be queued', finished_at = ?"
                f" WHERE status = 'QUEUED' AND id IN ({marks})"
            )
            await database.prepare(sql).bind(now_ms(), *[run["id"] for run in runs]).run()
        except Exception as inner:
            log_error(request, "fail_unqueued_runs", inner)
        return error(request, 500)
    return JSONResponse({"run_ids": [run["id"] for run in runs]}, status_code=202)


@app.post("/api/v1/companies/{company_id}/runs", response_model=contract.RunIds, status_code=202)
@action(WRITE)
@takes(contract.StartRunsBody)
async def start_runs(request: Request, company_id: str, body: dict[str, Any]) -> JSONResponse:
    kind, input_run_id = body.get("kind"), body.get("input_run_id")
    try:
        model_ids = id_list(body, "ai_model_ids")
        if kind not in ("RESEARCH", "SCORING") or not model_ids:
            raise BadBody("kind and ai_model_ids are required")
        if input_run_id is not None and (kind != "SCORING" or not isinstance(input_run_id, str)):
            raise BadBody("input_run_id is for a scoring run")
    except BadBody as e:
        return failed(request, "read_runs", e)

    database = db(request)
    try:
        company = await database.prepare("SELECT id FROM company WHERE id = ?").bind(company_id).first()
        models = await usable_models(database, model_ids, "can_research" if kind == "RESEARCH" else "can_score")
        input_ok = True
        if input_run_id is not None:
            # Only a finished research run of the same company can be scored.
            sql = "SELECT 1 AS found FROM ai_run WHERE id = ? AND company_id = ? AND kind = 'RESEARCH' AND status = 'SUCCEEDED'"
            input_ok = bool(await database.prepare(sql).bind(input_run_id, company_id).first())
    except Exception as e:
        return failed(request, "check_runs", e)
    if not company:
        return error(request, 404)
    if models is None or not input_ok:
        return error(request, 400)

    runs = [new_run(request, company_id, kind, model, input_run_id) for model in models]
    return await store_and_queue(request, runs, runs)


@app.post("/api/v1/companies/{company_id}/runs/research-and-score", response_model=contract.RunIds, status_code=202)
@action(WRITE)
@takes(contract.ResearchAndScoreBody)
async def research_and_score(request: Request, company_id: str, body: dict[str, Any]) -> JSONResponse:
    research_id = body.get("research_model_id")
    try:
        scoring_ids = id_list(body, "scoring_model_ids")
        if not isinstance(research_id, str) or not scoring_ids:
            raise BadBody("research_model_id and scoring_model_ids are required")
    except BadBody as e:
        return failed(request, "read_runs", e)

    database = db(request)
    try:
        company = await database.prepare("SELECT id FROM company WHERE id = ?").bind(company_id).first()
        researchers = await usable_models(database, [research_id], "can_research")
        scorers = await usable_models(database, scoring_ids, "can_score")
    except Exception as e:
        return failed(request, "check_runs", e)
    if not company:
        return error(request, 404)
    if researchers is None or scorers is None:
        return error(request, 400)

    # Only the research run is queued now. When it succeeds, process_run queues the scoring runs that wait for it.
    research = new_run(request, company_id, "RESEARCH", researchers[0], None)
    scoring = [new_run(request, company_id, "SCORING", model, research["id"]) for model in scorers]
    return await store_and_queue(request, [research, *scoring], [research])


# ---- AI runs: doing the work ---------------------------------------------------------------------

# Called from the queue, with no request. Nothing here changes the company: a run only records what
# the model proposed, and a timeline entry that it finished.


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


async def call_twice(run: Row, call: Callable[[], Awaitable[Row]]) -> Row:
    """Ask the model. Output that cannot be read is asked for once more, then the run fails."""
    try:
        return await call()
    except ai.BadOutput as e:
        run_log(run["id"], "retry", str(e))
    try:
        return await call()
    except ai.BadOutput as e:
        raise ai.RunError("The model's output could not be read, twice") from e


async def research_statements(env: Any, run: Row, model: Row) -> tuple[list[Any], Row, str]:
    database = env.DB
    company = await database.prepare("SELECT * FROM company WHERE id = ?").bind(run["company_id"]).first()
    known = await database.prepare("SELECT key, value_type FROM enrichment_key").all()
    output = await call_twice(run, lambda: ai.ADAPTERS[model["provider"]].research(env, model, company))
    facts = ai.clean_facts(output.get("facts"), {row["key"]: row["value_type"] for row in known["results"]})
    # A fact that only the checker measures is not proposed, so it cannot be accepted and then answer
    # the measured question in place of the measurement.
    facts = [fact for fact in facts if fact["key"] not in CHECKER_FACTS]
    dossier = str(output.get("dossier") or "").strip()[:200000] or None
    if not facts:
        # A research run with no fact is a failure, so that a job tries the next model.
        raise ai.RunError("The research found no facts about the company")
    statements = [
        insert(database, "ai_run_fact", {"id": str(uuid.uuid4()), "ai_run_id": run["id"], **fact}) for fact in facts
    ]
    return statements, {**output, "dossier": dossier}, f"{len(facts)} facts proposed{ai.skipped_note(output)}"


CHECKER_FACTS = frozenset({"uptime_percent"})  # written by the uptime checker; a model's word for them is not used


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


async def scoring_statements(env: Any, run: Row, model: Row) -> tuple[list[Any], Row, str]:
    database = env.DB
    company = await database.prepare("SELECT * FROM company WHERE id = ?").bind(run["company_id"]).first()
    own_facts: list[Row] = []
    if run["input_run_id"]:
        # The dossier of one research run and all of its facts, accepted or not.
        sql = (
            "SELECT r.dossier, r.search_count, m.label, m.web_search FROM ai_run r JOIN ai_model m ON m.id = r.ai_model_id WHERE r.id = ?"
        )
        source = await database.prepare(sql).bind(run["input_run_id"]).first()
        sql = "SELECT key, value FROM ai_run_fact WHERE ai_run_id = ? ORDER BY key, id"
        facts = await database.prepare(sql).bind(run["input_run_id"]).all()
        text = ai.material(company, facts["results"], source["dossier"] if source else None)
        research, given = research_words(source), facts["results"]
        # A measured question is answered from a stored fact that no research run holds (uptime_percent
        # is written by the checker), so the company's own facts are read as well.
        stored = await database.prepare(LATEST_FACTS).bind(run["company_id"]).all()
        entered = await database.prepare(OWN_FACTS).bind(run["company_id"]).all()
        own_facts = entered["results"]
        known = facts_for_measuring(stored["results"], facts["results"], own_facts)
        of_run = [fact for fact in facts["results"] if fact["key"] not in CHECKER_FACTS]
    else:
        # The company's latest fact for each key.
        facts = await database.prepare(LATEST_FACTS).bind(run["company_id"]).all()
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
    usable = {key: value for key, value in known.items() if key not in disputed - owned}
    told = [answer for answer in (fact_answer(criterion, usable, key_types) for criterion in in_use) if answer]
    found = {answer["criterion_id"] for answer in told}
    from_run = {fact["key"] for fact in of_run}
    keyed = {criterion["id"]: criterion.get("enrichment_key") for criterion in in_use}
    for answer in told:
        key = keyed[answer["criterion_id"]]
        if key in owned:
            origin = "It is a fact that a person entered."
        else:
            origin = f"It is from the research that was scored. {research}" if key in from_run else "It is from the company's stored facts."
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
        raise ai.RunError("None of the model's answers could be used")
    answers += ai.clean_answers([*told, *(from_fact(criterion, known) for criterion in in_use)], in_use)[0]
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
    left: list[Row] = output.get("unknown") or []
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
        noted += f"; {len(unknown)} left unknown, each with a note on the run ({reasons.count('WEAK_EVIDENCE')} weak evidence, {reasons.count('NOT_SURE')} not sure)"
    if differ:
        noted += f"; the research differs from a fact that a person entered for {len(differ)}: {'; '.join(differ)}"
    said = (
        f"{len(answers)} answers{noted}; Fit {scores['fit_score']}, Need {scores['need_score']},"
        f" recommendation {scores['recommendation']}. Nothing was applied"
    )
    return statements, {**output, **scores}, said


async def fail_run(env: Any, run: Row, message: str) -> None:
    """Mark the run FAILED, and with it every run that was waiting to score its dossier.

    All three statements hold only while the run is still QUEUED or RUNNING, the run's own update
    last, so a run that finished or was failed a moment ago gets no second entry and loses no
    waiting run (specs/064-audit3-scheduler-runs/spec.md).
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
        database.prepare("UPDATE ai_run SET status = 'FAILED', error = ?, finished_at = ? WHERE id = ? AND status IN ('QUEUED', 'RUNNING')").bind(
            message, now, run["id"]
        ),
    ]
    await database.batch(statements)


UNREAD_RUN = "The run could not be read from the database and was stopped; see the Worker log"


# The fallback for the setting ai.run.stuck_minutes: a queue consumer cannot work this long, so such a
# run was cut off or its message was lost.
STUCK_RUN_SETTING = "ai.run.stuck_minutes"


STUCK_RUN_MINUTES = 60


STUCK_RUN_FLOOR = 20  # above the longest a queue consumer may work


STUCK_RUN = "The run did not finish and was stopped"


STUCK_RUNS = (
    "SELECT r.*, m.label, m.provider FROM ai_run r JOIN ai_model m ON m.id = r.ai_model_id"
    " WHERE (r.status = 'QUEUED' AND r.created_at < strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?))"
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
        " SELECT ?, r.company_id, 'SYSTEM', upper(substr(r.kind, 1, 1)) || lower(substr(r.kind, 2)) || ' run by ' || m.label || ' failed: ' || ?,"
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
    found = await env.DB.prepare(STUCK_RUNS).bind(age, age).all()
    for run in found["results"]:
        await fail_run(env, run, STUCK_RUN)
    return len(found["results"])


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


async def process_run(env: Any, run_id: str, most_seconds: int | None = None) -> bool:
    """Carry out one queued run. Never raises: a failure is recorded on the run. False when the failure
    could not be recorded, so that the queue delivers the message again and the run is then marked
    as interrupted, not left RUNNING."""
    database = env.DB
    run: Row | None = None
    stored = False  # the run's result is in the database
    try:
        sql = "SELECT r.*, m.label, m.provider FROM ai_run r JOIN ai_model m ON m.id = r.ai_model_id WHERE r.id = ?"
        run = await database.prepare(sql).bind(run_id).first()
        if not run:
            run_log(run_id, "skipped", "no such run")
            return True
        if run["status"] == "RUNNING":
            # Delivered a second time: the first attempt was cut off before it could finish.
            await fail_run(env, run, "The run was interrupted and did not finish")
            return True
        if run["status"] != "QUEUED":
            run_log(run_id, "skipped", f"status {run['status']}")
            return True
        if run["provider"] not in ai.ADAPTERS:
            await fail_run(env, run, "The model's provider has no adapter")
            return True

        started = now_ms()
        # The claim: only one delivery of a message gets the run, so a paid model is not called twice.
        claim = "UPDATE ai_run SET status = 'RUNNING', started_at = ? WHERE id = ? AND status = 'QUEUED' RETURNING id"
        if not await database.prepare(claim).bind(started, run_id).first():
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
            raise ai.RunError(f"The model did not finish within {seconds} seconds") from e
        model_ms = int((time.monotonic() - clock) * 1000)

        tokens_in, tokens_out = ai.token_counts(output)
        finish = (
            "UPDATE ai_run SET status = 'SUCCEEDED', finished_at = ?, dossier = ?, fit_score = ?, need_score = ?,"
            " confidence = ?, recommendation = ?, input_tokens = ?, output_tokens = ?, search_count = ?, model_ms = ?,"
            " model_id_used = COALESCE(?, model_id_used)"
            " WHERE id = ? AND status = 'RUNNING'"  # a run the scheduler stopped meanwhile stays stopped
        )
        results = [output.get(key) for key in ("dossier", "fit_score", "need_score", "confidence", "recommendation")]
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
                await fail_run(env, run, shown)
        except Exception as inner:
            logger.error(json.dumps({"event": "carmen_run", "run_id": run_id, "step": "fail_run", "error": type(inner).__name__}))
            return False
    return True


# ---- AI runs: reading and deciding ---------------------------------------------------------------

@app.get("/api/v1/companies/{company_id}/runs", response_model=Page[contract.RunOut])
@action(READ)
async def list_runs(
    request: Request, company_id: str, limit: int = Query(50, ge=1, le=200), cursor: int = Query(0, ge=0)
) -> JSONResponse:
    sql = f"{RUN_SELECT} WHERE r.company_id = ? ORDER BY r.created_at DESC, r.id LIMIT ? OFFSET ?"
    try:
        company = await db(request).prepare("SELECT id FROM company WHERE id = ?").bind(company_id).first()
        result = await db(request).prepare(sql).bind(company_id, limit + 1, cursor).all()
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
        sql = f"{RUN_SELECT} WHERE r.company_id = ? AND r.kind = 'SCORING' AND r.id IN ({marks})"
        runs = await database.prepare(sql).bind(company_id, *wanted).all()
        sql = f"SELECT * FROM {RUN_ANSWERS} WHERE ai_run_id IN ({marks})"
        answers = await database.prepare(sql).bind(*wanted).all()
        sql = "SELECT criterion_id, value, points, source, ai_run_id FROM rubric_answer WHERE company_id = ?"
        effect = await database.prepare(sql).bind(company_id).all()
        criteria = await database.prepare(f"SELECT c.* {RUBRIC_FROM} {RUBRIC_ORDER}").all()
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
            sql = "SELECT id, key, value, source_url, notes, decision FROM ai_run_fact WHERE ai_run_id = ? ORDER BY key, id"
            facts = await database.prepare(sql).bind(run_id).all()
            return JSONResponse({**run, "dossier": dossier["dossier"], "facts": facts["results"]})
        sql = (
            "SELECT a.criterion_id, c.section, c.service_id, c.prompt, c.answer_type, a.value, a.points, a.probability,"
            f" a.rationale, {', '.join(f'a.{column}' for column in DETAIL_COLUMNS)} FROM {RUN_ANSWERS} a JOIN rubric_criterion c ON c.id = a.criterion_id"
            " LEFT JOIN service s ON s.id = c.service_id WHERE a.ai_run_id = ?"
            " ORDER BY c.section = 'NEED', s.sort_order, s.id, c.sort_order, c.id"
        )
        answers = await database.prepare(sql).bind(run_id).all()
        sql = (
            "SELECT x.service_id, s.name, s.offered, x.need_score, x.confidence FROM ai_run_service x"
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
        for fact_id, decision in decisions.items():
            fact = open_facts[fact_id]
            statements.append(database.prepare("UPDATE ai_run_fact SET decision = ? WHERE id = ?").bind(decision, fact_id))
            if decision == "ACCEPTED":
                # An accepted fact becomes one of the company's facts, and keeps where it came from.
                accepted = {
                    "id": str(uuid.uuid4()),
                    "company_id": run["company_id"],
                    "key": fact["key"],
                    "value": fact["value"],
                    "source": "AI",
                    "source_detail": fact["source_url"],
                    "notes": fact["notes"],
                    "ai_run_id": run_id,
                }
                statements.append(insert(database, "enrichment_fact", accepted))
        if statements:
            await database.batch(statements)
        sql = "SELECT id, key, value, source_url, notes, decision FROM ai_run_fact WHERE ai_run_id = ? ORDER BY key, id"
        facts = await database.prepare(sql).bind(run_id).all()
    except Exception as e:
        return failed(request, "decide_facts", e)
    return JSONResponse({"items": facts["results"]})


async def apply_scoring(request: Request, run: Row) -> tuple[Row, list[Row]]:
    """Make a finished scoring run's answers the company's answers, and store the scores that follow.
    Returns the scores and the services. Raises StepFailed. Written once: a person applies a run
    through apply_run, and the proposals job applies its own (specs/025-service-proposals/spec.md)."""
    database, run_id, company_id = db(request), run["id"], run["company_id"]
    for attempt in range(SCORE_TRIES):
        try:
            # One read, so the answers, the rubric, and the company's mark are of one moment.
            criteria, services, thresholds, (found, stored, given) = await read_for_scoring(
                database,
                database.prepare(f"{SCORED_COMPANY} WHERE id = ?").bind(company_id),
                database.prepare("SELECT criterion_id, value FROM rubric_answer WHERE company_id = ?").bind(company_id),
                database.prepare("SELECT criterion_id, value FROM ai_run_answer WHERE ai_run_id = ?").bind(run_id),
            )
            company = found[0]
        except Exception as e:
            raise StepFailed("load_run", e) from e

        by_id = {criterion["id"]: criterion for criterion in criteria}
        old: Row = {row["criterion_id"]: row["value"] for row in stored}
        new: Row = {}
        try:
            sql = (
                "INSERT INTO rubric_answer (company_id, criterion_id, value, points, source, ai_run_id, answered_by)"
                " VALUES (?, ?, ?, ?, 'AI', ?, ?)"
            )
            caller = request.state.identity["id"]
            inserts: list[Any] = []
            for row in given:
                # Points are computed again, in case the rubric changed since the run.
                earned = points(by_id[row["criterion_id"]], row["value"])
                if earned is not None:
                    new[row["criterion_id"]] = row["value"]
                    inserts.append(database.prepare(sql).bind(company_id, row["criterion_id"], row["value"], earned, run_id, caller))
            # The current answer stays when the run has none for its question, whoever or whatever gave it.
            final = {**old, **new}
            # An answer that changes is an edit, and is recorded first. A first answer is not.
            before = {key: value for key, value in old.items() if final[key] != value}
            after = {key: final[key] for key in before}
            scores = score(criteria, final, services, thresholds)
            prompts = {key: by_id[key]["prompt"] for key in before}
            statements = await audit(request, "the answers", company_id, before, after, answer_subject(prompts, run["model_label"])) if after else []
            # The write holds the rule itself: it removes only the answers that this run replaces.
            removed = "DELETE FROM rubric_answer WHERE company_id = ? AND criterion_id IN (SELECT value FROM json_each(?))"
            statements.append(database.prepare(removed).bind(company_id, json.dumps(list(new))))
            statements += inserts
            statements += score_writes(request, company, scores)
            statements.append(database.prepare(f"UPDATE ai_run SET applied_at = {NOW} WHERE id = ?").bind(run_id))
            await database.batch(statements)
        except Exception as e:
            if attempt + 1 < SCORE_TRIES and await scores_moved(database, [company]):
                # Another writer was first: read again, and apply the run to what is stored now.
                logger.info(json.dumps({"event": "carmen_scores_again", "step": "apply_run", "company_id": company_id}))
                continue
            raise StepFailed("apply_run", e) from e
        return scores, services
    raise StepFailed("apply_run", RuntimeError("the scores kept changing"))  # not reached: the last try raises


@app.post("/api/v1/runs/{run_id}/apply", response_model=contract.Scores)
@action(WRITE)
async def apply_run(request: Request, run_id: str) -> JSONResponse:
    try:
        run = await db(request).prepare(f"{RUN_SELECT} WHERE r.id = ?").bind(run_id).first()
    except Exception as e:
        return failed(request, "load_run", e)
    if not run:
        return error(request, 404)
    if run["kind"] != "SCORING" or run["status"] != "SUCCEEDED":
        return error(request, 409)  # only a finished scoring run can be applied
    try:
        scores, services = await apply_scoring(request, run)
    except StepFailed as e:
        return failed(request, e.step, e.cause)
    return JSONResponse(scores_body(scores, services))
