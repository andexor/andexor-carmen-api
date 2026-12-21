# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins
"""Research, scoring, and applying with no approval, and what a person decided (specs/073-no-approval/spec.md).
Handlers and queue jobs run on SQLite with the real schema, with models that are fakes: nothing is paid."""

import asyncio
import json
import unittest
import unittest.mock
from typing import Any

from test_handlers import Database, api, core, csv_import, found_sites, pages, proposals, runs, scheduler

RESEARCHER = "00000000-0000-4000-8000-000000000001"  # a real model's row; its adapter is a fake here


class Fake:
    """A model that gives these facts and these answers, by question id."""

    def __init__(self, facts: dict[str, str], answers: dict[str, str]) -> None:
        self.facts, self.answers = facts, answers

    async def research(self, env: Any, model: Any, company: Any) -> Any:
        return {"dossier": "A report.", "facts": [{"key": key, "value": value} for key, value in self.facts.items()]}

    async def score(self, env: Any, model: Any, criteria: Any, material: str) -> Any:
        asked = {row["id"] for row in criteria}
        return {"answers": [{"criterion_id": key, "value": value} for key, value in self.answers.items() if key in asked]}


class Queue:
    def __init__(self) -> None:
        self.messages: list[Any] = []

    async def send(self, message: Any) -> None:
        self.messages.append(message)


class Applying(unittest.TestCase):
    def put(self, sql: str, *values: object) -> None:
        self.database.link.execute(sql, values)
        self.database.link.commit()

    def get(self, sql: str, *values: object) -> list[Any]:
        return [row[0] for row in self.database.link.execute(sql, values).fetchall()]

    def entries(self) -> list[str]:
        return self.get("SELECT body FROM activity WHERE company_id = 'c1' ORDER BY rowid")

    def setUp(self) -> None:
        self.database = Database()
        self.put("INSERT INTO app_user (id, email, display_name, role) VALUES ('u1', 'ann@test.example', 'Ann', 'ADMIN')")
        self.put("INSERT INTO company (id, name, stage) VALUES ('c1', 'Acme', 'LEAD')")
        # A run is the run of one property (specs/126-properties/spec.md).
        self.put("INSERT INTO property (id, company_id, website, domain, kind, is_primary, ownership) VALUES ('p1', 'c1', 'https://acme.com', 'acme.com', 'OWN_DOMAIN', 1, 'CONFIRMED')")
        core.logger.disabled = True
        self.addCleanup(lambda: setattr(core.logger, "disabled", False))
        self.queue = Queue()
        self.env = type("Env", (), {"DB": self.database, "RUNS": self.queue, "EMAIL_PROVIDER": "STUB", "PIPELINE_MARK": "ALLOW"})()
        # Questions that no fact answers, so that the fake scorer's answers are the answers.
        self.one, self.two, self.three = self.get(
            "SELECT id FROM rubric_criterion WHERE answer_type = 'YES_NO' AND active = 1 AND enrichment_key IS NULL ORDER BY id LIMIT 3"
        )
        self.https = self.get("SELECT id FROM rubric_criterion WHERE enrichment_key = 'https' AND active = 1")[0]

    def call(self, handler: Any, user: str = "u1", **given: Any) -> tuple[int, Any]:
        identity = {"id": user, "role": "ADMIN", "machine": False}
        scope = {"type": "http", "env": self.env, "state": {"identity": identity, "request_id": "test"}}
        answer = asyncio.run(handler(request=api.Request(scope), **given))
        return answer.status_code, json.loads(answer.body) if answer.body else None

    def row(self, sql: str, *values: object) -> list[tuple[Any, ...]]:
        return [tuple(row) for row in self.database.link.execute(sql, values).fetchall()]

    def start(self, **body: Any) -> list[str]:
        status, answer = self.call(runs.start_runs, company_id="c1", body={"kind": "RESEARCH", "ai_model_ids": [RESEARCHER], **body})
        self.assertEqual(status, 202, answer)
        return answer["run_ids"]

    def work(self, fake: Fake) -> None:
        """Deliver every queued run, the ones that start while this works too."""
        provider = self.get("SELECT provider FROM ai_model WHERE id = ?", RESEARCHER)[0]
        with unittest.mock.patch.dict(api.ai.ADAPTERS, {provider: fake, "TYPESAFE": fake}), self.assertLogs("carmen"):
            core.logger.disabled = False
            while self.queue.messages:
                message = self.queue.messages.pop(0)
                if "found_sites" in message:  # the check of the sites a research run found (specs/126-properties/spec.md)
                    asyncio.run(found_sites.process_found_sites(self.env, message["found_sites"], "m1"))
                    continue
                self.assertTrue(asyncio.run(runs.process_run(self.env, message["run_id"])))
            core.logger.info("done")

    def answers(self) -> dict[str, tuple[str, str]]:
        return {row[0]: (row[1], row[2]) for row in self.row("SELECT criterion_id, value, source FROM rubric_answer WHERE company_id = 'c1'")}

    def current(self) -> dict[str, tuple[str, str]]:
        found = self.call(api.list_facts, company_id="c1", latest=True, limit=50, cursor=0)[1]["items"]
        return {row["key"]: (row["value"], row["source"]) for row in found}

    def put_answers(self, *entries: dict[str, Any]) -> int:
        return self.call(api.set_answers, company_id="c1", body={"answers": list(entries)})[0]

    def enter(self, key: str, value: str) -> str:
        status, answer = self.call(api.create_facts, company_id="c1", body={"key": key, "value": value})
        self.assertEqual(status, 201)
        return answer["items"][0]["id"]

    # ---- From one request to an applied result ----

    def test_one_request_gives_the_company_facts_answers_and_scores(self):
        research, scoring = self.start()
        self.assertEqual(self.row("SELECT kind, auto_apply, input_run_id FROM ai_run ORDER BY kind"), [("RESEARCH", 1, None), ("SCORING", 1, research)])
        self.work(Fake({"has_website": "YES", "cms": "WordPress"}, {self.one: "YES"}))
        self.assertEqual(self.current(), {"has_website": ("YES", "AI"), "cms": ("WordPress", "AI")})
        # A research fact is as old as its run.
        self.assertEqual(self.get("SELECT DISTINCT observed_at FROM enrichment_fact"), self.get("SELECT created_at FROM ai_run WHERE id = ?", research))
        self.assertEqual(self.answers()[self.one], ("YES", "AI"))
        self.assertEqual(self.row("SELECT applied_at IS NOT NULL, applied_manually, apply_skipped FROM ai_run WHERE id = ?", scoring), [(1, 0, None)])
        self.assertEqual(self.get("SELECT scored_at IS NOT NULL FROM company WHERE id = 'c1'"), [1])
        self.assertTrue(any("was applied by itself" in entry for entry in self.entries()))
        self.assertFalse(any("Nothing was applied" in entry for entry in self.entries()))

    def test_a_comparison_and_apply_false_change_nothing(self):
        other = self.get("SELECT id FROM ai_model WHERE can_research = 1 AND provider = 'WORKERS_AI' AND active = 1 ORDER BY sort_order LIMIT 1")[0]
        self.start(ai_model_ids=[RESEARCHER, other])
        self.start(apply=False)
        self.assertEqual(self.get("SELECT DISTINCT auto_apply FROM ai_run"), [0])
        self.assertEqual(self.get("SELECT COUNT(*) FROM ai_run WHERE kind = 'SCORING'"), [3])
        two = self.call(runs.research_and_score, company_id="c1", body={"research_model_id": RESEARCHER, "scoring_model_ids": [RESEARCHER, other]})
        self.assertEqual(two[0], 202)
        self.assertEqual(self.get("SELECT DISTINCT auto_apply FROM ai_run"), [0])
        self.assertEqual(self.call(runs.start_runs, company_id="c1", body={"kind": "RESEARCH", "ai_model_ids": [RESEARCHER], "apply": "no"})[0], 400)

    def test_the_stub_is_never_mixed_with_a_real_model(self):
        self.put("UPDATE ai_model SET active = 1 WHERE provider = 'STUB'")
        stub = self.get("SELECT id FROM ai_model WHERE provider = 'STUB' LIMIT 1")[0]
        research, scoring = self.start(ai_model_ids=[stub])
        # The stub's research is scored by the stub, never by the model that scores real research.
        self.assertEqual(self.get("SELECT ai_model_id FROM ai_run WHERE id = ?", scoring), [stub])
        for researcher, scorer in ((stub, RESEARCHER), (RESEARCHER, stub)):
            body = {"research_model_id": researcher, "scoring_model_ids": [scorer]}
            self.assertEqual(self.call(runs.research_and_score, company_id="c1", body=body)[0], 400)
        self.put("UPDATE ai_run SET status = 'SUCCEEDED' WHERE id = ?", research)
        body = {"kind": "SCORING", "ai_model_ids": [RESEARCHER], "input_run_id": research}
        self.assertEqual(self.call(runs.start_runs, company_id="c1", body=body)[0], 400)

    # ---- What a person decided ----

    def test_what_a_person_entered_changed_or_cleared_stays_and_each_difference_is_recorded(self):
        self.enter("https", "NO")
        self.assertEqual(self.put_answers({"criterion_id": self.one, "value": "NO"}, {"criterion_id": self.two, "value": "YES"}), 200)
        self.assertEqual(self.put_answers({"criterion_id": self.two, "value": None}), 200)
        research, scoring = self.start()
        self.work(Fake({"https": "YES"}, {self.one: "YES", self.two: "YES", self.three: "YES"}))
        answers = self.answers()
        self.assertEqual(answers[self.one], ("NO", "MANUAL"))
        self.assertNotIn(self.two, answers)
        self.assertEqual(answers[self.three], ("YES", "AI"))
        self.assertEqual(answers[self.https], ("NO", "AI"))  # the person's fact answers it
        self.assertEqual(self.current()["https"], ("NO", "MANUAL"))
        kept = {row[0]: (row[1], row[2]) for row in self.row("SELECT criterion_id, kept_reason, kept_value FROM ai_run_answer WHERE ai_run_id = ? AND kept_reason IS NOT NULL", scoring)}
        self.assertEqual(kept, {self.one: ("ENTERED", "NO"), self.two: ("CLEARED", "")})
        self.assertEqual(self.row("SELECT kept_reason, kept_value, decision FROM ai_run_fact WHERE ai_run_id = ?", research), [("ENTERED", "NO", "ACCEPTED")])
        said = " ".join(self.entries())
        self.assertIn("(the entered fact NO, the research YES)", said)
        self.assertIn("It differs from what a person decided for 2", said)

    def test_a_blank_for_an_unanswered_question_clears_nothing_and_clear_does(self):
        self.assertEqual(self.put_answers({"criterion_id": self.one, "value": None}, {"criterion_id": self.two, "value": ""}), 200)
        self.assertEqual(self.get("SELECT COUNT(*) FROM rubric_cleared"), [0])
        self.assertEqual(self.put_answers({"criterion_id": self.one, "clear": True}), 200)
        listed = {row["id"]: row for row in self.call(api.list_answers, company_id="c1")[1]["items"]}
        self.assertEqual(listed[self.one]["cleared_by"], "u1")
        self.assertEqual(self.put_answers({"criterion_id": self.one, "value": "YES"}), 200)
        self.assertEqual(self.get("SELECT COUNT(*) FROM rubric_cleared"), [0])
        for wrong in ({"value": "YES", "clear": True}, {"value": "YES", "automatic": True}, {"clear": True, "automatic": True}, {"clear": "yes"}):
            self.assertEqual(self.put_answers({"criterion_id": self.one, **wrong}), 400, wrong)

    def test_a_hand_back_puts_in_place_the_answer_of_the_newest_applied_run(self):
        self.start()
        self.work(Fake({"cms": "x"}, {self.one: "YES"}))
        self.assertEqual(self.put_answers({"criterion_id": self.one, "value": "NO"}), 200)
        self.assertEqual(self.put_answers({"criterion_id": self.one, "automatic": True}), 200)
        self.assertEqual(self.answers()[self.one], ("YES", "AI"))
        self.assertIn("was handed back to automation", self.entries()[-1] + " ".join(self.entries()))
        # With no applied run that answers it, the question is unknown until the next apply.
        self.assertEqual(self.put_answers({"criterion_id": self.two, "clear": True}), 200)
        self.assertEqual(self.put_answers({"criterion_id": self.two, "automatic": True}), 200)
        self.assertNotIn(self.two, self.answers())
        self.assertEqual(self.get("SELECT COUNT(*) FROM rubric_cleared"), [0])

    def test_deleting_the_current_fact_is_remembered_and_can_be_handed_back(self):
        self.put("INSERT INTO enrichment_fact (id, company_id, property_id, key, value, source, observed_at) VALUES ('old', 'c1', 'p1', 'cms', 'Old', 'AI', '2026-01-01T00:00:00Z'), ('new', 'c1', 'p1', 'cms', 'New', 'AI', '2026-02-01T00:00:00Z')")
        self.assertEqual(self.call(api.delete_fact, fact_id="old")[0], 204)  # not the current one: nothing is remembered
        self.assertEqual(self.get("SELECT COUNT(*) FROM fact_cleared"), [0])
        self.put("INSERT INTO enrichment_fact (id, company_id, property_id, key, value, source, observed_at) VALUES ('older', 'c1', 'p1', 'cms', 'Older', 'AI', '2025-01-01T00:00:00Z')")
        self.assertEqual(self.call(api.delete_fact, fact_id="new")[0], 204)
        self.assertEqual(self.get("SELECT key FROM fact_cleared"), ["cms"])
        self.assertNotIn("cms", self.current())  # the older research value does not come back
        research, _ = self.start()
        self.work(Fake({"cms": "Again", "https": "YES"}, {}))
        self.assertNotIn("cms", self.current())
        self.assertEqual(self.row("SELECT decision, kept_reason FROM ai_run_fact WHERE ai_run_id = ? AND key = 'cms'", research), [("PROPOSED", "CLEARED")])
        status, back = self.call(api.hand_back_fact, company_id="c1", body={"key": "cms"})
        self.assertEqual((status, [row["value"] for row in back["items"]]), (200, ["Older"]))
        self.enter("cms", "Mine")
        status, back = self.call(api.hand_back_fact, company_id="c1", body={"key": "cms"})
        self.assertEqual([row["value"] for row in back["items"]], ["Older"])
        self.assertIn('Removed what a person had entered: "Mine".', " ".join(self.entries()))
        self.assertEqual(self.call(api.hand_back_fact, company_id="c1", body={"key": "uptime_percent"})[0], 400)

    def test_a_persons_fact_is_current_before_any_newer_one_but_not_over_the_checker(self):
        self.put("INSERT INTO enrichment_fact (id, company_id, property_id, key, value, source, observed_at) VALUES ('a', 'c1', 'p1', 'cms', 'Mine', 'MANUAL', '2026-01-01T00:00:00Z'), ('b', 'c1', 'p1', 'cms', 'Theirs', 'API', '2026-09-01T00:00:00Z'), ('c', 'c1', 'p1', 'uptime_percent', '50', 'MANUAL', '2026-01-01T00:00:00Z'), ('d', 'c1', 'p1', 'uptime_percent', '99', 'UPTIME_CHECK', '2026-09-01T00:00:00Z')")
        self.assertEqual(self.current(), {"cms": ("Mine", "MANUAL"), "uptime_percent": ("99", "UPTIME_CHECK")})

    def test_a_service_cannot_pass_its_fact_off_as_a_persons(self):
        _, source = asyncio.run(api.fact_types(self.database, "MANUAL"))
        self.assertEqual(source, "API")

    def test_a_fact_a_person_enters_while_a_result_is_applied_wins(self):
        _, scoring = self.start()
        with unittest.mock.patch.object(runs, "apply_automatically", unittest.mock.AsyncMock(return_value="DONE")):
            self.work(Fake({"https": "YES"}, {self.one: "YES"}))
        # It arrives between the apply's read and its write, with the mark that a person's write of facts moves.
        def entered() -> None:
            self.database.link.execute("INSERT INTO enrichment_fact (id, company_id, property_id, key, value, source) VALUES ('late', 'c1', 'p1', 'https', 'NO', 'MANUAL')")
            self.database.link.execute("UPDATE company SET score_token = 'moved' WHERE id = 'c1'")

        real = self.database.batch
        calls: list[int] = []

        async def batch(statements: Any) -> Any:
            calls.append(1)
            if len(calls) == 2:  # the first is the read, the second the write
                self.database.between = entered
            return await real(statements)

        with unittest.mock.patch.object(self.database, "batch", batch):
            self.assertEqual(asyncio.run(runs.apply_automatically(self.env, scoring)), "APPLIED")
        self.assertEqual(self.answers()[self.https], ("NO", "AI"))

    # ---- Order and failures ----

    def finished(self, run: str, created: str, applied: bool = False) -> None:
        model = self.get("SELECT id FROM ai_model WHERE provider = 'TYPESAFE' LIMIT 1")[0]
        self.put(
            "INSERT INTO ai_run (id, company_id, property_id, kind, ai_model_id, status, auto_apply, created_at, finished_at) VALUES (?, 'c1', 'p1', 'SCORING', ?, 'SUCCEEDED', 1, ?, ?)",
            run, model, created, created,
        )
        self.put("INSERT INTO ai_run_answer (ai_run_id, criterion_id, value, points) VALUES (?, ?, ?, 1)", run, self.one, "YES" if run == "newer" else "NO")
        if applied:
            self.assertEqual(self.call(runs.apply_run, run_id=run)[0], 200)

    def test_an_older_result_that_arrives_late_is_not_applied(self):
        self.finished("older", "2026-11-01T10:00:00.100Z")
        self.finished("newer", "2026-11-01T10:00:00.200Z")
        self.assertEqual(asyncio.run(runs.apply_automatically(self.env, "newer")), "APPLIED")
        self.assertEqual(asyncio.run(runs.apply_automatically(self.env, "older")), "SKIPPED")
        self.assertEqual(self.answers()[self.one], ("YES", "AI"))
        self.assertEqual(self.get("SELECT apply_skipped FROM ai_run WHERE id = 'older'"), ["NEWER_APPLIED"])
        self.assertEqual(asyncio.run(runs.apply_automatically(self.env, "older")), "DONE")  # said once
        self.assertEqual(sum("was not applied" in entry for entry in self.entries()), 1)
        # A person can still go back to it.
        self.assertEqual(self.call(runs.apply_run, run_id="older")[0], 200)
        self.assertEqual(self.answers()[self.one], ("NO", "AI"))
        self.assertEqual(self.row("SELECT applied_manually, applied_by, apply_skipped FROM ai_run WHERE id = 'older'"), [(1, "u1", None)])

    def test_what_a_person_applies_after_a_run_was_asked_for_is_not_replaced_by_it(self):
        self.finished("older", "2026-11-01T10:00:00.100Z", applied=True)
        self.put("UPDATE ai_run SET applied_at = '2099-01-01T00:00:00.000Z' WHERE id = 'older'")
        self.finished("newer", "2026-11-01T10:00:00.200Z")
        self.assertEqual(asyncio.run(runs.apply_automatically(self.env, "newer")), "SKIPPED")
        self.assertEqual(self.get("SELECT apply_skipped FROM ai_run WHERE id = 'newer'"), ["PERSON_APPLIED"])
        self.assertEqual(self.answers()[self.one], ("NO", "AI"))

    def test_a_newer_result_applied_between_the_read_and_the_write_stops_the_older_one(self):
        self.finished("older", "2026-11-01T10:00:00.100Z")
        self.finished("newer", "2026-11-01T10:00:00.200Z")
        real = self.database.batch
        calls: list[int] = []

        async def batch(statements: Any) -> Any:
            calls.append(1)
            if len(calls) == 2:
                self.database.between = lambda: self.database.link.execute("UPDATE ai_run SET applied_at = '2026-11-01T10:00:01.000Z' WHERE id = 'newer'")
            return await real(statements)

        with unittest.mock.patch.object(self.database, "batch", batch):
            self.assertEqual(asyncio.run(runs.apply_automatically(self.env, "older")), "SKIPPED")
        self.assertNotIn(self.one, self.answers())

    def test_an_apply_that_fails_is_recorded_and_not_tried_again(self):
        self.finished("newer", "2026-11-01T10:00:00.200Z")
        with unittest.mock.patch.object(runs, "score_writes", side_effect=RuntimeError("away")):
            self.assertEqual(asyncio.run(runs.apply_automatically(self.env, "newer")), "FAILED")
        self.assertEqual(self.row("SELECT status, apply_skipped FROM ai_run WHERE id = 'newer'"), [("SUCCEEDED", "FAILED")])
        self.assertEqual(asyncio.run(runs.apply_pending(self.env)), 0)
        self.assertNotIn(self.one, self.answers())

    def test_the_scheduler_applies_once_what_a_cut_off_delivery_left(self):
        self.finished("newer", "2026-11-01T10:00:00.200Z")
        self.assertEqual(asyncio.run(runs.apply_pending(self.env)), 1)
        self.assertEqual(asyncio.run(runs.apply_pending(self.env)), 0)
        self.assertEqual(self.answers()[self.one], ("YES", "AI"))
        # One that just finished is left to its delivery.
        self.finished("fresh", "2099-01-01T00:00:00.000Z")
        self.assertEqual(asyncio.run(runs.apply_pending(self.env)), 0)

    # ---- A chosen result in a proposals job ----

    def agreement(self) -> None:
        self.put("INSERT INTO agreement (id, company_id, type, title) VALUES ('g1', 'c1', 'SOW', 'Project')")
        self.put("UPDATE setting SET value = 'Ann <ann@test.example>' WHERE key = 'digest.recipient'")

    def compared(self) -> tuple[str, str]:
        research, scoring = self.start(apply=False)
        self.work(Fake({"cms": "Found"}, {self.one: "NO"}))
        return research, scoring

    def job(self, chosen: dict[str, Any]) -> None:
        # A delivery is the message as it was queued, with the moment of its start: delivered again, it is the
        # same message. A moment made here would make each delivery a new start (specs/076-smoke-scheduler-race/spec.md).
        self.assertIn("at", chosen)
        asyncio.run(proposals.process_proposals(self.env, "g1", False, chosen))

    def subjects(self) -> list[str]:
        return self.get("SELECT subject FROM notification WHERE kind = 'CHOSEN_PROPOSALS' ORDER BY rowid")

    def test_an_ab_test_sends_its_email_and_changes_nothing(self):
        self.agreement()
        _, scoring = self.compared()
        before = (self.answers(), self.current(), self.get("SELECT scored_at FROM company WHERE id = 'c1'"))
        status, _ = self.call(proposals.start_proposals, agreement_id="g1", fresh=False, run_id=scoring, test=True)
        self.assertEqual(status, 202)
        message = self.queue.messages.pop()
        delivered = {"run_id": message["chosen_run_id"], "test": message["test"], "by": message["by"], "at": message["at"]}
        self.job(delivered)
        self.assertEqual((self.answers(), self.current(), self.get("SELECT scored_at FROM company WHERE id = 'c1'")), before)
        self.assertEqual(self.get("SELECT applied_at FROM ai_run WHERE id = ?", scoring), [None])
        [subject] = self.subjects()
        self.assertTrue(subject.startswith("TEST: Proposals for"), subject)
        self.assertIn("This is a test, not a proposal to send.", self.get("SELECT body FROM notification")[0])
        self.job(delivered)  # delivered again
        self.assertEqual(len(self.subjects()), 1)

    def test_a_chosen_result_is_applied_as_the_persons_own_and_pays_no_model(self):
        self.agreement()
        research, scoring = self.compared()
        made = self.get("SELECT COUNT(*) FROM ai_run")
        self.assertEqual(self.call(proposals.start_proposals, agreement_id="g1", fresh=False, run_id=scoring, test=False)[0], 202)
        self.job({"run_id": scoring, "test": False, "by": "u1", "at": runs.now_ms()})
        self.assertEqual(self.get("SELECT COUNT(*) FROM ai_run"), made)
        self.assertEqual(self.answers()[self.one], ("NO", "AI"))
        self.assertEqual(self.current()["cms"], ("Found", "AI"))
        self.assertEqual(self.row("SELECT applied_manually, applied_by FROM ai_run WHERE id = ?", scoring), [(1, "u1")])
        self.assertIn("(from ", self.subjects()[0])
        self.assertEqual(self.get("SELECT decision FROM ai_run_fact WHERE ai_run_id = ?", research), ["ACCEPTED"])

    def test_a_chosen_start_holds_only_the_same_choice_and_never_the_job_of_an_agreement(self):
        self.agreement()
        _, scoring = self.compared()

        def start(run_id: str | None = scoring, test: bool = True, fresh: bool = False) -> int:
            return self.call(proposals.start_proposals, agreement_id="g1", fresh=fresh, run_id=run_id, test=test)[0]

        self.assertEqual(start(), 202)
        with self.assertLogs("carmen"):
            core.logger.disabled = False
            self.assertEqual(start(), 409)  # a double click
        self.assertEqual(start(test=False), 202)  # the same run for real
        self.assertEqual(start(test=False, fresh=True), 202)
        self.assertEqual(start(run_id=None, test=False), 202)  # the plain job is not held by any of them
        self.assertEqual(start(run_id=None, test=True), 400)
        self.assertEqual(start(run_id="no-such-run"), 400)
        research = self.get("SELECT id FROM ai_run WHERE kind = 'RESEARCH'")[0]
        self.assertEqual(start(run_id=research), 409)

    def test_a_chosen_message_delivered_again_never_undoes_a_later_choice(self):
        self.agreement()
        _, first = self.compared()
        self.finished("later", "2026-11-01T10:00:00.200Z")  # answers NO, so the other one answers YES
        self.put("UPDATE ai_run_answer SET value = 'YES' WHERE ai_run_id = 'later'")
        chosen = {"run_id": first, "test": False, "by": "u1", "at": runs.now_ms()}
        self.job(chosen)
        self.job({"run_id": "later", "test": False, "by": "u1", "at": runs.now_ms()})
        self.assertEqual(self.answers()[self.one], ("YES", "AI"))
        emails = len(self.subjects())
        self.job(chosen)
        self.assertEqual((self.answers()[self.one], len(self.subjects())), (("YES", "AI"), emails))

    def test_a_choice_is_still_held_after_another_choice_was_started(self):
        self.agreement()
        _, scoring = self.compared()

        def start(test: bool) -> int:
            return self.call(proposals.start_proposals, agreement_id="g1", fresh=False, run_id=scoring, test=test)[0]

        self.assertEqual((start(True), start(False)), (202, 202))
        with self.assertLogs("carmen"):
            core.logger.disabled = False
            self.assertEqual((start(True), start(False)), (409, 409))
        self.assertEqual(self.call(proposals.start_proposals, agreement_id="g1", fresh=False, run_id="", test=False)[0], 400)

    def test_a_job_does_not_replace_what_a_person_applied_while_its_research_ran(self):
        self.finished("old", "2026-10-01T10:00:00.000Z", applied=True)
        self.put("UPDATE ai_run SET applied_at = '2026-11-01T10:05:00.000Z' WHERE id = 'old'")  # while the research ran
        model = self.get("SELECT ai_model_id FROM ai_run WHERE id = 'old'")[0]
        self.put("INSERT INTO ai_run (id, company_id, property_id, kind, ai_model_id, status, run_trigger, created_at) VALUES ('jr', 'c1', 'p1', 'RESEARCH', ?, 'SUCCEEDED', 'AGREEMENT_COMPLETED', '2026-11-01T10:00:00.000Z')", model)
        self.finished("newer", "2026-11-01T10:10:00.000Z")
        self.put("UPDATE ai_run SET run_trigger = 'AGREEMENT_COMPLETED', input_run_id = 'jr' WHERE id = 'newer'")
        self.assertEqual(asyncio.run(runs.skip_reason(self.database, "newer")), (False, "PERSON_APPLIED"))
        # A run that a person asks for after their apply is not held by it.
        self.put("UPDATE ai_run SET run_trigger = 'MANUAL' WHERE id = 'newer'")
        self.assertEqual(asyncio.run(runs.skip_reason(self.database, "newer")), (False, None))

    def test_a_hand_back_respects_a_persons_fact_and_a_deleted_key(self):
        self.start()
        self.work(Fake({"https": "YES"}, {}))
        self.assertEqual(self.answers()[self.https], ("YES", "AI"))
        mine = self.enter("https", "NO")
        self.assertEqual(self.put_answers({"criterion_id": self.https, "value": "YES"}), 200)
        self.assertEqual(self.put_answers({"criterion_id": self.https, "clear": True}), 200)
        self.assertEqual(self.put_answers({"criterion_id": self.https, "automatic": True}), 200)
        self.assertEqual(self.answers()[self.https], ("NO", "AI"))
        self.assertEqual(self.call(api.delete_fact, fact_id=mine)[0], 204)
        self.assertEqual(self.put_answers({"criterion_id": self.https, "clear": True}), 200)
        self.assertEqual(self.put_answers({"criterion_id": self.https, "automatic": True}), 200)
        self.assertNotIn(self.https, self.answers())

    def test_renaming_the_current_fact_keeps_automation_out_of_the_old_key(self):
        self.put("INSERT INTO enrichment_fact (id, company_id, property_id, key, value, source, observed_at) VALUES ('old', 'c1', 'p1', 'cms', 'Old', 'AI', '2025-01-01T00:00:00Z'), ('new', 'c1', 'p1', 'cms', 'New', 'AI', '2026-01-01T00:00:00Z')")
        status, row = self.call(api.update_fact, fact_id="new", body={"key": "platform"})
        self.assertEqual((status, row["key"]), (200, "platform"))
        self.assertEqual(self.current(), {"platform": ("New", "MANUAL")})
        self.assertEqual(self.get("SELECT key FROM fact_cleared"), ["cms"])

    def test_the_stub_never_scores_real_research_and_never_replaces_answers_by_itself(self):
        self.put("UPDATE ai_model SET active = 1 WHERE provider = 'STUB'")
        stub = self.get("SELECT id FROM ai_model WHERE provider = 'STUB' LIMIT 1")[0]
        research, _ = self.start()
        self.put("UPDATE ai_run SET status = 'SUCCEEDED' WHERE id = ?", research)
        body = {"kind": "SCORING", "ai_model_ids": [stub], "input_run_id": research}
        self.assertEqual(self.call(runs.start_runs, company_id="c1", body=body)[0], 400)
        status, answer = self.call(runs.start_runs, company_id="c1", body={"kind": "SCORING", "ai_model_ids": [stub]})
        self.assertEqual((status, self.get("SELECT auto_apply FROM ai_run WHERE id = ?", answer["run_ids"][0])), (202, [0]))

    def test_a_skip_on_the_last_try_is_no_failure(self):
        self.finished("older", "2026-11-01T10:00:00.100Z")
        self.finished("newer", "2026-11-01T10:00:00.200Z")
        real = self.database.batch
        calls: list[int] = []

        async def batch(statements: Any) -> Any:
            calls.append(1)
            if len(calls) == 2:
                self.database.between = lambda: self.database.link.execute("UPDATE ai_run SET applied_at = '2026-11-01T10:00:01.000Z' WHERE id = 'newer'")
            return await real(statements)

        with unittest.mock.patch.object(runs, "SCORE_TRIES", 1), unittest.mock.patch.object(self.database, "batch", batch):
            self.assertEqual(asyncio.run(runs.apply_automatically(self.env, "older")), "SKIPPED")
        self.assertEqual(self.get("SELECT apply_skipped FROM ai_run WHERE id = 'older'"), ["NEWER_APPLIED"])

    def test_a_job_that_reuses_its_runs_says_when_another_result_was_applied_since(self):
        self.put("UPDATE ai_model SET active = 1 WHERE provider = 'STUB'")
        settings = {"proposal.reuse_minutes": "60"}
        _, first, kept = asyncio.run(proposals.fresh_scores(self.env, "g1", "c1", "p1", settings, stub=True))
        self.assertFalse(kept)
        _, _, kept = asyncio.run(proposals.fresh_scores(self.env, "g1", "c1", "p1", settings, stub=True))
        self.assertFalse(kept)  # nothing else was applied
        self.finished("newer", runs.now_ms())
        self.assertEqual(self.call(runs.apply_run, run_id="newer")[0], 200)
        _, again, kept = asyncio.run(proposals.fresh_scores(self.env, "g1", "c1", "p1", settings, stub=True))
        self.assertEqual(({run["id"] for run in again}, kept), ({run["id"] for run in first}, True))

    # ---- Comparing models, and imports ----

    def test_agreement_is_counted_only_against_what_a_person_set(self):
        self.finished("newer", "2026-11-01T10:00:00.200Z", applied=True)
        self.assertEqual([row["agreement_rate"] for row in self.call(api.model_stats)[1]["items"]], [None])
        self.assertEqual(self.put_answers({"criterion_id": self.one, "value": "NO"}), 200)
        self.assertEqual([row["agreement_rate"] for row in self.call(api.model_stats)[1]["items"]], [0])

    def test_an_imports_undo_leaves_a_company_where_a_person_cleared_something(self):
        self.assertIn("rubric_cleared", csv_import.UNTOUCHED)
        self.assertIn("fact_cleared", csv_import.UNTOUCHED)

    def test_the_pipelines_scheduler_run_applies_what_is_left_and_pays_nothing(self):
        self.finished("newer", "2026-11-01T10:00:00.200Z")
        # The property's site is checked for uptime and its logo (specs/126-properties/spec.md, Part 2d); no test calls a site.
        down = unittest.mock.AsyncMock(return_value={"up": 0, "status": None, "duration_ms": 1, "detail": "not called in a test"})
        with unittest.mock.patch.object(pages, "check_site", down), unittest.mock.patch.object(pages, "find_icon", unittest.mock.AsyncMock(return_value=None)):
            summary = asyncio.run(scheduler.run_scheduler(self.env, pipeline=True))
        # The step of the imports needs the file store, which this fake environment does not have.
        self.assertEqual((summary["applied"], summary["digest"], [step for step in summary["failed"] if step != "stop_stuck_imports"]), (1, "SKIPPED", []))


if __name__ == "__main__":
    unittest.main()
