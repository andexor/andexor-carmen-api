# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""A property's logo: the icon of its website (specs/102-company-logo/spec.md, specs/126-properties/spec.md).

The scheduler looks for the icon once for each website a property has, and keeps it in the private
bucket LOGOS. It is served from here, so a browser never calls a company's site. A company shows the
logo of its primary property.

Every icon that is stored gets a key of its own (<property id>/<a random id>), and the row names the
key (property.logo_key). So the object is written first, then the row; an object is deleted only
after the row stopped naming it; and two writers at the same moment never replace or delete the
object that the row names. What a writer that lost leaves behind cannot be reached.
"""

import asyncio
import json
import logging
import uuid
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse, Response

import access
import contract
import pages
import screens
from core import COMPANY_ROW, NOW, ForProperty, app, company_label, db, error, failed, log_change, log_error, property_of
from records import whole_setting
from roles import READ, WRITE, action
from scoring import Row

logger = logging.getLogger("carmen")

# The settings, each with the value that is used when the setting is missing.
LOGO_SETTINGS = {
    "logo.max_bytes": 262144,  # the largest icon that is stored
    "logo.sites_per_run": 10,  # sites looked at in one run of the scheduler; the rest wait for the next hour
}

# Due: the icon was not yet looked for at the website the property has now, whether its ownership is confirmed or not
# (work never waits for it). The newest property first. A site the SITE_CHECK rules block (a reserved name, an IP
# address) is not called, except for the pipeline's companies, so that the smoke test looks at a name under .example,
# which has no icon and costs nothing.
# The condition, on a property p of a company c, is also what makes a logo pending (specs/127-pending-data/spec.md).
LOGO_IS_DUE = (
    "p.website IS NOT NULL AND p.logo_website IS NOT p.website"
    f" AND c.archived_at IS NULL AND (c.pipeline_test = 1 OR NOT {screens.blocked('SITE_CHECK', {'DOMAIN': 'p.domain'})})"
)
LOGO_DUE = (
    "SELECT p.id, p.company_id, p.website, p.domain, p.logo_key FROM property p JOIN company c ON c.id = p.company_id"
    f" WHERE {LOGO_IS_DUE} ORDER BY p.created_at DESC, p.id LIMIT ?"
)

# The result is recorded only while the property still has the website that was looked at (a domain
# changes only with its website). Binds: the website, the key of the stored icon or none, the property's id.
# updated_at is not touched: a logo is no person's work.
MARK = f"UPDATE property SET logo_website = ?1, logo_key = ?2, logo_at = CASE WHEN ?2 IS NOT NULL THEN {NOW} END WHERE id = ?3 AND website IS ?1"
MARK_AGAIN = f"{MARK} RETURNING id, logo_at"  # a person asked for it
# The scheduler's: the first of two runs to record a website wins, and the other changes nothing.
MARK_DUE = f"{MARK} AND logo_website IS NOT ?1 RETURNING id, logo_at"


def logo_setting(settings: dict[str, str], key: str) -> int:
    return whole_setting(settings.get(key), LOGO_SETTINGS[key], 1)


def may_have_logo(site: Row) -> bool:
    """A platform page (no domain) shows that site's icon, not the business's."""
    return bool(site["domain"]) and pages.site_url(site["website"]) is not None


async def keep(env: Any, property_id: str, icon: tuple[bytes, str]) -> str:
    """Store an icon under a new key of its own, and return the key."""
    from pyodide.ffi import to_js

    data, kind = icon
    key = f"{property_id}/{uuid.uuid4()}"
    options = {"httpMetadata": {"contentType": kind}}
    # An ArrayBuffer, as for a document: bytes would be walked one at a time by the Workers Python layer.
    await env.LOGOS.put(key, to_js(data).buffer, to_js(options, dict_converter=access.js_module().Object.fromEntries))
    return key


async def remove(env: Any, keys: list[str | None]) -> None:
    """Delete icons that no row names any more. Never raises: a logo is served only by the key a row
    names, so an object that stays behind cannot be reached."""
    # shortcut: one request for each logo, so an undo of over about 900 companies with logos leaves the rest in the bucket; delete by list then
    for key in keys:
        try:
            if key:
                await env.LOGOS.delete(key)
        except Exception as e:
            logger.error(json.dumps({"event": "carmen_logo_failed", "step": "remove_logo", "key": key, "why": f"{type(e).__name__}: {e}"[:300]}))


async def logo_checks(env: Any, settings: dict[str, str]) -> int:
    """The scheduler's step: look for the icon of every site that is due. Returns how many properties
    it recorded a result for, with or without an icon."""
    database = env.DB
    most, sites = logo_setting(settings, "logo.max_bytes"), logo_setting(settings, "logo.sites_per_run")
    found = await database.prepare(LOGO_DUE).bind(sites).all()
    due: list[Row] = found["results"]
    if not due:
        return 0
    free = asyncio.Semaphore(pages.FETCHES_AT_ONCE)  # as for the uptime checks

    async def look(site: Row) -> tuple[bytes, str] | None:
        if not may_have_logo(site):
            return None  # recorded as no logo, so that it does not stay at the front of the queue
        async with free:
            return await pages.find_icon(site["website"], most)  # never raises

    icons = await asyncio.gather(*(look(site) for site in due))
    marked: list[tuple[Row, str | None]] = []
    statements: list[Any] = []
    for site, icon in zip(due, icons):
        key = None
        if icon:
            try:
                key = await keep(env, site["id"], icon)
            except Exception as e:
                # Ours to fix, not the site's: nothing is recorded, and the property stays due.
                logger.error(
                    json.dumps({"event": "carmen_logo_failed", "step": "store_logo", "company_id": site["company_id"], "property_id": site["id"], "why": f"{type(e).__name__}: {e}"[:300]})
                )
                continue
        marked.append((site, key))
        statements.append(database.prepare(MARK_DUE).bind(site["website"], key, site["id"]))
    if not statements:
        return 0
    try:
        results = await database.batch(statements)
    except Exception:
        await remove(env, [key for _, key in marked])  # no row names what this run stored
        raise
    won = [bool(result["results"]) for result in results]
    # A run that recorded its result deletes the icon the row named before; one that lost deletes its own.
    await remove(env, [site["logo_key"] if recorded else key for (site, key), recorded in zip(marked, won)])
    return sum(won)


@app.get(
    "/api/v1/companies/{company_id}/logo",
    response_class=Response,
    responses={200: {"description": "The image", "content": {"image/*": {"schema": {"type": "string", "format": "binary"}}}}},
)
@action(READ)
async def read_logo(request: Request, company_id: str, property_id: ForProperty = None) -> Response:
    try:
        found, chosen = await property_of(db(request), company_id, property_id)
        row = await db(request).prepare("SELECT logo_key FROM property WHERE id = ?").bind(chosen).first() if chosen else None
    except Exception as e:
        return failed(request, "load_property", e)
    if not found or not row or not row["logo_key"]:
        return error(request, 404)  # the UI shows the company's initials
    try:
        stored = await request.scope["env"].LOGOS.get(row["logo_key"])
        data = bytearray()
        if stored:
            async for piece in stored.body:  # at most logo.max_bytes
                data += piece.to_bytes()
    except Exception as e:
        return failed(request, "fetch_logo", e)
    # The type is told from the bytes again, so nothing but an image is ever answered from this address.
    kind = pages.image_type(bytes(data))
    if not kind:
        log_error(request, "fetch_logo", LookupError(f"no image in the bucket at {row['logo_key']}"))
        return error(request, 404)
    return Response(bytes(data), media_type=kind, headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"})


# For a person who wants the icon looked for again: the site has a new one, or it did not answer the first time.
@app.post("/api/v1/companies/{company_id}/logo", response_model=contract.Logo)
@action(WRITE)
async def fetch_logo(request: Request, company_id: str, property_id: ForProperty = None) -> JSONResponse:
    database, env = db(request), request.scope["env"]
    try:
        found, chosen = await property_of(database, company_id, property_id)
        company = await database.prepare(f"SELECT {COMPANY_ROW} FROM company WHERE id = ?").bind(company_id).first()
        site = await database.prepare("SELECT * FROM property WHERE id = ?").bind(chosen).first() if chosen else None
        setting = await database.prepare("SELECT value FROM setting WHERE key = 'logo.max_bytes'").first()
    except Exception as e:
        return failed(request, "load_property", e)
    if not found or not company:
        return error(request, 404)
    if not site or not may_have_logo(site):
        return error(request, 409)  # no website, or no public website of its own
    icon = await pages.find_icon(site["website"], logo_setting({"logo.max_bytes": setting["value"]} if setting else {}, "logo.max_bytes"))  # never raises
    key = None
    try:
        if icon:
            key = await keep(env, site["id"], icon)
    except Exception as e:
        return failed(request, "store_logo", e)
    # A logo is no entry in the timeline: the Worker log is the record.
    log_change(request, f"The logo of {company_label(company)} was looked for again at {site['website']}: {'an icon was found' if icon else 'no icon was found'}.", company_id)
    try:
        marked = await database.batch([database.prepare(MARK_AGAIN).bind(site["website"], key, site["id"])])
        rows: list[Row] = marked[0]["results"]
    except Exception as e:
        await remove(env, [key])  # no row names what this call stored
        return failed(request, "mark_logo", e)
    if not rows:
        await remove(env, [key])
        return error(request, 409)  # the website changed meanwhile: nothing is recorded, and the scheduler looks at the new one
    await remove(env, [site["logo_key"]])  # the icon the row named before
    return JSONResponse({"logo_at": rows[0]["logo_at"]})
