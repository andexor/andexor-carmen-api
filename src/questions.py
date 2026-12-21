# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""Questions about a company and their answers (specs/107-questions/spec.md).

Carmen asks one by itself when an applied scoring run gives another recommendation than the run applied
before it (runs.CHANGE_QUESTION, in the batch of the apply). A person asks any number. An answer is an
entry of its own, so two people who answer at the same moment both keep theirs; only its author edits
an entry, and the edit names the version it read. Nothing is deleted by a person: it goes with the company."""

import json
import uuid
from typing import Annotated, Any, Literal

from fastapi import Query, Request
from fastapi.responses import JSONResponse

import contract
import models
from contract import Page, takes
from core import NOW, Cursor, app, audit, db, edit_guard, error, failed, page, read_page, reread
from records import ANSWER_FIELDS, QUESTION_FIELDS, BadBody, clean
from roles import READ, WRITE, action
from scoring import Row

QUESTION_LENGTH = 1000  # the database holds the same limits
ANSWER_LENGTH = 4000

OPEN = "NOT EXISTS (SELECT 1 FROM qna_answer WHERE qna_id = qna.id)"  # a question is open while it has no answer

# A report is a scoring run that was applied. Its two dates let a screen word a question without reading the runs.
REPORT = "json((SELECT json_object('id', id, 'created_at', created_at, 'applied_at', applied_at) FROM ai_run WHERE id = qna.{}))"
ENTRY = "json_object('id', id, 'qna_id', qna_id, 'body', body, 'version', version, 'created_by', created_by, 'created_at', created_at, 'updated_at', updated_at)"
# One shape for a question wherever it is answered: a company's list, the open list, and a company's next question.
QUESTION_JSON = (
    "json_object('id', id, 'company_id', company_id, 'kind', kind, 'ai_run_id', ai_run_id, 'previous_run_id', previous_run_id,"
    " 'from_recommendation', from_recommendation, 'to_recommendation', to_recommendation, 'question', question,"
    " 'created_by', created_by, 'created_at', created_at,"
    " 'company_name', (SELECT name FROM company WHERE id = qna.company_id),"
    f" 'report', {REPORT.format('ai_run_id')}, 'previous_report', {REPORT.format('previous_run_id')},"
    f" 'answers', json((SELECT json_group_array({ENTRY} ORDER BY created_at DESC, id) FROM qna_answer WHERE qna_id = qna.id)))"
)
NEWEST_FIRST = "ORDER BY created_at DESC, id"  # as every list by date (specs/108-newest-first-open-first/spec.md)
QUESTIONS = f"SELECT {QUESTION_JSON} AS item FROM qna"
# The oldest open question of a company, for the company list (app.LIST_EXTRAS).
NEXT_QUESTION = f"(SELECT {QUESTION_JSON} FROM qna WHERE company_id = company.id AND {OPEN} ORDER BY created_at, id LIMIT 1) AS next_question"

# One statement each: the row is written only while what it belongs to exists, so no read comes before it.
# A report named by a question is an applied scoring run of the same company.
ASK = (
    "INSERT INTO qna (id, company_id, kind, ai_run_id, question, created_by) SELECT ?1, id, 'ASKED', ?3, ?4, ?5 FROM company"
    " WHERE id = ?2 AND (?3 IS NULL OR EXISTS (SELECT 1 FROM ai_run r JOIN property p ON p.id = r.property_id WHERE r.id = ?3 AND p.company_id = ?2 AND r.kind = 'SCORING' AND r.applied_at IS NOT NULL))"
    " RETURNING id"
)
ANSWER = "INSERT INTO qna_answer (id, qna_id, body, created_by) SELECT ?1, id, ?3, ?4 FROM qna WHERE id = ?2 RETURNING *"
# An edit is written only to the version it read, and only by the author of the entry.
EDIT = f"UPDATE qna_answer SET body = ?, version = version + 1, updated_at = {NOW} WHERE id = ? AND version = ? AND created_by IS ? RETURNING *"


def text_of(body: dict[str, Any], fields: dict[str, type], key: str, most: int) -> str:
    """The text of a question or an answer from a body. Raises BadBody when there is none or it is too long."""
    text = clean(body, fields).get(key)
    if not text:
        raise BadBody(f"{key} is required")
    if len(text) > most:
        raise BadBody(f"{key} is at most {most} characters")
    return str(text)


def read(result: dict[str, Any]) -> dict[str, Any]:
    """A page of questions whose rows the database built as JSON, with that JSON read."""
    return {**result, "results": [json.loads(row["item"]) for row in result["results"]]}


@app.get("/api/v1/companies/{company_id}/questions", response_model=Page[contract.Question])
@action(READ)
async def list_questions(
    request: Request,
    company_id: str,
    status: Annotated[
        Literal["OPEN", "ALL"],
        Query(description="OPEN, the default: only the questions with no answer yet. ALL: the answered ones too."),
    ] = "OPEN",
    limit: int = Query(50, ge=1, le=200),
    cursor: Cursor = 0,
) -> JSONResponse:
    """The questions about one company, the newest first: the open ones, or all of them."""
    where = f"company_id = ? AND {OPEN}" if status == "OPEN" else "company_id = ?"
    try:
        company = await db(request).prepare("SELECT id FROM company WHERE id = ?").bind(company_id).first()
        result = read(await read_page(db(request), f"{QUESTIONS} WHERE {where} {NEWEST_FIRST}", [company_id], limit, cursor))
    except Exception as e:
        return failed(request, "list_questions", e)
    if not company:
        return error(request, 404)
    return page(result, limit, cursor)


@app.get("/api/v1/questions/open", response_model=Page[contract.Question])
@action(READ)
async def open_questions(request: Request, limit: int = Query(50, ge=1, le=200), cursor: Cursor = 0) -> JSONResponse:
    """The questions with no answer yet, of every company that is not archived, the newest first."""
    sql = f"{QUESTIONS} WHERE {OPEN} AND company_id IN (SELECT id FROM company WHERE archived_at IS NULL) {NEWEST_FIRST}"
    try:
        result = read(await read_page(db(request), sql, [], limit, cursor))
    except Exception as e:
        return failed(request, "list_open_questions", e)
    return page(result, limit, cursor)


@app.post("/api/v1/companies/{company_id}/questions", response_model=contract.Question, status_code=201)
@action(WRITE)
@takes(models.QuestionBody)
async def create_question(request: Request, company_id: str, body: dict[str, Any]) -> JSONResponse:
    database = db(request)
    try:
        text = text_of(body, QUESTION_FIELDS, "question", QUESTION_LENGTH)
        run_id = clean(body, QUESTION_FIELDS).get("ai_run_id")
    except BadBody as e:
        return failed(request, "read_question", e)
    try:
        asked = await database.prepare(ASK).bind(str(uuid.uuid4()), company_id, run_id, text, request.state.identity["id"]).first()
    except Exception as e:
        return failed(request, "insert_question", e)
    if not asked:
        # Nothing was written. Say why: no such company, or the report is not one of its own.
        try:
            company = await database.prepare("SELECT id FROM company WHERE id = ?").bind(company_id).first()
        except Exception as e:
            return failed(request, "load_company", e)
        return failed(request, "read_question", BadBody("ai_run_id is not an applied scoring run of this company")) if company else error(request, 404)
    try:
        row = await database.prepare(f"{QUESTIONS} WHERE id = ?").bind(asked["id"]).first()
        return JSONResponse(json.loads(row["item"]), status_code=201)
    except Exception as e:
        return failed(request, "load_question", e)  # the question is stored; the next read of the list shows it


@app.post("/api/v1/questions/{question_id}/answers", response_model=models.QnaAnswer, status_code=201)
@action(WRITE)
@takes(models.AnswerBody)
async def create_answer(request: Request, question_id: str, body: dict[str, Any]) -> JSONResponse:
    """Add an entry. It never touches another entry, so two people who answer at once both keep theirs."""
    try:
        text = text_of(body, ANSWER_FIELDS, "body", ANSWER_LENGTH)
    except BadBody as e:
        return failed(request, "read_answer", e)
    try:
        row = await db(request).prepare(ANSWER).bind(str(uuid.uuid4()), question_id, text, request.state.identity["id"]).first()
    except Exception as e:
        return failed(request, "insert_answer", e)
    return JSONResponse(row, status_code=201) if row else error(request, 404)


@app.patch("/api/v1/answers/{answer_id}", response_model=models.QnaAnswer)
@action(WRITE)
@takes(models.AnswerBody)
@reread
async def update_answer(request: Request, answer_id: str, body: dict[str, Any]) -> JSONResponse:
    try:
        text = text_of(body, ANSWER_FIELDS, "body", ANSWER_LENGTH)
        version = clean(body, ANSWER_FIELDS).get("version")
        if version is None:
            raise BadBody("version is required: the version of the entry that was read")
    except BadBody as e:
        return failed(request, "read_answer", e)
    database, caller = db(request), request.state.identity["id"]
    try:
        sql = "SELECT a.*, q.company_id FROM qna_answer a JOIN qna q ON q.id = a.qna_id WHERE a.id = ?"
        found: Row | None = await database.prepare(sql).bind(answer_id).first()
    except Exception as e:
        return failed(request, "load_answer", e)
    if not found:
        return error(request, 404)
    company_id = found["company_id"]
    current = {key: value for key, value in found.items() if key != "company_id"}
    if current["created_by"] != caller:
        return error(request, 403)  # only its author edits an entry
    if version != current["version"]:
        return error(request, 409)  # the entry was changed since it was read
    if text == current["body"]:
        return JSONResponse(current)
    try:
        # As for a note: the timeline keeps the text that is replaced, and both are written only to the version that was read.
        statements = [
            edit_guard(database, "qna_answer", answer_id, current, {"version": None}),
            *await audit(request, "an answer to a question", company_id, current, {"body": text}, guard=("qna_answer", answer_id)),
            database.prepare(EDIT).bind(text, answer_id, version, caller),
        ]
        results = await database.batch(statements)
        rows = results[-1]["results"]
    except Exception as e:
        return failed(request, "update_answer", e)
    return JSONResponse(rows[0]) if rows else error(request, 409)
