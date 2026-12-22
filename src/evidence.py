# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""When a model's NO, or its YES about recent posts, the phone, or a Google listing, is an answer (specs/140-published-evidence/spec.md). Pure.

A NO needs something that the company published and that shows it. That nothing was found shows nothing. So a model gives
with every NO the words that show it, copied from what it read, and code holds the NO to them: the words must be there, and
must not say only that something is missing. For a question about one kind of thing, such as a price or an email address, they
must also be about that kind (KINDS).
"""

import re
import unicodedata

NEGATIVE = frozenset({"NO", "FAIL"})  # the values that answer a yes-or-no question with NO (scoring.fact_answer)
LEAST = 8  # characters: fewer are found in any text
LONGEST = 500

_MARKS = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "*": " ", "_": " ", "`": " "})
_DASHES = re.compile("[\u2010-\u2015\u2212]")
_NEGATION = r"(?:no|not|none|nor|never|neither|nothing|without|lacks?|lacking|missing|absent|cannot|can't|couldn't|didn't|doesn't|don't|isn't|aren't|wasn't|weren't)"
_SEARCH = r"(?:found|find|finds|saw|see|seen|spotted|located|identified|detected|observed|discovered|confirm(?:ed)?|determine[ds]?|evident|evidence|present|visible|shown|listed|mentioned|mentions?|referenced|displayed|indicated|dated|disclosed)"
# Words of a reader about what the reader did not find: a negation and a word of searching in one sentence.
_NOT_FOUND = re.compile(rf"\b{_NEGATION}\b[^.;!?]*\b{_SEARCH}\b|\b{_SEARCH}\b[^.;!?]*\b(?:none|nothing|no)\b")
# "No" in an offer denies nothing: a free, no-obligation estimate is an offer to give one.
_OFFER = re.compile(r"\bno[- ](?:obligation|cost|charge|fee|hassle|pressure|risk|deposit)\b")
# Any other denial. "The website does not support online payments" is a reader's conclusion from what it did not see.
_MISSING = re.compile(rf"\b{_NEGATION}\b")
# What makes a sentence with "no" in it the company's own word, or a fact beside it: the company speaks or gives an
# instruction, or an email address, a time of day, or a year is stated.
_STATED = re.compile(r"\b(?:we|our|us|tells?|says?|states?|asks?|call(?!-))\b|@|\b\d{1,2}(?::\d\d)? ?(?:am|pm|a\.m|p\.m)\b|\b(?:19|20)\d\d\b", re.ASCII)


_SENTENCE = re.compile(r"[.;!?]+(?=\s|$)|\n")
_PART = re.compile(r"""["():]|\.\.\.""")


def plain(text: str) -> str:
    """Text as it is compared: one form of quotation marks, dashes, and spaces, no emphasis marks, and lowercase."""
    folded = unicodedata.normalize("NFKC", text).translate(_MARKS)
    return " ".join(_DASHES.sub("-", folded).lower().split())


def only_absence(words: str) -> bool:
    """True when the words say only that something was not found or is missing."""
    said = _OFFER.sub(" ", plain(words))
    return bool(_NOT_FOUND.search(said)) or bool(_MISSING.search(said) and not _STATED.search(said))


def stated(source: object) -> list[str]:
    """The sentences of what a model read that state something, in the form plain() gives. A sentence that says only that
    something is missing is left out, so no part of it is evidence either ("newsletter sign-up" out of "No newsletter
    sign-up is present")."""
    if not isinstance(source, str):
        return []
    return [said for said in map(plain, _SENTENCE.split(source)) if said and not only_absence(said)]


def shows_no(quote: object, read: list[str]) -> bool:
    """True when the quote that a model gave for a NO holds words that stand in what it read (stated). Models join two
    sentences or add a word around the company's own, so one part of the quote is enough; a sentence of the quote that
    says only that something is missing never counts."""
    if not isinstance(quote, str) or len(quote) > LONGEST:
        return False
    parts = [part.strip(" .,-") for said in stated(quote) for part in _PART.split(said)]
    return any(len(part) >= LEAST and any(part in sentence for sentence in read) for part in parts)


# A sentence that names another site of listings does not say which listing is claimed ("listed on Google and on Yelp
# (unclaimed)"), so it shows nothing about the one on Google.
_OTHER_LISTINGS = r"\b(?:yelp|manta|bbb|better business bureau|nextdoor|angi|angie's list|mapquest|yellow ?pages|yahoo|bing|apple maps|facebook|tripadvisor|houzz|thumbtack|homeadvisor|booksy|foursquare)\b"

# What a quote must be about to show a NO, for a fact key whose NO rests on one kind of published thing. A quote can stand
# in the report and still show nothing: a price range is no word on how to get a price, and a phone number alone asks
# nobody to call. A key that is not here, or a question with no key, is held to shows_no alone.
_ASKS = (  # the company tells customers to ask, or to come
    r"\b(?:call(?!-)|calling|telephone|phone(?! ?(?:number|:))|e-?mail us|text us|contact us|visit|ask|request|schedule|submit|fill|send"
    r"|get (?:a|my|your)|(?:quote|estimate|contact|request) form|in person|walk-?ins?|by (?:phone|mail|e-?mail)"
    r"|free,?[^.;]{0,25} (?:quotes?|estimates?|consultations?|inspections?))\b"
)
_KINDS_AS_TEXT = {
    "online_quotes": _ASKS,
    "online_booking": _ASKS,
    "contact_form_on_site": _ASKS + r"|https?://|\b(?:another|external|third-party) (?:site|website|page|form)\b",
    "online_checkout": r"\b(?:orders?|ordering|pay|paid|payments?|purchases?|buy|checkout|cash|sell|sold)\b",
    "own_domain_email": r"@|\b(?:gmail|outlook|hotmail|yahoo|aol|icloud|comcast|msn|att|bellsouth)\b",
    "phone_answered_any_hour": r"\b\d{1,2}(?::\d\d)? ?(?:am|pm|a|p|a\.m|p\.m)\b|\b(?:hours|closed|voicemail|after-hours|business days?)\b",
    "newsletter": r"\b(?:newsletters?|e-?mail updates?|mailing list|issues?|subscri\w+)\b",
    "regular_blog": r"\b(?:19|20)\d\d\b|\b(?:we|our)\b",
    "social_media_active": r"\b(?:19|20)\d\d\b|\b(?:we|our)\b",
    "google_business_profile": rf"^(?!.*{_OTHER_LISTINGS})(?:.*\bown this business\b|(?=.*\bgoogle\b).*\b(?:unclaimed|claim this business)\b)",
}
KINDS = {key: re.compile(pattern, re.ASCII) for key, pattern in _KINDS_AS_TEXT.items()}


def of_its_kind(key: object, quote: object) -> bool:
    """True when what the quote states is of the kind that shows a NO for this fact key."""
    kind = KINDS.get(key) if isinstance(key, str) else None
    return kind is None or any(kind.search(said) for said in stated(quote))


_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_DATE = re.compile(
    rf"\b(?P<y1>(?:19|20)\d\d)-(?P<m1>\d\d)(?:-(?P<d1>\d\d))?\b|\b(?P<m2>\d\d?)/(?P<d2>\d\d?)/(?P<y2>(?:19|20)\d\d)\b"
    rf"|\b(?:(?P<d3>\d\d?) )?{_MONTH.replace('(', '(?P<n3>', 1)} (?:(?P<d4>\d\d?)(?:st|nd|rd|th)?,? )?(?P<y3>(?:19|20)\d\d)\b|\b(?P<y4>(?:19|20)\d\d)\b",
    re.ASCII,
)
_NEWS = re.compile(r"\b(?:press|news|newsroom|announce\w*|releases?)\b")


def dates(said: str) -> list[str]:
    """The dates that a sentence in the form of plain() states, as YYYY-MM-DD. A part that is not stated is the first of its
    kind: "november 2026" is 2026-11-01."""
    found: list[str] = []
    for match in _DATE.finditer(said):
        part = match.groupdict()
        year = part["y1"] or part["y2"] or part["y3"] or part["y4"]
        month = _MONTHS.index(part["n3"]) + 1 if part["n3"] else int(part["m1"] or part["m2"] or 1)
        found.append(f"{year}-{month:02d}-{int(part['d1'] or part['d2'] or part['d3'] or part['d4'] or 1):02d}")
    return found


def news_is_old(words: str, read: list[str], since: str) -> bool:
    """True when the words given for a NO about recent news name a date, and neither they nor any sentence about news in
    what was read names a date after since, the start of the last 12 months. The newest item of any kind decides, so an old
    post of the company's own shows no NO beside a newer item (specs/140-published-evidence/spec.md, FR-004)."""
    named = dates(plain(words))
    news = [day for sentence in read if _NEWS.search(sentence) for day in dates(sentence)]
    return bool(named) and all(day <= since for day in [*named, *news])


# A report is read in parts, which start at a heading. Only a part about posts or news dates one, and only a part about social
# media dates a post there.
_HEADING = re.compile(r"\n(?=\s*(?:#{1,6} |\*\*))")
POSTS = re.compile(r"\b(?:blogs?|articles?|posts?|press|news|newsroom|announce\w*|releases?)\b")
SOCIAL = re.compile(r"\b(?:social[- ]media|facebook|instagram|linkedin|twitter|youtube|tiktok|bluesky|threads|mastodon|pinterest)\b")


def is_recent(source: object, since: str, today: str, given: tuple[str, ...] = (), about: re.Pattern[str] = POSTS) -> bool:
    """True when a part of what was read that is about posts or news, or about social media, states a date after since and before today: a YES about
    recent posts needs one. A date in given, which the prompt told the model, is no post's date, and neither is today. A month
    with no day counts when any of its days is after since."""
    parts = _HEADING.split(source) if isinstance(source, str) else []
    named = {day for part in parts if about.search(plain(part)) for sentence in stated(part) for day in dates(sentence)}
    return any(day < today and (since < day or (day.endswith("-01") and since[:7] == day[:7])) for day in named.difference(given))


# A YES for the phone needs a sentence about calls that says they are answered at any hour, or who answers them after hours.
# "24 hours" alone is not enough: "within 24 hours" is a time to reply.
_FULL_DAY = r"24[- ]?(?:hours?|hrs?)"
_DAYS = r"(?:weekends?|fridays?|saturdays?|sundays?|fri|sat|sun)\b"
_SOME_DAYS = re.compile(rf"\b(?:24 ?/ ?7|{_FULL_DAY})(?: a day)? \(?(?:on |during |every |all )?(?:the )?{_DAYS}|\b{_DAYS}:? \(?(?:open )?{_FULL_DAY}\b")
_ANY_HOUR = re.compile(
    rf"\b24 ?/ ?7\b|\b{_FULL_DAY},? (?:a day|per day|every day|daily|7|seven|emergency|phone|line|hotline|service|support|answering|live)\b"
    rf"|\b(?:open|available|answered|answers|reachable|operates) {_FULL_DAY}\b|\b(?:any hour|any ?time|around the clock|day (?:and|or) night)\b"
)
_AFTER_HOURS = re.compile(r"\b(?:after[- ]hours|answering service|call cent(?:er|re)|(?:ai|virtual) (?:phone )?(?:assistant|receptionist|agent))\b")
_CALLS = re.compile(r"\b(?:phones?|telephone|calls?|callers?|calling|hotline|line|numbers?)\b|\b\d{3}\)?[-. ]\d{3}[-. ]\d{4}\b", re.ASCII)


def is_any_hour(source: object) -> bool:
    """True when a sentence of what was read is about calls and says that they are answered at any hour. That the business
    is open at any hour says nothing about its phone. "24 hrs on weekends" leaves the other days out, and a report that says
    so can still sum it up as "a 24-hour phone line": then only a word on who answers after hours counts."""
    read = stated(source)
    some_days = any(_SOME_DAYS.search(said) for said in read)
    return any(
        _CALLS.search(said) and (not some_days and _ANY_HOUR.search(said) or _AFTER_HOURS.search(said) and "voicemail" not in said) for said in read
    )


# What shows that a business runs its listing on Google Maps. Hours, photos, and reviews do not: Google and its users add them.
# "Claimed" and "verified" count when they are about the listing: a company also claims a rating, and has verified reviews.
_LISTING = re.compile(r"\b(?:profile|listing|verification badge)\b")
_SAID_CLAIMED = re.compile(r"\bclaimed\b(?! (?:that|to|a|an|over|more|about)\b| \d)|\bverified\b(?! (?:google |customer |5-star |five-star )?(?:reviews?|ratings?|customers?|buyers?)\b)")
_REPLIES = re.compile(r"\bowner (?:has |also )?(?:repl|respon|answer)\w*|\b(?:repl|respon)\w* (?:from|by) (?:the|its) (?:owner|business|company)\b")
_NOT_GOOGLE = re.compile(_OTHER_LISTINGS)
_GUESSED = re.compile(r"\b(?:likely|probably|possibly|perhaps|appears?|seems?|may|might|could|suggests?|implies|unclear|whether)\b")


def is_claimed(source: object) -> bool:
    """True when a sentence of what was read says that the listing of the business on Google is claimed. A link to Google Maps
    shows no claim, and neither does a guess, or a sentence that also names another site of listings."""
    return any(
        "google" in said and (_LISTING.search(said) and _SAID_CLAIMED.search(said) or _REPLIES.search(said)) and not _GUESSED.search(said) and not _NOT_GOOGLE.search(said)
        for said in stated(source)
    )
