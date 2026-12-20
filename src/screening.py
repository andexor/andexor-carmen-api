# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""Screening rules, the pure form (specs/125-run-rules/spec.md, FR-004 and FR-005): whether a value is blocked for a
purpose, and the registrable domain of a host by the Public Suffix List (specs/126-properties/spec.md, FR-005).

A rule is data, a row of screen_rule. A value is blocked for a purpose when an active BLOCK rule of the purpose
matches it and no active ALLOW rule of the purpose does (Ed, 2026-12-19: ALLOW wins). src/screens.py gives the same
rule as SQL, for the jobs that pick many rows in one statement; a property in tests/test_properties.py fails when
the two disagree. This module reads nothing and raises nothing."""

from collections.abc import Iterable, Mapping
from typing import Any

Rule = Mapping[str, Any]

# An IP address, as both forms read it: a name made only of digits and dots (an IPv4 address in any of its forms),
# or one that holds a colon (an IPv6 address). A domain name has neither shape.
DIGITS_AND_DOTS = frozenset("0123456789.")


def ascii_lower(text: str) -> str:
    """Lowercase for A to Z alone, as SQLite's lower() does, so that both forms read a value alike."""
    return text.translate(LOWER)


LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def clean(value: str | None) -> str:
    """A value as the rules compare it: without spaces around it, lowercase, with no dot at its end, as
    rtrim(lower(trim(value)), '.') reads it in SQL. A stage is compared as it is."""
    return ascii_lower((value or "").strip(" ")).rstrip(".")


def is_ip_address(value: str) -> bool:
    return bool(value) and (set(value) <= DIGITS_AND_DOTS or ":" in value)


def matches(rule: Rule, value: str | None) -> bool:
    """Whether one rule matches one value, whatever the rule's effect and whether it is active."""
    if rule["subject"] == "PROPERTY_STAGE":
        return value is not None and value == rule["value"]
    found, wanted = clean(value), str(rule["value"])
    if not found:
        return False
    match rule["match_type"]:
        case "EXACT":
            return found == wanted
        case "UNDER":
            return found == wanted or found.endswith("." + wanted)
        case "IP_ADDRESS":
            return is_ip_address(found)
        case _:
            return False  # a match this code does not know blocks nothing and allows nothing


def blocking(purpose: str, values: Mapping[str, str | None], rules: Iterable[Rule]) -> Rule | None:
    """The first active BLOCK rule of the purpose that matches one of the values (by the rule's subject), when no
    active ALLOW rule of the purpose matches one; else None. values maps a subject (DOMAIN, PROPERTY_STAGE, EMAIL,
    EMAIL_DOMAIN) to its value."""
    hits = [rule for rule in rules if rule["purpose"] == purpose and rule["active"] and rule["subject"] in values and matches(rule, values[rule["subject"]])]
    if any(rule["effect"] == "ALLOW" for rule in hits):
        return None
    return next((rule for rule in hits if rule["effect"] == "BLOCK"), None)


def blocked(purpose: str, values: Mapping[str, str | None], rules: Iterable[Rule]) -> bool:
    return blocking(purpose, values, rules) is not None


def suffix_candidates(host: str) -> list[str]:
    """The rules of the Public Suffix List that could apply to a host: each tail of its labels, as a name, as a
    wildcard over its parent, and as an exception. A query reads these few rows instead of the whole list."""
    labels = clean(host).split(".")
    found: list[str] = []
    for start in range(len(labels)):
        tail = ".".join(labels[start:])
        found += [tail, "!" + tail]
        if start + 1 < len(labels):
            found.append("*." + ".".join(labels[start + 1 :]))
    return found


def registrable(host: str, suffixes: Mapping[str, int]) -> tuple[str | None, bool]:
    """The registrable domain of a host by the Public Suffix List (its algorithm, publicsuffix.org/list), and whether
    the public suffix it rests on is in the private section, where hosting platforms list themselves. suffixes maps a
    rule to its private mark; it may hold only the rules of suffix_candidates. None for a host that is itself a public
    suffix. A host that no rule names rests on its last label, as the list's default rule "*" says."""
    labels = clean(host).split(".")
    if not host or "" in labels:
        return None, False
    best, private = 1, False  # the default rule: the last label
    for size in range(1, len(labels) + 1):
        tail = ".".join(labels[-size:])
        wildcard = "*." + ".".join(labels[-size + 1 :]) if size > 1 else None
        for rule in (tail, wildcard):
            if rule is not None and rule in suffixes and size >= best:
                best, private = size, bool(suffixes[rule])
    for size in range(len(labels), 0, -1):  # the longest exception first
        tail = ".".join(labels[-size:])
        if "!" + tail in suffixes:  # an exception: the suffix is one label shorter, and the exception wins
            best, private = size - 1, bool(suffixes["!" + tail])
            break
    if len(labels) <= best:
        return None, private
    return ".".join(labels[-best - 1 :]), private
