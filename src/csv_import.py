# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""CSV import: its routes, its queue job, and ending one that did not finish. The rules for a file
are in imports.py, which is pure. See specs/013-csv-import/spec.md.
"""

import json
import uuid
from typing import Annotated, Any

from fastapi import Query, Request
from fastapi.responses import JSONResponse

import contract
import auto_runs
import properties
import imports
import logos
import models
from contract import Page, takes
from core import Cursor, NOW, page, pipeline_mark, app, bucket, company_label, db, db_status, error, failed, held, insert, log_change, log_error, logger, may_delete, platform_page_rules, read_page
from records import BadBody, COMPANY_COLUMNS, RESERVED_SOURCES, describe_change, file_name_of, whole_setting
from roles import READ, WRITE, action
from runs import STUCK_RUN_FLOOR
from scoring import Row

# ---- CSV import ----------------------------------------------------------------------------------

# specs/013-csv-import/spec.md. import_batch holds only the counts, so the file with its mapping and
# the result (which rows were duplicates, which failed) are objects in the bucket, under imports/<id>/.
# The result object is also the sign that the import is finished.

IMPORT_CHUNK = 50  # rows stored in one transaction


DEFAULT_MAX_ROWS = 2000  # used only when the setting import.max_rows is missing


PREVIEW_ROWS = 10


# A company the import created that nobody has worked on since: undo may delete it.
# A contact or a fact added later leaves no other trace (no timeline entry, no change of the company),
# so each is looked at itself: a fact or a contact that the file did not bring.
UNTOUCHED = (
    "import_batch_id = ?1 AND archived_at IS NULL AND updated_at = created_at"
    + "".join(f" AND NOT EXISTS (SELECT 1 FROM {table} WHERE company_id = company.id)" for table in ("activity", "company_note", "qna", "task", "document"))
    # The records of a property (specs/126-properties/spec.md).
    + "".join(
        f" AND NOT EXISTS (SELECT 1 FROM {table} t JOIN property p ON p.id = t.property_id WHERE p.company_id = company.id)"
        for table in ("deal", "agreement", "ai_run", "rubric_answer", "rubric_cleared", "fact_cleared")
    )
    # A fact that the importer or the uptime checker wrote is no person's work (RESERVED_SOURCES).
    + " AND NOT EXISTS (SELECT 1 FROM enrichment_fact t JOIN property p ON p.id = t.property_id"
    + f" WHERE p.company_id = company.id AND t.source NOT IN {RESERVED_SOURCES})"
    + " AND NOT EXISTS (SELECT 1 FROM contact WHERE company_id = company.id AND import_batch_id IS NOT ?1)"
    # No property of it is in another stage than LEAD, or ever moved: the history of each holds the row of its creation
    # alone (specs/111-stage-history/spec.md, specs/126-properties/spec.md), and no property was added after the import.
    + " AND NOT EXISTS (SELECT 1 FROM property p WHERE p.company_id = company.id AND (p.stage != 'LEAD' OR p.is_primary = 0"
    + " OR EXISTS (SELECT 1 FROM property_stage_history h WHERE h.property_id = p.id AND h.from_stage IS NOT NULL)))"
)


CsvRows = list[tuple[int, list[str]]]


def import_key(import_id: str, name: str) -> str:
    return f"imports/{import_id}/{name}.json"


def import_log(import_id: str, step: str, detail: str) -> None:
    logger.info(json.dumps({"event": "carmen_import", "import_id": import_id, "step": step, "detail": detail}))


async def put_json(store: Any, key: str, value: object) -> None:
    from pyodide.ffi import to_js

    # An ArrayBuffer, as for a document: bytes would be walked one at a time by the Workers Python layer.
    await store.put(key, to_js(json.dumps(value).encode()).buffer)


async def get_json(store: Any, key: str) -> Any:
    stored = await store.get(key)
    return json.loads(str(await stored.text())) if stored else None


async def read_csv(request: Request, body: dict[str, Any]) -> tuple[str, list[str], CsvRows] | JSONResponse:
    """The CSV text of a request with its headers and rows, or the response that refuses it."""
    text: object = body.get("csv")
    if isinstance(text, str) and len(text) > imports.MAX_CHARACTERS:
        return error(request, 413)
    try:
        limit = await db(request).prepare("SELECT value FROM setting WHERE key = 'import.max_rows'").first()
    except Exception as e:
        return failed(request, "load_import_limit", e)
    try:
        if not isinstance(text, str):
            raise BadBody("csv must be the text of the file")
        headers, rows = imports.parse(text, whole_setting(limit and limit["value"], DEFAULT_MAX_ROWS))
    except imports.TooLarge:
        return error(request, 413)
    except BadBody as e:
        return failed(request, "read_csv", e)
    return text, headers, rows


@app.post("/api/v1/imports/preview", response_model=contract.ImportPreview)
@action(WRITE)
@takes(contract.CsvBody)
async def preview_import(
    request: Request,
    body: dict[str, Any],
    limit: Annotated[int, Query(ge=1, le=100, description="The most rows of the file in the answer, 1 to 100. Default 10.")] = PREVIEW_ROWS,
    cursor: Cursor = 0,
) -> JSONResponse:
    read = await read_csv(request, body)
    if isinstance(read, JSONResponse):
        return read
    _, headers, rows = read
    return JSONResponse(
        {
            "headers": headers,
            "mapping": imports.suggest(headers),
            "targets": list(imports.TARGETS),
            "row_count": len(rows),
            "rows": [cells for _, cells in rows[cursor : cursor + limit]],
        }
    )


@app.post("/api/v1/imports", response_model=contract.Created, status_code=202)
@action(WRITE)
@takes(contract.ImportBody)
async def create_import(request: Request, body: dict[str, Any]) -> JSONResponse:
    read = await read_csv(request, body)
    if isinstance(read, JSONResponse):
        return read
    text, headers, rows = read
    file_name: object = body.get("file_name")
    try:
        mapping = imports.check_mapping(headers, body.get("mapping"))
        if file_name is not None and not isinstance(file_name, str):
            raise BadBody("file_name must be text")
        test = pipeline_mark(request.scope["env"], body)
    except BadBody as e:
        return failed(request, "read_mapping", e)

    import_id = str(uuid.uuid4())
    batch: Row = {
        "id": import_id,
        "source": "CSV",
        "file_name": file_name_of(file_name),
        "row_count": len(rows),
        "created_by": request.state.identity["id"],
        "pipeline_test": 1 if test else None,  # handed to every company the import makes
    }
    store, key = bucket(request), import_key(import_id, "input")
    try:
        # The object first, then the row, as for a document.
        await put_json(store, key, {"csv": text, "mapping": mapping})
    except Exception as e:
        return failed(request, "store_import", e)
    try:
        await insert(db(request), "import_batch", batch).run()
    except Exception as e:
        log_error(request, "insert_import", e)
        try:
            await store.delete(key)
        except Exception as cleanup:
            log_error(request, "remove_orphan_import", cleanup)
        return error(request, db_status(e))

    try:
        await request.scope["env"].RUNS.send({"import_id": import_id})
    except Exception as e:
        log_error(request, "queue_import", e)
        try:
            # An import that never reached the queue would look as if it were running forever.
            failure: Row = {"status": "FAILED", "message": "The import could not be queued", "duplicates": [], "errors": []}
            await put_json(store, import_key(import_id, "result"), failure)
            await db(request).prepare(IMPORT_FINISHED).bind(failure["status"], import_id).run()
        except Exception as inner:
            log_error(request, "fail_unqueued_import", inner)
        return error(request, 500)
    return JSONResponse({"id": import_id}, status_code=202)


async def import_rows(database: Any, batch: Row, given: Row, result: Row) -> int:
    """Create the companies of one import, put its duplicates and errors in result, and answer how many it made."""
    import_id: str = batch["id"]
    headers, rows = imports.parse(given["csv"])
    mapping: dict[str, str] = given["mapping"]
    known = await database.prepare("SELECT key, value_type FROM enrichment_key").all()
    types: dict[str, str] = {row["key"]: row["value_type"] for row in known["results"]}
    duplicates: list[Row] = result["duplicates"]
    errors: list[Row] = result["errors"]
    shared = await platform_page_rules(database)

    read: list[tuple[int, Row, Row, list[tuple[str, str]]]] = []
    for number, cells in rows:
        try:
            company, contact, facts = imports.row_values(headers, cells, mapping, types, shared)
        except BadBody as e:
            errors.append({"row": number, "error": str(e)})
            continue
        read.append((number, company, contact, facts))
    # A site is taken by the company whose property is it or holds its registrable domain, as for a company made by
    # hand (properties.match), or by an earlier row of the file (specs/126-properties/spec.md).
    match = await properties.matcher(database, [company.get("website") for _, company, _, _ in read])
    taken: dict[str, Row] = {}

    ready: list[tuple[int, str | None, list[Any]]] = []
    for number, company, contact, facts in read:
        found = match(company.get("website")) if company.get("website") else None
        site = found.site if found else None
        keys = [key for key in (site.domain or site.website, site.registrable) if key] if site else []
        domain: str | None = site.domain if site else None
        if found and found.company_id:
            duplicates.append({"row": number, "domain": domain, "company_id": found.company_id})
            continue
        if earlier := next((taken[key] for key in keys if key in taken), None):
            duplicates.append({"row": number, "domain": domain, **earlier})
            continue
        for key in keys:
            taken[key] = {"of_row": number}
        # The website, the stage, and its reason are the primary property's (specs/126-properties/spec.md).
        stage, reason = company.pop("stage", None), company.pop("disqualified_reason", None)
        company.pop("website", None)
        company.pop("domain", None)
        company.update(id=str(uuid.uuid4()), source="CSV", import_batch_id=import_id, pipeline_test=1 if batch["pipeline_test"] else None)
        property_id = str(uuid.uuid4())
        statements = [insert(database, "company", company)]
        statements += properties.primary_writes(database, company["id"], site, None, properties.imported_from(batch["file_name"]), stage, reason, property_id)
        # The facts are the primary property's, made just before them.
        for key, value in facts:
            fact = {"id": str(uuid.uuid4()), "property_id": property_id, "key": key, "value": value}
            fact.update(source="CSV", source_detail=batch["file_name"])
            statements.append(insert(database, "enrichment_fact", fact))
        if contact:
            contact.update(id=str(uuid.uuid4()), company_id=company["id"], is_primary=1, import_batch_id=import_id)
            statements.append(insert(database, "contact", contact))
        ready.append((number, domain, statements))

    created = 0
    counts = "UPDATE import_batch SET created_count = ?, duplicate_count = ?, error_count = ? WHERE id = ?"
    for start in range(0, len(ready), IMPORT_CHUNK):
        chunk = ready[start : start + IMPORT_CHUNK]
        try:
            await database.batch([statement for _, _, statements in chunk for statement in statements])
            created += len(chunk)
        except Exception as e:
            import_log(import_id, "chunk_refused", f"{type(e).__name__}: {e}")
            # shortcut: a refused chunk is stored one row at a time, and an invocation may make 1,000 queries; halve refused chunks instead if imports grow past a few thousand rows
            for number, domain, statements in chunk:
                try:
                    await database.batch(statements)
                    created += 1
                except Exception as inner:
                    import_log(import_id, "row_refused", f"row {number}: {type(inner).__name__}: {inner}")
                    if db_status(inner) == 409:  # someone added the company while the import ran
                        duplicates.append({"row": number, "domain": domain})
                    else:
                        errors.append({"row": number, "error": "The database refused the row"})
        # After every chunk, so that the counts show progress while the import runs.
        await database.prepare(counts).bind(created, len(duplicates), len(errors), import_id).run()
    if not ready:
        await database.prepare(counts).bind(0, len(duplicates), len(errors), import_id).run()
    duplicates.sort(key=lambda entry: entry["row"])
    errors.sort(key=lambda entry: entry["row"])
    import_log(import_id, "finished", f"created {created}, duplicates {len(duplicates)}, errors {len(errors)}")
    return created


async def process_import(env: Any, import_id: str) -> None:
    """Carry out one queued import. Never raises: a failure is recorded in the result.

    The delivery claims the import first, so the rows are stored once. A delivery that gets no claim
    does nothing: an import that no delivery finishes is ended by the scheduler (stop_stuck_imports).
    """
    database, store = env.DB, env.DOCS
    result: Row = {"status": "DONE", "message": None, "duplicates": [], "errors": []}
    created = 0
    try:
        claim = f"UPDATE import_batch SET started_at = {NOW} WHERE id = ? AND started_at IS NULL RETURNING *"
        batch = await database.prepare(claim).bind(import_id).first()
    except Exception as e:
        # Whether another delivery works on it cannot be told, so no result is written.
        return import_log(import_id, "claim_failed", f"{type(e).__name__}: {e}")
    if not batch:
        return import_log(import_id, "skipped", "no such import, or another delivery has or had it")
    try:
        created = await import_rows(database, batch, await get_json(store, import_key(import_id, "input")), result)
    except Exception as e:
        import_log(import_id, "failed", f"{type(e).__name__}: {e}")
        result.update(status="FAILED", message="The import failed before it finished")
    try:
        await put_json(store, import_key(import_id, "result"), result)
    except Exception as e:
        return import_log(import_id, "result_not_stored", f"{type(e).__name__}: {e}")
    try:
        await database.prepare(IMPORT_FINISHED).bind(result["status"], import_id).run()
    except Exception as e:  # the scheduler finds the result and sets the mark
        import_log(import_id, "finish_not_marked", f"{type(e).__name__}: {e}")
    if batch["pipeline_test"] or not created:
        return None  # a test's companies are never started by themselves, and an import that made none starts nothing
    # The properties it made are started at once, the newest first, as many as auto_run.per_run
    # (specs/125-run-rules/spec.md). The cap and the budget hold the rest for the scheduler.
    try:
        await auto_runs.start(env)
    except Exception as e:
        import_log(import_id, "auto_runs_failed", f"{type(e).__name__}: {e}")


IMPORT_FINISHED = f"UPDATE import_batch SET finished_at = {NOW}, status = ? WHERE id = ? AND finished_at IS NULL"


# The fallback for the setting import.stuck_minutes, and the least it may be: above the longest a queue consumer may work.
IMPORT_STUCK_SETTING = "import.stuck_minutes"


IMPORT_STUCK_MINUTES = 60


STUCK_IMPORTS = (
    "SELECT id, started_at FROM import_batch WHERE finished_at IS NULL"
    " AND COALESCE(started_at, created_at) < strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?) ORDER BY created_at, id LIMIT 25"
)


STUCK_IMPORT = "The import did not finish and was stopped"


async def stop_stuck_imports(env: Any, settings: dict[str, str]) -> int:
    """The scheduler's step for imports that nothing works on any more. One whose result is stored only
    lacks its mark. Any other gets a FAILED result, so it can be undone. Returns how many were ended
    that way. One import that fails does not stop the others; the step then raises, so the run names it."""
    database, store = env.DB, env.DOCS
    age = f"-{whole_setting(settings.get(IMPORT_STUCK_SETTING), IMPORT_STUCK_MINUTES, STUCK_RUN_FLOOR)} minutes"
    found = await database.prepare(STUCK_IMPORTS).bind(age).all()
    ended, problem = 0, None
    for row in found["results"]:
        import_id: str = row["id"]
        try:
            stored: Row | None = await get_json(store, import_key(import_id, "result"))
            if stored is None:
                # Marked first, and only while it is as read: a delivery that claims it meanwhile wins,
                # and one that comes after this gets no claim.
                mark = f"UPDATE import_batch SET started_at = {NOW} WHERE id = ? AND finished_at IS NULL AND started_at IS ? RETURNING id"
                if not await database.prepare(mark).bind(import_id, row["started_at"]).first():
                    continue
                stored = {"status": "FAILED", "message": STUCK_IMPORT, "duplicates": [], "errors": []}
                await put_json(store, import_key(import_id, "result"), stored)
                import_log(import_id, "failed", STUCK_IMPORT)
                ended += 1
            await database.prepare(IMPORT_FINISHED).bind(stored["status"], import_id).run()
        except Exception as e:
            import_log(import_id, "stop_failed", f"{type(e).__name__}: {e}")
            problem = e
    if problem:
        raise RuntimeError(f"a stuck import could not be ended: {type(problem).__name__}") from problem
    return ended


@app.get("/api/v1/imports", response_model=Page[models.ImportBatch])
@action(READ)
async def list_imports(request: Request, limit: int = Query(50, ge=1, le=200), cursor: Cursor = 0) -> JSONResponse:
    # The rows only, with their state: the duplicates and errors of one are read by GET /imports/{import_id}.
    sql = "SELECT * FROM import_batch ORDER BY created_at DESC, id"
    try:
        result = await read_page(db(request), sql, [], limit, cursor)
    except Exception as e:
        return failed(request, "list_imports", e)
    return page(result, limit, cursor)


@app.get("/api/v1/imports/{import_id}", response_model=contract.ImportStatus)
@action(READ)
async def get_import(request: Request, import_id: str) -> JSONResponse:
    try:
        batch = await db(request).prepare("SELECT * FROM import_batch WHERE id = ?").bind(import_id).first()
    except Exception as e:
        return failed(request, "load_import", e)
    if not batch:
        return error(request, 404)
    try:
        result = await get_json(bucket(request), import_key(import_id, "result"))
    except Exception as e:
        return failed(request, "load_import_result", e)
    return JSONResponse({**batch, **(result or {"status": "RUNNING", "message": None, "duplicates": [], "errors": []})})


# WRITE, not DELETE: a MEMBER may undo an import they made. may_delete decides.
@app.delete("/api/v1/imports/{import_id}", response_model=contract.ImportUndone)
@action(WRITE)
async def undo_import(request: Request, import_id: str) -> JSONResponse:
    database = db(request)
    try:
        batch = await database.prepare("SELECT * FROM import_batch WHERE id = ?").bind(import_id).first()
        finished = batch and await get_json(bucket(request), import_key(import_id, "result"))
    except Exception as e:
        return failed(request, "load_import", e)
    if not batch:
        return error(request, 404)
    if not may_delete(request, batch["created_by"]):
        return error(request, 403)
    if not finished:
        return error(request, 409)  # still running

    try:
        found = await database.prepare(f"SELECT * FROM company WHERE {UNTOUCHED}").bind(import_id).all()
        rows: list[Row] = found["results"]
        for row in rows:
            # The timeline is deleted with the company, so the Worker log is the only record of this delete.
            was = held(row, COMPANY_COLUMNS)
            log_change(request, describe_change(company_label(row), was, None), row["id"], {"before": was, "after": None})
        outcome = await database.batch(
            [
                # The icons of the properties that go with the companies, named in the delete's own transaction: the logo
                # job may have stored a new one since the read.
                database.prepare(f"SELECT logo_key FROM property WHERE logo_key IS NOT NULL AND company_id IN (SELECT id FROM company WHERE {UNTOUCHED})").bind(import_id),
                database.prepare(f"DELETE FROM company WHERE {UNTOUCHED} RETURNING id").bind(import_id),
                database.prepare("SELECT COUNT(*) AS n FROM company WHERE import_batch_id = ?").bind(import_id),
            ]
        )
        gone = {row["id"] for row in outcome[1]["results"]}
        await logos.remove(request.scope["env"], [row["logo_key"] for row in outcome[0]["results"]])  # never raises
        kept = outcome[2]["results"][0]["n"]
        for row in rows:
            if row["id"] not in gone:
                log_change(request, f"{company_label(row)} was not deleted after all: another change came first.", row["id"])
    except Exception as e:
        return failed(request, "undo_import", e)
    return JSONResponse({"deleted": len(gone), "kept": kept})
