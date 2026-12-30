# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""Hypothesis makes inputs for the pure code and looks for one that breaks a rule that must always hold
(specs/080-hypothesis/spec.md). The same inputs are made on every run.
"""

import html
import json
import pathlib
import sys
import re
import sqlite3
import unittest
from datetime import date
from typing import Any, cast
from urllib.parse import urlsplit

from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import ai  # noqa: E402
import evidence  # noqa: E402
import core  # noqa: E402
import imports  # noqa: E402
import notify  # noqa: E402
import pages  # noqa: E402
import records  # noqa: E402
import scoring  # noqa: E402
import screening  # noqa: E402
import screens  # noqa: E402

settings.register_profile(
    "carmen", max_examples=300, derandomize=True, database=None, deadline=None, suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much]
)
CARMEN = settings.get_profile("carmen")

text = st.text(max_size=60)
# Text that looks like what the code reads, so that the inputs get past the first check.
pieces = st.sampled_from(
    ["http", "https", "://", ":", "/", "\\", "@", ".", "www.", "acme", "com", " ", "-", "_", "[", "]", "?", "#", "%", "1", "9", "0", "2", "T", "+14:00", "-12:00", "{{", "}}", "<", ">", "pages", "\n", ",", '"', "é", "²", "\x00"]
)
likely = st.lists(pieces, max_size=14).map("".join)
words = st.one_of(text, likely)
hosts = st.one_of(
    words,
    st.lists(st.sampled_from(["acme", "ACME", "com", "example", "myshopify", "1", "255", "::1", "fe80:", " ", ".", "é", "co", "uk", "*", "!"]), max_size=5).map(".".join),
)
leaves = st.one_of(st.none(), st.booleans(), st.integers(), st.floats(), words, st.sampled_from(["YES", "NO", "5", "-1", "1e999", "2027-01-15", "NaN"]))
KEYS = ("criterion_id", "value", "key", "probability", "rationale", "source_url", "notes", "bands", "choices", "min", "max", "points", "code", "yes_at", "invert", "measured", "noul", "probabilities", "content", "type", "text", "message", "finish_reason", "stop_reason", "refusal", "c1", "c1.answerable")
anything: st.SearchStrategy[Any] = st.recursive(
    leaves, lambda inner: st.one_of(st.lists(inner, max_size=4), st.dictionaries(st.one_of(st.sampled_from(KEYS), text), inner, max_size=5)), max_leaves=20
)
objects: st.SearchStrategy[dict[str, Any]] = st.dictionaries(st.one_of(st.sampled_from(KEYS), text), anything, max_size=6)
FIRST, LAST = date(1000, 1, 1), date(2999, 12, 31)  # the ends of the years Carmen reads (records.YEARS)
days = st.one_of(st.sampled_from([FIRST, LAST]), st.dates(min_value=FIRST, max_value=LAST))
moments = st.one_of(
    words,
    st.tuples(days.map(date.isoformat), st.sampled_from(["", "T00:00:00", "T00:00+14:00", "T23:59:59-12:00", "T10:30:00Z", " 3pm"])).map("".join),
)
FIELDS: list[dict[str, type]] = [cast("dict[str, type]", value) for name, value in vars(records).items() if name.endswith("_FIELDS") and isinstance(value, dict)]
ANSWER_TYPES = ("YES_NO", "RATING", "NUMBER", "CHOICE", "OTHER")


def criteria() -> st.SearchStrategy[dict[str, Any]]:
    row = st.fixed_dictionaries({"points": st.one_of(st.floats(0, 1), leaves), "code": leaves, "min": leaves, "max": leaves})
    config = st.fixed_dictionaries({}, optional={"bands": st.lists(row, max_size=3), "choices": st.lists(row, max_size=3), "invert": leaves, "yes_at": leaves})
    return st.fixed_dictionaries(
        {
            "id": st.sampled_from(["c1", "c2", "c3"]),
            "prompt": text,
            "answer_type": st.sampled_from(ANSWER_TYPES),
            "section": st.sampled_from(["FIT", "NEED"]),
            "service_ids": st.lists(st.sampled_from(["s1", "s2"]), unique=True),
            "scored": st.sampled_from([0, 1]),
            "weight": st.floats(0.01, 100),
            "active": st.sampled_from([0, 1]),
            "enrichment_key": st.sampled_from([None, "k"]),
            "config_json": st.one_of(st.none(), text, config.map(json.dumps)),
        }
    )


class Records(unittest.TestCase):
    @CARMEN
    @given(st.text(st.characters(codec=None), max_size=20))
    @example("x\ud800")  # half of a surrogate pair: JSON can spell it, and no answer can hold it
    def test_clean_keeps_only_text_that_can_be_encoded(self, text: str) -> None:
        try:
            kept = records.clean({"name": text}, {"name": str})["name"]
        except records.BadBody:
            return
        if kept:
            kept.encode()

    @given(st.sampled_from(FIELDS), st.data())
    def test_a_body_is_cleaned_or_refused_and_never_breaks(self, fields: dict[str, type], data: st.DataObject) -> None:
        body = data.draw(st.dictionaries(st.sampled_from(sorted(fields)), st.one_of(anything, moments), max_size=5))
        try:
            clean = records.clean(body, fields)
        except records.BadBody:
            return
        self.assertEqual(records.clean(clean, fields), clean)  # what is stored is accepted as it is

    @CARMEN
    @given(moments)
    @example("1000-01-01T00:00+01:00")  # inputs that broke a rule once are tried on every run
    @example("2999-12-31T23:00-02:00")
    def test_a_date_that_is_stored_is_read_again_the_same(self, given_text: str) -> None:
        for read in (records.iso_date, records.iso_timestamp):
            try:
                stored = read(given_text)
            except records.BadBody:
                continue
            self.assertEqual(read(stored), stored)

    @CARMEN
    @given(days, st.integers(1, 1200), st.one_of(st.none(), st.integers(1, 31)))
    @example(LAST, 1, None)
    def test_a_later_month_is_later_and_a_date_carmen_reads(self, day: date, months: int, keep: int | None) -> None:
        try:
            later = records.add_months(day.isoformat(), months, keep)
        except records.BadBody:
            return
        self.assertGreater(later, day.isoformat())
        self.assertEqual(records.iso_date(later), later)

    @CARMEN
    @given(words)
    @example("%.A")
    @example("https:// .acme.com")
    @example("https://www.www.acme.com")
    @example("https://www.www..acme.com")
    def test_a_domain_is_derived_once_and_stays(self, website: str) -> None:
        domain = records.derive_domain(website)
        if domain is not None:
            self.assertIn(".", domain)
            self.assertEqual(domain, domain.lower())
            self.assertEqual(records.derive_domain(domain), domain)

    @CARMEN
    @given(st.tuples(st.sampled_from(["", "https://", "www.", "https://www.www."]), words).map("".join))
    def test_a_domain_behind_any_start_stays(self, website: str) -> None:
        domain = records.derive_domain(website + ".acme.com")
        if domain is not None:
            self.assertEqual(records.derive_domain(domain), domain)

    @CARMEN
    @given(words)
    def test_keys_names_and_values_are_made_once(self, value: str) -> None:
        for make in (records.fact_key, records.slug, records.file_name_of):
            self.assertEqual(make(make(value)), make(value))
        for value_type in ("YES_NO", "DATE", None):
            try:
                made = records.fact_value(value, value_type)
            except records.BadBody:
                continue
            self.assertEqual(records.fact_value(made, value_type), made)
        records.mailbox(value)
        records.whole_setting(value, 1)
        records.download_header(records.file_name_of(value)).encode("ascii")

    @CARMEN
    @given(words, leaves)
    def test_a_setting_is_judged_and_never_breaks(self, key: str, value: object) -> None:
        for name in (key, "digest.days", "digest.recipient", "digest.time_zone", "digest.hour_local", "auto_run.daily_cap", "proposal.reuse_minutes"):
            records.setting_problem(name, value)

    @CARMEN
    @given(st.dictionaries(st.sampled_from(["purpose", "subject", "match_type", "value", "effect", "note", "active"]), leaves, max_size=7), hosts)
    def test_a_screening_rule_is_judged_and_never_breaks(self, rule: dict[str, Any], host: str) -> None:
        records.screen_rule_problem(rule)
        records.screen_rule_problem({"purpose": "RESEARCH", "subject": "DOMAIN", "match_type": "UNDER", "effect": "BLOCK", "value": host})

    @CARMEN
    @given(words)
    def test_a_filled_value_is_never_read_again(self, value: str) -> None:
        self.assertEqual(records.fill("a {{x}} b", {"x": value}), f"a {value} b")


class Icons(unittest.TestCase):
    @CARMEN
    @given(words, st.lists(words, max_size=6))
    def test_an_icon_is_looked_for_only_at_a_few_public_addresses(self, base: str, links: list[str]) -> None:
        html = "".join(f'<link rel="icon" href="{link}">' for link in links)
        found = pages.icon_links(base, html)
        self.assertLessEqual(len(found), pages.MAX_ICONS)
        for url in found:
            self.assertEqual(pages.site_url(url), url)

    @CARMEN
    @given(st.binary(max_size=40), st.sampled_from([start for start, _ in pages.IMAGE_STARTS]))
    def test_only_what_starts_as_an_image_has_a_type(self, data: bytes, start: bytes) -> None:
        self.assertEqual(pages.image_type(data) is not None, data.startswith(tuple(s for s, _ in pages.IMAGE_STARTS)) or (data[:4] == b"RIFF" and data[8:12] == b"WEBP"))
        self.assertTrue(str(pages.image_type(start + data)).startswith("image/"))


class Scoring(unittest.TestCase):
    @CARMEN
    @given(criteria(), anything)
    def test_points_are_from_0_to_1_or_none(self, criterion: dict[str, Any], value: Any) -> None:
        earned = scoring.points(criterion, value)
        self.assertTrue(earned is None or 0 <= earned <= 1, earned)
        scoring.valid_config(criterion["answer_type"], criterion["config_json"])
        scoring.fact_answer(criterion, {"k": value}, {"k": "YES_NO"})
        scoring.from_fact(criterion, {"k": value})

    @CARMEN
    @given(st.lists(criteria(), max_size=5, unique_by=lambda row: row["id"]), st.dictionaries(st.sampled_from(["c1", "c2", "c3"]), leaves))
    def test_scores_stay_in_range(self, rows: list[dict[str, Any]], answers: dict[str, Any]) -> None:
        offerings = [{"id": "o1", "active": 1}, {"id": "o2", "active": 0}]
        services = [{"id": "s1", "offered": 1, "active": 1, "offerings": offerings}, {"id": "s2", "offered": 0, "active": 1}]
        rows = [{**row, "offering_ids": ["o1", "o2"] if "s1" in row["service_ids"] else []} for row in rows]
        result = scoring.score(rows, answers, services, {})
        # An offering that is scored is an active one, with a Need and a confidence in range, and its service is scored too.
        for offering_id, own in result["offerings"].items():
            self.assertEqual(offering_id, "o1")
            self.assertTrue(0 <= own["need_score"] <= 100 and 0 < own["confidence"] <= 100, own)
            self.assertIn("s1", result["services"])
        for value in (result["fit_score"], result["need_score"], result["confidence"]):
            self.assertTrue(value is None or 0 <= value <= 100, value)
        # The company's scores are those of its lead service, which is an offered one, and never anything else.
        lead = result["services"].get(result["lead_service_id"], dict.fromkeys(("fit_score", "need_score", "confidence", "recommendation")))
        self.assertEqual({key: result[key] for key in lead}, lead)
        self.assertEqual(result["lead_service_id"] is None, "s1" not in result["services"])
        for own in result["services"].values():
            self.assertIn(own["recommendation"], scoring.RANK)
        self.assertIsNone(scoring.score(rows, {}, services, {})["recommendation"])  # nothing known recommends nothing

    @CARMEN
    @given(
        st.lists(
            st.fixed_dictionaries(
                {"is_primary": st.booleans(), "created_at": st.sampled_from(["1", "2", "3"]), "ownership": st.sampled_from(["CONFIRMED", "UNCONFIRMED"]), "answer": st.sampled_from([None, "YES", "NO", "maybe"])}
            ),
            max_size=4,
        )
    )
    def test_a_company_answers_yes_when_a_property_that_counts_does(self, homes: list[dict[str, Any]]) -> None:
        # specs/128-online-checkout/spec.md, FR-006: YES when any property that counts says YES, NO when one says NO
        # and none YES, and nothing when none has a usable answer; the answer names a property that gave it.
        question = {"id": "q", "section": "NEED", "answer_type": "YES_NO", "weight": 1, "company_wide": 1, "service_ids": ["s1"]}
        rows = [{**home, "id": f"p{place}"} for place, home in enumerate(homes)]
        answers = {row["id"]: {"q": row["answer"]} for row in rows if row["answer"] is not None}
        found = scoring.company_answers([question, {**question, "id": "other", "company_wide": 0}], answers, rows)
        said = [row["answer"] for row in rows if row["ownership"] == "CONFIRMED" and row["answer"] in ("YES", "NO")]
        self.assertNotIn("other", found)
        expected = "YES" if "YES" in said else "NO" if said else None
        self.assertEqual(found.get("q", {}).get("value"), expected)
        if expected:
            self.assertEqual(answers[found["q"]["property_id"]]["q"], expected)


class Imports(unittest.TestCase):
    @CARMEN
    @given(st.lists(st.one_of(words, st.sampled_from(["Company,Website\n", "a,b\r\n", '"'])), max_size=4).map("".join))
    @example("\n")
    def test_a_file_is_read_or_refused(self, content: str) -> None:
        try:
            headers, rows = imports.parse(content)
            mapping = imports.check_mapping(headers, {headers[0]: "company.name"})
            for _, cells in rows:
                imports.row_values(headers, cells, mapping, {})
        except records.BadBody:
            return

    @CARMEN
    @given(st.lists(words, min_size=6, max_size=6))
    def test_a_row_is_stored_or_refused(self, cells: list[str]) -> None:
        headers = ["Company", "Website", "Staff", "Contact", "Email", "Since"]
        targets = ["company.name", "company.website", "company.employee_count", "contact.name", "contact.email", "fact"]
        try:
            company, contact, _ = imports.row_values(headers, cells, dict(zip(headers, targets)), {"since": "DATE"})
        except records.BadBody:
            return
        self.assertTrue(company.get("name") or company.get("website"))
        self.assertTrue(not contact or contact.get("name") or contact.get("email"))

    @CARMEN
    @given(anything)
    def test_a_mapping_is_checked_or_refused(self, mapping: Any) -> None:
        try:
            imports.check_mapping(["a", "b"], mapping)
        except records.BadBody:
            return


class OutsideText(unittest.TestCase):
    @CARMEN
    @given(words)
    def test_no_tag_survives(self, value: str) -> None:
        cleaned = ai.untag(value, "pages|material")
        self.assertNotRegex(cleaned.lower(), r"<\s*/?\s*(pages|material)\b")
        self.assertEqual(len(cleaned), len(value))
        self.assertNotIn("\n", ai.one_line(value))

    @CARMEN
    @given(words, words)
    def test_a_fact_cannot_add_a_line_to_the_material(self, key: str, value: str) -> None:
        made = ai.material({"name": value}, [{"key": key, "value": value}])
        self.assertEqual(len(made.split("\n")), 5)  # the two headings, the name, the blank line, and the fact
        ai.material_parts(made)

    @CARMEN
    @given(words)
    def test_a_button_adds_one_bounded_line_to_a_page(self, value: str) -> None:
        # specs/137-newsletter/spec.md, FR-007.
        text, _ = pages.read(f"<input type=\"submit\" value=\"{html.escape(value)}\">")
        self.assertNotIn("\n", text)
        self.assertLessEqual(len(text), pages.MAX_SHOWN)

    @CARMEN
    @given(words, st.integers(min_value=0, max_value=255))
    def test_a_hidden_email_address_is_read_back_or_left_out(self, value: str, key: int) -> None:
        # specs/136-own-domain-email/spec.md, FR-007.
        for address in ("info@acme.com", value):
            code = bytes([key, *(byte ^ key for byte in address.encode("utf-8", "replace"))]).hex()
            text, _ = pages.read(f"<a href='/cdn-cgi/l/email-protection#{code}'>Mail</a>")
            if address == "info@acme.com":
                self.assertEqual(text, "Mail (email to info@acme.com)")
            else:
                self.assertTrue(text == "Mail" or "@" in text)
        for damaged in (value, value.encode("utf-8", "replace").hex()):
            self.assertNotIn("\n", pages.read(f"<span data-cfemail=\"{html.escape(damaged)}\">[email&#160;protected]</span>")[0].strip())

    @CARMEN
    @given(words)
    @example("\x1e")
    def test_a_headline_adds_at_most_one_bounded_mark(self, value: str) -> None:
        # specs/139-recent-announcements/spec.md, FR-010.
        story, own = "One two three four five", "https://acme.com/"
        for href in (value, f"https://{value}", f"https://{value}/x"):
            text, _ = pages.read(f"<a href=\"{html.escape(href)}\">{story}</a>", own)
            self.assertTrue(text.startswith(story))
            self.assertNotIn("\n", text)
            self.assertLessEqual(len(text), len(story) + pages.MAX_SHOWN + 20)

    @CARMEN
    @given(words)
    def test_a_page_and_an_address_are_read_or_left(self, value: str) -> None:
        _, links = pages.read(f"<p>{value}</p><a href=\"{value}\">about</a>")
        for url in pages.pick_links("https://acme.com", [*links, (value, "about")], 5):
            self.assertEqual((urlsplit(url).hostname or "").rstrip(".").removeprefix("www."), "acme.com")
        address = pages.site_url(value)
        if address is not None:
            self.assertIn(urlsplit(address).scheme, ("http", "https"))

    @CARMEN
    @given(anything, anything, words, words)
    @example({"status": 200, "finalUrl": "http://["}, "<html", "390", "http://[")
    def test_a_reply_of_the_browser_is_a_page_or_a_reason(self, meta: Any, result: Any, width: str, end: str) -> None:
        # specs/146-real-browser/spec.md, FR-002: whatever the browser says, one reading is chosen and nothing raises.
        plain: pages.Got = ("https://acme.com/", "<p>We fix pipes</p>")
        marked = f"<html data-carmen-seen=\"{width} {end}\"><p>Hello there, friend</p>"
        replies: list[Any] = [meta, {"success": True, "meta": meta, "result": result}, {"success": True, "meta": {"status": 200, "finalUrl": end}, "result": marked}]
        for reply in replies:
            seen, wide = pages.reading_of("https://acme.com", reply)
            self.assertTrue(isinstance(seen, str) or wide is None or wide >= 0)
            used, why = pages.better(plain, seen)
            self.assertEqual(used == plain and seen != plain, bool(why))
            self.assertTrue(pages.site_url(used[0]))

    @CARMEN
    @given(words, words)
    def test_a_cookie_notice_takes_no_other_text_with_it(self, name: str, said: str) -> None:
        # specs/146-real-browser/spec.md, FR-007.
        notice = f"<div class=\"cookie {html.escape(name)}\">{html.escape(said)} We use cookies. Accept</div>"
        self.assertEqual(pages.read(f"<p>Before</p>{notice}<p>After</p>")[0], "Before\nAfter")

    @CARMEN
    @given(words, words, st.booleans())
    @example("https://acme-shop.com/", "Acme", True)
    @example("javascript:alert(1)", "Acme", True)
    def test_a_related_site_is_a_web_address_of_another_host(self, href: str, name: str, footer: bool) -> None:
        # specs/129-related-links/spec.md: related_links reads links from outside and never raises. Every site it gives
        # is a web address of another host than the company's, and only a site that is not a platform's is fetched.
        html = f"<footer><a href=\"{href}\">x</a></footer>" if footer else f"<p><a href=\"{href}\">x</a></p>"
        seen = [pages.Seen("https://www.acme.com/", *pages.read_page(html)[1:])]
        rules: list[Any] = [{"purpose": "PLATFORM_PAGE_HOST", "subject": "DOMAIN", "match_type": "UNDER", "value": "linkedin.com", "effect": "BLOCK", "active": 1}]
        for row in pages.related_links("https://www.acme.com/", name, seen, rules, {"com": 0}):
            self.assertIn(urlsplit(row.site).scheme, ("http", "https"))
            self.assertNotEqual(pages.host_of(row.site), "acme.com")
            if row.fetch:
                self.assertIsNotNone(pages.site_url(row.link))
                self.assertNotIn("linkedin.com", pages.host_of(row.link))


def messages(value: str) -> list[str]:
    """Every part of an email, with the value in every place that takes one."""
    row: dict[str, Any] = dict.fromkeys(("title", "type", "company_name", "end_date", "due_date", "name", "domain", "subject", "created_at", "requested", "status"), value)
    item = {"name": value, "need_score": 50, "confidence": 50, "answers": [{"prompt": value, "value": value, "rationale": value}], "facts": [{"key": value, "value": value}]}
    run = {"kind": value, "model_label": value, "status": value, "error": value, "finished_at": value, "reused": True}
    parts: list[str] = [
        notify.digest_sections({name: [row, row] for name, _ in notify.SECTIONS}),
        notify.proposal_sections([item, item]),
        notify.run_lines([run, run]),
        notify.block([value, value]),
        notify.subject_line(value, value),
    ]
    for file in sorted(notify.TEMPLATES.glob("*.txt")):
        names = re.findall(r"\{\{(\w+)\}\}", file.read_text())
        parts += notify.render(file.stem, **dict.fromkeys(names, value))
    return parts


class Emails(unittest.TestCase):
    @given(st.text())
    @example("a\nTasks overdue (9)\r\n- forged\u2028and\x0bmore")
    def test_a_value_starts_no_line_of_its_own(self, value: str) -> None:
        plain = [len(part.splitlines()) for part in messages("xx")]
        self.assertEqual([len(part.splitlines()) for part in messages(f"x{value}x")], plain)


class ModelReplies(unittest.TestCase):
    @CARMEN
    @given(anything)
    def test_whatever_a_model_returns_is_cleaned(self, raw: Any) -> None:
        facts = ai.clean_facts(raw, {"k": "DATE", "key": "YES_NO"}, None)
        self.assertEqual(ai.clean_facts(facts, {"k": "DATE", "key": "YES_NO"}, None), facts)
        # Nothing was read, so nothing shows a NO (specs/140-published-evidence/spec.md).
        self.assertFalse([fact for fact in facts if fact["value"].upper() in evidence.NEGATIVE])
        ai.clean_answers(raw, [{"id": "c1", "answer_type": "YES_NO", "config_json": None}])

    @given(st.text(), st.text())
    @example("found none", "I looked for a blog and found none")
    @example("\u201cCall\u00a0us\u201d", 'They say "call us" there')
    def test_a_no_rests_only_on_words_that_were_read(self, words: str, source: str) -> None:
        read = evidence.stated(source)
        self.assertFalse([sentence for sentence in read if evidence.only_absence(sentence)])
        if evidence.shows_no(words, read):
            self.assertTrue(evidence.stated(words) and read)
        # A recent date is one that a sentence states, and never one that the prompt gave.
        stated = {day for sentence in read for day in evidence.dates(sentence)}
        self.assertLessEqual(evidence.is_recent(source, "", "9999"), bool(stated))
        self.assertFalse(evidence.is_recent(source, "", "9999", tuple(stated)))
        self.assertEqual(evidence.plain(evidence.plain(source)), evidence.plain(source))
        self.assertTrue(all(re.fullmatch(r"(19|20)\d\d-\d\d-\d\d", day) for day in evidence.dates(evidence.plain(source))))

    @CARMEN
    @given(objects)
    def test_a_reply_is_read_or_fails_the_run(self, reply: dict[str, Any]) -> None:
        for read in (lambda: ai.claude_check(200, reply), lambda: ai.claude_check(500, reply), lambda: ai.claude_text(reply), lambda: ai.workers_ai_text(reply)):
            try:
                read()
            except ai.RunError:
                pass
        ai.claude_usage([reply])
        ai.claude_searches([reply])
        ai.workers_ai_usage([reply])

    @CARMEN
    @given(objects, st.sampled_from(["YES_NO", "RATING", "CHOICE", "NUMBER"]))
    def test_a_judgment_is_kept_only_when_it_can_be_read(self, replies: dict[str, Any], kind: str) -> None:
        criterion = {"id": "c1", "prompt": "Good?", "answer_type": kind, "config_json": None}
        answers, _ = ai.typesafe_answers([criterion], replies, {})
        for answer in answers:
            self.assertTrue(0 <= answer["probability"] <= 1)

    @CARMEN
    @given(words)
    def test_text_that_is_not_the_asked_shape_is_bad_output(self, value: str) -> None:
        try:
            ai.json_list(value, "facts")
        except ai.BadOutput:
            pass


screen_rules = st.lists(
    st.fixed_dictionaries(
        {
            "purpose": st.sampled_from(["RESEARCH", "SITE_CHECK"]),
            "subject": st.sampled_from(["DOMAIN", "PROPERTY_STAGE"]),
            "match_type": st.sampled_from(["EXACT", "UNDER", "IP_ADDRESS", "OTHER"]),
            "value": st.one_of(st.sampled_from(["acme.com", "com", "example", "uk", "co.uk", "DISQUALIFIED", "LEAD", ""]), hosts),
            "effect": st.sampled_from(["BLOCK", "ALLOW"]),
            "active": st.sampled_from([0, 1]),
        }
    ),
    max_size=6,
)


class Screening(unittest.TestCase):
    """The SQL form of the screening rules (src/screens.py) and the pure form (src/screening.py) agree for any value
    and any set of rules (specs/125-run-rules/spec.md, FR-005)."""

    @CARMEN
    @given(screen_rules, st.one_of(st.none(), hosts), st.one_of(st.none(), st.sampled_from(["DISQUALIFIED", "LEAD", "PROSPECT"])))
    @example([{"purpose": "RESEARCH", "subject": "DOMAIN", "match_type": "UNDER", "value": "com", "effect": "BLOCK", "active": 1}], " ACME.com. ", None)
    @example([{"purpose": "RESEARCH", "subject": "DOMAIN", "match_type": "IP_ADDRESS", "value": "", "effect": "BLOCK", "active": 1}], "fe80::1", None)
    def test_sql_and_python_agree(self, rules: list[dict[str, Any]], domain: str | None, stage: str | None) -> None:
        database = sqlite3.connect(":memory:")
        try:
            database.execute("CREATE TABLE screen_rule (purpose TEXT, subject TEXT, match_type TEXT, value TEXT, effect TEXT, active INTEGER)")
            database.executemany("INSERT INTO screen_rule VALUES (:purpose, :subject, :match_type, :value, :effect, :active)", rules)
            condition = screens.blocked("RESEARCH", {"DOMAIN": "?1", "PROPERTY_STAGE": "?2"})
            (found,) = database.execute(f"SELECT {condition}", (domain, stage)).fetchone()
        finally:
            database.close()
        self.assertEqual(bool(found), screening.blocked("RESEARCH", {"DOMAIN": domain, "PROPERTY_STAGE": stage}, rules))

    @CARMEN
    @given(hosts)
    def test_a_registrable_domain_ends_the_host(self, host: str) -> None:
        domain, _ = screening.registrable(host, {"com": 0, "co.uk": 0, "uk": 0, "myshopify.com": 1, "*.ck": 0, "!www.ck": 0})
        self.assertTrue(domain is None or screening.clean(host) == domain or screening.clean(host).endswith("." + domain), domain)

    @CARMEN
    @given(st.one_of(hosts, st.text(max_size=60)), st.booleans())
    @example("shop.acme.myshopify.com", False)
    @example("acme.wordpress.com", True)
    def test_a_site_has_one_kind_and_a_subdomain_rests_under_its_registrable_domain(self, website: str, platform: bool) -> None:
        """records.site_of reads a website from outside: it never raises, and its kind holds what FR-006 says."""
        rules = [{"purpose": "PLATFORM_SITE_HOST", "subject": "DOMAIN", "match_type": "UNDER", "value": "wordpress.com", "effect": "BLOCK", "active": 1}] if platform else []
        suffixes = {"com": 0, "co.uk": 0, "uk": 0, "myshopify.com": 1}
        site = records.site_of(website, rules, suffixes)
        self.assertEqual(site.domain, records.derive_domain(website))
        if site.kind == "PLATFORM_PAGE":
            self.assertIsNone(site.domain)
        elif site.kind == "PLATFORM_SITE":
            self.assertIsNone(site.registrable)
        elif site.kind == "OWN_DOMAIN":
            self.assertEqual(site.domain, site.registrable)
        else:
            self.assertEqual(site.kind, "OWN_SUBDOMAIN")
            self.assertTrue(str(site.domain).endswith("." + str(site.registrable)))


class CombinedStage(unittest.TestCase):
    """The stage a company shows has one rule in two forms, core.combined_stage and core.stage_of, which agree for any set
    of properties (specs/126-properties/spec.md, decision 5)."""

    STAGES = ["LEAD", "PROSPECT", "CUSTOMER", "FORMER", "DISQUALIFIED"]

    @CARMEN
    @given(st.lists(st.sampled_from(STAGES), max_size=6))
    @example([])
    @example(["CUSTOMER", "DISQUALIFIED"])
    @example(["FORMER", "LEAD"])
    def test_sql_and_python_agree(self, stages: list[str]) -> None:
        database = sqlite3.connect(":memory:")
        try:
            database.executescript("CREATE TABLE company (id TEXT); CREATE TABLE property (company_id TEXT, stage TEXT); INSERT INTO company VALUES ('c');")
            database.executemany("INSERT INTO property VALUES ('c', ?)", [(stage,) for stage in stages])
            (found,) = database.execute(f"SELECT {core.stage_of('company')} FROM company").fetchone()
        finally:
            database.close()
        wanted = core.combined_stage(stages)
        self.assertEqual(found, wanted)
        # DISQUALIFIED when any property is; a company with no property is a LEAD; else the most advanced stage.
        if "DISQUALIFIED" in stages:
            self.assertEqual(wanted, "DISQUALIFIED")
        elif not stages:
            self.assertEqual(wanted, "LEAD")
        else:
            self.assertIn(wanted, stages)


if __name__ == "__main__":
    unittest.main()
