# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""The sites that research found for a company (specs/126-properties/spec.md, decisions 14 to 24).

A research run reports each site the company runs as a fact `company_site`. Right after the run succeeds, a message
{"found_sites": run_id} on the RUNS queue checks them: a site that is already one of the company's properties, or that a
person decided is not related to it, is left alone; a site that another company's property holds is a conflict in
Ownership to review, naming both companies; every other site becomes a property of the company, UNCONFIRMED unless
Carmen checks evidence that it is the company's. The same job checks that evidence for the researched property itself
when it is UNCONFIRMED. ai_run.sites_checked_at marks a run as done, and the scheduler's step found_sites queues a run
whose delivery was cut off."""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections.abc import Iterable
from typing import Any
from urllib.parse import urlsplit

import auto_runs
import pages
import runs
import scores
import screening
import screens
from core import NOW, claim_job, finish_job, job_request, logger, utc_now
from records import has_scheme
from properties import CONFIRMED, PLATFORM_PAGE, UNCONFIRMED, Match, matcher, under
from scoring import Row

KEY = "company_site"  # the fact key of a site the company runs (decision 14)
CLAIM_MINUTES = 15  # a queue delivery ends after 15 minutes
SCHEDULER_MINUTES = 15  # a run whose check was not done this long after it finished was cut off
SCHEDULER_RUNS = 20  # the most runs the scheduler queues at once

# A research run whose found sites are checked: its result is the company's (one research model, applied by itself),
# never a comparison, which changes nothing.
RUN = (
    "SELECT r.id, p.company_id, r.property_id, r.kind, r.status, r.auto_apply, r.sites_checked_at, c.name AS company_name, c.pipeline_test"
    " FROM ai_run r JOIN property p ON p.id = r.property_id JOIN company c ON c.id = p.company_id WHERE r.id = ?"
)
FOUND = "SELECT value, notes, source_url FROM ai_run_fact WHERE ai_run_id = ? AND key = ? ORDER BY id"
PROPERTIES = "SELECT id, website, domain, kind, ownership FROM property WHERE company_id = ? ORDER BY is_primary DESC, created_at, id"
NOT_RELATED = "SELECT host FROM property_not_related WHERE company_id = ?"
CONTACT_EMAILS = "SELECT email FROM contact WHERE company_id = ? AND email IS NOT NULL"
DONE = "UPDATE ai_run SET sites_checked_at = ? WHERE id = ? AND sites_checked_at IS NULL"
# The property of another company that holds a site's registrable domain, for a conflict. Binds: the registrable
# domain, the company research ran for.
HOLDER = (
    "SELECT id FROM property WHERE company_id <> ?2 AND (domain = ?1 OR substr(domain, -length(?1) - 1) = '.' || ?1)"
    " ORDER BY is_primary DESC, created_at, id LIMIT 1"
)
# A conflict, once for a company and a property; a closed one stays closed. Binds: id, company, property, site, run.
CONFLICT = (
    "INSERT INTO ownership_conflict (id, company_id, property_id, website, ai_run_id) VALUES (?1, ?2, ?3, ?4, ?5)"
    " ON CONFLICT (company_id, property_id) DO NOTHING"
)
# A found site as a new property of the company, only while nothing holds it and no person decided it is not related.
# Binds: id, company, website, domain, kind, ownership, reason, host.
ADD = (
    "INSERT INTO property (id, company_id, website, domain, kind, stage, is_primary, ownership, ownership_change_source, ownership_change_reason)"
    " SELECT ?1, ?2, ?3, ?4, ?5, 'LEAD', 0, ?6, 'AUTOMATIC', ?7"
    " WHERE NOT EXISTS (SELECT 1 FROM property WHERE (?4 IS NOT NULL AND domain = ?4) OR (?4 IS NULL AND kind = 'PLATFORM_PAGE' AND website = ?3))"
    " AND NOT EXISTS (SELECT 1 FROM property_not_related WHERE company_id = ?2 AND host = ?8)"
)
# A timeline entry written only when the property above was made. Binds: id, company, body, property.
ADDED_ENTRY = "INSERT INTO activity (id, company_id, kind, body) SELECT ?1, ?2, 'SYSTEM', ?3 WHERE EXISTS (SELECT 1 FROM property WHERE id = ?4)"
# Carmen confirms an UNCONFIRMED property on evidence. Binds: the property, the reason.
CONFIRM = (
    f"UPDATE property SET ownership = '{CONFIRMED}', ownership_held_at = NULL, ownership_change_source = 'AUTOMATIC', ownership_changed_by = NULL,"
    f" ownership_change_reason = ?2, updated_at = {NOW} WHERE id = ?1 AND ownership = '{UNCONFIRMED}'"
)
# Its timeline entry, written before it and only while the property is still UNCONFIRMED. Binds: id, company, body, property.
CONFIRMED_ENTRY = (
    "INSERT INTO activity (id, company_id, kind, body) SELECT ?1, ?2, 'OWNERSHIP_CHANGE', ?3"
    f" WHERE EXISTS (SELECT 1 FROM property WHERE id = ?4 AND ownership = '{UNCONFIRMED}')"
)


def log(run_id: str, outcome: str, detail: str = "") -> None:
    logger.info(json.dumps({"event": "carmen_found_sites", "run_id": run_id, "outcome": outcome, "detail": detail}))


def host_of(website: str | None, domain: str | None) -> str:
    """The host of a site as property_not_related names it."""
    return str(domain or website or "").lower()


# ---- The evidence that a site is the company's (decision 20) ---------------------------------------

LEGAL_ENDINGS = ("inc", "incorporated", "llc", "l l c", "ltd", "limited", "co", "corp", "corporation", "company", "pllc", "lp", "llp")


def words(text: str) -> str:
    """Text as lowercase words of letters and digits, one space apart, with spaces at both ends."""
    return f" {' '.join(re.findall(r'[a-z0-9]+', text.lower()))} "


def name_of(company_name: str | None) -> str | None:
    """The words of a company's name without its legal ending ("Acme Plumbing, LLC" is "acme plumbing"), or None for a
    name too short to tell a page apart: fewer than 4 letters and digits."""
    found = words(company_name or "").strip()
    for ending in LEGAL_ENDINGS:
        if found.endswith(f" {ending}"):
            found = found[: -len(ending) - 1].strip()
            break
    return found if len(found.replace(" ", "")) >= 4 else None


def shows_name(page_text: str, company_name: str | None) -> bool:
    """Whether the page shows the company's name, as whole words in any case and spacing."""
    name = name_of(company_name)
    return bool(name) and f" {name} " in words(page_text)


def link_host(base: str, address: str) -> str:
    """The host a link of the page goes to, without "www."; empty for a link that is not a web address."""
    try:
        parts = urlsplit(address if has_scheme(address) else f"https://{urlsplit(base).hostname or ''}/{address.lstrip('/')}")
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https"):
        return ""
    return (parts.hostname or "").rstrip(".").removeprefix("www.").lower()


def links_to(base: str, links: Iterable[tuple[str, str]], domains: Iterable[str]) -> str | None:
    """The first of the domains (a confirmed property of the same company) that a link of the page goes to, or to a name
    under it; else None."""
    wanted = [domain.lower() for domain in domains if domain]
    for address, _ in links:
        host = link_host(base, address)
        for domain in wanted:
            if host and under(host, domain):
                return domain
    return None


def email_at(emails: Iterable[str], domain: str | None) -> str | None:
    """The first email address at the site's domain, or at a name under it; else None."""
    if not domain:
        return None
    for email in emails:
        at = email.rsplit("@", 1)[-1].strip().lower() if "@" in email else ""
        if at and under(at, domain.lower()):
            return email
    return None


def evidence(site_domain: str | None, page_text: str, page_base: str, links: list[tuple[str, str]], company_name: str | None,
             confirmed_domains: list[str], emails: list[str]) -> str | None:
    """The reason Carmen confirms a site by its home page (decision 20, evidence 2 and 3), or None when the page does not
    show it. Both need the page to show the company's name."""
    if not shows_name(page_text, company_name):
        return None
    if linked := links_to(page_base, links, [domain for domain in confirmed_domains if domain != site_domain]):
        return f"Its home page links to {linked}, a confirmed property of the company, and shows the company's name"
    if email := email_at(emails, site_domain):
        return f"A contact's email address ({email}) is at its domain, and its home page shows the company's name"
    return None


def subdomain_reason(site_domain: str | None, registrable: str | None, confirmed_domains: list[str]) -> str | None:
    """The reason a found name under the domain of a confirmed property of the same company starts CONFIRMED (decision 19,
    evidence 1), or None."""
    if not site_domain or not registrable:
        return None
    for domain in confirmed_domains:
        if domain != site_domain and under(site_domain, domain):
            return f"A name under {domain}, a confirmed property of the company"
    return None


async def read_home(website: str | None) -> tuple[str, str, list[tuple[str, str]]] | None:
    """The home page as (its address after redirects, its text, its links), or None when it cannot be read."""
    url = pages.site_url(website)
    if not url:
        return None
    fetched = await pages.fetch_page(url)  # never raises
    if isinstance(fetched, str):
        return None
    base, html = fetched
    text, links = pages.read(html)
    return base, text, links


# ---- The job ---------------------------------------------------------------------------------------


async def process_found_sites(env: Any, run_id: str, holder: str, redelivered: bool = False) -> None:
    """Check the sites a research run found, and the evidence for its property. Never raises: a failure is in the
    Worker log, and the scheduler queues the run again while sites_checked_at is empty."""
    database = env.DB
    try:
        run = await database.prepare(RUN).bind(run_id).first()
        if not run or run["kind"] != "RESEARCH" or run["status"] != "SUCCEEDED" or not run["auto_apply"] or run["sites_checked_at"]:
            return log(run_id, "skipped", "not a research run whose result is the company's, or checked already")
        outcome, mine = await claim_job(database, f"found_sites:{run_id}", holder, CLAIM_MINUTES, once=True, redelivered=redelivered)
        if outcome in ("BUSY", "DONE"):
            return log(run_id, "skipped", "another delivery works on it" if outcome == "BUSY" else "checked already")
        said = await check(env, run)
        await database.prepare(DONE).bind(utc_now(), run_id).run()
        await finish_job(database, f"found_sites:{run_id}", mine)
        log(run_id, "done", said)
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_error", "step": "found_sites", "run_id": run_id, "error": type(e).__name__, "description": str(e)[:300]}))


async def check(env: Any, run: Row) -> str:
    """The work of one run: add, confirm, or record a conflict for each found site, then check the run's own property.
    Answers what was done, for the log."""
    database = env.DB
    company_id: str = run["company_id"]
    found = (await database.prepare(FOUND).bind(run["id"], KEY).all())["results"]
    owned: list[Row] = (await database.prepare(PROPERTIES).bind(company_id).all())["results"]
    hosts = {row["host"] for row in (await database.prepare(NOT_RELATED).bind(company_id).all())["results"]}
    emails = [row["email"] for row in (await database.prepare(CONTACT_EMAILS).bind(company_id).all())["results"]]
    # A site the SITE_CHECK rules block is not fetched; the pipeline's companies are, as for uptime and logos.
    rules = [] if run["pipeline_test"] else await screens.rules(database, "SITE_CHECK")
    confirmed = [row["domain"] for row in owned if row["ownership"] == CONFIRMED and row["domain"]]
    match = await matcher(database, [row["value"] for row in found])
    added: list[tuple[Match, str | None]] = []
    conflicts = 0
    seen: set[str] = set()
    for row in found:
        one = match(row["value"])
        site = one.site
        host = host_of(site.website, site.domain)
        if not pages.site_url(site.website or site.domain) or host in seen or host in hosts:
            continue
        seen.add(host)
        if one.property_id and one.company_id == company_id:
            continue  # already the company's property
        if one.company_id and one.company_id != company_id:
            holding: str | None = one.property_id
            if not holding:
                held: Row | None = await database.prepare(HOLDER).bind(site.registrable or site.domain, company_id).first()
                holding = held["id"] if held else None
            if holding:
                await database.prepare(CONFLICT).bind(str(uuid.uuid4()), company_id, holding, site.website or host, run["id"]).run()
                conflicts += 1
            continue
        added.append((one, None if site.kind == PLATFORM_PAGE else subdomain_reason(site.domain, site.registrable, confirmed)))
    # The home pages of the new sites, and of the run's own property when it is UNCONFIRMED, a few at a time.
    own = next((row for row in owned if row["id"] == run["property_id"]), None)
    to_read: list[str | None] = [one.site.website for one, reason in added if reason is None and one.site.kind != PLATFORM_PAGE and not blocked(one.site.domain, rules)]
    if own and own["ownership"] == UNCONFIRMED and own["kind"] != PLATFORM_PAGE and not blocked(own["domain"], rules):
        to_read.append(own["website"])
    homes = await read_all(to_read)
    made = 0
    for one, reason in added:
        site = one.site
        if reason is None and site.kind != PLATFORM_PAGE and (home := homes.get(site.website)):
            reason = evidence(site.domain, home[1], home[0], home[2], run["company_name"], confirmed, emails)
        new_id = str(uuid.uuid4())
        ownership = CONFIRMED if reason else UNCONFIRMED
        body = f"Research found the site {site.domain or site.website}, which is now a property of this company" + (
            f", confirmed: {reason[:1].lower()}{reason[1:]}." if reason else ", unconfirmed until a person or the evidence confirms it."
        )
        host = host_of(site.website, site.domain)
        await database.batch(
            [
                database.prepare(ADD).bind(new_id, company_id, site.website, site.domain, site.kind, ownership, reason or "Found by research", host),
                database.prepare(ADDED_ENTRY).bind(str(uuid.uuid4()), company_id, body, new_id),
            ]
        )
        made += 1
    confirmed_own = 0
    if own and own["ownership"] == UNCONFIRMED and (home := homes.get(own["website"])):
        if reason := evidence(own["domain"], home[1], home[0], home[2], run["company_name"], confirmed, emails):
            label = own["domain"] or own["website"]
            body = f"The ownership of the property {label} has changed from UNCONFIRMED to CONFIRMED: {reason[:1].lower()}{reason[1:]}."
            await database.batch(
                [
                    database.prepare(CONFIRMED_ENTRY).bind(str(uuid.uuid4()), company_id, body, own["id"]),
                    database.prepare(CONFIRM).bind(own["id"], reason),
                ]
            )
            await scores.rescore_company(job_request(env, "found_sites"), company_id)  # its scores now count; never raises
            confirmed_own = 1
    if made:
        await auto_runs.after_write(env, company_id)  # a new property is researched and scored (decision 22); never raises
    return f"{len(found)} sites found, {made} added, {conflicts} conflicts, {confirmed_own} researched property confirmed"


def blocked(domain: str | None, rules: list[screening.Rule]) -> bool:
    """Whether the SITE_CHECK rules keep Carmen from fetching the site (a reserved name, an IP address)."""
    return screening.blocked("SITE_CHECK", {"DOMAIN": domain}, rules)


async def read_all(websites: list[str | None]) -> dict[str | None, tuple[str, str, list[tuple[str, str]]]]:
    """The home pages that could be read, by website, at most pages.FETCHES_AT_ONCE at a time."""
    free = asyncio.Semaphore(pages.FETCHES_AT_ONCE)

    async def one(website: str | None) -> tuple[str | None, tuple[str, str, list[tuple[str, str]]] | None]:
        async with free:
            return website, await read_home(website)

    done = await asyncio.gather(*(one(website) for website in dict.fromkeys(websites)))
    return {website: home for website, home in done if home}


# ---- Starting the job ----------------------------------------------------------------------------


# The research runs whose found sites were not checked a while after they finished: their delivery was cut off, or
# their message was not sent. Binds: the moment before which they finished, the limit.
DUE = (
    "SELECT id FROM ai_run WHERE kind = 'RESEARCH' AND status = 'SUCCEEDED' AND auto_apply = 1 AND sites_checked_at IS NULL"
    " AND julianday(finished_at) < julianday(?) ORDER BY finished_at LIMIT ?"
)


async def found_sites_due(env: Any, before: str) -> int:
    """The scheduler's step found_sites: queue the runs whose check is due. Answers how many were queued."""
    due = await env.DB.prepare(DUE).bind(before, SCHEDULER_RUNS).all()
    for row in due["results"]:
        await runs.queue_found_sites(env, row["id"])
    return len(due["results"])
