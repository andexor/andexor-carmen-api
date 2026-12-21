# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""Stored scores and the rescore job. The arithmetic is in scoring.py, which is pure.
"""

import json
import uuid
from datetime import UTC, datetime
from typing import Any, cast

from fastapi import Request

import notify
from core import NOW, RUBRIC_OFFERINGS, RUBRIC_SERVICES, claim_job, db, finish_job, insert, job_request, log_change, log_error, logger, with_links
from outbox import notification
from records import whole_setting
from scoring import Row, notable, points, score_company

# ---- Scores --------------------------------------------------------------------------------------

# The arithmetic is in scoring.py. Here the rubric is read, and the scores are written.

SERVICE_SCORES_OF = (
    "SELECT cs.service_id, s.name, s.offered, cs.fit_score, cs.need_score, cs.confidence, cs.recommendation, cs.property_id FROM company_service cs"
    " JOIN service s ON s.id = cs.service_id WHERE cs.company_id = ? ORDER BY cs.need_score DESC, s.sort_order, s.id"
)


async def read_for_scoring(database: Any, *more: Any) -> tuple[list[Row], list[Row], dict[str, float], list[list[Row]]]:
    """Every criterion, every service with its offerings, the score thresholds, and the rows of each further statement,
    read on every call and in one batch. One batch is one moment of the database, so a writer of
    scores sees the rubric, the answers, and the company's mark as they were together
    (specs/039-score-version-mark/spec.md)."""
    results = await database.batch(
        [
            database.prepare(f"SELECT c.*, {RUBRIC_SERVICES}, {RUBRIC_OFFERINGS} FROM rubric_criterion c"),
            database.prepare("SELECT * FROM service"),
            database.prepare("SELECT key, value FROM setting WHERE key LIKE 'score.%'"),
            database.prepare("SELECT * FROM service_offering"),
            *more,
        ]
    )
    # An offering is read under its service, where score looks for it (specs/114-offerings/spec.md).
    services: list[Row] = [
        {**service, "offerings": [offering for offering in results[3]["results"] if offering["service_id"] == service["id"]]} for service in results[1]["results"]
    ]
    thresholds: dict[str, float] = {}
    for row in results[2]["results"]:
        try:
            thresholds[row["key"]] = float(row["value"])
        except ValueError:
            pass  # a setting that is not a number falls back to the default
    criteria = with_links(results[0]["results"])
    unlinked = [row["id"] for row in criteria if row["section"] == "NEED" and not row["service_ids"]]
    if unlinked:
        # The database refuses to take the last service from a NEED question, so this is one that was made without any. It is in no score.
        logger.error(json.dumps({"event": "carmen_error", "step": "read_rubric", "description": "NEED questions with no service are ignored", "criterion_ids": unlinked}))
    return criteria, services, thresholds, [result["results"] for result in results[4:]]


async def load_rubric(database: Any) -> tuple[list[Row], list[Row], dict[str, float]]:
    """Every criterion, every service, and the score thresholds, for a caller that writes no scores."""
    criteria, services, thresholds, _ = await read_for_scoring(database)
    return criteria, services, thresholds


# A company's scores are written only while its mark, score_token, is the one the writer read with
# the answers and the rubric; every write gives a new mark. This statement fails when the mark has
# moved (json_extract of a broken text), and a failed statement undoes its whole batch. The writer
# then reads again and redoes its work, at most SCORE_TRIES times in all.
SCORE_GUARD = "SELECT json_extract(CASE WHEN score_token IS ? THEN '{}' ELSE '{' END, '$') FROM company WHERE id = ?"


SCORE_TRIES = 5  # enough for five writers of one company at the same moment; measured on the preview


# What a writer of scores reads of the company. score_writes needs all of it.
SCORED_COMPANY = (
    "SELECT id, name, (SELECT p.domain FROM property p WHERE p.company_id = company.id AND p.is_primary = 1) AS domain,"
    " fit_score, need_score, recommendation, score_token, lead_service_id,"
    " (SELECT name FROM service WHERE id = company.lead_service_id) AS lead_service_name FROM company"
)


# The scores of one property, written by score_writes alone. A property that was deleted since the read gets none.
PROPERTY_SERVICE = (
    "INSERT INTO property_service (property_id, service_id, fit_score, need_score, confidence, recommendation)"
    " SELECT ?1, ?2, ?3, ?4, ?5, ?6 WHERE EXISTS (SELECT 1 FROM property WHERE id = ?1)"
)
PROPERTY_OFFERING = (
    "INSERT INTO property_offering (property_id, offering_id, need_score, confidence)"
    " SELECT ?1, ?2, ?3, ?4 WHERE EXISTS (SELECT 1 FROM property WHERE id = ?1)"
)
PROPERTY_SCORES = (
    "UPDATE property SET fit_score = ?, need_score = ?, confidence = ?, recommendation = ?, lead_service_id = ?,"
    f" scored_at = {NOW}, updated_at = {NOW} WHERE id = ? AND company_id = ?"
)


# What a writer of scores reads of a company's properties: what scoring.combine needs.
SCORED_PROPERTIES = "SELECT id, company_id, is_primary, created_at, ownership FROM property"


# The answers of every property of a company, which a writer of its scores reads with SCORED_COMPANY.
COMPANY_ANSWERS = "SELECT property_id, criterion_id, value FROM rubric_answer WHERE property_id IN (SELECT id FROM property WHERE company_id = ?)"


# The companies with an answer, which a rescoring of all reads.
ANSWERED = "SELECT p.company_id FROM rubric_answer a JOIN property p ON p.id = a.property_id"


def answers_by_property(rows: list[Row]) -> dict[str, dict[str, Any]]:
    """The answers of COMPANY_ANSWERS (or rows with the same columns), by property and then by question."""
    answers: dict[str, dict[str, Any]] = {}
    for row in rows:
        answers.setdefault(row["property_id"], {})[row["criterion_id"]] = row["value"]
    return answers


async def scores_moved(database: Any, companies: list[Row]) -> bool:
    """Whether another writer wrote the scores of one of these companies, or deleted one, since they
    were read, in one query. A batch that failed is
    then no error. False when it cannot be told, and the failure stands."""
    try:
        ids = [company["id"] for company in companies]
        sql = f"SELECT id, score_token FROM company WHERE id IN ({', '.join('?' * len(ids))})"
        found = await database.prepare(sql).bind(*ids).all()
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_error", "step": "check_score_marks", "error": type(e).__name__, "description": str(e)}))
        return False
    now = {row["id"]: row["score_token"] for row in found["results"]}
    return any(company["id"] not in now or now[company["id"]] != company["score_token"] for company in companies)


def score_writes(request: Request, company: Row, scores: Row) -> list[Any]:
    """The statements that store a company's scores, with a timeline entry when the change is notable: the
    scores of each of its properties, for each service and offering (specs/126-properties/spec.md), and the
    company's combined scores, for each service and offering, the lead service, and the company's own, which are
    the lead's. Nothing else writes property_service, property_offering, company.lead_service_id, or a row of
    company_service (specs/110-service-scores/spec.md).

    company is a row of SCORED_COMPANY: the id, the scores before the change, and the mark that was read with the
    answers. scores is what scoring.score_company gives, with the scores of every property under "properties".
    The statements go through only while the company's mark is still the stored one: one mark holds the scores of
    all its properties, because each of them can change the combined scores.
    """
    database, company_id = db(request), company["id"]
    statements = [
        database.prepare(SCORE_GUARD).bind(company["score_token"], company_id),
        database.prepare("DELETE FROM property_service WHERE property_id IN (SELECT id FROM property WHERE company_id = ?)").bind(company_id),
        database.prepare("DELETE FROM property_offering WHERE property_id IN (SELECT id FROM property WHERE company_id = ?)").bind(company_id),
    ]
    for property_id, own_scores in cast(dict[str, Row], scores.get("properties", {})).items():
        # A property deleted since the read has no row to hold its scores, and is left out.
        for service_id, own in own_scores["services"].items():
            values = [own[key] for key in ("fit_score", "need_score", "confidence", "recommendation")]
            statements.append(database.prepare(PROPERTY_SERVICE).bind(property_id, service_id, *values))
        for offering_id, own in own_scores.get("offerings", {}).items():
            statements.append(database.prepare(PROPERTY_OFFERING).bind(property_id, offering_id, own["need_score"], own["confidence"]))
        values = [own_scores[key] for key in ("fit_score", "need_score", "confidence", "recommendation", "lead_service_id")]
        statements.append(database.prepare(PROPERTY_SCORES).bind(*values, property_id, company_id))
    statements.append(database.prepare("DELETE FROM company_service WHERE company_id = ?").bind(company_id))
    for service_id, own in scores["services"].items():
        row = {"company_id": company_id, "service_id": service_id, **own}
        statements.append(insert(database, "company_service", row))
    # The Need of each offering, in the same batch and under the same mark (specs/114-offerings/spec.md).
    statements.append(database.prepare("DELETE FROM company_offering WHERE company_id = ?").bind(company_id))
    for offering_id, own in scores.get("offerings", {}).items():
        statements.append(insert(database, "company_offering", {"company_id": company_id, "offering_id": offering_id, **own}))
    sql = (
        "UPDATE company SET fit_score = ?, need_score = ?, confidence = ?, recommendation = ?, lead_service_id = ?, score_token = ?,"
        f" scored_at = {NOW}, updated_at = {NOW} WHERE id = ?"
    )
    values = [scores[key] for key in ("fit_score", "need_score", "confidence", "recommendation", "lead_service_id")]
    statements.append(database.prepare(sql).bind(*values, str(uuid.uuid4()), company_id))
    if notable(company, scores):

        def moved(key: str) -> str:
            return f"from {company.get(key) if company.get(key) is not None else 'nothing'} to {scores[key] if scores[key] is not None else 'nothing'}"

        sentences: list[str] = []
        # A new lead service with the same numbers says only that: no "from 40 to 40".
        if any(company.get(key) != scores[key] for key in ("fit_score", "need_score", "recommendation")):
            sentences.append(f"The scores have changed: Fit {moved('fit_score')}, Need {moved('need_score')}, and the recommendation {moved('recommendation')}.")
        if company.get("lead_service_id") != scores["lead_service_id"]:
            # By name, as a person reads it. A service whose name cannot be read is named by its id.
            was, now = (row.get("lead_service_name") or row.get("lead_service_id") or "nothing" for row in (company, scores))
            sentences.append(f"The lead service has changed from {was} to {now}.")
        change = " ".join(sentences)
        log_change(request, change, company_id)
        entry = {
            "id": str(uuid.uuid4()),
            "company_id": company_id,
            "kind": "SCORE_CHANGE",
            "body": change,
            "created_by": request.state.identity["id"],
        }
        statements.append(insert(database, "activity", entry))
    return statements


async def rescore_company(request: Request, company_id: str) -> None:
    """Recompute and store one company's scores from what is stored: after a change that moves its combined scores and
    no answer, such as the removal of a property (specs/126-properties/spec.md). It never raises: the change is stored, and a failure is in the Worker log, until the next rescoring."""
    database = db(request)
    for attempt in range(SCORE_TRIES):
        company: Row | None = None
        try:
            criteria, services, thresholds, (found, rows, holdings) = await read_for_scoring(
                database,
                database.prepare(f"{SCORED_COMPANY} WHERE id = ?").bind(company_id),
                database.prepare(COMPANY_ANSWERS).bind(company_id),
                database.prepare(f"{SCORED_PROPERTIES} WHERE company_id = ?").bind(company_id),
            )
            if not found:
                return
            company = found[0]
            await database.batch(score_writes(request, company, score_company(criteria, answers_by_property(rows), services, thresholds, holdings)))
            return
        except Exception as e:
            if company and attempt + 1 < SCORE_TRIES and await scores_moved(database, [company]):
                continue
            log_error(request, "rescore_company", e)
            return


# The setting that says every score must be recomputed (specs/034-rescore-retry/spec.md). Empty: nothing waits.
RESCORE = "rescore.requested"


# How many times in a row the waiting rescoring failed, and after how many it is stopped
# (specs/053-rescore-failures/spec.md). The constant is the fallback for a missing setting.
RESCORE_FAILURES = "rescore.failures"


RESCORE_ATTEMPTS = "rescore.max_attempts"


MAX_RESCORE_ATTEMPTS = 1  # no retry (specs/054-rescore-no-retry/spec.md)


class RescoreFailed(RuntimeError):
    """A rescoring that did not write every company. left: the id and name of each one whose scores
    could not be written. aborted: it stopped at its first failed batch, and not_reached companies
    were not written after it."""

    def __init__(self, left: list[Row], cause: Exception | None, aborted: bool = False, not_reached: int = 0) -> None:
        super().__init__(f"{len(left)} companies could not be rescored" + (f", and {not_reached} were not reached" if aborted else ""))
        self.left, self.cause, self.aborted, self.not_reached = left, cause, aborted, not_reached


def rescore_mark(database: Any) -> Any:
    """A statement that records that every score must be recomputed. It goes in the same batch as the
    change that makes it necessary, so the two are stored together or not at all. rescore_all clears it.

    The value is the time and a tag: two requests never write the same value, so a rescoring can
    clear its own request and leave a later one. With no such setting the statement changes nothing.
    """
    value = f"{datetime.now(UTC):%Y-%m-%dT%H:%M:%SZ} {uuid.uuid4().hex[:8]}"
    # A new request starts with no failures, so a rescoring that was stopped is tried again.
    sql = f"UPDATE setting SET value = CASE key WHEN ?2 THEN ?1 ELSE '0' END, updated_at = {NOW} WHERE key IN (?2, ?3)"
    return database.prepare(sql).bind(value, RESCORE, RESCORE_FAILURES)


# The switch for automatic rescoring (specs/040-rescore-switch/spec.md): ON, or OFF while the rubric is edited.
RESCORE_AUTO = "rescore.auto"


async def rescore_after(request: Request) -> None:
    """Queue the rescoring of every company after a change that moves every score, unless automatic
    rescoring is switched off (specs/051-rescore-on-queue/spec.md). The change has recorded the request
    with rescore_mark, so nothing is lost: with the switch OFF the rescoring runs when it is ON again,
    and when the message cannot be sent the scheduler rescores. A missing setting is ON."""
    try:
        found = await db(request).prepare("SELECT value FROM setting WHERE key = ?").bind(RESCORE_AUTO).first()
    except Exception as e:
        # The change is stored. Left to the scheduler, which reads the switch itself within the hour.
        log_error(request, "read_rescore_switch", e)
        return
    if found and found["value"] == "OFF":
        return
    await queue_rescore(request.scope["env"])


async def queue_rescore(env: Any, force: bool = False) -> bool:
    """Put the rescore job on the queue, and say whether that worked. It never raises: the request
    is stored, so a message that cannot be sent is logged, and the scheduler queues the job in its
    next run while the switch is ON. force: a person asked, so the switch is not looked at
    (specs/052-recompute-on-queue/spec.md)."""
    try:
        await env.RUNS.send({"rescore": True, "force": force})
        return True
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_error", "step": "queue_rescore", "error": type(e).__name__, "description": str(e)}))
        return False


def rescore_due(settings: dict[str, str]) -> bool:
    """Whether a rescore job waits and may run by itself: a request is set, the switch is not OFF,
    and the job was not stopped after a failure (specs/053-rescore-failures/spec.md)."""
    failures = whole_setting(settings.get(RESCORE_FAILURES), 0)
    stopped = failures >= whole_setting(settings.get(RESCORE_ATTEMPTS), MAX_RESCORE_ATTEMPTS, 1)
    return bool(settings.get(RESCORE)) and settings.get(RESCORE_AUTO) != "OFF" and not stopped


async def process_rescore(env: Any, force: bool = False, redelivered: bool = False, delivery: str = "") -> None:
    """The queued rescoring, run by the queue handler. It never raises."""
    await rescore_job(env, "queue", force, redelivered, delivery)


RESCORE_CLAIM = "rescore"
RESCORE_MINUTES = 20  # longer than a queue delivery may run
# A second row of job_claim: unfinished from the moment a job that was cut off is tried again until a
# job records how it ended (specs/100-rescore-cut-off-retry/spec.md).
RESCORE_RETRY = "rescore.retry"


async def take_retry(database: Any, mine: str) -> bool:
    """Take the one retry of a job that was cut off, and say whether it was there to take. The test and
    the taking are one statement."""
    sql = (
        "INSERT INTO job_claim (key, holder, claimed_at) VALUES (?1, ?2, ?2) ON CONFLICT (key) DO UPDATE SET"
        " holder = ?2, claimed_at = ?2, done_at = NULL WHERE done_at IS NOT NULL RETURNING key"
    )
    found = await database.prepare(sql).bind(RESCORE_RETRY, mine).all()
    return bool(found["results"])


async def rescore_job(env: Any, job: str, force: bool = False, redelivered: bool = False, delivery: str = "") -> int | None:
    """One attempt at the waiting rescoring, on the queue. It never raises. job names who runs it, for
    the log and the email; the scheduler never calls this, it only puts the job on the queue.

    Returns how many companies were rescored, 0 when there was nothing to do, and None when the
    attempt failed. There is nothing to do when no request waits (an earlier attempt carried it
    out), when the switch is OFF unless a person asked (force), and when the rescoring has failed
    rescore.max_attempts times: then it is stopped until a new request (specs/053-rescore-failures/spec.md).
    """
    database = env.DB
    try:
        keys = (RESCORE, RESCORE_AUTO, RESCORE_FAILURES, RESCORE_ATTEMPTS, "digest.recipient")
        found = await database.prepare(f"SELECT key, value FROM setting WHERE key IN ({', '.join('?' * len(keys))})").bind(*keys).all()
        settings: dict[str, str] = {row["key"]: row["value"] for row in found["results"]}
        failures = whole_setting(settings.get(RESCORE_FAILURES), 0)
        limit = whole_setting(settings.get(RESCORE_ATTEMPTS), MAX_RESCORE_ATTEMPTS, 1)
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_error", "step": "read_rescore_settings", "error": type(e).__name__, "description": str(e)}))
        return None
    # A person's own message, not the queue's repeat of one whose job was cut off: that would be a retry.
    asks = force and not redelivered
    if not settings.get(RESCORE) or (not force and settings.get(RESCORE_AUTO) == "OFF") or (failures >= limit and not asks):
        return 0
    # One rescore job at a time: two would refuse each other's writes until one gave up and switched
    # rescoring OFF (specs/078-audit6-patterns/spec.md).
    try:
        # When another job holds the claim, a person's request is marked on it, and that job queues the work.
        # The holder is the message, which is the same in every delivery of it: the repeat of a delivery that
        # the platform cancelled takes over its own claim at once (specs/084-claim-redelivery/spec.md).
        holder = delivery or str(uuid.uuid4())
        outcome, mine = await claim_job(database, RESCORE_CLAIM, holder, RESCORE_MINUTES, redelivered=redelivered, ask=asks)
        if outcome == "BUSY":
            logger.info(json.dumps({"event": "carmen_rescore_busy", "job": job}))
            return 0
        cut = outcome == "CUT_OFF"
        retry = cut and await take_retry(database, mine)
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_error", "step": "claim_rescore", "error": type(e).__name__, "description": str(e)}))
        return None
    count: int | None = None
    if retry:
        # The platform ended the last job before it could record anything. Nothing says the work is at
        # fault, and it is safe to repeat, so it is tried once more.
        record = {"event": "carmen_rescore_cut_off", "job": job, "requested": settings.get(RESCORE), "detail": "the earlier rescore job was cut off before it finished, and is tried once more"}
        logger.error(json.dumps(record))
        outcome = "OURS"
    if outcome == "CUT_OFF":
        # Cut off twice in a row. That is a failure: with no record of it, the scheduler would start the
        # same work again every hour.
        failures += 1
        await rescore_failed(env, job, RuntimeError("the rescore job was cut off twice in a row before it finished"), settings, failures, limit)
    if outcome != "CUT_OFF" or asks:  # a person who asks now is not answered with the earlier job's failure
        try:
            count = await rescore_all(job_request(env, job))
        except Exception as e:
            await rescore_failed(env, job, e, settings, failures + 1, limit)
    if cut:
        try:
            # This job recorded how it ended, so the next one that is cut off has a retry again. Only the
            # holder of the claim gives it back.
            sql = f"UPDATE job_claim SET done_at = {NOW} WHERE key = ?1 AND done_at IS NULL AND EXISTS (SELECT 1 FROM job_claim WHERE key = ?2 AND claimed_at = ?3)"
            await database.prepare(sql).bind(RESCORE_RETRY, RESCORE_CLAIM, mine).run()
        except Exception as e:
            # Left taken: the next job that is cut off is then not tried again, and is reported.
            logger.error(json.dumps({"event": "carmen_error", "step": "release_rescore_retry", "error": type(e).__name__, "description": str(e)}))
    try:
        asked = await finish_job(database, RESCORE_CLAIM, mine)
        # A change that came while this job worked left its own request. A person who asked meanwhile
        # gets an attempt of their own, also when this job failed.
        if asked or (count is not None and settings.get(RESCORE_AUTO) != "OFF"):
            left = await database.prepare("SELECT value FROM setting WHERE key = ?").bind(RESCORE).first()
            if left and left["value"] and (left["value"] != settings[RESCORE] or (asked and count is None)):
                await queue_rescore(env, asked)
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_error", "step": "finish_rescore", "error": type(e).__name__, "description": str(e)}))
    if count is None:
        return None
    logger.info(json.dumps({"event": "carmen_rescored", "job": job, "companies": count}))
    if failures:
        try:
            await database.prepare(f"UPDATE setting SET value = '0', updated_at = {NOW} WHERE key = ?").bind(RESCORE_FAILURES).run()
        except Exception as e:
            logger.error(json.dumps({"event": "carmen_error", "step": "clear_rescore_failures", "error": type(e).__name__, "description": str(e)}))
    return count


async def rescore_failed(env: Any, job: str, error: Exception, settings: dict[str, str], attempt: int, limit: int) -> None:
    """Record a failed attempt at a rescoring. It never raises.

    Every failure goes to the Worker log first and is counted in rescore.failures. The last one
    allowed also switches automatic rescoring OFF (rescore.auto), goes on the timeline of each
    company whose scores could not be written, and into one email. A rescoring that was aborted is
    the last one at once: it is not tried again. Turning the switch ON starts it again.
    """
    known = isinstance(error, RescoreFailed)  # otherwise it failed outside its batches: reading the rubric, say
    left: list[Row] = error.left if isinstance(error, RescoreFailed) else []
    aborted = isinstance(error, RescoreFailed) and error.aborted
    not_reached = error.not_reached if isinstance(error, RescoreFailed) else 0
    cause = (error.cause if isinstance(error, RescoreFailed) else None) or error
    reason = f"{type(cause).__name__}: {cause}"[:300]
    final = aborted or attempt >= limit
    record = {
        "event": "carmen_rescore_failed",
        "job": job,
        "attempt": attempt,
        "max_attempts": limit,
        "stopped": final,
        "aborted": aborted,
        "failure": str(error),
        "error": type(cause).__name__,
        "description": str(cause),
        "requested": settings.get(RESCORE),
        "companies_left": len(left),
        "companies_not_reached": not_reached,
        "companies": left[:100],  # the id and the name of each; the rest are in the batch lines before this one
    }
    logger.error(json.dumps(record, default=str))
    database = env.DB
    try:
        # An aborted rescoring counts as all its attempts, so it is not tried again.
        count = f"'{limit}'" if aborted else "CAST(CAST(value AS INTEGER) + 1 AS TEXT)"
        # The count is also the gate: of two jobs that fail at the same moment, only the one whose
        # write counts reports the failure.
        counting = f"UPDATE setting SET value = {count}, updated_at = {NOW} WHERE key = ? AND CAST(value AS INTEGER) < ? RETURNING key"
        statements = [database.prepare(counting).bind(RESCORE_FAILURES, limit)]
        if final:
            # The switch goes OFF with the count, in one transaction, so a stopped job is never left with
            # the switch ON: nothing rescores until a person has found the cause and turns it ON.
            change = "The value of the setting rescore.auto has been set to OFF, because the rescore job failed and was stopped."
            logger.info(json.dumps({"event": "carmen_audit", "change": change, "company_id": None, "by": None, "request_id": job}))
            statements.append(database.prepare(f"UPDATE setting SET value = 'OFF', updated_at = {NOW} WHERE key = ?").bind(RESCORE_AUTO))
        results = await database.batch(statements)
        if not results[0]["results"]:
            return  # another job counted this failure and reports it
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_error", "step": "count_rescore_failure", "error": type(e).__name__, "description": str(e)}))
    if not final:
        return
    for start in range(0, len(left), 50):  # each batch is one query against the limit of an invocation
        entries = [
            {
                "id": str(uuid.uuid4()),
                "company_id": company["id"],
                "kind": "SYSTEM",
                "body": rescore_entry(company["name"], reason),
            }
            for company in left[start : start + 50]
        ]
        try:
            await database.batch([insert(database, "activity", entry) for entry in entries])
        except Exception as e:
            ids = [entry["company_id"] for entry in entries]
            logger.error(json.dumps({"event": "carmen_error", "step": "record_rescore_failure", "error": type(e).__name__, "description": str(e), "company_ids": ids}))
    try:
        recipient = settings.get("digest.recipient", "")
        if not recipient:
            raise notify.NotifyError("the setting digest.recipient is missing, so nothing is sent")
        names = [f"- {company['name']} ({company['id']})" for company in left[:50]]
        if len(left) > 50:
            names.append(f"- and {len(left) - 50} more, named in the Worker log")
        subject, body = notify.render(
            "rescore_failed",
            how=rescore_how(known, aborted),
            count=f"{len(left) + not_reached} companies" if left else "the companies",
            not_reached=str(not_reached) if known else "not known",
            reason=reason,
            requested=settings.get(RESCORE, ""),
            job=job,
            companies=notify.block(names) if names else "None: the job failed before it wrote any company.",
        )
        await notification(env, notify.provider(getattr(env, "EMAIL_PROVIDER", None)), "RESCORE_FAILED", recipient, subject, body)
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_error", "step": "email_rescore_failure", "error": type(e).__name__, "description": str(e)}))


async def rescore_all(request: Request) -> int:
    """Recompute and store the scores of every company that has answers, for each of its properties and combined.
    Returns how many companies.

    Called only by rescore_job, on the queue. Stored points are brought up to date too.
    """
    # shortcut: one invocation reads every answer and writes every company, a few companies to a batch;
    # rescore a page of companies per queue message before the scored companies reach a few thousand
    database = db(request)
    # Read before the rubric: a change stored after this point writes another value, which is not cleared.
    mark = await database.prepare("SELECT value FROM setting WHERE key = ?").bind(RESCORE).first()
    waiting: set[str] | None = None  # the companies whose scores are still to be written; None: all that have answers
    count = 0
    problem: Exception | None = None
    names: dict[str, str] = {}  # every company of this rescoring, by id
    done: set[str] = set()

    def named(ids: set[str]) -> list[Row]:
        return [{"id": company_id, "name": name} for company_id, name in names.items() if company_id in ids]

    for _ in range(SCORE_TRIES):
        criteria, services, thresholds, (rows, found, holdings) = await read_for_scoring(
            database,
            database.prepare("SELECT p.company_id, a.property_id, a.criterion_id, a.value, a.points FROM rubric_answer a JOIN property p ON p.id = a.property_id"),
            database.prepare(f"{SCORED_COMPANY} WHERE id IN ({ANSWERED})"),
            database.prepare(f"{SCORED_PROPERTIES} WHERE company_id IN ({ANSWERED})"),
        )
        by_id = {criterion["id"]: criterion for criterion in criteria}
        answers = answers_by_property(rows)
        properties: dict[str, list[Row]] = {}  # by company: every property, so one that lost its answers loses its scores
        for row in holdings:
            properties.setdefault(row["company_id"], []).append(row)
        pending: list[Any] = []
        new_points: dict[str, list[Any]] = {}  # by company: they go in the batch that holds its scores
        for row in rows:
            earned = points(by_id[row["criterion_id"]], row["value"])
            if earned is not None and abs(earned - row["points"]) > 1e-9:
                sql = "UPDATE rubric_answer SET points = ? WHERE property_id = ? AND criterion_id = ?"
                new_points.setdefault(row["company_id"], []).append(database.prepare(sql).bind(earned, row["property_id"], row["criterion_id"]))
        companies: list[Row] = [company for company in found if waiting is None or company["id"] in waiting]
        if waiting is None:
            count = len(companies)
            names = {company["id"]: company.get("name") or company.get("domain") or company["id"] for company in companies}
        waiting = set()
        ids: list[str] = []
        for company in [*companies, None]:  # None: the end, where what is left is written
            if company:
                pending += new_points.get(company["id"], [])
                scores = score_company(criteria, answers, services, thresholds, properties.get(company["id"], []))
                pending += score_writes(request, company, scores)
                ids.append(company["id"])
            if pending and (company is None or len(pending) >= 50):  # each batch is one transaction; a company's statements stay together
                try:
                    await database.batch(pending)
                    done.update(ids)
                except Exception as e:
                    here = [one for one in companies if one["id"] in ids]
                    if not await scores_moved(database, here):
                        # A real failure. Nothing is tried again: the whole job is aborted at once, before
                        # it asks the database for any other company (specs/054-rescore-no-retry/spec.md).
                        failed_here = [{"id": company_id, "name": names.get(company_id)} for company_id in ids]
                        line = {"event": "carmen_rescore_batch_failed", "error": type(e).__name__, "description": str(e), "companies": failed_here}
                        logger.error(json.dumps(line, default=str))
                        raise RescoreFailed(named(set(ids)), e, True, len(names) - len(done) - len(ids)) from e
                    # No failure: a person's save was first for one of these companies. They are read again.
                    waiting.update(ids)
                    problem = e
                pending, ids = [], []
        if not waiting:
            break
        logger.info(json.dumps({"event": "carmen_rescore_again", "companies": len(waiting), "error": type(problem).__name__}))
    if waiting:
        # Other writers were first SCORE_TRIES times over. The job gives up, and it is reported like a failure.
        raise RescoreFailed(named(waiting), problem) from problem
    if mark and mark["value"]:  # cleared only when it is still the request found above
        try:
            sql = f"UPDATE setting SET value = '', updated_at = {NOW} WHERE key = ? AND value = ?"
            await database.prepare(sql).bind(RESCORE, mark["value"]).run()
        except Exception as e:
            # Every score is written, so this is no failure of the job. The request stays set, and the
            # job runs once more, which changes nothing and clears it.
            logger.error(json.dumps({"event": "carmen_error", "step": "clear_rescore_request", "error": type(e).__name__, "description": str(e)}))
    return count


def rescore_how(known: bool, aborted: bool) -> str:
    """What happened to a rescore job that was stopped, for the email's first sentence."""
    if not known:
        return "failed before it could write the scores of any company"
    if aborted:
        return "was aborted at its first failure"
    return "could not write some companies, because their scores kept being changed by others at the same moment"


def rescore_entry(name: str, reason: str) -> str:
    """The timeline sentence for a company whose scores a stopped rescore job could not write."""
    return f"The scores of the company {name} could not be recomputed and may be out of date. The rescore job was stopped and is not tried again. Reason: {reason}"


def scores_body(scores: Row, services: list[Row]) -> Row:
    """The scores as returned to a caller, with the per-service part in the shape of SERVICE_SCORES_OF."""
    named = {service["id"]: service for service in services}
    per_service = [
        {"service_id": service_id, "name": named[service_id]["name"], "offered": named[service_id]["offered"], **own}
        for service_id, own in scores["services"].items()
    ]
    per_service.sort(key=lambda row: (row["need_score"] is None, -(row["need_score"] or 0)))  # the highest Need first, none last
    lead = scores["lead_service_id"]
    body = {key: value for key, value in scores.items() if not key.startswith("lead_service") and key not in ("offerings", "properties")}
    return {**body, "services": per_service, "lead_service": {"id": lead, "name": named[lead]["name"]} if lead else None}
