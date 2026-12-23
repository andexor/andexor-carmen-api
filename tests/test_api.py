# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""Unit tests for identity, roles, and record rules. Run with ./test-unit.sh. No Worker and no second user is needed."""

import asyncio
import base64
import datetime
import json
import pathlib
import re
import sys
import unittest
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any, cast

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from fastapi import Request  # noqa: E402
from fastapi.routing import APIRoute  # noqa: E402
from starlette.exceptions import HTTPException  # noqa: E402

import access  # noqa: E402
import app as api  # noqa: E402
import contract  # noqa: E402
import ai  # noqa: E402
import pages  # noqa: E402
import imports  # noqa: E402
import scoring  # noqa: E402
import core  # noqa: E402
import proposals  # noqa: E402
import scheduler  # noqa: E402
import stages  # noqa: E402
import runs  # noqa: E402
import uptime  # noqa: E402
import records  # noqa: E402
import roles  # noqa: E402
from roles import ADMIN, DELETE, MANAGE, MEMBER, PREFER, PUBLIC, READ, READER, WRITE  # noqa: E402

TEAM = "team.invalid"
AUD = "a" * 64
NOW = 1_000_000.0




def shared_rules(*hosts: str) -> list[dict[str, object]]:
    """PLATFORM_PAGE_HOST screening rules for the hosts, as migration 0079 seeds them."""
    return [{"id": host, "purpose": "PLATFORM_PAGE_HOST", "subject": "DOMAIN", "match_type": "UNDER", "value": host, "effect": "BLOCK", "active": 1} for host in hosts]


SHARED = shared_rules("facebook.com", "fb.com", "instagram.com", "linkedin.com", "x.com", "twitter.com", "youtube.com", "tiktok.com", "yelp.com", "linktr.ee", "nextdoor.com", "pinterest.com", "google.com", "github.com")

class RoleRule(unittest.TestCase):
    def test_every_role_against_every_action(self):
        expected = {
            READER: {READ, PREFER},
            MEMBER: {READ, WRITE, PREFER},
            ADMIN: {READ, WRITE, PREFER, DELETE, MANAGE},
        }
        for role, may in expected.items():
            for needed in (READ, WRITE, PREFER, DELETE, MANAGE):
                self.assertEqual(roles.allowed(role, needed), needed in may, f"{role} {needed}")

    def test_unknown_role_or_action_is_refused(self):
        for role in (None, "", "OWNER", "admin"):
            for needed in roles.ACTIONS:
                self.assertFalse(roles.allowed(role, needed), f"{role} {needed}")
        self.assertFalse(roles.allowed(ADMIN, "ANYTHING"))
        self.assertFalse(roles.allowed(ADMIN, None))

    def test_action_rejects_an_unknown_name(self):
        with self.assertRaises(ValueError):
            roles.action("READ_ALL")


def request_for(endpoint: Callable[..., Any], identity: dict[str, Any] | None) -> Request:
    """A stand-in for a request that has matched a route and been identified."""
    state = SimpleNamespace() if identity is None else SimpleNamespace(identity=identity)
    return cast(Request, SimpleNamespace(scope={"endpoint": endpoint}, state=state))


def endpoint_with(needed: str | None) -> Callable[..., Any]:
    async def endpoint() -> None:
        pass

    return roles.action(needed)(endpoint) if needed else endpoint


class Authorize(unittest.TestCase):
    def refused(self, needed: str | None, identity: dict[str, Any] | None) -> bool:
        try:
            asyncio.run(core.authorize(request_for(endpoint_with(needed), identity)))
            return False
        except HTTPException as e:
            self.assertEqual(e.status_code, 403)
            return True

    def test_simulated_users(self):
        for role in (READER, MEMBER, ADMIN):
            for needed in (READ, WRITE, DELETE, MANAGE):
                identity: dict[str, Any] = {"role": role}
                self.assertEqual(self.refused(needed, identity), not roles.allowed(role, needed), f"{role} {needed}")

    def test_route_with_no_action_is_refused_for_everyone(self):
        for role in (READER, MEMBER, ADMIN):
            self.assertTrue(self.refused(None, {"role": role}))

    def test_no_identity_is_refused(self):
        self.assertTrue(self.refused(READ, None))
        self.assertTrue(self.refused(READ, {}))

    def test_public_needs_no_identity(self):
        self.assertFalse(self.refused(PUBLIC, None))


class OwnRecords(unittest.TestCase):
    def may(self, role: str, caller: str | None, owner: str | None) -> bool:
        request = cast(Request, SimpleNamespace(state=SimpleNamespace(identity={"role": role, "id": caller})))
        return core.may_delete(request, owner)

    def test_a_member_deletes_only_their_own(self):
        self.assertTrue(self.may(MEMBER, "u1", "u1"))
        self.assertFalse(self.may(MEMBER, "u1", "u2"))
        self.assertFalse(self.may(MEMBER, "u1", None))
        self.assertFalse(self.may(MEMBER, None, None))

    def test_an_admin_deletes_anything(self):
        for owner in ("u1", "u2", None):
            self.assertTrue(self.may(ADMIN, "u1", owner))
        self.assertTrue(self.may(ADMIN, None, None))  # a machine caller on the preview


class MachineCaller(unittest.TestCase):
    def test_a_service_token_may_call_the_machine_methods_and_nothing_else(self):
        self.assertTrue(roles.allowed(roles.MACHINE_CALLER, roles.MACHINE))
        for needed in (READ, WRITE, DELETE, MANAGE):
            self.assertFalse(roles.allowed(roles.MACHINE_CALLER, needed), needed)

    def test_of_the_people_a_member_and_an_admin_may_call_them(self):
        for role in (MEMBER, ADMIN):
            self.assertTrue(roles.allowed(role, roles.MACHINE), role)
        self.assertFalse(roles.allowed(READER, roles.MACHINE))

    def test_only_the_two_machine_endpoints_declare_the_action(self):
        routes = [r for r in core.app.routes if isinstance(r, APIRoute)]
        paths = sorted(r.path for r in routes if getattr(r.endpoint, "action", None) == roles.MACHINE)
        self.assertEqual(paths, ["/api/v1/machine/facts", "/api/v1/machine/leads"])

    def test_the_binding_door_answers_a_refusal_and_does_not_raise(self):
        env = SimpleNamespace(DB=None)
        answer = asyncio.run(api.machine_call(env, api.create_lead, {"name": "No source"}))
        self.assertEqual(answer, {"ok": False, "error": "BAD_REQUEST", "message": "source is required"})
        answer = asyncio.run(api.machine_call(env, api.create_lead, "not an object"))
        self.assertEqual(answer["error"], "BAD_REQUEST")
        answer = asyncio.run(api.machine_call(env, api.add_facts, {"source": "API", "company_id": "x", "facts": []}))
        self.assertEqual(answer["error"], "INTERNAL")  # no database here: the failure is an answer too


class Settings(unittest.TestCase):
    def test_a_value_its_setting_can_hold_is_accepted(self):
        good = {
            "score.min_confidence": 40,
            "score.skip.max_fit": "0",
            "score.reach_out.min_need": "100",
            "digest.hour_local": "23",
            "digest.time_zone": "Europe/Berlin",
            "digest.days": "mon, wed ,FRI",
            "digest.recipient": "someone@test.example",
            "renewal.default_notice_days": 0,
            "import.max_rows": "5000",
            "document.max_size_bytes": 1,
            "ai.research.max_pages": 8,
            "proposal.reuse_minutes": 0,
            "rescore.auto": "OFF",
            "uptime.window_days": "14",
            "uptime.sites_per_run": 25,
            "uptime.hours_between_checks": "23",
            "some.future.setting": "any text",
        }
        for key, value in good.items():
            self.assertIsNone(records.setting_problem(key, value), key)

    def test_the_recipient_may_carry_a_name(self):
        for value in ("Some One <someone@test.example>", '"One, Some" <someone@test.example>', "<someone@test.example>"):
            self.assertIsNone(records.setting_problem("digest.recipient", value), value)
        self.assertEqual(records.mailbox("Some One <someone@test.example>"), ("Some One", "someone@test.example"))
        self.assertEqual(records.mailbox("someone@test.example"), ("", "someone@test.example"))

    def test_a_value_its_setting_cannot_hold_is_refused(self):
        bad: list[tuple[str, object]] = [
            ("score.min_confidence", 101),
            ("score.min_confidence", "-1"),
            ("score.min_confidence", "forty"),
            ("digest.hour_local", 24),
            ("digest.time_zone", "Mars/Olympus_Mons"),
            ("digest.days", "MON,FUNDAY"),
            ("digest.days", "MON,MON"),
            ("digest.recipient", "not an address"),
            ("digest.recipient", "a@test.example, b@test.example"),
            ("digest.recipient", "Some One <not an address>"),
            ("digest.recipient", "Some One <a@test.example> <b@test.example>"),
            ("digest.recipient", "Some\nOne <a@test.example>"),
            ("renewal.default_notice_days", "1.5"),
            ("import.max_rows", 0),
            ("proposal.reuse_minutes", "an hour"),
            ("rescore.auto", "off"),
            ("uptime.window_days", "0"),
            ("uptime.sites_per_run", "many"),
            ("uptime.hours_between_checks", 0),
            ("some.future.setting", ""),
            ("some.future.setting", None),
            ("score.min_confidence", True),
            ("digest.days", ["MON"]),
        ]
        for key, value in bad:
            self.assertIsNotNone(records.setting_problem(key, value), f"{key} = {value!r}")

    def test_only_an_administrator_changes_settings(self):
        actions = {(r.path, tuple(r.methods or ())): getattr(r.endpoint, "action") for r in core.app.routes if isinstance(r, APIRoute)}
        self.assertEqual(actions[("/api/v1/settings", ("GET",))], READ)
        self.assertEqual(actions[("/api/v1/settings", ("PATCH",))], MANAGE)


class RenewalPolicy(unittest.TestCase):
    GOOD = {"status": "ACTIVE", "renewal_policy": "APPROVAL", "end_basis": "SIGNED_CONTRACT", "end_date": "2027-05-31", "term_months": 6}

    def problem(self, **changes: Any) -> str | None:
        return records.renewal_problem({**self.GOOD, **changes})

    def test_a_draft_may_lack_everything(self):
        self.assertIsNone(records.renewal_problem({"status": "DRAFT"}))
        self.assertIsNone(records.renewal_problem({}))

    def test_an_active_agreement_needs_a_policy_and_a_basis(self):
        self.assertIsNone(self.problem())
        self.assertIn("renewal policy", self.problem(renewal_policy=None) or "")
        self.assertIn("end basis", self.problem(end_basis=None) or "")

    def test_an_internal_decision_needs_a_reason(self):
        self.assertIn("reason", self.problem(end_basis="INTERNAL_DECISION") or "")
        self.assertIn("reason", self.problem(end_basis="INTERNAL_DECISION", end_basis_reason="  ") or "")
        self.assertIsNone(self.problem(end_basis="INTERNAL_DECISION", end_basis_reason="Until the site is rebuilt"))

    def test_each_policy_has_its_own_rule_for_the_end_date(self):
        self.assertIn("no end date", self.problem(renewal_policy="AUTO_RENEW") or "")
        self.assertIsNone(self.problem(renewal_policy="AUTO_RENEW", end_date=None, term_months=None))
        self.assertIn("term in months", self.problem(term_months=None) or "")
        self.assertIn("term in months", self.problem(end_date=None) or "")
        self.assertIsNone(self.problem(renewal_policy="ONE_TIME", end_date=None, term_months=None))
        self.assertIsNone(self.problem(renewal_policy="ONE_TIME"))

    def test_a_term_is_added_in_whole_months(self):
        self.assertEqual(records.add_months("2026-11-24", 6), "2027-05-24")
        self.assertEqual(records.add_months("2026-12-15", 1), "2027-01-15")
        self.assertEqual(records.add_months("2027-01-31", 1), "2027-02-28")  # February has no 31st
        # A renewal keeps the agreement's day: after a short month it goes back to it (specs/061-renewal-day/spec.md).
        ends = "2027-01-31"
        for expected in ("2027-02-28", "2027-03-31", "2027-04-30", "2027-05-31"):
            ends = records.add_months(ends, 1, 31)
            self.assertEqual(ends, expected)
        self.assertEqual(records.add_months("2027-02-28", 12, 29), "2028-02-29")  # a leap day comes back too
        self.assertEqual(records.add_months("2027-01-15", 1, 15), "2027-02-15")
        self.assertEqual(records.add_months("2024-02-29", 12), "2025-02-28")
        self.assertEqual(records.add_months("2026-03-31", 12), "2027-03-31")

    def test_approving_a_renewal_is_a_write(self):
        routes = {r.path: r for r in core.app.routes if isinstance(r, APIRoute)}
        self.assertEqual(getattr(routes["/api/v1/agreements/{agreement_id}/renewal"].endpoint, "action"), WRITE)


class Routes(unittest.TestCase):
    def test_every_route_declares_a_known_action(self):
        routes = [r for r in core.app.routes if isinstance(r, APIRoute)]
        self.assertEqual(len(routes), len(core.app.routes), "a route that is not an APIRoute is being served")
        for route in routes:
            self.assertIn(getattr(route.endpoint, "action", None), roles.ACTIONS, f"{route.path} declares no action")

    def test_only_a_lead_or_a_prospect_with_a_public_website_is_measured(self):
        lead = {"stage": "LEAD", "archived_at": None, "website": "acme.com", "domain": "acme.com"}
        self.assertTrue(uptime.may_measure(lead))
        self.assertTrue(uptime.may_measure({**lead, "stage": "PROSPECT"}))
        for change in ({"stage": "CUSTOMER"}, {"stage": "DISQUALIFIED"}, {"archived_at": "2026-11-26T00:00:00Z"}, {"website": None}, {"website": "localhost"}, {"domain": None}):
            self.assertFalse(uptime.may_measure({**lead, **change}), change)

    def test_a_setting_of_the_uptime_checker_is_used_first_and_falls_back_to_its_constant(self):
        self.assertEqual(uptime.uptime_setting({"uptime.window_days": "7"}, "uptime.window_days"), 7)
        self.assertEqual(uptime.uptime_setting({}, "uptime.window_days"), 14)
        self.assertEqual(uptime.uptime_setting({"uptime.window_days": "many"}, "uptime.window_days"), 14)
        self.assertEqual(uptime.uptime_setting({"uptime.sites_per_run": "5"}, "uptime.sites_per_run"), 5)
        self.assertEqual(uptime.uptime_setting({}, "uptime.sites_per_run"), 25)
        self.assertEqual(uptime.uptime_setting({"uptime.hours_between_checks": "0"}, "uptime.hours_between_checks"), 23)

    def test_proposals_are_read_by_anyone_and_started_by_an_administrator(self):
        routes = {r.path: r for r in core.app.routes if isinstance(r, APIRoute)}
        self.assertEqual(getattr(routes["/api/v1/companies/{company_id}/proposals"].endpoint, "action"), roles.READ)
        self.assertEqual(getattr(routes["/api/v1/agreements/{agreement_id}/proposals"].endpoint, "action"), roles.MANAGE)

    def test_a_job_has_a_request_with_no_caller_that_names_the_job(self):
        env = SimpleNamespace(DB="the database")
        request = core.job_request(env, "proposals")
        self.assertEqual(core.db(request), "the database")
        self.assertIsNone(request.state.identity["id"])
        self.assertEqual(request.state.request_id, "proposals")

    def test_a_proposals_job_that_cannot_be_queued_says_so_and_does_not_raise(self):
        class Queue:
            async def send(self, message: dict[str, Any]) -> None:
                raise RuntimeError("the queue is down")

        # No database: the start cannot be recorded, so nothing is queued. The queue's own failure is in test_runs.py.
        with self.assertLogs("carmen", level="ERROR"):
            self.assertEqual(asyncio.run(proposals.queue_proposals(SimpleNamespace(RUNS=Queue()), "a1")), "FAILED")

    def test_the_scheduler_is_run_by_an_administrator_only(self):
        routes = {r.path: r for r in core.app.routes if isinstance(r, APIRoute)}
        self.assertEqual(getattr(routes["/api/v1/scheduler/run"].endpoint, "action"), MANAGE)
        self.assertEqual(getattr(routes["/api/v1/notifications"].endpoint, "action"), READ)

    def test_a_scheduler_run_with_no_database_fails_as_an_answer(self):
        answer = asyncio.run(scheduler.run_scheduler(SimpleNamespace(DB=None)))
        self.assertEqual(answer, {"completed": 0, "expired": 0, "uptime": 0, "logos": 0, "rescored": 0, "runs_stopped": 0, "runs_released": 0, "imports_stopped": 0, "alerts": 0, "applied": 0, "proposals": 0, "auto_runs": 0, "found_sites": 0, "digest": None, "failed": ["load_settings"]})

    def test_health_names_the_version_that_answers(self):
        def ask(env: object) -> object:
            return asyncio.run(core.health(core.Request({"type": "http", "env": env, "state": {"request_id": "test"}})))

        deployed = SimpleNamespace(CF_VERSION_METADATA=SimpleNamespace(id="v-1"))
        self.assertEqual(ask(deployed), {"ok": True, "version": "v-1"})
        self.assertEqual(ask(SimpleNamespace()), {"ok": True, "version": None})

    def test_only_health_is_public(self):
        routes = [r for r in core.app.routes if isinstance(r, APIRoute)]
        public = [r.path for r in routes if getattr(r.endpoint, "action", None) == PUBLIC]
        self.assertEqual(public, [core.HEALTH_PATH])


class Claims(unittest.TestCase):
    def claims(self, **changes: Any) -> dict[str, Any]:
        return {"iss": f"https://{TEAM}", "aud": [AUD], "exp": NOW + 60, "nbf": NOW - 60, **changes}

    def test_good_claims_pass(self):
        access.check_claims(self.claims(), TEAM, AUD, NOW)
        access.check_claims(self.claims(aud=AUD), TEAM, AUD, NOW)

    def test_bad_claims_are_rejected(self):
        bad: dict[str, dict[str, Any]] = {
            "wrong issuer": {"iss": "https://other.invalid"},
            "no issuer": {"iss": None},
            "wrong audience": {"aud": ["b" * 64]},
            "no audience": {"aud": None},
            "expired": {"exp": NOW - 1},
            "expires now": {"exp": NOW},
            "no expiry": {"exp": None},
            "not valid yet": {"nbf": NOW + 60},
        }
        for name, changes in bad.items():
            with self.assertRaises(access.AccessError, msg=name):
                access.check_claims(self.claims(**changes), TEAM, AUD, NOW)

    def test_missing_or_malformed_token_is_rejected(self):
        for token in (None, "", "abc", "a.b", "a.b.c", "a.b.c.d"):
            with self.assertRaises(access.AccessError, msg=repr(token)):
                asyncio.run(access.verify(token, TEAM, AUD, NOW))

    def test_unsigned_algorithm_is_rejected(self):
        def part(obj: dict[str, Any]) -> str:
            return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

        token = f"{part({'alg': 'none'})}.{part(self.claims())}."
        with self.assertRaises(access.AccessError):
            asyncio.run(access.verify(token, TEAM, AUD, NOW))


class Records(unittest.TestCase):
    def test_domain_is_derived_from_the_website(self):
        cases = {
            "https://WWW.Acme.com/about?x=1": "acme.com",
            "acme.com": "acme.com",
            "www.acme.com/": "acme.com",
            "http://shop.acme.com:8080/a": "shop.acme.com",
            "  Acme.com  ": "acme.com",
            "": None,
            None: None,
            "https://": None,
        }
        for website, domain in cases.items():
            self.assertEqual(records.derive_domain(website), domain, repr(website))

    def test_a_page_of_a_shared_site_gives_no_domain(self):
        # Two businesses on Facebook are two companies: neither gets the domain facebook.com.
        for website in ("facebook.com/joes-plumbing", "https://www.facebook.com/anns-bakery", "m.facebook.com/x", "https://sites.google.com/view/acme", "linktr.ee/acme", "X.com/acme", "https://github.com/cloudflare"):
            self.assertIsNone(records.derive_domain(website, SHARED), website)
        self.assertEqual(records.derive_domain("fox.com", SHARED), "fox.com")  # ends in x.com, and is not x.com
        self.assertEqual(records.derive_domain("notfacebook.com", SHARED), "notfacebook.com")
        # The hosts are the PLATFORM_PAGE_HOST screening rules (specs/125-run-rules/spec.md, FR-006): an ALLOW rule wins, and
        # a rule of another purpose or one that is turned off counts for nothing.
        self.assertEqual(records.derive_domain("facebook.com/a"), "facebook.com")
        self.assertEqual(records.derive_domain("facebook.com/a", shared_rules("example.org")), "facebook.com")
        self.assertIsNone(records.derive_domain("pages.example.org/a", shared_rules("example.org", "other.example")))
        allowed = [*SHARED, {**shared_rules("ours.facebook.com")[0], "effect": "ALLOW"}]
        self.assertEqual(records.derive_domain("ours.facebook.com/a", allowed), "ours.facebook.com")
        self.assertEqual(records.derive_domain("facebook.com/a", [{**rule, "active": 0} for rule in SHARED]), "facebook.com")
        self.assertEqual(records.derive_domain("facebook.com/a", [{**rule, "purpose": "PLATFORM_SITE_HOST"} for rule in SHARED]), "facebook.com")

    def test_clean_keeps_only_writable_keys(self):
        body = {"name": " Acme ", "city": "", "employee_count": 12, "summary": None, "id": "x", "fit_score": 99, "junk": 1}
        expected = {"name": "Acme", "city": None, "employee_count": 12, "summary": None}
        self.assertEqual(records.clean(body, records.COMPANY_FIELDS), expected)
        self.assertEqual(records.clean({"is_primary": True}, records.CONTACT_FIELDS), {"is_primary": 1})
        self.assertEqual(records.clean({"is_primary": 0}, records.CONTACT_FIELDS), {"is_primary": 0})

    def test_clean_rejects_a_wrong_type(self):
        bad: list[tuple[dict[str, Any], dict[str, type]]] = [
            ({"name": 5}, records.COMPANY_FIELDS),
            ({"employee_count": "12"}, records.COMPANY_FIELDS),
            ({"employee_count": True}, records.COMPANY_FIELDS),
            ({"employee_count": 1.5}, records.COMPANY_FIELDS),
            ({"is_primary": "yes"}, records.CONTACT_FIELDS),
            ({"is_primary": 2}, records.CONTACT_FIELDS),
        ]
        for body, fields in bad:
            with self.assertRaises(records.BadBody, msg=repr(body)):
                records.clean(body, fields)

    def test_code_columns_are_writable_columns(self):
        self.assertLessEqual(set(records.COMPANY_CODES), set(records.COMPANY_FIELDS))
        self.assertLessEqual(set(records.CONTACT_CODES), set(records.CONTACT_FIELDS))
        self.assertLessEqual(set(records.ACTIVITY_CODES), set(records.ACTIVITY_FIELDS))
        self.assertLessEqual(set(records.TASK_CODES), set(records.TASK_FIELDS))
        self.assertLessEqual(set(records.DEAL_CODES), set(records.DEAL_FIELDS))
        self.assertLessEqual(set(records.AGREEMENT_CODES), set(records.AGREEMENT_FIELDS))

    def test_set_by_the_api_is_not_writable(self):
        for key in ("id", "company_id", "created_by", "created_at"):
            self.assertNotIn(key, records.ACTIVITY_FIELDS)
        for key in ("id", "completed_at", "created_at"):
            self.assertNotIn(key, records.TASK_FIELDS)

    def test_dates_are_put_in_iso_form(self):
        dates = {
            "2026-12-01": "2026-12-01",
            "12/1/2026": "2026-12-01",
            "12/01/26": "2026-12-01",
            "12/01/2026": "2026-12-01",
            "12-01-2026": "2026-12-01",
            "01-01-2026": "2026-01-01",
            "1-5-2026": "2026-01-05",
            "01 Dec 2026": "2026-12-01",
            "01 December 2026": "2026-12-01",
            "2026/12/01": "2026-12-01",
            "December 1, 2026": "2026-12-01",
            "Dec 1, 2026": "2026-12-01",
            "1 Dec 2026": "2026-12-01",
            "2026-12-01T14:30:00Z": "2026-12-01",
        }
        for text, expected in dates.items():
            self.assertEqual(records.iso_date(text), expected, text)
        moments = {
            "2026-12-01T14:30:00Z": "2026-12-01T14:30:00Z",
            "2026-12-01 14:30": "2026-12-01T14:30:00Z",
            "2026-12-01T09:30:00-05:00": "2026-12-01T14:30:00Z",
            "2026-12-01": "2026-12-01T00:00:00Z",
            "12/1/2026 2:30 PM": "2026-12-01T14:30:00Z",
            "Dec 1, 2026 14:30": "2026-12-01T14:30:00Z",
            "12-01-2026 14:30": "2026-12-01T14:30:00Z",
            "01 Dec 2026 2:30 PM": "2026-12-01T14:30:00Z",
        }
        for text, expected in moments.items():
            self.assertEqual(records.iso_timestamp(text), expected, text)

    def test_a_relative_date_is_refused_in_every_field(self):
        # specs/068-explicit-dates/spec.md: the screen turns "tomorrow" into a date; the API reads only a date stated outright.
        phrases = ("tomorrow", "today", "yesterday", "next week", "next Tuesday", "Friday", "this friday", "last friday", "in 3 days", "3 months from today", "next month", "end of month", "friday at 3pm", "noon tomorrow", "now")
        for text in phrases:
            for convert in (records.iso_date, records.iso_timestamp):
                with self.assertRaises(records.BadBody, msg=text):
                    convert(text)
            with self.assertRaises(records.BadBody, msg=text):
                records.fact_value(text, "DATE")
        lists: list[dict[str, type]] = [getattr(records, name) for name in dir(records) if name.endswith("_FIELDS") and isinstance(getattr(records, name), dict)]
        date_fields = [(fields, field) for fields in lists for field in fields if field.endswith(("_date", "_at"))]
        self.assertGreaterEqual(len(date_fields), 8)  # every date field of every record, whatever is added later
        for fields, field in date_fields:
            with self.assertRaises(records.BadBody, msg=field):
                records.clean({field: "tomorrow"}, fields)
        # A date that is stated outright is read as always.
        self.assertEqual(records.iso_date("Dec 1, 2026"), "2026-12-01")
        self.assertEqual(records.clean({"expected_close_date": "3/1/2027"}, records.DEAL_FIELDS), {"expected_close_date": "2027-03-01"})

    def test_nothing_needs_a_second_repo(self):
        # specs/070-merge-main-repo/spec.md: the migrations and their tools are in this repo.
        self.assertTrue((ROOT / "db" / "carmen" / "0001_init.sql").is_file())
        self.assertTrue((ROOT / "tools" / "migrate.py").is_file())
        used = [*ROOT.glob("*.sh"), *ROOT.glob("tools/*"), *ROOT.glob(".github/workflows/*.yml"), *ROOT.glob("src/*.py")]
        for file in used:
            if file.is_file():
                text = file.read_text()
                self.assertNotIn("CARMEN_MAIN", text, file.name)
                self.assertNotIn("andexor-carmen-main", text, file.name)

    def test_a_script_that_calls_uv_clears_the_environment_a_terminal_may_have_set(self):
        # A terminal with VIRTUAL_ENV set to another environment makes every uv call print a warning.
        import re

        for script in sorted(ROOT.glob("*.sh")):
            text = script.read_text()
            if re.search(r"(^|[^a-z-])uv (run|sync|lock|add|export)\b", text, re.MULTILINE):
                self.assertIn("\nunset VIRTUAL_ENV\n", text, script.name)

    def test_the_date_library_is_gone(self):
        self.assertNotIn("parsedatetime", (ROOT / "pyproject.toml").read_text())
        for module in sorted((ROOT / "src").glob("*.py")):
            self.assertNotIn("parsedatetime", module.read_text(), module.name)

    def test_a_service_id_is_in_the_form_of_a_page_name(self):
        self.assertEqual(records.new_service_id(None, "SEO Audit"), "seo-audit")
        self.assertEqual(records.new_service_id("seo", "Search engine optimization"), "seo")
        # A comma would split the id in a deal's list of services; a slash or a space cannot be in an address.
        for given in ("seo,audit", "seo/audit", "seo audit", "SEO", "-seo", "seo--audit", "seo?"):
            with self.assertRaises(records.BadBody, msg=given):
                records.new_service_id(given, "SEO Audit")
        with self.assertRaises(records.BadBody):
            records.new_service_id(None, "!!!")  # the name gives no id

    def test_a_date_that_is_not_understood_is_refused(self):
        for text in ("13/45/2026", "2026-02-30", "2026", "soon", "12/01", "x", "TBD", "Acme next week please", "next"):
            for convert in (records.iso_date, records.iso_timestamp):
                with self.assertRaises(records.BadBody, msg=text):
                    convert(text)
        with self.assertRaises(records.BadBody):
            records.clean({"due_date": "13/45/2026"}, records.TASK_FIELDS)

    def test_a_date_that_does_not_exist_is_refused_and_never_read_as_today(self):
        for text in ("feb 30", "sep 31", "Nov 31, 2027", "30 Feb 2026", "Feb 29 2027", "june 31 2027", "2027-02-29 noon", "02/30/2026 5pm"):
            for convert in (records.iso_date, records.iso_timestamp):
                with self.assertRaises(records.BadBody, msg=text):
                    convert(text)
        self.assertEqual(records.iso_date("Feb 28, 2026"), "2026-02-28")  # a real one is still read

    def test_clean_reformats_date_columns_only(self):
        self.assertEqual(records.clean({"due_date": " 12/1/2026 ", "title": "12/1/2026"}, records.TASK_FIELDS), {"due_date": "2026-12-01", "title": "12/1/2026"})
        self.assertEqual(records.clean({"occurred_at": "12/1/2026", "body": None}, records.ACTIVITY_FIELDS), {"occurred_at": "2026-12-01T00:00:00Z", "body": None})
        self.assertEqual(records.clean({"due_date": None}, records.TASK_FIELDS), {"due_date": None})

    def test_every_date_column_is_reformatted_by_its_name(self):
        # The rule is by column name, so a date field added by any later feature is covered.
        self.assertEqual(records.iso("signed_date", "12/01/2026"), "2026-12-01")
        self.assertEqual(records.iso("expected_close_date", "01 Dec 2026"), "2026-12-01")
        self.assertEqual(records.iso("observed_at", "12-01-2026"), "2026-12-01T00:00:00Z")
        self.assertEqual(records.iso("name", "12/01/2026"), "12/01/2026")
        for fields in (records.COMPANY_FIELDS, records.CONTACT_FIELDS, records.ACTIVITY_FIELDS, records.TASK_FIELDS):
            for column in fields:
                expected = "2026-12-01" if column.endswith("_date") else "2026-12-01T00:00:00Z" if column.endswith("_at") else "12/01/2026"
                if fields[column] is str:
                    self.assertEqual(records.clean({column: "12/01/2026"}, fields)[column], expected, column)

    def test_fact_keys_and_values_are_normalized(self):
        keys = {"Has Website": "has_website", "has-website": "has_website", " employee_count ": "employee_count", "A.B/C": "a_b_c", "--": "", "": ""}
        for text, key in keys.items():
            self.assertEqual(records.fact_key(text), key, text)
        values: list[tuple[str, str | None, str]] = [
            ("yes", "YES_NO", "YES"),
            ("No", "YES_NO", "NO"),
            ("probably", "YES_NO", "probably"),
            ("yes", "TEXT", "yes"),
            ("yes", None, "yes"),
            ("12/01/2026", "DATE", "2026-12-01"),
            ("12/01/2026", "TEXT", "12/01/2026"),
            ("12", "NUMBER", "12"),
        ]
        for value, value_type, expected in values:
            self.assertEqual(records.fact_value(value, value_type), expected, f"{value} {value_type}")
        with self.assertRaises(records.BadBody):
            records.fact_value("13/45/2026", "DATE")

    def test_a_change_is_described_with_the_old_values(self):
        before = {"value": "YES", "notes": None, "source": "MANUAL"}
        what = "the fact has_website"
        self.assertEqual(records.describe_change(what, before, {"value": "NO"}), 'The value of the fact has_website has changed from "YES" to "NO".')
        self.assertEqual(
            records.describe_change(what, before, {"value": "NO", "notes": "checked"}),
            'The value of the fact has_website has changed from "YES" to "NO". The notes of the fact has_website has been set to "checked".',
        )
        self.assertEqual(records.describe_change(what, before, None), 'The fact has_website has been deleted. It held: value "YES", source MANUAL.')

    def test_a_change_is_written_for_a_person(self):
        deal = {"name": "Renewal", "monthly_value_cents": 50000, "currency": "USD", "owner_id": "u1", "city": "Atlanta", "service_ids": ["s1"]}
        names = {"u1": "Ann Margaret", "u2": "Bob Smithers", "s1": "Hosting", "s2": "Design"}
        cases: list[tuple[dict[str, Any], str]] = [
            ({"monthly_value_cents": 125000}, "The monthly value of the deal Renewal has changed from 500.00 USD to 1,250.00 USD."),
            ({"owner_id": "u2"}, "The owner of the deal Renewal has changed from Ann Margaret to Bob Smithers."),
            ({"owner_id": "u9"}, "The owner of the deal Renewal has changed from Ann Margaret to a record with no name."),
            ({"city": None}, 'The city of the deal Renewal has been removed. It was "Atlanta".'),
            ({"close_date": "2026-12-01"}, "The close date of the deal Renewal has been set to 2026-12-01."),
            ({"service_ids": ["s1", "s2"]}, "The services of the deal Renewal has changed from Hosting to Hosting, Design."),
            ({"service_ids": []}, "The services of the deal Renewal has been removed. It was Hosting."),
            ({"active": 0}, "The active of the deal Renewal has been set to no."),
        ]
        for after, expected in cases:
            self.assertEqual(records.describe_change("the deal Renewal", deal, after, names), expected)
        answer = records.describe_change("the answers", {"Is {it} up?": "YES"}, {"Is {it} up?": None}, None, lambda prompt: f'The answer to "{prompt}"')
        self.assertEqual(answer, 'The answer to "Is {it} up?" has been removed. It was YES.')

    def test_only_a_code_field_is_shown_without_quotation_marks(self):
        cases = [
            ("city", "NYC", '"NYC"'),  # text in capitals is still text
            ("notes", "OK", '"OK"'),
            ("name", "IBM", '"IBM"'),
            ("stage", "PROSPECT", "PROSPECT"),
            ("status", "ACTIVE", "ACTIVE"),
            ("currency", "USD", "USD"),
            ("", "YES", "YES"),  # an answer or a decision: no column, so a word in capitals is a code
            ("", "Mostly", '"Mostly"'),
        ]
        for column, value, expected in cases:
            self.assertEqual(records.shown(column, value, {}), expected, column)

    def test_a_key_that_is_no_column_gets_no_column_rule(self):
        # Decisions on proposed facts: the keys are fact keys, which may be spelled like a column.
        said = records.describe_change("the proposed facts", {"active": "PROPOSED", "company_id": "PROPOSED"}, {"active": "REJECTED", "company_id": "ACCEPTED"}, None, lambda key: f"The fact {key}")
        self.assertEqual(said, "The fact active has changed from PROPOSED to REJECTED. The fact company_id has changed from PROPOSED to ACCEPTED.")

    def test_every_link_field_has_a_name_to_show(self):
        # A field that names another record must be in LINKS, or a timeline would show its id.
        not_links = {"model_id"}  # a provider's name for a model, not a record of ours
        for name in dir(records):
            if name.endswith("_FIELDS"):
                for column in getattr(records, name):
                    if column.endswith(("_id", "_ids")) and column not in not_links:
                        self.assertIn(column, records.LINKS, f"{name}.{column}")
                    if getattr(records, name)[column] is bool:
                        self.assertIn(column, records.SWITCHES, f"{name}.{column}")

    def test_the_names_of_linked_records_are_read_in_one_batch(self):
        sent: list[tuple[str, tuple[object, ...]]] = []

        class Names:
            def prepare(self, sql: str) -> "Names":
                self.sql = sql
                return self

            def bind(self, *values: object) -> tuple[str, tuple[object, ...]]:
                return (self.sql, values)

            async def batch(self, statements: list[tuple[str, tuple[object, ...]]]) -> list[dict[str, Any]]:
                sent.extend(statements)
                return [{"results": [{"id": value, "name": f"Name of {value}"} for value in values]} for _, values in statements]

        request = core.job_request(SimpleNamespace(DB=Names()), "test")
        before = {"owner_id": "u1", "service_ids": ["s1"], "name": "Renewal"}
        names = asyncio.run(core.link_names(request, before, {"owner_id": "u2", "service_ids": ["s1", "s2"]}))
        self.assertEqual(names, {key: f"Name of {key}" for key in ("u1", "u2", "s1", "s2")})
        self.assertEqual(sorted(sql.split(" FROM ")[1].split(" ")[0] for sql, _ in sent), ["app_user", "service"])
        self.assertEqual(asyncio.run(core.link_names(request, before, {"name": "Other"})), {})  # no link in the change: no read
        self.assertEqual(len(sent), 2)

    def test_a_stage_move_is_decided_where_it_is_written(self):
        # Run on SQLite itself: the move follows what is stored at the moment of the write, not what was read. A stage is
        # a property's, and only that property moves (specs/126-properties/spec.md, decision 4).
        import sqlite3

        link = sqlite3.connect(":memory:")
        link.executescript(
            "CREATE TABLE property (id TEXT, company_id TEXT, domain TEXT, website TEXT, stage TEXT, updated_at TEXT, stage_change_source TEXT, stage_changed_by TEXT, stage_change_reason TEXT);"
            "CREATE TABLE agreement (id TEXT, company_id TEXT, property_id TEXT, status TEXT);"
            "CREATE TABLE activity (id TEXT, company_id TEXT, kind TEXT, body TEXT, created_by TEXT);"
            "INSERT INTO property (id, company_id, domain, stage) VALUES ('p1', 'c1', 'one.com', 'CUSTOMER'), ('p2', 'c2', 'two.com', 'PROSPECT'),"
            " ('p3', 'c3', 'three.com', 'CUSTOMER'), ('p4', 'c3', 'four.com', 'CUSTOMER');"
            # p3 has an active agreement; p4 has none, though its company's other property does.
            "INSERT INTO agreement VALUES ('a1', 'c1', 'p1', 'COMPLETED'), ('a2', 'c3', 'p3', 'ACTIVE');"
        )

        class Real:
            def prepare(self, sql: str) -> "Real":
                self.sql = sql
                return self

            def bind(self, *values: object) -> None:
                link.execute(self.sql, values)

        request = core.job_request(SimpleNamespace(DB=Real()), "scheduler")

        def stage(property_id: str) -> tuple[str, list[str]]:
            entries = [row[0] for row in link.execute("SELECT body FROM activity WHERE company_id = (SELECT company_id FROM property WHERE id = ?)", (property_id,))]
            return link.execute("SELECT stage FROM property WHERE id = ?", (property_id,)).fetchone()[0], entries

        ended = "the last active agreement of the property ended"
        with self.assertLogs(core.logger, "INFO") as logged:
            # No agreement of p1 is active: it becomes a former customer, with one entry.
            stages.property_stage_move(request, "c1", "p1", "CUSTOMER", "FORMER", ended, sure=False)
            # p3 still has an active agreement: nothing moves and nothing is written.
            stages.property_stage_move(request, "c3", "p3", "CUSTOMER", "FORMER", ended, sure=False)
            # p2 was read as a lead but is a prospect by now: it still becomes a customer, and the entry names PROSPECT.
            stages.property_stage_move(request, "c2", "p2", "LEAD", "CUSTOMER", "an agreement became active")
            # A second move of p2 finds it a customer already: no second entry.
            stages.property_stage_move(request, "c2", "p2", "LEAD", "CUSTOMER", "an agreement became active")
        self.assertEqual(stage("p1"), ("FORMER", [f"The stage of the property one.com has changed from CUSTOMER to FORMER, because {ended}."]))
        self.assertEqual(stage("p3"), ("CUSTOMER", []))
        self.assertEqual(stage("p2"), ("CUSTOMER", ["The stage of the property two.com has changed from PROSPECT to CUSTOMER, because an agreement became active."]))
        # The other property's active agreement does not hold p4: its own agreements decide.
        stages.property_stage_move(request, "c3", "p4", "CUSTOMER", "FORMER", ended, sure=False)
        self.assertEqual(stage("p4")[0], "FORMER")
        self.assertEqual(stage("p3")[0], "CUSTOMER")
        self.assertIn("if no other agreement of the property is still active", "".join(logged.output))

    def test_two_questions_with_one_wording_stay_two_answers(self):
        start = core.answer_subject({"q1": "Is it so?", "q2": "Is it so?"})
        said = records.describe_change("the answers", {"q1": "YES", "q2": "NO"}, {"q1": "NO", "q2": "YES"}, None, start)
        self.assertEqual(said, 'The answer to "Is it so?" has changed from YES to NO. The answer to "Is it so?" has changed from NO to YES.')
        self.assertTrue(core.answer_subject({"q1": "Is it so?"}, "Stub")("q1").startswith("With the run by Stub, "))

    def test_odd_input_is_refused_not_an_error(self):
        with self.assertRaises(records.BadBody):
            records.iso_timestamp("9999-12-31T23:59:59-05:00")
        self.assertEqual(records.iso_timestamp("12/01/2026 3pm"), records.iso_timestamp("12/01/2026 3:00 PM"))
        self.assertEqual(records.iso_timestamp("12/01/2026 3 PM"), "2026-12-01T15:00:00Z")
        # Every spelling of a full date with a clock time is taken as stated.
        for spelled in ("12/01/2026 3:00pm", "2026-12-01 3pm", "2026-12-01 3:00 PM", "Dec 1, 2026 3:00pm", "12/01/2026 3:00 PM"):
            self.assertEqual(records.iso_timestamp(spelled), "2026-12-01T15:00:00Z", spelled)
        # A number setting: no more than nine digits, and limits where each unit costs something.
        for key, bad in (("ai.run.stuck_minutes", "9" * 25), ("ai.run.stuck_minutes", "19"), ("import.max_rows", "9" * 5000), ("uptime.sites_per_run", "101"), ("ai.research.max_searches", "21"), ("ai.research.max_searches", "abc")):
            self.assertIsNotNone(records.setting_problem(key, bad), key)
        self.assertIsNone(records.setting_problem("uptime.sites_per_run", "100"))
        self.assertIsNone(records.setting_problem("ai.research.max_searches", "5"))
        # The domain and the address that is fetched read a website the same way.
        self.assertEqual(records.derive_domain("acme.com/a//b"), "acme.com")
        self.assertEqual(records.derive_domain("acme.com?x=//y"), "acme.com")
        self.assertIsNone(records.derive_domain("https:/acme.com"))
        self.assertIsNone(records.derive_domain("localhost"))
        for bad in ("someone@test.example>", "a<b@test.example"):
            self.assertIsNotNone(records.setting_problem("digest.recipient", bad), bad)
        self.assertIsNone(records.setting_problem("digest.recipient", "Some One <someone@test.example>"))

    def test_an_edit_is_guarded_by_the_values_it_read(self):
        class Kept:
            def prepare(self, sql: str) -> "Kept":
                self.sql = sql
                return self

            def bind(self, *values: object) -> tuple[str, tuple[object, ...]]:
                return (self.sql, values)

        before = {"city": "Atlanta", "phone": None, "service_ids": ["s1"], "name": "Acme"}
        sql, values = core.edit_guard(Kept(), "company", "c1", before, {"city": "Boston", "phone": "555", "service_ids": ["s2"]})
        services = "SELECT COUNT(*) FROM company_service WHERE company_id = ?"
        held = f" AND ({services}) = ? AND ({services} AND service_id IN (SELECT value FROM json_each(?))) = ?"
        self.assertEqual(sql, f"SELECT CASE WHEN EXISTS (SELECT 1 FROM company WHERE id = ? AND city IS ? AND phone IS ?{held}) THEN 1 ELSE abs(-9223372036854775808) END")
        self.assertEqual(values, ("c1", "Atlanta", None, "c1", 1, "c1", '["s1"]', 1))  # name does not change
        # With a company, audit puts the guard before the entry; with no guard it gives the entry alone.
        request = core.job_request(SimpleNamespace(DB=Kept()), "test")
        with self.assertLogs(core.logger, "INFO"):
            guarded = asyncio.run(core.audit(request, "the company Acme", "c1", before, {"city": "Boston"}, guard=("company", "c1")))
            plain = asyncio.run(core.audit(request, "the company Acme", "c1", before, {"city": "Boston"}))
        self.assertEqual([statement[0].split(" ")[0] for statement in guarded], ["SELECT", "INSERT"])
        self.assertEqual(len(plain), 1)

    def test_the_guards_fail_in_a_real_database_when_the_record_moved_or_is_gone(self):
        # The statements are run on SQLite itself, the database D1 is: the text of the SQL alone proves nothing.
        import sqlite3

        class Real:
            def __init__(self) -> None:
                self.link = sqlite3.connect(":memory:")
                self.link.executescript(
                    "CREATE TABLE company (id TEXT, city TEXT, phone TEXT, stage TEXT);"
                    "INSERT INTO company VALUES ('c1', 'Atlanta', NULL, 'LEAD');"
                    "CREATE TABLE contact (id TEXT, company_id TEXT, is_primary INTEGER);"
                    "INSERT INTO contact VALUES ('p1', 'c1', 1), ('p2', 'c1', 0);"
                    "CREATE TABLE ai_run_fact (id TEXT, decision TEXT);"
                    "INSERT INTO ai_run_fact VALUES ('f1', 'PROPOSED'), ('f2', 'ACCEPTED');"
                )

            def prepare(self, sql: str) -> "Real":
                self.sql = sql
                return self

            def bind(self, *values: object) -> str | None:
                """None when the statement passes, or what the database says when it fails."""
                try:
                    self.link.execute(self.sql, values).fetchall()
                    return None
                except sqlite3.Error as e:
                    return str(e)

        real = Real()
        read = {"city": "Atlanta", "phone": None, "stage": "LEAD"}
        self.assertIsNone(core.edit_guard(real, "company", "c1", read, {"city": "Boston", "phone": "555"}))  # as read, with a NULL
        self.assertIn(core.MOVED, core.edit_guard(real, "company", "c1", {**read, "city": "Macon"}, {"city": "Boston"}) or "")  # changed since
        self.assertIn(core.MOVED, core.edit_guard(real, "company", "c9", read, {"city": "Boston"}) or "")  # deleted since
        self.assertIsNone(core.edit_guard(real, "company", "c1", read, {"stage": "PROSPECT"}))
        # The company's other primary contact is still the one that was read, or it is not.
        self.assertIsNone(real.prepare(api.PRIMARY_STILL).bind("c1", "p2", "p1"))
        self.assertIn(core.MOVED, real.prepare(api.PRIMARY_STILL).bind("c1", "p2", None) or "")
        self.assertIsNone(real.prepare(api.PRIMARY_STILL).bind("c1", "p1", None))  # none other than p1 itself
        # Every fact that is decided is still proposed, or nothing is written.
        self.assertIsNone(core.still_proposed(real, ["f1"]))
        self.assertIn(core.MOVED, core.still_proposed(real, ["f1", "f2"]) or "")

    def test_an_edit_whose_record_moved_is_read_again(self):
        request = core.job_request(SimpleNamespace(DB=None), "test")
        calls: list[int] = []

        async def edit(request: api.Request, moved: int) -> api.Response:
            calls.append(1)
            if len(calls) <= moved:
                # What a handler does when its batch fails: it asks failed, which sees the guard's error.
                return core.failed(request, "update_company", RuntimeError("D1_ERROR: integer overflow: SQLITE_ERROR"))
            return api.JSONResponse({"ok": True})

        with self.assertLogs(core.logger, "INFO") as logged:
            answer = asyncio.run(core.reread(edit)(request=request, moved=2))
        self.assertEqual((answer.status_code, len(calls)), (200, 3))  # read again twice, then stored
        self.assertEqual("".join(logged.output).count("carmen_edit_again"), 2)
        calls.clear()
        with self.assertLogs(core.logger, "INFO"):
            answer = asyncio.run(core.reread(edit)(request=request, moved=9))
        self.assertEqual((answer.status_code, len(calls)), (409, core.EDIT_TRIES))
        # Any other failure is answered as before, and nothing is tried again.
        with self.assertLogs(core.logger, "ERROR"):
            self.assertEqual(core.failed(request, "update_company", RuntimeError("the database is away")).status_code, 500)

    def test_every_edit_with_a_timeline_entry_is_read_again(self):
        guarded = {"update_criterion", "start_uptime", "update_company", "update_contact", "update_activity", "update_task", "update_fact", "update_deal", "update_agreement", "rate_run", "decide_facts"}
        for name in guarded:
            module = runs if name in ("rate_run", "decide_facts") else uptime if name == "start_uptime" else api
            handler = getattr(module, name)
            self.assertTrue(hasattr(handler, "__wrapped__"), name)  # it carries reread
            self.assertTrue(hasattr(handler, "action"), name)  # and still its action

    def test_today_is_the_date_in_the_time_zone(self):
        late = datetime.datetime(2026, 11, 24, 3, 30, tzinfo=datetime.UTC)  # 22:30 on the 23rd in New York
        self.assertEqual(records.local_date("America/New_York", late), ("2026-11-23", "America/New_York"))
        self.assertEqual(records.local_date("Asia/Tokyo", late), ("2026-11-24", "Asia/Tokyo"))
        self.assertEqual(records.local_date("UTC", late), ("2026-11-24", "UTC"))
        for zone in (None, "", "Not/AZone", "../etc/passwd"):
            self.assertEqual(records.local_date(zone, late), ("2026-11-24", "UTC"), repr(zone))

    def test_a_list_of_ids(self):
        self.assertIsNone(records.id_list({}, "service_ids"))
        self.assertEqual(records.id_list({"service_ids": []}, "service_ids"), [])
        self.assertEqual(records.id_list({"service_ids": ["b", "a", "b"]}, "service_ids"), ["a", "b"])
        for bad in ("a", None, [1], ["a", ""], {"a": 1}):
            with self.assertRaises(records.BadBody, msg=repr(bad)):
                records.id_list({"service_ids": bad}, "service_ids")

    def test_file_names(self):
        names = {
            "Signed MSA.pdf": "Signed MSA.pdf",
            "../../etc/passwd": "passwd",
            "C:\\Users\\ed\\contract.docx": "contract.docx",
            " spaced.txt ": "spaced.txt",
            "tab\tname.txt": "tabname.txt",
            "": "document",
            None: "document",
            "dir/": "document",
        }
        for given, expected in names.items():
            self.assertEqual(records.file_name_of(given), expected, repr(given))
        self.assertEqual(len(records.file_name_of("x" * 400)), 255)

    def test_download_header(self):
        self.assertEqual(records.download_header("smoke.txt"), "attachment; filename=\"smoke.txt\"; filename*=UTF-8''smoke.txt")
        accented = records.download_header("Signed MSA \u00e9 \"final\".txt")
        self.assertEqual(accented, "attachment; filename=\"Signed MSA _ _final_.txt\"; filename*=UTF-8''Signed%20MSA%20%C3%A9%20%22final%22.txt")
        self.assertNotIn("\n", records.download_header("a\nb"))

    def test_database_errors_map_to_statuses(self):
        cases = {
            "D1_ERROR: UNIQUE constraint failed: company.domain: SQLITE_CONSTRAINT": 409,
            "D1_ERROR: FOREIGN KEY constraint failed: SQLITE_CONSTRAINT": 400,
            "D1_ERROR: NOT NULL constraint failed: company.stage: SQLITE_CONSTRAINT": 400,
            "D1_ERROR: SRT violation: company.stage not in COMPANY_STAGE": 400,
            "D1_ERROR: no such table: company": 500,
        }
        for text, status in cases.items():
            self.assertEqual(core.db_status(Exception(text)), status, text)
        self.assertEqual(core.db_status(records.BadBody("x")), 400)


class Cors(unittest.TestCase):
    def test_only_a_listed_origin_gets_headers(self):
        allowed = "http://localhost:3000, https://app.example.invalid"
        for origin in ("http://localhost:3000", "https://app.example.invalid"):
            headers = core.cors_headers(origin, allowed)
            self.assertEqual(headers["Access-Control-Allow-Origin"], origin)
            self.assertEqual(headers["Access-Control-Allow-Credentials"], "true")
        for origin in (None, "", "http://localhost:3001", "https://evil.invalid", "localhost:3000", "*", "null"):
            self.assertEqual(core.cors_headers(origin, allowed), {}, repr(origin))

    def test_no_allowed_origins_means_no_headers(self):
        for allowed in (None, "", " "):
            self.assertEqual(core.cors_headers("http://localhost:3000", allowed), {}, repr(allowed))


class Config(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / "wrangler.jsonc").read_text()
        self.config = json.loads(self.text)

    def test_dev_user_is_never_in_the_config(self):
        self.assertNotIn("DEV_USER_EMAIL", self.text)

    def test_both_environments_can_tell_which_version_answers(self):
        for environment in (self.config, self.config["env"]["preview"]):
            self.assertEqual(environment["version_metadata"], {"binding": "CF_VERSION_METADATA"})

    def test_preview_never_shares_data_with_production(self):
        preview = self.config["env"]["preview"]
        self.assertNotEqual(preview["d1_databases"][0]["database_id"], self.config["d1_databases"][0]["database_id"])
        # No bucket of the preview is a bucket of production, whichever binding names it.
        self.assertEqual({bucket["bucket_name"] for bucket in preview["r2_buckets"]} & {bucket["bucket_name"] for bucket in self.config["r2_buckets"]}, set())
        self.assertNotEqual(preview["queues"]["producers"][0]["queue"], self.config["queues"]["producers"][0]["queue"])
        # A missing key under env.preview is inherited from production, so each of these is looked at itself.
        # The preview has a route of its own: with none it would take production's address.
        self.assertEqual(len(preview["routes"]), 1)
        self.assertNotEqual(preview["routes"][0]["pattern"], self.config["routes"][0]["pattern"])
        # The preview works as production does (specs/074-prev-like-prod/spec.md): no variable may make it behave
        # otherwise. These differ only in what names the environment, who may test it, and what the pipeline may say.
        production, own = self.config["vars"], preview["vars"]
        differ = {name for name in {*production, *own} if production.get(name) != own.get(name)}
        allowed = {"EMAIL_FROM", "EMAIL_SUBJECT_PREFIX", "SERVICE_TOKENS_ARE_ADMIN", "PIPELINE_MARK", "ACCESS_AUD", "ALLOWED_ORIGINS"}
        self.assertEqual(differ - allowed, set())
        self.assertEqual((own["EMAIL_SUBJECT_PREFIX"], own["PIPELINE_MARK"]), ("PREV", "ALLOW"))
        for only_preview in ("EMAIL_SUBJECT_PREFIX", "SERVICE_TOKENS_ARE_ADMIN", "PIPELINE_MARK"):
            self.assertNotIn(only_preview, self.config["vars"])
        for environment in (self.config, preview):
            self.assertEqual(environment["d1_databases"][0]["binding"], "DB")
            # Documents and logos are apart (specs/102-company-logo/spec.md). The scripts read the documents' bucket first.
            self.assertEqual([bucket["binding"] for bucket in environment["r2_buckets"]], ["DOCS", "LOGOS"])
            self.assertEqual(len({bucket["bucket_name"] for bucket in environment["r2_buckets"]}), 2)
            # All data is stored in the United States (constitution, principle XII): a bucket binding names the
            # jurisdiction. A database's is not in this file; tools/migrate.py refuses one outside it.
            for held in environment["r2_buckets"]:
                self.assertEqual(held.get("jurisdiction"), "us", held["bucket_name"])
            self.assertEqual(environment["queues"]["producers"][0]["binding"], "RUNS")
            # The provider keys are bound in both, so that an adapter can be tried on the preview first.
            self.assertEqual([secret["binding"] for secret in environment["secrets_store_secrets"]], ["CLAUDE_API_KEY", "TYPESAFE_API_KEY"])
            # Workers AI is an account-wide service: the binding is the same in both.
            self.assertEqual(environment["ai"], {"binding": "AI"})
            self.assertEqual(environment["browser"], {"binding": "BROWSER"})
            # The prompt files are packaged with the Worker.
            self.assertIn("prompts/*.md", environment["rules"][0]["globs"])
            # Each Worker consumes its own queue, one run at a time, with one more delivery after a crash.
            consumer = environment["queues"]["consumers"][0]
            self.assertEqual(consumer["queue"], environment["queues"]["producers"][0]["queue"])
            self.assertEqual((consumer["max_batch_size"], consumer["max_retries"]), (1, 1))

    def test_no_secret_value_is_in_the_config(self):
        # A binding names a secret; it never holds one. An Anthropic key starts with sk-ant.
        self.assertNotIn("sk-ant", self.text.lower())
        for environment in (self.config, self.config["env"]["preview"]):
            for secret in environment["secrets_store_secrets"]:
                self.assertEqual(set(secret), {"binding", "store_id", "secret_name"})

    def test_the_smoke_test_calls_no_paid_model(self):
        smoke = (ROOT / "deploy-prev.sh").read_text()
        self.assertIn('select(.provider == "STUB")', smoke)
        for provider in ("CLAUDE", "WORKERS_AI", "TYPESAFE"):
            self.assertNotIn(provider, smoke)

    def test_production_allows_no_other_origin(self):
        self.assertEqual(self.config["vars"]["ALLOWED_ORIGINS"], "")
        self.assertNotIn("*", self.config["env"]["preview"]["vars"]["ALLOWED_ORIGINS"])

    def test_service_tokens_are_admin_on_preview_only(self):
        self.assertNotIn("SERVICE_TOKENS_ARE_ADMIN", self.config["vars"])
        for name, env in self.config["env"].items():
            if name != "preview":
                self.assertNotIn("SERVICE_TOKENS_ARE_ADMIN", env.get("vars", {}), name)


class PrimaryContactSentenceTest(unittest.TestCase):
    def test_a_change_names_the_company_and_both_contacts(self):
        self.assertEqual(
            records.primary_change("XYZ", "Ann Margaret", "Bob Smithers"),
            "The primary contact for XYZ has changed from Ann Margaret to Bob Smithers.",
        )

    def test_a_first_primary_contact_and_a_removed_one_have_their_own_sentences(self):
        self.assertEqual(records.primary_change("XYZ", None, "Bob Smithers"), "The primary contact for XYZ is now Bob Smithers.")
        self.assertEqual(records.primary_change("XYZ", "Ann Margaret", None), "Ann Margaret is no longer the primary contact for XYZ.")

    def test_a_company_with_no_name_is_this_company(self):
        self.assertEqual(records.primary_change(None, None, "Bob"), "The primary contact for this company is now Bob.")


class SettingDigitsTest(unittest.TestCase):
    def test_a_whole_number_is_written_in_the_digits_0_to_9(self):
        self.assertIsNone(records.setting_problem("proposal.reuse_minutes", "30"))
        # A superscript two, Arabic-Indic digits, and full-width digits: each is refused, and none raises.
        for value in (chr(0xB2), chr(0x663) + chr(0x660), chr(0xFF13) + chr(0xFF10)):
            self.assertIsNotNone(records.setting_problem("proposal.reuse_minutes", value), ascii(value))


class TrailingDotTest(unittest.TestCase):
    def test_a_host_written_with_a_dot_at_its_end_is_the_same_domain(self):
        for website in ("acme.com.", "https://www.Acme.com./about", "ACME.COM.:443"):
            self.assertEqual(records.derive_domain(website), "acme.com", website)

    def test_a_shared_site_with_a_dot_at_its_end_still_gives_no_domain(self):
        self.assertIsNone(records.derive_domain("https://www.facebook.com./joes-plumbing", SHARED))


class PipelineTest(unittest.TestCase):
    """The preview pays and sends as production does, so the smoke test must say that it is the pipeline."""

    def test_the_smoke_test_marks_every_agreement_and_every_scheduler_run(self):
        text = (pathlib.Path(__file__).resolve().parent.parent / "deploy-prev.sh").read_text().replace("\\\n", " ")
        commands = [line for line in text.split("\n") if not line.lstrip().startswith("#")]
        creating = [line for line in commands if '"${BASE}/agreements"' in line and "-d " in line and "expect 201" in line]
        self.assertEqual(len(creating), 4)
        self.assertEqual([line for line in creating if "pipeline_test" not in line], [])
        running = [line for line in commands if "${BASE}/scheduler/run" in line]
        self.assertTrue(running)
        self.assertEqual([line for line in running if "scheduler/run?pipeline=true" not in line], [])

    def test_the_smoke_test_does_not_ask_which_scheduler_run_did_the_work(self):
        # The preview's hourly run can do the smoke test's work first (specs/076-smoke-scheduler-race/spec.md).
        # It can only lower the counts of the test's own run, so a count of 0 is all a step may expect.
        text = (pathlib.Path(__file__).resolve().parent.parent / "deploy-prev.sh").read_text()
        commands = "\n".join(line for line in text.split("\n") if not line.lstrip().startswith("#"))
        counts = "|".join(name for name, field in contract.SchedulerRun.model_fields.items() if field.annotation is int)
        self.assertEqual(re.findall(rf'\.(?:{counts})\b|"(?:{counts})":(?!0)', commands), [])

    def test_every_query_parameter_and_testing_field_is_explained_in_the_api_document(self):
        document = api.app.openapi()
        bare = [
            f"{method} {path} {parameter['name']}"
            for path, operations in document["paths"].items()
            for method, operation in operations.items()
            for parameter in operation.get("parameters", [])
            if parameter["in"] == "query" and not parameter.get("description")
        ]
        self.assertEqual(bare, [])
        schemas = document["components"]["schemas"]
        for name in ("StartRunsBody", "ResearchAndScoreBody", "AnswerIn"):
            self.assertEqual([field for field, own in schemas[name]["properties"].items() if not own.get("description")], [], name)
        for option in ("`apply` false", "`test=true`", "`run_id`", "`fresh=true`", "`digest_now=true`", "`pipeline=true`"):
            self.assertIn(option, document["info"]["description"], option)
        self.assertIn("Testing without surprises", api.app.openapi()["info"]["description"])


class Bounds(unittest.TestCase):
    """Input from a caller is bounded (specs/077-audit5-classes/spec.md)."""

    def test_every_whole_number_in_an_address_has_an_upper_bound(self):
        found: list[str] = []
        paths: dict[str, dict[str, dict[str, Any]]] = api.app.openapi()["paths"]
        for path, operations in paths.items():
            for method, operation in operations.items():
                for parameter in cast(list[dict[str, Any]], operation.get("parameters", [])):
                    if parameter["schema"].get("type") == "integer" and "maximum" not in parameter["schema"]:
                        found.append(f"{method} {path} {parameter['name']}")
        self.assertEqual(found, [])

    def test_a_number_out_of_range_and_a_hostile_configuration_are_refused(self):
        fields = records.AGREEMENT_FIELDS
        for body in ({"term_months": 100000}, {"term_months": 0}, {"renewal_notice_days": 10**7}, {"renewal_notice_days": -1}, {"amount_cents": 10**20}):
            with self.assertRaises(records.BadBody, msg=str(body)):
                records.clean(body, fields)
        self.assertEqual(records.clean({"term_months": 12, "renewal_notice_days": 0}, fields), {"term_months": 12, "renewal_notice_days": 0})
        self.assertIsNotNone(records.setting_problem("renewal.default_notice_days", "10000000"))
        for text in ("[" * 100000, '{"yes_at": 1' + "0" * 400 + "}"):
            self.assertFalse(scoring.valid_config("YES_NO", text))

    def test_an_address_with_another_address_in_its_query_is_still_read(self):
        website = "acme.com/?ref=https://x.example"
        self.assertEqual(records.derive_domain(website), "acme.com")
        self.assertIsNotNone(pages.site_url(website))

    def test_an_error_page_that_is_no_json_keeps_its_status(self):
        class Reply:
            def __init__(self, status: int) -> None:
                self.status = status

            async def json(self) -> object:
                raise ValueError("<html>")

        with self.assertLogs("carmen", level="ERROR"):
            self.assertEqual(asyncio.run(ai.read_reply(Reply(429), "e", "Claude")), (429, {}))
            with self.assertRaises(ai.RunError):
                asyncio.run(ai.read_reply(Reply(200), "e", "Claude"))


class EveryDoor(unittest.TestCase):
    """Input is bounded at every door (specs/078-audit6-patterns/spec.md)."""

    def test_every_text_field_has_a_length_limit(self):
        found: dict[str, dict[str, type]] = {name: cast("dict[str, type]", fields) for name, fields in vars(records).items() if name.endswith("_FIELDS") and isinstance(fields, dict)}
        self.assertTrue(found)
        for name, fields in found.items():
            for field, kind in fields.items():
                if kind is str:
                    with self.assertRaises(records.BadBody, msg=f"{name}.{field}"):
                        records.clean({field: "1" * (records.MOST_TEXT + 1)}, {field: str})

    def test_a_date_stays_where_date_arithmetic_works(self):
        for text in ("9999-06-30", "0001-01-01", "3000-01-01"):
            with self.assertRaises(records.BadBody):
                records.iso_date(text)

    def test_an_import_row_meets_the_same_bounds(self):
        mapping = {"Company": "company.name", "Staff": "company.employee_count"}
        for cells in (["Acme", "99999999999999999999"], ["Acme", "5", "acme.com"], ["x" * 100_001, "5"]):
            with self.assertRaises(records.BadBody):
                imports.row_values(["Company", "Staff"], cells, mapping, {})
        self.assertEqual(imports.row_values(["Company", "Staff"], ["Acme", "5", " "], mapping, {})[0]["employee_count"], 5)

    def test_the_contract_names_a_conflict_for_every_write_and_a_large_upload(self):
        paths = api.app.openapi()["paths"]
        missing = [f"{method} {path}" for path, operations in paths.items() for method, operation in operations.items() if method in ("patch", "put") and "409" not in operation["responses"]]
        self.assertEqual(missing, [])
        self.assertTrue(any("413" in operation["responses"] for operations in paths.values() for operation in operations.values()))


if __name__ == "__main__":
    unittest.main()