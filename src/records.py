# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""What a caller may write to each kind of record. Pure: no input or output, so it is tested
without a Worker. See specs/002-companies-and-contacts/spec.md
and specs/003-activities-and-tasks/spec.md.
"""

import calendar
import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from collections.abc import Callable, Iterable, Mapping
from typing import Any, cast
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

import screening
from screening import Rule

Values = dict[str, Any]

# Writable columns and their JSON types. Every other column is set by the API or the database.
COMPANY_FIELDS: dict[str, type] = {
    **dict.fromkeys(
        (
            "name",
            "website",
            "stage",
            "source",
            "source_ref",
            "phone",
            "email",
            "street",
            "city",
            "region",
            "postal_code",
            "country",
            "industry",
            "naics_code",
            "meeting_mode",
            "geographic_scale",
            "summary",
            "disqualified_reason",
            "owner_id",
        ),
        str,
    ),
    "employee_count": int,
}
# The fields of a company's create and edit that are its primary property's (specs/126-properties/spec.md): a company has
# no website, stage, or reason of its own (migration 0086).
ON_PRIMARY_PROPERTY = ("website", "stage", "disqualified_reason")
# The columns of the company itself among its fields.
COMPANY_COLUMNS: dict[str, type] = {column: kind for column, kind in COMPANY_FIELDS.items() if column not in ON_PRIMARY_PROPERTY}
CONTACT_FIELDS: dict[str, type] = {
    **dict.fromkeys(("name", "title", "email", "phone", "role", "notes"), str),
    "is_primary": bool,
}

ACTIVITY_FIELDS: dict[str, type] = dict.fromkeys(("kind", "body", "occurred_at", "contact_id", "deal_id"), str)
NOTE_FIELDS: dict[str, type] = {"body": str, "version": int}
# A question about a company and an entry that answers it (specs/107-questions/spec.md).
QUESTION_FIELDS: dict[str, type] = {"question": str, "ai_run_id": str}
ANSWER_FIELDS: dict[str, type] = {"body": str, "version": int}
TASK_FIELDS: dict[str, type] = dict.fromkeys(
    ("title", "company_id", "deal_id", "agreement_id", "due_date", "status", "owner_id"), str
)
SERVICE_FIELDS: dict[str, type] = {
    **dict.fromkeys(("id", "name", "category"), str),
    **dict.fromkeys(("offered", "active"), bool),
    "sort_order": int,
}
# An offering never moves to another service, so service_id is no field of it: the route of a create names it.
OFFERING_FIELDS: dict[str, type] = {
    **dict.fromkeys(("name", "description"), str),
    **dict.fromkeys(("offered", "active"), bool),
    "sort_order": int,
}
CRITERION_FIELDS: dict[str, type] = {
    **dict.fromkeys(("section", "prompt", "help", "answer_type", "config_json", "enrichment_key"), str),
    **dict.fromkeys(("weight", "sort_order"), int),
    **dict.fromkeys(("active", "scored", "company_wide"), bool),
}
FACT_FIELDS: dict[str, type] = dict.fromkeys(("key", "value", "source_detail", "notes", "observed_at"), str)
DEAL_FIELDS: dict[str, type] = {
    **dict.fromkeys(
        (
            "company_id",
            "property_id",
            "name",
            "stage",
            "engagement_model",
            "primary_contact_id",
            "currency",
            "expected_close_date",
            "lost_reason",
            "notes",
            "owner_id",
        ),
        str,
    ),
    **dict.fromkeys(("one_time_value_cents", "monthly_value_cents"), int),
}
AGREEMENT_FIELDS: dict[str, type] = {
    **dict.fromkeys(
        (
            "company_id",
            "property_id",
            "deal_id",
            "parent_agreement_id",
            "type",
            "title",
            "status",
            "engagement_model",
            "amount_period",
            "performance_terms",
            "currency",
            "signed_date",
            "effective_date",
            "end_date",
            "terminated_at",
            "notes",
            "owner_id",
            "renewal_policy",
            "end_basis",
            "end_basis_reason",
        ),
        str,
    ),
    **dict.fromkeys(("amount_cents", "setup_fee_cents", "renewal_notice_days", "term_months"), int),
}
MODEL_FIELDS: dict[str, type] = {
    **dict.fromkeys(("provider", "model_id", "label", "notes"), str),
    **dict.fromkeys(("can_research", "can_score", "web_search", "active"), bool),
    "sort_order": int,
    **dict.fromkeys(("input_usd_per_mtok", "output_usd_per_mtok", "search_usd_per_thousand"), float),
}
MODEL_PRICES = ("input_usd_per_mtok", "output_usd_per_mtok", "search_usd_per_thousand")
MOST_PRICE = 1_000  # US dollars for one million tokens, or for a thousand searches: more is a typing mistake
RUN_FIELDS: dict[str, type] = {"user_rating": int, "user_note": str}
# A screening rule (specs/125-run-rules/spec.md, FR-007): a built-in rule takes active alone.
# A property of a company (specs/126-properties/spec.md, FR-013). Its domain and kind come from its website (properties.match).
PROPERTY_FIELDS: dict[str, type] = {**dict.fromkeys(("website", "stage", "disqualified_reason"), str), "is_primary": bool}
SCREEN_FIELDS: dict[str, type] = {**dict.fromkeys(("purpose", "subject", "match_type", "value", "effect", "note"), str), "active": bool}

# Fact sources that only Carmen's own importer and uptime checker write. Undo of an import does not
# count such a fact as work on the company, so a service that names one is stored as API.
RESERVED_SOURCES = ("CSV", "UPTIME_CHECK")

# Timeline kinds that only the API writes. An entry of one of these kinds is permanent.
AUTOMATIC_KINDS = ("STAGE_CHANGE", "SCORE_CHANGE", "SYSTEM")

# Columns that hold a code, and the System Reference Table (SRT) domain of each.
# A company's stage in a create or an edit is its primary property's (specs/126-properties/spec.md).
COMPANY_CODES = {"stage": "PROPERTY_STAGE", "source": "LEAD_SOURCE", "meeting_mode": "MEETING_MODE", "geographic_scale": "GEOGRAPHIC_SCALE"}
CONTACT_CODES = {"role": "CONTACT_ROLE"}
ACTIVITY_CODES = {"kind": "ACTIVITY_KIND"}
TASK_CODES = {"status": "TASK_STATUS"}
SERVICE_CODES = {"category": "SERVICE_CATEGORY"}
DEAL_CODES = {"stage": "DEAL_STAGE", "engagement_model": "ENGAGEMENT_MODEL"}
AGREEMENT_CODES = {
    "type": "AGREEMENT_TYPE",
    "status": "AGREEMENT_STATUS",
    "engagement_model": "ENGAGEMENT_MODEL",
    "amount_period": "AMOUNT_PERIOD",
    "renewal_policy": "RENEWAL_POLICY",
    "end_basis": "END_BASIS",
}
MODEL_CODES = {"provider": "AI_PROVIDER"}
CRITERION_CODES = {"section": "RUBRIC_SECTION", "answer_type": "ANSWER_TYPE"}
PROPERTY_CODES = {"stage": "PROPERTY_STAGE"}
SCREEN_CODES = {"purpose": "SCREEN_PURPOSE", "subject": "SCREEN_SUBJECT", "match_type": "SCREEN_MATCH", "effect": "SCREEN_EFFECT"}
# Every column that holds a code. A change log sentence shows such a value without quotation marks.
CODE_COLUMNS = frozenset({"currency"}).union(
    COMPANY_CODES, CONTACT_CODES, ACTIVITY_CODES, TASK_CODES, SERVICE_CODES, DEAL_CODES, AGREEMENT_CODES, MODEL_CODES, CRITERION_CODES, SCREEN_CODES, PROPERTY_CODES
)


class BadBody(Exception):
    """A known key has a value of the wrong type, or a date that is not understood. The message is for the log only."""


# Formats tried, after ISO 8601, when a date arrives in another form. A date that starts with the
# month and day (12/01/2026, 12-01-2026) is read month first. Each may be followed by a time.
DATE_FORMATS = ("%m/%d/%Y", "%m/%d/%y", "%m-%d-%Y", "%Y/%m/%d", "%Y-%m-%d", "%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y")
TIME_FORMATS = ("", " %H:%M", " %H:%M:%S", " %I:%M %p", " %I:%M%p", " %I%p", " %I %p")


def fixed_moment(text: str) -> datetime | None:
    """The date or date and time that the text states outright, or None when it is anything else."""
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        pass
    for date_format in DATE_FORMATS:
        for time_format in TIME_FORMATS:
            try:
                return datetime.strptime(text, date_format + time_format)
            except ValueError:
                pass
    return None


YEARS = (1000, 2999)


def in_years[Moment: date](moment: Moment) -> Moment:
    """The date, read or computed, when it is one Carmen reads: what it stores it must read again, and
    date arithmetic ends at the year 9999. Raises BadBody for any other."""
    if not YEARS[0] <= moment.year <= YEARS[1]:
        raise BadBody("a date is too far away")
    return moment


def parse_moment(text: str) -> datetime:
    """The date or date and time the text states. Raises BadBody when it is not one of the forms in
    DATE_FORMATS and TIME_FORMATS, or ISO 8601.

    Only a date stated outright is read (specs/068-explicit-dates/spec.md). A relative date such as
    "tomorrow" or "next friday" is refused: the screen turns it into a date, where the person sees
    the result and their own time zone is known.
    """
    moment = fixed_moment(text)
    if moment:
        return in_years(moment)
    raise BadBody("a date is not understood")  # the text itself is not logged: it is the caller's data


def iso_date(text: str) -> str:
    """The date as YYYY-MM-DD. Raises BadBody when the text is not understood."""
    return parse_moment(text).date().isoformat()


def iso_timestamp(text: str) -> str:
    """The moment as YYYY-MM-DDTHH:MM:SSZ in UTC. A time with no zone is taken as UTC. Raises BadBody
    when the text is not understood."""
    moment = parse_moment(text)
    try:
        if moment.tzinfo:
            moment = moment.astimezone(UTC)
    except OverflowError as e:  # the last hours of the year 9999 in a zone behind UTC
        raise BadBody("a date is too far away") from e
    return in_years(moment).strftime("%Y-%m-%dT%H:%M:%SZ")  # a zone can move it into another year


def local_date(zone: str | None, now: datetime | None = None) -> tuple[str, str]:
    """Today's date in the time zone, and the zone that was used.

    zone is a name such as America/New_York. A missing or unknown zone falls back to UTC, and the
    second value says so. now is the current moment unless a test gives one.
    """
    moment = now or datetime.now(UTC)
    try:
        if zone:
            return moment.astimezone(ZoneInfo(zone)).date().isoformat(), zone
    except Exception:  # an unknown name; the zone data itself comes from the tzdata package
        pass
    return moment.astimezone(UTC).date().isoformat(), "UTC"


def iso(column: str, text: str) -> str:
    """The text in the stored form of the column. In the data model every date column is named
    *_date and every moment column *_at, so the name decides, for every table."""
    if column.endswith("_date"):
        return iso_date(text)
    if column.endswith("_at"):
        return iso_timestamp(text)
    return text


# A number from a caller is bounded: the database holds 64 bits, and a count of months or days goes into
# date arithmetic, which ends at the year 9999. A new column of that kind is added to RANGES.
# Text is bounded too: the database refuses a value of 2,000,000 bytes, and a timeline entry holds the
# old and the new value in one (specs/078-audit6-patterns/spec.md).
MOST_TEXT = 100_000
MOST_NUMBER = 10**15
MOST_NOTICE_DAYS = 3650
RANGES: dict[str, tuple[int, int]] = {"term_months": (1, 1200), "renewal_notice_days": (0, MOST_NOTICE_DAYS)}


def encoded(value: object, what: str) -> int:
    """The length in bytes of a text, or of everything in a JSON value. Raises BadBody for text that cannot be
    encoded (half of a surrogate pair, which JSON can spell): it could be stored but never answered."""
    try:
        return len((value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)).encode())
    except (UnicodeError, ValueError, RecursionError) as e:
        raise BadBody(f"{what} holds a character that is no text") from e


def clean(body: Values, fields: dict[str, type]) -> Values:
    """The writable keys of a request body. Unknown keys are dropped, a blank string becomes None, and
    a date is put in ISO 8601 form. Raises BadBody for a wrong type or a date that is not understood."""
    values: Values = {}
    for key, kind in fields.items():
        if key not in body:
            continue
        value = body[key]
        if isinstance(value, str) and kind is str:
            value = value.strip() or None
            if value:
                if encoded(value, key) > MOST_TEXT:
                    raise BadBody(f"{key} is longer than {MOST_TEXT} bytes")
                value = iso(key, value)
        elif kind is float and type(value) is int and abs(value) < 10**15:  # 2 is a number of dollars too
            value = float(value)
        elif kind is bool and value in (True, False):  # also accepts 0 and 1
            value = int(value)
        elif value is not None and (type(value) is not kind or kind is bool):
            raise BadBody(f"{key} must be {kind.__name__}")
        if kind in (int, float) and value is not None:
            least, most = RANGES.get(key, (-MOST_NUMBER, MOST_NUMBER))
            if not least <= cast(float, value) <= most:  # also refuses a number that is none (NaN)
                raise BadBody(f"{key} must be from {least} to {most}")
        values[key] = value
    return values


def price_problem(values: Values) -> str | None:
    """Why a model's list price is refused, or None."""
    for key in MODEL_PRICES:
        price = values.get(key)
        if price is not None and not 0 <= price <= MOST_PRICE:
            return f"{key} must be from 0 to {MOST_PRICE}"
    return None


def slug(name: str) -> str:
    """A service id from its name: lowercase words joined by hyphens, as in the page names on andexor.net."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def new_service_id(given: object, name: str) -> str:
    """The id of a new service: the given one, or one made from the name. Raises BadBody for a given
    id that is not in the form slug makes: the id is part of an address, and ids are listed with commas."""
    made = str(given) if given else slug(name)
    if not made:
        raise BadBody("the name gives no id")
    if made != slug(made):
        raise BadBody("the id must be lowercase letters and digits joined by hyphens, such as seo-audit")
    return made


def id_list(body: Values, key: str) -> list[str] | None:
    """The list of ids under the key, without repeats and in order, or None when the key is absent.
    Raises BadBody when it is not a list of text."""
    if key not in body:
        return None
    given = body[key]
    if not isinstance(given, list) or not all(isinstance(item, str) and item for item in cast(list[Any], given)):
        raise BadBody(f"{key} must be a list of ids")
    return sorted(set(cast(list[str], given)))


def file_name_of(given: str | None) -> str:
    """A stored file name: the last part of a path, with no control characters, at most 255 long."""
    name = re.split(r"[/\\]", given or "")[-1]
    name = "".join(character for character in name if character.isprintable()).strip()
    return name[:255] or "document"


def download_header(file_name: str) -> str:
    """The Content-Disposition value that makes a browser save the file under its name.

    It carries a plain ASCII name for old clients and the exact name, percent-encoded, for the rest.
    """
    plain = "".join(c if c.isascii() and c.isprintable() and c not in '"\\' else "_" for c in file_name)
    return f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(file_name, safe='')}"


# The facts that Carmen's own uptime checker owns. No person, file, service, or model writes them.
CHECKER_FACTS = frozenset({"uptime_percent"})


def owned_fact(key: str) -> None:
    """Raises BadBody for a fact that the uptime checker alone writes."""
    if key in CHECKER_FACTS:
        raise BadBody(f"the fact {key} is measured by Carmen and cannot be written")


def fact_key(text: str) -> str:
    """A fact key in lowercase snake case: "Has Website" and "has-website" both become has_website."""
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def fact_value(value: str, value_type: str | None) -> str:
    """The value as a matcher can use it: YES or NO in capitals for a yes-or-no key, and a date in
    ISO 8601 form for a date key. value_type is the well-known key's type, or None for any other key.
    Raises BadBody for a date that is not understood. Nothing else is checked: the key list is a hint.
    """
    if value_type == "YES_NO" and value.upper() in ("YES", "NO"):
        return value.upper()
    if value_type == "DATE":
        return iso_date(value)
    return value


# What a field that names another record points to: its table and the SQL for the name a person knows it by.
LINKS: dict[str, tuple[str, str]] = {
    "owner_id": ("app_user", "COALESCE(display_name, 'a user with no name')"),
    "contact_id": ("contact", "COALESCE(name, email)"),
    "primary_contact_id": ("contact", "COALESCE(name, email)"),
    "company_id": ("company", "COALESCE(name, (SELECT p.domain FROM property p WHERE p.company_id = company.id AND p.is_primary = 1))"),
    "property_id": ("property", "COALESCE(domain, website)"),
    "deal_id": ("deal", "name"),
    "agreement_id": ("agreement", "COALESCE(title, type)"),
    "parent_agreement_id": ("agreement", "COALESCE(title, type)"),
    "service_id": ("service", "name"),
    "service_ids": ("service", "name"),
    "offering_ids": ("service_offering", "name"),
    "ai_run_id": ("ai_run", "'the report of ' || substr(created_at, 1, 10)"),  # the report a question is about
}
SWITCHES = frozenset({"pipeline_test", "is_primary", "offered", "active", "can_research", "can_score", "web_search", "scored", "company_wide"})


def field_label(column: str) -> str:
    """A column's name in words: monthly_value_cents is "monthly value", owner_id is "owner"."""
    if column in ("service_ids", "offering_ids"):
        return column.removesuffix("_ids") + "s"
    for ending in ("_id", "_cents", "_json"):
        column = column.removesuffix(ending)
    return column.replace("_", " ")


def shown(column: str, value: Any, names: dict[str, str], currency: str | None = None) -> str:
    """A stored value as a person reads it: a name for a link, an amount for cents, yes or no for a switch.

    column is the column the value is stored in. It is empty for a value that is not a column's (an
    answer, a decision on a proposed fact): then no column rule applies, and a word in capitals is a code.
    """
    if value is None or value == [] or value == "":
        return "nothing"
    if isinstance(value, list):
        return ", ".join(shown(column, one, names) for one in cast(list[Any], value))
    if column in LINKS:
        return names.get(str(value), "a record with no name")
    if column in SWITCHES:
        return "yes" if value else "no"
    if column.endswith("_cents") and isinstance(value, int):
        return f"{value / 100:,.2f} {currency}" if currency else f"{value / 100:,.2f}"
    text = str(value)
    code = column in CODE_COLUMNS or (not column and re.fullmatch(r"[A-Z][A-Z0-9_]*", text))
    if not isinstance(value, str) or column.endswith(("_date", "_at")) or code:
        return text  # a number, a date, or a code
    return f'"{text}"'


def describe_change(
    what: str,
    before: Values,
    after: Values | None,
    names: dict[str, str] | None = None,
    subject: Callable[[str], str] | None = None,
) -> str:
    """Plain sentences for the timeline that keep what an edit or a delete is about to replace.

    what names the record with its article ("the deal Acme renewal"). before holds the stored values.
    after holds the new values of an edit, or None for a delete. names gives the name of each linked
    record by its id. subject, when given, makes the start of an edit's sentence from the key, for
    values that are not columns (the answer to a question).
    """
    names = names or {}
    currency = (after or {}).get("currency") or before.get("currency")
    if after is None:
        kept = ", ".join(
            f"{field_label(column)} {shown(column, value, names, currency)}" for column, value in before.items() if value not in (None, [])
        )
        return f"{what[:1].upper()}{what[1:]} has been deleted. It held: {kept}."
    sentences: list[str] = []
    for column, value in after.items():
        start = subject(column) if subject else f"The {field_label(column)} of {what}"
        rule = "" if subject else column  # a key that is no column gets no column rule, whatever its name
        old, new = shown(rule, before.get(column), names, currency), shown(rule, value, names, currency)
        if old == "nothing":
            sentences.append(f"{start} has been set to {new}.")
        elif new == "nothing":
            sentences.append(f"{start} has been removed. It was {old}.")
        else:
            sentences.append(f"{start} has changed from {old} to {new}.")
    return " ".join(sentences)


def has_scheme(text: str) -> bool:
    """True when an address starts with a scheme. A "://" later on belongs to its path or query."""
    return re.match(r"[a-z][a-z0-9+.-]*://", text, re.IGNORECASE) is not None


def derive_domain(website: str | None, shared: Iterable[Rule] = ()) -> str | None:
    """The website's host: lowercase, with no scheme, no "www.", no port, and no path. None for a
    platform page, which would match another business: a host that the PLATFORM_PAGE_HOST screening rules
    block (specs/125-run-rules/spec.md, FR-006; shared holds the rules, core.platform_page_rules)."""
    if not website:
        return None
    text = website.strip()
    try:
        # The same reading as pages.site_url: a scheme only at the start, before "://", so "acme.com/a//b" is the
        # host acme.com, and "https:/acme.com", which is no address, gives no host with a dot.
        host = urlsplit(text if has_scheme(text) else "//" + text.lstrip("/")).hostname
    except ValueError:
        return None
    # A name may be written with a dot at its end (acme.com.). It is the same site.
    host = (host or "").lower().rstrip(".")  # the parser keeps the case of what follows a "%"
    if any(character.isspace() or character in '%<>"' for character in host):
        return None  # not a host name
    while host.startswith("www."):  # all of them: what is derived from a domain is that domain
        host = host.removeprefix("www.")
    if "." not in host or "" in host.split("."):
        return None  # a single word, or a name with an empty part, is not the name of a site
    if screening.blocked("PLATFORM_PAGE_HOST", {"DOMAIN": host}, shared):
        return None
    return host or None


def fill(template: str, values: dict[str, str]) -> str:
    """The template with each {{name}} replaced by its value. One pass over the template: a value is
    never read again, so braces in text from outside stay as they are. KeyError for a name with no value."""
    return re.sub(r"\{\{(\w+)\}\}", lambda found: values[found[1]], template)


# Every column renewal_problem reads. An edit of one of them holds all of them in its write
# (specs/071-audit-quality-fixes/spec.md); a unit test compares this list with what is read.
RENEWAL_COLUMNS = ("status", "renewal_policy", "end_basis", "end_basis_reason", "end_date", "term_months")


def renewal_problem(agreement: Values) -> str | None:
    """Why the agreement may not be active as it stands, or None. See specs/024-renewal-policy/spec.md.

    The policy and the basis have no default: a person chooses them before the agreement becomes
    active. Any other status may lack them, so a draft can be written first.
    """
    if agreement.get("status") != "ACTIVE":
        return None
    policy = agreement.get("renewal_policy")
    if not policy:
        return "an active agreement needs a renewal policy"
    if not agreement.get("end_basis"):
        return "an active agreement needs an end basis"
    if agreement["end_basis"] == "INTERNAL_DECISION" and not str(agreement.get("end_basis_reason") or "").strip():
        return "an end that rests on an internal decision needs a reason"
    if policy == "AUTO_RENEW" and agreement.get("end_date"):
        return "an agreement that renews automatically has no end date"
    if policy == "APPROVAL" and not (agreement.get("end_date") and agreement.get("term_months")):
        return "an agreement that renews on approval needs an end date and a term in months"
    return None


def add_months(day: str, months: int, keep: int | None = None) -> str:
    """The date that many months later. A day the later month does not have becomes its last day.

    keep is the day of the month to land on when it is not the start's own: a renewal after a short
    month goes back to the agreement's day, so January 31 gives February 28 and then March 31.
    """
    start = date.fromisoformat(day)
    year, month = divmod(start.year * 12 + start.month - 1 + months, 12)
    return in_years(start.replace(year=year, month=month + 1, day=min(keep or start.day, calendar.monthrange(year, month + 1)[1]))).isoformat()


# ---- Settings ------------------------------------------------------------------------------------
# What the value of a setting may be, by key. See specs/016-settings/spec.md. A setting with no rule
# here holds any text; a new setting comes with a migration, and its rule is added with it.

DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")


def whole_setting(value: object, fallback: int, least: int = 0) -> int:
    """A setting that is a whole number: the stored value, or the fallback when it is missing, is not
    plain digits (nine at most, as setting_problem allows), or is under least."""
    text = str(value) if value is not None else ""
    return int(text) if _whole(text, least) else fallback


def _dollars(text: str) -> bool:
    return re.fullmatch(r"[0-9]{1,4}(\.[0-9]{1,2})?", text) is not None and float(text) <= 1000


def dollar_setting(value: object, fallback: float) -> float:
    """A setting that is an amount of US dollars: the stored value, or the fallback when it is missing or is none."""
    text = str(value) if value is not None else ""
    return float(text) if _dollars(text) else fallback


def _whole(text: str, low: int, high: int | None = None) -> bool:
    # ASCII only: isdigit alone is true for a superscript two, which int cannot read, and for digits
    # of other scripts, which would be stored as typed. A screen in another language sends 0 to 9.
    # At most nine digits: a longer number is a typing mistake, and Python refuses to read thousands of digits.
    return text.isascii() and text.isdigit() and len(text) <= 9 and low <= int(text) and (high is None or int(text) <= high)


def _zone(text: str) -> bool:
    try:
        ZoneInfo(text)
    except Exception:  # an unknown or malformed name
        return False
    return True


def _days(text: str) -> bool:
    names = [name.strip().upper() for name in text.split(",")]
    return all(name in DAYS for name in names) and len(set(names)) == len(names)


def _email(text: str) -> bool:
    # No regular expression: a pattern with two repeats around the dot backtracks on a long value.
    local, _, domain = text.partition("@")
    host, _, tail = domain.rpartition(".")
    return bool(local and host and tail) and not any(c in "@,;<>" or c.isspace() for c in local + domain)


def primary_change(company: str | None, old: str | None, new: str | None) -> str:
    """The timeline sentence for a change of a company's primary contact, written for a person to read."""
    company = company or "this company"
    if old and new:
        return f"The primary contact for {company} has changed from {old} to {new}."
    if new:
        return f"The primary contact for {company} is now {new}."
    return f"{old} is no longer the primary contact for {company}."


def mailbox(text: str) -> tuple[str, str]:
    """The name and the address in "Name <address>". A bare address has no name."""
    text = text.strip()
    if text.endswith(">") and "<" in text:
        name, _, address = text[:-1].rpartition("<")
        return name.strip().strip('"').strip(), address.strip()
    return "", text


def _mailbox(text: str) -> bool:
    name, address = mailbox(text)
    return _email(address) and not any(c in '<>"' or not c.isprintable() for c in name)


# The codes of a screening rule (specs/125-run-rules/spec.md, FR-002). The SRT holds the same; these name what code can do.
SCREEN_PURPOSES = ("RESEARCH", "SITE_CHECK", "EMAIL_CHECK", "PLATFORM_PAGE_HOST", "PLATFORM_SITE_HOST")
SCREEN_SUBJECTS = ("DOMAIN", "PROPERTY_STAGE", "EMAIL", "EMAIL_DOMAIN")
SCREEN_MATCHES = ("EXACT", "UNDER", "IP_ADDRESS")
SCREEN_EFFECTS = ("BLOCK", "ALLOW")
NAME_SUBJECTS = ("DOMAIN", "EMAIL_DOMAIN")
MOST_NAME = 253  # the longest domain name (RFC 1035)


def screen_rule_problem(rule: Values) -> str | None:
    """Why a screening rule may not be stored, or None (FR-008): a known purpose, subject, match, and effect; a value
    that is empty for IP_ADDRESS and given for the others; a domain value that is a name of letters, digits, hyphens, and
    dots, lowercase, of at most 253 characters; a stage value that is a stage code; an email value with one @."""
    for field, known in (("purpose", SCREEN_PURPOSES), ("subject", SCREEN_SUBJECTS), ("match_type", SCREEN_MATCHES), ("effect", SCREEN_EFFECTS)):
        if rule.get(field) not in known:
            return f"{field} is one of {', '.join(known)}"
    value = rule.get("value")
    if not isinstance(value, str):
        return "value is text"
    if rule["match_type"] == "IP_ADDRESS":
        return None if value == "" and rule["subject"] in NAME_SUBJECTS else "an IP_ADDRESS rule has an empty value and the subject DOMAIN or EMAIL_DOMAIN"
    if not value:
        return "value is required"
    if rule["subject"] in NAME_SUBJECTS:
        good = len(value) <= MOST_NAME and re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)*", value) is not None
        return None if good else f"value is a lowercase name of letters, digits, hyphens, and dots, of at most {MOST_NAME} characters"
    if rule["subject"] == "PROPERTY_STAGE":
        return None if rule["match_type"] == "EXACT" and re.fullmatch(r"[A-Z_]+", value) else "a PROPERTY_STAGE rule is EXACT and its value a stage code"
    good = len(value) <= MOST_NAME and value.count("@") == 1 and value == value.lower() and not any(c.isspace() for c in value)
    return None if good and rule["match_type"] == "EXACT" else "an EMAIL rule is EXACT and its value one lowercase address"


def setting_problem(key: str, value: object) -> str | None:
    """Why the setting may not hold the value, or None. The value is text, or a whole number."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return f"{key} must be text or a whole number"
    text = str(value).strip()
    if not text:
        return f"{key} must not be empty"
    if key.startswith("score."):
        ok, wanted = _whole(text, 0, 100), "a whole number from 0 to 100"
    elif key == "digest.hour_local":
        ok, wanted = _whole(text, 0, 23), "an hour from 0 to 23"
    elif key == "digest.time_zone":
        ok, wanted = _zone(text), "a time zone name such as America/New_York"
    elif key == "digest.days":
        ok, wanted = _days(text), "day names such as MON,TUE,WED,THU,FRI"
    elif key == "digest.recipient":
        ok, wanted = _mailbox(text), "one email address, with or without a name: First Last <address>"
    elif key == "rescore.failures":
        ok, wanted = _whole(text, 0), "a whole number of failures"
    elif key == "rescore.max_attempts":
        ok, wanted = _whole(text, 1), "a whole number of at least 1"
    elif key in ("rescore.auto", "auto_run.switch"):
        ok, wanted = text in ("ON", "OFF"), "ON or OFF"
    elif key == "auto_run.daily_cap":
        ok, wanted = _whole(text, 0, 1000), "a whole number from 0 to 1000"  # each one is a paid research run and a paid scoring run
    elif key == "ai.daily_budget_usd":
        ok, wanted = _dollars(text), "US dollars from 0 to 1000, such as 10 or 2.50"
    elif key == "auto_run.per_run":
        ok, wanted = _whole(text, 1, 25), "a whole number from 1 to 25"  # each start is three statements of one batch
    elif key == "proposal.reuse_minutes":
        ok, wanted = _whole(text, 0), "a whole number of minutes"
    elif key == "renewal.default_notice_days":
        ok, wanted = _whole(text, 0, MOST_NOTICE_DAYS), f"a whole number of days, at most {MOST_NOTICE_DAYS}"
    elif key == "logo.sites_per_run":
        ok, wanted = _whole(text, 1, 50), "a whole number from 1 to 50"  # each site is up to four requests of one run of the scheduler
    elif key == "logo.max_bytes":
        ok, wanted = _whole(text, 1, 5_000_000), "a whole number of bytes from 1 to 5000000"
    elif key == "uptime.sites_per_run":
        ok, wanted = _whole(text, 1, 100), "a whole number from 1 to 100"  # each site is a request of one run of the scheduler
    elif key == "ai.research.max_searches":
        ok, wanted = _whole(text, 1, 20), "a whole number from 1 to 20"  # each search is billed
    elif key == "ai.run.timeout_seconds":
        ok, wanted = _whole(text, 30, 600), "a whole number of seconds from 30 to 600"  # a queue delivery ends after 900
    elif key in ("ai.run.stuck_minutes", "import.stuck_minutes"):
        ok, wanted = _whole(text, 20), "a whole number of minutes, at least 20"  # a run that is stopped while it works is lost
    elif key in ("document.max_size_bytes", "import.max_rows", "ai.research.max_pages") or key.startswith("uptime."):
        ok, wanted = _whole(text, 1), "a whole number of at least 1"
    else:
        return None
    return None if ok else f"{key} must be {wanted}"


# ---- What a website is (specs/126-properties/spec.md, FR-006) ----------------------------------------
# Here, not in properties, so that pages can tell the sites a page links to (specs/129-related-links/spec.md).

OWN_DOMAIN, OWN_SUBDOMAIN, PLATFORM_SITE, PLATFORM_PAGE, NO_WEBSITE = "OWN_DOMAIN", "OWN_SUBDOMAIN", "PLATFORM_SITE", "PLATFORM_PAGE", "NO_WEBSITE"


@dataclass(frozen=True)
class Site:
    """What a website is, before any property is read: its kind, its domain (its host; none for a page of a shared
    site), and the registrable domain under which a property of the same company becomes an OWN_SUBDOMAIN (none for a
    PLATFORM_SITE and a PLATFORM_PAGE, which are matched by themselves alone)."""

    website: str | None
    kind: str
    domain: str | None
    registrable: str | None


def site_of(website: str | None, rules: Iterable[screening.Rule], suffixes: Mapping[str, int]) -> Site:
    """The kind and the domain of a website, by the steps of FR-006. rules holds the PLATFORM_PAGE_HOST and PLATFORM_SITE_HOST
    screening rules, suffixes the rows of the Public Suffix List for the host (screens.suffixes). Pure."""
    rules = list(rules)
    domain = derive_domain(website, [rule for rule in rules if rule["purpose"] == "PLATFORM_PAGE_HOST"])
    if domain is None:
        return Site(website, PLATFORM_PAGE, None, None)
    found, private = screening.registrable(domain, suffixes)
    if (private and found == domain) or screening.blocked("PLATFORM_SITE_HOST", {"DOMAIN": domain}, rules):
        return Site(website, PLATFORM_SITE, domain, None)
    registrable = found or domain
    return Site(website, OWN_DOMAIN if domain == registrable else OWN_SUBDOMAIN, domain, registrable)


def under(domain: str | None, registrable: str) -> bool:
    """Whether a domain is the registrable domain or a name below it."""
    return domain is not None and (domain == registrable or domain.endswith("." + registrable))
