# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins
"""Handlers run from end to end on SQLite with the real schema (specs/066-audit4-writes/spec.md).

A write that decides from an earlier read is tested with a change that arrives between the read and
the write: Database.between runs just before the next batch, as another request would.
"""

import asyncio
import json
import logging
import pathlib
import re
import sqlite3
import sys
import unittest
from unittest.mock import patch
import uuid
from datetime import date
import unittest.mock
from collections.abc import Callable
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import app as api  # noqa: E402
import budget  # noqa: E402
import core  # noqa: E402
import csv_import  # noqa: E402
import auto_runs  # noqa: E402
import imports  # noqa: E402
import logos  # noqa: E402
import notes  # noqa: E402
import outbox  # noqa: E402
import pending  # noqa: E402
import preferences  # noqa: E402
import found_sites  # noqa: E402
import ownership  # noqa: E402
import properties  # noqa: E402
import proposals  # noqa: E402
import questions  # noqa: E402
import reports  # noqa: E402
import runs  # noqa: E402
import scheduler  # noqa: E402
import scores  # noqa: E402
import scoring  # noqa: E402
import screens  # noqa: E402
import screening  # noqa: E402
import stages  # noqa: E402
import uptime  # noqa: E402
import gen_models  # noqa: E402
import models  # noqa: E402
import records  # noqa: E402
import pages  # noqa: E402
import notify  # noqa: E402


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
        self.link: sqlite3.Connection = gen_models.database(gen_models.migrations(), triggers=True)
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
            if not self.link.in_transaction:
                self.link.execute("BEGIN")  # one transaction from the first statement, as in D1, so a PRAGMA in it holds
            found = [statement.rows() for statement in statements]
            self.link.commit()
            return found
        except sqlite3.Error as e:
            self.link.rollback()
            raise RuntimeError(f"D1_ERROR: {e}") from e


RETIRED = ("05", "10", "11", "12", "13", "14")  # the ends of the ids that migration 0036 retires


def model_uuid(end: str) -> str:
    return f"00000000-0000-4000-8000-0000000000{end}"


class ModelCatalog(unittest.TestCase):
    """The models as the migrations leave them (specs/072-add-ai-models/spec.md)."""

    def rows(self, database: Database, sql: str) -> list[Any]:
        return asyncio.run(database.prepare(sql).all())["results"]

    def test_a_job_may_try_every_model_and_scoring_prefers_the_models_that_only_score(self):
        database = Database()
        sonnet, gpt, glm = "claude-sonnet-5-6", "@cf/openai/gpt-oss-120b", "@cf/zai-org/glm-5.3"
        llama, haiku, deepseek = "@cf/meta/llama-3.3-70b-instruct-fp8-fast", "claude-haiku-5-5", "@cf/deepseek-ai/deepseek-v4.1-flash-1017"
        for capability, expected in (
            ("can_research", [sonnet, gpt, glm, llama, haiku, deepseek]),
            ("can_score", ["jev-1.16.0", sonnet, gpt, glm, haiku, deepseek]),  # Jev before the default, which also researches
        ):
            found = asyncio.run(runs.scoring_order(database, model_uuid("01"), capability))
            self.assertEqual([model["model_id"] for model in found], expected, capability)
        self.assertEqual(self.rows(database, "SELECT * FROM setting WHERE key = 'proposal.max_tries'"), [])

    def test_research_leaves_time_for_scoring(self):
        self.assertGreaterEqual(proposals.SCORING_SECONDS, proposals.SHORTEST_TRY)
        self.assertGreater(proposals.JOB_SECONDS - proposals.SCORING_SECONDS, proposals.SHORTEST_TRY)

    def test_the_models_that_are_left_can_run_and_have_a_list_price(self):
        rows = self.rows(Database(), "SELECT * FROM ai_model ORDER BY sort_order")
        self.assertEqual(
            [row["model_id"] for row in rows],
            ["claude-sonnet-5-6", "@cf/openai/gpt-oss-120b", "@cf/zai-org/glm-5.3", "@cf/meta/llama-3.3-70b-instruct-fp8-fast", "jev-1.16.0", "claude-haiku-5-5", "@cf/deepseek-ai/deepseek-v4.1-flash-1017", "stub"],
        )
        for row in rows:
            self.assertIsNone(api.ai.model_problem(row), row["model_id"])
            if row["provider"] != "STUB":
                self.assertIsNotNone(row["input_usd_per_mtok"], row["model_id"])
                self.assertIsNotNone(row["output_usd_per_mtok"], row["model_id"])
        self.assertEqual([row["model_id"] for row in rows if row["can_research"] and not row["can_score"]], ["@cf/meta/llama-3.3-70b-instruct-fp8-fast"])
        self.assertEqual(set(api.ai.WORKERS_AI_CONTEXT), {row["model_id"] for row in rows if row["provider"] == "WORKERS_AI"})

    def test_the_list_prices_are_plain_dollars_for_one_million_tokens(self):
        prices = {row["label"]: (row["input_usd_per_mtok"], row["output_usd_per_mtok"]) for row in self.rows(Database(), "SELECT * FROM ai_model WHERE provider != 'STUB'")}
        self.assertEqual(
            prices,
            {"Claude": (2, 10), "gpt-oss-120b": (0.35, 0.75), "GLM-5.3": (1.4, 4.4), "Llama 3.3 70B": (0.293, 2.253),
             "Jev": (0.0462, 0), "Claude Haiku 5.5": (0.1, 0.5), "DeepSeek V4.1 Flash": (0.3, 1.2)},
        )

    def test_a_retired_model_with_a_run_is_kept_disabled_and_its_run_is_kept(self):
        every = gen_models.migrations()
        at = next(index for index, path in enumerate(every) if "0036_" in str(path))
        link = gen_models.database(every[:at])
        link.execute("PRAGMA foreign_keys = ON")
        link.execute("INSERT INTO app_user (id, email, display_name, role) VALUES ('u1', 'a@example.com', 'A', 'ADMIN')")
        link.execute("INSERT INTO company (id, name) VALUES ('c1', 'Acme')")
        link.execute("INSERT INTO ai_run (id, company_id, kind, ai_model_id, status) VALUES ('r1', 'c1', 'SCORING', ?, 'SUCCEEDED')", (model_uuid("13"),))
        link.execute("UPDATE setting SET value = ? WHERE key = 'ai.default_scoring_model'", (model_uuid("14"),))
        link.executescript(pathlib.Path(every[at]).read_text())
        marks = ", ".join("?" * len(RETIRED))
        left = link.execute(f"SELECT id, active FROM ai_model WHERE id IN ({marks})", [model_uuid(end) for end in RETIRED]).fetchall()
        self.assertEqual([tuple(row) for row in left], [(model_uuid("13"), 0)])
        self.assertEqual(link.execute("SELECT COUNT(*) FROM ai_run").fetchone()[0], 1)
        self.assertEqual(link.execute("SELECT value FROM setting WHERE key = 'ai.default_scoring_model'").fetchone()[0], model_uuid("01"))


FILL_PRIMARY = """
INSERT INTO property (id, company_id, website, domain, kind, stage, is_primary, ownership)
SELECT 'p-' || c.id, c.id, 'https://' || c.id || '.com', c.id || '.com', 'OWN_DOMAIN', 'LEAD', 1, 'CONFIRMED'
FROM company c WHERE NOT EXISTS (SELECT 1 FROM property WHERE company_id = c.id AND is_primary = 1)
"""


class Harness(unittest.TestCase):
    """One database with a company and its users, and the ways to call a handler on it."""

    def setUp(self) -> None:
        self.database = Database()
        self.addCleanup(self.database.link.close)
        self.put("INSERT INTO app_user (id, email, display_name, role) VALUES ('u1', 'ann@test.example', 'Ann', 'ADMIN'), ('u2', 'bob@test.example', 'Bob', 'MEMBER')")
        self.put("INSERT INTO company (id, name) VALUES ('c1', 'Acme'), ('c2', 'Beta')")
        # A new property is researched and scored by Carmen itself. Not in these tests: AutoRuns turns it on.
        self.put("UPDATE setting SET value = 'OFF' WHERE key = 'auto_run.switch'")
        self.sent: list[Any] = []  # what was put on the queue
        self.worker: Any = type("Env", (), {"DB": self.database, "RUNS": type("Queue", (), {"send": self.send})()})()
        core.logger.disabled = True  # every change writes its log line; the lines are not what is tested here
        self.addCleanup(lambda: setattr(core.logger, "disabled", False))

    def stage(self, company: str, stage: str, domain: str | None = None) -> str:
        """Move a company's primary property to a stage by plain SQL, and give it a domain when one is named; the company
        shows the combined stage of its properties (specs/126-properties/spec.md). Answers the property's id."""
        found = self.primary(company)
        self.put("UPDATE property SET stage = ? WHERE id = ?", stage, found)
        if domain:
            self.put("UPDATE property SET domain = ?, website = ? WHERE id = ?", domain, f"https://{domain}", found)
        return found

    def primary(self, company: str) -> str:
        """The company's primary property, which every company has (specs/126-properties/spec.md). Answers its id."""
        return self.get("SELECT id FROM property WHERE company_id = ? AND is_primary = 1", company)[0]

    def no_website(self, company: str) -> None:
        """Make the company's primary property the property with no website (specs/126-properties/spec.md, decision 28)."""
        self.put("UPDATE property SET website = NULL, domain = NULL, kind = 'NO_WEBSITE' WHERE company_id = ? AND is_primary = 1", company)

    def put(self, sql: str, *values: object) -> None:
        self.database.link.execute(sql, values)
        if re.match(r"\s*INSERT( OR \w+)? INTO company\b", sql, re.IGNORECASE):
            # Every company has a primary property (specs/126-properties/spec.md), which the API writes with it. A test
            # that makes a company by SQL gets one here: p-<company>, a LEAD at <company>.com.
            self.database.link.execute(FILL_PRIMARY)
        self.database.link.commit()

    def get(self, sql: str, *values: object) -> list[Any]:
        return [row[0] for row in self.database.link.execute(sql, values).fetchall()]

    def later(self, sql: str) -> None:
        """What another request does between this one's read and its write."""
        self.database.between = lambda: self.database.link.execute(sql)

    async def send(self, message: Any) -> None:
        self.sent.append(message)

    def call(self, handler: Callable[..., Any], user: str | None = "u1", **given: Any) -> tuple[int, Any]:
        identity: dict[str, Any] = {"id": user, "role": "ADMIN" if user == "u1" else "MEMBER", "machine": False}
        if user and (row := self.database.link.execute("SELECT email, display_name FROM app_user WHERE id = ?", (user,)).fetchone()):
            identity.update(email=row[0], display_name=row[1])  # as core.resolve_identity answers a person
        scope = {"type": "http", "env": self.worker, "state": {"identity": identity, "request_id": "test"}}
        answer = asyncio.run(handler(request=api.Request(scope), **given))
        return answer.status_code, json.loads(answer.body) if answer.body else None

    def entries(self, company: str = "c1") -> list[str]:
        return self.get("SELECT body FROM activity WHERE company_id = ? ORDER BY rowid", company)

    # ---- Owners ----


class Handlers(Harness):
    def test_a_finished_import_is_never_listed_as_in_progress(self):
        self.put("INSERT INTO import_batch (id, source, row_count, created_count) VALUES ('s1', 'CSV', 2, 2), ('s2', 'CSV', 2, 1), ('s3', 'CSV', 2, 0)")
        # As the code from before the column finishes an import: the mark alone.
        self.put("UPDATE import_batch SET finished_at = '2020-01-01T00:00:00Z' WHERE id IN ('s1', 's2')")
        listed = self.call(csv_import.list_imports, limit=50, cursor=0)[1]["items"]
        self.assertEqual({row["id"]: row["status"] for row in listed}, {"s1": "DONE", "s2": "FAILED", "s3": "RUNNING"})

    def test_the_import_list_is_paged_newest_first(self):
        self.put("INSERT INTO import_batch (id, source, created_at) VALUES ('i1', 'CSV', '2020-01-01T00:00:00Z'), ('i2', 'CSV', '2021-01-01T00:00:00Z')")
        status, first = self.call(csv_import.list_imports, limit=1, cursor=0)
        self.assertEqual((status, [row["id"] for row in first["items"]], first["next_cursor"]), (200, ["i2"], "1"))
        second = self.call(csv_import.list_imports, limit=1, cursor=1)[1]
        self.assertEqual(([row["id"] for row in second["items"]], second["next_cursor"]), (["i1"], None))

    def findings(self) -> None:
        """Two scoring runs of one model, for two companies: a strong answer, the same weakly left out, a fact, and a number."""
        model = model_uuid("01")
        yes, other, number = self.get("SELECT id FROM rubric_criterion WHERE answer_type = 'YES_NO' ORDER BY id LIMIT 2") + self.get("SELECT id FROM rubric_criterion WHERE answer_type = 'NUMBER' LIMIT 1")
        for run, company, day in (("r1", "c1", "2020-01-01"), ("r2", "c2", "2021-01-01")):
            self.put("INSERT INTO ai_run (id, property_id, kind, ai_model_id, status, created_at, run_trigger) VALUES (?, 'p-' || ?, 'SCORING', ?, 'SUCCEEDED', ?, 'MANUAL')", run, company, model, f"{day}T12:00:00Z")
        answer = "INSERT INTO ai_run_answer (ai_run_id, criterion_id, value, points, basis, rationale) VALUES (?, ?, ?, 1, ?, ?)"
        self.put(answer, "r1", yes, "YES", "STRONG", "Acme says so.")
        self.put(answer, "r2", yes, "YES", "STRONG", "Beta says so.")
        self.put(answer, "r1", other, "YES", "FACT", "From a fact.")
        self.put(answer, "r1", number, "37", "NOT_RATED", "They list 37 people.")
        self.put("INSERT INTO ai_run_unknown (ai_run_id, criterion_id, note, reason, leaning) VALUES ('r2', ?, 'Little to go on.', 'WEAK_EVIDENCE', 'NO')", other)

    def report(self, **given: Any) -> list[Any]:
        asked: dict[str, Any] = dict.fromkeys(("ai_model_id", "criterion_id", "finding", "since", "until"))
        status, body = self.call(reports.model_report, **{**asked, **given})
        self.assertEqual(status, 200)
        return body["items"]

    def test_the_model_report_counts_findings_and_names_no_company(self):
        self.findings()
        rows = self.report()
        self.assertEqual(
            sorted((row["finding"], row["counted"], str(row["answer"]), row["findings"], row["companies"]) for row in rows),
            [("NOT_RATED", True, "None", 1, 1), ("STRONG", True, "YES", 2, 2), ("WEAK", False, "NO", 1, 1)],
        )
        for word in ("Acme", "Beta", "says so", "37", "c1", "r1"):
            self.assertNotIn(f'"{word}', json.dumps(rows))

    def test_the_model_report_filters_by_kind_and_day(self):
        self.findings()
        self.assertEqual([row["finding"] for row in self.report(finding="WEAK")], ["WEAK"])
        self.assertEqual([row["findings"] for row in self.report(finding="STRONG", since=date(2021, 1, 1))], [1])
        self.assertEqual([row["findings"] for row in self.report(finding="STRONG", until=date(2020, 1, 1))], [1])
        self.assertEqual(self.report(ai_model_id=model_uuid("02")), [])

    def detail(self, **given: Any) -> dict[str, Any]:
        asked: dict[str, Any] = dict.fromkeys(("ai_model_id", "criterion_id", "finding", "since", "until"))
        sent: dict[str, Any] = {**asked, "limit": 50, "cursor": 0, **given}
        status, body = self.call(reports.model_findings, **sent)
        self.assertEqual(status, 200)
        return body

    def test_a_finding_keeps_its_words_without_what_points_to_the_company(self):
        self.findings()
        self.put("UPDATE company SET name = 'Acme Roofing, LLC', city = 'Marietta' WHERE id = 'c1'")
        self.put("UPDATE property SET domain = 'acme.example', website = 'https://acme.example' WHERE company_id = 'c1' AND is_primary = 1")
        self.put("INSERT INTO contact (id, company_id, name) VALUES ('p1', 'c1', 'May Quill')")
        self.put("INSERT INTO enrichment_fact (id, property_id, key, value) VALUES ('f1', 'p-c1', 'current_provider_name', 'Pixel Barn'), ('f2', 'p-c1', 'cms', 'WordPress')")
        said = "ACME ROOFING of Marietta (acme.example, (770) 555-0100, boss@other.org) may use WordPress by Pixel Barn; ask Quill."
        self.put("UPDATE ai_run_answer SET rationale = ?, question = 'Does Acme Roofing have a site?' WHERE ai_run_id = 'r1' AND basis = 'STRONG'", said)
        found = self.detail(finding="STRONG", until=date(2020, 1, 1))["items"][0]
        self.assertEqual(found["explanation"], "[removed] of [removed] ([removed], [removed], [removed]) may use WordPress by [removed]; ask [removed].")
        self.assertEqual(found["question_asked"], "Does [removed] have a site?")
        self.assertNotIn("company_id", found)

    def test_the_value_of_a_key_that_is_not_free_text_stays_in_an_explanation(self):
        self.findings()
        keys = self.get("SELECT key FROM enrichment_key WHERE value_type != 'TEXT' ORDER BY key")
        words = [f"word{number}x" for number in range(len(keys))]
        for number, (key, word) in enumerate(zip(keys, words)):
            self.put("INSERT INTO enrichment_fact (id, property_id, key, value, source) VALUES (?, 'p-c1', ?, ?, 'API')", f"w{number}", key, word)
        self.put("UPDATE ai_run_answer SET rationale = ? WHERE ai_run_id = 'r1' AND basis = 'STRONG'", " ".join(words))
        self.assertEqual(self.detail(finding="STRONG", until=date(2020, 1, 1))["items"][0]["explanation"], " ".join(words))

    def test_findings_are_paged_newest_first_and_a_number_has_no_answer(self):
        self.findings()
        first = self.detail(limit=1)
        self.assertEqual((first["items"][0]["run_date"], first["next_cursor"]), ("2021-01-01", "1"))
        self.assertEqual([row["answer"] for row in self.detail(finding="NOT_RATED")["items"]], [None])

    def test_no_explanation_is_given_when_the_words_to_remove_cannot_be_read(self):
        self.findings()
        with unittest.mock.patch.object(reports, "IDENTIFIERS", "SELECT nothing"):
            status, body = self.call(reports.model_findings, ai_model_id=None, criterion_id=None, finding=None, since=None, until=None, limit=50, cursor=0)
        self.assertGreaterEqual(status, 500)
        self.assertNotIn("items", body)

    def test_every_cut_list_says_how_many_rows_it_has_in_all(self):
        self.put("INSERT INTO import_batch (id, source) VALUES ('i1', 'CSV'), ('i2', 'CSV'), ('i3', 'CSV')")
        for cursor, shown in ((0, 2), (2, 1), (4, 0)):
            body = self.call(csv_import.list_imports, limit=2, cursor=cursor)[1]
            self.assertEqual((len(body["items"]), body["total"]), (shown, 3))
        self.put("UPDATE company SET recommendation = 'MAYBE'")
        today = self.call(api.today, limit=1, cursor=1)[1]
        self.assertEqual((len(today["top_leads"]), today["totals"]["top_leads"], today["totals"]["runs_in_progress"]), (1, 2, 0))

    def test_a_company_search_names_the_contacts_that_matched(self):
        self.put("INSERT INTO contact (id, company_id, name, email) VALUES ('p1', 'c1', 'Zoe Ray', 'zoe@one.example'), ('p2', 'c1', 'Abe Ray', NULL), ('p3', 'c1', 'Other', NULL)")

        def found(q: str | None) -> dict[str, list[str]]:
            status, answer = self.call(api.list_companies, archived=False, q=q, stage=["LEAD"], sort="name", limit=50, cursor=0)
            self.assertEqual(status, 200)
            return {row["id"]: [one["id"] for one in row["matched_contacts"]] for row in answer["items"]}

        self.assertEqual(found("ray"), {"c1": ["p2", "p1"]})
        self.assertEqual(found("acme"), {"c1": []})
        self.assertEqual(found(None), {"c1": [], "c2": []})

    def test_a_company_search_finds_a_phone_number_however_it_is_written(self):
        self.put("UPDATE company SET phone = '(555) 201-7788' WHERE id = 'c1'")
        self.put("INSERT INTO contact (id, company_id, name, phone) VALUES ('p1', 'c2', 'Zoe', '+1 555.301.9900'), ('p2', 'c2', 'Abe', NULL)")

        def found(q: str) -> dict[str, list[str]]:
            status, answer = self.call(api.list_companies, archived=False, q=q, stage=["LEAD"], sort="name", limit=50, cursor=0)
            self.assertEqual(status, 200)
            return {row["id"]: [one["id"] for one in row["matched_contacts"]] for row in answer["items"]}

        self.assertEqual(found("555.201.7788"), {"c1": []})
        self.assertEqual(found("+1 (555) 201-7788"), {"c1": []})
        self.assertEqual(found("301 9900"), {"c2": ["p1"]})
        self.assertEqual(found("5553019900"), {"c2": ["p1"]})
        self.assertEqual(found("(-)"), {})
        self.assertEqual(found("77"), {})
        self.assertEqual(found("call 5552017788"), {})

    def test_view_preferences_are_merged_and_each_persons_own(self):
        def save(user: Any, view: str, body: dict[str, Any]) -> tuple[int, Any]:
            return self.call(preferences.update_preference, user=user, view=view, body=body)

        self.assertEqual(save("u1", "companies", {"stage": "LEAD", "sort": "fit"})[0], 200)
        self.assertEqual(save("u1", "companies", {"sort": "need", "stage": None})[1]["settings"], {"sort": "need"})
        self.assertEqual(save(None, "companies", {"sort": "name"})[0], 200)
        self.assertEqual(save(None, "companies", {"layout": "grid"})[1]["settings"], {"sort": "name", "layout": "grid"})
        self.assertEqual([row["settings"] for row in self.call(preferences.list_preferences)[1]["items"]], [{"sort": "need"}])
        self.assertEqual(save("u1", "No Such View", {})[0], 400)
        self.assertEqual(save("u1", "companies", {"x": "y" * 5000})[0], 400)
        for number in range(preferences.MAX_VIEWS - 1):
            self.assertEqual(save("u1", f"v{number}", {})[0], 200)
        self.assertEqual(save("u1", "one-too-many", {})[0], 400)
        self.assertEqual(save("u1", "companies", {"sort": "fit"})[0], 200)

    def test_a_deal_entered_its_stage_when_it_last_moved_or_was_made(self):
        self.put("INSERT INTO deal (id, property_id, name, created_at) VALUES ('d1', 'p-c1', 'One', '2020-01-01T00:00:00Z')")
        self.assertEqual(self.call(api.get_deal, deal_id="d1")[1]["stage_entered_at"], "2020-01-01T00:00:00Z")
        self.put("INSERT INTO activity (id, company_id, deal_id, kind, created_at) VALUES ('a1', 'c1', 'd1', 'STAGE_CHANGE', '2021-01-01T00:00:00Z'), ('a2', 'c1', 'd1', 'CALL', '2022-01-01T00:00:00Z')")
        self.assertEqual(self.call(api.get_deal, deal_id="d1")[1]["stage_entered_at"], "2021-01-01T00:00:00Z")
        status, moved = self.call(api.update_deal, deal_id="d1", body={"stage": "MEETING"})
        self.assertEqual(status, 200)
        self.assertGreater(moved["stage_entered_at"], "2021-01-01T00:00:00Z")

    def test_the_company_list_filters_by_a_needed_service_at_the_threshold(self):
        self.put("INSERT INTO service (id, name, category) VALUES ('x-web', 'Web', 'TECHNICAL')")
        self.put("INSERT INTO company_service (company_id, service_id, need_score) VALUES ('c1', 'x-web', 60), ('c2', 'x-web', 59)")

        def found(service: str) -> list[str]:
            status, answer = self.call(api.list_companies, archived=False, need_service_id=[service], sort="name", limit=50, cursor=0)
            self.assertEqual(status, 200)
            return [row["id"] for row in answer["items"]]

        self.assertEqual(found("x-web"), ["c1"])
        self.assertEqual(found("no-such-service"), [])
        self.put("UPDATE setting SET value = '50' WHERE key = 'score.reach_out.min_need'")
        self.assertEqual(found("x-web"), ["c1", "c2"])

    def test_the_company_list_names_the_next_task_and_the_last_activity(self):
        self.put("INSERT INTO task (id, company_id, title, due_date, status, completed_at) VALUES ('t1', 'c1', 'Later', '2030-02-01', 'OPEN', NULL), ('t2', 'c1', 'Sooner', '2030-01-01', 'OPEN', NULL), ('t3', 'c1', 'Done', '2020-01-01', 'DONE', '2020-01-02T00:00:00Z')")
        self.put("INSERT INTO activity (id, company_id, kind, occurred_at) VALUES ('a1', 'c1', 'CALL', '2020-01-01T00:00:00Z'), ('a2', 'c1', 'CALL', '2021-01-01T00:00:00Z'), ('a3', 'c1', 'SYSTEM', '2022-01-01T00:00:00Z'), ('a4', 'c1', 'MEETING', '2999-01-01T00:00:00Z')")
        status, answer = self.call(api.list_companies, archived=False, sort="name", limit=50, cursor=0)
        self.assertEqual(status, 200)
        found = {row["id"]: (row["next_task"], row["last_activity_at"]) for row in answer["items"]}
        self.assertEqual(found["c1"], ({"id": "t2", "title": "Sooner", "due_date": "2030-01-01"}, "2022-01-01T00:00:00Z"))
        self.assertEqual(found["c2"], (None, None))

    def test_a_top_lead_names_its_lead_service_with_its_need(self):
        self.put("UPDATE company SET recommendation = 'MAYBE' WHERE id IN ('c1', 'c2')")
        self.put("INSERT INTO service (id, name, category, offered) VALUES ('x-low', 'Low', 'TECHNICAL', 1), ('x-high', 'High', 'TECHNICAL', 1), ('x-off', 'Off', 'TECHNICAL', 0)")
        self.put("INSERT INTO company_service (company_id, service_id, need_score) VALUES ('c1', 'x-low', 20), ('c1', 'x-high', 80), ('c1', 'x-off', 99)")
        # The lead service, which the scores chose, also where another service has a higher Need (specs/110-service-scores/spec.md).
        self.put("UPDATE company SET lead_service_id = 'x-low' WHERE id = 'c1'")
        status, answer = self.call(api.today, limit=50, cursor=0)
        self.assertEqual(status, 200)
        found = {lead["id"]: lead["need_service"] for lead in answer["top_leads"]}
        self.assertEqual(found, {"c1": {"service_id": "x-low", "name": "Low", "need_score": 20}, "c2": None})

    def test_the_user_list_holds_every_user_also_an_inactive_one(self):
        self.put("UPDATE app_user SET active = 0 WHERE id = 'u2'")
        self.put("UPDATE app_user SET display_name = 'Zed' WHERE id = 'u1'")
        self.put("INSERT INTO app_user (id, email) VALUES ('u3', 'abe@test.example')")
        self.put("INSERT INTO app_user (id, email, display_name) VALUES ('u4', 'cy@test.example', 'amy')")
        status, body = self.call(api.list_users)
        # By name without regard to case, and a user with no name last.
        self.assertEqual((status, [(u["display_name"], u["active"]) for u in body["items"]]), (200, [("amy", 1), ("Bob", 0), ("Zed", 1), (None, 1)]))

    def test_a_member_cannot_take_over_a_record_and_then_delete_it(self):
        self.put("INSERT INTO deal (id, property_id, name, owner_id) VALUES ('d1', 'p-c1', 'Renewal', 'u1')")
        self.put("INSERT INTO task (id, company_id, title, owner_id) VALUES ('t1', 'c1', 'Call', 'u1')")
        self.put("INSERT INTO agreement (id, property_id, type, owner_id) VALUES ('a1', 'p-c1', 'MSA', 'u1')")
        self.assertEqual(self.call(api.update_deal, "u2", deal_id="d1", body={"owner_id": "u2"})[0], 403)
        self.assertEqual(self.call(api.update_task, "u2", task_id="t1", body={"owner_id": "u2"})[0], 403)
        self.assertEqual(self.call(api.update_agreement, "u2", agreement_id="a1", body={"owner_id": "u2"})[0], 403)
        self.assertEqual(self.call(api.delete_deal, "u2", deal_id="d1")[0], 403)
        self.assertEqual(self.call(api.update_deal, "u2", deal_id="d1", body={"notes": "seen"})[0], 200)  # any other edit is a member's to make
        self.assertEqual(self.call(api.update_task, "u1", task_id="t1", body={"owner_id": "u2"})[0], 200)  # the owner hands it over

    # ---- Tasks ----

    def test_a_task_needs_a_company_and_keeps_it(self):
        self.put("INSERT INTO deal (id, property_id, name) VALUES ('d1', 'p-c1', 'Renewal')")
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
        self.stage("c1", "CUSTOMER")
        fields = "(id, property_id, type, status, renewal_policy, end_basis, end_date)"
        rest = "'ONE_TIME', 'SIGNED_CONTRACT', '2030-01-01'"
        self.put(f"INSERT INTO agreement {fields} VALUES ('y', 'p-c1', 'MSA', 'ACTIVE', {rest}), ('x', 'p-c1', 'SOW', 'DRAFT', {rest})")
        # Between the read (a customer) and the write, the other agreement ends and the property becomes FORMER.
        self.database.between = lambda: self.database.link.executescript("UPDATE agreement SET status = 'TERMINATED' WHERE id = 'y'; UPDATE property SET stage = 'FORMER' WHERE id = 'p-c1';")
        self.assertEqual(self.call(api.update_agreement, agreement_id="x", body={"status": "ACTIVE"})[0], 200)
        self.assertEqual(self.get("SELECT stage FROM property WHERE id = 'p-c1'"), ["CUSTOMER"])
        self.assertIn("The stage of the property c1.com has changed from FORMER to CUSTOMER, because an agreement became active.", self.entries())

    def test_a_customer_gets_no_stage_entry_from_one_more_active_agreement(self):
        self.stage("c1", "CUSTOMER")
        body = {"company_id": "c1", "type": "SOW", "status": "ACTIVE", "renewal_policy": "ONE_TIME", "end_basis": "SIGNED_CONTRACT", "end_date": "2030-01-01"}
        self.assertEqual(self.call(api.create_agreement, body=body)[0], 201)
        self.assertEqual(self.entries(), [])

    def test_a_first_deal_writes_its_stage_entry_only_when_the_stage_moved(self):
        self.stage("c1", "LEAD")
        self.stage("c2", "LEAD")
        self.assertEqual(self.call(api.create_deal, body={"company_id": "c1", "name": "First"})[0], 201)
        self.assertEqual(self.entries(), ["The stage of the property c1.com has changed from LEAD to PROSPECT, because a deal was created."])
        self.assertEqual(self.get("SELECT property_id FROM deal WHERE property_id IN (SELECT id FROM property WHERE company_id = 'c1')"), ["p-c1"])  # the company's only property
        # Another deal got there in the same moment: this one read LEAD, but the property is a prospect already.
        self.later("UPDATE property SET stage = 'PROSPECT' WHERE id = 'p-c2'")
        self.assertEqual(self.call(api.create_deal, body={"company_id": "c2", "name": "Second"})[0], 201)
        self.assertEqual(self.entries("c2"), [])

    def test_a_deal_moves_its_own_property_and_names_one_when_the_company_has_several(self):
        # specs/126-properties/spec.md, decisions 4 and 11.
        self.stage("c1", "LEAD")
        self.put("INSERT INTO property (id, company_id, website, domain, kind, stage, ownership) VALUES ('shop', 'c1', 'https://shop.c1.com', 'shop.c1.com', 'OWN_SUBDOMAIN', 'LEAD', 'CONFIRMED')")
        status, _ = self.call(api.create_deal, body={"company_id": "c1", "name": "Which"})
        self.assertEqual(status, 400)  # several properties and none named
        self.assertEqual(self.call(api.create_deal, body={"company_id": "c1", "name": "Shop", "property_id": "shop"})[0], 201)
        self.assertEqual(self.get("SELECT id || ' ' || stage FROM property WHERE company_id = 'c1' ORDER BY id"), ["p-c1 LEAD", "shop PROSPECT"])
        # The company shows the most advanced stage of its properties.
        self.assertEqual(self.call(api.get_company, company_id="c1")[1]["stage"], "PROSPECT")
        # A property of another company is refused.
        self.stage("c2", "LEAD")
        with unittest.mock.patch.object(core, "log_error"):
            self.assertEqual(self.call(api.create_deal, body={"company_id": "c1", "name": "Wrong", "property_id": "p-c2"})[0], 400)
        # A company with no website has its property with no website, which takes the deal (decision 28).
        self.put("INSERT INTO company (id, name) VALUES ('c9', 'Nosite')")
        self.put("UPDATE property SET website = NULL, domain = NULL, kind = 'NO_WEBSITE' WHERE id = 'p-c9'")
        self.assertEqual(self.call(api.create_deal, body={"company_id": "c9", "name": "Early"})[0], 201)
        moved = ["The stage of the property with no website has changed from LEAD to PROSPECT, because a deal was created."]
        self.assertEqual((self.entries("c9"), self.call(api.get_company, company_id="c9")[1]["stage"]), (moved, "PROSPECT"))

    # ---- Deletes and the archive ----

    def test_an_agreement_that_became_active_in_between_is_not_deleted(self):
        self.put("INSERT INTO agreement (id, property_id, type, status, renewal_policy, end_basis, end_date) VALUES ('x', 'p-c1', 'SOW', 'DRAFT', 'ONE_TIME', 'SIGNED_CONTRACT', '2030-01-01')")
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
        fields = "(id, property_id, type, title, status, renewal_policy, end_basis, end_date, term_months)"
        self.put(f"INSERT INTO agreement {fields} VALUES ('a1', 'p-c1', 'MSA', 'Hosting', 'ACTIVE', 'APPROVAL', 'SIGNED_CONTRACT', '2027-01-31', 6)")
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
        guard = core.still_proposed(self.database, [f"f{number}" for number in range(150)])
        self.assertEqual(len(guard.values), 2)  # D1 takes at most 100 bound values in a statement
        self.put("INSERT INTO ai_run (id, property_id, kind, ai_model_id, run_trigger) SELECT 'r1', 'p-c1', 'RESEARCH', id, 'MANUAL' FROM ai_model LIMIT 1")
        self.put("INSERT INTO ai_run_fact (id, ai_run_id, key, value) VALUES ('f1', 'r1', 'k', 'v'), ('f2', 'r1', 'k2', 'v')")
        self.assertEqual(core.still_proposed(self.database, ["f1", "f2"]).rows()["results"][0].popitem()[1], 1)
        with self.assertRaisesRegex(sqlite3.Error, core.MOVED):
            core.still_proposed(self.database, ["f1", "f2", "f3"]).rows()

    def test_a_run_that_was_failed_while_it_worked_stores_nothing(self):
        queued = "SELECT ?, 'p-c1', 'RESEARCH', id, 'QUEUED', 'MANUAL' FROM ai_model WHERE provider = 'STUB' AND can_research = 1 LIMIT 1"
        for run in ("r1", "r2"):
            self.put(f"INSERT INTO ai_run (id, property_id, kind, ai_model_id, status, run_trigger) {queued}", run)
        env = type("Env", (), {"DB": self.database})()
        self.assertTrue(asyncio.run(runs.process_run(env, "r1")))
        self.assertEqual(self.get("SELECT status FROM ai_run WHERE id = 'r1'"), ["SUCCEEDED"])
        stored = self.get("SELECT COUNT(*) FROM ai_run_fact WHERE ai_run_id = 'r1'")[0]
        self.assertGreater(stored, 0)
        # The second run is failed by another delivery just before it stores its result.
        self.later("UPDATE ai_run SET status = 'FAILED' WHERE id = 'r2'")
        self.assertTrue(asyncio.run(runs.process_run(env, "r2")))
        self.assertEqual(self.get("SELECT status FROM ai_run WHERE id = 'r2'"), ["FAILED"])
        self.assertEqual(self.get("SELECT COUNT(*) FROM ai_run_fact WHERE ai_run_id = 'r2'"), [0])
        self.assertEqual(len([body for body in self.entries() if "finished" in body]), 1)  # the first run's alone

    def test_a_research_run_does_not_propose_a_fact_that_only_the_checker_measures(self):
        self.put("INSERT INTO ai_run (id, property_id, kind, ai_model_id, status, run_trigger) SELECT 'r1', 'p-c1', 'RESEARCH', id, 'QUEUED', 'MANUAL' FROM ai_model WHERE provider = 'STUB' AND can_research = 1 LIMIT 1")
        said = [{"key": "uptime_percent", "value": "99.9"}, {"key": "employee_count", "value": "12"}]
        with unittest.mock.patch.object(api.ai, "clean_facts", return_value=said):
            self.assertTrue(asyncio.run(runs.process_run(type("Env", (), {"DB": self.database})(), "r1")))
        self.assertEqual(self.get("SELECT key FROM ai_run_fact WHERE ai_run_id = 'r1'"), ["employee_count"])

    def test_a_research_run_proposes_a_no_only_with_words_of_its_dossier(self):
        """specs/140-published-evidence/spec.md, FR-002: for online_checkout too, whose NO only a person could record before."""
        self.put("INSERT INTO ai_run (id, property_id, kind, ai_model_id, status, run_trigger) SELECT 'r1', 'p-c1', 'RESEARCH', id, 'QUEUED', 'MANUAL' FROM ai_model WHERE provider = 'STUB' AND can_research = 1 LIMIT 1")
        said: dict[str, object] = {
            "dossier": "They say: we take no payments online. No blog was found.",
            "facts": [{"key": "online_checkout", "value": "NO", "quote": "we take no payments online"}, {"key": "regular_blog", "value": "NO", "quote": "No blog was found"}, {"key": "newsletter", "value": "NO"}],
        }

        async def research(*_: object) -> dict[str, object]:
            return said

        with unittest.mock.patch.object(api.ai.ADAPTERS["STUB"], "research", research):
            self.assertTrue(asyncio.run(runs.process_run(type("Env", (), {"DB": self.database})(), "r1")))
        self.assertEqual(self.get("SELECT key FROM ai_run_fact WHERE ai_run_id = 'r1'"), ["online_checkout"])

    def test_the_fact_names_in_use_are_listed_through_the_index(self):
        known = self.get("SELECT key FROM enrichment_key WHERE active = 1 ORDER BY sort_order IS NULL, sort_order, key")
        self.assertEqual(self.get(api.FACT_KEYS), known)  # no fact yet: the well-known keys alone
        for number, key in enumerate(("zeta", "alpha", known[0], "alpha", "zeta", "mid")):
            self.put("INSERT INTO enrichment_fact (id, property_id, key, value) VALUES (?, 'p-c1', ?, 'v')", f"f{number}", key)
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
            self.put(f"INSERT INTO company (id, name, import_batch_id, created_at, updated_at) VALUES (?, ?, 'i1', {at}, {at})", company, company)
        # k1: only what the file brought. k2: a contact added later. k3: a fact added by a person. k4: a fact from another service.
        # A contact added in the same second as the import is a person's all the same: the mark tells them apart.
        self.put(f"INSERT INTO contact (id, company_id, name, created_at, import_batch_id) VALUES ('p1', 'k1', 'From the file', {at}, 'i1'), ('p2', 'k2', 'Added later', {at}, NULL)")
        self.put("INSERT INTO enrichment_fact (id, property_id, key, value, source) VALUES ('f1', 'p-k1', 'founded', '1999', 'CSV'), ('f3', 'p-k3', 'founded', '1999', 'MANUAL'), ('f4', 'p-k4', 'founded', '1999', 'API')")
        self.assertEqual(self.get(f"SELECT id FROM company WHERE {csv_import.UNTOUCHED} ORDER BY id", "i1"), ["k1"])

    # ---- Fifth audit (specs/077-audit5-classes/spec.md) ----

    def records(self) -> None:
        self.put("INSERT INTO deal (id, property_id, name, owner_id) VALUES ('d1', 'p-c1', 'Renewal', 'u2')")
        self.put("INSERT INTO task (id, company_id, title, owner_id) VALUES ('t1', 'c1', 'Call', 'u2')")
        self.put("INSERT INTO agreement (id, property_id, type, owner_id) VALUES ('a1', 'p-c1', 'MSA', 'u2')")

    def test_a_record_handed_over_between_the_read_and_the_delete_is_not_deleted(self):
        self.records()
        for handler, table, key, row in ((api.delete_task, "task", "task_id", "t1"), (api.delete_deal, "deal", "deal_id", "d1"), (api.delete_agreement, "agreement", "agreement_id", "a1")):
            self.later(f"UPDATE {table} SET owner_id = 'u1' WHERE id = '{row}'")
            self.assertEqual(self.call(handler, "u2", **{key: row})[0], 403, table)
            self.assertEqual(self.get(f"SELECT id FROM {table}"), [row])
        self.assertEqual(self.entries(), [])
        for handler, key, row in ((api.delete_task, "task_id", "t1"), (api.delete_deal, "deal_id", "d1"), (api.delete_agreement, "agreement_id", "a1")):
            self.assertEqual(self.call(handler, "u1", **{key: row})[0], 204, row)  # empty columns hold the delete too

    def test_a_service_changed_between_the_read_and_the_write_is_named_as_it_was_replaced(self):
        self.records()
        category = self.get("SELECT category FROM service LIMIT 1") or ["WEB"]
        for name in ("Alpha", "Bravo", "Charlie"):
            self.put("INSERT INTO service (id, name, category) VALUES (?, ?, ?)", name.lower(), name, category[0])
        self.put("INSERT INTO deal_service (deal_id, service_id) VALUES ('d1', 'alpha')")
        self.later("UPDATE deal_service SET service_id = 'bravo' WHERE deal_id = 'd1'")
        self.assertEqual(self.call(api.update_deal, "u1", deal_id="d1", body={"service_ids": ["charlie"]})[0], 200)
        self.assertEqual(len(self.entries()), 1)
        self.assertIn("Bravo", self.entries()[0])
        self.assertNotIn("Alpha", self.entries()[0])

    def test_a_value_is_checked_against_the_key_the_fact_will_have(self):
        self.put("INSERT INTO enrichment_fact (id, property_id, key, value, source) VALUES ('f1', 'p-c1', 'note', 'next friday', 'MANUAL')")
        self.assertEqual(self.call(api.update_fact, "u1", fact_id="f1", body={"key": "domain_expires"})[0], 400)
        self.later("UPDATE enrichment_fact SET key = 'domain_expires' WHERE id = 'f1'")
        self.assertEqual(self.call(api.update_fact, "u1", fact_id="f1", body={"value": "soon"})[0], 400)

    def test_the_stage_follows_an_ended_agreement_also_when_it_changed_after_the_read(self):
        self.stage("c1", "PROSPECT")
        self.put("INSERT INTO agreement (id, property_id, type, status, renewal_policy, end_basis, end_date) VALUES ('a1', 'p-c1', 'MSA', 'ACTIVE', 'ONE_TIME', 'SIGNED_CONTRACT', '2027-01-01')")
        self.later("UPDATE property SET stage = 'CUSTOMER' WHERE id = 'p-c1'")
        self.assertEqual(self.call(api.update_agreement, "u1", agreement_id="a1", body={"status": "TERMINATED"})[0], 200)
        self.assertEqual(self.get("SELECT stage FROM property WHERE id = 'p-c1'"), ["FORMER"])

    def test_a_record_added_under_an_agreement_while_it_is_deleted_is_a_conflict(self):
        self.put("INSERT INTO agreement (id, property_id, type) VALUES ('a1', 'p-c1', 'MSA')")
        self.later("INSERT INTO agreement (id, property_id, type, parent_agreement_id) VALUES ('a2', 'p-c1', 'SOW', 'a1')")
        with unittest.mock.patch.object(core, "log_error"):
            self.assertEqual(self.call(api.delete_agreement, "u1", agreement_id="a1")[0], 409)

    def test_a_completed_agreement_whose_job_was_never_queued_is_queued_by_the_scheduler(self):
        self.put("INSERT INTO agreement (id, property_id, type, status, renewal_policy, end_basis, end_date) VALUES ('a1', 'p-c1', 'SOW', 'ACTIVE', 'ONE_TIME', 'SIGNED_CONTRACT', '2026-11-01')")
        env = type("Env", (), {"DB": self.database})()

        async def lost(env: Any, agreement_id: str) -> str:
            return "FAILED"

        with unittest.mock.patch.object(scheduler, "queue_proposals", lost):
            asyncio.run(scheduler.end_agreements(env, "2026-11-29"))
        self.assertEqual(self.get("SELECT proposals_due_at IS NOT NULL FROM agreement"), [1])
        queued: list[str] = []

        async def found(env: Any, agreement_id: str) -> str:
            queued.append(agreement_id)
            return "QUEUED"

        with unittest.mock.patch.object(scheduler, "queue_proposals", found):
            self.assertEqual(asyncio.run(scheduler.queue_due_proposals(env)), 0)  # not yet an hour
            self.put("UPDATE agreement SET proposals_due_at = '2026-11-01T00:00:00Z'")
            self.assertEqual(asyncio.run(scheduler.queue_due_proposals(env)), 1)
        self.assertEqual(queued, ["a1"])

    def test_a_start_that_cannot_be_queued_leaves_the_earlier_start_recorded(self):
        self.put("INSERT INTO agreement (id, property_id, type, proposals_started_at) VALUES ('a1', 'p-c1', 'SOW', '2026-11-01T10:00:00Z')")

        class Away:
            async def send(self, message: Any) -> None:
                raise RuntimeError("the queue is away")

        env = type("Env", (), {"DB": self.database, "RUNS": Away()})()
        with unittest.mock.patch.object(proposals.logger, "disabled", True):
            self.assertEqual(asyncio.run(proposals.queue_proposals(env, "a1", fresh=True)), "FAILED")
            chosen = {"run_id": "r1", "test": False, "by": None}
            self.put("""UPDATE agreement SET proposals_chosen = json_object(?, '2026-11-01T10:00:00.000Z')""", proposals.choice_path(chosen)[2:].strip('"'))
            earlier = self.get("SELECT proposals_chosen FROM agreement")
            self.assertEqual(asyncio.run(proposals.queue_proposals(env, "a1", fresh=True, chosen=chosen)), "FAILED")
        self.assertEqual(self.get("SELECT proposals_started_at FROM agreement"), ["2026-11-01T10:00:00Z"])
        self.assertEqual(self.get("SELECT proposals_chosen FROM agreement"), earlier)

    def test_a_research_run_delivered_again_starts_the_scoring_that_waits_for_it(self):
        model = self.get("SELECT id FROM ai_model WHERE provider = 'STUB'")[0]
        self.put("INSERT INTO ai_run (id, property_id, kind, ai_model_id, status, run_trigger) VALUES ('r1', 'p-c1', 'RESEARCH', ?, 'SUCCEEDED', 'MANUAL')", model)
        self.put("INSERT INTO ai_run (id, property_id, kind, ai_model_id, status, input_run_id, run_trigger) VALUES ('s1', 'p-c1', 'SCORING', ?, 'QUEUED', 'r1', 'MANUAL')", model)
        sent: list[Any] = []

        class Sends:
            async def send(self, message: Any) -> None:
                sent.append(message)

        with unittest.mock.patch.object(runs.logger, "disabled", True):
            self.assertTrue(asyncio.run(runs.process_run(type("Env", (), {"DB": self.database, "RUNS": Sends()})(), "r1")))
        self.assertEqual(sent, [{"run_id": "s1"}])

    def test_every_other_delete_is_written_with_the_guard_that_holds_all_it_read(self):
        # The smoke test calls no delete, so each one runs here on the real schema.
        self.put("INSERT INTO contact (id, company_id, name) VALUES ('p1', 'c1', 'Ann')")
        self.put("INSERT INTO activity (id, company_id, kind, body) VALUES ('n1', 'c1', 'CALL', 'Seen')")
        self.put("INSERT INTO enrichment_fact (id, property_id, key, value, source) VALUES ('f1', 'p-c1', 'founded', '1999', 'MANUAL')")
        self.put("INSERT INTO document (id, company_id, r2_key, file_name, content_type, size_bytes, sha256, uploaded_by) VALUES ('o1', 'c1', 'c1/o1', 'a.pdf', 'application/pdf', 1, 'x', 'u1')")

        class Bucket:
            async def delete(self, key: str) -> None:
                return None

        with unittest.mock.patch.object(api, "bucket", unittest.mock.Mock(return_value=Bucket())):
            for handler, key, row in ((api.delete_contact, "contact_id", "p1"), (api.delete_activity, "activity_id", "n1"), (api.delete_fact, "fact_id", "f1"), (api.delete_document, "document_id", "o1")):
                self.assertEqual(self.call(handler, "u1", **{key: row})[0], 204, row)
        self.later("DELETE FROM company WHERE id = 'c2'")
        self.assertEqual(self.call(api.delete_company, "u1", company_id="c2")[0], 404)

    def test_a_company_changed_while_it_is_deleted_is_read_again_and_its_new_icon_removed(self):
        removed: list[Any] = []

        async def remove(env: Any, keys: list[Any]) -> None:
            removed.extend(keys)

        self.put("UPDATE property SET logo_key = 'old' WHERE id = 'p-c2'")
        self.database.between = lambda: self.database.link.executescript("UPDATE company SET name = 'Renamed' WHERE id = 'c2'; UPDATE property SET logo_key = 'new' WHERE id = 'p-c2';")
        with unittest.mock.patch.object(api.logos, "remove", remove):
            self.assertEqual(self.call(api.delete_company, "u1", company_id="c2")[0], 204)
        self.assertEqual(removed, ["new"])

    def test_an_undo_answers_what_it_deleted_not_what_it_read(self):
        self.put("INSERT INTO import_batch (id, source, file_name, created_by) VALUES ('i1', 'CSV', 'leads.csv', 'u1')")
        self.put("INSERT INTO company (id, name, import_batch_id) VALUES ('k1', 'One', 'i1')")
        self.later("INSERT INTO activity (id, company_id, kind, body) VALUES ('n1', 'k1', 'CALL', 'Called')")

        async def done(store: Any, key: str) -> dict[str, Any]:
            return {"status": "DONE"}

        with unittest.mock.patch.object(csv_import, "get_json", done), unittest.mock.patch.object(csv_import, "bucket", unittest.mock.Mock(return_value=None)):
            self.assertEqual(self.call(csv_import.undo_import, "u1", import_id="i1"), (200, {"deleted": 0, "kept": 1}))

    def test_a_fresh_proposals_job_delivered_again_pays_nothing_more_and_sends_nothing_more(self):
        self.put("INSERT INTO agreement (id, property_id, type, pipeline_test) VALUES ('a1', 'p-c1', 'SOW', 1)")
        self.stage("c1", "LEAD", "acme.example")

        class Sends:
            async def send(self, message: Any) -> None:
                return None

        env = type("Env", (), {"DB": self.database, "RUNS": Sends()})()
        at = runs.now_ms()
        with unittest.mock.patch.object(proposals.logger, "disabled", True):
            asyncio.run(proposals.process_proposals(env, "a1", True, None, at))
            first = (self.get("SELECT COUNT(*) FROM ai_run"), self.get("SELECT COUNT(*) FROM notification"))
            asyncio.run(proposals.process_proposals(env, "a1", True, None, at))
        self.assertEqual(first, ([2], [1]))
        self.assertEqual((self.get("SELECT COUNT(*) FROM ai_run"), self.get("SELECT COUNT(*) FROM notification")), first)
        # Cut off before its email: the repeated delivery takes its claim over and uses its runs.
        self.put("DELETE FROM notification")
        self.put("UPDATE job_claim SET done_at = NULL")
        with unittest.mock.patch.object(proposals.logger, "disabled", True):
            asyncio.run(proposals.process_proposals(env, "a1", True, None, at, redelivered=True))
        self.assertEqual((self.get("SELECT COUNT(*) FROM ai_run"), self.get("SELECT COUNT(*) FROM notification")), ([2], [1]))

    # ---- The scheduler ----

    def alerts(self, date: str) -> list[Any]:
        return self.get(scheduler.ALERTS_DUE, 30, date, 30, date, 0, scheduler.DIGEST_ROWS)

    def test_the_pipelines_run_touches_only_its_own_agreements_and_blocks_no_real_message(self):
        fields = "(id, property_id, type, title, status, renewal_policy, end_basis, end_date, pipeline_test)"
        self.put(f"INSERT INTO agreement {fields} VALUES ('mine', 'p-c1', 'SOW', 'Real', 'ACTIVE', 'ONE_TIME', 'SIGNED_CONTRACT', '2026-11-01', 0), ('ci', 'p-c1', 'SOW', 'Piped', 'ACTIVE', 'ONE_TIME', 'SIGNED_CONTRACT', '2026-11-01', 1)")
        queued: list[Any] = []

        async def queue(env: Any, agreement_id: str, fresh: bool = False) -> str:
            queued.append(agreement_id)
            return "QUEUED"

        env = type("Env", (), {"DB": self.database, "EMAIL_PROVIDER": "CLOUDFLARE"})()
        with unittest.mock.patch.object(scheduler, "queue_proposals", queue), unittest.mock.patch.object(scheduler, "daily_digest") as digest:
            summary = asyncio.run(scheduler.run_scheduler(env, pipeline=True))
        self.assertEqual((queued, summary["digest"], digest.called), (["ci"], "SKIPPED", False))
        self.assertEqual(self.get("SELECT status FROM agreement WHERE id = 'mine'"), ["ACTIVE"])
        # The hourly run then ends the real one.
        with unittest.mock.patch.object(scheduler, "queue_proposals", queue):
            asyncio.run(scheduler.end_agreements(env, "2026-11-29"))
        self.assertEqual(queued, ["ci", "mine"])

    def test_the_alert_of_a_pipeline_agreement_is_stubbed_and_any_other_is_sent(self):
        fields = "(id, property_id, type, title, status, renewal_policy, end_basis, end_date, term_months, renewal_notice_days, pipeline_test)"
        self.put(f"INSERT INTO agreement {fields} VALUES ('mine', 'p-c1', 'MSA', 'Real', 'ACTIVE', 'APPROVAL', 'SIGNED_CONTRACT', '2026-12-10', 12, 30, 0), ('ci', 'p-c1', 'MSA', 'Piped', 'ACTIVE', 'APPROVAL', 'SIGNED_CONTRACT', '2026-12-10', 12, 30, 1)")

        class Real:
            status = "SENT"

            async def send(self, env: Any, recipient: str, subject: str, body: str) -> str:
                return "ref"

        env = type("Env", (), {"DB": self.database})()
        self.assertEqual(asyncio.run(scheduler.renewal_alerts(env, Real(), "2026-11-30", 30, "Ann <ann@test.example>")), 2)
        rows = self.database.link.execute("SELECT agreement_id, status FROM notification WHERE kind = 'RENEWAL_ALERT'").fetchall()
        self.assertEqual({row[0]: row[1] for row in rows}, {"mine": "SENT", "ci": "STUBBED"})

    def test_only_the_preview_lets_a_call_say_that_it_is_the_pipelines(self):
        body = {"company_id": "c1", "type": "MSA", "pipeline_test": True}
        self.assertEqual(self.call(api.create_agreement, body=body)[0], 400)
        self.assertEqual(self.get("SELECT COUNT(*) FROM agreement"), [0])

    def test_a_renewed_term_gets_its_own_alert_also_when_the_notice_is_longer_than_the_term(self):
        fields = "(id, property_id, type, title, status, renewal_policy, end_basis, end_date, term_months, renewal_notice_days)"
        self.put(f"INSERT INTO agreement {fields} VALUES ('a1', 'p-c1', 'MSA', 'Hosting', 'ACTIVE', 'APPROVAL', 'SIGNED_CONTRACT', '2027-02-15', 1, 60)")
        self.assertEqual(self.alerts("2027-01-15"), ["a1"])
        subject, _ = notify.render("renewal", heading="Renewal", title="Hosting", company="Acme", end_date="2027-02-15", notice_date="2026-12-17", what_happens="x")
        self.put("INSERT INTO notification (id, kind, recipient, subject, body, agreement_id, status, created_at) VALUES ('n1', 'RENEWAL_ALERT', 'r', ?, 'b', 'a1', 'SENT', '2027-01-15T12:00:00Z')", f"PREV: {subject}")
        self.assertEqual(self.alerts("2027-01-16"), [])  # this end date has its alert
        # The renewal is approved: the new term ends a month later, and its notice date lies before the first alert.
        self.put("UPDATE agreement SET end_date = '2027-03-15' WHERE id = 'a1'")
        self.assertEqual(self.alerts("2027-01-16"), ["a1"])

    def test_lowered_notice_days_make_no_second_alert_for_the_same_end_date(self):
        fields = "(id, property_id, type, title, status, renewal_policy, end_basis, end_date, term_months, renewal_notice_days)"
        self.put(f"INSERT INTO agreement {fields} VALUES ('a1', 'p-c1', 'MSA', 'Hosting', 'ACTIVE', 'APPROVAL', 'SIGNED_CONTRACT', '2027-03-01', 12, 60)")
        self.put("INSERT INTO notification (id, kind, recipient, subject, body, agreement_id, status, created_at) VALUES ('n1', 'RENEWAL_ALERT', 'r', 'Renewal: Hosting ends 2027-03-01', 'b', 'a1', 'SENT', '2026-12-31T12:00:00Z')")
        self.put("UPDATE agreement SET renewal_notice_days = 30 WHERE id = 'a1'")
        self.assertEqual(self.alerts("2027-01-30"), [])

    def test_the_same_message_is_recorded_once_and_an_alert_for_another_end_date_is_another_message(self):
        class Stub:
            status = "STUBBED"

            async def send(self, env: Any, recipient: str, subject: str, body: str) -> str | None:
                return None

        env = type("Env", (), {"DB": self.database})()
        send: Callable[[str], Any] = lambda subject: asyncio.run(outbox.notification(env, Stub(), "RENEWAL_ALERT", "Ann <ann@test.example>", subject, "b", None, "2020-01-01"))  # noqa: E731
        self.assertIsNotNone(send("Renewal: Hosting ends 2027-02-15"))
        self.assertIsNone(send("Renewal: Hosting ends 2027-02-15"))
        self.assertIsNotNone(send("Renewal: Hosting ends 2027-03-15"))

    def test_the_scheduler_counts_only_the_agreements_it_ended(self):
        self.stage("c1", "CUSTOMER")
        self.stage("c2", "CUSTOMER")
        fields = "(id, property_id, type, status, renewal_policy, end_basis, end_date, term_months)"
        self.put(f"INSERT INTO agreement {fields} VALUES ('a1', 'p-c1', 'MSA', 'ACTIVE', 'APPROVAL', 'SIGNED_CONTRACT', '2026-11-01', 6), ('a2', 'p-c2', 'MSA', 'ACTIVE', 'APPROVAL', 'SIGNED_CONTRACT', '2026-11-01', 6)")
        self.later("UPDATE agreement SET end_date = '2027-05-01' WHERE id = 'a2'")  # its renewal is approved in between
        counts = asyncio.run(scheduler.end_agreements(type("Env", (), {"DB": self.database})(), "2026-11-29"))
        self.assertEqual(counts, {"COMPLETED": 0, "EXPIRED": 1})
        self.assertEqual(self.get("SELECT status FROM agreement ORDER BY id"), ["EXPIRED", "ACTIVE"])
        self.assertEqual(self.get("SELECT stage FROM property ORDER BY id"), ["FORMER", "CUSTOMER"])

    def test_a_number_setting_is_its_digits_or_the_fallback(self):
        for stored, least, wanted in (("45", 0, 45), ("0", 0, 0), ("0", 1, 7), ("", 0, 7), (None, 0, 7), ("-3", 0, 7), ("4.5", 0, 7), ("\u00b2", 0, 7), ("1" * 10, 0, 7), ("19", 20, 7)):
            self.assertEqual(api.whole_setting(stored, 7, least), wanted, repr(stored))


    # ---- The findings of the audit of 2026-11-30 (specs/071-audit-quality-fixes/spec.md) ----

    def env(self, **more: Any) -> Any:
        return type("Env", (), {"DB": self.database, **more})()

    UP = {"up": 1, "status": 200, "duration_ms": 5, "detail": None}
    DOWN = {"up": 0, "status": None, "duration_ms": 5, "detail": "no answer in 10 seconds"}

    def store_check(self, check: dict[str, Any], due: tuple[int, str] | None = None) -> None:
        self.put("UPDATE property SET website = 'acme.com', domain = 'acme.com' WHERE id = 'p-c1' AND website = 'https://c1.com'")
        site = {"id": "p-c1", "company_id": "c1", "website": "acme.com"}  # the checks are a property's (specs/126-properties/spec.md, Part 2d)
        asyncio.run(self.database.batch(uptime.uptime_writes(self.database, site, check, due)))

    def facts(self) -> list[Any]:
        return self.get("SELECT value FROM enrichment_fact WHERE property_id IN (SELECT id FROM property WHERE company_id = 'c1') ORDER BY rowid")

    def test_the_uptime_fact_comes_from_the_stored_checks_and_only_when_it_changed(self):
        for check in (self.UP, self.UP, self.UP, self.DOWN):
            self.store_check(check)
        self.assertEqual(self.facts(), ["100", "75"])
        for ups, checks in ((1, 16), (13, 14), (2, 3), (0, 5), (7, 7)):  # the database and read_uptime round alike
            stored = self.get("SELECT printf('%g', round(100.0 * ? / ?, 1))", ups, checks)[0]
            self.assertEqual(stored, f"{pages.percent_up(ups, checks):g}", (ups, checks))

    def test_a_scheduled_check_is_stored_only_while_it_is_still_due(self):
        due = (14, "-23 hours")
        self.store_check(self.UP, due)
        self.store_check(self.DOWN, due)  # another run checked it a moment ago
        self.assertEqual((len(self.get("SELECT id FROM uptime_check")), self.facts()), (1, ["100"]))
        self.put("DELETE FROM uptime_check")
        for change in ("UPDATE property SET website = 'other.com'", "UPDATE company SET archived_at = '2026-11-30T00:00:00Z'", "UPDATE property SET stage = 'CUSTOMER'"):
            self.put(f"{change} WHERE {'company_id' if 'property' in change else 'id'} = 'c1'")
            self.store_check(self.UP, due)
            self.assertEqual(self.get("SELECT id FROM uptime_check"), [], change)
            self.put("UPDATE property SET website = 'acme.com' WHERE id = 'p-c1'")
            self.put("UPDATE company SET archived_at = NULL WHERE id = 'c1'")
            self.stage("c1", "LEAD")
        self.put("DELETE FROM company WHERE id = 'c1'")
        site = {"id": "p-c1", "company_id": "c1", "website": "acme.com"}
        asyncio.run(self.database.batch(uptime.uptime_writes(self.database, site, self.UP, due)))  # a property that is gone no longer fails the batch of all sites

    def test_a_new_measurement_is_read_again_when_another_replaced_the_checks(self):
        self.stage("c1", "LEAD", "acme.com")
        self.put("UPDATE property SET website = 'acme.com' WHERE id = 'p-c1'")
        self.put("INSERT INTO uptime_check (id, property_id, up, checked_at) VALUES ('old', 'p-c1', 1, '2026-11-01T00:00:00Z')")

        async def checked(url: str) -> dict[str, Any]:
            return dict(self.UP)

        # Another person's new measurement lands first: as many checks as before, but not the same one.
        self.later("UPDATE uptime_check SET id = 'theirs', up = 0")
        reads = unittest.mock.AsyncMock(wraps=uptime.uptime_site)
        with unittest.mock.patch.object(pages, "check_site", checked), unittest.mock.patch.object(uptime, "uptime_site", reads):
            self.assertEqual(self.call(uptime.start_uptime, company_id="c1")[0], 200)
        self.assertEqual(reads.call_count, 3)  # the first write was refused, the handler read again, and the answer read once more
        self.assertEqual(len(self.get("SELECT id FROM uptime_check")), 1)
        self.assertEqual(len([line for line in self.entries() if "uptime record" in line]), 1)

    def test_undo_removes_a_company_that_only_the_uptime_checker_touched(self):
        self.put("INSERT INTO import_batch (id, source) VALUES ('i1', 'CSV')")
        self.put("UPDATE company SET import_batch_id = 'i1' WHERE id = 'c1'")
        self.store_check(self.UP, (14, "-23 hours"))
        self.assertEqual(len(self.get("SELECT id FROM uptime_check")), 1)
        self.assertEqual(self.get(f"SELECT id FROM company WHERE {csv_import.UNTOUCHED}", "i1"), ["c1"])

    def test_no_door_writes_a_fact_that_the_uptime_checker_owns(self):
        owned = {"key": "uptime_percent", "value": "100"}
        self.assertEqual(self.call(api.create_facts, company_id="c1", body=owned)[0], 400)
        for door, body in ((api.add_facts, {"company_id": "c1"}), (api.create_lead, {"name": "Lead"})):
            with self.assertRaises(records.BadBody):
                asyncio.run(door(self.worker, {**body, "source": "OTHER", "facts": [owned]}))
        with self.assertRaises(records.BadBody):
            imports.check_mapping(["Company", "uptime_percent"], {"Company": "company.name", "uptime_percent": "fact"})
        self.put("INSERT INTO enrichment_fact (id, property_id, key, value, source) VALUES ('m', 'p-c1', 'uptime_percent', '40', 'UPTIME_CHECK'), ('o', 'p-c1', 'cms', '100', 'API')")
        self.assertEqual(self.call(api.update_fact, fact_id="m", body={"value": "100"})[0], 400)
        self.assertEqual(self.call(api.update_fact, fact_id="o", body={"key": "uptime_percent"})[0], 400)
        self.assertEqual(self.get("SELECT value FROM enrichment_fact WHERE key = 'uptime_percent'"), ["40"])

    def test_text_that_cannot_be_encoded_is_refused_and_not_stored(self):
        broken = "x\ud800"
        self.assertEqual(self.call(preferences.update_preference, view="x", body={"a": broken})[0], 400)
        self.assertEqual(self.call(api.create_company, body={"name": broken})[0], 400)
        self.assertEqual(self.get("SELECT COUNT(*) FROM user_preference"), [0])

        async def refused(body: bytes) -> int:
            async def receive() -> dict[str, Any]:
                return {"type": "http.request", "body": body, "more_body": False}

            scope: dict[str, Any] = {"type": "http", "method": "PATCH", "headers": list[Any](), "endpoint": api.update_company, "state": {"request_id": "test"}, "path": "/x", "query_string": b""}
            try:
                await core.refuse_broken_text(api.Request(scope, receive))
            except core.HTTPException as e:
                return e.status_code
            return 200

        self.assertEqual(asyncio.run(refused(b'{"stage_change_reason": "x\\ud800"}')), 400)
        self.assertEqual(asyncio.run(refused(b'{"note": "\\ud83d\\ude00"}')), 200)  # a whole pair is a character

    def test_a_setting_that_code_alone_writes_cannot_be_changed_by_a_call(self):
        for key in api.CODE_SETTINGS:
            before = self.get("SELECT value FROM setting WHERE key = ?", key)
            self.assertEqual(len(before), 1, key)
            self.assertEqual(self.call(api.update_settings, body={key: "1"})[0], 400, key)
            self.assertEqual(self.get("SELECT value FROM setting WHERE key = ?", key), before, key)

    def test_a_service_cannot_store_a_fact_that_undo_would_not_count(self):
        for source in api.RESERVED_SOURCES:
            asyncio.run(api.add_facts(self.worker, {"company_id": "c1", "source": source, "facts": [{"key": "a", "value": "1"}]}))
            if source == "CSV":  # the only reserved source that is also a source of a lead
                asyncio.run(api.create_lead(self.worker, {"source": source, "name": f"Lead {source}", "facts": [{"key": "a", "value": "1"}]}))
        self.assertEqual(set(self.get("SELECT source FROM enrichment_fact")), {"API"})

    def test_an_agreement_does_not_become_active_when_its_policy_was_cleared_meanwhile(self):
        self.put("INSERT INTO agreement (id, property_id, type, status, renewal_policy, end_basis, end_date) VALUES ('a1', 'p-c1', 'MSA', 'DRAFT', 'ONE_TIME', 'SIGNED_CONTRACT', '2027-01-01')")
        self.later("UPDATE agreement SET renewal_policy = NULL, end_basis = NULL WHERE id = 'a1'")
        self.assertEqual(self.call(api.update_agreement, agreement_id="a1", body={"status": "ACTIVE"})[0], 400)
        self.assertEqual(self.get("SELECT status FROM agreement"), ["DRAFT"])

    def test_the_renewal_columns_are_all_that_the_renewal_rule_reads(self):
        read: set[str] = set()

        class Seen(dict[str, Any]):
            def get(self, key: str, default: Any = None) -> Any:
                read.add(key)
                return super().get(key, default)

            def __getitem__(self, key: str) -> Any:
                read.add(key)
                return super().__getitem__(key)

        whole = {"status": "ACTIVE", "end_basis": "INTERNAL_DECISION", "end_basis_reason": "x", "end_date": "2027-01-01", "term_months": 6}
        for policy in ("APPROVAL", "AUTO_RENEW"):
            records.renewal_problem(Seen(whole, renewal_policy=policy))
        self.assertEqual(read, set(api.RENEWAL_COLUMNS))

    def test_a_rubric_question_keeps_a_configuration_that_suits_its_type(self):
        self.put("INSERT INTO rubric_criterion (id, section, prompt, answer_type) VALUES ('q1', 'FIT', 'Size?', 'NUMBER')")
        self.later("UPDATE rubric_criterion SET answer_type = 'YES_NO' WHERE id = 'q1'")
        bands = '{"bands":[{"min":1,"points":1}]}'
        with unittest.mock.patch.object(api, "rescore_after", unittest.mock.AsyncMock()):
            status = self.call(api.update_criterion, criterion_id="q1", body={"config_json": bands})[0]
        # Read again: bands are ignored for a yes-or-no question, so the edit is judged on what is stored.
        stored = self.get("SELECT answer_type || ' ' || coalesce(config_json, '') FROM rubric_criterion WHERE id = 'q1'")[0]
        self.assertTrue(api.valid_config(*stored.split(" ", 1)), (status, stored))

    def test_an_approval_does_not_add_a_term_that_was_changed_meanwhile(self):
        self.put("INSERT INTO agreement (id, property_id, type, status, renewal_policy, end_basis, end_date, term_months) VALUES ('a1', 'p-c1', 'MSA', 'ACTIVE', 'APPROVAL', 'SIGNED_CONTRACT', '2027-01-31', 12)")
        self.later("UPDATE agreement SET term_months = 24 WHERE id = 'a1'")
        self.assertEqual(self.call(api.approve_renewal, agreement_id="a1", body={"end_date": "2027-01-31"})[0], 409)
        self.assertEqual(self.get("SELECT end_date FROM agreement"), ["2027-01-31"])
        self.assertEqual(self.entries(), [])

    def test_the_scheduler_does_not_end_an_agreement_whose_policy_changed_meanwhile(self):
        self.put("INSERT INTO agreement (id, property_id, type, status, renewal_policy, end_basis, end_date, term_months) VALUES ('a1', 'p-c1', 'MSA', 'ACTIVE', 'APPROVAL', 'SIGNED_CONTRACT', '2026-11-01', 6)")
        self.later("UPDATE agreement SET renewal_policy = 'ONE_TIME' WHERE id = 'a1'")
        self.assertEqual(asyncio.run(scheduler.end_agreements(self.env(), "2026-11-29")), {"COMPLETED": 0, "EXPIRED": 0})
        self.assertEqual((self.get("SELECT status FROM agreement"), self.entries()), (["ACTIVE"], []))

    def test_no_alert_for_an_agreement_that_was_renewed_after_it_was_read(self):
        self.put("INSERT INTO agreement (id, property_id, type, status, renewal_policy, end_basis, end_date, term_months) VALUES ('a1', 'p-c1', 'MSA', 'ACTIVE', 'APPROVAL', 'SIGNED_CONTRACT', '2026-12-10', 6)")
        self.later("UPDATE agreement SET end_date = '2027-06-10' WHERE id = 'a1'")
        made = asyncio.run(scheduler.renewal_alerts(self.env(), notify.PROVIDERS["STUB"], "2026-11-30", 30, "Ann <ann@test.example>"))
        self.assertEqual((made, self.get("SELECT id FROM task"), self.get("SELECT id FROM notification")), (0, [], []))

    def lead(self, **more: Any) -> dict[str, Any]:
        body = {"source": "GRASS_SPIDER", "source_ref": "r-1", "name": "Dana", "contact": {"email": "dana@test.example"}, **more}
        return asyncio.run(api.create_lead(self.worker, body))

    def test_an_unknown_source_is_refused_also_when_the_company_exists(self):
        self.put("UPDATE property SET website = 'https://acme.example', domain = 'acme.example' WHERE company_id = 'c1' AND is_primary = 1")
        with self.assertRaises(records.BadBody):
            self.lead(source="NO_SUCH_SOURCE", website="acme.example", facts=[{"key": "a", "value": "1"}])
        self.assertEqual(self.get("SELECT COUNT(*) FROM enrichment_fact"), [0])

    def test_the_same_lead_sent_twice_at_once_makes_one_company(self):
        self.database.between = lambda: self.database.link.executescript(
            "INSERT INTO company (id, name, source, source_ref) VALUES ('k1', 'Dana', 'GRASS_SPIDER', 'r-1');"
        )
        self.assertEqual(self.lead(), {"company_id": "k1", "created": False})
        self.assertEqual(self.get("SELECT COUNT(*) FROM company WHERE source_ref = 'r-1'"), [1])

    def test_a_contact_that_arrived_meanwhile_is_not_added_twice(self):
        self.put("INSERT INTO company (id, name, source, source_ref) VALUES ('k1', 'Dana', 'GRASS_SPIDER', 'r-1')")
        self.put("INSERT INTO contact (id, company_id, name, is_primary) VALUES ('p0', 'k1', 'First', 1)")
        self.later("INSERT INTO contact (id, company_id, email) VALUES ('p1', 'k1', 'Dana@test.example')")
        self.assertEqual(self.lead()["company_id"], "k1")
        self.assertEqual(self.get("SELECT COUNT(*) FROM contact WHERE lower(email) = 'dana@test.example'"), [1])

    def imports(self) -> tuple[dict[str, Any], Any]:
        """An import with one row, and stand-ins for the result objects in the bucket."""
        store: dict[str, Any] = {csv_import.import_key("i1", "input"): {"csv": "Company\nZed\n", "mapping": {"Company": "company.name"}}}

        async def put(_: Any, key: str, value: Any) -> None:
            store[key] = value

        async def get(_: Any, key: str) -> Any:
            return store.get(key)

        self.put("INSERT INTO import_batch (id, source, row_count, created_at) VALUES ('i1', 'CSV', 1, '2026-01-01T00:00:00Z')")
        patches = [unittest.mock.patch.object(csv_import, "put_json", put), unittest.mock.patch.object(csv_import, "get_json", get)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        return store, self.env(DOCS=None)

    def test_a_file_over_a_limit_is_refused_with_413(self):
        self.put("UPDATE setting SET value = '2' WHERE key = 'import.max_rows'")
        self.assertEqual(self.call(csv_import.preview_import, body={"csv": "Company\nA\n\nB\n"}, limit=10, cursor=0)[0], 200)
        for text in ("Company\nA\nB\nC\n", "Company\n" + "x" * imports.MAX_CHARACTERS):
            self.assertEqual(self.call(csv_import.preview_import, body={"csv": text}, limit=10, cursor=0)[0], 413)

    def test_an_import_delivered_twice_stores_its_rows_once(self):
        store, env = self.imports()

        async def twice() -> None:
            await asyncio.gather(csv_import.process_import(env, "i1"), csv_import.process_import(env, "i1"))

        asyncio.run(twice())
        asyncio.run(csv_import.process_import(env, "i1"))
        self.assertEqual(self.get("SELECT COUNT(*) FROM company WHERE name = 'Zed'"), [1])
        self.assertEqual(store[csv_import.import_key("i1", "result")]["status"], "DONE")
        self.assertEqual(self.get("SELECT finished_at IS NOT NULL FROM import_batch"), [1])

    def test_a_site_an_import_brought_is_confirmed_with_the_file_s_name(self):
        # specs/126-properties/spec.md, decision 19.
        store, env = self.imports()
        store[csv_import.import_key("i1", "input")] = {"csv": "Company,Website\nZed,https://zed.com\n", "mapping": {"Company": "company.name", "Website": "company.website"}}
        self.put("UPDATE import_batch SET file_name = 'leads.csv' WHERE id = 'i1'")
        asyncio.run(csv_import.process_import(env, "i1"))
        sql = "SELECT p.ownership || ' ' || h.source || ' ' || h.reason FROM property p JOIN property_ownership_history h ON h.property_id = p.id WHERE p.domain = 'zed.com'"
        self.assertEqual(self.get(sql), ["CONFIRMED AUTOMATIC Imported from leads.csv"])

    def test_the_scheduler_ends_an_import_that_nothing_works_on(self):
        store, env = self.imports()
        self.assertEqual(asyncio.run(csv_import.stop_stuck_imports(env, {})), 1)
        self.assertEqual(store[csv_import.import_key("i1", "result")]["status"], "FAILED")
        asyncio.run(csv_import.process_import(env, "i1"))  # a late delivery gets no claim
        self.assertEqual(self.get("SELECT COUNT(*) FROM company WHERE name = 'Zed'"), [0])
        self.assertEqual(asyncio.run(csv_import.stop_stuck_imports(env, {})), 0)

    def test_a_claim_made_while_the_scheduler_looks_wins(self):
        store, env = self.imports()

        async def get(_: Any, key: str) -> Any:
            self.put("UPDATE import_batch SET started_at = '2026-11-30T00:00:00Z'")  # a delivery claims it now
            return None

        with unittest.mock.patch.object(csv_import, "get_json", get):
            self.assertEqual(asyncio.run(csv_import.stop_stuck_imports(env, {})), 0)
        self.assertNotIn(csv_import.import_key("i1", "result"), store)

    def test_a_finished_import_without_its_mark_is_only_marked(self):
        store, env = self.imports()
        store[csv_import.import_key("i1", "result")] = {"status": "DONE"}
        self.assertEqual(asyncio.run(csv_import.stop_stuck_imports(env, {})), 0)
        self.assertEqual((store[csv_import.import_key("i1", "result")], self.get("SELECT finished_at IS NOT NULL FROM import_batch")), ({"status": "DONE"}, [1]))

    def test_two_proposals_with_one_key_each_get_a_sentence(self):
        self.put("INSERT INTO ai_model (id, provider, model_id, label, can_research) VALUES ('m1', 'STUB', 'x', 'X', 1)")
        self.put("INSERT INTO ai_run (id, property_id, kind, ai_model_id, status, run_trigger) VALUES ('r1', 'p-c1', 'RESEARCH', 'm1', 'SUCCEEDED', 'MANUAL')")
        self.put("INSERT INTO ai_run_fact (id, ai_run_id, key, value) VALUES ('f1', 'r1', 'phone', '111'), ('f2', 'r1', 'phone', '222')")
        body = {"decisions": [{"id": "f1", "decision": "ACCEPTED"}, {"id": "f2", "decision": "REJECTED"}]}
        self.assertEqual(self.call(runs.decide_facts, run_id="r1", body=body)[0], 200)
        said = self.entries()[0]
        self.assertIn('The fact phone "111", proposed by the run by X, has changed from PROPOSED to ACCEPTED.', said)
        self.assertIn('The fact phone "222", proposed by the run by X, has changed from PROPOSED to REJECTED.', said)

    def test_a_rescore_keeps_each_companys_points_in_the_batch_with_its_scores(self):
        for number in range(30):  # enough companies for several batches
            company = f"p{number:02}"
            self.put("INSERT INTO company (id, name) VALUES (?, ?)", company, company)
            own = self.primary(company)
            self.put("INSERT INTO rubric_criterion (id, section, prompt) SELECT 'qx', 'FIT', 'x?' WHERE NOT EXISTS (SELECT 1 FROM rubric_criterion WHERE id = 'qx')")
            self.put("INSERT INTO rubric_answer (property_id, criterion_id, value, points) VALUES (?, 'qx', 'YES', 0.5)", own)
        batches: list[list[Any]] = []
        real = self.database.batch

        async def seen(statements: list[Any]) -> list[dict[str, Any]]:
            batches.append(statements)
            return await real(statements)

        self.database.batch = seen  # type: ignore[method-assign]
        self.assertEqual(asyncio.run(scores.rescore_all(core.job_request(self.env(), "test"))), 30)
        writes = [batch for batch in batches if any(s.sql == scores.SCORE_GUARD for s in batch)]
        self.assertGreater(len(writes), 1)
        for batch in writes:
            guarded = {s.values[1] for s in batch if s.sql == scores.SCORE_GUARD}
            pointed = {s.values[1] for s in batch if s.sql.startswith("UPDATE rubric_answer SET points")}
            self.assertEqual(pointed, {f"p-{company}" for company in guarded})  # each company's one property

    def test_the_digest_names_failed_messages_until_a_delivered_digest_has_them(self):
        def message(row: str, kind: str, status: str, hours: int) -> None:
            self.put("INSERT INTO notification (id, kind, recipient, subject, status, created_at) VALUES (?, ?, 'r', ?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?))", row, kind, row, status, f"-{hours} hours")

        message("alert", "RENEWAL_ALERT", "FAILED", 30)
        message("digest-failed", "DAILY_DIGEST", "FAILED", 24)
        named = lambda: [row[1] for row in self.database.link.execute(scheduler.UNSENT)]  # noqa: E731
        self.assertEqual(named(), ["digest-failed", "alert"])  # the newest first
        message("digest-sent", "DAILY_DIGEST", "SENT", 2)
        self.assertEqual(named(), [])

    def test_a_search_may_be_longer_than_a_like_pattern(self):
        long = "someone.with.a.very.long.name@a-very-long-domain.example"
        self.put("INSERT INTO contact (id, company_id, email) VALUES ('p9', 'c2', ?)", long)
        def search(q: str) -> list[str]:
            status, found = self.call(api.list_companies, q=q, stage=None, source=None, recommendation=None, owner_id=None, archived=False, sort="name", limit=50, cursor=0)
            self.assertEqual(status, 200)
            return [row["id"] for row in found["items"]]

        self.assertEqual(search(long.upper()), ["c2"])
        self.assertEqual(search("acm"), ["c1"])
        self.assertEqual(search("%"), [])

    def test_a_request_names_at_most_twenty_ids(self):
        ids = [f"id{number}" for number in range(runs.MAX_IDS + 1)]
        self.assertIsNone(asyncio.run(runs.usable_models(self.database, ids, "can_score")))
        self.assertEqual(self.call(runs.compare_runs, company_id="c1", run_ids=",".join(ids))[0], 400)

    def queued(self, run: str, kind: str = "RESEARCH", provider: str = "STUB") -> Any:
        column = "can_research" if kind == "RESEARCH" else "can_score"
        own = self.primary("c1")  # a run is the run of one property (specs/126-properties/spec.md)
        sql = f"INSERT INTO ai_run (id, property_id, kind, ai_model_id, status, run_trigger) SELECT ?, ?, ?, id, 'QUEUED', 'MANUAL' FROM ai_model WHERE provider = ? AND {column} = 1 ORDER BY sort_order LIMIT 1"
        self.put(sql, run, own, kind, provider)
        return type("Env", (), {"DB": self.database})()

    def said(self, run: str) -> str:
        return str(self.get("SELECT status || ': ' || COALESCE(error, '') FROM ai_run WHERE id = ?", run)[0])

    def test_a_research_run_with_no_facts_fails(self):
        env = self.queued("r1")
        with unittest.mock.patch.object(api.ai, "clean_facts", return_value=[]):
            self.assertTrue(asyncio.run(runs.process_run(env, "r1")))
        self.assertEqual(self.said("r1"), "FAILED: The research found no facts about the company")

    def test_a_scoring_run_fails_when_no_answer_can_be_used_and_not_when_there_is_none(self):
        class Says:
            def __init__(self, answers: list[Any]) -> None:
                self.answers = answers

            async def score(self, env: Any, model: Any, criteria: Any, material: str) -> Any:
                return {"answers": self.answers}

        wrong = [{"criterion_id": "no-such-question", "value": "YES"}]
        for run, answers, said in (("r1", wrong, "FAILED: None of the model's answers could be used"), ("r2", [], "SUCCEEDED: ")):
            env = self.queued(run, "SCORING", "CLAUDE")
            with unittest.mock.patch.dict(api.ai.ADAPTERS, {"CLAUDE": Says(answers)}):
                self.assertTrue(asyncio.run(runs.process_run(env, run)))
            self.assertEqual(self.said(run), said)

    def test_a_scoring_model_s_no_needs_words_of_the_material(self):
        """specs/140-published-evidence/spec.md, FR-005: for every yes-or-no question, also one with no fact. A YES needs none, but one about
        recent posts needs a recent date, and one about the phone a word on its hours."""
        checkout, blog, leads, near, news, phone = (f"00000000-0000-4000-8000-000000000{number}" for number in ("220", "229", "214", "101", "231", "224"))
        self.put("INSERT INTO enrichment_fact (id, property_id, key, value, source) VALUES ('f1', 'p-c1', 'opening', 'Call us to order, 9 am to 5 pm', 'AI')")

        class Says:
            async def score(self, env: Any, model: Any, criteria: Any, material: str) -> Any:
                return {
                    "answers": [
                        {"criterion_id": checkout, "value": "NO", "probability": 0.9, "rationale": "They sell by phone.", "quote": "call us to order"},
                        {"criterion_id": blog, "value": "NO", "probability": 0.8, "rationale": "No blog was seen.", "quote": "No blog was seen"},
                        {"criterion_id": leads, "value": "NO", "rationale": "Nothing says so."},
                        {"criterion_id": near, "value": "YES"},
                        {"criterion_id": news, "value": "YES", "rationale": "They opened a shop."},  # and no date is given (FR-013)
                        {"criterion_id": phone, "value": "YES"},  # and only limited hours are given (FR-014)
                    ]
                }

        env = self.queued("r1", "SCORING", "CLAUDE")
        with unittest.mock.patch.dict(api.ai.ADAPTERS, {"CLAUDE": Says()}):
            self.assertTrue(asyncio.run(runs.process_run(env, "r1")))
        kept = {row[0]: tuple(row)[1:] for row in self.database.link.execute("SELECT criterion_id, value, rationale FROM ai_run_answer WHERE ai_run_id = 'r1'")}
        self.assertEqual(kept, {checkout: ("NO", 'They sell by phone. The evidence: "call us to order"'), near: ("YES", None)})
        self.assertIn("(0 weak evidence, 0 not sure, 2 NO with nothing published that shows it)", " ".join(self.entries()))
        left = self.database.link.execute("SELECT criterion_id, reason, leaning, leaning_probability, note, question FROM ai_run_unknown ORDER BY criterion_id").fetchall()
        self.assertEqual([tuple(row)[:4] for row in left], [(leads, "NO_EVIDENCE", "NO", None), (phone, None, "YES", None), (blog, "NO_EVIDENCE", "NO", 0.8), (news, None, "YES", None)])
        self.assertIn("The model said: No blog was seen.", left[2][4])
        self.assertIn("Do they publish articles regularly?", left[2][5])

    def test_a_decision_model_s_no_is_kept_by_its_mark(self):
        """specs/140-published-evidence/spec.md, FR-006: it quotes nothing, and its adapter has asked it for the evidence."""
        near = "00000000-0000-4000-8000-000000000101"

        class Says:
            async def score(self, env: Any, model: Any, criteria: Any, material: str) -> Any:
                marks = {near: {"basis": "STRONG", "evidence": 0.8, "evidence_needed": 0.7}}
                return {"answers": [{"criterion_id": near, "value": "NO"}], "marks": marks}

        env = self.queued("r1", "SCORING", "CLAUDE")
        with unittest.mock.patch.dict(api.ai.ADAPTERS, {"CLAUDE": Says()}):
            self.assertTrue(asyncio.run(runs.process_run(env, "r1")))
        self.assertEqual(self.get("SELECT value FROM ai_run_answer WHERE ai_run_id = 'r1'"), ["NO"])

    def test_a_person_s_no_needs_no_quote(self):
        """specs/140-published-evidence/spec.md, FR-007: code answers from the person's fact, and no model is asked."""
        checkout = "00000000-0000-4000-8000-000000000220"
        self.put("INSERT INTO enrichment_fact (id, property_id, key, value, source) VALUES ('f1', 'p-c1', 'online_checkout', 'NO', 'MANUAL')")
        env = self.queued("r1", "SCORING", "STUB")
        self.assertTrue(asyncio.run(runs.process_run(env, "r1")))
        self.assertEqual(self.get("SELECT value FROM ai_run_answer WHERE ai_run_id = 'r1' AND criterion_id = ?", checkout), ["NO"])

    def test_a_question_left_unknown_is_shown_with_its_note_and_is_no_answer(self):
        asked: list[str] = []

        class WeakNo:
            async def score(self, env: Any, model: Any, criteria: Any, material: str) -> Any:
                asked.extend(row["id"] for row in criteria if row["answer_type"] == "YES_NO")
                return {"answers": [{"criterion_id": asked[0], "value": "YES"}], "unknown": [{"criterion_id": asked[1], "note": "weak", "reason": "WEAK_EVIDENCE", "leaning": "NO", "leaning_probability": 0.9, "evidence": 0.1, "evidence_needed": 0.7, "question": "As asked?"}]}

        env = self.queued("r1", "SCORING", "CLAUDE")
        with unittest.mock.patch.dict(api.ai.ADAPTERS, {"CLAUDE": WeakNo()}):
            self.assertTrue(asyncio.run(runs.process_run(env, "r1")))
        self.assertEqual(self.get("SELECT criterion_id FROM ai_run_answer WHERE ai_run_id = 'r1'"), [asked[0]])
        self.assertIn("1 left unknown, each with a note on the run (1 weak evidence, 0 not sure)", self.entries()[-1])
        status, shown = self.call(runs.get_run, run_id="r1")
        self.assertEqual(status, 200)
        self.assertEqual({row["criterion_id"]: row["value"] for row in shown["answers"]}, {asked[0]: "YES", asked[1]: None})
        left = next(row for row in shown["answers"] if row["value"] is None)
        self.assertEqual(left["rationale"], "weak No research report was scored, only the company's own facts.")
        self.assertEqual([left[column] for column in runs.DETAIL_COLUMNS], [None, None, None, None, "WEAK_EVIDENCE", "NO", 0.9, 0.1, 0.7, "As asked?"])
        self.assertEqual([shown[name] for name, _, _, _ in runs.RUN_COUNTS], [0, 0, 0, 1, 1, 0, 0])
        status, compared = self.call(runs.compare_runs, company_id="c1", run_ids="r1")
        own = {row["criterion_id"]: row["runs"]["r1"] for row in compared["items"]}
        self.assertEqual((status, own[asked[1]]["value"], own[asked[1]]["rationale"]), (200, None, left["rationale"]))
        # Applying the run makes no answer of it.
        self.assertEqual(self.call(runs.apply_run, run_id="r1")[0], 200)
        self.assertEqual(self.get("SELECT criterion_id FROM rubric_answer WHERE property_id IN (SELECT id FROM property WHERE company_id = 'c1')"), [asked[0]])

    def test_a_run_records_what_each_answer_rests_on_and_the_numbers_of_each_kind(self):
        class Judge:
            async def score(self, env: Any, model: Any, criteria: Any, material: str) -> Any:
                one, two = [row["id"] for row in criteria if row["answer_type"] == "YES_NO"][:2]
                marks = {one: {"basis": "STRONG", "evidence": 0.9, "evidence_needed": 0.7}, two: {"basis": "WEAK", "evidence": 0.2, "evidence_needed": 0.7}}
                # What an answer says of itself is never believed.
                return {"answers": [{"criterion_id": one, "value": "YES", "basis": "FACT"}, {"criterion_id": two, "value": "YES"}], "marks": marks}

        env = self.queued("r1", "SCORING", "CLAUDE")
        self.put("INSERT INTO enrichment_fact (id, property_id, key, value, source) VALUES ('f1', 'p-c1', 'uptime_percent', '100', 'UPTIME_CHECK')")
        with unittest.mock.patch.dict(api.ai.ADAPTERS, {"CLAUDE": Judge()}):
            self.assertTrue(asyncio.run(runs.process_run(env, "r1")))
        self.assertEqual(self.get("SELECT basis FROM ai_run_answer WHERE ai_run_id = 'r1' ORDER BY basis"), ["FACT", "STRONG", "WEAK"])
        self.assertEqual(self.get("SELECT COUNT(*) FROM ai_run_answer WHERE ai_run_id = 'r1' AND question IS NULL"), [0])
        self.assertIn("3 answers (1 on strong evidence, 1 on weak evidence, 1 from facts);", self.entries()[-1])
        shown = self.call(runs.get_run, run_id="r1")[1]
        self.assertEqual([shown[name] for name, _, _, _ in runs.RUN_COUNTS], [1, 1, 1, 0, 0, 0, 0])
        stats = self.call(api.model_stats)[1]["items"][0]
        self.assertEqual([stats[name] for name, _, _, _ in runs.RUN_COUNTS], [1, 1, 1, 0, 0, 0, 0])

    def test_code_takes_a_judged_answer_from_its_fact_and_asks_no_model_for_it(self):
        asked: list[str] = []

        class Notes:
            async def score(self, env: Any, model: Any, criteria: Any, material: str) -> Any:
                asked.extend(str(row["enrichment_key"]) for row in criteria)
                return {"answers": []}

        env = self.queued("r0")
        self.put("UPDATE ai_run SET status = 'SUCCEEDED' WHERE id = 'r0'")
        for number, (key, value) in enumerate((("has_website", "YES"), ("core_web_vitals_mobile", "FAIL"), ("website_provider", "agency"), ("employee_count", "about ten"), ("https", "YES"), ("https", "NO"), ("pagespeed_mobile", "40"), ("pagespeed_mobile", "97"))):
            self.put("INSERT INTO ai_run_fact (id, ai_run_id, key, value) VALUES (?, 'r0', ?, ?)", f"fact{number}", key, value)
        self.put("INSERT INTO ai_run_fact (id, ai_run_id, key, value, source_url, notes) VALUES ('blog', 'r0', 'regular_blog', 'NO', 'https://medium.com/@acme', 'On Medium; the newest post is from 2024-03-01')")
        self.put("INSERT INTO enrichment_fact (id, property_id, key, value, source) VALUES ('f1', 'p-c1', 'mobile_friendly', 'NO', 'MANUAL')")
        # What a person entered beats what the research says.
        self.put("INSERT INTO enrichment_fact (id, property_id, key, value, source) VALUES ('f2', 'p-c1', 'has_website', 'NO', 'MANUAL')")
        env = self.queued("r1", "SCORING", "CLAUDE")
        self.put("UPDATE ai_run SET input_run_id = 'r0' WHERE id = 'r1'")
        with unittest.mock.patch.dict(api.ai.ADAPTERS, {"CLAUDE": Notes()}):
            self.assertTrue(asyncio.run(runs.process_run(env, "r1")))
        rows = self.database.link.execute(
            "SELECT c.enrichment_key, a.value, a.basis, a.rationale FROM ai_run_answer a JOIN rubric_criterion c ON c.id = a.criterion_id WHERE a.ai_run_id = 'r1'"
        ).fetchall()
        got = {row[0]: (row[1], row[2]) for row in rows}
        self.assertEqual(got, {"has_website": ("NO", "FACT"), "core_web_vitals_mobile": ("NO", "FACT"), "website_provider": ("AGENCY", "FACT"), "mobile_friendly": ("NO", "FACT"), "regular_blog": ("NO", "FACT")})
        said = {row[0]: row[3] for row in rows}
        self.assertTrue(said["has_website"].endswith('It is a fact that a person entered. The research that was scored says "YES", which differs.'))
        # Where the two differ is stored, shown on the run, and said in the timeline; nowhere else.
        shown = self.call(runs.get_run, run_id="r1")[1]["answers"]
        self.assertEqual([row["research_value"] for row in shown if row["research_value"]], ["YES"])
        self.assertIn("the research differs from a fact that a person entered for 1:", self.entries()[-1])
        self.assertIn("(the entered fact NO, the research YES)", self.entries()[-1])
        self.assertIn("from the research that was scored. The research was by", said["core_web_vitals_mobile"])
        self.assertTrue(said["mobile_friendly"].endswith("It is a fact that a person entered."))
        # The explanation says where the blog was found (specs/138-regular-blog/spec.md, FR-008).
        self.assertIn("the fact regular_blog is NO. On Medium; the newest post is from 2024-03-01. Source: Medium, https://medium.com/@acme It is from the research", said["regular_blog"])
        # A fact that is no answer, and a key the research gives two values for, are left to the model.
        self.assertEqual({"employee_count", "https"} - set(asked), set())
        self.assertEqual(set(got) & set(asked), set())

    def test_a_fact_whose_value_a_person_changes_becomes_theirs(self):
        self.put("INSERT INTO enrichment_fact (id, property_id, key, value, source) VALUES ('f9', 'p-c1', 'https', 'YES', 'AI')")
        source = "SELECT source FROM enrichment_fact WHERE id = 'f9'"
        self.assertEqual(self.call(api.update_fact, fact_id="f9", body={"notes": "seen"})[0], 200)
        self.assertEqual(self.get(source), ["AI"])
        self.assertEqual(self.call(api.update_fact, fact_id="f9", body={"value": "no"})[0], 200)
        self.assertEqual(self.get(source), ["MANUAL"])

    def test_a_proposals_job_uses_again_only_the_runs_that_a_proposals_job_made(self):
        stub = self.get("SELECT id FROM ai_model WHERE provider = 'STUB' LIMIT 1")[0]
        # A comparison that was asked for a moment ago, with no requester, as a service token leaves it.
        self.primary("c1")
        done = "INSERT INTO ai_run (id, property_id, kind, ai_model_id, status, input_run_id, finished_at, run_trigger) VALUES (?, 'p-c1', ?, ?, 'SUCCEEDED', ?, strftime('%Y-%m-%dT%H:%M:%SZ','now'), 'MANUAL')"
        self.put(done, "asked-r", "RESEARCH", stub, None)
        self.put(done, "asked-s", "SCORING", stub, "asked-r")
        env = type("Env", (), {"DB": self.database})()
        settings = {"proposal.reuse_minutes": "60"}

        problem, first, _ = asyncio.run(proposals.fresh_scores(env, "a1", "c1", "p-c1", settings, stub=True))
        self.assertIsNone(problem)
        made = {run["id"] for run in first}
        self.assertEqual(made & {"asked-r", "asked-s"}, set())
        self.assertEqual([(run["kind"], run["run_trigger"], run.get("reused")) for run in first], [("RESEARCH", "AGREEMENT_COMPLETED", None), ("SCORING", "AGREEMENT_COMPLETED", None)])
        self.assertEqual(self.get("SELECT applied_at FROM ai_run WHERE id = 'asked-s'"), [None])
        # A second delivery uses the job's own runs, and pays for none.
        _, second, _ = asyncio.run(proposals.fresh_scores(env, "a1", "c1", "p-c1", settings, stub=True))
        self.assertEqual(({run["id"] for run in second}, [run["reused"] for run in second]), (made, [True, True]))

    def test_what_carmen_knows_names_the_research_and_a_tied_fact(self):
        searched = runs.research_words({"label": "Claude", "web_search": 1, "search_count": 1})
        self.assertEqual(searched, "The research was by Claude, with 1 web search.")
        self.assertIn("cannot search the web", runs.research_words({"label": "DeepSeek", "web_search": 0, "search_count": None}))
        tied = {"enrichment_key": "pagespeed_mobile"}
        self.assertEqual(runs.what_carmen_knows({}, searched, []), searched)
        self.assertIn("pagespeed_mobile, which was not among the facts", runs.what_carmen_knows(tied, searched, []))
        self.assertIn('which was given as "95"', runs.what_carmen_knows(tied, searched, [{"key": "pagespeed_mobile", "value": 95}]))

    def test_applying_a_run_keeps_every_current_answer_that_the_run_does_not_replace(self):
        one, two, three = self.get("SELECT id FROM rubric_criterion WHERE answer_type = 'YES_NO' AND active = 1 ORDER BY id LIMIT 3")
        self.primary("c1")
        mine = "INSERT INTO rubric_answer (property_id, criterion_id, value, points, source, answered_by) VALUES ('p-c1', ?, 'NO', 0, 'MANUAL', 'u1')"
        self.put(mine, one)
        self.put(mine, two)
        self.put("INSERT INTO rubric_answer (property_id, criterion_id, value, points, source) VALUES ('p-c1', ?, 'YES', 1, 'AI')", three)

        class OnlyTwo:
            async def score(self, env: Any, model: Any, criteria: Any, material: str) -> Any:
                return {"answers": [{"criterion_id": two, "value": "YES"}]}

        env = self.queued("r1", "SCORING", "CLAUDE")
        with unittest.mock.patch.dict(api.ai.ADAPTERS, {"CLAUDE": OnlyTwo()}):
            self.assertTrue(asyncio.run(runs.process_run(env, "r1")))
        self.assertEqual(self.call(runs.apply_run, run_id="r1")[0], 200)
        left = self.database.link.execute("SELECT criterion_id, value, source FROM rubric_answer WHERE property_id IN (SELECT id FROM property WHERE company_id = 'c1')").fetchall()
        # What a person set stays, also where the run answers otherwise, and the run says so. An earlier run's stays too.
        self.assertEqual({row[0]: (row[1], row[2]) for row in left}, {one: ("NO", "MANUAL"), two: ("NO", "MANUAL"), three: ("YES", "AI")})
        kept = self.database.link.execute("SELECT criterion_id, kept_reason, kept_value FROM ai_run_answer WHERE ai_run_id = 'r1'").fetchall()
        self.assertEqual([tuple(row) for row in kept], [(two, "ENTERED", "NO")])
        self.assertEqual(self.call(api.model_stats)[0], 200)

    def test_only_a_model_of_the_adapter_that_searches_directly_has_web_search(self):
        self.assertEqual(self.get("SELECT DISTINCT provider FROM ai_model WHERE web_search = 1"), ["CLAUDE"])
        self.assertEqual(api.ai.claude_search_body("any-claude-model", "p", 5)["tools"][0]["allowed_callers"], ["direct"])

    def test_a_model_that_does_not_finish_in_time_fails_the_run(self):
        class Slow:
            async def research(self, env: Any, model: Any, company: Any) -> Any:
                await asyncio.sleep(30)
                return {}

        env = self.queued("r1")
        with unittest.mock.patch.dict(api.ai.ADAPTERS, {"STUB": Slow()}):
            self.assertTrue(asyncio.run(runs.process_run(env, "r1", 0)))
        self.assertEqual(self.said("r1"), "FAILED: The model did not finish within 0 seconds")

    def test_a_run_the_time_limit_ends_keeps_what_was_paid(self):
        class Slow:
            asked = 0

            async def research(self, env: Any, model: Any, company: Any) -> Any:
                self.asked += 1
                with api.ai.paying([{}], lambda replies: {"input_tokens": 7, "output_tokens": 5}):
                    if self.asked == 1:
                        raise api.ai.BadOutput("not readable")
                    await asyncio.sleep(30)

        env = self.queued("r1")
        with unittest.mock.patch.dict(api.ai.ADAPTERS, {"STUB": Slow()}), unittest.mock.patch.object(runs, "run_seconds", unittest.mock.AsyncMock(return_value=0.05)):
            self.assertTrue(asyncio.run(runs.process_run(env, "r1")))
        self.assertIn("did not finish within", self.said("r1"))
        # Both askings: the one that could not be read, and the one the limit ended.
        self.assertEqual(tuple(self.database.link.execute("SELECT input_tokens, output_tokens FROM ai_run WHERE id = 'r1'").fetchone()), (14, 10))

    def test_the_time_a_run_may_take_is_a_setting_with_a_fallback(self):
        for stored, seconds in (("300", 300), ("45", 45), ("5000", 600), ("nonsense", runs.RUN_SECONDS)):
            self.put("UPDATE setting SET value = ? WHERE key = 'ai.run.timeout_seconds'", stored)
            self.assertEqual(asyncio.run(runs.run_seconds(self.database, "r1")), seconds, stored)

    def test_a_job_with_no_time_left_tries_no_model(self):
        models = [{"id": "x", "label": "X"}]
        with unittest.mock.patch.object(proposals, "proposal_log") as log:
            found = asyncio.run(proposals.first_success(None, "a1", "c1", "p-c1", "RESEARCH", models, [], proposals.time.monotonic() + 10))
        self.assertIsNone(found)
        self.assertEqual(log.call_args.args[1], "out_of_time")

    def test_a_model_the_code_cannot_run_is_not_enabled_and_a_bad_price_is_refused(self):
        gpt = model_uuid("02")
        for body in ({"model_id": "@cf/unknown/model"}, {"provider": "WORKERS_AI_DECISION"}, {"input_usd_per_mtok": -1}, {"output_usd_per_mtok": records.MOST_PRICE + 1}, {"input_usd_per_mtok": float("nan")}, {"input_usd_per_mtok": 10**400}, {"input_usd_per_mtok": "2"}):
            self.assertEqual(self.call(api.update_model, model_id=gpt, body=body)[0], 400, body)
        new = {"provider": "WORKERS_AI", "model_id": "@cf/unknown/model", "label": "New", "can_score": True}
        self.assertEqual(self.call(api.create_model, body=new)[0], 400)

    def test_a_model_that_becomes_another_model_loses_the_old_price(self):
        status, row = self.call(api.update_model, model_id=model_uuid("01"), body={"model_id": "claude-next"})
        self.assertEqual((status, row["input_usd_per_mtok"], row["output_usd_per_mtok"]), (200, None, None))
        status, row = self.call(api.update_model, model_id=model_uuid("01"), body={"model_id": "claude-third", "input_usd_per_mtok": 5})
        self.assertEqual((row["input_usd_per_mtok"], row["output_usd_per_mtok"]), (5.0, None))

    def test_a_price_set_while_a_model_is_renamed_does_not_stay_on_the_new_one(self):
        sonnet = model_uuid("01")
        self.put("UPDATE ai_model SET input_usd_per_mtok = NULL, output_usd_per_mtok = NULL WHERE id = ?", sonnet)
        self.later(f"UPDATE ai_model SET input_usd_per_mtok = 7 WHERE id = '{sonnet}'")
        status, row = self.call(api.update_model, model_id=sonnet, body={"model_id": "claude-next"})
        self.assertEqual((status, row["input_usd_per_mtok"]), (200, None))

    def test_a_model_is_not_enabled_when_it_became_another_model_in_between(self):
        gpt = model_uuid("02")
        self.put("UPDATE ai_model SET active = 0 WHERE id = ?", gpt)
        self.later(f"UPDATE ai_model SET model_id = '@cf/unknown/model' WHERE id = '{gpt}'")
        self.assertEqual(self.call(api.update_model, model_id=gpt, body={"active": True})[0], 400)
        self.assertEqual(self.get("SELECT active FROM ai_model WHERE id = ?", gpt), [0])


def logos_due_condition() -> str:
    """The condition of logos.LOGO_DUE alone, on a property p of a company c."""
    return logos.LOGO_DUE.split(" WHERE ", 1)[1].split(" ORDER BY ")[0]


class Patterns(Harness):
    """The patterns of the sixth audit (specs/078-audit6-patterns/spec.md)."""

    def env(self, sent: list[Any] | None = None) -> Any:
        class Sends:
            async def send(self, message: Any) -> None:
                if sent is not None:
                    sent.append(message)

        return type("Env", (), {"DB": self.database, "RUNS": Sends(), "EMAIL_PROVIDER": "STUB"})()

    def pipeline_agreement(self) -> None:
        self.put("INSERT INTO agreement (id, property_id, type, pipeline_test) VALUES ('a1', 'p-c1', 'SOW', 1)")
        self.stage("c1", "LEAD", "acme.example")

    def job(self, *given: Any, **named: Any) -> None:
        with unittest.mock.patch.object(proposals.logger, "disabled", True):
            asyncio.run(proposals.process_proposals(self.env(), "a1", *given, **named))

    def paid(self) -> tuple[Any, Any]:
        return self.get("SELECT COUNT(*) FROM ai_run")[0], self.get("SELECT COUNT(*) FROM notification")[0]

    # ---- Work from the queue is claimed, and named by its start ----

    def test_a_claim_has_one_holder(self):
        def claim(holder: str, **named: Any) -> str:
            return asyncio.run(core.claim_job(self.database, "work", holder, 10, **named))[0]

        self.assertEqual(claim("a"), "OURS")
        self.assertEqual(claim("a"), "BUSY")  # a second message for the same start
        self.assertEqual(claim("b", redelivered=True), "BUSY")  # another start's repeat takes nothing
        self.assertEqual(claim("a", redelivered=True), "CUT_OFF")
        self.put("UPDATE job_claim SET claimed_at = '2026-01-01T00:00:00.000Z'")
        self.assertEqual(claim("b"), "CUT_OFF")
        self.put("UPDATE job_claim SET done_at = '2026-01-01T00:00:00Z'")
        self.assertEqual(claim("b", once=True), "DONE")
        self.assertEqual(claim("c", once=True), "OURS")

    def test_a_proposals_job_that_another_delivery_works_on_pays_nothing(self):
        self.pipeline_agreement()
        asyncio.run(core.claim_job(self.database, "proposals:a1", "first", 16))
        self.job()
        self.assertEqual(self.paid(), (0, 0))

    def test_the_proposals_email_is_sent_also_when_the_research_step_raises(self):
        self.pipeline_agreement()
        with unittest.mock.patch.object(proposals, "recent_run", side_effect=RuntimeError("D1_ERROR")):
            self.job()
        self.assertEqual(self.paid(), (0, 1))
        self.assertIn("could not be finished", self.get("SELECT body FROM notification")[0])

    def test_a_fresh_start_sends_its_own_email_after_an_older_jobs(self):
        self.pipeline_agreement()
        later = runs.now_ms()
        self.job(True, None, "2026-01-01T10:00:00.000Z")
        self.job(True, None, later)
        self.assertEqual(self.paid(), (4, 2))

    def test_a_scoring_run_that_waits_for_research_at_work_is_not_stuck(self):
        model = self.get("SELECT id FROM ai_model WHERE provider = 'STUB'")[0]
        made = "2026-01-01T00:00:00Z"
        self.put("INSERT INTO ai_run (id, property_id, kind, ai_model_id, status, created_at, started_at, run_trigger) VALUES ('r1', 'p-c1', 'RESEARCH', ?, 'RUNNING', ?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'), 'MANUAL')", model, made)
        self.put("INSERT INTO ai_run (id, property_id, kind, ai_model_id, status, created_at, input_run_id, run_trigger) VALUES ('s1', 'p-c1', 'SCORING', ?, 'QUEUED', ?, 'r1', 'MANUAL')", model, made)
        stuck: Callable[[], list[Any]] = lambda: self.get(runs.STUCK_RUNS, "-60 minutes", "-60 minutes", "-60 minutes")
        self.assertEqual(stuck(), [])
        self.put("UPDATE ai_run SET status = 'SUCCEEDED', finished_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = 'r1'")
        self.assertEqual(stuck(), [])  # its message has only now been sent
        self.put("UPDATE ai_run SET finished_at = ? WHERE id = 'r1'", made)
        self.assertEqual(stuck(), ["s1"])

    def test_a_failed_run_stores_the_tokens_it_paid_for(self):
        self.put("INSERT INTO ai_run (id, property_id, kind, ai_model_id, status, run_trigger) SELECT 'r1', 'p-c1', 'RESEARCH', id, 'QUEUED', 'MANUAL' FROM ai_model WHERE provider = 'STUB'")
        error = api.ai.RunError("cut off", {"input_tokens": 20, "output_tokens": 8, "search_count": 2})
        with unittest.mock.patch.object(api.ai.ADAPTERS["STUB"], "research", side_effect=error), unittest.mock.patch.object(runs.logger, "disabled", True):
            self.assertTrue(asyncio.run(runs.process_run(self.env(), "r1")))
        self.assertEqual(self.get("SELECT status || ' ' || input_tokens || ' ' || output_tokens || ' ' || search_count FROM ai_run WHERE id = 'r1'"), ["FAILED 20 8 2"])

    def test_a_second_message_leaves_a_working_run_alone(self):
        model = self.get("SELECT id FROM ai_model WHERE provider = 'STUB'")[0]
        self.put("INSERT INTO ai_run (id, property_id, kind, ai_model_id, status, run_trigger) VALUES ('r1', 'p-c1', 'RESEARCH', ?, 'RUNNING', 'MANUAL')", model)
        with unittest.mock.patch.object(runs.logger, "disabled", True):
            asyncio.run(runs.process_run(self.env(), "r1"))
            self.assertEqual(self.get("SELECT status FROM ai_run"), ["RUNNING"])
            asyncio.run(runs.process_run(self.env(), "r1", redelivered=True))
        self.assertEqual(self.get("SELECT status FROM ai_run"), ["FAILED"])

    def cut_off(self, holder: str = "dead") -> None:
        """A rescore job that the platform ended: its claim is old and was never finished."""
        asyncio.run(core.claim_job(self.database, scores.RESCORE_CLAIM, holder, 20))
        self.put("UPDATE job_claim SET claimed_at = '2026-01-01T00:00:00.000Z' WHERE key = 'rescore'")

    def rescore_state(self) -> list[Any]:
        return [self.get(f"SELECT value FROM setting WHERE key = 'rescore.{key}'")[0] for key in ("auto", "failures")]

    def test_a_second_rescore_job_waits_and_a_cut_off_one_is_tried_once_more(self):
        self.put("UPDATE setting SET value = '2026-12-01T00:00:00Z x' WHERE key = 'rescore.requested'")
        asyncio.run(core.claim_job(self.database, scores.RESCORE_CLAIM, "other", 20))
        with unittest.mock.patch.object(scores.logger, "disabled", True):
            self.assertEqual(asyncio.run(scores.rescore_job(self.env(), "queue", True)), 0)
            self.assertEqual(self.get("SELECT asked FROM job_claim WHERE key = 'rescore'"), [1])
            self.put("UPDATE job_claim SET claimed_at = '2026-01-01T00:00:00.000Z'")
            self.assertIsNotNone(asyncio.run(scores.rescore_job(self.env(), "queue")))
            self.assertEqual(self.rescore_state(), ["ON", "0"])
            # The retry was given back: a later job that is cut off has its own.
            self.put("UPDATE setting SET value = '2026-12-02T00:00:00Z y' WHERE key = 'rescore.requested'")
            self.cut_off("later")
            self.assertIsNotNone(asyncio.run(scores.rescore_job(self.env(), "queue")))
        self.assertEqual(self.rescore_state(), ["ON", "0"])

    def test_a_rescore_job_cut_off_twice_in_a_row_is_stopped(self):
        self.put("UPDATE setting SET value = '2026-12-01T00:00:00Z x' WHERE key = 'rescore.requested'")
        self.cut_off("m1")

        async def cancelled(request: Any) -> int:
            raise asyncio.CancelledError

        with unittest.mock.patch.object(scores.logger, "disabled", True), unittest.mock.patch.object(outbox.logger, "disabled", True):
            with unittest.mock.patch.object(scores, "rescore_all", cancelled), self.assertRaises(asyncio.CancelledError):
                asyncio.run(scores.process_rescore(self.env(), False, True, "m1"))  # the retry is cut off too
            self.assertEqual(self.rescore_state(), ["ON", "0"])
            self.put("UPDATE job_claim SET claimed_at = '2026-01-01T00:00:00.000Z' WHERE key = 'rescore'")
            self.assertIsNone(asyncio.run(scores.rescore_job(self.env(), "queue")))
        self.assertEqual(self.rescore_state(), ["OFF", "1"])
        self.assertEqual(self.get("SELECT COUNT(*) FROM job_claim WHERE done_at IS NULL"), [0])

    def test_a_recompute_a_person_asks_for_runs_also_after_a_cut_off_job(self):
        self.put("UPDATE setting SET value = '2026-12-01T00:00:00Z x' WHERE key = 'rescore.requested'")
        self.put("UPDATE setting SET value = 'OFF' WHERE key = 'rescore.auto'")
        asyncio.run(core.claim_job(self.database, scores.RESCORE_CLAIM, "dead", 20))
        self.put("UPDATE job_claim SET claimed_at = '2026-01-01T00:00:00.000Z', asked = 1")
        with unittest.mock.patch.object(scores.logger, "disabled", True):
            self.assertIsNotNone(asyncio.run(scores.rescore_job(self.env(), "queue", True)))
        self.assertEqual(self.get("SELECT value FROM setting WHERE key = 'rescore.requested'"), [""])
        self.assertEqual(self.get("SELECT asked FROM job_claim WHERE key = 'rescore'"), [0])

    def test_the_repeat_of_a_cancelled_rescore_delivery_frees_its_claim_at_once(self):
        self.put("UPDATE setting SET value = '2026-12-01T00:00:00Z x' WHERE key = 'rescore.requested'")
        asyncio.run(core.claim_job(self.database, scores.RESCORE_CLAIM, "m1", 20))  # the delivery that was cancelled
        asyncio.run(core.claim_job(self.database, scores.RESCORE_CLAIM, "m2", 20, ask=True))  # a person asks meanwhile
        sent: list[Any] = []
        with unittest.mock.patch.object(scores.logger, "disabled", True), unittest.mock.patch.object(outbox.logger, "disabled", True):
            asyncio.run(scores.process_rescore(self.env(sent), True, True, "m1"))
        self.assertEqual(self.get("SELECT done_at IS NOT NULL FROM job_claim WHERE key = 'rescore'"), [1])
        self.assertEqual(self.get("SELECT value FROM setting WHERE key = 'rescore.failures'"), ["0"])  # tried once more, and it worked
        self.assertEqual(self.get("SELECT value FROM setting WHERE key = 'rescore.requested'"), [""])  # the person's request is answered
        self.assertEqual(sent, [])

    def test_a_recompute_asked_for_while_a_job_fails_is_queued_again(self):
        self.put("UPDATE setting SET value = '2026-12-01T00:00:00Z x' WHERE key = 'rescore.requested'")
        sent: list[Any] = []
        env = self.env(sent)

        async def fails(request: Any) -> int:
            await core.claim_job(self.database, scores.RESCORE_CLAIM, "person", 20, ask=True)
            raise RuntimeError("the database is away")

        with unittest.mock.patch.object(scores, "rescore_all", fails), unittest.mock.patch.object(scores.logger, "disabled", True), unittest.mock.patch.object(outbox.logger, "disabled", True):
            self.assertIsNone(asyncio.run(scores.rescore_job(env, "queue")))
        self.assertEqual(sent, [{"rescore": True, "force": True}])
        self.assertEqual(self.get("SELECT value FROM setting WHERE key = 'rescore.failures'"), ["1"])  # the failure stays counted

    def test_an_edit_that_comes_to_nothing_leaves_no_entry(self):
        self.put("INSERT INTO agreement (id, property_id, type, status, terminated_at, owner_id) VALUES ('a1', 'p-c1', 'SOW', 'TERMINATED', '2026-11-01T00:00:00Z', 'u1')")
        self.assertEqual(self.call(api.update_agreement, "u1", agreement_id="a1", body={"terminated_at": None})[0], 200)
        self.assertEqual(self.entries(), [])
        self.assertEqual(asyncio.run(core.audit(core.job_request(self.env(), "test"), "the agreement", "c1", {}, {})), [])

    def test_a_chosen_run_that_another_result_keeps_out_says_so(self):
        self.pipeline_agreement()
        model = self.get("SELECT id FROM ai_model WHERE provider = 'STUB'")[0]
        self.put("INSERT INTO ai_run (id, property_id, kind, ai_model_id, status, finished_at, run_trigger) VALUES ('s1', 'p-c1', 'SCORING', ?, 'SUCCEEDED', '2026-01-01T00:00:00Z', 'MANUAL')", model)

        async def kept(*given: Any, **named: Any) -> tuple[None, list[Any], str]:
            return None, [], "APPLIED"

        chosen = {"run_id": "s1", "test": False, "by": None, "at": runs.now_ms()}
        with unittest.mock.patch.object(proposals, "apply_scoring", kept):
            self.job(False, chosen)
        self.assertIn("Another result has been applied", self.get("SELECT body FROM notification")[0])

    # ---- A delete holds all that it records ----

    def test_every_delete_holds_every_field_of_its_record(self):
        self.put("INSERT INTO contact (id, company_id, name) VALUES ('p1', 'c1', 'Ann')")
        self.put("INSERT INTO activity (id, company_id, kind, body) VALUES ('n1', 'c1', 'CALL', 'Seen')")
        self.put("INSERT INTO enrichment_fact (id, property_id, key, value, source) VALUES ('f1', 'p-c1', 'founded', '1999', 'MANUAL')")
        self.put("INSERT INTO deal (id, property_id, name, stage, owner_id) VALUES ('d1', 'p-c1', 'Renewal', 'QUALIFYING', 'u1')")
        self.put("INSERT INTO task (id, company_id, title, owner_id) VALUES ('t1', 'c1', 'Call', 'u1')")
        self.put("INSERT INTO agreement (id, property_id, type, owner_id) VALUES ('a1', 'p-c1', 'SOW', 'u1')")
        self.put("INSERT INTO property (id, company_id, website, domain, kind, stage, disqualified_reason, ownership) VALUES ('x1', 'c1', 'https://shop.c1.com', 'shop.c1.com', 'OWN_SUBDOMAIN', 'DISQUALIFIED', 'Closed', 'CONFIRMED')")
        cases = (
            (api.delete_contact, "contact_id", "p1", "contact", records.CONTACT_FIELDS),
            (api.delete_activity, "activity_id", "n1", "activity", records.ACTIVITY_FIELDS),
            (api.delete_fact, "fact_id", "f1", "enrichment_fact", records.FACT_FIELDS),
            (api.delete_deal, "deal_id", "d1", "deal", records.DEAL_FIELDS),
            (api.delete_task, "task_id", "t1", "task", records.TASK_FIELDS),
            (api.delete_agreement, "agreement_id", "a1", "agreement", records.AGREEMENT_FIELDS),
            (api.delete_document, "document_id", "o1", "document", ("content_type", "size_bytes", "sha256", "agreement_id")),
            (api.delete_company, "company_id", "c2", "company", records.COMPANY_FIELDS),
            (properties.delete_property, "property_id", "x1", "property", records.PROPERTY_FIELDS),
        )
        # Every delete of the API is a case here. An undo of an import is no delete of one record: it holds UNTOUCHED.
        every: list[Any] = list(api.app.routes)
        routes: set[str] = {route.endpoint.__name__ for route in every if "DELETE" in getattr(route, "methods", ())}
        self.assertEqual(routes - {case[0].__name__ for case in cases}, {"undo_import"})
        self.put("INSERT INTO document (id, company_id, r2_key, file_name, content_type, size_bytes, sha256, uploaded_by) VALUES ('o1', 'c1', 'c1/o1', 'a.pdf', 'application/pdf', 1, 'x', 'u1')")

        class Bucket:
            async def delete(self, key: str) -> None:
                return None

        for handler, name, row, table, fields in cases:
            held: set[str] = set()

            def guard(database: Any, of: str, row_id: str, before: Any, after: Any) -> Any:
                held.update(after)
                return real(database, of, row_id, before, after)

            real = core.edit_guard
            with unittest.mock.patch.object(core, "edit_guard", guard), unittest.mock.patch.object(api, "edit_guard", guard), unittest.mock.patch.object(api, "bucket", unittest.mock.Mock(return_value=Bucket())), unittest.mock.patch.object(api.logos, "remove", unittest.mock.AsyncMock()), unittest.mock.patch.object(properties.logos, "remove", unittest.mock.AsyncMock()):
                self.assertEqual(self.call(handler, "u1", **{name: row})[0], 204, table)
            columns = {column[1] for column in self.database.link.execute(f"PRAGMA table_info({table})")}
            self.assertEqual(sorted((set(fields) & columns) - held - {"company_id"}), [], table)

    def test_a_fact_renamed_while_it_is_deleted_is_read_again(self):
        self.primary("c1")
        self.put("INSERT INTO enrichment_fact (id, property_id, key, value, source) VALUES ('f1', 'p-c1', 'cms', 'x', 'MANUAL')")
        self.later("UPDATE enrichment_fact SET key = 'host' WHERE id = 'f1'")
        self.assertEqual(self.call(api.delete_fact, "u1", fact_id="f1")[0], 204)
        self.assertEqual(self.get("SELECT key FROM fact_cleared"), ["host"])
        self.assertIn("the fact host", self.entries()[-1].lower())

    # ---- One rule on both paths, held at the end by the database ----

    def test_a_terminated_agreement_always_says_when(self):
        self.put("INSERT INTO agreement (id, property_id, type, owner_id) VALUES ('a1', 'p-c1', 'SOW', 'u1')")
        self.assertEqual(self.call(api.update_agreement, "u1", agreement_id="a1", body={"status": "TERMINATED", "terminated_at": None})[0], 200)
        (when,) = self.get("SELECT terminated_at FROM agreement")
        self.assertTrue(when)
        self.call(api.update_agreement, "u1", agreement_id="a1", body={"terminated_at": None})
        self.assertEqual(self.get("SELECT terminated_at FROM agreement"), [when])
        self.call(api.update_agreement, "u1", agreement_id="a1", body={"status": "SENT", "terminated_at": when})
        self.assertEqual(self.get("SELECT terminated_at FROM agreement"), [None])
        # No other status takes one, in an edit that leaves the status alone or in a create.
        self.assertEqual(self.call(api.update_agreement, "u1", agreement_id="a1", body={"terminated_at": "2026-12-01"})[0], 200)
        self.assertEqual(self.call(api.create_agreement, body={"company_id": "c1", "type": "SOW", "status": "SENT", "terminated_at": "2026-12-01"})[0], 201)
        self.assertEqual(self.get("SELECT terminated_at FROM agreement"), [None, None])
        # A date for a terminated agreement is not written once it is no longer terminated.
        self.put("UPDATE agreement SET status = 'TERMINATED', terminated_at = '2026-11-01T00:00:00Z' WHERE id = 'a1'")
        self.later("UPDATE agreement SET status = 'SENT', terminated_at = NULL WHERE id = 'a1'")
        self.call(api.update_agreement, "u1", agreement_id="a1", body={"terminated_at": "2026-12-01"})
        self.assertEqual(self.get("SELECT terminated_at FROM agreement WHERE id = 'a1'"), [None])

        # The database refuses it too, from a writer that skips the handlers.
        for sql in ("UPDATE agreement SET terminated_at = '2026-12-01' WHERE id = 'a1'",
                    "INSERT INTO agreement (id, property_id, type, status, terminated_at, owner_id) VALUES ('a9', 'p-c1', 'SOW', 'SENT', '2026-12-01', 'u1')"):
            with self.assertRaisesRegex(sqlite3.IntegrityError, "CHECK constraint failed"):
                self.put(sql)

    def test_agreements_never_form_a_circle(self):
        for row in ("a1", "a2", "a3"):
            self.put("INSERT INTO agreement (id, property_id, type, owner_id) VALUES (?, 'p-c1', 'SOW', 'u1')", row)
        self.put("UPDATE agreement SET parent_agreement_id = 'a2' WHERE id = 'a1'")
        self.put("UPDATE agreement SET parent_agreement_id = 'a3' WHERE id = 'a2'")
        with unittest.mock.patch.object(core.logger, "disabled", True):
            self.assertEqual(self.call(api.update_agreement, "u1", agreement_id="a3", body={"parent_agreement_id": "a1"})[0], 400)

    # ---- A column the contract names is one the answer holds ----

    def test_a_run_is_read_with_every_column_its_model_names(self):
        selected = {column[0] for column in self.database.link.execute(runs.RUN_SELECT + " LIMIT 0").description}
        self.assertEqual(sorted(set(models.AiRun.model_fields) - selected), [])

    # ---- The runtime's limits ----

    def test_a_site_the_site_check_rules_block_is_not_called_unless_a_test_made_it(self):
        """specs/125-run-rules/spec.md, FR-003: reserved names and IP addresses are not called by the uptime and logo checks.
        The pipeline's companies are, so that the smoke test checks a name under .example, which never resolves."""
        self.stage("c1", "LEAD", "acme.example")
        self.stage("c2", "LEAD", "10.0.0.7")
        self.put("UPDATE property SET website = 'https://acme.example' WHERE id = 'p-c1'")
        self.put("UPDATE property SET website = 'http://10.0.0.7' WHERE id = 'p-c2'")
        called: list[str] = []

        async def checked(url: str) -> dict[str, Any]:
            called.append(url)
            return {"up": 1}

        with unittest.mock.patch.object(pages, "check_site", checked):
            self.assertEqual((asyncio.run(uptime.uptime_checks(self.env(), {})), called), (0, []))
            self.put("UPDATE company SET pipeline_test = 1 WHERE id = 'c1'")
            self.assertEqual((asyncio.run(uptime.uptime_checks(self.env(), {})), called), (1, ["https://acme.example"]))
        self.assertEqual(self.get(f"SELECT p.id FROM property p JOIN company c ON c.id = p.company_id WHERE {logos_due_condition()}"), ["p-c1"])

    def test_no_more_sites_are_checked_at_once_than_the_runtime_sends(self):
        for number in range(20):
            self.put("INSERT INTO company (id, name) VALUES (?, ?)", f"s{number}", f"S{number}")
            self.stage(f"s{number}", "LEAD", f"s{number}.com")
            self.put("UPDATE property SET website = ? WHERE id = ?", f"https://s{number}.com", f"p-s{number}")
        now, most = [0], [0]

        async def checked(url: str) -> dict[str, Any]:
            now[0] += 1
            most[0] = max(most[0], now[0])
            await asyncio.sleep(0)
            now[0] -= 1
            return {"up": 1}

        with unittest.mock.patch.object(pages, "check_site", checked):
            self.assertGreater(asyncio.run(uptime.uptime_checks(self.env(), {})), uptime.FETCHES_AT_ONCE)
        self.assertEqual(most[0], uptime.FETCHES_AT_ONCE)

    def test_every_unsent_message_is_named_in_the_digest(self):
        lists = {"unsent": [{"kind": "RENEWAL_ALERT", "subject": f"S{number}", "status": "FAILED", "created_at": "x"} for number in range(60)]}
        text = notify.digest_sections(lists)
        self.assertIn("S59", text)


class Logos(Harness):
    """specs/102-company-logo/spec.md."""

    PNG = (b"\x89PNG\r\n\x1a\n" + b"0" * 20, "image/png")

    def setUp(self) -> None:
        super().setUp()
        # The logo is the property's (specs/126-properties/spec.md, Part 2d).
        self.stage("c1", "LEAD", "acme.com")
        self.put("UPDATE property SET website = 'https://acme.com' WHERE id = 'p-c1'")
        self.no_website("c2")  # so that c1 is the only company with a site to look at
        self.bucket = unittest.mock.AsyncMock()
        self.asked: list[object] = []
        self.keys: list[str] = []

    def step(self, icon: Any, keep: Any = None) -> int:
        async def find(website: object, most: int) -> Any:
            self.asked.append(website)
            return icon

        async def put(env: Any, property_id: str, found: Any) -> str:
            self.keys.append(f"{property_id}/k{len(self.keys) + 1}")
            await env.LOGOS.put(self.keys[-1], found)
            return self.keys[-1]

        env = type("Env", (), {"DB": self.database, "LOGOS": self.bucket})()
        with unittest.mock.patch.object(pages, "find_icon", find), unittest.mock.patch.object(logos, "keep", keep or put):
            return asyncio.run(logos.logo_checks(env, {}))

    def marks(self) -> list[Any]:
        return self.database.link.execute("SELECT logo_website, logo_at IS NOT NULL, updated_at = created_at, logo_key FROM property WHERE id = 'p-c1'").fetchone()

    def test_an_icon_is_looked_for_once_for_each_website(self):
        self.assertEqual((self.step(self.PNG), tuple(self.marks())), (1, ("https://acme.com", 1, 1, "p-c1/k1")))
        self.bucket.put.assert_awaited_once_with("p-c1/k1", self.PNG)
        self.bucket.delete.assert_not_awaited()
        self.assertEqual((self.step(self.PNG), self.asked), (0, ["https://acme.com"]))  # not asked a second time
        # A new website is looked at again. It has no icon, so the icon of the earlier website goes, the row first.
        self.put("UPDATE property SET website = 'https://new.com', domain = 'new.com' WHERE id = 'p-c1'")
        self.assertEqual((self.step(None), tuple(self.marks())), (1, ("https://new.com", 0, 1, None)))
        self.bucket.delete.assert_awaited_once_with("p-c1/k1")

    def test_a_result_is_not_recorded_for_a_website_that_changed_meanwhile(self):
        self.later("UPDATE property SET website = 'https://other.com' WHERE id = 'p-c1'")
        self.assertEqual((self.step(self.PNG), tuple(self.marks())[:2]), (0, (None, 0)))
        self.bucket.delete.assert_awaited_once_with("p-c1/k1")  # the run that lost deletes what it stored, and nothing else
        self.assertEqual(self.call(logos.fetch_logo, company_id="c2")[0], 409)  # no website
        with unittest.mock.patch.object(pages, "find_icon", unittest.mock.AsyncMock(return_value=None)):
            self.later("UPDATE property SET website = 'https://third.com' WHERE id = 'p-c1'")
            self.assertEqual(self.call(logos.fetch_logo, company_id="c1")[0], 409)
        self.assertEqual(tuple(self.marks())[:2], (None, 0))

    def test_the_second_of_two_runs_changes_nothing(self):
        self.step(self.PNG)
        # Another run read the company while it was due, found nothing, and writes after the first.
        asyncio.run(self.database.batch([self.database.prepare(logos.MARK_DUE).bind("https://acme.com", None, "p-c1")]))
        self.assertEqual(tuple(self.marks()), ("https://acme.com", 1, 1, "p-c1/k1"))

    def test_the_row_names_an_icon_that_is_there_whoever_writes_last(self):
        # A person asks again while the scheduler's result is in: each stores under a key of its own, the
        # row names the last one recorded, and only the one it named before is deleted.
        self.step(self.PNG)
        env = type("Env", (), {"DB": self.database, "LOGOS": self.bucket})()
        scope = {"type": "http", "env": env, "state": {"identity": {"id": "u1", "role": "ADMIN", "machine": False}, "request_id": "test"}}
        with unittest.mock.patch.object(pages, "find_icon", unittest.mock.AsyncMock(return_value=self.PNG)), unittest.mock.patch.object(logos, "keep", unittest.mock.AsyncMock(return_value="c1/again")):
            answer = asyncio.run(logos.fetch_logo(request=api.Request(scope), company_id="c1"))
        self.assertEqual((answer.status_code, self.marks()[3]), (200, "c1/again"))
        self.bucket.delete.assert_awaited_once_with("p-c1/k1")

    def test_a_page_on_a_shared_site_gets_no_logo_and_is_not_asked(self):
        self.put("UPDATE property SET website = 'https://www.facebook.com/acme', domain = NULL, kind = 'PLATFORM_PAGE' WHERE id = 'p-c1'")
        self.assertEqual((self.step(self.PNG), self.asked, tuple(self.marks())[:2]), (1, [], ("https://www.facebook.com/acme", 0)))
        self.bucket.delete.assert_not_awaited()

    def test_an_icon_that_could_not_be_stored_leaves_the_company_due(self):
        self.assertEqual((self.step(self.PNG, unittest.mock.AsyncMock(side_effect=OSError("bucket down"))), tuple(self.marks())[:2]), (0, (None, 0)))

    def test_only_an_image_is_served(self):
        class Piece(bytes):
            def to_bytes(self) -> bytes:
                return bytes(self)

        class Stored:
            def __init__(self, data: bytes) -> None:
                self.data = data

            @property
            async def body(self) -> Any:
                yield Piece(self.data)

        def read(data: bytes | None) -> Any:
            bucket = unittest.mock.AsyncMock()
            bucket.get.return_value = None if data is None else Stored(data)
            scope = {"type": "http", "env": type("Env", (), {"DB": self.database, "LOGOS": bucket})(), "state": {"identity": {"id": "u1"}, "request_id": "test"}}
            return asyncio.run(logos.read_logo(request=api.Request(scope), company_id="c1"))

        self.assertEqual(read(self.PNG[0]).status_code, 404)  # the row names no logo
        self.step(self.PNG)
        answer = read(self.PNG[0])
        self.assertEqual((answer.status_code, answer.media_type, answer.body, answer.headers["x-content-type-options"]), (200, "image/png", self.PNG[0], "nosniff"))
        self.assertEqual((read(b"<script>").status_code, read(None).status_code), (404, 404))

    def test_the_icon_links_of_a_page_are_the_touch_icon_first_and_favicon_last(self):
        html = '<link rel="stylesheet" href="/a.css"><link rel="shortcut icon" href="/s.ico"><link rel="icon" href="data:image/png;base64,AA"><link rel="icon" href="//cdn.acme.com/i.png"><link rel="apple-touch-icon" href="touch.png"><link rel="icon" href="http://10.0.0.1/i.png">'
        self.assertEqual(pages.icon_links("https://acme.com/home/", html), ["https://acme.com/home/touch.png", "https://acme.com/s.ico", "https://acme.com/favicon.ico"])
        self.assertEqual(pages.icon_links("https://acme.com", ""), ["https://acme.com/favicon.ico"])
        for data, kind in ((self.PNG[0], "image/png"), (b"\xff\xd8\xff\xe0", "image/jpeg"), (b"GIF89a", "image/gif"), (b"\x00\x00\x01\x00\x01", "image/x-icon"), (b"RIFF0000WEBPVP8 ", "image/webp"), (b"<svg xmlns", None), (b"<html>", None), (b"", None)):
            self.assertEqual(pages.image_type(data), kind)

    def test_an_icon_is_found_only_on_a_site_that_answers(self):
        async def page(url: str) -> Any:
            return (url, '<link rel="icon" href="/i.png">')

        async def icon(url: str, most: int) -> Any:
            return self.PNG if url.endswith("favicon.ico") else None

        self.assertEqual(asyncio.run(pages.find_icon("acme.com", 9, page, icon)), self.PNG)
        down = unittest.mock.AsyncMock(return_value="https://acme.com: no answer in 10 seconds")
        self.assertIsNone(asyncio.run(pages.find_icon("acme.com", 9, down, icon)))
        self.assertIsNone(asyncio.run(pages.find_icon("localhost", 9, page, icon)))


class GeographicScale(Harness):
    """specs/104-geographic-scale/spec.md: research sets the scale, and never one a person changed."""

    def scale(self) -> tuple[Any, ...]:
        return tuple(self.database.link.execute("SELECT geographic_scale, geographic_scale_by_person, updated_at = created_at FROM company WHERE id = 'c1'").fetchone())

    def fact(self, value: str, observed: str, source: str = "AI") -> None:
        self.put("INSERT INTO enrichment_fact (id, property_id, key, value, source, observed_at) VALUES (?, 'p-c1', 'geographic_scale', ?, ?, ?)", f"f{observed}{source}".lower(), value, source, observed)

    def test_research_sets_the_scale_and_says_so_once(self):
        self.assertEqual(self.scale(), ("UNKNOWN", 0, 1))
        self.fact("regional", "2026-12-01T00:00:00Z")
        self.assertEqual((self.scale(), self.entries()), (("REGIONAL", 0, 1), ["The geographic scale of this company has changed from UNKNOWN to REGIONAL, found by research."]))
        # What is no scale changes nothing, and neither does research that is older than what is stored.
        self.fact("GLOBAL", "2026-12-03T00:00:00Z")
        self.fact("UNKNOWN", "2026-12-04T00:00:00Z")
        self.fact("LOCAL", "2026-11-01T00:00:00Z")
        self.assertEqual((self.scale()[0], len(self.entries())), ("REGIONAL", 1))
        self.fact("NATIONAL", "2026-12-05T00:00:00Z")
        self.assertEqual((self.scale()[0], self.entries()[-1]), ("NATIONAL", "The geographic scale of this company has changed from REGIONAL to NATIONAL, found by research."))
        self.assertRegex(self.get("SELECT id FROM activity")[0], r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-a[0-9a-f]{3}-[0-9a-f]{12}$")

    def test_research_never_replaces_a_scale_a_person_changed(self):
        self.fact("LOCAL", "2026-12-01T00:00:00Z")
        status, row = self.call(api.update_company, company_id="c1", body={"geographic_scale": "NATIONAL"})
        self.assertEqual((status, row["geographic_scale"], row["geographic_scale_by_person"]), (200, "NATIONAL", 1))
        self.fact("INTERNATIONAL", "2026-12-09T00:00:00Z")
        self.assertEqual(self.scale()[:2], ("NATIONAL", 1))
        self.assertNotIn("by_person", " ".join(self.entries()))  # the mark is no part of the entry a person reads
        # Also back to UNKNOWN: it is still what a person said.
        self.call(api.update_company, company_id="c1", body={"geographic_scale": "UNKNOWN"})
        self.fact("LOCAL", "2026-12-10T00:00:00Z")
        self.assertEqual(self.scale()[:2], ("UNKNOWN", 1))
        self.assertEqual(self.call(api.update_company, company_id="c1", body={"geographic_scale": "GLOBAL"})[0], 400)

    def test_a_person_who_names_the_scale_the_company_has_keeps_it(self):
        # "Do not guess": UNKNOWN on a company that is UNKNOWN changes no value, and is the person's from then on.
        status, row = self.call(api.update_company, company_id="c1", body={"geographic_scale": "UNKNOWN"})
        self.assertEqual((status, row["geographic_scale"], row["geographic_scale_by_person"]), (200, "UNKNOWN", 1))
        self.assertEqual(self.entries(), ["The geographic scale of the company Acme was confirmed as UNKNOWN. Research no longer changes it."])
        self.fact("LOCAL", "2026-12-10T00:00:00Z")
        self.assertEqual(self.scale()[:2], ("UNKNOWN", 1))
        self.call(api.update_company, company_id="c1", body={"geographic_scale": "UNKNOWN"})
        self.assertEqual(len(self.entries()), 1)  # said once

    def test_a_confirmation_is_of_the_scale_that_is_there_when_it_is_written(self):
        # Research changes the scale between the person's read and write: the edit is read again, and is then a change.
        self.later("INSERT INTO enrichment_fact (id, property_id, key, value, source, observed_at) VALUES ('fx', 'p-c1', 'geographic_scale', 'LOCAL', 'AI', '2026-12-01T00:00:00Z')")
        status, row = self.call(api.update_company, company_id="c1", body={"geographic_scale": "UNKNOWN"})
        self.assertEqual((status, row["geographic_scale"], row["geographic_scale_by_person"]), (200, "UNKNOWN", 1))
        self.assertIn("has changed from LOCAL to UNKNOWN", " ".join(self.entries()))
        self.assertNotIn("confirmed", " ".join(self.entries()))

    def test_a_scale_given_with_a_new_company_is_a_persons(self):
        row = self.call(api.create_company, body={"name": "Gamma", "geographic_scale": "REGIONAL"})[1]
        self.assertEqual((row["geographic_scale"], row["geographic_scale_by_person"]), ("REGIONAL", 1))
        row = self.call(api.create_company, body={"name": "Delta"})[1]
        self.assertEqual((row["geographic_scale"], row["geographic_scale_by_person"]), ("UNKNOWN", 0))

    def test_a_persons_fact_does_not_move_the_scale_and_an_import_writes_no_entry(self):
        self.fact("NATIONAL", "2026-12-01T00:00:00Z", "MANUAL")
        self.assertEqual(self.scale()[0], "UNKNOWN")
        self.fact("LOCAL", "2026-12-02T00:00:00Z", "CSV")
        self.assertEqual((self.scale(), self.entries()), (("LOCAL", 0, 1), []))


class Notes(Harness):
    """specs/105-company-notes/spec.md."""

    def add(self, text: str = "Call after the trade show") -> dict[str, Any]:
        status, note = self.call(notes.create_note, company_id="c1", body={"body": text})
        self.assertEqual(status, 201)
        return note

    def test_a_note_is_added_apart_from_the_timeline(self):
        note = self.add()
        self.assertEqual((note["body"], note["version"], note["created_by"], note["company_id"]), ("Call after the trade show", 1, "u1", "c1"))
        self.assertEqual(self.entries(), [])
        self.add("A second one")
        listed = self.call(notes.list_notes, company_id="c1", limit=50, cursor=0)[1]
        self.assertEqual((listed["total"], len(listed["items"])), (2, 2))
        for body, status in (({"body": "x" * 4001}, 400), ({"body": "  "}, 400), ({}, 400)):
            self.assertEqual(self.call(notes.create_note, company_id="c1", body=body)[0], status, body)
        self.assertEqual(self.call(notes.create_note, company_id="nobody", body={"body": "x"})[0], 404)
        self.assertEqual(self.call(notes.list_notes, company_id="nobody", limit=50, cursor=0)[0], 404)
        self.assertEqual(self.get("SELECT COUNT(*) FROM company_note"), [2])

    def test_an_edit_names_the_version_it_read_and_keeps_the_old_text_in_the_timeline(self):
        note = self.add()
        status, edited = self.call(notes.update_note, "u2", note_id=note["id"], body={"body": "Call in March", "version": 1})
        self.assertEqual((status, edited["body"], edited["version"], edited["created_by"]), (200, "Call in March", 2, "u1"))
        self.assertIn("Call after the trade show", self.entries()[0])
        # The same version again is stale; no version is refused; the same text changes nothing.
        self.assertEqual(self.call(notes.update_note, note_id=note["id"], body={"body": "Other", "version": 1})[0], 409)
        self.assertEqual(self.call(notes.update_note, note_id=note["id"], body={"body": "Other"})[0], 400)
        self.assertEqual(self.call(notes.update_note, note_id=note["id"], body={"body": "Call in March", "version": 2})[1]["version"], 2)
        self.assertEqual(self.call(notes.update_note, note_id="nothing", body={"body": "Other", "version": 1})[0], 404)
        self.assertEqual((self.get("SELECT body FROM company_note"), len(self.entries())), (["Call in March"], 1))

    def test_an_edit_that_another_edit_overtook_is_refused_and_writes_nothing(self):
        note = self.add()
        self.later(f"UPDATE company_note SET body = 'Theirs', version = 2 WHERE id = '{note['id']}'")
        self.assertEqual(self.call(notes.update_note, note_id=note["id"], body={"body": "Mine", "version": 1})[0], 409)
        self.assertEqual((self.get("SELECT body FROM company_note"), self.entries()), (["Theirs"], []))

    def test_no_entry_is_written_for_an_edit_of_a_version_that_is_gone_although_the_text_is_back(self):
        note = self.add("X")
        # Two edits arrive between the read and the write: to another text and back, so the text is as read.
        self.later(f"UPDATE company_note SET version = 3 WHERE id = '{note['id']}'")
        self.assertEqual(self.call(notes.update_note, note_id=note["id"], body={"body": "Mine", "version": 1})[0], 409)
        self.assertEqual((self.get("SELECT body, version FROM company_note")[0], self.entries()), ("X", []))

    def test_the_timeline_takes_no_note_any_more(self):
        for body in ({"body": "No kind"}, {"kind": "NOTE", "body": "A note"}):
            self.assertEqual(self.call(api.create_activity, company_id="c1", body=body)[0], 400, body)
        status, entry = self.call(api.create_activity, company_id="c1", body={"kind": "CALL", "body": "Called"})
        self.assertEqual((status, entry["kind"]), (201, "CALL"))
        self.assertEqual(self.call(api.update_activity, activity_id=entry["id"], body={"kind": "NOTE"})[0], 400)
        # The database refuses it too, also for an entry that names no kind.
        for sql in ("INSERT INTO activity (id, company_id, kind) VALUES ('n9', 'c1', 'NOTE')", "INSERT INTO activity (id, company_id) VALUES ('n9', 'c1')"):
            with self.assertRaises(Exception):
                self.put(sql)

    def test_a_note_is_work_on_a_company_so_the_undo_of_its_import_keeps_it(self):
        self.put("INSERT INTO import_batch (id, source, file_name) VALUES ('i1', 'CSV', 'leads.csv')")
        self.put("INSERT INTO company (id, name, import_batch_id) VALUES ('k1', 'One', 'i1'), ('k2', 'Two', 'i1')")
        self.assertEqual(self.call(notes.create_note, company_id="k2", body={"body": "Met them"})[0], 201)
        self.assertEqual(self.get(f"SELECT id FROM company WHERE {csv_import.UNTOUCHED}", "i1"), ["k1"])
        self.put("DELETE FROM company WHERE id = 'k2'")
        self.assertEqual(self.get("SELECT COUNT(*) FROM company_note"), [0])  # the notes go with the company


class Questions(Harness):
    """specs/107-questions/spec.md."""

    def report(self, run: str, recommendation: str | None, company: str = "c1", apply: bool = True) -> None:
        # A report is a run of the company's primary property (specs/126-properties/spec.md).
        own = self.primary(company)
        sql = "INSERT INTO ai_run (id, property_id, kind, ai_model_id, status, recommendation, run_trigger) SELECT ?, ?, 'SCORING', id, 'SUCCEEDED', ?, 'MANUAL' FROM ai_model LIMIT 1"
        self.put(sql, run, own, recommendation)
        if apply:
            self.apply(run)

    def apply(self, run: str) -> None:
        self.assertEqual(self.call(runs.apply_run, run_id=run)[0], 200)
        # Two applies of a test can fall in one millisecond, which no two applies of one company do: date each one.
        self.applied = getattr(self, "applied", 0) + 1
        self.put("UPDATE ai_run SET applied_at = ? WHERE id = ?", f"2026-01-01T00:00:{self.applied:02d}.000Z", run)

    def changes(self) -> list[Any]:
        return self.database.link.execute("SELECT previous_run_id, ai_run_id, from_recommendation, to_recommendation FROM qna WHERE kind = 'RECOMMENDATION_CHANGE' ORDER BY rowid").fetchall()

    def ask(self, **body: Any) -> dict[str, Any]:
        status, question = self.call(questions.create_question, company_id="c1", body={"question": "Why now?", **body})
        self.assertEqual(status, 201)
        return question

    def answer(self, question: str, text: str, user: str = "u1") -> dict[str, Any]:
        status, entry = self.call(questions.create_answer, user, question_id=question, body={"body": text})
        self.assertEqual(status, 201)
        return entry

    def test_a_report_with_another_recommendation_raises_one_question(self):
        self.report("ra", "MAYBE")
        self.report("rb", "MAYBE")
        self.assertEqual(self.changes(), [])  # the first report, and one that says the same
        self.report("rc", "REACH_OUT")
        self.assertEqual(self.changes(), [("rb", "rc", "MAYBE", "REACH_OUT")])
        self.apply("rc")  # applied again: the same pair
        self.report("rd", None)  # a run that gave no recommendation asks nothing
        self.report("never", "SKIP", apply=False)
        self.assertEqual(len(self.changes()), 1)
        self.report("re", "SKIP")  # back and forth: one question for each change, against the last report that recommended
        self.assertEqual(self.changes()[1:], [("rc", "re", "REACH_OUT", "SKIP")])

    def test_two_scores_that_finish_at_once_raise_one_question(self):
        self.report("ra", "MAYBE")
        self.report("rb", "REACH_OUT", apply=False)
        # The other delivery wrote the question of the same pair between this apply's read and its write.
        self.later("INSERT INTO qna (id, company_id, kind, ai_run_id, previous_run_id, from_recommendation, to_recommendation) VALUES ('q0', 'c1', 'RECOMMENDATION_CHANGE', 'rb', 'ra', 'MAYBE', 'REACH_OUT')")
        self.assertEqual(self.call(runs.apply_run, run_id="rb")[0], 200)
        self.assertEqual(self.changes(), [("ra", "rb", "MAYBE", "REACH_OUT")])
        for _ in range(2):
            self.put(runs.CHANGE_QUESTION, str(uuid.uuid4()), "rb")
        self.assertEqual(self.get("SELECT COUNT(*) FROM qna"), [1])

    def test_a_person_asks_any_number_about_a_report_or_the_company(self):
        self.report("ra", "MAYBE")
        self.report("open", "SKIP", apply=False)
        self.put("INSERT INTO company (id, name) VALUES ('c9', 'Other')")
        self.report("theirs", "MAYBE", company="c9")
        about = self.ask(ai_run_id="ra")
        self.assertEqual((about["kind"], about["question"], about["report"]["id"], about["answers"], about["created_by"]), ("ASKED", "Why now?", "ra", [], "u1"))
        self.ask(ai_run_id="ra")  # the same words about the same report
        self.assertEqual(self.ask()["report"], None)
        refused: tuple[dict[str, Any], ...] = ({"question": "x" * 1001}, {"question": " "}, {}, {"question": "Q", "ai_run_id": "theirs"}, {"question": "Q", "ai_run_id": "open"}, {"question": "Q", "ai_run_id": "none"})
        for body in refused:
            self.assertEqual(self.call(questions.create_question, company_id="c1", body=body)[0], 400, body)
        self.assertEqual(self.call(questions.create_question, company_id="nobody", body={"question": "Q"})[0], 404)
        self.assertEqual((self.get("SELECT COUNT(*) FROM qna"), self.entries()[1:]), ([3], []))  # no timeline entry for a question
        # The database refuses a report of another company too.
        with self.assertRaises(Exception):
            self.put("INSERT INTO qna (id, company_id, kind, ai_run_id, question) VALUES ('bad', 'c1', 'ASKED', 'theirs', 'Q')")

    def test_two_answers_at_once_are_two_entries_and_the_question_is_no_longer_open(self):
        first, second = self.ask(), self.ask(question="And then?")
        self.put("UPDATE qna SET created_at = '2026-12-01T00:00:00Z' WHERE id = ?", first["id"])  # asked earlier: within one second the order is by id
        opened = self.call(questions.open_questions, limit=50, cursor=0)[1]
        self.assertEqual((opened["total"], [item["id"] for item in opened["items"]], opened["items"][0]["company_name"]), (2, [second["id"], first["id"]], "Acme"))  # the newest first
        listed = self.call(api.list_companies, limit=50, cursor=0)[1]["items"]
        self.assertEqual([item["next_question"]["id"] for item in listed if item["id"] == "c1"], [first["id"]])
        # Another person's answer arrives between this one's start and its write: both stay.
        self.later(f"INSERT INTO qna_answer (id, qna_id, body, created_by) VALUES ('a0', '{first['id']}', 'Theirs', 'u2')")
        mine = self.answer(first["id"], "Mine")
        self.assertEqual((mine["version"], mine["created_by"]), (1, "u1"))
        # The list of a company holds the open questions unless all are asked for, the newest first.
        status, listed = self.call(questions.list_questions, company_id="c1", limit=50, cursor=0)
        self.assertEqual((status, listed["total"], [item["id"] for item in listed["items"]]), (200, 1, [second["id"]]))
        listed = self.call(questions.list_questions, company_id="c1", status="ALL", limit=50, cursor=0)[1]
        self.assertEqual((listed["total"], [item["id"] for item in listed["items"]]), (2, [second["id"], first["id"]]))
        self.assertEqual(sorted(entry["body"] for entry in listed["items"][1]["answers"]), ["Mine", "Theirs"])
        self.put("UPDATE qna_answer SET created_at = '2026-12-02T00:00:00Z' WHERE id = 'a0'")
        listed = self.call(questions.list_questions, company_id="c1", status="ALL", limit=50, cursor=0)[1]
        self.assertEqual([entry["body"] for entry in listed["items"][1]["answers"]], ["Mine", "Theirs"])  # the newest entry first
        opened = self.call(questions.open_questions, limit=50, cursor=0)[1]
        self.assertEqual((opened["total"], opened["items"][0]["id"]), (1, second["id"]))
        self.put("UPDATE company SET archived_at = '2026-12-01T00:00:00Z' WHERE id = 'c1'")
        self.assertEqual(self.call(questions.open_questions, limit=50, cursor=0)[1], {"items": [], "total": 0, "next_cursor": None})
        for body, status in (({"body": "x" * 4001}, 400), ({"body": ""}, 400), ({}, 400)):
            self.assertEqual(self.call(questions.create_answer, question_id=first["id"], body=body)[0], status, body)
        self.assertEqual(self.call(questions.create_answer, question_id="nothing", body={"body": "x"})[0], 404)
        self.assertEqual(self.call(questions.list_questions, company_id="nobody", limit=50, cursor=0)[0], 404)

    def test_the_task_list_holds_the_open_tasks_unless_all_are_asked_for(self):
        # specs/108-newest-first-open-first/spec.md.
        self.put("INSERT INTO task (id, company_id, title, status, completed_at) VALUES ('t1', 'c1', 'Call', 'OPEN', NULL), ('t2', 'c1', 'Called', 'DONE', '2026-12-01T00:00:00Z'), ('t3', 'c1', 'Dropped', 'CANCELLED', NULL)")
        for given, ids in (({}, ["t1"]), ({"status": "ALL"}, ["t1", "t2", "t3"]), ({"status": "DONE"}, ["t2"])):
            status, listed = self.call(api.list_tasks, company_id="c1", limit=50, cursor=0, **given)
            self.assertEqual((status, listed["total"], sorted(item["id"] for item in listed["items"])), (200, len(ids), ids), given)

    def test_only_the_author_edits_an_entry_and_names_the_version_read(self):
        entry = self.answer(self.ask()["id"], "The owner changed")
        edit: dict[str, Any] = {"answer_id": entry["id"], "body": {"body": "A new owner", "version": 1}}
        self.assertEqual(self.call(questions.update_answer, "u2", **edit)[0], 403)
        status, edited = self.call(questions.update_answer, **edit)
        self.assertEqual((status, edited["body"], edited["version"]), (200, "A new owner", 2))
        self.assertIn("The owner changed", self.entries()[0])  # the timeline keeps the text that was replaced
        self.assertEqual(self.call(questions.update_answer, **edit)[0], 409)  # the same version again is stale
        self.assertEqual(self.call(questions.update_answer, answer_id=entry["id"], body={"body": "Other"})[0], 400)
        self.assertEqual(self.call(questions.update_answer, answer_id="nothing", body={"body": "Other", "version": 1})[0], 404)
        # The author's other device saved between this edit's read and its write.
        self.later(f"UPDATE qna_answer SET body = 'From the phone', version = 3 WHERE id = '{entry['id']}'")
        self.assertEqual(self.call(questions.update_answer, answer_id=entry["id"], body={"body": "From the desk", "version": 2})[0], 409)
        self.assertEqual((self.get("SELECT body FROM qna_answer"), len(self.entries())), (["From the phone"], 1))

    def test_a_question_is_work_on_a_company_and_goes_with_it(self):
        self.put("INSERT INTO import_batch (id, source, file_name) VALUES ('i1', 'CSV', 'leads.csv')")
        self.put("INSERT INTO company (id, name, import_batch_id) VALUES ('k1', 'One', 'i1'), ('k2', 'Two', 'i1')")
        status, question = self.call(questions.create_question, company_id="k2", body={"question": "Who referred them?"})
        self.assertEqual(status, 201)
        self.answer(question["id"], "A customer")
        self.assertEqual(self.get(f"SELECT id FROM company WHERE {csv_import.UNTOUCHED}", "i1"), ["k1"])
        self.report("ra", "MAYBE")
        self.report("rb", "SKIP")
        self.ask(ai_run_id="rb")
        self.put("DELETE FROM company WHERE id IN ('k2', 'c1')")
        self.assertEqual((self.get("SELECT COUNT(*) FROM qna"), self.get("SELECT COUNT(*) FROM qna_answer")), ([0], [0]))


class QuestionServices(Harness):
    """specs/109-question-services/spec.md: a question names its services, and can be kept out of the score."""

    def make(self, **body: Any) -> dict[str, Any]:
        status, question = self.call(api.create_criterion, body={"prompt": "Is it so?", **body})
        self.assertEqual(status, 201, body)
        return question

    def links(self, question_id: str) -> list[Any]:
        return self.get("SELECT service_id FROM rubric_criterion_service WHERE criterion_id = ? ORDER BY service_id", question_id)

    def test_a_question_is_stored_with_its_services_in_one_write(self):
        before = self.get("SELECT COUNT(*) FROM rubric_criterion")[0]
        shared = self.make(service_ids=["web-hosting", "technical-seo", "web-hosting"])
        self.assertEqual((shared["section"], shared["service_ids"], shared["scored"]), ("NEED", ["technical-seo", "web-hosting"], 1))
        self.assertEqual((self.make()["section"], self.make()["service_ids"]), ("FIT", []))
        about = self.make(section="FIT", service_ids=["web-hosting"], scored=False)
        self.assertEqual((about["section"], about["service_ids"], about["scored"]), ("FIT", ["web-hosting"], 0))
        many = [f"service-{number}" for number in range(21)]
        refused: list[dict[str, Any]] = [{"section": "NEED"}, {"service_ids": ["no-such-service"]}, {"service_ids": many}, {"service_ids": "web-hosting"}, {"section": "NEED", "service_ids": []}]
        for body in refused:
            self.assertEqual(self.call(api.create_criterion, body={"prompt": "Refused", **body})[0], 400, body)
        self.assertEqual(self.get("SELECT COUNT(*) FROM rubric_criterion")[0], before + 4)  # a refused question leaves no row
        listed = {item["id"]: item for item in self.call(api.list_rubric)[1]["items"]}
        self.assertEqual(listed[shared["id"]]["service_ids"], ["technical-seo", "web-hosting"])
        answers = {item["id"]: item for item in self.call(api.list_answers, company_id="c1")[1]["items"]}
        self.assertEqual(answers[shared["id"]]["service_ids"], ["technical-seo", "web-hosting"])

    def test_the_services_of_a_question_are_replaced_and_every_score_is_recomputed(self):
        question = self.make(service_ids=["web-hosting"])
        self.put("UPDATE setting SET value = '' WHERE key = 'rescore.requested'")
        status, after = self.call(api.update_criterion, criterion_id=question["id"], body={"service_ids": ["technical-seo"]})
        self.assertEqual((status, after["service_ids"], self.links(question["id"])), (200, ["technical-seo"], ["technical-seo"]))
        self.assertNotEqual(self.get("SELECT value FROM setting WHERE key = 'rescore.requested'"), [""])
        # The same services again change nothing, and ask for no rescoring.
        self.put("UPDATE setting SET value = '' WHERE key = 'rescore.requested'")
        self.assertEqual(self.call(api.update_criterion, criterion_id=question["id"], body={"service_ids": ["technical-seo"]})[0], 200)
        self.assertEqual(self.get("SELECT value FROM setting WHERE key = 'rescore.requested'"), [""])
        status, after = self.call(api.update_criterion, criterion_id=question["id"], body={"scored": False})
        self.assertEqual((status, after["scored"]), (200, 0))
        self.assertNotEqual(self.get("SELECT value FROM setting WHERE key = 'rescore.requested'"), [""])

    def test_a_need_question_always_has_a_service(self):
        question = self.make(service_ids=["web-hosting"])
        refused: list[dict[str, Any]] = [{"service_ids": []}, {"service_ids": ["no-such-service"]}]
        for body in refused:
            self.assertEqual(self.call(api.update_criterion, criterion_id=question["id"], body=body)[0], 400, body)
            self.assertEqual(self.links(question["id"]), ["web-hosting"], body)  # nothing was written
        # To FIT and no service in one call: the section goes first, then the services.
        status, after = self.call(api.update_criterion, criterion_id=question["id"], body={"section": "FIT", "service_ids": []})
        self.assertEqual((status, after["section"], after["service_ids"]), (200, "FIT", []))
        self.assertEqual(self.call(api.update_criterion, criterion_id=question["id"], body={"section": "NEED"})[0], 400)
        # To NEED with a service in one call: the service goes first, then the section.
        status, after = self.call(api.update_criterion, criterion_id=question["id"], body={"section": "NEED", "service_ids": ["web-hosting"]})
        self.assertEqual((status, after["section"], after["service_ids"]), (200, "NEED", ["web-hosting"]))
        self.assertEqual(self.call(api.update_criterion, criterion_id="nobody", body={"service_ids": ["web-hosting"]})[0], 404)

    def test_a_service_that_goes_between_the_read_and_the_write_keeps_the_question_fit(self):
        question = self.make(section="FIT", service_ids=["web-hosting"])
        self.later(f"DELETE FROM rubric_criterion_service WHERE criterion_id = '{question['id']}'")
        status, _ = self.call(api.update_criterion, criterion_id=question["id"], body={"section": "NEED"})
        self.assertEqual(status, 400)  # the database refused it, in the write's own batch
        self.assertEqual(self.get("SELECT section FROM rubric_criterion WHERE id = ?", question["id"]), ["FIT"])

    def test_a_need_question_with_no_service_is_in_no_score_and_is_logged(self):
        self.put("INSERT INTO rubric_criterion (id, section, prompt) VALUES ('stray', 'NEED', 'Made with no service')")
        core.logger.disabled = False
        with self.assertLogs("carmen", level="ERROR") as logged:
            criteria, services, _ = asyncio.run(scores.load_rubric(self.database))
        self.assertIn("stray", logged.output[0])
        self.assertNotIn("stray", [row["id"] for row in scoring.in_use(criteria, services)])
        self.assertEqual(scoring.score(criteria, {"stray": "NO"}, services, {})["services"], {})


class CompanyList(Harness):
    """specs/106-company-list-filters/spec.md: several values, counts, sorts, and the quick reason."""

    WEBSITE, METRO, DECIDER = "00000000-0000-4000-8000-000000000203", "00000000-0000-4000-8000-000000000101", "00000000-0000-4000-8000-000000000103"

    def setUp(self) -> None:
        super().setUp()
        self.put("UPDATE company SET city = 'Atlanta', region = 'GA', postal_code = '30301', recommendation = 'REACH_OUT', fit_score = 80, need_score = 70, geographic_scale = 'LOCAL', lead_service_id = 'web-development' WHERE id = 'c1'")
        self.put("UPDATE company SET city = 'Portland', region = 'OR', postal_code = '97201', recommendation = 'SKIP', fit_score = 10, need_score = 50 WHERE id = 'c2'")
        self.put("INSERT INTO company (id, name, city, region) VALUES ('c3', 'Gamma', 'Atlanta', 'GA'), ('c4', 'Delta', 'Macon', NULL)")
        # The stage a company shows is the combined stage of its properties; c3 has none and is a LEAD.
        self.stage("c1", "LEAD")
        self.stage("c2", "PROSPECT")
        self.stage("c4", "CUSTOMER")
        for company, criterion, value, earned in (("c1", self.WEBSITE, "NO", 0), ("c1", self.DECIDER, "YES", 1), ("c1", self.METRO, "NO", 0), ("c2", self.METRO, "NO", 0), ("c2", self.DECIDER, "NO", 0), ("c2", self.WEBSITE, "YES", 1)):  # METRO is asked and is in no score
            self.put(
                "INSERT INTO rubric_answer (property_id, criterion_id, value, points) VALUES ((SELECT id FROM property WHERE company_id = ?1 AND is_primary = 1), ?2, ?3, ?4)",
                company, criterion, value, earned,
            )

    def names(self, **given: Any) -> list[str]:
        status, answer = self.call(api.list_companies, limit=50, cursor=0, **given)
        self.assertEqual(status, 200)
        return [item["name"] for item in answer["items"]]

    def test_any_value_of_a_filter_matches_and_the_filters_together_narrow(self):
        self.assertEqual(self.names(stage=["LEAD", "PROSPECT"]), ["Acme", "Beta", "Gamma"])
        self.assertEqual(self.names(stage=["LEAD", "PROSPECT"], place=["Atlanta, GA"]), ["Acme", "Gamma"])
        self.assertEqual(self.names(place=["Portland, OR", "Macon"], postal_code=["97201"]), ["Beta"])
        self.assertEqual(self.names(recommendation=["SKIP", "REACH_OUT"], geographic_scale=["LOCAL"]), ["Acme"])
        self.assertEqual(self.names(stage=["NOTHING"]), [])

    def test_a_sort_goes_both_ways_and_puts_an_empty_value_last(self):
        self.assertEqual(self.names(sort="fit"), ["Acme", "Beta", "Delta", "Gamma"])
        self.assertEqual(self.names(sort="fit", order="asc"), ["Beta", "Acme", "Delta", "Gamma"])
        self.assertEqual(self.names(sort="recommendation"), ["Acme", "Beta", "Delta", "Gamma"])  # Reach out first
        self.assertEqual(self.names(sort="recommendation", order="asc")[:2], ["Beta", "Acme"])
        self.assertEqual(self.names(sort="stage"), ["Acme", "Gamma", "Beta", "Delta"])  # the order of the codes, not of their letters
        self.assertEqual(self.names(sort="place", order="desc"), ["Beta", "Delta", "Acme", "Gamma"])
        self.assertEqual(self.names(sort="postal_code"), ["Acme", "Beta", "Delta", "Gamma"])
        self.put("INSERT INTO task (id, company_id, title, due_date) VALUES ('t1', 'c3', 'Call', '2027-01-05'), ('t2', 'c2', 'Mail', '2027-02-01')")
        self.put("INSERT INTO activity (id, company_id, kind, occurred_at) VALUES ('a1', 'c4', 'CALL', '2026-01-01T00:00:00Z'), ('a2', 'c1', 'CALL', '2026-06-01T00:00:00Z')")
        self.assertEqual(self.names(sort="next_task")[:2], ["Gamma", "Beta"])
        self.assertEqual(self.names(sort="last_activity")[:2], ["Acme", "Delta"])
        for sort in api.SORTS:  # every sort that exists can be asked for, in both directions
            self.assertEqual((len(self.names(sort=sort, order="asc")), len(self.names(sort=sort, order="desc"))), (4, 4), sort)

    def test_an_option_is_counted_with_every_other_filter_and_not_its_own(self):
        def counts(facets: dict[str, Any], name: str) -> dict[str, int]:
            return {option["value"]: option["count"] for option in facets[name]["items"]}

        facets = self.call(api.company_facets, stage=["LEAD"])[1]
        # The stage options are counted as if no stage were chosen; every code is there, also with 0.
        self.assertEqual(counts(facets, "stage"), {"LEAD": 2, "PROSPECT": 1, "CUSTOMER": 1, "FORMER": 0, "DISQUALIFIED": 0})
        self.assertEqual(counts(facets, "place"), {"Atlanta, GA": 2, "UNKNOWN": 0})  # the other filters apply: only leads
        self.assertEqual(counts(facets, "recommendation"), {"REACH_OUT": 1, "MAYBE": 0, "SKIP": 0, "UNKNOWN": 1})
        self.assertEqual((facets["place"]["total"], facets["stage"]["total"]), (2, 5))
        everything = self.call(api.company_facets)[1]
        self.assertEqual(counts(everything, "place"), {"Atlanta, GA": 2, "Macon": 1, "Portland, OR": 1, "UNKNOWN": 0})
        self.assertEqual(counts(everything, "postal_code"), {"30301": 1, "97201": 1, "UNKNOWN": 2})
        self.assertEqual(counts(everything, "geographic_scale")["LOCAL"], 1)
        self.assertEqual(sorted(everything), ["geographic_scale", "need_service_id", "pending", "place", "postal_code", "recommendation", "source", "stage"])
        self.assertEqual(counts(self.call(api.company_facets, q="gam")[1], "stage")["LEAD"], 1)  # the search applies too

    def test_many_values_of_every_filter_stay_far_below_what_a_statement_may_bind(self):
        # D1 takes 100 bound values in a statement; local SQLite takes thousands, so this is counted here.
        twenty = [f"v{number}" for number in range(api.MAX_VALUES)]
        chosen = {name: twenty for name in api.COMPANY_FILTERS}
        _, params = api.company_where(chosen, twenty, "u1", False, "acme")
        self.assertLessEqual(len(params) + 4 + 1 + 2, 30)  # with the search's columns, the ticked list, and the page
        every: dict[str, Any] = {name: twenty for name in (*api.COMPANY_FILTERS, "need_service_id")}
        self.assertEqual(self.call(api.list_companies, limit=50, cursor=0, q="acme", owner_id="u1", **every)[0], 200)
        self.assertEqual(self.call(api.company_facets, q="acme", owner_id="u1", **every)[0], 200)

    def test_unknown_is_the_companies_with_no_value(self):
        self.assertEqual(self.names(recommendation=["UNKNOWN"]), ["Delta", "Gamma"])
        self.assertEqual(self.names(recommendation=["UNKNOWN", "SKIP"]), ["Beta", "Delta", "Gamma"])
        self.assertEqual(self.names(postal_code=["UNKNOWN"]), ["Delta", "Gamma"])
        self.put("INSERT INTO company (id, name) VALUES ('c5', 'Nowhere')")
        self.assertEqual(self.names(place=["UNKNOWN"]), ["Nowhere"])
        self.assertEqual(self.names(place=["UNKNOWN", "Macon"]), ["Delta", "Nowhere"])
        self.assertEqual(self.names(stage=["UNKNOWN"]), [])  # a stage is never missing, so the word is no option there
        facets = self.call(api.company_facets, place=["UNKNOWN"])[1]
        last = {name: (facets[name]["items"][-1]["value"], facets[name]["items"][-1]["label"], facets[name]["items"][-1]["count"]) for name in api.UNKNOWN_OPTION}
        # Its own filter is left out of a count: every company with no place. The others count among those.
        self.assertEqual(last, {"recommendation": ("UNKNOWN", "Unknown", 1), "place": ("UNKNOWN", "Unknown", 1), "postal_code": ("UNKNOWN", "Unknown", 1)})
        self.assertEqual((facets["recommendation"]["total"], [option["value"] for option in facets["place"]["items"]].count("UNKNOWN")), (4, 1))
        self.assertNotIn("UNKNOWN", [option["value"] for option in facets["stage"]["items"]])

    def test_a_ticked_place_that_matches_nothing_is_still_an_option(self):
        facets = self.call(api.company_facets, stage=["CUSTOMER"], place=["Atlanta, GA", "Nowhere, ZZ"], postal_code=["30301"])[1]
        places = [(option["value"], option["count"]) for option in facets["place"]["items"]]
        self.assertEqual((places, facets["place"]["total"]), ([("Atlanta, GA", 0), ("Nowhere, ZZ", 0), ("UNKNOWN", 0)], 3))  # in the order they were ticked, then Unknown
        self.assertEqual(self.names(stage=["LEAD"], place=["Atlanta, GA", "Nowhere, ZZ"]), ["Acme", "Gamma"])

    def test_a_skip_and_a_reach_out_say_why_in_one_line(self):
        answer = self.call(api.list_companies, limit=50, cursor=0)[1]
        reasons = {item["name"]: item["reason"] for item in answer["items"]}
        self.assertEqual(reasons, {"Acme": "Do they have a website? No. Can I reach a decision maker? Yes.", "Beta": "Can I reach a decision maker? No.", "Gamma": None, "Delta": None})  # never a question that is in no score

    def test_the_reason_is_the_answer_that_counts_most(self):
        limits = scoring.DEFAULT_THRESHOLDS

        def answer(section: str, weight: float, earned: float, prompt: str, value: str = "NO", kind: str = "YES_NO", order: int = 1, config: str | None = None) -> dict[str, Any]:
            return {"id": prompt, "section": section, "weight": weight, "points": earned, "prompt": prompt, "value": value, "answer_type": kind, "sort_order": order, "config_json": config}

        given = [answer("FIT", 3, 0, "Fit A?"), answer("FIT", 2, 1, "Fit B?", "YES"), answer("NEED", 4, 1, "Need A?", "YES"), answer("NEED", 3, 0.2, "Need B?", "1", "RATING")]
        self.assertEqual(scoring.quick_reason("REACH_OUT", 80, 70, limits, given), "Need B? 1 of 5. Fit B? Yes.")
        self.assertEqual(scoring.quick_reason("SKIP", 10, 50, limits, given), "Fit A? No.")  # Fit is below its limit
        self.assertEqual(scoring.quick_reason("SKIP", 50, 5, limits, given), "Need A? Yes.")  # they already have it
        self.assertEqual(scoring.quick_reason("SKIP", 25, 5, limits, given), "Need A? Yes.")  # both below: the one further below
        self.assertEqual(scoring.quick_reason("SKIP", 5, 5, limits, given), "Fit A? No.")  # equally far: Fit
        self.assertIsNone(scoring.quick_reason("MAYBE", 50, 50, limits, given))
        self.assertIsNone(scoring.quick_reason(None, None, None, limits, given))
        self.assertIsNone(scoring.quick_reason("SKIP", 10, 50, limits, []))
        self.assertIsNone(scoring.quick_reason("REACH_OUT", 80, 70, limits, [answer("FIT", 3, 0, "Fit A?")]))
        choice = answer("FIT", 2, 0.9, "Who?", "OWNER", "CHOICE", config='{"choices":[{"code":"OWNER","label":"The owner, part time","points":0.9}]}')
        self.assertEqual(scoring.quick_reason("REACH_OUT", 80, 70, limits, [choice, answer("NEED", 1, 0, "Need C?  ")]), "Need C? No. Who? The owner, part time.")
        # Equal effects: the higher weight, then the order of the questions.
        tied = [answer("FIT", 2, 0, "Second?", order=2), answer("FIT", 2, 0, "First?", order=1), answer("FIT", 4, 0.5, "Heavier?")]
        self.assertEqual(scoring.quick_reason("SKIP", 0, 50, limits, tied), "Heavier? No.")


class ServiceScores(Harness):
    """specs/110-service-scores/spec.md: every service is scored on its own, and the company has the scores of its lead service."""

    SEO = {"id": "technical-seo", "name": "Technical SEO"}

    def setUp(self) -> None:
        super().setUp()
        self.put("UPDATE rubric_criterion SET active = 0")  # the questions of this test alone
        self.put("DELETE FROM rubric_criterion_offering")  # and its offerings, not the seeded ones
        self.put("DELETE FROM service_offering")
        self.marketing = self.make("Is there a marketing budget?", section="FIT", service_ids=["growth-marketing", "lead-generation"])
        self.technology = self.make("Is there a technology budget?", section="FIT", service_ids=["technical-seo"])
        self.fast = self.make("Is the site fast?", service_ids=["technical-seo"])
        self.leads = self.make("Do they have enough leads?", service_ids=["lead-generation"])
        self.stage("c1", "PROSPECT")  # answers and scores are its primary property's (specs/126-properties/spec.md)

    def make(self, prompt: str, **body: Any) -> str:
        status, question = self.call(api.create_criterion, body={"prompt": prompt, "weight": 3, **body})
        self.assertEqual(status, 201, body)
        return question["id"]

    def answer(self, **values: str) -> dict[str, Any]:
        entries = [{"criterion_id": getattr(self, name), "value": value} for name, value in values.items()]
        status, found = self.call(api.set_answers, company_id="c1", body={"answers": entries})
        self.assertEqual(status, 200)
        return found

    def stored(self, service: str) -> list[Any]:
        return self.database.link.execute("SELECT fit_score, need_score, confidence, recommendation FROM company_service WHERE company_id = 'c1' AND service_id = ?", (service,)).fetchall()

    def company(self) -> tuple[Any, ...]:
        return self.database.link.execute("SELECT (SELECT stage FROM property WHERE company_id = 'c1' AND is_primary = 1), lead_service_id, recommendation, fit_score, need_score, confidence FROM company WHERE id = 'c1'").fetchone()

    def test_no_marketing_budget_does_not_end_the_conversation(self):
        # specs/101-service-scores/spec.md, User Story 1.1, on the real schema with questions this test made.
        found = self.answer(marketing="NO", technology="YES", fast="NO")
        by = {row["service_id"]: row for row in found["services"]}
        self.assertEqual({name: row["recommendation"] for name, row in by.items()}, {"growth-marketing": "SKIP", "lead-generation": "SKIP", "technical-seo": "REACH_OUT"})
        self.assertEqual((found["recommendation"], found["fit_score"], found["need_score"], found["lead_service"]), ("REACH_OUT", 100, 100, self.SEO))
        self.assertEqual(self.company(), ("PROSPECT", "technical-seo", "REACH_OUT", 100, 100, 100))
        self.assertEqual(self.stored("technical-seo"), [(100, 100, 100, "REACH_OUT")])
        self.assertEqual(self.stored("lead-generation"), [(0, None, 50, "SKIP")])  # its Need question has no answer yet
        self.assertIn("The lead service has changed from nothing to Technical SEO.", self.entries()[-1])
        # The marketing answers change, and Technical SEO stays as it was, and stays the lead: it comes first in the order of the services.
        after = self.answer(marketing="YES", leads="NO")
        self.assertEqual(self.stored("lead-generation"), [(100, 100, 100, "REACH_OUT")])
        self.assertEqual(self.stored("growth-marketing"), [(100, None, 100, "MAYBE")])
        self.assertEqual((self.stored("technical-seo"), after["lead_service"]), ([(100, 100, 100, "REACH_OUT")], self.SEO))

    def test_two_properties_answer_one_question_and_the_company_has_the_score_with_the_highest_need(self):
        # specs/126-properties/spec.md, decision 6, with migration 0082: each property answers for itself.
        self.put("INSERT INTO property (id, company_id, website, domain, kind, stage, is_primary, ownership) VALUES ('shop', 'c1', 'https://shop.c1.com', 'shop.c1.com', 'OWN_SUBDOMAIN', 'LEAD', 0, 'CONFIRMED')")
        self.answer(technology="YES", fast="YES")  # the primary property: no Need
        entries = [{"criterion_id": self.technology, "value": "YES"}, {"criterion_id": self.fast, "value": "NO"}]
        status, _ = self.call(api.set_answers, company_id="c1", body={"property_id": "shop", "answers": entries})
        self.assertEqual(status, 200)
        values = self.database.link.execute("SELECT property_id, value FROM rubric_answer WHERE criterion_id = ? ORDER BY property_id", (self.fast,)).fetchall()
        self.assertEqual([tuple(row) for row in values], [("p-c1", "YES"), ("shop", "NO")])
        source = self.database.link.execute("SELECT property_id, need_score FROM company_service WHERE company_id = 'c1' AND service_id = 'technical-seo'").fetchall()
        self.assertEqual([tuple(row) for row in source], [("shop", 100)])
        mine = self.database.link.execute("SELECT need_score FROM property_service WHERE property_id = 'p-c1' AND service_id = 'technical-seo'").fetchall()
        self.assertEqual([tuple(row) for row in mine], [(0,)])
        # The primary property's answers are its own still.
        status, listed = self.call(api.list_answers, company_id="c1")
        self.assertEqual((status, [row["value"] for row in listed["items"] if row["id"] == self.fast]), (200, ["YES"]))

    def test_a_run_keeps_the_scores_of_each_service_and_its_lead_service(self):
        stub = "FROM ai_model WHERE provider = 'STUB' LIMIT 1"
        self.put(f"INSERT INTO ai_run (id, property_id, kind, ai_model_id, status, run_trigger) SELECT 'r1', 'p-c1', 'RESEARCH', id, 'QUEUED', 'MANUAL' {stub}")
        env = type("Env", (), {"DB": self.database})()
        self.assertTrue(asyncio.run(runs.process_run(env, "r1")))
        self.put(f"INSERT INTO ai_run (id, property_id, kind, ai_model_id, status, input_run_id, run_trigger) SELECT 'r2', 'p-c1', 'SCORING', id, 'QUEUED', 'r1', 'MANUAL' {stub}")
        self.assertTrue(asyncio.run(runs.process_run(env, "r2")))
        status, run = self.call(runs.get_run, run_id="r2")
        self.assertEqual((status, run["status"]), (200, "SUCCEEDED"))
        rows = {row["service_id"]: row for row in run["services"]}
        self.assertTrue(rows and all(row["recommendation"] in scoring.RANK for row in rows.values()), rows)
        self.assertTrue(any(row["fit_score"] is not None for row in rows.values()), rows)
        lead = rows[run["lead_service_id"]]  # the run's own numbers are those of its lead service
        self.assertEqual([run[key] for key in ("fit_score", "need_score", "confidence", "recommendation")], [lead[key] for key in ("fit_score", "need_score", "confidence", "recommendation")])
        self.assertEqual(run["lead_service_name"], lead["name"])
        self.assertEqual(self.call(runs.get_run, run_id="r1")[1]["lead_service_id"], None)  # research has none

    def test_a_service_that_is_a_skip_is_not_proposed_however_high_its_need(self):
        self.answer(marketing="NO", technology="YES", fast="NO", leads="NO")
        self.assertEqual(self.stored("lead-generation"), [(0, 100, 100, "SKIP")])  # every need, and no budget for it
        found = asyncio.run(proposals.proposals_of(self.database, "c1", "p-c1"))
        assert found is not None
        self.assertEqual([item["service_id"] for item in found["items"]], ["technical-seo"])
        self.answer(marketing="YES")
        found = asyncio.run(proposals.proposals_of(self.database, "c1", "p-c1"))
        assert found is not None
        self.assertEqual(sorted(item["service_id"] for item in found["items"]), ["lead-generation", "technical-seo"])

    def test_the_list_and_the_services_of_a_company_say_which_service_leads_and_why(self):
        self.answer(marketing="NO", technology="YES", fast="NO")
        acme = self.call(api.list_companies, limit=50, cursor=0)[1]["items"][0]
        self.assertEqual((acme["lead_service"], acme["reason"]), (self.SEO, "Is the site fast? No. Is there a technology budget? Yes."))
        self.assertEqual(self.call(api.list_companies, limit=50, cursor=0)[1]["items"][1]["lead_service"], None)
        status, listed = self.call(api.company_services, company_id="c1")
        every = self.get("SELECT id FROM service WHERE active = 1 ORDER BY sort_order, name, id")
        self.assertEqual((status, listed["total"], [item["service_id"] for item in listed["items"]]), (200, len(every), every))
        by = {item["service_id"]: item for item in listed["items"]}
        seo = by["technical-seo"]
        self.assertEqual((seo["lead"], seo["scored"], seo["fit_score"], seo["need_score"], seo["recommendation"], seo["reason"]), (True, True, 100, 100, "REACH_OUT", acme["reason"]))
        growth = by["growth-marketing"]
        self.assertEqual((growth["lead"], growth["recommendation"], growth["reason"]), (False, "SKIP", "Is there a marketing budget? No."))
        idle = by["web-development"]
        self.assertEqual((idle["scored"], idle["lead"], idle["fit_score"], idle["need_score"], idle["confidence"], idle["recommendation"], idle["reason"]), (False, False, None, None, None, None, None))
        self.assertEqual(self.call(api.company_services, company_id="nobody")[0], 404)

    def test_every_question_of_a_service_is_among_its_reasons(self):
        general = self.make("Can I reach a decision maker?", section="FIT")
        aside = self.make("Do they run ads?", service_ids=["lead-generation"], scored=False)
        self.aside = aside
        self.answer(marketing="NO", technology="YES", fast="NO", aside="NO")
        status, found = self.call(api.service_reasons, company_id="c1", service_id="lead-generation")
        rows = [(row["id"], row["value"], row["effect"], row["scored"], row["service_ids"]) for row in found["items"]]
        both = ["growth-marketing", "lead-generation"]
        expected: list[tuple[Any, ...]] = [(self.marketing, "NO", 0, 1, both), (general, None, None, 1, []), (self.leads, None, None, 1, ["lead-generation"]), (aside, "NO", None, 0, ["lead-generation"])]
        self.assertEqual((status, found["total"], sorted(rows, key=str)), (200, 4, sorted(expected, key=str)))
        seo = self.call(api.service_reasons, company_id="c1", service_id="technical-seo")[1]["items"]
        self.assertEqual({row["id"]: row["effect"] for row in seo}, {self.technology: 3, general: None, self.fast: 3})  # a need: the points that were not earned
        self.assertEqual(self.call(api.service_reasons, company_id="c1", service_id="no-such-service")[0], 404)
        self.assertEqual(self.call(api.service_reasons, company_id="nobody", service_id="technical-seo")[0], 404)
        self.put("UPDATE service SET active = 0 WHERE id = 'technical-seo'")  # a retired service is not scored
        self.assertEqual(self.call(api.service_reasons, company_id="c1", service_id="technical-seo")[1], {"items": [], "total": 0})
        self.assertNotIn("technical-seo", [item["service_id"] for item in self.call(api.company_services, company_id="c1")[1]["items"]])

    def test_no_way_of_scoring_changes_the_stage(self):
        self.answer(marketing="NO", technology="YES", fast="NO")
        self.assertEqual(self.company()[:3], ("PROSPECT", "technical-seo", "REACH_OUT"))
        # A run that is applied.
        self.put("INSERT INTO ai_run (id, property_id, kind, ai_model_id, status, run_trigger) SELECT 'r1', 'p-c1', 'SCORING', id, 'SUCCEEDED', 'MANUAL' FROM ai_model LIMIT 1")
        self.put("INSERT INTO ai_run_answer (ai_run_id, criterion_id, value, points, basis) VALUES ('r1', ?, 'NO', 0, 'STRONG')", self.leads)
        self.assertEqual(self.call(runs.apply_run, run_id="r1")[0], 200)
        self.assertEqual((self.company()[0], self.stored("lead-generation")), ("PROSPECT", [(0, 100, 100, "SKIP")]))
        # The rescoring of every company, after the lead service was retired: another service leads, by its own numbers.
        self.put("UPDATE service SET active = 0 WHERE id = 'technical-seo'")
        env = type("Env", (), {"DB": self.database})()
        self.assertEqual(asyncio.run(scores.rescore_all(core.job_request(env, "test"))), 1)
        self.assertEqual(self.company(), ("PROSPECT", "lead-generation", "SKIP", 0, 100, 100))
        self.assertEqual(self.stored("technical-seo"), [])
        self.assertIn("The lead service has changed from Technical SEO to Lead Generation.", self.entries()[-1])
        # Nothing that names a service is answered any more: the company has no lead service and no scores.
        self.call(api.set_answers, company_id="c1", body={"answers": [{"criterion_id": self.marketing, "clear": True}, {"criterion_id": self.leads, "clear": True}]})
        self.assertEqual(self.company(), ("PROSPECT", None, None, None, None, None))

    def test_a_service_is_named_as_it_is_named_now(self):
        self.answer(marketing="NO", technology="YES", fast="NO")
        self.put("UPDATE service SET name = 'Search Engine Work' WHERE id = 'technical-seo'")
        named = {"id": "technical-seo", "name": "Search Engine Work"}
        self.assertEqual(self.call(api.list_companies, limit=50, cursor=0)[1]["items"][0]["lead_service"], named)
        services = {item["service_id"]: item["name"] for item in self.call(api.company_services, company_id="c1")[1]["items"]}
        detail = {item["service_id"]: item["name"] for item in self.call(api.get_company, company_id="c1")[1]["services"]}
        self.assertEqual((services["technical-seo"], detail["technical-seo"]), ("Search Engine Work", "Search Engine Work"))
        self.assertEqual(self.answer(fast="YES", marketing="YES")["lead_service"]["id"], "lead-generation")  # a Maybe before a Skip
        self.assertEqual(self.answer(fast="NO", marketing="NO")["lead_service"], named)
        self.stage("c1", "LEAD")
        lead = self.call(api.today, limit=50, cursor=0)[1]["top_leads"][0]
        self.assertEqual(lead["need_service"], {"service_id": "technical-seo", "name": "Search Engine Work", "need_score": 100})
        self.assertIn("to Search Engine Work.", " ".join(self.entries()))

    def test_scores_that_another_writer_changed_first_are_read_again_with_the_lead(self):
        self.answer(marketing="NO", technology="YES", fast="NO")
        # Another writer makes Lead Generation the lead between this request's read and its write.
        self.later("UPDATE company SET lead_service_id = 'lead-generation', score_token = 'other' WHERE id = 'c1'")
        found = self.answer(fast="YES")
        # Every service is a Skip now, and Technical SEO came closest: it has a Fit of 100.
        self.assertEqual((found["lead_service"]["id"], self.company()[1:3]), ("technical-seo", ("technical-seo", "SKIP")))
        self.assertIn("The lead service has changed from Lead Generation to Technical SEO.", self.entries()[-1])  # from what was stored, not from what was read first

    def test_a_new_lead_with_the_same_scores_is_one_sentence(self):
        self.answer(marketing="NO", technology="YES", fast="NO")
        # The stored lead is another service, as after a change of the order between two equal services.
        self.put("UPDATE company SET lead_service_id = 'lead-generation' WHERE id = 'c1'")
        self.answer(fast="NO")
        self.assertEqual(self.entries()[-1], "The lead service has changed from Lead Generation to Technical SEO.")

    def test_what_decides_the_lead_service_asks_for_a_rescoring_and_a_name_does_not(self):
        mark = "SELECT value FROM setting WHERE key = 'rescore.requested'"
        self.put("UPDATE setting SET value = '' WHERE key = 'rescore.requested'")
        self.assertEqual(self.call(api.update_service, service_id="technical-seo", body={"name": "Search Engine Work"})[0], 200)
        self.assertEqual(self.get(mark), [""])
        for body in ({"sort_order": 99}, {"offered": 0}, {"active": 0}):
            self.put("UPDATE setting SET value = '' WHERE key = 'rescore.requested'")
            self.assertEqual(self.call(api.update_service, service_id="technical-seo", body=body)[0], 200, body)
            self.assertNotEqual(self.get(mark), [""], body)

    # ---- Offerings (specs/114-offerings/spec.md) ----

    def offerings(self) -> None:
        """Three offerings under Technical SEO. The question about speed is about two of them, and a new one about the first alone."""
        self.put("INSERT INTO service_offering (id, service_id, name, description, sort_order) VALUES ('audit', 'technical-seo', 'Site Audit', 'A full check', 1), ('speed', 'technical-seo', 'Speed Work', NULL, 2), ('schema', 'technical-seo', 'Structured Data', NULL, 3)")
        self.crawl = self.make("Can search engines read every page?", service_ids=["technical-seo"])
        self.put("INSERT INTO rubric_criterion_offering (criterion_id, offering_id) VALUES (?, 'audit'), (?, 'speed'), (?, 'audit')", self.fast, self.fast, self.crawl)

    def needs(self) -> list[tuple[Any, ...]]:
        return self.database.link.execute("SELECT offering_id, need_score, confidence FROM company_offering WHERE company_id = 'c1' ORDER BY offering_id").fetchall()

    def asked_about(self) -> list[Any]:
        return self.get("SELECT group_concat(offering_id) FROM (SELECT offering_id FROM rubric_criterion_offering WHERE criterion_id = ? ORDER BY offering_id)", self.fast)

    def test_an_offering_is_made_and_edited_and_never_moves(self):
        status, made = self.call(api.create_offering, service_id="technical-seo", body={"name": "Site Audit", "service_id": "web-hosting"})
        self.assertEqual((status, made["service_id"], made["active"]), (201, "technical-seo", 1))
        self.assertEqual(self.call(api.create_offering, service_id="technical-seo", body={"name": "Site Audit"})[0], 409)
        self.assertEqual(self.call(api.create_offering, service_id="technical-seo", body={})[0], 400)
        self.assertEqual(self.call(api.create_offering, service_id="nothing", body={"name": "X"})[0], 404)
        mark = "SELECT value FROM setting WHERE key = 'rescore.requested'"
        before = self.get(mark)
        status, row = self.call(api.update_offering, offering_id=made["id"], body={"name": "Audit", "sort_order": 3, "service_id": "web-hosting"})
        self.assertEqual((status, row["name"], row["service_id"]), (200, "Audit", "technical-seo"))
        self.assertEqual(self.get(mark), before)  # a name and an order change no score
        self.assertEqual(self.call(api.update_offering, offering_id=made["id"], body={"active": False})[0], 200)
        self.assertNotEqual(self.get(mark), before)
        self.assertEqual(self.call(api.update_offering, offering_id=made["id"], body={"name": " "})[0], 400)
        self.assertEqual(self.call(api.update_offering, offering_id="nothing", body={"name": "Y"})[0], 404)

    def test_an_offering_that_changed_between_the_read_and_the_write_is_read_again(self):
        self.offerings()
        self.later("UPDATE service_offering SET name = 'Speed Fixes' WHERE id = 'speed'")
        # Something that the test run imports turns the logger off, so it is turned on for this check.
        with patch.object(logging.getLogger("carmen"), "disabled", False), self.assertLogs("carmen") as logged:
            self.assertEqual(self.call(api.update_offering, offering_id="speed", body={"name": "Speed"})[0], 200)
        self.assertIn("Speed Fixes", "".join(logged.output))  # the entry names the value it really replaced
        self.assertEqual(self.get("SELECT name FROM service_offering WHERE id = 'speed'"), ["Speed"])

    def test_the_offerings_of_a_question_are_of_services_it_is_about(self):
        self.offerings()
        self.put("INSERT INTO service_offering (id, service_id, name) VALUES ('backup', 'cost-reduction', 'Backups')")
        self.assertEqual(self.asked_about(), ["audit,speed"])
        for wrong in (["backup"], ["nothing"], "audit"):
            self.assertEqual(self.call(api.update_criterion, criterion_id=self.fast, body={"offering_ids": wrong})[0], 400, wrong)
        self.assertEqual(self.asked_about(), ["audit,speed"])
        status, row = self.call(api.update_criterion, criterion_id=self.fast, body={"offering_ids": ["schema", "audit"]})
        self.assertEqual((status, row["offering_ids"], self.asked_about()), (200, ["audit", "schema"], ["audit,schema"]))
        # The new services of the same edit count: one that is added takes its offering, one that goes does not.
        body = {"service_ids": ["cost-reduction"], "offering_ids": ["audit", "schema", "backup"]}
        self.assertEqual(self.call(api.update_criterion, criterion_id=self.fast, body=body)[0], 200)
        self.assertEqual(self.asked_about(), ["audit,backup,schema"])  # the two that wait are kept, as sent
        self.assertEqual(self.call(api.update_criterion, criterion_id=self.fast, body={"offering_ids": ["backup", "speed"]})[0], 400)
        self.assertEqual(self.asked_about(), ["audit,backup,schema"])
        status, made = self.call(api.create_criterion, body={"prompt": "Are backups tested?", "service_ids": ["cost-reduction"], "offering_ids": ["backup"]})
        self.assertEqual((status, made["offering_ids"]), (201, ["backup"]))
        self.assertEqual(self.call(api.create_criterion, body={"prompt": "Q", "service_ids": ["cost-reduction"], "offering_ids": ["audit"]})[0], 400)
        self.assertEqual(self.get("SELECT count(*) FROM rubric_criterion WHERE prompt = 'Q'"), [0])

    def test_an_offering_has_a_need_of_its_own_and_the_services_of_a_company_list_it(self):
        self.offerings()
        self.answer(technology="YES", fast="NO")
        self.assertEqual(self.needs(), [("audit", 100, 50), ("speed", 100, 100)])  # audit has one of its two questions answered
        self.answer(crawl="YES")
        self.assertEqual(self.needs(), [("audit", 50, 100), ("speed", 100, 100)])
        status, found = self.call(api.company_services, company_id="c1")
        seo = next(item for item in found["items"] if item["service_id"] == "technical-seo")
        # Those with a Need, the highest first, each with the answer that shows the need; the third is counted.
        self.assertEqual((status, seo["other_offerings"]), (200, 1))
        self.assertEqual(
            seo["offerings"],
            [
                {"offering_id": "speed", "name": "Speed Work", "description": None, "offered": 1, "need_score": 100, "confidence": 100, "reason": "Is the site fast? No."},
                {"offering_id": "audit", "name": "Site Audit", "description": "A full check", "offered": 1, "need_score": 50, "confidence": 100, "reason": "Is the site fast? No."},
            ],
        )
        # A service with no offerings has none, and the service's own numbers are as before.
        growth = next(item for item in found["items"] if item["service_id"] == "growth-marketing")
        self.assertEqual((growth["offerings"], growth["other_offerings"], seo["need_score"]), ([], 0, 50))
        # The answers go, and the Need of the offerings with them, in the same write.
        self.call(api.set_answers, company_id="c1", body={"answers": [{"criterion_id": self.fast, "clear": True}, {"criterion_id": self.crawl, "clear": True}]})
        self.assertEqual(self.needs(), [])
        # Every score of a company, in every way, leaves no Need behind for a retired offering.
        self.answer(fast="NO")
        self.put("UPDATE service_offering SET active = 0 WHERE id = 'speed'")
        self.answer(fast="NO", technology="NO")
        self.assertEqual(self.needs(), [("audit", 100, 50)])
        seo = next(item for item in self.call(api.company_services, company_id="c1")[1]["items"] if item["service_id"] == "technical-seo")
        self.assertEqual(([row["offering_id"] for row in seo["offerings"]], seo["other_offerings"]), (["audit"], 1))

    def test_the_offerings_of_a_service_are_listed_with_a_total(self):
        self.offerings()
        self.put("UPDATE service_offering SET active = 0 WHERE id = 'schema'")
        status, found = self.call(api.list_offerings, service_id="technical-seo")
        self.assertEqual((status, found["total"], [(row["id"], row["active"]) for row in found["items"]]), (200, 3, [("audit", 1), ("speed", 1), ("schema", 0)]))
        self.assertEqual(self.call(api.list_offerings, service_id="web-hosting")[1], {"items": [], "total": 0})
        self.assertEqual(self.call(api.list_offerings, service_id="no-such-service")[0], 404)

    def test_a_question_is_about_an_offering_only_while_it_is_about_its_service(self):
        self.offerings()
        # The question about leads is not about Technical SEO, so it cannot be about one of its offerings.
        with self.assertRaisesRegex(sqlite3.Error, "only when it is about its service"):
            self.put("INSERT INTO rubric_criterion_offering (criterion_id, offering_id) VALUES (?, 'audit')", self.leads)
        with self.assertRaisesRegex(sqlite3.Error, "added or removed, never changed"):
            self.put("UPDATE rubric_criterion_offering SET offering_id = 'schema' WHERE offering_id = 'speed'")
        with self.assertRaisesRegex(sqlite3.Error, "stays under its service"):
            self.put("UPDATE service_offering SET service_id = 'web-hosting' WHERE id = 'audit'")
        self.database.link.rollback()
        # Written again under another service is a move too.
        with self.assertRaisesRegex(sqlite3.Error, "stays under its service"):
            self.put("INSERT OR REPLACE INTO service_offering (id, service_id, name) VALUES ('speed', 'web-hosting', 'Speed Work')")
        self.database.link.rollback()

    def test_a_question_that_loses_a_service_keeps_its_offerings_for_when_the_service_comes_back(self):
        self.offerings()
        self.answer(technology="YES", fast="NO")
        self.assertEqual(self.needs(), [("audit", 100, 50), ("speed", 100, 100)])
        # The question gets another service in place of this one: its links wait, and count for nothing.
        self.assertEqual(self.call(api.update_criterion, criterion_id=self.fast, body={"service_ids": ["web-hosting"]})[0], 200)
        self.answer(technology="YES", crawl="NO")
        self.assertEqual(self.needs(), [("audit", 100, 100)])  # audit is now about one question alone
        seo = next(item for item in self.call(api.company_services, company_id="c1")[1]["items"] if item["service_id"] == "technical-seo")
        self.assertEqual([(row["offering_id"], row["reason"]) for row in seo["offerings"]], [("audit", "Can search engines read every page? No.")])
        # Put back, the offerings are back as they were: nothing was lost by the change in between.
        self.assertEqual(self.call(api.update_criterion, criterion_id=self.fast, body={"service_ids": ["technical-seo"]})[0], 200)
        self.answer(technology="YES")
        self.assertEqual(self.needs(), [("audit", 100, 100), ("speed", 100, 100)])

    def test_a_need_of_an_offering_is_written_under_the_mark_of_the_scores(self):
        self.offerings()
        self.answer(technology="YES", fast="NO")
        # Another writer scores the company between this request's read and its write: this one reads again.
        self.later("UPDATE company SET score_token = 'other' WHERE id = 'c1'")
        self.answer(crawl="NO")
        self.assertEqual(self.needs(), [("audit", 100, 100), ("speed", 100, 100)])


class CompanyWide(Harness):
    """specs/128-online-checkout/spec.md: a company-wide question. Acme's brochure site (p-c1, acme.com) has no checkout,
    its shop (shop, acme.myshopify.com) has one, so Acme has one."""

    def setUp(self) -> None:
        super().setUp()
        self.put("UPDATE rubric_criterion SET active = 0")  # the questions of this test alone
        self.put("UPDATE property SET website = 'https://acme.com', domain = 'acme.com' WHERE id = 'p-c1'")
        self.put(
            "INSERT INTO property (id, company_id, website, domain, kind, stage, is_primary, ownership, created_at)"
            " VALUES ('shop', 'c1', 'https://acme.myshopify.com', 'acme.myshopify.com', 'PLATFORM_SITE', 'LEAD', 0, 'CONFIRMED', '2099-01-01T00:00:00Z')"
        )
        status, question = self.call(api.create_criterion, body={"prompt": "Can customers buy or pay online?", "weight": 3, "service_ids": ["technical-seo"], "company_wide": True})
        self.assertEqual((status, question["company_wide"]), (201, 1))
        self.checkout = question["id"]
        status, question = self.call(api.create_criterion, body={"prompt": "Is the site fast?", "weight": 3, "service_ids": ["technical-seo"]})
        self.assertEqual((status, question["company_wide"]), (201, 0))
        self.fast = question["id"]

    def answer(self, property_id: str, checkout: str, fast: str) -> None:
        entries = [{"criterion_id": self.checkout, "value": checkout}, {"criterion_id": self.fast, "value": fast}]
        status, _ = self.call(api.set_answers, company_id="c1", body={"property_id": property_id, "answers": entries})
        self.assertEqual(status, 200)

    def need(self, table: str, owner: str) -> list[Any]:
        column = "company_id" if table == "company_service" else "property_id"
        return [tuple(row) for row in self.database.link.execute(f"SELECT need_score{', property_id' if table == 'company_service' else ''} FROM {table} WHERE {column} = ? AND service_id = 'technical-seo'", (owner,)).fetchall()]

    def test_the_company_has_checkout_when_any_property_has_it(self):
        self.answer("p-c1", checkout="NO", fast="NO")
        self.answer("shop", checkout="YES", fast="YES")
        # Each property's own scores are its own: acme.com needs both.
        self.assertEqual((self.need("property_service", "p-c1"), self.need("property_service", "shop")), ([(100,)], [(0,)]))
        # The company: acme.com, scored with the company's answer YES, still has the highest Need, for the site alone.
        self.assertEqual(self.need("company_service", "c1"), [(50, "p-c1")])
        # The combined view names where the company's answer is from; a property's own view is its own.
        status, reasons = self.call(api.service_reasons, company_id="c1", service_id="technical-seo")
        row = next(item for item in reasons["items"] if item["id"] == self.checkout)
        self.assertEqual((status, row["property_id"], row["value"], row["from_property_id"], row["from_site"]), (200, "p-c1", "YES", "shop", "acme.myshopify.com"))
        status, reasons = self.call(api.service_reasons, company_id="c1", service_id="technical-seo", property_id="p-c1")
        row = next(item for item in reasons["items"] if item["id"] == self.checkout)
        self.assertEqual((row["value"], row["from_property_id"], row["from_site"]), ("NO", "p-c1", None))
        status, listed = self.call(api.list_answers, company_id="c1")
        self.assertEqual([(item["value"], item["from_site"]) for item in listed["items"] if item["id"] == self.checkout], [("NO", None)])
        status, services = self.call(api.company_services, company_id="c1")
        seo = next(item for item in services["items"] if item["service_id"] == "technical-seo")
        self.assertEqual((seo["property_id"], seo["need_score"]), ("p-c1", 50))
        # An unconfirmed shop counts for nothing (specs/126-properties/spec.md, decision 22).
        self.assertEqual(self.call(ownership.set_ownership, property_id="shop", body={"ownership": "UNCONFIRMED"})[0], 200)
        self.assertEqual(self.need("company_service", "c1"), [(100, "p-c1")])

    def test_a_reason_names_the_site_of_the_company_answer(self):
        line = {"prompt": "Can customers buy or pay online?", "section": "NEED", "answer_type": "YES_NO", "weight": 3, "points": 0, "value": "NO"}
        self.assertEqual(scoring.need_reason([line]), "Can customers buy or pay online? No.")
        self.assertEqual(scoring.need_reason([{**line, "from_site": "acme.myshopify.com"}]), "Can customers buy or pay online? No, at acme.myshopify.com.")

    def test_a_question_that_is_no_longer_company_wide_asks_for_a_rescoring(self):
        self.put("UPDATE setting SET value = '' WHERE key = 'rescore.requested'")
        status, row = self.call(api.update_criterion, criterion_id=self.checkout, body={"company_wide": False})
        self.assertEqual((status, row["company_wide"]), (200, 0))
        self.assertNotEqual(self.get("SELECT value FROM setting WHERE key = 'rescore.requested'"), [""])

    def rows(self, sql: str, *values: object) -> list[dict[str, Any]]:
        cursor = self.database.link.execute(sql, values)
        return [dict(zip([column[0] for column in cursor.description], row)) for row in cursor.fetchall()]

    def test_the_rule_in_sql_is_the_rule_in_code(self):
        # core.company_answer_property and scoring.company_answers, over every mix of answers on three properties.
        self.put(
            "INSERT INTO property (id, company_id, website, domain, kind, stage, is_primary, ownership, created_at)"
            " VALUES ('old', 'c1', 'https://acme.net', 'acme.net', 'OWN_DOMAIN', 'LEAD', 0, 'CONFIRMED', '2000-01-01T00:00:00Z')"
        )
        sql = f"SELECT {core.company_answer_property('?')} FROM rubric_criterion c WHERE c.id = ?"
        criteria = self.rows("SELECT * FROM rubric_criterion WHERE id = ?", self.checkout)
        options = (None, "YES", "NO")
        for shop_ownership in ("CONFIRMED", "UNCONFIRMED"):
            self.put("UPDATE property SET ownership = ? WHERE id = 'shop'", shop_ownership)
            homes = self.rows("SELECT id, is_primary, created_at, ownership FROM property WHERE company_id = 'c1'")
            for mine in options:
                for shop in options:
                    for old in options:
                        given = {"p-c1": mine, "shop": shop, "old": old}
                        self.put("DELETE FROM rubric_answer WHERE criterion_id = ?", self.checkout)
                        for home, value in given.items():
                            if value:
                                self.put("INSERT INTO rubric_answer (property_id, criterion_id, value, points, source) VALUES (?, ?, ?, ?, 'MANUAL')", home, self.checkout, value, 1.0 if value == "YES" else 0.0)
                        answers = {home: {self.checkout: value} for home, value in given.items() if value}
                        pure = scoring.company_answers(criteria, answers, homes).get(self.checkout, {}).get("property_id")
                        self.assertEqual(self.get(sql, "c1", self.checkout), [pure], (shop_ownership, given))


class StageHistory(Harness):
    """specs/111-stage-history/spec.md and specs/126-properties/spec.md: the database keeps every change of a property's
    stage, nobody changes a row, and a company shows the combined stage of its properties."""

    COLUMNS = "from_stage, to_stage, source, changed_by, reason"

    def setUp(self) -> None:
        super().setUp()
        self.stage("c1", "LEAD", "acme.com")
        self.stage("c2", "LEAD", "beta.com")

    def history(self, company: str = "c1") -> list[tuple[Any, ...]]:
        sql = f"SELECT {self.COLUMNS} FROM property_stage_history h JOIN property p ON p.id = h.property_id WHERE p.company_id = ? ORDER BY h.rowid"
        return self.database.link.execute(sql, (company,)).fetchall()

    def handoff(self, company: str = "c1") -> tuple[Any, ...]:
        return self.database.link.execute("SELECT stage_change_source, stage_changed_by, stage_change_reason FROM property WHERE company_id = ? AND is_primary = 1", (company,)).fetchone()

    def test_a_company_starts_its_history_with_the_stage_it_was_created_with(self):
        self.assertEqual(self.history(), [(None, "LEAD", "AUTOMATIC", None, None)])
        body = {"name": "Gamma", "website": "https://gamma.com", "stage": "DISQUALIFIED", "disqualified_reason": "No budget"}
        status, made = self.call(api.create_company, body=body)
        self.assertEqual((status, made["stage"], made["disqualified_reason"]), (201, "DISQUALIFIED", "No budget"))
        # The person who made it is named: the first stage is theirs.
        self.assertEqual(self.history(made["id"]), [(None, "DISQUALIFIED", "PERSON", "u1", "No budget")])
        # A company with no website has its property with no website, which takes the stage (decision 28).
        status, made = self.call(api.create_company, body={"name": "Delta", "stage": "PROSPECT"})
        self.assertEqual((status, made["stage"], self.history(made["id"])), (201, "PROSPECT", [(None, "PROSPECT", "PERSON", "u1", None)]))

    def test_a_person_s_change_is_kept_with_the_person_the_reason_and_the_scores_of_that_moment(self):
        # specs/101-service-scores/spec.md, User Story 3.1.
        self.put("UPDATE property SET stage = 'DISQUALIFIED', recommendation = 'MAYBE', fit_score = 40, need_score = 60, lead_service_id = 'technical-seo' WHERE id = 'p-c1'")
        status, company = self.call(api.update_company, user="u2", company_id="c1", body={"stage": "LEAD", "stage_change_reason": "  They called back  "})
        self.assertEqual((status, company["stage"]), (200, "LEAD"))
        # The hand-off is empty again in the row.
        self.assertEqual(self.handoff(), (None, None, None))
        self.assertEqual(self.history()[-1], ("DISQUALIFIED", "LEAD", "PERSON", "u2", "They called back"))
        status, found = self.call(stages.company_stage_changes, company_id="c1", limit=50, cursor=0)
        newest = found["items"][0]
        self.assertEqual((status, found["total"], len(found["items"])), (200, 3, 3))
        self.assertEqual([newest[key] for key in ("recommendation", "fit_score", "need_score", "lead_service_id")], ["MAYBE", 40, 60, "technical-seo"])
        self.assertEqual([newest[key] for key in ("company_name", "lead_service_name", "changed_by_name", "property_id", "domain")], ["Acme", "Technical SEO", "Bob", "p-c1", "acme.com"])
        self.assertEqual(self.entries()[-1], "The stage of the property acme.com has changed from DISQUALIFIED to LEAD.")

    def test_a_disqualified_company_is_kept_with_the_reason_it_was_disqualified_for(self):
        self.assertEqual(self.call(api.update_company, company_id="c1", body={"stage": "DISQUALIFIED", "disqualified_reason": "No budget"})[0], 200)
        self.assertEqual(self.history()[-1], ("LEAD", "DISQUALIFIED", "PERSON", "u1", "No budget"))
        self.assertEqual(self.get("SELECT disqualified_reason FROM property WHERE id = 'p-c1'"), ["No budget"])
        # A reason given for the change itself comes first.
        self.call(api.update_company, company_id="c1", body={"stage": "LEAD"})
        self.assertEqual(self.call(api.update_company, company_id="c1", body={"stage": "DISQUALIFIED", "stage_change_reason": "Closed down"})[0], 200)
        self.assertEqual(self.history()[-1], ("LEAD", "DISQUALIFIED", "PERSON", "u1", "Closed down"))

    def test_a_company_with_no_website_changes_the_stage_of_its_property_with_no_website(self):
        self.put("INSERT INTO company (id, name) VALUES ('c9', 'Nosite')")
        self.no_website("c9")
        self.assertEqual(self.call(api.update_company, company_id="c9", body={"stage": "PROSPECT"})[0], 200)
        self.assertEqual(self.history("c9")[-1], ("LEAD", "PROSPECT", "PERSON", "u1", None))
        self.assertEqual(self.entries("c9")[-1], "The stage of the property with no website has changed from LEAD to PROSPECT.")

    def test_a_reason_comes_with_a_stage_and_is_short(self):
        for body in ({"stage_change_reason": "Why"}, {"stage": "PROSPECT", "stage_change_reason": "x" * 2001}, {"stage": "PROSPECT", "stage_change_reason": 5}):
            self.assertEqual(self.call(api.update_company, company_id="c1", body=body)[0], 400, body)
        self.assertEqual(len(self.history()), 1)
        # The stage the property has, with a reason: nothing changes, so nothing is kept and nothing waits.
        self.assertEqual(self.call(api.update_company, company_id="c1", body={"stage": "LEAD", "stage_change_reason": "Why"})[0], 200)
        self.assertEqual((len(self.history()), self.handoff()), (1, (None, None, None)))

    def test_an_edit_of_other_fields_writes_no_history(self):
        self.assertEqual(self.call(api.update_company, company_id="c1", body={"name": "Acme Two", "stage": "LEAD"})[0], 200)
        self.assertEqual(len(self.history()), 1)

    def test_what_carmen_changes_is_automatic_with_no_person(self):
        # specs/101-service-scores/spec.md, User Story 3.3: the first deal, the first active agreement, the end of the last one.
        self.assertEqual(self.call(api.create_deal, body={"company_id": "c1"})[0], 201)
        self.assertEqual(self.history()[-1], ("LEAD", "PROSPECT", "AUTOMATIC", None, "A deal was created."))
        request = core.job_request(type("Env", (), {"DB": self.database})(), "test")
        asyncio.run(self.database.batch(stages.property_stage_move(request, "c1", "p-c1", "PROSPECT", "CUSTOMER", "an agreement became active")))
        self.assertEqual(self.history()[-1], ("PROSPECT", "CUSTOMER", "AUTOMATIC", None, "An agreement became active."))
        asyncio.run(self.database.batch(stages.property_stage_move(request, "c1", "p-c1", "CUSTOMER", "FORMER", "the last active agreement ended")))
        self.assertEqual(self.history()[-1], ("CUSTOMER", "FORMER", "AUTOMATIC", None, "The last active agreement ended."))
        # A move that does not apply writes nothing: the property is no customer any more.
        asyncio.run(self.database.batch(stages.property_stage_move(request, "c1", "p-c1", "CUSTOMER", "FORMER", "the last active agreement ended")))
        self.assertEqual((len(self.history()), self.handoff()), (4, (None, None, None)))

    def test_a_change_by_plain_sql_is_kept_whoever_makes_it(self):
        # specs/101-service-scores/spec.md, SC-004: with and without the hand-off.
        self.put("UPDATE property SET stage = 'PROSPECT' WHERE id = 'p-c1'")
        self.assertEqual(self.history()[-1], ("LEAD", "PROSPECT", "AUTOMATIC", None, None))
        self.put("UPDATE property SET stage = 'LEAD', stage_change_source = 'PERSON', stage_changed_by = 'u2', stage_change_reason = 'By hand' WHERE id = 'p-c1'")
        self.assertEqual((self.history()[-1], self.handoff()), (("PROSPECT", "LEAD", "PERSON", "u2", "By hand"), (None, None, None)))
        # A stage set to the value it has is no change.
        self.put("UPDATE property SET stage = 'LEAD', stage_change_source = 'PERSON', stage_changed_by = 'u2' WHERE id = 'p-c1'")
        self.assertEqual((len(self.history()), self.handoff()), (3, (None, None, None)))
        # A hand-off with no stage is emptied at once, so the next change does not name that person.
        self.put("UPDATE property SET stage_change_source = 'PERSON', stage_changed_by = 'u2', stage_change_reason = 'Stale' WHERE id = 'p-c1'")
        self.assertEqual(self.handoff(), (None, None, None))
        self.put("UPDATE property SET stage = 'CUSTOMER' WHERE id = 'p-c1'")
        self.assertEqual(self.history()[-1], ("LEAD", "CUSTOMER", "AUTOMATIC", None, None))
        # A person is named only for the source PERSON.
        self.put("UPDATE property SET stage = 'FORMER', stage_changed_by = 'u2' WHERE id = 'p-c1'")
        self.assertEqual(self.history()[-1], ("CUSTOMER", "FORMER", "AUTOMATIC", None, None))
        # A stage that is retired later does not stop a property from leaving it.
        self.put("UPDATE srt SET active = 0 WHERE domain = 'PROPERTY_STAGE' AND code = 'FORMER'")
        self.put("UPDATE property SET stage = 'LEAD' WHERE id = 'p-c1'")
        self.assertEqual(self.history()[-1][:2], ("FORMER", "LEAD"))

    def test_two_changes_at_the_same_moment_leave_a_chain_that_reads_from_one_to_the_next(self):
        self.later("UPDATE property SET stage = 'DISQUALIFIED' WHERE id = 'p-c1'")
        self.assertEqual(self.call(api.update_company, company_id="c1", body={"stage": "PROSPECT", "stage_change_reason": "A call"})[0], 200)
        self.assertEqual([row[:3] for row in self.history()], [(None, "LEAD", "AUTOMATIC"), ("LEAD", "DISQUALIFIED", "AUTOMATIC"), ("DISQUALIFIED", "PROSPECT", "PERSON")])
        self.assertEqual(self.entries()[-1], "The stage of the property acme.com has changed from DISQUALIFIED to PROSPECT.")  # from what was stored, not from what was read first

    def test_nobody_changes_or_deletes_a_row_and_the_rows_go_with_their_property(self):
        self.put("UPDATE property SET stage = 'PROSPECT' WHERE id = 'p-c1'")
        for recursive in ("OFF", "ON"):  # whether or not the database runs triggers for what a foreign key deletes
            self.database.link.execute(f"PRAGMA recursive_triggers = {recursive}")
            for sql in ("UPDATE property_stage_history SET reason = 'Other'", "DELETE FROM property_stage_history", "DELETE FROM property_stage_history WHERE property_id = 'p-c1'"):
                with self.assertRaisesRegex(sqlite3.Error, "append-only", msg=sql):
                    self.database.link.execute(sql)
                self.database.link.rollback()
        self.assertEqual(len(self.history()), 2)
        # The delete of the company is the one way out, and the rows are in the Worker log first.
        core.logger.disabled = False
        with self.assertLogs(core.logger, "INFO") as logged:
            self.assertEqual(self.call(api.delete_company, company_id="c1")[0], 204)
        line = next(json.loads(text.split(":", 2)[2]) for text in logged.output if "stage_history" in text)
        self.assertEqual([(row["from_stage"], row["to_stage"]) for row in line["stage_history"]], [("LEAD", "PROSPECT"), (None, "LEAD")])
        self.assertEqual((self.history(), len(self.history("c2"))), ([], 1))
        # So is the delete of a property, by a person. A company keeps its last one (decision 28).
        self.assertEqual(self.call(properties.delete_property, property_id="p-c2")[0], 409)
        self.put("INSERT INTO property (id, company_id, website, domain, kind, stage, is_primary, ownership) VALUES ('shop', 'c2', 'https://shop.c2.com', 'shop.c2.com', 'OWN_SUBDOMAIN', 'LEAD', 0, 'CONFIRMED')")
        with self.assertLogs(core.logger, "INFO") as logged:
            self.assertEqual(self.call(properties.delete_property, property_id="shop")[0], 204)
        self.assertTrue(any("stage_history" in text for text in logged.output))
        self.assertEqual(self.get("SELECT COUNT(*) FROM property_stage_history WHERE property_id = 'shop'"), [0])

    def test_the_lists_are_newest_first_with_a_total_and_their_filters(self):
        self.put("UPDATE property SET stage = 'DISQUALIFIED' WHERE id = 'p-c1'")
        self.call(api.update_company, company_id="c1", body={"stage": "LEAD"})
        self.put("UPDATE property SET stage = 'DISQUALIFIED' WHERE id = 'p-c2'")
        self.call(api.update_company, company_id="c2", body={"stage": "LEAD"})

        def found(**filters: Any) -> tuple[int, list[tuple[Any, ...]]]:
            status, answer = self.call(stages.list_stage_changes, limit=50, cursor=0, **filters)
            self.assertEqual(status, 200, filters)
            return answer["total"], [(row["company_id"], row["from_stage"], row["to_stage"]) for row in answer["items"]]

        back = [("c2", "DISQUALIFIED", "LEAD"), ("c1", "DISQUALIFIED", "LEAD")]
        self.assertEqual(found()[0], 6)
        self.assertEqual(found()[1][:2], [back[0], ("c2", "LEAD", "DISQUALIFIED")])  # the newest first, also within one second
        self.assertEqual(found(from_stage="DISQUALIFIED", to_stage="LEAD"), (2, back))
        self.assertEqual(found(source="PERSON"), (2, back))
        self.assertEqual(found(source="PERSON", company_id="c1"), (1, back[1:]))
        self.assertEqual(found(property_id="p-c2")[0], 3)
        self.assertEqual(found(since="2020-01-01")[0], 6)
        self.assertEqual((found(until="2020-01-01"), found(since="2999-01-01"), found(company_id="no-such-company")), ((0, []), (0, []), (0, [])))
        status, page = self.call(stages.list_stage_changes, limit=1, cursor=0, from_stage="DISQUALIFIED")
        self.assertEqual((status, page["total"], len(page["items"]), page["next_cursor"]), (200, 2, 1, "1"))
        self.assertEqual(self.call(stages.list_stage_changes, limit=50, cursor=0, since="next friday")[0], 400)
        self.assertEqual(self.call(stages.company_stage_changes, company_id="no-such-company", limit=50, cursor=0)[0], 404)
        self.assertEqual(self.call(stages.company_stage_changes, company_id="c1", limit=50, cursor=0, until="tomorrow")[0], 400)

    def test_the_undo_of_an_import_keeps_a_company_whose_stage_has_moved(self):
        self.put("INSERT INTO import_batch (id, source) VALUES ('i1', 'CSV')")
        self.put("UPDATE company SET import_batch_id = 'i1' WHERE id IN ('c1', 'c2')")
        # c1's property left LEAD and came back, by a writer that left no other trace. c2 only has the row of its creation.
        self.put("UPDATE property SET stage = 'PROSPECT' WHERE id = 'p-c1'")
        self.put("UPDATE property SET stage = 'LEAD' WHERE id = 'p-c1'")
        self.assertEqual(self.get(f"SELECT id FROM company WHERE {csv_import.UNTOUCHED}", "i1"), ["c2"])


class AutoRuns(Harness):
    """specs/125-run-rules/spec.md: a property with no score is researched and scored by Carmen itself, once (FIRST_SCORE),
    under auto_run.switch, auto_run.daily_cap, auto_run.per_run, the daily AI budget, and the RESEARCH screening rules."""

    def setUp(self) -> None:
        super().setUp()
        self.put("UPDATE setting SET value = 'ON' WHERE key = 'auto_run.switch'")
        self.put("UPDATE company SET created_at = '2020-01-01T10:00:00Z' WHERE id = 'c1'")
        # p-c2 is the newer property.
        self.put("UPDATE property SET website = 'https://acme.com', domain = 'acme.com', created_at = '2020-01-01T10:00:00Z' WHERE id = 'p-c1'")
        self.put("UPDATE property SET website = 'https://beta.com', domain = 'beta.com', created_at = '2020-01-02T10:00:00Z' WHERE id = 'p-c2'")

    def start(self, **given: Any) -> int:
        return asyncio.run(auto_runs.start(self.worker, **given))

    def runs(self, company: str = "c1") -> list[tuple[Any, ...]]:
        sql = "SELECT kind, status, run_trigger, auto_apply, requested_by, input_run_id IS NOT NULL FROM ai_run WHERE property_id IN (SELECT id FROM property WHERE company_id = ?) ORDER BY kind"
        return self.database.link.execute(sql, (company,)).fetchall()

    def test_a_company_with_no_score_is_started_once(self):
        self.assertEqual(self.start(), 2)
        started = [("RESEARCH", "QUEUED", "FIRST_SCORE", 1, None, 0), ("SCORING", "QUEUED", "FIRST_SCORE", 1, None, 1)]
        self.assertEqual(self.get("SELECT DISTINCT property_id FROM ai_run WHERE property_id IN (SELECT id FROM property WHERE company_id = 'c1')"), ["p-c1"])
        self.assertEqual((self.runs("c1"), self.runs("c2")), (started, started))
        # Only the research is put on the queue: the scoring run waits for it.
        research = self.get("SELECT id FROM ai_run WHERE kind = 'RESEARCH' ORDER BY property_id DESC")
        self.assertEqual([message["run_id"] for message in self.sent], research)  # the newest property first
        default = self.get("SELECT value FROM setting WHERE key = 'ai.default_research_model'")
        self.assertEqual(self.get("SELECT DISTINCT ai_model_id FROM ai_run WHERE kind = 'RESEARCH'"), default)
        self.assertEqual(self.get("SELECT COUNT(*) FROM ai_run r JOIN ai_model m ON m.id = r.ai_model_id WHERE m.provider = 'STUB'"), [0])
        self.assertRegex(self.entries()[-1], r"^Carmen started research by .+ and scoring by .+ by itself, because the property acme\.com has no score\.$")
        # Once: a second look starts nothing, also after the runs failed.
        self.put("UPDATE ai_run SET status = 'FAILED'")
        self.assertEqual((self.start(), self.start(company_id="c1"), len(self.sent), len(self.entries())), (0, 0, 2, 1))

    def test_the_cap_of_a_day_holds_and_the_rest_wait(self):
        self.put("UPDATE setting SET value = '1' WHERE key = 'auto_run.daily_cap'")
        self.assertEqual((self.start(), self.runs("c1"), len(self.runs("c2"))), (1, [], 2))
        self.assertEqual(self.start(), 0)  # the cap is reached
        # A day later the property that waited is started: the research of yesterday counts no more.
        self.put("UPDATE ai_run SET status = 'SUCCEEDED', started_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now', '-25 hours')")
        self.assertEqual((self.start(), len(self.runs("c1"))), (1, 2))

    def test_the_cap_is_decided_in_the_write_so_two_starts_at_once_stay_under_it(self):
        self.put("UPDATE setting SET value = '1' WHERE key = 'auto_run.daily_cap'")
        # Another start takes the one place between this start's read and its write.
        self.later("INSERT INTO ai_run (id, property_id, run_trigger, kind, ai_model_id, created_at) SELECT 'other', 'p-c1', 'FIRST_SCORE', 'RESEARCH', id, strftime('%Y-%m-%dT%H:%M:%fZ', 'now') FROM ai_model WHERE provider = 'CLAUDE' LIMIT 1")
        self.assertEqual((self.start(), self.sent, self.runs("c2"), self.entries("c2")), (0, [], [], []))
        # A service token's research counts in the cap too (FR-013); a person's does not.
        self.put("DELETE FROM ai_run")
        self.put("INSERT INTO ai_run (id, property_id, run_trigger, kind, ai_model_id) SELECT 'tool', 'p-c1', 'SERVICE', 'RESEARCH', id FROM ai_model WHERE provider = 'CLAUDE' LIMIT 1")
        self.assertEqual(self.start(), 0)
        self.put("UPDATE ai_run SET run_trigger = 'MANUAL'")
        self.assertEqual(self.start(), 1)

    def spent(self, run: str, **columns: object) -> None:
        """An automatic research run of another company of today."""
        self.put("INSERT OR IGNORE INTO company (id, name) VALUES (?, ?)", f"o{run}", f"Other {run}")
        names = "".join(f", {name}" for name in columns)
        self.put(
            f"INSERT INTO ai_run (id, property_id, kind, ai_model_id, model_id_used, run_trigger, created_at{names})"
            f" SELECT ?, ?, 'RESEARCH', id, model_id, 'FIRST_SCORE', strftime('%Y-%m-%dT%H:%M:%fZ', 'now'){', ?' * len(columns)} FROM ai_model WHERE provider = 'CLAUDE' ORDER BY sort_order LIMIT 1",
            run, f"p-o{run}", *columns.values(),
        )

    def test_a_run_says_what_it_cost_from_its_tokens_searches_and_the_price_of_its_model(self):
        self.spent("r1", input_tokens=100_000, output_tokens=3_000, search_count=5, status="SUCCEEDED")
        status, row = self.call(runs.get_run, run_id="r1")
        self.assertEqual((status, row["cost_usd"]), (200, 0.28))  # 0.2 in, 0.03 out, 0.05 for the searches
        self.put("UPDATE ai_model SET search_usd_per_thousand = NULL WHERE provider = 'CLAUDE'")
        self.assertIsNone(self.call(runs.get_run, run_id="r1")[1]["cost_usd"])  # unknown is never taken as free
        self.spent("r2")
        self.assertIsNone(self.call(runs.get_run, run_id="r2")[1]["cost_usd"])

    def test_the_budget_of_a_day_holds_by_what_the_runs_cost(self):
        # specs/123-daily-ai-budget/spec.md: the budget of every run of a day, from 00:00 UTC.
        self.put("UPDATE setting SET value = '0.70' WHERE key = 'ai.daily_budget_usd'")
        now = "strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"
        self.spent("r1", input_tokens=200_000, output_tokens=10_000, search_count=0, status="SUCCEEDED")  # $0.50
        self.put(f"UPDATE ai_run SET started_at = {now}, finished_at = {now} WHERE id = 'r1'")
        self.assertEqual(self.start(), 0)  # 0.50 spent, and research estimated at 0.50 by r1 with its scoring at 0.02
        self.put("UPDATE ai_run SET input_tokens = 100000 WHERE id = 'r1'")  # $0.30, and research now estimated at 0.30
        self.assertEqual(self.start(), 1)  # 0.30 + 0.32 fits; a second start, queued after it, would not
        # A run that began yesterday is not today's.
        self.put("UPDATE ai_run SET started_at = '2020-01-01T00:00:00.000Z' WHERE id = 'r1'")
        self.assertEqual(self.start(), 1)

    def test_a_run_under_way_counts_as_an_estimate_and_one_that_never_began_as_nothing(self):
        self.put("UPDATE setting SET value = '0.40' WHERE key = 'ai.daily_budget_usd'")
        self.spent("r1", status="FAILED", finished_at="2026-01-01")
        self.spent("r2", status="RUNNING")
        self.put("UPDATE ai_run SET started_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = 'r2'")
        self.assertEqual(self.start(), 0)  # r2 is under way and counts as 0.35
        self.put("DELETE FROM ai_run WHERE id = 'r2'")
        self.assertEqual(self.start(), 1)  # r1 never began; 0.35 and 0.02 fit, twice would not

    def test_the_budget_is_decided_in_the_write_so_two_starts_at_once_stay_under_it(self):
        self.put("UPDATE setting SET value = '0.40' WHERE key = 'ai.daily_budget_usd'")
        self.later("INSERT INTO ai_run (id, property_id, run_trigger, kind, ai_model_id, created_at) SELECT 'other', 'p-c2', 'FIRST_SCORE', 'RESEARCH', id, strftime('%Y-%m-%dT%H:%M:%fZ', 'now') FROM ai_model WHERE provider = 'CLAUDE' LIMIT 1")
        self.assertEqual((self.start(company_id="c1"), self.get("SELECT COUNT(*) FROM ai_run WHERE property_id IN (SELECT id FROM property WHERE company_id = 'c1')")), (0, [0]))

    def test_nothing_is_started_while_the_switch_is_off_or_the_cap_is_0(self):
        self.put("UPDATE setting SET value = 'OFF' WHERE key = 'auto_run.switch'")
        self.assertEqual(self.start(), 0)
        self.put("UPDATE setting SET value = 'ON' WHERE key = 'auto_run.switch'")
        self.put("UPDATE setting SET value = '0' WHERE key = 'auto_run.daily_cap'")
        self.assertEqual((self.start(), self.get("SELECT COUNT(*) FROM ai_run")), (0, [0]))

    def test_one_run_of_the_scheduler_starts_no_more_than_its_setting(self):
        self.put("UPDATE setting SET value = '1' WHERE key = 'auto_run.per_run'")
        self.assertEqual((self.start(), len(self.runs("c2")), self.runs("c1")), (1, 2, []))  # the newest first
        self.assertEqual((self.start(), len(self.runs("c1"))), (1, 2))

    def test_a_property_that_is_put_aside_scored_tested_screened_or_already_run_is_left_alone(self):
        self.put("INSERT INTO screen_rule (id, purpose, subject, match_type, value, effect, active) VALUES ('r1', 'RESEARCH', 'DOMAIN', 'EXACT', 'acme.com', 'BLOCK', 0)")
        for left_alone in (
            "UPDATE company SET archived_at = '2026-12-01T00:00:00Z' WHERE id = 'c1'",
            "UPDATE property SET stage = 'DISQUALIFIED' WHERE id = 'p-c1'",
            "UPDATE property SET fit_score = 50 WHERE id = 'p-c1'",
            "UPDATE property SET need_score = 50 WHERE id = 'p-c1'",
            "UPDATE company SET pipeline_test = 1 WHERE id = 'c1'",
            "UPDATE screen_rule SET active = 1 WHERE id = 'r1'",
            "INSERT INTO ai_run (id, property_id, kind, ai_model_id, status, run_trigger) SELECT 'mine', 'p-c1', 'RESEARCH', id, 'FAILED', 'MANUAL' FROM ai_model LIMIT 1",
        ):
            with self.subTest(left_alone):
                self.put("DELETE FROM ai_run")
                self.put("UPDATE screen_rule SET active = 0 WHERE id = 'r1'")
                self.put("UPDATE company SET archived_at = NULL, pipeline_test = 0")
                self.put("UPDATE property SET stage = 'LEAD', fit_score = NULL, need_score = NULL")
                self.put(left_alone)
                self.assertEqual((self.start(), self.start(company_id="c1"), self.get("SELECT COUNT(*) FROM ai_run WHERE property_id IN (SELECT id FROM property WHERE company_id = 'c1') AND run_trigger = 'FIRST_SCORE'")), (1, 0, [0]))

    def test_a_run_that_a_person_started_meanwhile_is_the_only_one(self):
        self.later("INSERT INTO ai_run (id, property_id, run_trigger, kind, ai_model_id) SELECT 'mine', 'p-c1', 'MANUAL', 'RESEARCH', id FROM ai_model LIMIT 1")
        self.assertEqual(self.start(), 1)
        self.assertEqual((self.get("SELECT id FROM ai_run WHERE property_id IN (SELECT id FROM property WHERE company_id = 'c1')"), len(self.runs("c2")), self.entries("c1")), (["mine"], 2, []))

    def test_a_property_gets_one_first_score_in_its_life_whatever_the_code_does(self):
        self.assertEqual(self.start(company_id="c1"), 1)
        with self.assertRaisesRegex(sqlite3.IntegrityError, "UNIQUE"):
            self.put("INSERT INTO ai_run (id, property_id, run_trigger, kind, ai_model_id) SELECT 'second', 'p-c1', 'FIRST_SCORE', 'RESEARCH', id FROM ai_model LIMIT 1")

    def test_runs_that_do_not_reach_the_queue_are_failed_and_not_started_again(self):
        async def down(message: Any) -> None:
            raise RuntimeError("the queue is down")

        setattr(self.worker.RUNS, "send", down)
        with self.assertRaisesRegex(RuntimeError, "queue is down"):
            self.start()
        self.assertEqual(self.get("SELECT DISTINCT status || ': ' || error FROM ai_run"), ["FAILED: The run could not be queued"])
        asyncio.run(auto_runs.after_write(self.worker, "c1"))  # never raises
        self.assertEqual(self.get("SELECT COUNT(*) FROM ai_run"), [4])

    def test_a_run_that_reached_the_queue_is_left_alone_when_a_later_one_does_not(self):
        async def second_fails(message: Any) -> None:
            if self.sent:
                raise RuntimeError("the queue is down")
            self.sent.append(message)

        setattr(self.worker.RUNS, "send", second_fails)
        with self.assertRaisesRegex(RuntimeError, "queue is down"):
            self.start()
        # c2 was sent: its research may be under way, so its runs stay. c1 never reached the queue.
        self.assertEqual(self.get("SELECT DISTINCT status FROM ai_run WHERE property_id IN (SELECT id FROM property WHERE company_id = 'c2')"), ["QUEUED"])
        self.assertEqual(self.get("SELECT DISTINCT status FROM ai_run WHERE property_id IN (SELECT id FROM property WHERE company_id = 'c1')"), ["FAILED"])
        # The same for a person's start of several runs (runs.store_and_queue).
        self.put("DELETE FROM ai_run")
        self.sent.clear()
        models = self.get("SELECT id FROM ai_model WHERE active = 1 AND can_research = 1 AND provider <> 'STUB' ORDER BY sort_order LIMIT 2")
        self.assertEqual(self.call(runs.start_runs, company_id="c1", body={"kind": "RESEARCH", "ai_model_ids": models})[0], 500)
        sent = self.sent[0]["run_id"]
        self.assertEqual(self.get("SELECT status FROM ai_run WHERE id = ? OR input_run_id = ?", sent, sent), ["QUEUED", "QUEUED"])
        self.assertEqual(self.get("SELECT DISTINCT status FROM ai_run WHERE id <> ? AND input_run_id IS NOT ?", sent, sent), ["FAILED"])

    def test_a_company_with_no_website_waits_also_when_the_model_searches(self):
        """specs/126-properties/spec.md, decisions 25 and 28: a company with no website has a primary property of the kind
        NO_WEBSITE, which waits; no start by a name alone yet."""
        self.no_website("c1")
        self.assertGreater(self.get("SELECT COUNT(*) FROM ai_model WHERE web_search = 1 AND active = 1")[0], 0)
        self.assertEqual((self.start(), self.runs("c1"), len(self.runs("c2"))), (1, [], 2))
        status, company = self.call(api.create_company, body={"name": "Gamma"})
        lead = asyncio.run(api.create_lead(self.worker, {"source": "CONTACT_US", "name": "Delta"}))
        self.assertEqual((status, self.runs(company["id"]), self.runs(lead["company_id"]), self.start()), (201, [], [], 0))

    def test_a_company_is_started_the_moment_an_edit_gives_it_a_website(self):
        status, company = self.call(api.create_company, body={"name": "Gamma"})
        self.assertEqual((status, self.runs(company["id"]), self.sent), (201, [], []))
        self.assertEqual(self.get("SELECT kind FROM property WHERE company_id = ?", company["id"]), ["NO_WEBSITE"])
        # A reserved name does not start it, and the real one that corrects it does: both are its primary property.
        status, row = self.call(api.update_company, company_id=company["id"], body={"website": "gamma.test"})
        self.assertEqual((status, row["domain"], self.runs(company["id"]), self.sent), (200, "gamma.test", [], []))
        status, row = self.call(api.update_company, company_id=company["id"], body={"website": "https://www.gamma.com"})
        self.assertEqual((status, row["domain"], len(self.runs(company["id"])), len(self.sent)), (200, "gamma.com", 2, 1))
        self.assertEqual(self.get("SELECT domain || ' ' || kind || ' ' || is_primary FROM property WHERE company_id = ?", company["id"]), ["gamma.com OWN_DOMAIN 1"])
        self.assertEqual(self.runs("c1"), [])  # only the company that was edited: the others wait for the scheduler
        # Once in its life: a new website, a cleared one, and a value set again start nothing more.
        for website in ("https://gamma.net", None, "https://gamma.org"):
            self.assertEqual(self.call(api.update_company, company_id=company["id"], body={"website": website})[0], 200)
        self.assertEqual((len(self.runs(company["id"])), len(self.sent)), (2, 1))
        # An edit of something else, or of a company of a test, starts nothing.
        self.assertEqual(self.call(api.update_company, company_id="c1", body={"city": "Austin"})[0], 200)
        self.put("UPDATE company SET pipeline_test = 1 WHERE id = 'c2'")
        self.no_website("c2")
        self.assertEqual(self.call(api.update_company, company_id="c2", body={"website": "https://beta.net"})[0], 200)
        self.assertEqual((self.runs("c1"), self.runs("c2"), len(self.sent)), ([], [], 1))
        # The edit is stored also when the start fails.
        setattr(self.worker.RUNS, "send", None)
        self.assertEqual(self.call(api.update_company, company_id="c1", body={"website": "https://acme.net"})[0], 200)
        self.assertEqual(self.get("SELECT website FROM property WHERE id = 'p-c1'"), ["https://acme.net"])

    def test_two_edits_that_give_a_website_at_once_start_one_run(self):
        self.no_website("c1")
        self.later("INSERT INTO ai_run (id, property_id, run_trigger, kind, ai_model_id, created_at) SELECT 'other', 'p-c1', 'FIRST_SCORE', 'RESEARCH', id, strftime('%Y-%m-%dT%H:%M:%fZ', 'now') FROM ai_model WHERE provider = 'CLAUDE' LIMIT 1")
        self.assertEqual(self.call(api.update_company, company_id="c1", body={"website": "https://acme.com"})[0], 200)
        self.assertEqual(self.get("SELECT id FROM ai_run WHERE property_id IN (SELECT id FROM property WHERE company_id = 'c1')"), ["other"])

    def test_the_research_rules_decide_and_an_allow_rule_wins(self):
        """specs/125-run-rules/spec.md, FR-004 and SC-003: a rule is data. A BLOCK rule a person adds holds the name and every
        name under it; an ALLOW rule wins over any BLOCK rule, a built-in one too."""
        self.put("INSERT INTO screen_rule (id, purpose, subject, match_type, value, effect) VALUES ('r1', 'RESEARCH', 'DOMAIN', 'UNDER', 'acme.com', 'BLOCK')")
        self.put("UPDATE property SET website = 'https://shop.acme.com', domain = 'shop.acme.com' WHERE id = 'p-c1'")
        self.put("UPDATE property SET website = 'https://beta.test', domain = 'beta.test' WHERE id = 'p-c2'")
        self.assertEqual((self.start(), self.runs("c1"), self.runs("c2")), (0, [], []))
        # A name that only ends like one of them is a real site.
        self.put("UPDATE property SET website = 'https://notacme.com', domain = 'notacme.com' WHERE id = 'p-c1'")
        self.assertEqual((self.start(), len(self.runs("c1")), self.runs("c2")), (1, 2, []))
        # An ALLOW rule wins over the built-in rule for .test, and turning it off blocks the name again.
        self.put("INSERT INTO screen_rule (id, purpose, subject, match_type, value, effect) VALUES ('r2', 'RESEARCH', 'DOMAIN', 'EXACT', 'beta.test', 'ALLOW')")
        self.assertEqual((self.start(), len(self.runs("c2"))), (1, 2))
        self.put("DELETE FROM ai_run")
        self.put("UPDATE screen_rule SET active = 0 WHERE id = 'r2'")
        self.assertEqual(self.start(company_id="c2"), 0)
        # A rule of another purpose does not hold research.
        self.put("UPDATE screen_rule SET purpose = 'SITE_CHECK', active = 1 WHERE id = 'r2'")
        self.assertEqual(self.start(company_id="c2"), 0)

    def test_a_person_s_run_of_a_screened_property_is_refused_naming_the_rule(self):
        model = self.get("SELECT id FROM ai_model WHERE active = 1 AND can_research = 1 AND provider = 'CLAUDE' ORDER BY sort_order LIMIT 1")
        self.put("UPDATE property SET domain = 'acme.example', website = 'https://acme.example' WHERE id = 'p-c1'")
        status, body = self.call(runs.start_runs, company_id="c1", body={"kind": "RESEARCH", "ai_model_ids": model})
        rule = self.get("SELECT id FROM screen_rule WHERE purpose = 'RESEARCH' AND match_type = 'UNDER' AND value = 'example'")
        self.assertEqual((status, body["screen_rule_id"], self.get("SELECT COUNT(*) FROM ai_run")), (409, rule[0], [0]))
        # The stub is exempt, so the pipeline stays free; an ALLOW rule lets the person's run start, as MANUAL.
        stub = self.get("SELECT id FROM ai_model WHERE provider = 'STUB' AND can_research = 1 LIMIT 1")
        self.put("UPDATE ai_model SET active = 1 WHERE provider = 'STUB'")
        self.assertEqual(self.call(runs.start_runs, company_id="c1", body={"kind": "RESEARCH", "ai_model_ids": stub})[0], 202)
        self.put("INSERT INTO screen_rule (id, purpose, subject, match_type, value, effect) VALUES ('r2', 'RESEARCH', 'DOMAIN', 'EXACT', 'acme.example', 'ALLOW')")
        self.assertEqual(self.call(runs.start_runs, company_id="c1", body={"kind": "RESEARCH", "ai_model_ids": model})[0], 202)
        self.assertEqual(self.get("SELECT DISTINCT run_trigger || ' ' || property_id FROM ai_run"), ["MANUAL p-c1"])

    def test_an_import_starts_the_companies_it_made_at_once(self):
        self.put("UPDATE property SET fit_score = 50")  # p1 and p2 are scored: only the import's properties wait
        self.put("UPDATE setting SET value = '2' WHERE key = 'auto_run.per_run'")
        csv = "Name,Website\nZed,zed.com\nYan,yan.com\nXu,xu.com\nWho,\n"
        mapping = {"Name": "company.name", "Website": "company.website"}

        async def stored(_: Any, key: str) -> Any:
            return {"csv": csv, "mapping": mapping}

        self.put("INSERT INTO import_batch (id, source, pipeline_test) VALUES ('i1', 'CSV', 0), ('i2', 'CSV', 1)")
        setattr(self.worker, "DOCS", None)
        with unittest.mock.patch.object(csv_import, "get_json", stored), unittest.mock.patch.object(csv_import, "put_json", unittest.mock.AsyncMock()):
            asyncio.run(csv_import.process_import(self.worker, "i2"))  # a test's import starts nothing
            self.assertEqual(self.sent, [])
            self.put("DELETE FROM company WHERE import_batch_id = 'i2'")
            asyncio.run(csv_import.process_import(self.worker, "i1"))
        # As many as one run of the scheduler starts; the rest wait for it, and Who, with no website, waits for one.
        self.assertEqual((len(self.sent), self.get("SELECT COUNT(DISTINCT property_id) FROM ai_run")), (2, [2]))
        self.assertEqual((self.start(), self.start()), (1, 0))
        self.assertEqual(self.get("SELECT c.name FROM company c WHERE c.import_batch_id = 'i1' AND NOT EXISTS (SELECT 1 FROM ai_run r WHERE r.property_id IN (SELECT id FROM property WHERE company_id = c.id))"), ["Who"])

    def test_a_company_at_a_name_that_belongs_to_nobody_is_never_started(self):
        for website in ("https://www.test-12345.example.com/about", "shop.example", "acme.invalid", "acme.test", "example.org", "http://10.0.0.7", "printer.local"):
            status, company = self.call(api.create_company, body={"name": website, "website": website})
            self.assertEqual((status, self.runs(company["id"])), (201, []), website)
        lead = asyncio.run(api.create_lead(self.worker, {"source": "CONTACT_US", "website": "https://spam-99.invalid", "contact": {"name": "Spam"}}))
        self.assertEqual((lead["created"], self.runs(lead["company_id"]), self.sent), (True, [], []))
        # The scheduler leaves them too, and they do not hold up the companies behind them.
        self.put("UPDATE setting SET value = '1' WHERE key = 'auto_run.per_run'")
        self.put("UPDATE property SET created_at = '2019-01-01T00:00:00Z' WHERE id = 'p-c2'")
        self.assertEqual((self.start(), len(self.runs("c1"))), (1, 2))
        # A name that only looks like one of them is a real site.
        for website in ("https://example.company", "myexample.com", "contest.com"):
            status, company = self.call(api.create_company, body={"name": website, "website": website})
            self.assertEqual((status, len(self.runs(company["id"]))), (201, 2), website)

    def test_a_new_company_and_a_new_lead_are_started_when_they_are_made(self):
        status, company = self.call(api.create_company, body={"name": "Gamma", "website": "https://gamma.com"})
        self.assertEqual((status, company["pipeline_test"], len(self.runs(company["id"])), len(self.sent)), (201, 0, 2, 1))
        self.assertEqual(self.runs("c1"), [])  # only the company that was made: the others wait for the scheduler
        lead = asyncio.run(api.create_lead(self.worker, {"source": "CONTACT_US", "name": "Delta", "website": "https://delta.com"}))
        self.assertEqual((lead["created"], len(self.runs(lead["company_id"])), len(self.sent)), (True, 2, 2))
        # The same lead again matches the company and starts nothing more.
        again = asyncio.run(api.create_lead(self.worker, {"source": "CONTACT_US", "name": "Delta", "website": "https://delta.com"}))
        self.assertEqual((again["created"], len(self.runs(lead["company_id"])), len(self.sent)), (False, 2, 2))
        # A company is stored also when its first score cannot be started.
        setattr(self.worker.RUNS, "send", None)
        self.assertEqual(self.call(api.create_company, body={"name": "Epsilon"})[0], 201)

    def test_a_company_of_a_test_costs_nothing(self):
        gamma = {"name": "Gamma", "pipeline_test": True}
        # The mark is for the preview alone, and is true or false.
        self.assertEqual(self.call(api.create_company, body=gamma)[0], 400)
        with self.assertRaises(records.BadBody):
            asyncio.run(api.create_lead(self.worker, {"source": "CONTACT_US", "name": "Delta", "pipeline_test": True}))
        setattr(self.worker, "PIPELINE_MARK", "ALLOW")
        for body in ({"name": "Gamma", "pipeline_test": "yes"}, {"name": "Gamma", "pipeline_auto_run": True}):
            self.assertEqual(self.call(api.create_company, body=body)[0], 400, body)
        status, company = self.call(api.create_company, body=gamma)
        lead = asyncio.run(api.create_lead(self.worker, {"source": "CONTACT_US", "name": "Delta", "pipeline_test": True}))
        self.assertEqual((status, company["pipeline_test"], self.get("SELECT pipeline_test FROM company WHERE id = ?", lead["company_id"])), (201, 1, [1]))
        # An import hands its mark to every company it makes.
        self.put("INSERT INTO import_batch (id, source, pipeline_test) VALUES ('i1', 'CSV', 1), ('i2', 'CSV', 0)")
        for batch, name in (("i1", "Zed"), ("i2", "Yan")):
            row = self.database.link.execute("SELECT * FROM import_batch WHERE id = ?", (batch,)).fetchone()
            names = [column[1] for column in self.database.link.execute("PRAGMA table_info(import_batch)")]
            given = {"csv": f"Name,Website\n{name},{name.lower()}.com\n", "mapping": {"Name": "company.name", "Website": "company.website"}}
            asyncio.run(csv_import.import_rows(self.database, dict(zip(names, row)), given, {"duplicates": [], "errors": []}))
        self.assertEqual(self.get("SELECT pipeline_test FROM company WHERE name IN ('Zed', 'Yan') ORDER BY name"), [0, 1])
        # Nothing was started for a marked company, when it was made or by the scheduler; the company of the other import waits for the scheduler.
        self.put("UPDATE company SET pipeline_test = 1 WHERE id IN ('c1', 'c2')")
        self.assertEqual(self.sent, [])
        self.assertEqual((self.start(), self.get("SELECT c.name FROM ai_run r JOIN property rp ON rp.id = r.property_id JOIN company c ON c.id = rp.company_id WHERE r.kind = 'RESEARCH'")), (1, ["Yan"]))

    def test_the_pipeline_tries_the_first_score_with_the_stub_and_it_is_applied(self):
        setattr(self.worker, "PIPELINE_MARK", "ALLOW")
        self.put("UPDATE ai_model SET active = 1 WHERE provider = 'STUB'")
        self.put("UPDATE setting SET value = 'OFF' WHERE key = 'auto_run.switch'")  # the stub costs nothing: no switch and no cap hold it
        status, company = self.call(api.create_company, body={"name": "Gamma", "website": "https://gamma.example", "pipeline_test": True, "pipeline_auto_run": True})
        self.assertEqual((status, len(self.sent)), (201, 1))
        self.assertEqual(self.get("SELECT DISTINCT m.provider FROM ai_run r JOIN ai_model m ON m.id = r.ai_model_id WHERE r.property_id IN (SELECT id FROM property WHERE company_id = ?)", company["id"]), ["STUB"])
        # The queue delivers the research, which starts the scoring run that waited, and the result is applied.
        while self.sent:
            message = self.sent.pop(0)
            if "found_sites" in message:  # the check of the sites the research found (specs/126-properties/spec.md)
                asyncio.run(found_sites.process_found_sites(self.worker, message["found_sites"], "m1"))
                continue
            self.assertTrue(asyncio.run(runs.process_run(self.worker, message["run_id"])))
        self.assertEqual(self.get("SELECT status FROM ai_run WHERE property_id IN (SELECT id FROM property WHERE company_id = ?) ORDER BY kind", company["id"]), ["SUCCEEDED", "SUCCEEDED"])
        self.assertEqual(self.get("SELECT sites_checked_at IS NOT NULL FROM ai_run WHERE property_id IN (SELECT id FROM property WHERE company_id = ?) AND kind = 'RESEARCH'", company["id"]), [1])
        self.assertEqual(self.get("SELECT r.applied_at IS NOT NULL AND rp.scored_at IS NOT NULL FROM ai_run r JOIN property rp ON rp.id = r.property_id JOIN company c ON c.id = rp.company_id WHERE r.kind = 'SCORING' AND c.id = ?", company["id"]), [1])
        self.assertEqual(self.runs("c1"), [])  # no other company of the test was touched

    def test_the_scheduler_starts_the_automatic_runs_and_the_pipeline_s_run_does_not(self):
        env = type("Env", (), {"DB": self.database, "RUNS": self.worker.RUNS, "EMAIL_PROVIDER": "STUB"})()
        with unittest.mock.patch.object(scheduler.logger, "disabled", True):
            self.assertEqual(asyncio.run(scheduler.run_scheduler(env, pipeline=True))["auto_runs"], 0)
            answer = asyncio.run(scheduler.run_scheduler(env))
        self.assertEqual((answer["auto_runs"], "auto_runs" in answer["failed"], len([message for message in self.sent if "run_id" in message])), (2, False, 2))


class PrimaryProperty(Harness):
    """specs/126-properties/spec.md: a company's website is its primary property, written with the company."""

    def properties(self, company: str) -> list[tuple[Any, ...]]:
        sql = "SELECT website, domain, kind, stage, is_primary, created_by FROM property WHERE company_id = ? ORDER BY created_at, id"
        return self.database.link.execute(sql, (company,)).fetchall()

    def test_a_company_with_a_website_has_its_primary_property_and_one_without_has_one_with_no_website(self):
        status, company = self.call(api.create_company, body={"name": "Gamma", "website": "https://www.gamma.com/about"})
        self.assertEqual((status, self.properties(company["id"])), (201, [("https://www.gamma.com/about", "gamma.com", "OWN_DOMAIN", "LEAD", 1, "u1")]))
        status, company = self.call(api.create_company, body={"name": "Delta"})
        waiting = [(None, None, "NO_WEBSITE", "LEAD", 1, "u1")]  # decision 28: every company has a primary property
        self.assertEqual((status, self.properties(company["id"])), (201, waiting))
        # An edit gives it a website; a later website is the same property's, and a cleared one makes it wait again.
        self.assertEqual(self.call(api.update_company, company_id=company["id"], body={"website": "https://delta.com"})[0], 200)
        self.assertEqual(self.call(api.update_company, company_id=company["id"], body={"website": "https://delta.net"})[0], 200)
        self.assertEqual(self.properties(company["id"]), [("https://delta.net", "delta.net", "OWN_DOMAIN", "LEAD", 1, "u1")])
        self.assertEqual(self.call(api.update_company, company_id=company["id"], body={"website": None})[0], 200)
        self.assertEqual(self.properties(company["id"]), waiting)
        # A platform page is a property with no domain.
        lead = asyncio.run(api.create_lead(self.worker, {"source": "CONTACT_US", "name": "Joe", "website": "https://www.facebook.com/joes"}))
        self.assertEqual(self.properties(lead["company_id"]), [("https://www.facebook.com/joes", None, "PLATFORM_PAGE", "LEAD", 1, None)])

    def test_a_site_a_person_entered_or_a_lead_gave_is_confirmed_with_its_reason(self):
        # specs/126-properties/spec.md, decision 19: whatever its kind, with the reason in the ownership history.
        status, company = self.call(api.create_company, body={"name": "Gamma", "website": "https://gamma.com"})
        lead = asyncio.run(api.create_lead(self.worker, {"source": "CONTACT_US", "name": "Joe", "website": "https://www.facebook.com/joes"}))
        status, added = self.call(properties.create_property, company_id=company["id"], body={"website": "https://shop.gamma.com"})
        sql = (
            "SELECT p.ownership || ' ' || h.source || ' ' || coalesce(h.changed_by, '-') || ' ' || h.reason FROM property p"
            " JOIN property_ownership_history h ON h.property_id = p.id WHERE p.company_id = ? ORDER BY p.created_at, p.id"
        )
        user = self.get("SELECT coalesce(display_name, email) FROM app_user WHERE id = 'u1'")[0]
        self.assertEqual((status, added["ownership"]), (201, "CONFIRMED"))
        self.assertEqual(self.get(sql, company["id"]), [f"CONFIRMED PERSON u1 Entered by {user}"] * 2)
        self.assertEqual(self.get(sql, lead["company_id"]), ["CONFIRMED AUTOMATIC - Given with the lead"])
        self.assertEqual(self.get("SELECT COUNT(*) FROM property WHERE ownership_change_reason IS NOT NULL"), [0])

    def test_a_site_is_one_company_s_and_a_second_is_refused(self):
        """Decision 16: companies are never merged, so a site that another company holds is a conflict."""
        self.assertEqual(self.call(api.update_company, company_id="c1", body={"website": "https://acme.com"})[0], 200)
        self.put("UPDATE company SET archived_at = '2026-12-01T00:00:00Z' WHERE id = 'c1'")
        # A name under the registrable domain of c1's property would be c1's subdomain: refused, naming c1 (FR-006, FR-007).
        status, body = self.call(api.create_company, body={"name": "Acme again", "website": "https://shop.acme.com"})
        self.assertEqual((status, body["company_id"]), (409, "c1"))
        status, body = self.call(api.create_company, body={"name": "Acme again", "website": "https://www.acme.com"})
        self.assertEqual((status, body["company_id"]), (409, "c1"))  # named, also when it is archived
        status, body = self.call(api.update_company, company_id="c2", body={"website": "acme.com"})
        self.assertEqual((status, body["company_id"]), (409, "c1"))
        self.assertEqual(self.call(api.create_company, body={"name": "Page", "website": "https://facebook.com/page"})[0], 201)
        status, body = self.call(api.create_company, body={"name": "Page again", "website": "https://facebook.com/page"})
        self.assertEqual(status, 409)
        # A lead for the site joins the company that holds it, archived or not, and a platform page joins its own.
        lead = asyncio.run(api.create_lead(self.worker, {"source": "CONTACT_US", "website": "https://acme.com/contact", "contact": {"name": "Pat"}}))
        self.assertEqual((lead["company_id"], lead["created"]), ("c1", False))
        first = asyncio.run(api.create_lead(self.worker, {"source": "CONTACT_US", "name": "Joe", "website": "https://www.facebook.com/joes"}))
        again = asyncio.run(api.create_lead(self.worker, {"source": "CONTACT_US", "name": "Joe", "website": "https://www.facebook.com/joes"}))
        self.assertEqual((again["company_id"], again["created"]), (first["company_id"], False))

    def test_the_stage_of_a_company_s_edit_is_its_primary_property_s(self):
        self.assertEqual(self.call(api.update_company, company_id="c1", body={"website": "https://acme.com"})[0], 200)
        self.assertEqual(self.call(api.update_company, company_id="c1", body={"stage": "PROSPECT", "stage_change_reason": "We talked."})[0], 200)
        sql = "SELECT h.from_stage || ' ' || h.to_stage || ' ' || h.source || ' ' || COALESCE(h.reason, '') FROM property_stage_history h JOIN property p ON p.id = h.property_id ORDER BY h.rowid"
        self.assertEqual((self.get("SELECT stage FROM property WHERE company_id = 'c1'"), self.get(sql)[-1]), (["PROSPECT"], "LEAD PROSPECT PERSON We talked."))

    def test_an_import_gives_each_company_its_primary_property_and_skips_a_site_that_is_taken(self):
        self.assertEqual(self.call(api.update_company, company_id="c1", body={"website": "https://acme.com"})[0], 200)
        self.put("UPDATE company SET archived_at = '2026-12-01T00:00:00Z' WHERE id = 'c1'")
        self.put("INSERT INTO import_batch (id, source, pipeline_test) VALUES ('i1', 'CSV', 1)")
        row = self.database.link.execute("SELECT * FROM import_batch WHERE id = 'i1'").fetchone()
        names = [column[1] for column in self.database.link.execute("PRAGMA table_info(import_batch)")]
        given = {"csv": "Name,Website\nZed,zed.com\nAcme,acme.com\nPage,facebook.com/page\nPage two,facebook.com/page\n", "mapping": {"Name": "company.name", "Website": "company.website"}}
        result: dict[str, Any] = {"duplicates": [], "errors": []}
        asyncio.run(csv_import.import_rows(self.database, dict(zip(names, row)), given, result))
        self.assertEqual([(item["row"], item.get("company_id"), item.get("of_row")) for item in result["duplicates"]], [(3, "c1", None), (5, None, 4)])
        sql = "SELECT c.name, p.kind FROM property p JOIN company c ON c.id = p.company_id WHERE c.import_batch_id = 'i1' ORDER BY c.name"
        self.assertEqual(self.database.link.execute(sql).fetchall(), [("Page", "PLATFORM_PAGE"), ("Zed", "OWN_DOMAIN")])


class Properties(Harness):
    """specs/126-properties/spec.md: matching a website to a property, the property routes, and stage per property."""

    def make(self, name: str, website: str) -> tuple[int, Any]:
        return self.call(api.create_company, body={"name": name, "website": website})

    def add(self, company: str, website: str, **more: Any) -> tuple[int, Any]:
        return self.call(properties.create_property, company_id=company, body={"website": website, **more})

    def test_hosted_sites_are_two_companies_and_a_subdomain_joins_its_domain(self):
        # SC-003: the private section of the Public Suffix List and the PLATFORM_SITE_HOST rules keep the customers of one
        # platform apart, and a name under a company's registrable domain is that company's.
        for one, two in (("https://acme.myshopify.com", "https://xyz.myshopify.com"), ("https://alpha.wordpress.com", "https://beta.wordpress.com")):
            first, second = self.make("One", one), self.make("Two", two)
            self.assertEqual((first[0], second[0]), (201, 201), one)
            self.assertNotEqual(first[1]["id"], second[1]["id"])
            self.assertEqual(self.get("SELECT kind FROM property WHERE company_id = ?", first[1]["id"]), ["PLATFORM_SITE"])
        status, acme = self.make("Acme", "https://acme.com")
        self.assertEqual(status, 201)
        status, shop = self.add(acme["id"], "https://shop.acme.com")
        self.assertEqual((status, shop["kind"], shop["domain"], shop["is_primary"]), (201, "OWN_SUBDOMAIN", "shop.acme.com", 0))
        # Another company may not take a name under it, and the same site is refused, naming its property.
        status, body = self.make("Other", "https://blog.acme.com")
        self.assertEqual((status, body["company_id"]), (409, acme["id"]))
        status, body = self.add(acme["id"], "shop.acme.com")
        self.assertEqual((status, body["company_id"], body["property_id"]), (409, acme["id"], shop["id"]))
        status, body = self.add("c2", "https://www.acme.com/about")
        self.assertEqual((status, body["company_id"]), (409, acme["id"]))
        # The company answers its properties, its primary one first.
        status, detail = self.call(api.get_company, company_id=acme["id"])
        self.assertEqual((status, [row["domain"] for row in detail["properties"]]), (200, ["acme.com", "shop.acme.com"]))
        status, listed = self.call(properties.list_properties, company_id=acme["id"], limit=50, cursor=0)
        self.assertEqual((status, listed["total"]), (200, 2))
        self.assertEqual(self.call(properties.list_properties, company_id="nobody", limit=50, cursor=0)[0], 404)

    def test_disqualifying_one_property_leaves_the_other_and_its_runs(self):
        # SC-002 and decision 4: nothing rolls up from one property to another.
        status, acme = self.make("Acme", "https://acme.com")
        status, shop = self.add(acme["id"], "https://acme-shop.com")
        self.assertEqual(status, 201)
        status, row = self.call(properties.update_property, property_id=shop["id"], body={"stage": "DISQUALIFIED", "disqualified_reason": "A parked page", "stage_change_reason": "Parked"})
        self.assertEqual((status, row["stage"], row["disqualified_reason"]), (200, "DISQUALIFIED", "A parked page"))
        found = self.get("SELECT domain || ' ' || stage FROM property WHERE company_id = ? ORDER BY domain", acme["id"])
        self.assertEqual(found, ["acme-shop.com DISQUALIFIED", "acme.com LEAD"])
        # The company shows DISQUALIFIED, with the reason, because one property is (decision 5).
        status, company = self.call(api.get_company, company_id=acme["id"])
        self.assertEqual((company["stage"], company["disqualified_reason"]), ("DISQUALIFIED", "A parked page"))
        self.assertEqual([item["name"] for item in self.call(api.list_companies, limit=50, cursor=0, stage=["DISQUALIFIED"])[1]["items"]], ["Acme"])
        # The RESEARCH rules hold the disqualified property and let the other one run, in both forms.
        rules = asyncio.run(screens.rules(self.database, "RESEARCH"))
        for domain, stage, held in (("acme.com", "LEAD", False), ("acme-shop.com", "DISQUALIFIED", True)):
            self.assertEqual(screening.blocked("RESEARCH", {"DOMAIN": domain, "PROPERTY_STAGE": stage}, rules), held, domain)
        blocked = screens.blocked("RESEARCH", {"DOMAIN": "p.domain", "PROPERTY_STAGE": "p.stage"})
        self.assertEqual(self.get(f"SELECT domain FROM property p WHERE company_id = ? AND NOT {blocked}", acme["id"]), ["acme.com"])
        self.assertIn("The stage of the property acme-shop.com has changed from LEAD to DISQUALIFIED.", self.entries(acme["id"]))

    def test_a_whole_business_is_disqualified_at_once(self):
        status, acme = self.make("Acme", "https://acme.com")
        self.add(acme["id"], "https://acme-shop.com", stage="DISQUALIFIED", disqualified_reason="Its own reason")
        status, answer = self.call(properties.disqualify_company, company_id=acme["id"], body={"reason": "Out of business"})
        self.assertEqual((status, answer["total"]), (200, 2))
        found = self.get("SELECT domain || ' ' || stage || ' ' || disqualified_reason FROM property WHERE company_id = ? ORDER BY domain", acme["id"])
        self.assertEqual(found, ["acme-shop.com DISQUALIFIED Its own reason", "acme.com DISQUALIFIED Out of business"])
        for body in ({}, {"reason": " "}, {"reason": "x" * 2001}):
            self.assertEqual(self.call(properties.disqualify_company, company_id=acme["id"], body=body)[0], 400, body)
        self.assertEqual(self.call(properties.disqualify_company, company_id="nobody", body={"reason": "Gone"})[0], 404)

    def test_the_primary_property_moves_and_a_removed_host_is_kept(self):
        status, acme = self.make("Acme", "https://acme.com")
        primary = self.get("SELECT id FROM property WHERE company_id = ?", acme["id"])[0]
        status, shop = self.add(acme["id"], "https://shop.acme.com", is_primary=True)
        self.assertEqual((status, shop["is_primary"]), (201, 1))
        self.assertEqual(self.get("SELECT id FROM property WHERE company_id = ? AND is_primary = 1", acme["id"]), [shop["id"]])
        # A company keeps a primary property: it is moved by naming another, not by clearing the mark.
        self.assertEqual(self.call(properties.update_property, property_id=shop["id"], body={"is_primary": False})[0], 400)
        self.assertEqual(self.call(properties.update_property, property_id=primary, body={"is_primary": True})[0], 200)
        self.assertEqual(self.get("SELECT id FROM property WHERE company_id = ? AND is_primary = 1", acme["id"]), [primary])
        # A property with a deal is not deleted; one without goes, its host is kept, and the primary mark moves on.
        self.put("INSERT INTO deal (id, property_id, name) VALUES ('d1', ?, 'Shop')", shop["id"])
        self.assertEqual(self.call(properties.delete_property, property_id=shop["id"])[0], 409)
        self.put("DELETE FROM deal WHERE id = 'd1'")
        self.assertEqual(self.call(properties.delete_property, property_id=primary)[0], 204)
        self.assertEqual(self.get("SELECT id FROM property WHERE company_id = ? AND is_primary = 1", acme["id"]), [shop["id"]])
        self.assertEqual(self.get("SELECT host FROM property_not_related WHERE company_id = ?", acme["id"]), ["acme.com"])
        self.assertEqual(self.call(properties.get_property, property_id=primary)[0], 404)

    def test_a_new_website_of_a_property_is_matched_again(self):
        status, acme = self.make("Acme", "https://acme.com")
        status, other = self.make("Other", "https://other.com")
        status, shop = self.add(acme["id"], "https://acme-shop.com")
        status, body = self.call(properties.update_property, property_id=shop["id"], body={"website": "https://www.other.com"})
        self.assertEqual((status, body["company_id"]), (409, other["id"]))
        status, row = self.call(properties.update_property, property_id=shop["id"], body={"website": "https://store.acme.com"})
        self.assertEqual((status, row["domain"], row["kind"]), (200, "store.acme.com", "OWN_SUBDOMAIN"))
        said = (
            'The website of the property acme-shop.com has changed from "https://acme-shop.com" to "https://store.acme.com".'
            ' The domain of the property acme-shop.com has changed from "acme-shop.com" to "store.acme.com".'
            " The kind of the property acme-shop.com has changed from OWN_DOMAIN to OWN_SUBDOMAIN."
        )
        self.assertEqual(self.entries(acme["id"])[-1], said)


class Ownership(Harness):
    """specs/126-properties/spec.md, decisions 19 to 26: confirming, holding, and moving a property, the hosts that are
    not related, conflicts, and Ownership to review."""

    def make(self, name: str, website: str) -> Any:
        status, company = self.call(api.create_company, body={"name": name, "website": website})
        self.assertEqual(status, 201)
        return company

    def found(self, company: str, website: str, domain: str, created_at: str = "2026-12-20T00:00:00Z") -> str:
        """A property as research will add it in Part 2f: UNCONFIRMED, by Carmen."""
        made = f"p-{domain}"
        self.put(
            "INSERT INTO property (id, company_id, website, domain, kind, stage, is_primary, ownership, created_at) VALUES (?, ?, ?, ?, 'OWN_DOMAIN', 'LEAD', 0, 'UNCONFIRMED', ?)",
            made, company, website, domain, created_at,
        )
        return made

    def history(self, property_id: str) -> list[str]:
        sql = (
            "SELECT coalesce(from_company_id, '-') || ' ' || company_id || ' ' || coalesce(from_ownership, '-') || ' ' || to_ownership"
            " || ' ' || held || ' ' || source || ' ' || coalesce(reason, '-') FROM property_ownership_history WHERE property_id = ? ORDER BY rowid"
        )
        return self.get(sql, property_id)

    def test_a_person_confirms_and_unconfirms_a_property_with_a_reason(self):
        acme = self.make("Acme", "https://acme.com")
        shop = self.found(acme["id"], "https://acme-shop.com", "acme-shop.com")
        status, row = self.call(ownership.set_ownership, property_id=shop, body={"ownership": "CONFIRMED", "reason": "Its footer names Acme."})
        self.assertEqual((status, row["ownership"], row["ownership_change_reason"]), (200, "CONFIRMED", None))
        status, row = self.call(ownership.set_ownership, property_id=shop, body={"ownership": "UNCONFIRMED"})
        self.assertEqual((status, row["ownership"]), (200, "UNCONFIRMED"))
        self.assertEqual(self.call(ownership.set_ownership, property_id=shop, body={"ownership": "UNCONFIRMED"})[0], 200)  # nothing changes
        self.assertEqual(
            self.history(shop),
            [f"- {acme['id']} - UNCONFIRMED 0 AUTOMATIC -", f"- {acme['id']} UNCONFIRMED CONFIRMED 0 PERSON Its footer names Acme.", f"- {acme['id']} CONFIRMED UNCONFIRMED 0 PERSON -"],
        )
        self.assertEqual(self.entries(acme["id"])[-2:], [
            "The ownership of the property acme-shop.com has changed from UNCONFIRMED to CONFIRMED.",
            "The ownership of the property acme-shop.com has changed from CONFIRMED to UNCONFIRMED.",
        ])
        self.assertEqual(self.get("SELECT kind FROM activity WHERE company_id = ? ORDER BY rowid DESC LIMIT 1", acme["id"]), ["OWNERSHIP_CHANGE"])
        for wrong in ({"ownership": "MAYBE"}, {}, {"ownership": "CONFIRMED", "reason": " "}, {"ownership": "CONFIRMED", "reason": "x" * 2001}):
            self.assertEqual(self.call(ownership.set_ownership, property_id=shop, body=wrong)[0], 400, wrong)
        self.assertEqual(self.call(ownership.set_ownership, property_id="nope", body={"ownership": "CONFIRMED"})[0], 404)
        status, listed = self.call(ownership.ownership_history, property_id=shop, limit=50, cursor=0)
        self.assertEqual((status, listed["total"], listed["items"][0]["to_ownership"], listed["items"][1]["changed_by_name"]), (200, 3, "UNCONFIRMED", "Ann"))

    def test_an_unconfirmed_property_counts_in_no_combined_score(self):
        # Decision 22: it is scored for itself, and the company takes its scores only once it is confirmed.
        rows = [{"id": "a", "is_primary": 1, "created_at": "1"}, {"id": "b", "is_primary": 0, "created_at": "2", "ownership": "UNCONFIRMED"}]
        score = {"fit_score": 50, "confidence": 80, "recommendation": "MAYBE"}
        scored = {"a": {"services": {"s1": {**score, "need_score": 10}}, "offerings": {}}, "b": {"services": {"s1": {**score, "need_score": 90}}, "offerings": {}}}
        services = [{"id": "s1", "offered": 1, "active": 1, "sort_order": 1}]
        self.assertEqual(scoring.combine(rows, scored, services)["services"]["s1"]["property_id"], "a")
        rows[1]["ownership"] = "CONFIRMED"
        self.assertEqual(scoring.combine(rows, scored, services)["services"]["s1"]["property_id"], "b")

    def test_an_unconfirmed_property_is_held_with_a_note_and_listed_for_review(self):
        acme = self.make("Acme", "https://acme.com")
        beta = self.make("Beta", "https://beta.com")
        shop = self.found(acme["id"], "https://acme-shop.com", "acme-shop.com", "2026-12-19T00:00:00Z")
        self.put("INSERT INTO enrichment_fact (id, property_id, key, value, source) VALUES ('o1', ?, 'site_owner_name', 'Acme Inc.', 'AI')", shop)
        beta_site = self.get("SELECT id FROM property WHERE company_id = ?", beta["id"])[0]
        self.put("INSERT INTO ownership_conflict (id, company_id, property_id, website, found_at) VALUES ('k1', ?, ?, 'https://beta.com', '2026-12-20T00:00:00Z')", acme["id"], beta_site)
        self.assertEqual(self.call(ownership.hold_property, property_id=beta_site, body={"note": "Ask Beta"})[0], 409)  # a confirmed property is not held
        self.assertEqual(self.call(ownership.hold_property, property_id=shop, body={})[0], 400)
        status, row = self.call(ownership.hold_property, property_id=shop, body={"note": "Ask Acme first."})
        self.assertEqual((status, row["ownership"], row["ownership_held_at"] is not None), (200, "UNCONFIRMED", True))
        self.assertEqual(self.history(shop)[-1], f"- {acme['id']} UNCONFIRMED UNCONFIRMED 1 PERSON Ask Acme first.")
        status, review = self.call(ownership.ownership_review, limit=50, cursor=0)
        self.assertEqual((status, review["total"]), (200, 2))
        conflict, unconfirmed = review["items"]
        self.assertEqual((conflict["item"], conflict["conflict_id"], conflict["holder_company_name"], conflict["company_name"], conflict["site_owner"]), ("CONFLICT", "k1", "Beta", "Acme", {}))
        self.assertEqual((unconfirmed["item"], unconfirmed["domain"], unconfirmed["held_note"], unconfirmed["site_owner"]), ("UNCONFIRMED", "acme-shop.com", "Ask Acme first.", {"site_owner_name": "Acme Inc."}))
        # Confirming ends the hold, and the property leaves the review.
        status, row = self.call(ownership.set_ownership, property_id=shop, body={"ownership": "CONFIRMED"})
        self.assertEqual((row["ownership"], row["ownership_held_at"]), ("CONFIRMED", None))
        self.assertEqual([item["item"] for item in self.call(ownership.ownership_review, limit=50, cursor=0)[1]["items"]], ["CONFLICT"])
        # Keeping the site where it is closes the conflict, once.
        status, closed = self.call(ownership.resolve_conflict, conflict_id="k1", body={"note": "Beta's own site"})
        self.assertEqual((status, closed["resolved_by"], closed["note"]), (200, "u1", "Beta's own site"))
        self.assertEqual(self.call(ownership.resolve_conflict, conflict_id="k1", body={})[0], 409)
        self.assertEqual(self.call(ownership.resolve_conflict, conflict_id="nope", body={})[0], 404)
        self.assertEqual(self.entries(acme["id"])[-1], "The site https://beta.com stays with the company Beta: it is not this company's.")
        self.assertEqual(self.call(ownership.ownership_review, limit=50, cursor=0)[1]["total"], 0)

    def test_a_property_moves_to_another_company_with_all_of_its_data(self):
        acme = self.make("Acme", "https://acme.com")
        beta = self.call(api.create_company, body={"name": "Beta"})[1]  # its primary property has no website
        primary = self.get("SELECT id FROM property WHERE company_id = ?", acme["id"])[0]
        shop = self.found(acme["id"], "https://beta-shop.com", "beta-shop.com")
        model = self.get("SELECT id FROM ai_model LIMIT 1")[0]
        criterion = self.get("SELECT id FROM rubric_criterion WHERE answer_type = 'YES_NO' LIMIT 1")[0]
        for run in ("r1", "r2"):
            self.put("INSERT INTO ai_run (id, property_id, run_trigger, kind, ai_model_id, status, recommendation) VALUES (?, ?, 'MANUAL', 'SCORING', ?, 'SUCCEEDED', NULL)", run, shop, model)
        self.put("INSERT INTO qna (id, company_id, kind, ai_run_id, question) VALUES ('q1', ?, 'ASKED', 'r1', 'Why?')", acme["id"])
        self.put("INSERT INTO enrichment_fact (id, property_id, key, value, source) VALUES ('f1', ?, 'https', 'YES', 'MANUAL')", shop)
        self.put("INSERT INTO rubric_answer (property_id, criterion_id, value, points, source) VALUES (?, ?, 'YES', 1, 'MANUAL')", shop, criterion)
        self.put("INSERT INTO ownership_conflict (id, company_id, property_id, website) VALUES ('k1', ?, ?, 'https://beta-shop.com')", beta["id"], shop)
        self.put("INSERT INTO property_not_related (company_id, host) VALUES (?, 'beta-shop.com')", beta["id"])
        # A deal holds it where it is.
        self.put("INSERT INTO deal (id, property_id, name) VALUES ('d1', ?, 'Shop')", shop)
        self.assertEqual(self.call(ownership.move_property, property_id=shop, body={"company_id": beta["id"]})[0], 409)
        self.put("DELETE FROM deal WHERE id = 'd1'")
        for wrong in ({}, {"company_id": "nobody"}, {"company_id": acme["id"]}):
            self.assertEqual(self.call(ownership.move_property, property_id=shop, body=wrong)[0], 400, wrong)
        status, row = self.call(ownership.move_property, property_id=shop, body={"company_id": beta["id"], "reason": "Beta runs it."})
        self.assertEqual((status, row["company_id"], row["ownership"], row["is_primary"]), (200, beta["id"], "CONFIRMED", 1))
        for table in ("ai_run", "enrichment_fact", "rubric_answer"):
            self.assertEqual(self.get(f"SELECT DISTINCT p.company_id FROM {table} t JOIN property p ON p.id = t.property_id"), [beta["id"]], table)
        self.assertEqual(self.get("SELECT DISTINCT company_id FROM qna WHERE company_id IN (?, ?)", acme["id"], beta["id"]), [beta["id"]])
        # Beta's property with no website held nothing: the moved property took its place (decision 28).
        self.assertEqual(self.get("SELECT kind FROM property WHERE company_id = ?", beta["id"]), ["OWN_DOMAIN"])
        self.assertEqual(self.history(shop)[-1], f"{acme['id']} {beta['id']} UNCONFIRMED CONFIRMED 0 PERSON Beta runs it.")
        self.assertEqual(self.entries(acme["id"])[-1], "The property beta-shop.com was moved to the company Beta.")
        self.assertEqual(self.entries(beta["id"])[-1], "The property beta-shop.com was moved here from the company Acme.")
        self.assertEqual(self.get("SELECT resolved_by FROM ownership_conflict WHERE id = 'k1'"), ["u1"])
        self.assertEqual(self.get("SELECT host FROM property_not_related WHERE company_id = ?", beta["id"]), [])
        self.assertEqual(self.get("SELECT host || ' ' || note FROM property_not_related WHERE company_id = ?", acme["id"]), ["beta-shop.com Moved to Beta"])
        self.assertEqual(self.get("SELECT id FROM property WHERE company_id = ? AND is_primary = 1", acme["id"]), [primary])
        # The primary property moves too, and the old company, left with none, gets a property with no website.
        status, row = self.call(ownership.move_property, property_id=primary, body={"company_id": beta["id"]})
        self.assertEqual((status, row["is_primary"]), (200, 0))
        self.assertEqual(self.get("SELECT kind || ' ' || is_primary FROM property WHERE company_id = ?", acme["id"]), ["NO_WEBSITE 1"])

    def test_a_host_that_is_not_related_is_listed_and_reconsidered(self):
        acme = self.make("Acme", "https://acme.com")
        self.put("INSERT INTO property_not_related (company_id, host, note) VALUES (?, 'acme-old.com', 'A former owner')", acme["id"])
        status, listed = self.call(ownership.list_not_related, company_id=acme["id"], limit=50, cursor=0)
        self.assertEqual((status, listed["total"], listed["items"][0]["host"]), (200, 1, "acme-old.com"))
        self.assertEqual(self.call(ownership.list_not_related, company_id="nobody", limit=50, cursor=0)[0], 404)
        status, row = self.call(ownership.reconsider_not_related, company_id=acme["id"], body={"host": " Acme-Old.com "})
        self.assertEqual((status, row["note"]), (200, "A former owner"))
        self.assertEqual(self.entries(acme["id"])[-1], "The site acme-old.com is no longer marked as not related to this company.")
        before = len(self.entries(acme["id"]))
        self.assertEqual(self.call(ownership.reconsider_not_related, company_id=acme["id"], body={"host": "acme-old.com"})[0], 404)
        self.assertEqual(len(self.entries(acme["id"])), before)  # no entry for a row that is not there
        self.assertEqual(self.call(ownership.reconsider_not_related, company_id=acme["id"], body={})[0], 400)


class FoundSites(Harness):
    """specs/126-properties/spec.md, decisions 14 to 24: the sites a research run found are checked after it."""

    def setUp(self) -> None:
        super().setUp()
        self.homes: dict[str, Any] = {}
        original = found_sites.read_home

        async def home(website: str | None) -> Any:
            return self.homes.get(website or "")

        found_sites.read_home = home
        self.addCleanup(setattr, found_sites, "read_home", original)

    def research(self, company: str, sites: list[str], auto_apply: int = 1, run: str = "r1") -> str:
        model = self.get("SELECT id FROM ai_model LIMIT 1")[0]
        prop = self.get("SELECT id FROM property WHERE company_id = ? AND is_primary = 1", company)[0]
        self.put(
            "INSERT INTO ai_run (id, property_id, run_trigger, kind, ai_model_id, status, auto_apply, finished_at) VALUES (?, ?, 'MANUAL', 'RESEARCH', ?, 'SUCCEEDED', ?, '2026-12-20T00:00:00Z')",
            run, prop, model, auto_apply,
        )
        for number, site in enumerate(sites):
            self.put("INSERT INTO ai_run_fact (id, ai_run_id, key, value) VALUES (?, ?, 'company_site', ?)", f"{run}-f{number}", run, site)
        return run

    def check(self, run: str = "r1") -> None:
        asyncio.run(found_sites.process_found_sites(self.worker, run, "message-1"))

    def owned(self, company: str) -> list[str]:
        return self.get("SELECT coalesce(domain, website) || ' ' || kind || ' ' || ownership FROM property WHERE company_id = ? ORDER BY created_at, coalesce(domain, website)", company)

    def test_each_found_site_is_added_confirmed_or_unconfirmed_or_is_a_conflict(self):
        acme = self.call(api.create_company, body={"name": "Acme Plumbing, LLC", "website": "https://acme.com"})[1]
        beta = self.call(api.create_company, body={"name": "Beta", "website": "https://beta.com"})[1]
        self.put("INSERT INTO property_not_related (company_id, host) VALUES (?, 'acme-old.com')", acme["id"])
        self.homes["https://acme-store.com"] = ("https://acme-store.com/", "Welcome to Acme Plumbing", [("https://www.acme.com/about", "About us")])
        self.homes["https://acme-blog.com"] = ("https://acme-blog.com/", "A blog about pipes", [("https://acme.com/", "Home")])  # no name: not enough
        run = self.research(acme["id"], ["https://shop.acme.com", "https://acme-store.com", "https://acme-blog.com", "https://www.facebook.com/acmeplumbing",
                                         "https://beta.com/about", "https://acme-old.com", "https://acme.com", "not a site"])
        self.check(run)
        self.assertEqual(sorted(self.owned(acme["id"])), [
            "acme-blog.com OWN_DOMAIN UNCONFIRMED",
            "acme-store.com OWN_DOMAIN CONFIRMED",
            "acme.com OWN_DOMAIN CONFIRMED",
            "https://www.facebook.com/acmeplumbing PLATFORM_PAGE UNCONFIRMED",
            "shop.acme.com OWN_SUBDOMAIN CONFIRMED",
        ])
        reasons = self.get("SELECT h.reason FROM property_ownership_history h JOIN property p ON p.id = h.property_id WHERE p.domain IN ('shop.acme.com', 'acme-store.com', 'acme-blog.com') ORDER BY p.domain")
        self.assertEqual(reasons, [
            "Found by research",
            "Its home page links to acme.com, a confirmed property of the company, and shows the company's name",
            "A name under acme.com, a confirmed property of the company",
        ])
        beta_site = self.get("SELECT id FROM property WHERE company_id = ?", beta["id"])[0]
        self.assertEqual(self.get("SELECT company_id || ' ' || property_id || ' ' || ai_run_id FROM ownership_conflict"), [f"{acme['id']} {beta_site} {run}"])
        self.assertIn("Research found the site shop.acme.com, which is now a property of this company, confirmed: a name under acme.com, a confirmed property of the company.", self.entries(acme["id"]))
        self.assertEqual(self.get("SELECT sites_checked_at IS NOT NULL FROM ai_run WHERE id = ?", run), [1])
        # A second delivery changes nothing.
        before = len(self.entries(acme["id"]))
        self.put("UPDATE ai_run SET sites_checked_at = NULL WHERE id = ?", run)
        self.check(run)
        self.assertEqual((len(self.entries(acme["id"])), self.get("SELECT COUNT(*) FROM ownership_conflict")), (before, [1]))

    def test_a_contact_s_email_at_the_site_confirms_it_and_the_researched_property_is_checked_too(self):
        acme = self.call(api.create_company, body={"name": "Acme Plumbing", "website": "https://acme.com"})[1]
        self.put("INSERT INTO contact (id, company_id, name, email) VALUES ('k1', ?, 'Pat', 'pat@acmeplumbing.net')", acme["id"])
        self.homes["https://acmeplumbing.net"] = ("https://acmeplumbing.net/", "ACME   plumbing serves the valley", [])
        found = self.research(acme["id"], ["https://acmeplumbing.net"])
        self.check(found)
        self.assertIn("acmeplumbing.net OWN_DOMAIN CONFIRMED", self.owned(acme["id"]))
        # A found property that is UNCONFIRMED is checked again after its own research.
        store = "p-store"
        self.put("INSERT INTO property (id, company_id, website, domain, kind, stage, is_primary, ownership) VALUES (?, ?, 'https://acme-store.com', 'acme-store.com', 'OWN_DOMAIN', 'LEAD', 0, 'UNCONFIRMED')", store, acme["id"])
        self.homes["https://acme-store.com"] = ("https://acme-store.com/", "Acme Plumbing store", [("https://acmeplumbing.net/contact", "Contact")])
        model = self.get("SELECT id FROM ai_model LIMIT 1")[0]
        self.put("INSERT INTO ai_run (id, property_id, run_trigger, kind, ai_model_id, status, auto_apply) VALUES ('r2', ?, 'FIRST_SCORE', 'RESEARCH', ?, 'SUCCEEDED', 1)", store, model)
        self.check("r2")
        self.assertEqual(self.get("SELECT ownership FROM property WHERE id = ?", store), ["CONFIRMED"])
        self.assertEqual(self.get("SELECT kind FROM activity WHERE company_id = ? ORDER BY rowid DESC LIMIT 1", acme["id"]), ["OWNERSHIP_CHANGE"])

    def test_a_comparison_changes_nothing_and_the_scheduler_queues_a_check_that_was_cut_off(self):
        acme = self.call(api.create_company, body={"name": "Acme", "website": "https://acme.com"})[1]
        self.research(acme["id"], ["https://acme-store.com"], auto_apply=0)
        self.check("r1")
        self.assertEqual(self.get("SELECT COUNT(*) FROM property WHERE company_id = ?", acme["id"]), [1])
        self.research(acme["id"], ["https://acme-store.com"], run="r2")
        self.assertEqual(asyncio.run(found_sites.found_sites_due(self.worker, "2026-12-21T00:00:00Z")), 1)
        self.assertEqual(self.sent, [{"found_sites": "r2"}])

    def test_the_evidence_needs_the_company_s_name_as_whole_words(self):
        self.assertEqual(found_sites.name_of("Acme Plumbing, LLC"), "acme plumbing")
        self.assertIsNone(found_sites.name_of("AB Inc."))  # too short to tell pages apart
        self.assertTrue(found_sites.shows_name("Call ACME-Plumbing today", "Acme Plumbing LLC"))
        self.assertFalse(found_sites.shows_name("Acme Plumbingworks", "Acme Plumbing"))
        self.assertIsNone(found_sites.evidence("x.com", "Acme Plumbing", "https://x.com/", [("mailto:a@acme.com", "Mail")], "Acme Plumbing", ["acme.com"], []))
        self.assertEqual(found_sites.links_to("https://x.com/", [("/about", "About"), ("https://blog.acme.com/", "Blog")], ["acme.com"]), "acme.com")


class PropertySites(Harness):
    """specs/126-properties/spec.md, Part 2d: each property has its own logo and its own uptime checks, and a company
    shows the logo of its primary property."""

    def setUp(self) -> None:
        super().setUp()
        self.stage("c1", "LEAD", "acme.com")
        self.put("UPDATE property SET website = 'https://acme.com' WHERE id = 'p-c1'")
        self.put(
            "INSERT INTO property (id, company_id, website, domain, kind, stage, is_primary, ownership) VALUES"
            " ('shop', 'c1', 'https://shop.acme.com', 'shop.acme.com', 'OWN_SUBDOMAIN', 'LEAD', 0, 'UNCONFIRMED'),"
            " ('page', 'c1', 'https://facebook.com/acme', NULL, 'PLATFORM_PAGE', 'LEAD', 0, 'UNCONFIRMED')"
        )
        self.no_website("c2")  # so that c1's properties are the only sites to look at

    def test_each_property_with_its_own_domain_is_checked_and_stores_its_own_fact(self):
        checked: list[str] = []

        async def check(url: str) -> dict[str, Any]:
            checked.append(url)
            return {"up": 1, "status": 200, "duration_ms": 5, "detail": None}

        env = type("Env", (), {"DB": self.database})()
        with unittest.mock.patch.object(pages, "check_site", check):
            self.assertEqual(asyncio.run(uptime.uptime_checks(env, {})), 2)  # an unconfirmed property too; never a platform page
        self.assertEqual(sorted(checked), ["https://acme.com", "https://shop.acme.com"])
        self.assertEqual(self.get("SELECT property_id FROM uptime_check ORDER BY property_id"), ["p-c1", "shop"])
        self.assertEqual(self.get("SELECT property_id FROM enrichment_fact WHERE key = 'uptime_percent' ORDER BY property_id"), ["p-c1", "shop"])
        self.assertEqual(self.call(uptime.read_uptime, company_id="c1", property_id="shop")[1]["checks"], 1)
        self.assertEqual(self.call(uptime.read_uptime, company_id="c1", property_id="page")[1]["measuring"], False)
        self.assertEqual(self.call(uptime.start_uptime, company_id="c1", property_id="page")[0], 409)
        self.assertEqual(self.call(uptime.read_uptime, company_id="c1", property_id="nope")[0], 400)
        self.assertEqual(self.call(uptime.read_uptime, company_id="c2")[1]["checks"], 0)  # no property: nothing measured
        # A property in another stage is not checked again, while the others are.
        self.put("UPDATE property SET stage = 'CUSTOMER' WHERE id = 'shop'")
        self.put("UPDATE uptime_check SET checked_at = '2026-01-01T00:00:00Z'")
        checked.clear()
        with unittest.mock.patch.object(pages, "check_site", check):
            asyncio.run(uptime.uptime_checks(env, {}))
        self.assertEqual(checked, ["https://acme.com"])

    def test_each_property_has_its_own_logo_and_the_company_shows_its_primary_ones(self):
        async def find(website: str, most: int) -> Any:
            return (b"\x89PNG\r\n\x1a\n" + b"0" * 20, "image/png")

        async def keep(env: Any, property_id: str, icon: Any) -> str:
            return f"{property_id}/k"

        env = type("Env", (), {"DB": self.database, "LOGOS": unittest.mock.AsyncMock()})()
        with unittest.mock.patch.object(pages, "find_icon", find), unittest.mock.patch.object(logos, "keep", keep):
            self.assertEqual(asyncio.run(logos.logo_checks(env, {})), 3)  # the platform page is recorded with no logo
        self.assertEqual(self.get("SELECT logo_key FROM property WHERE company_id = 'c1' ORDER BY id"), ["p-c1/k", None, "shop/k"])  # p-c1, page, shop
        status, company = self.call(api.get_company, company_id="c1")
        self.assertEqual((status, company["logo_key"], company["logo_website"]), (200, "p-c1/k", "https://acme.com"))

    def test_a_deleted_company_takes_the_logos_of_its_properties_with_it(self):
        self.put("UPDATE property SET logo_key = 'p-c1/k' WHERE id = 'p-c1'")
        self.put("UPDATE property SET logo_key = 'shop/k' WHERE id = 'shop'")
        removed: list[Any] = []

        async def remove(env: Any, keys: list[Any]) -> None:
            removed.extend(keys)

        with unittest.mock.patch.object(api.logos, "remove", remove):
            self.assertEqual(self.call(api.delete_company, company_id="c1")[0], 204)
        self.assertEqual(sorted(key for key in removed if key), ["p-c1/k", "shop/k"])


class ScreenRules(Harness):
    """specs/125-run-rules/spec.md, FR-007 and FR-008: the routes of the screening rules."""

    RULE = {"purpose": "RESEARCH", "subject": "DOMAIN", "match_type": "UNDER", "effect": "BLOCK", "value": "spam.com", "note": "Spam"}

    def test_a_rule_is_added_listed_turned_off_and_never_deleted(self):
        status, rule = self.call(api.create_screen_rule, body=self.RULE)
        self.assertEqual((status, rule["active"], rule["built_in"], rule["created_by"]), (201, 1, 0, "u1"))
        self.assertEqual(self.call(api.create_screen_rule, body=self.RULE)[0], 409)  # one rule for a purpose, subject, match, and value
        status, page = self.call(api.list_screen_rules, purpose="RESEARCH", active=True, limit=100, cursor=0)
        self.assertEqual(status, 200)
        self.assertIn(rule["id"], [item["id"] for item in page["items"]])
        self.assertEqual(page["total"], len(page["items"]))
        status, changed = self.call(api.update_screen_rule, rule_id=rule["id"], body={"active": False, "value": "spam.net"})
        self.assertEqual((status, changed["active"], changed["value"]), (200, 0, "spam.net"))
        self.assertEqual(self.call(api.update_screen_rule, rule_id="nope", body={"active": False})[0], 404)
        self.assertEqual(self.call(api.update_screen_rule, rule_id=rule["id"], body={"active": True}, user="u2")[0], 200)  # the role is checked by the route's action

    def test_a_built_in_rule_takes_active_alone(self):
        built_in = self.get("SELECT id FROM screen_rule WHERE built_in = 1 AND purpose = 'RESEARCH' AND match_type = 'IP_ADDRESS'")[0]
        self.assertEqual(self.call(api.update_screen_rule, rule_id=built_in, body={"note": "Mine"})[0], 400)
        self.assertEqual(self.call(api.update_screen_rule, rule_id=built_in, body={"active": False})[1]["active"], 0)
        self.assertEqual(self.call(api.update_screen_rule, rule_id=built_in, body={"active": True})[1]["active"], 1)

    def test_a_rule_that_cannot_hold_is_refused(self):
        for wrong in (
            {"value": "Spam.com"},
            {"value": ""},
            {"value": "spam com"},
            {"match_type": "IP_ADDRESS"},
            {"match_type": "CONTAINS"},
            {"purpose": "NOPE"},
            {"subject": "PROPERTY_STAGE", "value": "DISQUALIFIED"},
            {"subject": "EMAIL", "match_type": "EXACT", "value": "a@b@c"},
            {"value": "a" * 254},
        ):
            self.assertEqual(self.call(api.create_screen_rule, body={**self.RULE, **wrong})[0], 400, wrong)
        for right in ({"match_type": "IP_ADDRESS", "value": "", "purpose": "PLATFORM_SITE_HOST"}, {"subject": "PROPERTY_STAGE", "match_type": "EXACT", "value": "LEAD"}, {"subject": "EMAIL", "match_type": "EXACT", "value": "a@spam.com", "purpose": "EMAIL_CHECK"}):
            self.assertEqual(self.call(api.create_screen_rule, body={**self.RULE, **right})[0], 201, right)

    def test_a_service_token_starts_no_more_research_runs_at_once_than_auto_run_per_run(self):
        self.primary("c1")
        models = self.get("SELECT id FROM ai_model WHERE active = 1 AND can_research = 1 AND provider <> 'STUB' ORDER BY sort_order LIMIT 2")
        self.assertEqual(len(models), 2)
        self.put("UPDATE setting SET value = '1' WHERE key = 'auto_run.per_run'")
        self.assertEqual(self.call(runs.start_runs, user=None, company_id="c1", body={"kind": "RESEARCH", "ai_model_ids": models})[0], 400)
        self.assertEqual(self.call(runs.start_runs, company_id="c1", body={"kind": "RESEARCH", "ai_model_ids": models})[0], 202)  # a person is not held
        self.assertEqual(self.get("SELECT DISTINCT run_trigger FROM ai_run"), ["MANUAL"])
        self.assertEqual(self.call(runs.start_runs, user=None, company_id="c1", body={"kind": "RESEARCH", "ai_model_ids": models[:1]})[0], 202)
        self.assertEqual(self.get("SELECT COUNT(*) FROM ai_run WHERE run_trigger = 'SERVICE'"), [2])  # its research and its scoring


class DailyBudget(Harness):
    """specs/123-daily-ai-budget/spec.md: one budget for every paid run of a day, from 00:00 UTC. A person's run always runs;
    every other run waits as HELD for a day with room, and is started again, oldest first."""

    def setUp(self) -> None:
        super().setUp()
        self.claude = self.get("SELECT id FROM ai_model WHERE provider = 'CLAUDE' AND active = 1 AND can_research = 1 ORDER BY sort_order LIMIT 1")[0]
        self.scorer = self.get("SELECT id FROM ai_model WHERE active = 1 AND can_score = 1 AND provider <> 'STUB' ORDER BY can_research, sort_order LIMIT 1")[0]
        self.put("UPDATE setting SET value = 'Ann <ann@test.example>' WHERE key = 'digest.recipient'")

    def budget(self, dollars: str) -> None:
        self.put("UPDATE setting SET value = ? WHERE key = 'ai.daily_budget_usd'", dollars)

    def queued(self, run: str, company: str = "c1", kind: str = "RESEARCH", model: str | None = None, at: str = "2026-12-19T10:00:00.000Z", **columns: object) -> None:
        names = "".join(f", {name}" for name in columns)
        marks = ", ?" * len(columns)
        self.put(
            f"INSERT INTO ai_run (id, property_id, kind, ai_model_id, model_id_used, run_trigger, created_at{names}) SELECT ?, 'p-' || ?, ?, id, model_id, 'SERVICE', ?{marks} FROM ai_model WHERE id = ?",
            run, company, kind, at, *columns.values(), model or self.claude,
        )

    def claim(self, run: str) -> str:
        asyncio.run(runs.process_run(self.worker, run))  # the model is never reached here: the Worker has no key
        return self.get("SELECT status FROM ai_run WHERE id = ?", run)[0]

    def emails(self) -> list[Any]:
        return self.get("SELECT subject FROM notification WHERE kind = 'BUDGET_REACHED'")

    def test_a_run_that_does_not_fit_is_held_with_its_scoring_and_one_email_says_so(self):
        self.budget("0.30")
        self.queued("r1")
        self.queued("s1", kind="SCORING", model=self.scorer, input_run_id="r1", at="2026-12-19T10:00:00.001Z")
        self.assertEqual(self.claim("r1"), "HELD")  # 0.35 and 0.02 are more than 0.30
        self.assertEqual(self.get("SELECT status FROM ai_run WHERE id = 's1'"), ["QUEUED"])  # it waits for its research
        self.assertEqual(self.get("SELECT held_at IS NOT NULL FROM ai_run WHERE id = 'r1'"), [1])
        # The scheduler does not take a held run, or the scoring that waits for it, for stuck.
        self.assertEqual(asyncio.run(runs.stop_stuck_runs(self.worker, {"ai.run.stuck_minutes": "20"})), 0)
        # One email a day, with what waits.
        self.queued("r2", company="c2")
        self.assertEqual(self.claim("r2"), "HELD")
        self.assertEqual(len(self.emails()), 1)
        self.assertRegex(self.emails()[0], r"^Daily AI budget or run cap reached on \d{4}-\d{2}-\d{2}$")
        body = self.get("SELECT body FROM notification WHERE kind = 'BUDGET_REACHED'")[0]
        self.assertIn("AI runs held for a day with room: 1", body)  # the first hold of the day sends it
        self.assertIn("$0.00 of $0.30", body)

    def test_held_runs_start_again_oldest_first_while_a_day_has_room(self):
        self.budget("0")
        for run, company, at in (("r1", "c1", "2026-12-19T10:00:00.000Z"), ("r2", "c2", "2026-12-19T09:00:00.000Z")):
            self.queued(run, company=company, at=at)
            self.assertEqual(self.claim(run), "HELD")
        self.assertEqual(asyncio.run(budget.release_held(self.worker)), 0)  # no room yet
        self.budget("0.40")  # room for one: the older first, and the step stops at the next
        self.assertEqual(asyncio.run(budget.release_held(self.worker)), 1)
        self.assertEqual((self.get("SELECT id FROM ai_run WHERE status = 'QUEUED'"), self.sent), (["r2"], [{"run_id": "r2"}]))
        self.assertEqual(asyncio.run(budget.release_held(self.worker)), 0)  # r2 is queued, so r1 does not fit after it
        self.budget("1")
        self.assertEqual(asyncio.run(budget.release_held(self.worker)), 1)
        self.assertEqual(self.get("SELECT COUNT(*) FROM ai_run WHERE status = 'HELD'"), [0])

    def test_a_run_counts_what_began_today_and_the_queued_runs_before_it(self):
        self.budget("0.50")
        self.queued("r1", at="2026-12-19T09:00:00.000Z")
        self.queued("r2", company="c2", at="2026-12-19T10:00:00.000Z")
        self.assertEqual(self.claim("r2"), "HELD")  # r1 is queued before it: 0.35 and 0.35 are more than 0.50
        self.assertNotEqual(self.claim("r1"), "HELD")  # r1 has room
        self.put("INSERT INTO ai_run (id, property_id, kind, ai_model_id, model_id_used, status, created_at, run_trigger) SELECT 'r3', 'p-c2', 'RESEARCH', id, model_id, 'QUEUED', '2026-12-19T11:00:00.000Z', 'SERVICE' FROM ai_model WHERE id = ?", self.claude)
        self.assertEqual(self.claim("r3"), "HELD")  # r1 began today and counts

    def test_a_person_s_run_the_stub_and_a_scoring_run_that_waited_for_its_research_never_wait(self):
        self.primary("c1")
        self.budget("0")
        status, answer = self.call(runs.start_runs, company_id="c1", body={"kind": "RESEARCH", "ai_model_ids": [self.claude]})
        self.assertEqual((status, answer["held_run_ids"], answer["resume_at"]), (202, [], None))
        self.assertNotEqual(self.claim(self.sent[0]["run_id"]), "HELD")
        stub = self.get("SELECT id FROM ai_model WHERE provider = 'STUB' AND can_research = 1 LIMIT 1")[0]
        self.put("UPDATE ai_model SET active = 1 WHERE provider = 'STUB'")
        self.queued("t1", model=stub)
        self.assertNotEqual(self.claim("t1"), "HELD")
        # Research that began after its scoring run was made: the scoring always finishes.
        self.queued("s1", kind="SCORING", model=self.scorer, at="2026-12-19T10:00:00.000Z", input_run_id="t1")
        self.put("UPDATE ai_run SET status = 'SUCCEEDED', started_at = '2026-12-19T10:00:01.000Z' WHERE id = 't1'")
        self.assertNotEqual(self.claim("s1"), "HELD")
        # A scoring run made after its research began, by anyone but a person, is checked.
        self.queued("s2", kind="SCORING", model=self.scorer, at="2026-12-19T10:00:02.000Z", input_run_id="t1")
        self.assertEqual(self.claim("s2"), "HELD")
        self.assertEqual(len(self.emails()), 1)  # one a day

    def test_a_request_that_is_not_a_person_s_is_held_at_once_and_says_when_runs_resume(self):
        self.primary("c1")
        self.budget("0")
        status, answer = self.call(runs.start_runs, user=None, company_id="c1", body={"kind": "RESEARCH", "ai_model_ids": [self.claude]})
        self.assertEqual((status, len(answer["held_run_ids"]), self.sent), (202, 1, []))
        self.assertRegex(answer["resume_at"], r"^\d{4}-\d{2}-\d{2}T00:00:00Z$")
        self.assertEqual(self.get("SELECT status FROM ai_run WHERE id = ?", answer["held_run_ids"][0]), ["HELD"])
        self.assertEqual(len(self.emails()), 1)

    def test_today_s_figures_come_from_the_same_sum_that_decides(self):
        self.budget("2")
        self.queued("r1", status="SUCCEEDED", input_tokens=100_000, output_tokens=3_000, search_count=5)
        self.put("UPDATE ai_run SET started_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = 'r1'")
        self.queued("r2", company="c2", status="HELD")
        status, figures = self.call(budget.get_budget)
        self.assertEqual((status, figures["spent_usd"], figures["budget_usd"], figures["held_runs"], figures["reached"]), (200, 0.28, 2.0, 1, False))
        self.assertEqual(figures["date"], budget.day_start()[:10])
        self.assertEqual(figures["resume_at"], budget.resume_at())

    def test_a_proposals_run_makes_no_run_when_the_day_has_no_room(self):
        self.primary("c1")
        self.budget("0")
        row = dict(zip([c[1] for c in self.database.link.execute("PRAGMA table_info(ai_model)")], self.database.link.execute("SELECT * FROM ai_model WHERE id = ?", (self.claude,)).fetchone()))
        # While auto_run.switch is OFF, as in this harness, the job waits with no email (specs/125-run-rules/spec.md, FR-013).
        with self.assertRaisesRegex(proposals.BudgetWait, "auto_run.switch is OFF"):
            asyncio.run(proposals.proposal_run(self.worker, "c1", "p-c1", "RESEARCH", row, None, 60, None, 0.02))
        self.assertEqual((self.get("SELECT COUNT(*) FROM ai_run"), len(self.emails())), ([0], 0))
        self.put("UPDATE setting SET value = 'ON' WHERE key = 'auto_run.switch'")
        with self.assertRaises(proposals.BudgetWait):
            asyncio.run(proposals.proposal_run(self.worker, "c1", "p-c1", "RESEARCH", row, None, 60, None, 0.02))
        self.assertEqual((self.get("SELECT COUNT(*) FROM ai_run"), len(self.emails())), ([0], 1))
        # The cap holds a proposals job's research too.
        self.budget("100")
        self.put("UPDATE setting SET value = '0' WHERE key = 'auto_run.daily_cap'")
        with self.assertRaisesRegex(proposals.BudgetWait, "daily_cap"):
            asyncio.run(proposals.proposal_run(self.worker, "c1", "p-c1", "RESEARCH", row, None, 60, None, 0.02))

    def test_the_setting_is_dollars_and_the_old_one_is_gone(self):
        # The values of specs/141-raise-ai-limits/spec.md.
        self.assertEqual(self.get("SELECT value FROM setting WHERE key = 'ai.daily_budget_usd'"), ["10"])
        self.assertEqual(self.get("SELECT value FROM setting WHERE key = 'auto_run.daily_cap'"), ["50"])
        self.assertEqual(self.get("SELECT COUNT(*) FROM setting WHERE key = 'first_score.daily_budget_usd'"), [0])
        self.assertIsNone(records.setting_problem("ai.daily_budget_usd", "2.50"))
        self.assertIsNotNone(records.setting_problem("ai.daily_budget_usd", "two"))


if __name__ == "__main__":
    unittest.main()


class Pending(Harness):
    """specs/127-pending-data/spec.md: the work whose data has not arrived yet, computed when read, in one form for a
    company and in another for the company list, which agree."""

    PAID = "00000000-0000-4000-8000-000000000001"

    def items(self, company: str = "c1") -> list[tuple[str, str]]:
        status, answer = self.call(pending.list_pending, company_id=company)
        self.assertEqual(status, 200)
        self.assertEqual(answer["total"], len(answer["items"]))
        # The list's count is the same rule in SQL.
        listed = {row["id"]: row["pending"] for row in self.call(api.list_companies, limit=50, cursor=0)[1]["items"]}
        self.assertEqual(listed.get(company, 0), answer["total"])
        return [(one["kind"], one["reason"]) for one in answer["items"]]

    def add_run(self, run: str, kind: str, status: str, *, apply: int = 1, trigger: str = "FIRST_SCORE", after: str | None = None) -> None:
        self.put(
            "INSERT INTO ai_run (id, property_id, kind, ai_model_id, status, auto_apply, run_trigger, input_run_id) VALUES (?, 'p-c1', ?, ?, ?, ?, ?, ?)",
            run, kind, self.PAID, status, apply, trigger, after,
        )

    def test_a_new_company_waits_for_its_first_score_logo_and_uptime(self):
        self.assertEqual(self.items(), [("FIRST_SCORE", "SWITCH_OFF"), ("LOGO", "NEXT_SCHEDULER_RUN"), ("UPTIME", "NEXT_CHECK")])
        answer = self.call(pending.list_pending, company_id="c1")[1]["items"]
        self.assertEqual(answer[0]["fills"], ["FACTS", "PROPERTIES", "ANSWERS", "SCORES"])
        self.assertEqual((answer[2]["checks"], answer[2]["window_days"], answer[0]["at"]), (0, 14, None))
        self.assertTrue(answer[1]["at"].endswith(":00:00Z"))  # the next hourly run of the scheduler
        self.put("UPDATE setting SET value = 'ON' WHERE key = 'auto_run.switch'")
        self.assertEqual(self.items()[0], ("FIRST_SCORE", "NEXT_SCHEDULER_RUN"))
        self.put("UPDATE ai_model SET active = 0")
        self.assertEqual(self.items()[0], ("FIRST_SCORE", "NO_MODEL"))

    def test_each_kind_ends_when_its_data_has_arrived(self):
        self.put("UPDATE property SET logo_website = website WHERE id = 'p-c1'")
        self.put("INSERT INTO uptime_check (id, property_id, up, checked_at) SELECT 'u' || value, 'p-c1', 1, '2026-12-01T00:00:00Z' FROM json_each(?)", json.dumps(list(range(14))))
        self.put("UPDATE property SET fit_score = 50, need_score = 50 WHERE id = 'p-c1'")
        self.assertEqual(self.items(), [])
        self.put("UPDATE setting SET value = '20' WHERE key = 'uptime.window_days'")
        self.assertEqual(self.items(), [("UPTIME", "NEXT_CHECK")])  # the setting decides the window

    def test_runs_say_why_they_wait(self):
        self.put("UPDATE property SET logo_website = website, stage = 'CUSTOMER' WHERE id = 'p-c1'")  # no logo, no uptime
        self.add_run("research", "RESEARCH", "RUNNING")
        self.add_run("scoring", "SCORING", "QUEUED", after="research")
        self.add_run("held", "RESEARCH", "HELD", trigger="SERVICE")  # a service token's
        self.add_run("comparison", "RESEARCH", "QUEUED", apply=0, trigger="MANUAL")  # changes nothing, so nothing is pending
        found = self.items()
        self.assertEqual(sorted(found), [("RESEARCH_RUN", "DAILY_BUDGET"), ("RESEARCH_RUN", "RUNNING"), ("SCORING_RUN", "AFTER_RESEARCH")])
        # A held automatic research run on a day whose cap is reached waits for the cap.
        self.put("UPDATE setting SET value = '1' WHERE key = 'auto_run.daily_cap'")
        self.put("UPDATE ai_run SET started_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = 'research'")
        self.assertIn(("RESEARCH_RUN", "DAILY_CAP"), self.items())
        self.put("UPDATE ai_run SET status = 'SUCCEEDED' WHERE id IN ('research', 'scoring', 'held')")
        # A research run that is applied still has its found sites to check.
        self.assertEqual(self.items(), [("FOUND_SITES", "QUEUED"), ("FOUND_SITES", "QUEUED")])
        self.put("UPDATE ai_run SET sites_checked_at = '2026-12-21T00:00:00Z' WHERE kind = 'RESEARCH'")
        self.assertEqual(self.items(), [])

    def test_a_waiting_proposals_job_is_pending_and_an_archived_company_waits_only_for_its_runs(self):
        self.put("UPDATE property SET logo_website = website, stage = 'CUSTOMER', fit_score = 1 WHERE id = 'p-c1'")
        self.put(
            "INSERT INTO agreement (id, property_id, type, status, renewal_policy, end_basis, end_date, proposals_due_at)"
            " VALUES ('a1', 'p-c1', 'SOW', 'COMPLETED', 'ONE_TIME', 'SIGNED_CONTRACT', '2026-01-01', '2026-12-21T10:00:00Z')"
        )
        answer = self.call(pending.list_pending, company_id="c1")[1]["items"]
        self.assertEqual([(one["kind"], one["agreement_id"], one["fills"]) for one in answer], [("PROPOSALS", "a1", ["PROPOSALS"])])
        self.put("UPDATE company SET archived_at = '2026-12-21T00:00:00Z' WHERE id = 'c2'")
        self.assertEqual(self.call(pending.list_pending, company_id="c2")[1]["items"], [])  # no first score, logo, or uptime
        self.assertEqual(self.call(pending.list_pending, company_id="nobody")[0], 404)

    def test_the_list_filters_and_counts_by_whether_work_is_pending(self):
        self.put("UPDATE property SET logo_website = website, stage = 'CUSTOMER', fit_score = 1 WHERE id = 'p-c2'")
        def names(state: str) -> list[str]:
            return [row["name"] for row in self.call(api.list_companies, limit=50, cursor=0, pending=[state])[1]["items"]]

        self.assertEqual((names("PENDING"), names("NOT_PENDING")), (["Acme"], ["Beta"]))
        facets = self.call(api.company_facets)[1]["pending"]["items"]
        self.assertEqual([(one["value"], one["label"], one["count"]) for one in facets], [("PENDING", "Pending", 1), ("NOT_PENDING", "Not pending", 1)])

    def test_every_code_it_answers_is_in_the_reference_table(self):
        domains = {"PENDING_KIND": set(pending.FILLS), "PENDING_FIELD": {code for codes in pending.FILLS.values() for code in codes}}
        for domain, codes in domains.items():
            self.assertEqual(codes - set(self.get("SELECT code FROM srt WHERE domain = ?", domain)), set(), domain)
        reasons = set(self.get("SELECT code FROM srt WHERE domain = 'PENDING_REASON'"))
        source = pathlib.Path(pending.__file__).read_text() + pathlib.Path(auto_runs.__file__).read_text()
        named = set(re.findall(r'"(QUEUED|RUNNING|AFTER_RESEARCH|DAILY_BUDGET|DAILY_CAP|SWITCH_OFF|NO_MODEL|NEXT_SCHEDULER_RUN|NEXT_CHECK)"', source))
        self.assertEqual(named - reasons, set())

    def test_the_scheduler_runs_at_the_start_of_every_hour(self):
        from datetime import UTC, datetime

        self.assertEqual(pending.next_run(datetime(2026, 12, 21, 12, 0, tzinfo=UTC)), datetime(2026, 12, 21, 12, 0, tzinfo=UTC))
        self.assertEqual(pending.next_run(datetime(2026, 12, 21, 23, 0, 1, tzinfo=UTC)), datetime(2026, 12, 22, 0, 0, tzinfo=UTC))
