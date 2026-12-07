# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""The notes of a company (specs/105-company-notes/spec.md): any number, apart from the timeline.
A note can be edited and is never deleted by a person; it goes with its company."""

import uuid
from typing import Any

from fastapi import Query, Request
from fastapi.responses import JSONResponse

import models
from contract import Page, takes
from core import NOW, Cursor, app, audit, db, edit_guard, error, failed, page, read_page, reread
from records import NOTE_FIELDS, BadBody, clean
from roles import READ, WRITE, action

MAX_LENGTH = 4000  # the database holds the same limit

# An edit is written only to the version it read. The count of edits moves with it.
ADD = "INSERT INTO company_note (id, company_id, body, created_by) SELECT ?1, id, ?3, ?4 FROM company WHERE id = ?2 RETURNING *"
EDIT = f"UPDATE company_note SET body = ?, version = version + 1, updated_at = {NOW} WHERE id = ? AND version = ? RETURNING *"


def note_text(body: dict[str, Any]) -> str:
    """The text of a note from a body. Raises BadBody when there is none or it is too long."""
    text = clean(body, NOTE_FIELDS).get("body")
    if not text:
        raise BadBody("body is required")
    if len(text) > MAX_LENGTH:
        raise BadBody(f"a note is at most {MAX_LENGTH} characters")
    return str(text)


@app.get("/api/v1/companies/{company_id}/notes", response_model=Page[models.CompanyNote])
@action(READ)
async def list_notes(request: Request, company_id: str, limit: int = Query(50, ge=1, le=200), cursor: Cursor = 0) -> JSONResponse:
    sql = "SELECT * FROM company_note WHERE company_id = ? ORDER BY created_at DESC, id"
    try:
        company = await db(request).prepare("SELECT id FROM company WHERE id = ?").bind(company_id).first()
        result = await read_page(db(request), sql, [company_id], limit, cursor)
    except Exception as e:
        return failed(request, "list_notes", e)
    if not company:
        return error(request, 404)
    return page(result, limit, cursor)


@app.post("/api/v1/companies/{company_id}/notes", response_model=models.CompanyNote, status_code=201)
@action(WRITE)
@takes(models.NoteBody)
async def create_note(request: Request, company_id: str, body: dict[str, Any]) -> JSONResponse:
    try:
        text = note_text(body)
    except BadBody as e:
        return failed(request, "read_note", e)
    try:
        # One statement: the note is written only while its company exists, so no read comes before it.
        row = await db(request).prepare(ADD).bind(str(uuid.uuid4()), company_id, text, request.state.identity["id"]).first()
    except Exception as e:
        return failed(request, "insert_note", e)
    return JSONResponse(row, status_code=201) if row else error(request, 404)


@app.patch("/api/v1/notes/{note_id}", response_model=models.CompanyNote)
@action(WRITE)
@takes(models.NoteBody)
@reread
async def update_note(request: Request, note_id: str, body: dict[str, Any]) -> JSONResponse:
    try:
        text = note_text(body)
        version = clean(body, NOTE_FIELDS).get("version")
        if version is None:
            raise BadBody("version is required: the version of the note that was read")
    except BadBody as e:
        return failed(request, "read_note", e)
    database = db(request)
    try:
        current = await database.prepare("SELECT * FROM company_note WHERE id = ?").bind(note_id).first()
    except Exception as e:
        return failed(request, "load_note", e)
    if not current:
        return error(request, 404)
    if version != current["version"]:
        return error(request, 409)  # the note was changed since it was read
    if text == current["body"]:
        return JSONResponse(current)
    try:
        # The entry holds the text that is replaced, so no edit loses what a note said. It is written only
        # to the version that was read, as the edit is: the same text can come back under a later version.
        statements = [
            edit_guard(database, "company_note", note_id, current, {"version": None}),
            *await audit(request, "a note", current["company_id"], current, {"body": text}, guard=("company_note", note_id)),
            database.prepare(EDIT).bind(text, note_id, version),
        ]
        results = await database.batch(statements)
        rows = results[-1]["results"]
    except Exception as e:
        return failed(request, "update_note", e)
    return JSONResponse(rows[0]) if rows else error(request, 409)
