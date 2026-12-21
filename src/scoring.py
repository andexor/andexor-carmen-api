# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""The scoring engine. Pure: no input or output, so it is tested without a Worker.

All arithmetic on scores is here, never in a model. See specs/004-services-rubric-and-scoring/spec.md.
"""

import json
from typing import Any, cast

Row = dict[str, Any]

# Used when a threshold is missing from the setting table.
DEFAULT_THRESHOLDS: dict[str, float] = {
    "score.reach_out.min_fit": 60,
    "score.reach_out.min_need": 60,
    "score.skip.max_fit": 30,
    "score.skip.max_need": 30,
    "score.min_confidence": 40,
}


def _number(value: object) -> float | None:
    """The value as a number, or None. True and False are not numbers."""
    if isinstance(value, bool):
        return None
    try:
        number = float(cast(Any, value))
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _config(criterion: Row) -> Row:
    """The criterion's configuration. Missing or damaged configuration is empty."""
    try:
        config = json.loads(criterion.get("config_json") or "{}")
    except (ValueError, RecursionError):  # RecursionError: nested thousands deep
        return {}
    return cast(Row, config) if isinstance(config, dict) else {}


def _rows(config: Row, key: str) -> list[Row]:
    """The bands or choices of a configuration. Anything that is not a list of objects is left out."""
    rows = config.get(key)
    return [cast(Row, row) for row in cast(list[Any], rows) if isinstance(row, dict)] if isinstance(rows, list) else []


def valid_config(answer_type: str, text: str | None) -> bool:
    """True when the configuration text suits the answer type. No configuration always does."""
    if not text:
        return True
    try:
        config = json.loads(text)
    except (ValueError, RecursionError):
        return False
    if not isinstance(config, dict):
        return False
    # A measured yes-or-no criterion: see measured().
    if "yes_at" in config and (answer_type != "YES_NO" or _number(cast(Row, config)["yes_at"]) is None):
        return False
    if "measured" in config and (answer_type != "YES_NO" or not isinstance(cast(Row, config)["measured"], bool)):
        return False
    rows = cast(Row, config).get({"NUMBER": "bands", "CHOICE": "choices"}.get(answer_type, ""), [])
    if not isinstance(rows, list):
        return False
    for row in cast(list[Any], rows):
        if not isinstance(row, dict):
            return False
        item = cast(Row, row)
        points = _number(item.get("points"))
        if points is None or not 0 <= points <= 1:
            return False
        if answer_type == "CHOICE" and not (isinstance(item.get("code"), str) and item["code"]):
            return False
        if answer_type == "NUMBER" and (
            _number(item.get("min")) is None or (item.get("max") is not None and _number(item["max"]) is None)
        ):
            return False
    return True


def points(criterion: Row, value: object) -> float | None:
    """The points, 0 to 1, that the answer earns. None when the value is not an answer of the criterion's type."""
    config = _config(criterion)
    answer_type = criterion.get("answer_type")
    earned: float | None = None
    if answer_type == "YES_NO":
        text = str(value).strip().upper()
        if text in ("YES", "NO"):
            earned = 1.0 if text == "YES" else 0.0
    elif answer_type == "RATING":
        rating = _number(value)
        if rating is not None and 0 <= rating <= 5:
            earned = rating / 5
    elif answer_type == "NUMBER":
        number = _number(value)
        if number is not None:
            earned = 0.0  # a number outside every band earns nothing
            for band in _rows(config, "bands"):
                low, high = _number(band.get("min")), band.get("max")
                if low is not None and low <= number and (high is None or number <= (_number(high) or 0)):
                    earned = _number(band.get("points")) or 0.0
                    break
    elif answer_type == "CHOICE":
        for choice in _rows(config, "choices"):
            if choice.get("code") == str(value).strip():
                earned = _number(choice.get("points")) or 0.0
    if earned is None:
        return None
    if config.get("invert") and answer_type in ("YES_NO", "RATING"):
        earned = 1 - earned
    return min(1.0, max(0.0, earned))


def measured(criterion: Row) -> bool:
    """True when the criterion is measured, not judged: a yes-or-no question that names the fact
    that holds the measurement, and whose configuration has "yes_at" or "measured": true. No model
    is asked such a question. With "yes_at" the number decides. With only "measured": true there is
    no rule yet, so the criterion stays unknown until a person answers it: this is for a question,
    such as whether a site is reliably up, that reading a website cannot answer.
    See specs/021-measured-criteria/spec.md."""
    config = _config(criterion)
    return (
        criterion.get("answer_type") == "YES_NO"
        and bool(criterion.get("enrichment_key"))
        and (_number(config.get("yes_at")) is not None or config.get("measured") is True)
    )


def from_fact(criterion: Row, facts: dict[str, Any]) -> Row | None:
    """The answer to a measured criterion, from the fact it names: YES when the number is at or above
    "yes_at", NO when it is below. None when there is no such fact or it is not a number, and then
    the criterion is unknown."""
    if not measured(criterion):
        return None
    key = str(criterion["enrichment_key"])
    number, limit = _number(facts.get(key)), _number(_config(criterion).get("yes_at"))
    if number is None or limit is None:
        return None
    return {
        "criterion_id": criterion["id"],
        "value": "YES" if number >= limit else "NO",
        "probability": None,
        "rationale": f"Measured, not judged: the fact {key} is {number:g}, and {limit:g} or more is YES.",
    }


# The types of fact that can answer a question of each answer type. A link to any other type names a
# fact that is related to the question and does not answer it.
ANSWERING_FACTS: dict[str, tuple[str, ...]] = {"YES_NO": ("YES_NO", "CODE"), "RATING": ("RATING",), "NUMBER": ("NUMBER",), "CHOICE": ("CODE",)}


def fact_answer(criterion: Row, facts: dict[str, Any], key_types: dict[str, str]) -> Row | None:
    """The answer that the fact a judged question is tied to states outright, so that no model is asked
    it. None when there is no such fact, its type cannot answer the question, or its value is not an
    answer of the question's type. A measured criterion has its own rule: from_fact."""
    key, answer_type = str(criterion.get("enrichment_key") or ""), str(criterion.get("answer_type"))
    if measured(criterion) or key not in facts or key_types.get(key) not in ANSWERING_FACTS.get(answer_type, ()):
        return None
    value = str(facts[key]).strip()
    if answer_type in ("YES_NO", "CHOICE"):
        value = value.upper() if answer_type == "YES_NO" else next(
            (str(row.get("code")) for row in _rows(_config(criterion), "choices") if str(row.get("code")).upper() == value.upper()), value
        )
        value = {"PASS": "YES", "FAIL": "NO"}.get(value, value) if answer_type == "YES_NO" else value
    if points(criterion, value) is None:
        return None
    return {
        "criterion_id": criterion["id"],
        "value": value,
        "probability": None,
        "rationale": f"Taken from a fact, not judged: the fact {key} is {value}.",
    }


def _percent(part: float, whole: float) -> int:
    # Halves round up. Rounded first, because 3 x 0.3 is 0.8999999999999999 and 22.5 would become 22.
    return int(round(100 * part / whole, 6) + 0.5)


def _tally(criteria: list[Row], answers: dict[str, Any]) -> tuple[float, float, float]:
    """(weight x points earned, weight answered, weight of all) over the criteria."""
    earned = answered = total = 0.0
    for criterion in criteria:
        weight = float(criterion["weight"])
        total += weight
        if criterion["id"] in answers:
            got = points(criterion, answers[criterion["id"]])
            if got is not None:  # a value that no longer suits the criterion counts as unknown
                earned += weight * got
                answered += weight
    return earned, answered, total


def linked(criterion: Row) -> list[str]:
    """The ids of the services a question is about (rubric_criterion_service). None: a general question."""
    return cast(list[str], criterion.get("service_ids") or [])


def in_use(criteria: list[Row], services: list[Row]) -> list[Row]:
    """The questions that are in use: the active ones that are general (a FIT question with no
    service), or about at least one service that is active. A retired service is not scored, so a
    question that is only about retired services is not asked, and is in no score, no confidence, and
    no reason: one rule, used by a scoring run and by score. A question that is kept out of the score
    is still asked: its answer is wanted. A NEED question with no service is not in use."""
    live = {service["id"] for service in services if service.get("active", 1)}
    return [
        criterion
        for criterion in criteria
        if criterion.get("active", 1) and (live.intersection(linked(criterion)) or (not linked(criterion) and criterion["section"] == "FIT"))
    ]


def about(criterion: Row, service_id: str) -> bool:
    """Whether a question counts for a service: it names the service, or it is a general FIT question."""
    return service_id in linked(criterion) or (not linked(criterion) and criterion["section"] == "FIT")


def recommend(fit: int | None, need: int | None, confidence: int, limits: dict[str, float]) -> str | None:
    """The recommendation that follows from one service's numbers. None when it has neither Fit nor Need."""
    if fit is None and need is None:
        return None
    if (
        fit is not None
        and need is not None
        and fit >= limits["score.reach_out.min_fit"]
        and need >= limits["score.reach_out.min_need"]
        and confidence >= limits["score.min_confidence"]
    ):
        return "REACH_OUT"
    if (fit is not None and fit < limits["score.skip.max_fit"]) or (need is not None and need < limits["score.skip.max_need"]):
        return "SKIP"
    return "MAYBE"


RANK = {"REACH_OUT": 0, "MAYBE": 1, "SKIP": 2}  # the best recommendation first


def score(criteria: list[Row], answers: dict[str, Any], services: list[Row], thresholds: dict[str, float]) -> Row:
    """The scores of every service, the lead service, and the company's scores, which are the lead's
    (specs/110-service-scores/spec.md).

    criteria are rubric_criterion rows with their service_ids, answers map a criterion id to its answer
    value, services are service rows, and thresholds are the score.* settings. Retired criteria and
    services are ignored, and a question that is not scored counts nowhere. Unknown never lowers a
    score; it lowers confidence.

    services may carry their offerings (a list under "offerings"), and a question its offering_ids; the
    answer then holds the Need and the confidence of each offering that is scored, under "offerings".

    A score is always the score of one service. Its Fit is the share of points earned over its FIT
    questions: the general ones and those about the service. Its Need is the share of points not
    earned over its NEED questions: a good answer to a Need question means little need. A question
    counts fully in every service it is about. A service is scored once a scored question that names
    it has an answer: general answers alone score no service, since every service would then show the
    same Fit. Once it is scored, all of its questions are in play, so a half-examined service has a
    low confidence.

    The lead service is chosen by with_lead.
    """
    active = [criterion for criterion in in_use(criteria, services) if criterion.get("scored", 1)]
    limits = {**DEFAULT_THRESHOLDS, **thresholds}
    per_service: dict[str, Row] = {}
    per_offering: dict[str, Row] = {}
    for service in services:
        service_id = service["id"]
        if not service.get("active", 1):
            continue
        # An offering has a Need of its own, by the formula of its service over the NEED questions that are
        # about it, and no Fit: it shows the Fit of its service (specs/114-offerings/spec.md). It is scored
        # once one of those questions has an answer.
        for offering in cast(list[Row], service.get("offerings") or []):
            # Only a question that is about the service: a link of a question that lost the service waits, and counts for nothing.
            own = [c for c in active if c["section"] == "NEED" and service_id in linked(c) and offering["id"] in cast(list[str], c.get("offering_ids") or [])]
            earned, done, total = _tally(own, answers)
            if offering.get("active", 1) and done:
                per_offering[offering["id"]] = {"need_score": _percent(done - earned, done), "confidence": _percent(done, total)}
        if not _tally([c for c in active if service_id in linked(c)], answers)[1]:
            continue
        earned, fit_done, fit_all = _tally([c for c in active if c["section"] == "FIT" and about(c, service_id)], answers)
        fit = _percent(earned, fit_done) if fit_done else None
        earned, need_done, need_all = _tally([c for c in active if c["section"] == "NEED" and about(c, service_id)], answers)
        # Every question is worded so that yes, or a high value, is the good outcome, and points say how
        # good an answer is. A need is where an answer is false or low. That translation is made here,
        # once, for every Need question: Need is the share of the points that were NOT earned
        # (constitution, Principle VII; specs/022-need-direction/spec.md).
        need = _percent(need_done - earned, need_done) if need_done else None
        confidence = _percent(fit_done + need_done, fit_all + need_all)
        per_service[service_id] = {"fit_score": fit, "need_score": need, "confidence": confidence, "recommendation": recommend(fit, need, confidence, limits)}
    return with_lead(per_service, per_offering, services)


NO_SCORES: Row = {"fit_score": None, "need_score": None, "confidence": None, "recommendation": None}


def with_lead(per_service: dict[str, Row], per_offering: dict[str, Row], services: list[Row]) -> Row:
    """The scores of each service and offering, with the lead service and its numbers as the scores of the whole.

    The lead service is the best of the offered ones: by its recommendation, then the lower of its Fit
    and Need (a missing one counts as -1), then their sum, then the order of the services. A service
    that is not offered is scored and is never the lead."""
    offered: list[tuple[int, int, int, float, str]] = []
    names: dict[str, Any] = {}
    for service in services:
        own = per_service.get(service["id"])
        if own is None:
            continue
        names[service["id"]] = service.get("name")
        if service.get("offered", 1):
            low, high = sorted(-1 if number is None else number for number in (own["fit_score"], own["need_score"]))
            offered.append((RANK[own["recommendation"]], -low, -(low + high), _number(service.get("sort_order")) or 0, service["id"]))
    lead = min(offered)[4] if offered else None
    return {**(per_service[lead] if lead else NO_SCORES), "services": per_service, "offerings": per_offering, "lead_service_id": lead, "lead_service_name": names.get(lead or "")}


def counts(row: Row) -> bool:
    """Whether a property counts for its company: every one but an UNCONFIRMED one (specs/126-properties/spec.md, decision 22)."""
    return row.get("ownership") != "UNCONFIRMED"


def in_company_order(properties: list[Row]) -> list[Row]:
    """The properties that count, in the order that settles a tie: the primary property, then the oldest, then by id."""
    return sorted((row for row in properties if counts(row)), key=lambda row: (not row.get("is_primary"), row.get("created_at") or "", row["id"]))


def combine(properties: list[Row], scored: dict[str, Row], services: list[Row]) -> Row:
    """The scores of a company, from the scores of its properties (specs/126-properties/spec.md, decision 6).

    properties are the company's property rows (id, is_primary, created_at), and scored maps a property's id to
    its score. For each service, and each offering, the company takes the numbers of its property with the
    highest Need; on a tie the primary property, then the oldest. A Need that is missing counts as lower than
    any. Each combined score names the property it is from (property_id), and so do the company's own scores, which
    are its lead service's. The lead service is then chosen from those, as it is for one property (with_lead). A
    company with one property has that property's scores, each naming it. An UNCONFIRMED property is scored and counts
    for nothing here until it is confirmed (decision 22); a row with no ownership counts."""
    ordered = in_company_order(properties)
    per_service: dict[str, Row] = {}
    per_offering: dict[str, Row] = {}
    for kind, combined in (("services", per_service), ("offerings", per_offering)):
        for row in ordered:
            for key, own in cast(dict[str, Row], scored.get(row["id"], {}).get(kind, {})).items():
                held = combined.get(key)
                if held is None or (-1 if own["need_score"] is None else own["need_score"]) > (-1 if held["need_score"] is None else held["need_score"]):
                    combined[key] = {**own, "property_id": row["id"]}
    return with_lead(per_service, per_offering, services)


def company_answers(criteria: list[Row], answers: dict[str, dict[str, Any]], properties: list[Row]) -> dict[str, Row]:
    """The company's answer to each company-wide question (specs/128-online-checkout/spec.md, FR-006): among the
    properties that count, the answer that earns the most points, so a yes-or-no question is YES when any property
    says YES. On equal points the primary property, then the oldest, then by id. Each answer names its property
    (property_id). A question that no property has a usable answer to is left out. The same rule in SQL is
    core.company_answer_property, and a test holds the two equal.

    answers maps a property's id to its answers, as score takes them."""
    found: dict[str, Row] = {}
    ordered = in_company_order(properties)
    for criterion in criteria:
        if not criterion.get("company_wide"):
            continue
        best: tuple[float, str, Any] | None = None
        for row in ordered:
            if criterion["id"] not in answers.get(row["id"], {}):
                continue
            value = answers[row["id"]][criterion["id"]]
            got = points(criterion, value)
            if got is not None and (best is None or got > best[0]):
                best = (got, row["id"], value)
        if best is not None:
            found[criterion["id"]] = {"value": best[2], "property_id": best[1]}
    return found


def score_company(criteria: list[Row], answers: dict[str, dict[str, Any]], services: list[Row], thresholds: dict[str, float], properties: list[Row]) -> Row:
    """The scores of each property of a company and the company's combined scores (specs/126-properties/spec.md).

    answers maps a property's id to its answers, as score takes them; properties are the company's property rows.
    The answer is combine's, with the score of each property, from its own answers, under "properties". The combined
    scores are combined from each property scored with the company's answer to every company-wide question in place of
    its own (specs/128-online-checkout/spec.md, FR-008): a company whose shop is on another site than its brochure site
    has no Need for an online shop."""
    own = {row["id"]: score(criteria, answers.get(row["id"], {}), services, thresholds) for row in properties}
    shared = {key: answer["value"] for key, answer in company_answers(criteria, answers, properties).items()}
    in_company = own if not shared else {
        row["id"]: score(criteria, {**answers.get(row["id"], {}), **shared}, services, thresholds) for row in properties if counts(row)
    }
    return {**combine(properties, in_company, services), "properties": own}


def notable(old: Row, new: Row) -> bool:
    """True when the change belongs on the timeline: Fit or Need moved by 5 or more, appeared, or
    went away, or the recommendation or the lead service changed."""
    for key in ("fit_score", "need_score"):
        before, after = old.get(key), new.get(key)
        if (before is None) != (after is None) or (before is not None and after is not None and abs(after - before) >= 5):
            return True
    return old.get("recommendation") != new.get("recommendation") or old.get("lead_service_id") != new.get("lead_service_id")


# ---- The quick reason (specs/106-company-list-filters/spec.md) ------------------------------------


def effect(answer: Row) -> float | None:
    """What an answer does to the score of a service: for FIT its weight times the points it earned, for
    NEED its weight times the points it did not earn. None for a question with no answer, and for one
    that is kept out of the score."""
    weight, earned = _number(answer.get("weight")), _number(answer.get("points"))
    if weight is None or earned is None or not answer.get("scored", 1):
        return None
    return weight * (1 - earned if answer.get("section") == "NEED" else earned)


def answer_words(answer: Row) -> str:
    """An answer as a person reads it: Yes or No, a rating of 5, the label of a choice, or the value."""
    value, kind = str(answer.get("value", "")).strip(), answer.get("answer_type")
    if kind == "YES_NO" and value.upper() in ("YES", "NO"):
        return value.capitalize()
    if kind == "RATING":
        return f"{value} of 5"
    if kind == "CHOICE":
        for choice in _rows(_config(answer), "choices"):
            if choice.get("code") == value:
                return str(choice.get("label") or value)
    return value


def _strongest(answers: list[Row], section: str, lost: bool) -> Row | None:
    """The answer of a section with the largest effect: its weight times the points it lost, or earned.
    None when no answer has any. Ties: the higher weight, then the order of the questions, then the id."""
    found: list[tuple[float, float, float, str, Row]] = []
    for answer in answers:
        weight, earned = _number(answer.get("weight")), _number(answer.get("points"))
        if answer.get("section") != section or weight is None or earned is None:
            continue
        effect = weight * (1 - earned if lost else earned)
        if effect > 0:
            found.append((-effect, -weight, _number(answer.get("sort_order")) or 0, str(answer.get("id")), answer))
    return min(found, key=lambda one: one[:4])[4] if found else None


def _line(answer: Row) -> str:
    """One answer as a sentence: the question, on one line, with the answer as a person reads it, and the site it is
    from when it is the company's answer from another of its properties (specs/128-online-checkout/spec.md, FR-009)."""
    site = f", at {' '.join(str(answer['from_site']).split())}" if answer.get("from_site") else ""
    return f"{' '.join(str(answer.get('prompt') or '').split())} {answer_words(answer)}{site}."


def need_reason(answers: list[Row]) -> str | None:
    """Why an offering is needed, in one line: the NEED answer that lost the most. None when no answer shows a need."""
    strongest = _strongest(answers, "NEED", lost=True)
    return _line(strongest) if strongest else None


def quick_reason(recommendation: object, fit: object, need: object, limits: dict[str, float], answers: list[Row]) -> str | None:
    """Why a company is a Skip or a Reach out, in one line: the question that counts most, with its
    answer. None for any other recommendation, and when no answer explains it.

    Points say how good an answer is, in Fit and in Need alike, and Need is the share not earned. So a
    need shows in a NEED answer that lost points, and a company that already has it in one that earned them.
    Skip: the side that is further below its limit (Fit when equal); for Fit the answer that lost the
    most, for Need the one that earned the most. Reach out: the strongest need, then the Fit answer that
    supports it most."""
    chosen: list[Row | None] = []
    if recommendation == "REACH_OUT":
        chosen = [_strongest(answers, "NEED", lost=True), _strongest(answers, "FIT", lost=False)]
    elif recommendation == "SKIP":
        fit_score, need_score = _number(fit), _number(need)
        short_fit = limits["score.skip.max_fit"] - fit_score if fit_score is not None else 0
        short_need = limits["score.skip.max_need"] - need_score if need_score is not None else 0
        if short_fit > 0 and short_fit >= short_need:
            chosen = [_strongest(answers, "FIT", lost=True)]
        elif short_need > 0:
            chosen = [_strongest(answers, "NEED", lost=False)]
    return " ".join(_line(answer) for answer in chosen if answer) or None
