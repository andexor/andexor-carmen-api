# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins
"""Handlers run from end to end on SQLite with the real schema (specs/066-audit4-writes/spec.md).

A write that decides from an earlier read is tested with a change that arrives between the read and
the write: Database.between runs just before the next batch, as another request would.
"""

import asyncio
import json
import pathlib
import sqlite3
import sys
import unittest
import unittest.mock
from collections.abc import Callable
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import app as api  # noqa: E402
import gen_models  # noqa: E402


class Statement:
    def __init__(self, database: "Database", sql: str, values: tuple[object, ...] = ()) -> None:
        self.database, self.sql, self.values = database, sql, values

    def bind(self, *values: object) -> "Statement":
        return Statement(self.database, self.sql, values)

    def rows(self) -> dict[str, Any]:
        cursor = self.database.link.execute(self.sql, self.values)
        names = [column[0] for column in cursor.description or ()]
        return {"results": [dict(zip(names, row)) for row in cursor.fetchall()]}

    async def first(self) -> dict[str, Any] | None:
        found = (await self.all())["results"]
        return found[0] if found else None

    async def all(self) -> dict[str, Any]:
        found = self.rows()
        self.database.link.commit()
        return found

    run = all


class Database:
    """Stands in for D1: a batch is one transaction, and a failed statement undoes all of it."""

    def __init__(self) -> None:
        self.link: sqlite3.Connection = gen_models.database(gen_models.migrations())
        self.link.execute("PRAGMA foreign_keys = ON")
        self.link.commit()
        self.between: Callable[[], object] | None = None

    def prepare(self, sql: str) -> Statement:
        return Statement(self, sql)

    async def batch(self, statements: list[Statement]) -> list[dict[str, Any]]:
        if self.between:
            between, self.between = self.between, None
            between()
            self.link.commit()
        try:
            found = [statement.rows() for statement in statements]
            self.link.commit()
            return found
        except sqlite3.Error as e:
            self.link.rollback()
            raise RuntimeError(f"D1_ERROR: {e}") from e


class Handlers(unittest.TestCase):
    def setUp(self) -> None:
        self.database = Database()
        self.put("INSERT INTO app_user (id, email, display_name, role) VALUES ('u1', 'ann@test.example', 'Ann', 'ADMIN'), ('u2', 'bob@test.example', 'Bob', 'MEMBER')")
        self.put("INSERT INTO company (id, name, stage) VALUES ('c1', 'Acme', 'LEAD'), ('c2', 'Beta', 'LEAD')")
        api.logger.disabled = True  # every change writes its log line; the lines are not what is tested here
        self.addCleanup(lambda: setattr(api.logger, "disabled", False))

    def put(self, sql: str, *values: object) -> None:
        self.database.link.execute(sql, values)
        self.database.link.commit()

    def get(self, sql: str, *values: object) -> list[Any]:
        return [row[0] for row in self.database.link.execute(sql, values).fetchall()]

    def later(self, sql: str) -> None:
        """What another request does between this one's read and its write."""
        self.database.between = lambda: self.database.link.execute(sql)

    def call(self, handler: Callable[..., Any], user: str = "u1", **given: Any) -> tuple[int, Any]:
        identity = {"id": user, "role": "ADMIN" if user == "u1" else "MEMBER", "machine": False}
        scope = {"type": "http", "env": type("Env", (), {"DB": self.database})(), "state": {"identity": identity, "request_id": "test"}}
        answer = asyncio.run(handler(request=api.Request(scope), **given))
        return answer.status_code, json.loads(answer.body) if answer.body else None

    def entries(self, company: str = "c1") -> list[str]:
        return self.get("SELECT body FROM activity WHERE company_id = ? ORDER BY rowid", company)

    # ---- Owners ----

    def test_a_member_cannot_take_over_a_record_and_then_delete_it(self):
        self.put("INSERT INTO deal (id, company_id, name, owner_id) VALUES ('d1', 'c1', 'Renewal', 'u1')")
        self.put("INSERT INTO task (id, company_id, title, owner_id) VALUES ('t1', 'c1', 'Call', 'u1')")
        self.put("INSERT INTO agreement (id, company_id, type, owner_id) VALUES ('a1', 'c1', 'MSA', 'u1')")
        self.assertEqual(self.call(api.update_deal, "u2", deal_id="d1", body={"owner_id": "u2"})[0], 403)
        self.assertEqual(self.call(api.update_task, "u2", task_id="t1", body={"owner_id": "u2"})[0], 403)
        self.assertEqual(self.call(api.update_agreement, "u2", agreement_id="a1", body={"owner_id": "u2"})[0], 403)
        self.assertEqual(self.call(api.delete_deal, "u2", deal_id="d1")[0], 403)
        self.assertEqual(self.call(api.update_deal, "u2", deal_id="d1", body={"notes": "seen"})[0], 200)  # any other edit is a member's to make
        self.assertEqual(self.call(api.update_task, "u1", task_id="t1", body={"owner_id": "u2"})[0], 200)  # the owner hands it over

    # ---- Tasks ----

    def test_a_task_needs_a_company_and_keeps_it(self):
        self.put("INSERT INTO deal (id, company_id, name) VALUES ('d1', 'c1', 'Renewal')")
        self.assertEqual(self.call(api.create_task, body={"title": "Call"})[0], 400)
        status, task = self.call(api.create_task, body={"title": "Call", "deal_id": "d1"})
        self.assertEqual((status, task["company_id"]), (201, "c1"))  # the deal gives the company
        self.assertEqual(self.call(api.update_task, task_id=task["id"], body={"company_id": "c2"})[0], 400)
        self.assertEqual(self.call(api.update_task, task_id=task["id"], body={"company_id": "c2", "deal_id": None})[0], 400)
        self.assertEqual(self.call(api.update_task, task_id=task["id"], body={"company_id": None, "deal_id": None})[0], 400)
        self.assertEqual(self.get("SELECT company_id FROM task WHERE id = ?", task["id"]), ["c1"])

    def test_a_task_from_before_the_rule_is_given_its_company_with_an_entry_there(self):
        self.put("INSERT INTO task (id, title) VALUES ('t0', 'Old')")
        self.assertEqual(self.call(api.update_task, task_id="t0", body={"company_id": "c2"})[0], 200)
        self.assertEqual(self.entries("c2"), ["The company of the task Old has been set to Beta."])

    # ---- Stages ----

    def test_an_agreement_made_active_makes_a_customer_also_when_the_other_one_just_ended(self):
        self.put("UPDATE company SET stage = 'CUSTOMER' WHERE id = 'c1'")
        fields = "(id, company_id, type, status, renewal_policy, end_basis, end_date)"
        rest = "'ONE_TIME', 'SIGNED_CONTRACT', '2030-01-01'"
        self.put(f"INSERT INTO agreement {fields} VALUES ('y', 'c1', 'MSA', 'ACTIVE', {rest}), ('x', 'c1', 'SOW', 'DRAFT', {rest})")
        # Between the read (a customer) and the write, the other agreement ends and the company becomes FORMER.
        self.database.between = lambda: self.database.link.executescript("UPDATE agreement SET status = 'TERMINATED' WHERE id = 'y'; UPDATE company SET stage = 'FORMER' WHERE id = 'c1';")
        self.assertEqual(self.call(api.update_agreement, agreement_id="x", body={"status": "ACTIVE"})[0], 200)
        self.assertEqual(self.get("SELECT stage FROM company WHERE id = 'c1'"), ["CUSTOMER"])
        self.assertIn("The stage of this company has changed from FORMER to CUSTOMER, because an agreement became active.", self.entries())

    def test_a_customer_gets_no_stage_entry_from_one_more_active_agreement(self):
        self.put("UPDATE company SET stage = 'CUSTOMER' WHERE id = 'c1'")
        body = {"company_id": "c1", "type": "SOW", "status": "ACTIVE", "renewal_policy": "ONE_TIME", "end_basis": "SIGNED_CONTRACT", "end_date": "2030-01-01"}
        self.assertEqual(self.call(api.create_agreement, body=body)[0], 201)
        self.assertEqual(self.entries(), [])

    def test_a_first_deal_writes_its_stage_entry_only_when_the_stage_moved(self):
        self.assertEqual(self.call(api.create_deal, body={"company_id": "c1", "name": "First"})[0], 201)
        self.assertEqual(self.entries(), ["The stage of this company has changed from LEAD to PROSPECT, because a deal was created."])
        # Another deal got there in the same moment: this one read LEAD, but the company is a prospect already.
        self.later("UPDATE company SET stage = 'PROSPECT' WHERE id = 'c2'")
        self.assertEqual(self.call(api.create_deal, body={"company_id": "c2", "name": "Second"})[0], 201)
        self.assertEqual(self.entries("c2"), [])

    # ---- Deletes and the archive ----

    def test_an_agreement_that_became_active_in_between_is_not_deleted(self):
        self.put("INSERT INTO agreement (id, company_id, type, status, renewal_policy, end_date) VALUES ('x', 'c1', 'SOW', 'DRAFT', 'ONE_TIME', '2030-01-01')")
        self.later("UPDATE agreement SET status = 'ACTIVE' WHERE id = 'x'")
        self.assertEqual(self.call(api.delete_agreement, agreement_id="x")[0], 409)
        self.assertEqual((self.get("SELECT status FROM agreement WHERE id = 'x'"), self.entries()), (["ACTIVE"], []))

    def test_a_record_deleted_in_between_is_answered_404_and_recorded_once(self):
        self.put("INSERT INTO task (id, company_id, title) VALUES ('t1', 'c1', 'Call')")
        self.put("INSERT INTO contact (id, company_id, name) VALUES ('p1', 'c1', 'Ann')")
        self.later("DELETE FROM task WHERE id = 't1'")
        self.assertEqual(self.call(api.delete_task, task_id="t1")[0], 404)
        self.assertEqual(self.entries(), [])  # the other request wrote the entry; this one writes none
        self.assertEqual(self.call(api.delete_contact, contact_id="p1")[0], 204)
        self.assertEqual(self.call(api.delete_contact, contact_id="p1")[0], 404)
        self.assertEqual(len(self.entries()), 1)

    def test_two_archive_calls_leave_one_entry(self):
        self.later("UPDATE company SET archived_at = '2026-11-29T00:00:00Z' WHERE id = 'c1'")
        status, company = self.call(api.archive_company, company_id="c1")
        self.assertEqual((status, company["archived_at"]), (200, "2026-11-29T00:00:00Z"))  # read again: already archived
        self.assertEqual(self.entries(), [])

    # ---- The primary contact ----

    def test_a_new_primary_contact_names_the_contact_it_really_replaced(self):
        # Ann becomes the primary contact between the read (no primary contact) and the write.
        self.later("INSERT INTO contact (id, company_id, name, is_primary) VALUES ('p1', 'c1', 'Ann', 1)")
        self.assertEqual(self.call(api.create_contact, company_id="c1", body={"name": "Bob", "is_primary": True})[0], 201)
        self.assertEqual(self.entries(), ["The primary contact for Acme has changed from Ann to Bob."])
        self.assertEqual(self.get("SELECT name FROM contact WHERE company_id = 'c1' AND is_primary = 1"), ["Bob"])
        self.assertEqual(self.get("SELECT COUNT(*) FROM contact WHERE name = 'Bob'"), [1])

    # ---- Renewals ----

    def renewing(self) -> None:
        fields = "(id, company_id, type, title, status, renewal_policy, end_date, term_months)"
        self.put(f"INSERT INTO agreement {fields} VALUES ('a1', 'c1', 'MSA', 'Hosting', 'ACTIVE', 'APPROVAL', '2027-01-31', 6)")
        self.put("INSERT INTO task (id, company_id, agreement_id, title) VALUES ('t1', 'c1', 'a1', 'Renewal: Hosting'), ('t2', 'c1', 'a1', 'Send the invoice')")

    def test_an_approved_renewal_closes_its_task_and_says_so_once(self):
        self.renewing()
        status, agreement = self.call(api.approve_renewal, agreement_id="a1", body={"end_date": "2027-01-31"})
        self.assertEqual((status, agreement["end_date"], agreement["renewal_day"]), (200, "2027-07-31", 31))
        self.assertEqual(self.entries(), ["The renewal of the agreement Hosting has been approved for 6 months. The end date has changed from 2027-01-31 to 2027-07-31. The renewal task was closed."])
        self.assertEqual(self.get("SELECT status FROM task ORDER BY id"), ["DONE", "OPEN"])  # only the alert's task
        # The same approval again is for a date the agreement no longer has.
        self.assertEqual(self.call(api.approve_renewal, agreement_id="a1", body={"end_date": "2027-01-31"})[0], 409)
        self.assertEqual(self.call(api.approve_renewal, agreement_id="a1", body={})[0], 400)
        self.assertEqual(len(self.entries()), 1)

    def test_a_renewal_that_lost_to_another_change_leaves_its_task_open(self):
        self.renewing()
        self.later("UPDATE agreement SET status = 'TERMINATED' WHERE id = 'a1'")
        self.assertEqual(self.call(api.approve_renewal, agreement_id="a1", body={"end_date": "2027-01-31"})[0], 409)
        self.assertEqual((self.get("SELECT status FROM task WHERE id = 't1'"), self.entries()), (["OPEN"], []))

    # ---- AI runs ----

    def test_deciding_many_facts_binds_one_value_for_all_of_them(self):
        guard = api.still_proposed(self.database, [f"f{number}" for number in range(150)])
        self.assertEqual(len(guard.values), 2)  # D1 takes at most 100 bound values in a statement
        self.put("INSERT INTO ai_run (id, company_id, kind, ai_model_id) SELECT 'r1', 'c1', 'RESEARCH', id FROM ai_model LIMIT 1")
        self.put("INSERT INTO ai_run_fact (id, ai_run_id, key, value) VALUES ('f1', 'r1', 'k', 'v'), ('f2', 'r1', 'k2', 'v')")
        self.assertEqual(api.still_proposed(self.database, ["f1", "f2"]).rows()["results"][0].popitem()[1], 1)
        with self.assertRaisesRegex(sqlite3.Error, api.MOVED):
            api.still_proposed(self.database, ["f1", "f2", "f3"]).rows()

    def test_a_run_that_was_failed_while_it_worked_stores_nothing(self):
        runs = "SELECT ?, 'c1', 'RESEARCH', id, 'QUEUED' FROM ai_model WHERE provider = 'STUB' AND can_research = 1 LIMIT 1"
        for run in ("r1", "r2"):
            self.put(f"INSERT INTO ai_run (id, company_id, kind, ai_model_id, status) {runs}", run)
        env = type("Env", (), {"DB": self.database})()
        self.assertTrue(asyncio.run(api.process_run(env, "r1")))
        self.assertEqual(self.get("SELECT status FROM ai_run WHERE id = 'r1'"), ["SUCCEEDED"])
        stored = self.get("SELECT COUNT(*) FROM ai_run_fact WHERE ai_run_id = 'r1'")[0]
        self.assertGreater(stored, 0)
        # The second run is failed by another delivery just before it stores its result.
        self.later("UPDATE ai_run SET status = 'FAILED' WHERE id = 'r2'")
        self.assertTrue(asyncio.run(api.process_run(env, "r2")))
        self.assertEqual(self.get("SELECT status FROM ai_run WHERE id = 'r2'"), ["FAILED"])
        self.assertEqual(self.get("SELECT COUNT(*) FROM ai_run_fact WHERE ai_run_id = 'r2'"), [0])
        self.assertEqual(len([body for body in self.entries() if "finished" in body]), 1)  # the first run's alone

    def test_a_research_run_does_not_propose_a_fact_that_only_the_checker_measures(self):
        self.put("INSERT INTO ai_run (id, company_id, kind, ai_model_id, status) SELECT 'r1', 'c1', 'RESEARCH', id, 'QUEUED' FROM ai_model WHERE provider = 'STUB' AND can_research = 1 LIMIT 1")
        said = [{"key": "uptime_percent", "value": "99.9"}, {"key": "employee_count", "value": "12"}]
        with unittest.mock.patch.object(api.ai, "clean_facts", return_value=said):
            self.assertTrue(asyncio.run(api.process_run(type("Env", (), {"DB": self.database})(), "r1")))
        self.assertEqual(self.get("SELECT key FROM ai_run_fact WHERE ai_run_id = 'r1'"), ["employee_count"])

    def test_the_fact_names_in_use_are_listed_through_the_index(self):
        known = self.get("SELECT key FROM enrichment_key WHERE active = 1 ORDER BY sort_order IS NULL, sort_order, key")
        self.assertEqual(self.get(api.FACT_KEYS), known)  # no fact yet: the well-known keys alone
        for number, key in enumerate(("zeta", "alpha", known[0], "alpha", "zeta", "mid")):
            self.put("INSERT INTO enrichment_fact (id, company_id, key, value) VALUES (?, 'c1', ?, 'v')", f"f{number}", key)
        status, body = self.call(api.list_fact_keys)
        self.assertEqual((status, [item["key"] for item in body["items"]]), (200, [*known, "alpha", "mid", "zeta"]))  # each once, after the known ones
        # The same names as the query it replaces, and found through the index, not by reading every fact.
        old = "SELECT DISTINCT key FROM enrichment_fact WHERE key NOT IN (SELECT key FROM enrichment_key) ORDER BY key"
        self.assertEqual(self.get(api.FACT_KEYS)[len(known) :], self.get(old))
        plan = " ".join(str(row) for row in self.database.link.execute(f"EXPLAIN QUERY PLAN {api.FACT_KEYS}").fetchall())
        self.assertIn("enrichment_fact_key_idx", plan)
        self.assertNotIn("SCAN enrichment_fact", plan)

    # ---- Import undo ----

    def test_undo_of_an_import_keeps_a_company_that_got_a_contact_or_a_fact_later(self):
        self.put("INSERT INTO import_batch (id, source, file_name) VALUES ('i1', 'CSV', 'leads.csv')")
        at = "'2026-11-01T10:00:00Z'"
        for company in ("k1", "k2", "k3", "k4"):
            self.put(f"INSERT INTO company (id, name, stage, import_batch_id, created_at, updated_at) VALUES (?, ?, 'LEAD', 'i1', {at}, {at})", company, company)
        # k1: only what the file brought. k2: a contact added an hour later. k3: a fact added by a person. k4: a fact from another service.
        self.put(f"INSERT INTO contact (id, company_id, name, created_at) VALUES ('p1', 'k1', 'From the file', {at}), ('p2', 'k2', 'Added later', '2026-11-01T11:00:00Z')")
        self.put("INSERT INTO enrichment_fact (id, company_id, key, value, source) VALUES ('f1', 'k1', 'founded', '1999', 'CSV'), ('f3', 'k3', 'founded', '1999', 'MANUAL'), ('f4', 'k4', 'founded', '1999', 'API')")
        self.assertEqual(self.get(f"SELECT id FROM company WHERE {api.UNTOUCHED} ORDER BY id", "i1"), ["k1"])

    # ---- The scheduler ----

    def alerts(self, date: str) -> list[Any]:
        return self.get(api.ALERTS_DUE, 30, date, 30, date, 30, api.DIGEST_ROWS)

    def test_a_renewed_term_gets_its_own_alert_also_when_the_notice_is_longer_than_the_term(self):
        fields = "(id, company_id, type, title, status, renewal_policy, end_date, term_months, renewal_notice_days)"
        self.put(f"INSERT INTO agreement {fields} VALUES ('a1', 'c1', 'MSA', 'Hosting', 'ACTIVE', 'APPROVAL', '2027-02-15', 1, 60)")
        self.assertEqual(self.alerts("2027-01-15"), ["a1"])
        subject, _ = api.notify.render("renewal", heading="Renewal", title="Hosting", company="Acme", end_date="2027-02-15", notice_date="2026-12-17", what_happens="x")
        self.put("INSERT INTO notification (id, kind, recipient, subject, body, agreement_id, status, created_at) VALUES ('n1', 'RENEWAL_ALERT', 'r', ?, 'b', 'a1', 'SENT', '2027-01-15T12:00:00Z')", f"PREV: {subject}")
        self.assertEqual(self.alerts("2027-01-16"), [])  # this end date has its alert
        # The renewal is approved: the new term ends a month later, and its notice date lies before the first alert.
        self.put("UPDATE agreement SET end_date = '2027-03-15' WHERE id = 'a1'")
        self.assertEqual(self.alerts("2027-01-16"), ["a1"])

    def test_the_same_message_is_recorded_once_and_an_alert_for_another_end_date_is_another_message(self):
        class Stub:
            status = "STUBBED"

            async def send(self, env: Any, recipient: str, subject: str, body: str) -> str | None:
                return None

        env = type("Env", (), {"DB": self.database})()
        send: Callable[[str], Any] = lambda subject: asyncio.run(api.notification(env, Stub(), "RENEWAL_ALERT", "Ann <ann@test.example>", subject, "b", None, "2020-01-01"))  # noqa: E731
        self.assertIsNotNone(send("Renewal: Hosting ends 2027-02-15"))
        self.assertIsNone(send("Renewal: Hosting ends 2027-02-15"))
        self.assertIsNotNone(send("Renewal: Hosting ends 2027-03-15"))

    def test_the_scheduler_counts_only_the_agreements_it_ended(self):
        self.put("UPDATE company SET stage = 'CUSTOMER'")
        fields = "(id, company_id, type, status, renewal_policy, end_date, term_months)"
        self.put(f"INSERT INTO agreement {fields} VALUES ('a1', 'c1', 'MSA', 'ACTIVE', 'APPROVAL', '2026-11-01', 6), ('a2', 'c2', 'MSA', 'ACTIVE', 'APPROVAL', '2026-11-01', 6)")
        self.later("UPDATE agreement SET end_date = '2027-05-01' WHERE id = 'a2'")  # its renewal is approved in between
        counts = asyncio.run(api.end_agreements(type("Env", (), {"DB": self.database})(), "2026-11-29"))
        self.assertEqual(counts, {"COMPLETED": 0, "EXPIRED": 1})
        self.assertEqual(self.get("SELECT status FROM agreement ORDER BY id"), ["EXPIRED", "ACTIVE"])
        self.assertEqual(self.get("SELECT stage FROM company ORDER BY id"), ["FORMER", "CUSTOMER"])

    def test_a_number_setting_is_its_digits_or_the_fallback(self):
        for stored, least, wanted in (("45", 0, 45), ("0", 0, 0), ("0", 1, 7), ("", 0, 7), (None, 0, 7), ("-3", 0, 7), ("4.5", 0, 7), ("\u00b2", 0, 7), ("1" * 10, 0, 7), ("19", 20, 7)):
            self.assertEqual(api.whole_setting(stored, 7, least), wanted, repr(stored))


if __name__ == "__main__":
    unittest.main()
