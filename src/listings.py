# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""The page of a business's listing on Google, which says that the owner has claimed it (specs/144-google-listing/spec.md).

A web search finds the page and gives a model only a part of it, without that sentence. So Carmen opens the page itself.
Everything here but claimed_listing is pure.
"""

import json
import logging
import re
from collections.abc import Iterable
from typing import Any, cast

import pages

logger = logging.getLogger("carmen")

KEY = "google_business_profile"  # the fact key that the page answers
ADDRESS = "https://business.google.com/v/"  # the only pages opened here
MOST = 3  # pages opened in one run
CLAIMED = "the business owner has claimed their business listing on google"
STATEMENT = "The verification badge means that the business owner has claimed their business listing on Google."
PHONE = re.compile(r"(?<![\d.-])(?:\+?1[-. ]?)?\(?([2-9]\d\d)\)?[-. ]{0,2}(\d{3})[-. ]?(\d{4})(?![\d-])", re.ASCII)


def phones(text: object) -> set[str]:
    """The phone numbers of the United States and Canada that a text states, as XXX-XXX-XXXX."""
    return {"-".join(found) for found in PHONE.findall(text)} if isinstance(text, str) else set()


def addresses(found: Iterable[object], report: str) -> list[str]:
    """The listing pages among the addresses that a search found, those that the report names first, at most MOST."""
    listed = list(dict.fromkeys(url for url in found if isinstance(url, str) and url.startswith(ADDRESS)))
    return sorted(listed, key=lambda url: url not in report)[:MOST]


def own_phones(phone: object, report: str) -> set[str]:
    """The company's phone numbers: the one in its record, and those in the parts of the report that do not speak of Google.
    A listing of another business with a like name can stand in the part about Google, with its number."""
    parts = [part for part in re.split(r"\n\s*\n", report) if "google" not in part.lower()]
    return phones(phone).union(*(phones(part) for part in parts))


def matching(text: str, own: set[str]) -> str | None:
    """The company's phone number on a listing page that says the owner has claimed it, or None."""
    if CLAIMED not in " ".join(text.lower().split()):
        return None
    return min(phones(text) & own, default=None)


async def claimed_listing(found: Iterable[object], phone: object, report: str, fetch: Any) -> tuple[str, str] | None:
    """The address of the company's own claimed listing on Google and the phone number that shows it is the company's, or
    None. A page that cannot be opened is left out: fetch logs why."""
    own = own_phones(phone, report)
    opened = 0
    listed = addresses(found, report)
    for url in listed if own else []:
        page = await fetch(url)
        if isinstance(page, str) or not page[0].startswith(ADDRESS):
            continue
        opened += 1
        if number := matching(pages.read(page[1], page[0])[0], own):
            logger.info(json.dumps({"event": "carmen_google_listing", "found": len(listed), "opened": opened, "claimed": url[:300]}))
            return url, number
    logger.info(json.dumps({"event": "carmen_google_listing", "found": len(listed), "opened": opened, "own_phones": len(own), "claimed": None}))
    return None


def said(url: str, number: str) -> str:
    """The part that Carmen adds to the report."""
    return (
        f"**Google listing, opened by Carmen**\nCarmen opened {url} after the report above was written. The page shows the company's phone"
        f" number, {number}, and Google says there about the listing: \"{STATEMENT}\" This replaces what the report above says about its owner."
    )


def with_fact(facts: list[Any], url: str, number: str) -> list[Any]:
    """The facts with the YES, which code records, not the model, in place of what the model gave for that key."""
    notes = f'Found by Carmen: the page of the listing on Google shows the company\'s phone number, {number}, and says: "{STATEMENT}"'
    kept: list[Any] = []
    for given in facts:
        given_key: Any = cast(dict[str, Any], given).get("key") if isinstance(given, dict) else None
        if given_key != KEY:
            kept.append(given)
    return [*kept, {"key": KEY, "value": "YES", "quote": None, "source_url": url, "notes": notes}]
