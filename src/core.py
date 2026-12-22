# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""The FastAPI application object, who is calling, and the helpers every part of the API shares:
database writes and their guards, the change log, and queries that more than one module reads.
"""

import functools
import inspect
import json
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable, Iterable
from datetime import UTC, datetime
from typing import Annotated, Any, cast

from fastapi import Query, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.routing import APIRoute
from pydantic import BaseModel
from starlette.exceptions import HTTPException

import access
import models
import screens
from records import CHECKER_FACTS, BadBody, LINKS, Values, describe_change, encoded
from roles import ADMIN, DELETE, MACHINE_CALLER, PUBLIC, READ, action, allowed
from scoring import Row

logging.basicConfig(level=logging.INFO)


logger = logging.getLogger("carmen")


# Who is calling: the app_user row plus "machine". Kept in request.state.identity.
Identity = dict[str, Any]


HEALTH_PATH = "/api/v1/health"


ERROR_CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    413: "TOO_LARGE",
}


def error(request: Request, status: int) -> JSONResponse:
    code = ERROR_CODES.get(status, "INTERNAL")
    return JSONResponse({"ok": False, "error": code, "request_id": request.state.request_id}, status_code=status)


def log_error(request: Request, step: str, e: Exception) -> None:
    logger.error(
        json.dumps(
            {
                "event": "carmen_error",
                "step": step,
                "error": type(e).__name__,
                "description": str(e),
                "line": e.__traceback__.tb_lineno if e.__traceback__ else None,
                "request_id": request.state.request_id,
            }
        )
    )


def env_var(env: Any, name: str) -> str | None:
    """A Worker variable, or None when it is not set."""
    value: Any = getattr(env, name, None)
    return value if isinstance(value, str) and value else None


async def authorize(request: Request) -> None:
    """Refuse the request unless the route's declared action is allowed for the caller's role."""
    needed = getattr(request.scope.get("endpoint"), "action", None)
    if needed == PUBLIC:
        return
    identity: Identity | None = getattr(request.state, "identity", None)
    if needed is None or identity is None or not allowed(identity.get("role"), needed):
        raise HTTPException(403)
    await refuse_broken_text(request)


# Where a body spells half of a surrogate pair, as a JSON escape or as raw bytes. A whole pair matches too and passes.
SURROGATE = re.compile(rb"\\u[dD][89a-fA-F]|\xed[\xa0-\xbf]")


async def refuse_broken_text(request: Request) -> None:
    """Refuse a JSON body with text that cannot be encoded, whichever field holds it (specs/115-audit7/spec.md)."""
    if not getattr(request.scope.get("endpoint"), "body_model", None):
        return  # no JSON body: an uploaded file is bytes and is not read as text
    try:
        body = await request.body()
        if SURROGATE.search(body):
            encoded(json.loads(body), "the body")
    except (BadBody, ValueError, RecursionError) as e:
        log_error(request, "read_body_text", e)
        raise HTTPException(400) from e


# ---- The contract --------------------------------------------------------------------------------

# The OpenAPI 3.1 specification that FastAPI generates from the routes below is the API's contract.
# It and the Swagger UI are served like every other route: behind Cloudflare Access, with an action.
# See specs/031-openapi/spec.md.

# The name and the version in pyproject.toml, which is not packaged with the Worker. A unit test compares them.
APP_NAME = "andexor-carmen-api"


APP_VERSION = "1.0.0"


OPENAPI_PATH = "/api/openapi.json"


DOCS_PATH = "/api/docs"


ACCESS_SCHEME = "cloudflareAccess"


class ErrorBody(BaseModel):
    """What every refusal and failure answers."""

    ok: bool
    error: str
    request_id: str


class HealthBody(models.Row):
    ok: bool
    version: str | None


class IdentityBody(models.Row):
    """The caller: the user's row, or a machine caller, which has no row."""

    id: str | None
    email: str | None
    display_name: str | None
    role: str
    active: int
    created_at: str | None
    machine: bool


# What the query parameters that have no description of their own mean. A unit test fails for a parameter with
# none (specs/073-no-approval/spec.md). A testing option gets its description on the parameter itself.
PARAMETERS = {
    "active": "Only the rows that are enabled (true) or disabled (false). Default: both.",
    "agreement_id": "The id of an agreement: only what belongs to it, or what it is added to.",
    "can_research": "Only the models that can research (true) or cannot (false). Default: both.",
    "can_score": "Only the models that can score (true) or cannot (false). Default: both.",
    "company_id": "Only the records of this company.",
    "cursor": "Where the page starts: the number of rows before it, as next_cursor of the page before gives it. Default 0, the first page.",
    "due_before": "Only the tasks due before this date, in ISO 8601 form.",
    "engagement_model": "Only the agreements with this code of the SRT domain ENGAGEMENT_MODEL.",
    "file_name": "The name the stored document gets.",
    "kind": "Only the rows of this kind, a code of the record's SRT domain.",
    "limit": "The most rows in one page, 1 to 200. Default 50.",
    "owner_id": "Only the records that this user owns.",
    "q": "Only the companies whose name or domain holds this text.",
    "recommendation": "Only the companies with this code of the SRT domain RECOMMENDATION.",
    "renewing_within_days": "Only the active agreements whose end date is no later than this many days from today.",
    "run_ids": "The ids of the scoring runs to compare, separated by commas. Nothing is changed and nothing is paid.",
    "sort": "The order of the list. Default: the company screen's order.",
    "source": "Only the companies from this code of the SRT domain LEAD_SOURCE.",
    "stage": "Only the records in this stage, a code of the record's SRT domain.",
    "status": "Only the records with this code of the record's SRT domain.",
    "type": "Only the agreements of this code of the SRT domain AGREEMENT_TYPE.",
}


def describe(schema: dict[str, Any], routes: list[Any]) -> None:
    """Make the generated specification say what the app does: the action each route needs, the
    errors it really answers, and that Cloudflare Access stands in front of all but the health check."""
    refusal = {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/ErrorBody"}}}}
    found: dict[str, Any] = {}
    reasons = {"400": "The request is not valid", "401": "No valid Cloudflare Access token", "403": "The caller's role may not do this", "404": "No such record", "409": "The request conflicts with what is stored", "413": "The upload is too large"}
    for route in routes:
        if not isinstance(route, APIRoute) or not route.include_in_schema:
            continue
        needed = str(getattr(route.endpoint, "action", ""))
        for method in route.methods or ():
            operation: dict[str, Any] | None = schema["paths"].get(route.path, {}).get(method.lower())
            if operation is None:
                continue
            operation["tags"] = [route.path.removeprefix("/api/v1/").split("/")[0]]
            operation["x-carmen-action"] = needed
            for parameter in operation.get("parameters", []):
                if parameter["in"] == "query" and not parameter.get("description") and parameter["name"] in PARAMETERS:
                    parameter["description"] = PARAMETERS[parameter["name"]]
            body: type[BaseModel] | None = getattr(route.endpoint, "body_model", None)
            if body is not None:
                # The handler reads the body as a free object and checks it itself; the declared model says what it takes.
                described: dict[str, Any] = body.model_json_schema(ref_template="#/components/schemas/{model}")
                found.update(described.pop("$defs", {}))
                found[body.__name__] = described
                operation["requestBody"]["content"]["application/json"]["schema"] = {"$ref": f"#/components/schemas/{body.__name__}"}
            operation["description"] = (operation.get("description", "") + f"\n\nNeeds the action {needed}.").strip()
            # A request that fails validation is answered 400 with the error body, never FastAPI's 422.
            invalid = operation["responses"].pop("422", None) is not None or "requestBody" in operation
            if needed == PUBLIC:
                operation["security"] = []
                continue
            # A record named in the path, or by the body of the machine method that adds facts, may be missing.
            missing = "{" in route.path or route.path.endswith("/machine/facts")
            wanted = ["401", "403"] + (["400"] if invalid else []) + (["404"] if missing else [])
            # Any write can be refused as a conflict: a duplicate, a record that moved, or one still in use.
            wanted += ["409"] if needed != READ and (route.methods or set()) - {"GET"} else []
            wanted += ["413"] if "413" in inspect.getsource(inspect.unwrap(route.endpoint)) else []
            for status in sorted(wanted):
                operation["responses"][status] = {"description": reasons[status], **refusal}
    components: dict[str, Any] = schema.setdefault("components", {})
    schemas: dict[str, Any] = components.setdefault("schemas", {})
    for unused in ("HTTPValidationError", "ValidationError"):
        schemas.pop(unused, None)
    schemas.update(found)
    schemas["ErrorBody"] = ErrorBody.model_json_schema()
    about = "The cookie that Cloudflare Access sets after sign-in. A service sends a service token instead."
    components["securitySchemes"] = {ACCESS_SCHEME: {"type": "apiKey", "in": "cookie", "name": "CF_Authorization", "description": about}}
    schema["security"] = [{ACCESS_SCHEME: []}]


@action(READ)
async def openapi_document(request: Request) -> JSONResponse:
    return JSONResponse(request.app.openapi())


# The Swagger UI's files, at one version, each with the checksum a browser holds it to: a file that was
# changed at the other end does not run on this origin (specs/082-docs-integrity/spec.md). A new version
# needs new checksums: openssl dgst -sha384 -binary FILE | openssl base64 -A
SWAGGER = "https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.36.0"
SWAGGER_FILES = {
    f"{SWAGGER}/swagger-ui-bundle.js": "sha384-fUpRgC19yPykTqzdrUbdAg8NTiu16NEKf9U12J+IJWCg8/1mEI8f2+PEIz60Wyd+",
    f"{SWAGGER}/swagger-ui.css": "sha384-z/AtSaOHGn5MJ5auAHXUypohywlIWLBZo1jeGmhdpVIbCnFhxAH92cwdV41oyINc",
}


@action(READ)
async def swagger_ui(request: Request) -> HTMLResponse:
    script, style = SWAGGER_FILES
    page = get_swagger_ui_html(
        openapi_url=request.app.openapi_url,
        title=f"{request.app.title}: Swagger UI",
        swagger_js_url=script,
        swagger_css_url=style,
        swagger_favicon_url="data:,",  # no favicon is fetched from another site
    )
    html = bytes(page.body).decode()
    for address, checksum in SWAGGER_FILES.items():
        html = html.replace(f'"{address}"', f'"{address}" integrity="{checksum}" crossorigin="anonymous"')
    return HTMLResponse(html)


class Api(FastAPI):
    def setup(self) -> None:
        """FastAPI adds the specification and the Swagger UI as plain routes, which skip the app's
        dependencies and so would skip authorize. Here they are routes like the others, with an action."""
        if self.openapi_url:
            self.add_api_route(self.openapi_url, openapi_document, include_in_schema=False)
            if self.docs_url:
                self.add_api_route(self.docs_url, swagger_ui, include_in_schema=False, response_class=HTMLResponse)

    def openapi(self) -> dict[str, Any]:
        if self.openapi_schema is None:
            describe(super().openapi(), self.routes)
        return cast(dict[str, Any], self.openapi_schema)


# The same paths in every environment: only /api/* reaches the Worker. ReDoc is not served.
app = Api(
    title=APP_NAME,
    version=APP_VERSION,
    description=(
                "The Carmen API. Every path but the health check is behind Cloudflare Access, and each needs an action that the caller's role allows."
                "\n\n## Testing without surprises\n\n"
                "**The preview works as production does:** research, scoring, and the proposals job use real models, which cost money, and every email is"
                " real. A preview email comes from `Carmen PREV`, and its subject starts with `PREV: `. To pay nothing for a run, name the stub model"
                " when you start it.\n\n"
                "**With no approval:** research with one model is accepted, scored, and applied to the company by itself. What you entered, changed, cleared,"
                " or deleted stays, and each difference is recorded.\n\n"
                "**Comparing models never changes a company, or a later proposal:** several models in one request apply nothing, and a proposals job"
                " by itself uses again only runs that a proposals job made.\n\n"
                "**The stub** is a free model with canned results. Its research is scored by the stub alone, and no real model is mixed with it.\n\n"
                "| To | Use | Cost, email, and the company |\n| --- | --- | --- |\n"
                "| Try one model and change nothing | `apply` false when you start it | The model's cost. No email. Nothing changes |\n"
                "| Compare models | Name several research or scoring models in one start | Each model's cost. No email. Nothing changes |\n"
                "| A/B test a proposal | `run_id` and `test=true` on the proposals call | Free. One real email marked `TEST:`. Nothing changes |\n"
                "| Send a proposal from the result you chose | `run_id` on the proposals call | Free. One real email. The result is applied |\n"
                "| Run the proposals job again without waiting | `fresh=true` on the proposals call | New paid research and scoring, one real email, applied |\n"
                "| Send today's digest now | `digest_now=true` on the scheduler call | One real email, and whatever else the hourly run does |\n"
                "| Run as the pipeline's smoke test does (preview only) | `pipeline_test` when an agreement is created, `pipeline=true` on the scheduler call"
                " | No paid model and no email for the marked agreements, whatever options a call gives |\n"
                "| Create a company that Carmen does not research by itself (preview only) | `pipeline_test` when a company, a lead, or an import is created"
                " | Free. A company with no score is otherwise researched and scored by Carmen itself, once, with paid models |\n"
                "| Try an automatic run for free (preview only) | `pipeline_auto_run` with `pipeline_test` when a company is created"
                " | Free: the stub researches and scores the company's property at once (FIRST_SCORE), and the result is applied |"
            ),
    dependencies=[Depends(authorize)],
    openapi_url=OPENAPI_PATH,
    docs_url=DOCS_PATH,
    redoc_url=None,
)


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
    return error(request, exc.status_code)


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
    # A query parameter of the wrong type, or a body that is not a JSON object.
    return error(request, 400)


async def resolve_identity(request: Request) -> tuple[Identity | None, JSONResponse | None]:
    """Return (identity, None), or (None, error response)."""
    env: Any = request.scope["env"]

    # Local runs only: act as the person named in .dev.vars. Never set in wrangler.jsonc (a test checks).
    # Cloudflare adds Cf-Ray to every request it carries, and a local run has none.
    email: str | None = None
    try:
        if "cf-ray" not in request.headers:
            email = env_var(env, "DEV_USER_EMAIL")
    except Exception as e:
        log_error(request, "read_dev_user", e)
        return None, error(request, 500)

    if email is None:
        try:
            claims = await access.verify(
                request.headers.get("cf-access-jwt-assertion"),
                env.ACCESS_TEAM_DOMAIN,
                env.ACCESS_AUD,
                time.time(),
            )
        except access.AccessError as e:
            log_error(request, "verify_token", e)
            return None, error(request, 401)
        except Exception as e:
            log_error(request, "verify_token", e)
            return None, error(request, 500)

        email = claims.get("email")
        if not email:
            # A service token: a machine caller. It never gets an app_user row. In every environment it
            # may call the machine methods and nothing else. The preview's test token is the one
            # exception: it acts as ADMIN, so that the smoke test can call every endpoint.
            if not claims.get("common_name"):
                return None, error(request, 403)
            try:
                is_admin = env_var(env, "SERVICE_TOKENS_ARE_ADMIN") == "true"
            except Exception as e:
                log_error(request, "read_service_token_rule", e)
                return None, error(request, 500)
            return {
                "id": None,
                "email": None,
                "display_name": None,
                "role": ADMIN if is_admin else MACHINE_CALLER,
                "active": 1,
                "created_at": None,
                "machine": True,
            }, None

    # A person. The role is read on every request and is whatever the database says.
    email = email.lower()
    select = "SELECT id, email, display_name, role, active, created_at FROM app_user WHERE email = ?"
    try:
        row = await env.DB.prepare(select).bind(email).first()
        if not row:
            # First sign-in. No role is supplied: the database defaults and triggers decide it.
            insert = "INSERT INTO app_user (id, email) VALUES (?, ?) ON CONFLICT(email) DO NOTHING"
            await env.DB.prepare(insert).bind(str(uuid.uuid4()), email).run()
            row = await env.DB.prepare(select).bind(email).first()
        user: Identity = dict(row)  # the Workers runtime returns a row as a dict, and no row as nothing
    except Exception as e:
        log_error(request, "load_user", e)
        return None, error(request, 500)

    if not user["active"]:
        return None, error(request, 403)
    return {**user, "machine": False}, None


CORS_METHODS = "GET, POST, PUT, PATCH, DELETE"


def cors_headers(origin: str | None, allowed: str | None) -> dict[str, str]:
    """Headers that let a page at an allowed origin read the response. Any other origin gets none.

    allowed is the ALLOWED_ORIGINS variable: exact origins separated by commas. There is no wildcard.
    """
    if not origin or origin not in [item.strip() for item in (allowed or "").split(",")]:
        return {}
    # Credentials are allowed because the page must send its Cloudflare Access cookie.
    return {"Access-Control-Allow-Origin": origin, "Access-Control-Allow-Credentials": "true"}


SAFE_METHODS = ("GET", "HEAD", "OPTIONS")  # they change nothing: every GET route needs READ or is public


def foreign_origin(request: Request, allowed_here: bool) -> bool:
    """Whether a request that can change something was sent by a page of another site. A browser names
    that page in Origin, and sends the Access cookie with it, so the cookie alone proves nothing. A
    request with no Origin is not from a page: a script or another service. allowed_here: the origin
    is in ALLOWED_ORIGINS."""
    origin = request.headers.get("origin")
    if request.method in SAFE_METHODS or origin is None or allowed_here:
        return False
    return origin not in (f"https://{request.url.netloc}", f"{request.url.scheme}://{request.url.netloc}")


@app.middleware("http")
async def identify(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    request.state.request_id = request.headers.get("cf-ray") or str(uuid.uuid4())
    cors: dict[str, str] = {}
    try:
        cors = cors_headers(request.headers.get("origin"), env_var(request.scope["env"], "ALLOWED_ORIGINS"))
    except Exception as e:
        log_error(request, "read_allowed_origins", e)

    response: Response | None = None
    if cors and request.method == "OPTIONS" and "access-control-request-method" in request.headers:
        # A preflight. A browser sends it with no credentials, so it is answered before identity.
        response = Response(status_code=204)
        response.headers["Access-Control-Allow-Methods"] = CORS_METHODS
        response.headers["Access-Control-Max-Age"] = "86400"
        wanted = request.headers.get("access-control-request-headers")
        if wanted:
            response.headers["Access-Control-Allow-Headers"] = wanted
    elif foreign_origin(request, bool(cors)):
        record = {"event": "carmen_foreign_origin", "origin": str(request.headers.get("origin"))[:200], "method": request.method}
        logger.warning(json.dumps({**record, "path": request.url.path[:200], "request_id": request.state.request_id}))
        response = error(request, 403)
    elif request.url.path != HEALTH_PATH:
        request.state.identity, response = await resolve_identity(request)
    if response is None:
        response = await call_next(request)
    response.headers.update(cors)
    response.headers["Vary"] = "Origin"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@app.get(HEALTH_PATH, response_model=HealthBody)
@action(PUBLIC)
async def health(request: Request) -> dict[str, Any]:
    # Liveness only: touches no dependency. The version says which deployment answers
    # (specs/093-health-version/spec.md).
    version: str | None = None
    try:
        found: Any = getattr(request.scope.get("env"), "CF_VERSION_METADATA", None)
        if found:
            version = str(found.id)
    except Exception as e:  # the Worker is alive whether or not its version can be read
        log_error(request, "read_version", e)
    return {"ok": True, "version": version}


@app.get("/api/v1/me", response_model=IdentityBody)
@action(READ)
async def me(request: Request) -> Identity:
    return request.state.identity


# ---- Data access helpers -------------------------------------------------------------------------

NOW = "strftime('%Y-%m-%dT%H:%M:%SZ','now')"


def db(request: Request) -> Any:
    return request.scope["env"].DB


def db_status(e: Exception) -> int:
    """The status for a failed write. The database's constraints and triggers are the last line of defense."""
    text = str(e)
    if isinstance(e, BadBody):
        return 400
    if "UNIQUE constraint failed" in text:
        return 409
    if "constraint failed" in text or "SRT violation" in text or "task link outside" in text or "service of a question" in text or "keeps one service" in text or "about an offering only" in text:
        return 400
    return 500


# Work from the queue that costs money or collides with itself is claimed in one statement
# (specs/078-audit6-patterns/spec.md). key names the work, holder the start of it: a delivery of the
# same start that the queue repeats takes the claim over, any other waits until it is done or old.
CLAIM_FREE = (
    "(done_at IS NOT NULL AND (?4 = 0 OR holder <> ?2)) OR (done_at IS NULL AND ((?5 = 1 AND holder = ?2)"
    " OR julianday(claimed_at) <= julianday('now', ?6)))"
)


async def claim_job(
    database: Any, key: str, holder: str, minutes: int, once: bool = False, redelivered: bool = False, ask: bool = False
) -> tuple[str, str]:
    """Claim a piece of queued work. Returns (outcome, mine): OURS, CUT_OFF (taken from a holder that
    never finished), BUSY (another holds it), or DONE (once: this start was carried out already).
    mine is the claim's own moment, which finish_job needs. With ask, a claim that another holds is
    marked in the same transaction, so a holder that finishes at that moment still sees it."""
    mine = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    sql = (
        "INSERT INTO job_claim (key, holder, claimed_at) VALUES (?1, ?2, ?3) ON CONFLICT (key) DO UPDATE SET"
        # A request marked on a holder that never finished is still to be answered, by the one that takes over.
        f" holder = ?2, claimed_at = ?3, done_at = NULL, asked = CASE WHEN done_at IS NULL THEN asked ELSE 0 END WHERE {CLAIM_FREE} RETURNING key"
    )
    mark = "UPDATE job_claim SET asked = 1 WHERE key = ?1 AND ?3 = 1 AND done_at IS NULL AND holder <> ?2"
    held, taken, _ = await database.batch(
        [
            database.prepare("SELECT holder, done_at FROM job_claim WHERE key = ?").bind(key),
            database.prepare(sql).bind(key, holder, mine, int(once), int(redelivered), f"-{minutes} minutes"),
            database.prepare(mark).bind(key, holder, int(ask)),
        ]
    )
    before: Row | None = held["results"][0] if held["results"] else None
    if taken["results"]:
        return ("CUT_OFF" if before and not before["done_at"] else "OURS"), mine
    return ("DONE" if once and before and before["done_at"] and before["holder"] == holder else "BUSY"), mine


async def finish_job(database: Any, key: str, mine: str) -> bool:
    """Mark a claim's work as done, and say whether a person asked for it again meanwhile. A claim
    that another has taken over is left alone."""
    held, _ = await database.batch(
        [
            database.prepare("SELECT asked FROM job_claim WHERE key = ? AND claimed_at = ?").bind(key, mine),
            database.prepare(f"UPDATE job_claim SET done_at = {NOW}, asked = 0 WHERE key = ? AND claimed_at = ?").bind(key, mine),
        ]
    )
    return bool(held["results"] and held["results"][0]["asked"])


# An edit is written only while every field it changes still holds the value the edit read
# (specs/060-true-old-value/spec.md). edit_guard is the statement that holds that: it fails with an
# integer overflow when a value has changed, and a failed statement undoes its whole batch. failed
# then raises RecordMoved, and reread runs the handler again, from its read, at most EDIT_TRIES times.
EDIT_TRIES = 3


MOVED = "integer overflow"  # what the database says when edit_guard fails; measured on the preview


class RecordMoved(Exception):
    """A record changed between an edit's read and its write."""


def edit_guard(database: Any, table: str, row_id: str, before: Row, after: Values) -> Any:
    """A statement that fails unless the record is still there and each column in after still holds
    its value in before. The services of a deal or an agreement (service_ids) are no column: their
    rows must still be exactly the ones in before. A record deleted in between fails it too, so the
    second read answers 404 and no entry is written for an edit that did not happen."""
    columns = [column for column in after if column in before and column != "service_ids"]
    same = "".join(f" AND {column} IS ?" for column in columns)
    values: list[Any] = [before[column] for column in columns]
    if "service_ids" in after and "service_ids" in before:
        linked = f"SELECT COUNT(*) FROM {table}_service WHERE {table}_id = ?"
        same += f" AND ({linked}) = ? AND ({linked} AND service_id IN (SELECT value FROM json_each(?))) = ?"
        ids = cast(list[str], before["service_ids"] or [])
        values += [row_id, len(ids), row_id, json.dumps(ids), len(ids)]
    sql = f"SELECT CASE WHEN EXISTS (SELECT 1 FROM {table} WHERE id = ?{same}) THEN 1 ELSE abs(-9223372036854775808) END"
    return database.prepare(sql).bind(row_id, *values)


def still_proposed(database: Any, fact_ids: list[str]) -> Any:
    """A statement that fails, like edit_guard, unless every one of these facts of a run is still
    PROPOSED: two decisions at the same moment then store an accepted fact once."""
    # The ids are one JSON value: a statement takes at most 100 bound values, and a run may propose more facts.
    sql = (
        "SELECT CASE WHEN (SELECT COUNT(*) FROM ai_run_fact WHERE id IN (SELECT value FROM json_each(?))"
        " AND decision = 'PROPOSED') = ? THEN 1 ELSE abs(-9223372036854775808) END"
    )
    return database.prepare(sql).bind(json.dumps(fact_ids), len(fact_ids))


def reread(handler: Callable[..., Awaitable[Response]]) -> Callable[..., Awaitable[Response]]:
    """Run an edit again, from its read, when the record changed between its read and its write, so
    that its change log entry names the value it really replaced. The later edit still wins."""

    @functools.wraps(handler)
    async def again(*args: Any, **kwargs: Any) -> Response:
        request: Request = kwargs["request"] if "request" in kwargs else args[0]
        for attempt in range(EDIT_TRIES):
            try:
                return await handler(*args, **kwargs)
            except RecordMoved:
                # The audit line written before this try names an old value that was already replaced.
                record = {"event": "carmen_edit_again", "try": attempt + 1, "request_id": request.state.request_id}
                logger.info(json.dumps(record))
        return error(request, 409)

    return again


def failed(request: Request, step: str, e: Exception) -> JSONResponse:
    if MOVED in str(e):
        raise RecordMoved(step) from e
    log_error(request, step, e)
    return error(request, db_status(e))


def failed_delete(request: Request, step: str, e: Exception) -> JSONResponse:
    """failed, for a delete that other records can block. One that arrived after the check is held by
    the foreign key: a conflict, not a bad request, and the log takes back the line that came before."""
    if "FOREIGN KEY constraint failed" not in str(e):
        return failed(request, step, e)
    log_error(request, f"{step}: nothing was deleted, because a record was added under it meanwhile", e)
    return error(request, 409)


def insert(database: Any, table: str, values: Values) -> Any:
    """An INSERT statement. A None value is left out, so the column takes its default."""
    given = {column: value for column, value in values.items() if value is not None}
    marks = ", ".join("?" * len(given))
    sql = f"INSERT INTO {table} ({', '.join(given)}) VALUES ({marks}) RETURNING *"
    return database.prepare(sql).bind(*given.values())


def update(database: Any, table: str, values: Values, row_id: str, stamp: bool = True) -> Any:
    """An UPDATE statement for one row. It also sets updated_at, unless the table has none (stamp=False).
    The stage of a company is not written here: stages.set_stage is its one writer (specs/111-stage-history/spec.md)."""
    if table in ("company", "property") and "stage" in values:
        raise ValueError(f"{table}.stage is written by stages.set_stage alone")
    sets = ", ".join(f"{column} = ?" for column in values) + (f", updated_at = {NOW}" if stamp else "")
    sql = f"UPDATE {table} SET {sets} WHERE id = ? RETURNING *"
    return database.prepare(sql).bind(*values.values(), row_id)


async def unknown_code(database: Any, values: Values, codes: dict[str, str]) -> str | None:
    """The first column whose value is not an active code of its domain, or None."""
    for column, domain in codes.items():
        if values.get(column) is not None:
            sql = "SELECT 1 AS found FROM srt WHERE domain = ? AND code = ? AND active = 1"
            if not await database.prepare(sql).bind(domain, values[column]).first():
                return column
    return None


# The cursor of a list: bounded, because the database refuses a number over 64 bits.
Cursor = Annotated[int, Query(ge=0, le=10**9)]


# A list as it is read: its statement with no LIMIT and no OFFSET, the values it binds, and the most rows to read.
ListQuery = tuple[str, list[Any], int]


async def read_lists(database: Any, queries: list[ListQuery], skip: int = 0) -> list[dict[str, Any]]:
    """Each list's rows (results) after skip, and how many rows it holds in all (total). Everything is read
    in one transaction, so a total and its rows agree. The one place that cuts a list: a list is never
    cut without its total (specs/096-list-totals/spec.md)."""
    statements: list[Any] = []
    for sql, params, most in queries:
        statements.append(database.prepare(f"SELECT COUNT(*) AS total FROM ({sql})").bind(*params))
        statements.append(database.prepare(f"{sql} LIMIT ? OFFSET ?").bind(*params, most, skip))
    found: Any = await database.batch(statements)
    return [{"results": found[i + 1]["results"], "total": found[i]["results"][0]["total"]} for i in range(0, len(statements), 2)]


async def read_page(database: Any, sql: str, params: list[Any], limit: int, cursor: int) -> dict[str, Any]:
    """The rows of one page, with one more to know whether a page follows, and the total."""
    return (await read_lists(database, [(sql, params, limit + 1)], cursor))[0]


def page(result: Any, limit: int, cursor: int) -> JSONResponse:
    """One page of a list that was read by read_page."""
    # shortcut: the cursor is a row offset, so a row added between pages can repeat one; use a keyset when lists grow large
    rows: list[Any] = result["results"]
    next_cursor = str(cursor + limit) if len(rows) > limit else None
    return JSONResponse({"items": rows[:limit], "next_cursor": next_cursor, "total": result["total"]})


def takes_over(request: Request, changed: Values, owner_id: object) -> bool:
    """Whether an edit changes the owner of a record that the caller may not delete. Refused: a
    MEMBER who made themselves the owner could then delete what is not theirs."""
    return "owner_id" in changed and not may_delete(request, owner_id)


def may_delete(request: Request, owner_id: object) -> bool:
    """True for a role that may delete anything, and for the caller's own record (a note they logged, a task they own)."""
    identity: Identity = request.state.identity
    return allowed(identity.get("role"), DELETE) or (owner_id is not None and owner_id == identity.get("id"))


async def duplicate(request: Request, condition: str, value: str | None, archived_too: bool = False) -> JSONResponse:
    """409 with the id of the company that the condition finds (the one that holds the site, or the same source record):
    an unarchived one, or with archived_too any, the unarchived first."""
    company_id: str | None = None
    try:
        where = condition if archived_too else f"archived_at IS NULL AND {condition}"
        sql = f"SELECT id FROM company WHERE {where} ORDER BY archived_at IS NOT NULL LIMIT 1"
        row = await db(request).prepare(sql).bind(value).first()
        company_id = row["id"] if row else None
    except Exception as e:
        log_error(request, "find_duplicate", e)
    return JSONResponse(
        {"ok": False, "error": "CONFLICT", "request_id": request.state.request_id, "company_id": company_id},
        status_code=409,
    )


def held_by(request: Request, company_id: str | None, property_id: str | None = None) -> JSONResponse:
    """409 for a site that a property already holds (specs/126-properties/spec.md, FR-007), naming the company that holds
    it and, when the site is that property, the property. Two companies are never merged: this is the end of it."""
    answer: dict[str, Any] = {"ok": False, "error": "CONFLICT", "request_id": request.state.request_id, "company_id": company_id}
    if property_id:
        answer["property_id"] = property_id
    return JSONResponse(answer, status_code=409)


def screened(request: Request, rule: screens.Rule) -> JSONResponse:
    """409 for a request that a screening rule blocks (specs/125-run-rules/spec.md, FR-011), naming the rule."""
    log_error(request, "screened", ValueError(f"blocked by the screening rule {rule['id']}: {rule['purpose']} {rule['subject']} {rule['match_type']} {rule['value']}"))
    return JSONResponse(
        {"ok": False, "error": "CONFLICT", "request_id": request.state.request_id, "screen_rule_id": rule["id"]},
        status_code=409,
    )


# ---- What more than one module reads or writes ----------------------------------------------

async def platform_page_rules(database: Any) -> list[screens.Rule]:
    """The PLATFORM_PAGE_HOST screening rules: the sites whose pages do not say which business they are, so that they give a
    company no domain (records.derive_domain; specs/125-run-rules/spec.md, FR-006). Raises when the database fails."""
    return await screens.rules(database, "PLATFORM_PAGE_HOST")


# ---- The combined stage of a company (specs/126-properties/spec.md, decision 5) ---------------------

# The stage is a property's. A company shows DISQUALIFIED when any property is, and otherwise the most advanced stage of
# its properties, in this order; a company always has its primary property (decision 28), and an empty list counts as a
# LEAD. It is computed when it is read, never stored.
# Two forms, held equal by a Hypothesis rule in tests/test_properties.py: combined_stage for pure code, stage_of in SQL.
STAGE_ORDER = ("DISQUALIFIED", "CUSTOMER", "PROSPECT", "FORMER")
NO_PROPERTY_STAGE = "LEAD"


def combined_stage(stages: Iterable[str]) -> str:
    """The stage a company shows, from the stages of its properties."""
    held = set(stages)
    return next((stage for stage in STAGE_ORDER if stage in held), NO_PROPERTY_STAGE)


def stage_of(alias: str) -> str:
    """The combined stage of the company row named alias, in SQL: the same rule as combined_stage. An aggregate with no
    property row gives NULL to every MAX, so the CASE ends in LEAD."""
    cases = " ".join(f"WHEN MAX(stage = '{stage}') THEN '{stage}'" for stage in STAGE_ORDER)
    return f"(SELECT CASE {cases} ELSE '{NO_PROPERTY_STAGE}' END FROM property WHERE company_id = {alias}.id)"


# A company as it is answered: its columns, then its combined stage under the name stage, the reason of its disqualified
# property (the primary one first), and the website, domain, and logo of its primary property (specs/126-properties/spec.md,
# decisions 7 and 28). Every company has a primary property; a company has no such columns of its own (migration 0086).
DISQUALIFIED_REASON = (
    "(SELECT disqualified_reason FROM property WHERE company_id = company.id AND stage = 'DISQUALIFIED'"
    " ORDER BY is_primary DESC, created_at, id LIMIT 1)"
)
def primary(column: str, alias: str = "company") -> str:
    """A column of the primary property of the company row named alias, in SQL."""
    return f"(SELECT p.{column} FROM property p WHERE p.company_id = {alias}.id AND p.is_primary = 1)"


PRIMARY_COLUMNS = ", ".join(f"{primary(column)} AS {column}" for column in ("website", "domain", "logo_website", "logo_at", "logo_key"))
COMPANY_ROW = f"company.*, {stage_of('company')} AS stage, {DISQUALIFIED_REASON} AS disqualified_reason, {PRIMARY_COLUMNS}"


def company_label(company: Row) -> str:
    return f"the company {company['name'] or company.get('domain') or company['id']}"


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# Fit first, then each service in catalog order.
# A question names its services in rubric_criterion_service (specs/109-question-services/spec.md).
# s is the first of them in catalog order, which is where the question is listed.
FIRST_SERVICE = (
    "LEFT JOIN service s ON s.id = (SELECT l.service_id FROM rubric_criterion_service l JOIN service x ON x.id = l.service_id"
    " WHERE l.criterion_id = c.id ORDER BY x.sort_order, x.id LIMIT 1)"
)
RUBRIC_FROM = f"FROM rubric_criterion c {FIRST_SERVICE}"
# The services of a question, as a JSON list beside its columns. Read it with with_links.
RUBRIC_SERVICES = "(SELECT json_group_array(service_id ORDER BY service_id) FROM rubric_criterion_service WHERE criterion_id = c.id) AS service_ids"


# The offerings of a question, the same way (specs/114-offerings/spec.md). Only a reader that scores asks for them.
RUBRIC_OFFERINGS = "(SELECT json_group_array(offering_id ORDER BY offering_id) FROM rubric_criterion_offering WHERE criterion_id = c.id) AS offering_ids"


def with_links(rows: list[Row]) -> list[Row]:
    """Rows of questions with service_ids as a list, and offering_ids where they were read, from the JSON the database built."""
    return [{**row, **{key: json.loads(row[key]) for key in ("service_ids", "offering_ids") if key in row}} for row in rows]


RUBRIC_ORDER = "ORDER BY c.section = 'NEED', s.sort_order, s.id, c.sort_order, c.id"


def company_answer_property(company: str) -> str:
    """SQL: the property whose answer is the company's answer to the company-wide question c, for the company that the
    SQL expression company names; null when no property of it that counts has an answer (specs/128-online-checkout/spec.md,
    FR-006 and FR-009). The answer with the most points, then the primary property, then the oldest, then by id: the rule
    of scoring.company_answers, which a test holds equal to this one."""
    return (
        "(SELECT b.property_id FROM rubric_answer b JOIN property q ON q.id = b.property_id"
        f" WHERE b.criterion_id = c.id AND q.company_id = {company} AND q.ownership <> 'UNCONFIRMED'"
        " ORDER BY b.points DESC, q.is_primary DESC, q.created_at, q.id LIMIT 1)"
    )


def answer_property(own: str, company: str) -> str:
    """SQL: the property whose answer to the question c a reader of the company's combined view takes for the property
    that own names: the company's answer for a company-wide question, else the property's own."""
    return f"CASE WHEN c.company_wide = 1 THEN {company_answer_property(company)} ELSE {own} END"


FACT_COLUMNS = "id, property_id, key, value, source, source_detail, notes, ai_run_id, observed_at, created_at"
# The company of the property of a fact, beside its columns (property has no column property_id, so the name is the
# fact's, also over a subquery of facts).
FACT_COMPANY = "(SELECT x.company_id FROM property x WHERE x.id = property_id) AS company_id"


NEWEST_FACT = "julianday(observed_at) DESC, julianday(created_at) DESC, id"  # as moments: some are stored with milliseconds


# What only the uptime checker measures. A model's word for it is not used, and a person's does not outrank it.
_CHECKER_SQL = ", ".join(f"'{key}'" for key in sorted(CHECKER_FACTS))


# Which fact of a key is current (specs/073-no-approval/spec.md). A person's fact comes before any other, however
# new, and while a person's delete of the key is remembered no fact of another source is current. Every reader of
# current facts uses both, in a statement that reads FROM enrichment_fact under that name.
CURRENT_FACT_ORDER = f"(source = 'MANUAL' AND key NOT IN ({_CHECKER_SQL})) DESC, {NEWEST_FACT}"
CURRENT_FACT_FILTER = (
    f"(source = 'MANUAL' OR key IN ({_CHECKER_SQL}) OR NOT EXISTS (SELECT 1 FROM fact_cleared x"
    " WHERE x.property_id = enrichment_fact.property_id AND x.key = enrichment_fact.key))"
)


def current_facts(columns: str, where: str = "property_id = ?") -> str:
    """The current fact of each key among the rows that match, one row a key, in no order. A fact is a property's
    (specs/126-properties/spec.md), so where names one property."""
    return (
        f"SELECT {columns} FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY key ORDER BY {CURRENT_FACT_ORDER}) AS place"
        f" FROM enrichment_fact WHERE {where} AND {CURRENT_FACT_FILTER}) WHERE place = 1"
    )


# The property's current fact for each key. Binds: the property.
LATEST_FACTS = current_facts("key, value, source_detail AS source_url, notes") + " ORDER BY key"


# The same among the facts that a person entered or changed.
OWN_FACTS = current_facts("key, value", "property_id = ? AND source = 'MANUAL'") + " ORDER BY key"


# The property of a company that a request is about: the one it names, else the company's primary property
# (specs/126-properties/spec.md). Binds: the company, and the property named or None. No row: there is no such company.
# property_id None: the company has no such property, or none at all.
PROPERTY_OF = (
    "SELECT c.id, p.id AS property_id FROM company c"
    " LEFT JOIN property p ON p.company_id = c.id AND (p.id = ?2 OR (?2 IS NULL AND p.is_primary = 1)) WHERE c.id = ?1"
)
ForProperty = Annotated[
    str | None, Query(max_length=40, description="The property of the company that this is about. Default: the company's primary property.")
]


def named_property(body: Values) -> str | None:
    """The property_id of a body, or None. Raises BadBody for one that is no text."""
    given = body.get("property_id")
    if given is not None and not isinstance(given, str):
        raise BadBody("property_id is the id of a property")
    return given


async def property_of(database: Any, company_id: str, given: str | None) -> tuple[bool, str | None]:
    """(whether the company exists, the property the request is about or None). Raises BadBody for a property that is
    not the company's."""
    found = await database.prepare(PROPERTY_OF).bind(company_id, given).first()
    if found and given is not None and not found["property_id"]:
        raise BadBody("property_id names no property of the company")
    return bool(found), found["property_id"] if found else None


def move_score_mark(database: Any, company_id: str) -> Any:
    """A statement that gives the company a new score mark, so that a writer of scores that read before
    this batch fails and reads again. For a person's write of facts, which an apply must see."""
    return database.prepare("UPDATE company SET score_token = ? WHERE id = ?").bind(str(uuid.uuid4()), company_id)

def pipeline_mark(env: Any, body: Values, name: str = "pipeline_test") -> bool:
    """Whether a body carries a mark of the pipeline's smoke test. Raises BadBody for a mark that is no
    true or false, and for one given outside the preview."""
    mark = body.get(name)
    if mark is not None and not isinstance(mark, bool):
        raise BadBody(f"{name} is true or false")
    if mark and not pipeline_allowed(env):
        raise BadBody(f"{name} is accepted in the preview only")
    return bool(mark)


def pipeline_allowed(env: Any) -> bool:
    """True where a call may say that it is the pipeline's own, which skips paid models and real email
    for what it creates and does. The preview alone (specs/074-prev-like-prod/spec.md)."""
    return env_var(env, "PIPELINE_MARK") == "ALLOW"


def log_change(request: Request, change: str, company_id: str | None, detail: Values | None = None) -> None:
    """Write a change to the Worker log. Called before the change, and its timeline entry, are sent to the database.

    detail holds the stored values as they are (ids, cents), which the sentence shows in words.
    """
    record = {
        "event": "carmen_audit",
        "change": change,
        "company_id": company_id,
        "by": request.state.identity["id"],
        "request_id": request.state.request_id,
        **(detail or {}),
    }
    logger.info(json.dumps(record, default=str))


def answer_subject(prompts: dict[str, str], model: str | None = None) -> Callable[[str], str]:
    """The start of the sentence for a changed answer: it names the question, and the run that replaced
    the answer. Answers are kept by the question's id, so two questions with one wording stay two."""

    def start(criterion_id: str) -> str:
        prompt = prompts.get(criterion_id, criterion_id)
        return f'With the run by {model}, the answer to "{prompt}"' if model else f'The answer to "{prompt}"'

    return start


def held(row: Row, fields: dict[str, type]) -> Row:
    """What a record holds, for the record of its deletion: its writable columns, also the empty ones,
    because the delete is written only while all of them are still so."""
    return {column: row.get(column) for column in fields}


async def link_names(request: Request, before: Values, after: Values | None) -> dict[str, str]:
    """The names of the records that a change points to, by id, so a sentence shows a name and not an id.

    One read, and only when a link is part of the change. It never raises: a name that cannot be
    read is shown as a record with no name, and the ids are in the Worker log.
    """
    wanted: dict[tuple[str, str], set[str]] = {}
    for column in after if after is not None else before:
        if column in LINKS:
            for values in (before.get(column), (after or {}).get(column)):
                ids = cast(list[Any], values) if isinstance(values, list) else [values]
                wanted.setdefault(LINKS[column], set()).update(str(one) for one in ids if one)
    wanted = {link: ids for link, ids in wanted.items() if ids}
    if not wanted:
        return {}
    database = db(request)
    try:
        statements = [
            database.prepare(f"SELECT id, {name} AS name FROM {table} WHERE id IN ({', '.join('?' * len(ids))})").bind(*ids)
            for (table, name), ids in wanted.items()
        ]
        results = await database.batch(statements)
        return {row["id"]: row["name"] for result in results for row in result["results"] if row["name"]}
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_step_failed", "step": "read_link_names", "error": str(e)}))
        return {}


async def audit(
    request: Request,
    what: str,
    company_id: str | None,
    before: Row,
    after: Values | None,
    subject: Callable[[str], str] | None = None,
    guard: tuple[str, str] | None = None,
) -> list[Any]:
    """Record an edit (after is the new values) or a delete (after is None) before it is carried out.

    guard names the table and the id of the record. The statements then start with edit_guard, so
    the entry and the change are written only while the old values are still the ones this entry
    names (for a delete: while the record is still there); the handler carries reread.

    The order is fixed: first a line in the Worker log, written here and now; then the timeline entry
    and the change itself, sent together. This returns the statement that adds the permanent SYSTEM
    entry, plain sentences that hold the old values (specs/050-plain-change-entries/spec.md), to the
    company's timeline. The caller puts that statement first in the same transaction as the change,
    so the change cannot happen without its record.

    The result is a list of statements. With no company (a service, a rubric question, a task with no
    company) it holds only the guard: the timeline belongs to a company, so the Worker log is the
    only record of such a change.
    """
    body = describe_change(what, before, after, await link_names(request, before, after), subject)
    if after is not None and not body:
        # The changes came to nothing: no line, no entry (specs/078-audit6-patterns/spec.md). The guard stays.
        return [edit_guard(db(request), guard[0], guard[1], before, after)] if guard and after else []
    old = before if after is None else {column: before.get(column) for column in after}
    log_change(request, body, company_id, {"before": old, "after": after})
    # A delete holds everything its entry says the record held, the owner and status it was allowed by
    # among them, so before names every such column, also an empty one (specs/077-audit5-classes/spec.md).
    # It holds them also with no company, where there is no entry (specs/078-audit6-patterns/spec.md).
    held_still = [edit_guard(db(request), guard[0], guard[1], before, before if after is None else after)] if guard else []
    if company_id is None:
        return held_still
    entry = {
        "id": str(uuid.uuid4()),
        "company_id": company_id,
        "kind": "SYSTEM",
        "body": body,
        "created_by": request.state.identity["id"],
    }
    return [*held_still, insert(db(request), "activity", entry)]


# The date an agreement enters its renewal window: its own notice days before its end, or the default.
NOTICE_DATE = "date(a.end_date, '-' || COALESCE(a.renewal_notice_days, ?) || ' days')"


TODAY_TASKS = (
    "SELECT t.*, c.name AS company_name FROM task t LEFT JOIN company c ON c.id = t.company_id"
    " WHERE t.status = 'OPEN' AND t.due_date {} ? ORDER BY t.due_date, t.created_at, t.id"
)


TODAY_LEADS = f"SELECT {COMPANY_ROW} FROM company WHERE {stage_of('company')} = 'LEAD' AND archived_at IS NULL AND {{}}"


TODAY_UNSCORED = TODAY_LEADS.format("fit_score IS NULL AND need_score IS NULL ORDER BY created_at DESC, id")


# Binds: the default notice days twice, and today's date.
TODAY_RENEWING = (
    f"SELECT a.*, p.company_id, c.name AS company_name, {NOTICE_DATE} AS notice_date FROM agreement a"
    " JOIN property p ON p.id = a.property_id JOIN company c ON c.id = p.company_id WHERE a.status = 'ACTIVE' AND a.end_date IS NOT NULL"
    f" AND {NOTICE_DATE} <= ? ORDER BY a.end_date, a.id"
)


def agreement_label(agreement: Row) -> str:
    return f"the agreement {agreement['title'] or agreement['type']}"


# The file is an object in the private R2 bucket DOCS, at <company_id>/<document_id>. The row holds
# its name, type, size, and checksum. The object is written first, then the row; the row is deleted
# first, then the object.


def bucket(request: Request) -> Any:
    return request.scope["env"].DOCS


class StepFailed(Exception):
    """A database step of a machine method failed. The door that was used logs it and answers."""

    def __init__(self, step: str, cause: Exception) -> None:
        super().__init__(step)
        self.step, self.cause = step, cause


def job_request(env: Any, name: str) -> Request:
    """A request for a job that has none, so the job can use the code a person's request uses. It has
    no caller: the record of a change says the job's name where a request has its id."""
    return Request({"type": "http", "env": env, "state": {"identity": {"id": None, "machine": True}, "request_id": name}})
