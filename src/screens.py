# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""Screening rules, read from the database (specs/125-run-rules/spec.md): the SQL form of src/screening.py for a job
that picks many rows in one statement, the rules for a check of one value, and the registrable domain of a host by
the Public Suffix List (specs/126-properties/spec.md, FR-005)."""

import json
from typing import Any

import screening
from screening import Rule

# A value as both forms read it: rtrim(lower(trim(value)), '.'), as screening.clean.
def _clean(column: str) -> str:
    return f"rtrim(lower(trim({column})), '.')"


def _match(column: str) -> str:
    """The SQL of screening.matches for a name or an address, over the rule s."""
    v = _clean(column)
    return (
        f"({v} <> '' AND ((s.match_type = 'EXACT' AND {v} = s.value)"
        f" OR (s.match_type = 'UNDER' AND ({v} = s.value OR substr({v}, -length(s.value) - 1) = '.' || s.value))"
        f" OR (s.match_type = 'IP_ADDRESS' AND ({v} NOT GLOB '*[^0-9.]*' OR instr({v}, ':') > 0))))"
    )


def _hits(purpose: str, effect: str, columns: dict[str, str]) -> str:
    subjects = " OR ".join(
        f"(s.subject = 'PROPERTY_STAGE' AND {column} = s.value)" if subject == "PROPERTY_STAGE" else f"(s.subject = '{subject}' AND {_match(column)})"
        for subject, column in columns.items()
    )
    return f"EXISTS (SELECT 1 FROM screen_rule s WHERE s.purpose = '{purpose}' AND s.active = 1 AND s.effect = '{effect}' AND ({subjects}))"


def blocked(purpose: str, columns: dict[str, str]) -> str:
    """The SQL condition that is true for a row whose values are blocked for the purpose: an active BLOCK rule
    matches one and no active ALLOW rule does. columns maps a subject to the SQL expression of its value, such as
    {"DOMAIN": "p.domain", "PROPERTY_STAGE": "p.stage"}. The purpose and the subjects are this code's own constants,
    never a caller's text; the rules are read in the statement that uses the condition."""
    for name in (purpose, *columns):
        if not name.replace("_", "").isalpha() or not name.isupper():
            raise ValueError(f"not a code: {name}")
    return f"({_hits(purpose, 'BLOCK', columns)} AND NOT {_hits(purpose, 'ALLOW', columns)})"


RULES = "SELECT * FROM screen_rule WHERE active = 1 AND purpose IN (SELECT value FROM json_each(?))"


async def rules(database: Any, *purposes: str) -> list[Rule]:
    """The active rules of the purposes, for a check of one value with screening.blocking."""
    found = await database.prepare(RULES).bind(json.dumps(list(purposes))).all()
    return list(found["results"])


SUFFIXES = "SELECT rule, private FROM public_suffix WHERE rule IN (SELECT value FROM json_each(?))"


async def registrable(database: Any, host: str) -> tuple[str | None, bool]:
    """The registrable domain of a host and whether it rests on a private suffix (screening.registrable), from the few
    rows of the Public Suffix List that could apply to it."""
    found = await database.prepare(SUFFIXES).bind(json.dumps(screening.suffix_candidates(host))).all()
    return screening.registrable(host, {row["rule"]: row["private"] for row in found["results"]})


async def suffixes(database: Any, hosts: list[str]) -> dict[str, int]:
    """The rows of the Public Suffix List that could apply to any of the hosts, as screening.registrable takes them: one
    read for many hosts (an import). The candidates are one JSON value, because D1 takes at most 100 bound values."""
    if not hosts:
        return {}
    wanted = sorted({rule for host in hosts for rule in screening.suffix_candidates(host)})
    found = await database.prepare(SUFFIXES).bind(json.dumps(wanted)).all()
    return {row["rule"]: row["private"] for row in found["results"]}
