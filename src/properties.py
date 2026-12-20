# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""The properties of a company (specs/126-properties/spec.md): its domains, subdomains, hosted sites, and pages on shared
sites, each with its own research, facts, scores, and stage.

A company's primary property is written with the company's website: when a company is made with one (a person, a lead,
an import) and when an edit gives it one or changes it. Everything the company held before its first property (its
runs, facts, answers, scores, deals, agreements, uptime checks) becomes that property's, as migration 0079 did for
the companies it found. Nothing here writes company columns."""

import uuid
from typing import Any

from core import NOW

# The kind of a primary property: a page of a shared site has no domain (records.derive_domain).
SHARED_PAGE, DOMAIN = "SHARED_PAGE", "DOMAIN"

# The first property of a company takes the company's stage and scores, so the company reads the same. Nothing is made
# when the company already has its primary property. Binds: the property, the website, the domain, the kind, the
# caller (none for automation), the company.
PRIMARY_INSERT = (
    "INSERT INTO property (id, company_id, website, domain, kind, stage, disqualified_reason, is_primary, fit_score, need_score,"
    " confidence, recommendation, lead_service_id, scored_at, score_token, logo_website, logo_at, logo_key, created_by)"
    " SELECT ?1, c.id, ?2, ?3, ?4, c.stage, c.disqualified_reason, 1, c.fit_score, c.need_score, c.confidence, c.recommendation,"
    " c.lead_service_id, c.scored_at, c.score_token, c.logo_website, c.logo_at, c.logo_key, ?5 FROM company c"
    " WHERE c.id = ?6 AND NOT EXISTS (SELECT 1 FROM property p WHERE p.company_id = c.id AND p.is_primary = 1)"
)
# A new website of a company is its primary property's. Binds: the company, the website, the domain, the kind.
PRIMARY_UPDATE = (
    f"UPDATE property SET website = ?2, domain = ?3, kind = ?4, updated_at = {NOW}"
    " WHERE company_id = ?1 AND is_primary = 1 AND (website IS NOT ?2 OR domain IS NOT ?3)"
)
PRIMARY = "(SELECT id FROM property WHERE company_id = ?1 AND is_primary = 1)"
# What the company held before its first property becomes the property's. Binds: the company.
ADOPTED = ("deal", "agreement", "ai_run", "enrichment_fact", "fact_cleared", "rubric_answer", "rubric_cleared", "uptime_check")
ADOPT = [f"UPDATE {table} SET property_id = {PRIMARY} WHERE company_id = ?1 AND property_id IS NULL AND {PRIMARY} IS NOT NULL" for table in ADOPTED]
ADOPT_SCORES = [
    "INSERT OR IGNORE INTO property_service (property_id, service_id, fit_score, need_score, confidence, recommendation)"
    f" SELECT {PRIMARY}, service_id, fit_score, need_score, confidence, recommendation FROM company_service WHERE company_id = ?1 AND {PRIMARY} IS NOT NULL",
    "INSERT OR IGNORE INTO property_offering (property_id, offering_id, need_score, confidence)"
    f" SELECT {PRIMARY}, offering_id, need_score, confidence FROM company_offering WHERE company_id = ?1 AND {PRIMARY} IS NOT NULL",
]


def kind_of(domain: str | None) -> str:
    return SHARED_PAGE if domain is None else DOMAIN


def primary_writes(database: Any, company_id: str, website: str | None, domain: str | None, by: str | None) -> list[Any]:
    """The statements that make the company's primary property for its website, or give the primary property a new
    website, and that make what the company held before the property's. None for a company with neither a website nor a
    domain: a property is a site, and the company waits for one (specs/126-properties/spec.md, decision 25). Each goes in
    the batch of the company's own write, after it. A domain or a shared page that another company's property holds
    fails the batch with a unique index: companies are never merged (decision 16)."""
    if website is None and domain is None:
        return []
    kind = kind_of(domain)
    return [
        database.prepare(PRIMARY_UPDATE).bind(company_id, website, domain, kind),
        database.prepare(PRIMARY_INSERT).bind(str(uuid.uuid4()), website, domain, kind, by, company_id),
        *(database.prepare(sql).bind(company_id) for sql in [*ADOPT, *ADOPT_SCORES]),
    ]
