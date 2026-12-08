# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""How each person likes to see each view (specs/098-user-preferences/spec.md). A person reads and
changes only their own."""

import json
import logging
import re
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

import contract
from contract import Items, takes
from core import NOW, app, db, failed
from records import BadBody, encoded
from roles import PREFER, READ, action
from scoring import Row

logger = logging.getLogger("carmen")

VIEW = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
MAX_VIEWS = 100
MAX_LENGTH = 4000  # the database holds the same limit

COLUMNS = "view, settings, updated_at"
MINE = f"SELECT {COLUMNS} FROM user_preference WHERE user_id IS ? ORDER BY view"
# One statement: json_patch merges into what is stored, so two screens that change different settings
# at the same moment both keep their change. The count is checked in the write itself.
SAVE = (
    "INSERT INTO user_preference (user_id, view, settings)"
    f" SELECT ?1, ?2, json_patch('{{}}', ?3) WHERE (SELECT count(*) FROM user_preference WHERE user_id IS ?1 AND view <> ?2) < {MAX_VIEWS}"
    f" ON CONFLICT DO UPDATE SET settings = json_patch(settings, ?3), updated_at = {NOW}"
    f" RETURNING {COLUMNS}"
)


def preference(row: Row) -> Row:
    return {**row, "settings": json.loads(row["settings"])}


@app.get("/api/v1/me/preferences", response_model=Items[contract.Preference])
@action(READ)
async def list_preferences(request: Request) -> JSONResponse:
    try:
        result = await db(request).prepare(MINE).bind(request.state.identity["id"]).all()
        items = [preference(row) for row in result["results"]]
    except Exception as e:
        return failed(request, "list_preferences", e)
    return JSONResponse({"items": items})


@app.patch("/api/v1/me/preferences/{view}", response_model=contract.Preference)
@action(PREFER)
@takes(contract.PreferenceBody)
async def update_preference(request: Request, view: str, body: dict[str, Any]) -> JSONResponse:
    user = request.state.identity["id"]
    try:
        if not VIEW.fullmatch(view):
            raise BadBody("a view name is up to 64 of a-z, 0-9, and . _ -")
        encoded(body, "the settings")
        patch = json.dumps(body, allow_nan=False, separators=(",", ":"))
        if len(patch) > MAX_LENGTH:
            raise BadBody(f"the settings of a view are at most {MAX_LENGTH} characters")
    except (BadBody, ValueError) as e:
        return failed(request, "read_preference", e if isinstance(e, BadBody) else BadBody(str(e)))
    try:
        row = await db(request).prepare(SAVE).bind(user, view, patch).first()
        if not row:
            raise BadBody(f"a person has preferences for at most {MAX_VIEWS} views")
        saved = preference(row)
    except Exception as e:
        return failed(request, "save_preference", e)
    # A preference belongs to no company, so the Worker log is the record of the change.
    change = f"The preferences of the view {view} have changed: {', '.join(sorted(body)) or 'nothing'}."
    logger.info(json.dumps({"event": "carmen_audit", "change": change, "company_id": None, "by": user, "request_id": request.state.request_id}))
    return JSONResponse(saved)
