# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""Unit tests for the queue's run handler: what it reports when a failure cannot be recorded.
Also for the record that a rescoring is waiting, for the start of a proposals job, and for the order in which an email is recorded and sent.
Run with ./test-unit.sh."""

import asyncio
import json
import types
import importlib
import pathlib
import sys
import unittest
from types import SimpleNamespace
from typing import Any
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import app as api  # noqa: E402
import core  # noqa: E402
import outbox  # noqa: E402
import proposals  # noqa: E402
import budget  # noqa: E402
import runs  # noqa: E402
import scores  # noqa: E402
import uptime  # noqa: E402

RUN = {"id": "r1", "status": "QUEUED", "provider": "NO_SUCH_PROVIDER", "kind": "RESEARCH", "label": "Model", "company_id": "c1", "requested_by": "u1"}


class Database:
    """A database with one run. It records the statements it is given, and can refuse to write."""

    def __init__(self, run: dict[str, Any] | None, writes: bool = True) -> None:
        self.run_row, self.writes = run, writes
        self.sql: list[str] = []
        self.last = ""

    def prepare(self, sql: str) -> "Database":
        self.last = sql
        return self

    def bind(self, *values: object) -> "Database":
        return self

    async def first(self) -> dict[str, Any] | None:
        return self.run_row

    async def all(self) -> dict[str, Any]:
        return {"results": [{"id": "r2"}]}

    async def run(self) -> None:
        if not self.writes:
            raise RuntimeError("the database is away")
        self.sql.append(self.last)

    async def batch(self, statements: list[Any]) -> Any:
        if not self.writes:
            raise RuntimeError("the database is away")
        return [{"results": [{"id": "x"}]} for _ in statements]


class Queue:
    async def send(self, message: dict[str, Any]) -> None:
        raise RuntimeError("the queue is away")


class RunHandlerTest(unittest.TestCase):
    def test_a_recorded_failure_is_settled_and_an_unrecorded_one_is_delivered_again(self):
        with self.assertLogs("carmen"):
            self.assertTrue(asyncio.run(runs.process_run(SimpleNamespace(DB=Database(None)), "r1")))  # no such run
            self.assertTrue(asyncio.run(runs.process_run(SimpleNamespace(DB=Database(dict(RUN))), "r1")))  # failed, and recorded
            # The failure cannot be written: False, so that the queue delivers the message again.
            self.assertFalse(asyncio.run(runs.process_run(SimpleNamespace(DB=Database(dict(RUN), writes=False)), "r1")))

    def test_a_run_that_cannot_be_read_is_ended_by_its_id_and_not_delivered_again(self):
        class Unread(Database):
            """The read of the run fails. What is sent in a batch is kept."""

            def __init__(self) -> None:
                super().__init__(None)
                self.sent: list[str] = []

            def prepare(self, sql: str) -> "Unread":
                self.sent.append(sql)
                return self

            async def first(self) -> dict[str, Any] | None:
                raise RuntimeError("the database is away")

        database = Unread()
        with self.assertLogs("carmen"):
            self.assertTrue(asyncio.run(runs.process_run(SimpleNamespace(DB=database), "r1")))  # settled: the work is not tried again
        entry, waiting, own = database.sent[1:]
        self.assertTrue(entry.startswith("INSERT INTO activity"))
        self.assertIn("input_run_id = ? AND status = 'QUEUED'", waiting)
        self.assertTrue(own.endswith("WHERE id = ? AND status = 'QUEUED'"))
        # Even when the run cannot be ended either, nothing is raised and the message is settled: the scheduler ends it.
        away = Unread()
        away.writes = False
        with self.assertLogs("carmen"):
            self.assertTrue(asyncio.run(runs.process_run(SimpleNamespace(DB=away), "r1")))

    def test_the_scheduler_stops_runs_that_nothing_works_on(self):
        class Stuck(Database):
            def bind(self, *values: object) -> "Stuck":
                if not hasattr(self, "bound"):
                    self.bound = values  # the age that is asked for: the first statement, before the runs are failed
                return self

            async def all(self) -> dict[str, Any]:
                return {"results": [{**RUN, "id": "r7"}, {**RUN, "id": "r8", "status": "RUNNING", "kind": "SCORING"}]}

            async def batch(self, statements: list[Any]) -> Any:
                self.sql.append("batch")
                return [{"results": [{"id": "x"}]} for _ in statements]

        database = Stuck(None)
        with self.assertLogs("carmen") as logged:
            self.assertEqual(asyncio.run(runs.stop_stuck_runs(SimpleNamespace(DB=database), {"ai.run.stuck_minutes": "30"})), 2)
        self.assertEqual(database.sql, ["batch", "batch"])  # one fail_run for each, and no run is started
        self.assertIn("The run did not finish and was stopped", "".join(logged.output))
        self.assertEqual(asyncio.run(runs.stop_stuck_runs(SimpleNamespace(DB=Stuck(None)), {})), 2)  # no setting: the fallback
        # The age that reaches the database: the setting, or 30 minutes for none and for one under the floor of 20.
        for setting, age in ((None, "-30 minutes"), ("45", "-45 minutes"), ("5", "-30 minutes"), ("0", "-30 minutes"), ("abc", "-30 minutes")):
            asked = Stuck(None)
            with self.assertLogs("carmen"):
                asyncio.run(runs.stop_stuck_runs(SimpleNamespace(DB=asked), {} if setting is None else {"ai.run.stuck_minutes": setting}))
            self.assertEqual(asked.bound, (age, age, age), setting)
        self.assertIn("r.status = 'QUEUED' AND r.created_at <", runs.STUCK_RUNS)  # the waiting case: tests/test_handlers.py
        self.assertIn("r.status = 'RUNNING' AND r.started_at <", runs.STUCK_RUNS)

    def test_a_run_that_another_delivery_has_is_left_alone(self):
        class Taken(Database):
            """The run is read as QUEUED, and the claim finds it taken: another delivery was first."""

            async def first(self) -> dict[str, Any] | None:
                return None if "RETURNING id" in self.last or "FROM setting" in self.last else self.run_row

        database = Taken({**RUN, "provider": "STUB"})
        with self.assertLogs("carmen") as logged:
            self.assertTrue(asyncio.run(runs.process_run(SimpleNamespace(DB=database), "r1")))
        self.assertIn("another delivery has the run", "".join(logged.output))
        # The claim, then the hold that finds the run no longer QUEUED, were the last statements: no model was called.
        self.assertEqual(database.last, budget.HOLD)

    def test_a_run_is_failed_only_while_it_is_still_open(self):
        # Run on SQLite itself: a run that succeeded, or was failed a moment ago, gets no entry and loses no waiting run.
        import sqlite3

        link = sqlite3.connect(":memory:")
        link.executescript(
            "CREATE TABLE ai_run (id TEXT, input_run_id TEXT, status TEXT, error TEXT, finished_at TEXT, input_tokens INT, output_tokens INT, search_count INT);"
            "CREATE TABLE activity (id TEXT, company_id TEXT, kind TEXT, body TEXT, created_by TEXT);"
            "INSERT INTO ai_run (id, input_run_id, status, error, finished_at) VALUES ('done', NULL, 'SUCCEEDED', NULL, NULL), ('waits1', 'done', 'QUEUED', NULL, NULL),"
            " ('open', NULL, 'RUNNING', NULL, NULL), ('waits2', 'open', 'QUEUED', NULL, NULL);"
        )

        class Real:
            def prepare(self, sql: str) -> "Real":
                self.sql = sql
                return self

            def bind(self, *values: object) -> tuple[str, tuple[object, ...]]:
                return (self.sql, values)

            async def batch(self, statements: list[tuple[str, tuple[object, ...]]]) -> Any:
                return [{"results": link.execute(sql, values).fetchall()} for sql, values in statements]

        env = SimpleNamespace(DB=Real())
        with self.assertLogs("carmen"):
            asyncio.run(runs.fail_run(env, {**RUN, "id": "done"}, "late"))
            asyncio.run(runs.fail_run(env, {**RUN, "id": "open"}, "cut off"))
            asyncio.run(runs.fail_run(env, {**RUN, "id": "open"}, "cut off"))  # a second time: nothing more
        states = dict(link.execute("SELECT id, status FROM ai_run"))
        self.assertEqual(states, {"done": "SUCCEEDED", "waits1": "QUEUED", "open": "FAILED", "waits2": "FAILED"})
        self.assertEqual(link.execute("SELECT COUNT(*) FROM activity").fetchone()[0], 1)

    def test_a_lead_that_another_call_beat_is_read_again_and_stored_once(self):
        class Leads(Database):
            """Nothing is found, and the first batch is refused as a duplicate: another call was first."""

            def __init__(self) -> None:
                super().__init__(None)
                self.batches = 0

            async def all(self) -> dict[str, Any]:
                return {"results": []}

            async def first(self) -> dict[str, Any] | None:
                return {"found": 1} if "domain = 'LEAD_SOURCE'" in self.last or "FROM srt WHERE domain = ?" in self.last else None

            async def batch(self, statements: list[Any]) -> None:
                self.batches += 1
                if self.batches == 1:
                    raise RuntimeError("D1_ERROR: UNIQUE constraint failed: contact.company_id")

        database = Leads()
        body = {"source": "CONTACT_US", "website": "https://acme.example", "contact": {"name": "Ann"}, "note": "Call me"}
        answer = asyncio.run(api.create_lead(SimpleNamespace(DB=database), body))
        self.assertEqual((database.batches, answer["created"]), (2, True))  # tried once more, and no third time
        always = Leads()
        always.batch = Database(None, writes=False).batch  # every batch fails, and not as a duplicate
        with self.assertRaises(core.StepFailed):
            asyncio.run(api.create_lead(SimpleNamespace(DB=always), body))

    def test_a_measured_question_reads_the_stored_facts_under_the_run_s_facts(self):
        stored = [{"key": "uptime_percent", "value": "100"}, {"key": "pagespeed_mobile", "value": "40"}]
        of_run = [{"key": "pagespeed_mobile", "value": "95"}, {"key": "has_blog", "value": "YES"}]
        self.assertEqual(runs.facts_for_measuring(stored, of_run), {"uptime_percent": "100", "pagespeed_mobile": "95", "has_blog": "YES"})
        # What only the checker measures is never taken from a research run, which may propose it.
        proposed = [{"key": "uptime_percent", "value": "100"}]
        self.assertEqual(runs.facts_for_measuring([{"key": "uptime_percent", "value": "80"}], proposed), {"uptime_percent": "80"})
        self.assertEqual(runs.facts_for_measuring([], proposed), {})

    def test_a_page_on_a_shared_site_is_not_measured(self):
        lead = {"stage": "LEAD", "archived_at": None, "website": "https://acme.example", "domain": "acme.example"}
        self.assertTrue(uptime.may_measure(lead))
        self.assertFalse(uptime.may_measure({**lead, "website": "https://www.facebook.com/acme", "domain": None}))
        self.assertIn("c.domain IS NOT NULL", uptime.UPTIME_DUE)

    def test_a_scoring_run_that_cannot_be_started_fails_alone(self):
        database = Database(None)
        with self.assertLogs("carmen", level="ERROR"):
            asyncio.run(runs.start_waiting(SimpleNamespace(DB=database, RUNS=Queue()), "r1"))
        # Only the waiting run is failed, by its own id. The research run is not touched.
        self.assertEqual(len(database.sql), 1)
        self.assertIn("status = 'QUEUED' AND id = ?", database.sql[0])


class QueueMessageTest(unittest.TestCase):
    """The queue handler tells its kinds of message apart, and does not raise for an unknown one."""

    def handle(self, body: dict[str, Any], handled: bool = True) -> tuple[list[str], list[str]]:
        # The module workers exists only inside a Worker, so a stand-in is given for the import.
        runtime = types.ModuleType("workers")

        def entrypoint(_: object) -> type:
            return object

        setattr(runtime, "asgi", SimpleNamespace(entrypoint=entrypoint))
        with mock.patch.dict(sys.modules, {"workers": runtime}):
            worker = importlib.import_module("worker")
        calls: list[str] = []
        done: list[str] = []

        async def run(_: object, run_id: str, redelivered: bool = False) -> bool:
            calls.append(run_id)
            return handled

        message = SimpleNamespace(body=body, ack=lambda: done.append("ack"), retry=lambda: done.append("retry"))
        entry = worker.Default()
        entry.env = SimpleNamespace()
        async def rescore(_: object, force: bool, redelivered: bool = False, delivery: str = "") -> None:
            calls.append("forced" if force else "rescore")

        with mock.patch.object(worker, "process_run", run), mock.patch.object(worker, "process_rescore", rescore):
            asyncio.run(entry.queue(SimpleNamespace(messages=[message])))
        return calls, done

    def test_a_message_with_a_run_is_handled_and_acknowledged(self):
        self.assertEqual(self.handle({"run_id": "r1"}), (["r1"], ["ack"]))

    def test_a_run_whose_failure_could_not_be_recorded_is_given_back(self):
        self.assertEqual(self.handle({"run_id": "r1"}, handled=False), (["r1"], ["retry"]))

    def test_a_message_for_a_rescoring_is_handled_and_acknowledged(self):
        self.assertEqual(self.handle({"rescore": True}), (["rescore"], ["ack"]))
        self.assertEqual(self.handle({"rescore": True, "force": True}), (["forced"], ["ack"]))

    def test_a_message_with_no_id_is_dropped_and_nothing_is_raised(self):
        for body in ({}, {"run_id": None}, {"run_id": ""}, {"something": "else"}, {"rescore": False}):
            self.assertEqual(self.handle(body), ([], ["ack"]), body)


if __name__ == "__main__":
    unittest.main()


class Statement:
    def __init__(self, database: "Scores", sql: str) -> None:
        self.database, self.sql = database, sql
        self.values: tuple[object, ...] = ()

    def bind(self, *values: object) -> "Statement":
        self.values = values
        return self

    async def first(self) -> dict[str, Any] | None:
        if self.sql == core.PROPERTY_OF:  # the company and its primary property, whose answers are set
            return {"id": "c1", "property_id": "p1"} if self.database.company else None
        if "score_token" in self.sql:
            return {"score_token": self.database.token}  # the company's mark as it is stored now
        if self.values == (scores.RESCORE_AUTO,):
            return {"value": self.database.auto}  # the switch for automatic rescoring
        return {"value": self.database.mark}

    async def all(self) -> dict[str, Any]:
        database = self.database
        if "score_token" in self.sql:
            return {"results": [{"id": company_id, "score_token": database.token} for company_id in self.values]}  # the marks as stored now
        # Otherwise: the settings of a rescoring, read together.
        values = {scores.RESCORE: database.mark, scores.RESCORE_AUTO: database.auto, scores.RESCORE_FAILURES: database.failures, "digest.recipient": "Someone <someone@test.example>"}
        return {"results": [{"key": key, "value": value} for key, value in values.items()]}

    async def run(self) -> None:
        if getattr(self.database, "clear_fails", False) and "SET value = ''" in self.sql:
            raise RuntimeError("the request could not be cleared")
        self.database.written.append(self)


QUESTION = {"id": "q1", "prompt": "Is it so?", "section": "FIT", "service_ids": "[]", "answer_type": "YES_NO", "weight": 1, "config_json": None, "active": 1}


class Scores:
    """A database with a rubric of one question, the setting rescore.requested, and perhaps one company
    (c1). It keeps what is written. refuse: how many writes fail first. moves: a write fails because
    another writer was first and gave the company a new mark; otherwise the database is away."""

    def __init__(self, mark: str = "", company: bool = False, refuse: int = 0, moves: bool = True, auto: str = "ON") -> None:
        self.mark, self.company, self.refuse, self.moves, self.auto = mark, company, refuse, moves, auto
        self.token = "t1"
        self.failures = "0"  # the setting rescore.failures
        self.many = 1  # how many companies there are, when there is one: c1, c2, ...
        self.stored = ""  # the company's answer to the one question, when it has one
        self.reads = 0
        self.written: list[Statement] = []

    def prepare(self, sql: str) -> Statement:
        return Statement(self, sql)

    def rows(self, sql: str) -> list[dict[str, Any]]:
        if sql.startswith("SELECT c.*, (SELECT json_group_array(service_id"):
            return [QUESTION]
        if sql.startswith("SELECT criterion_id, value, source FROM rubric_answer"):
            return [{"criterion_id": "q1", "value": self.stored, "source": "AI"}] if self.stored else []
        if sql == scores.COMPANY_ANSWERS:
            return [{"property_id": "p1", "criterion_id": "q1", "value": self.stored}] if self.stored else []
        if sql.startswith(scores.SCORED_PROPERTIES) and self.company:
            return [{"id": "p1", "company_id": "c1", "is_primary": 1, "created_at": "2026-01-01T00:00:00Z"}]
        if sql.startswith(scores.SCORED_COMPANY) and self.company:
            return [
                {"id": f"c{number}", "fit_score": None, "need_score": None, "recommendation": None, "score_token": self.token}
                for number in range(1, self.many + 1)
            ]
        return []

    async def batch(self, statements: list[Statement]) -> list[dict[str, Any]]:
        if "FROM job_claim" in statements[0].sql:  # the claim is free; its own tests run on the real schema
            claimed: list[dict[str, Any]] = [{"results": []}, {"results": [{"key": "rescore"}]}, {"results": []}]
            return claimed[: len(statements)]
        if statements[0].sql.startswith("SELECT c.*, (SELECT json_group_array(service_id"):
            self.reads += 1  # one read of the rubric, the answers, and the mark together
            return [{"results": self.rows(statement.sql)} for statement in statements]
        if self.refuse:
            self.refuse -= 1
            self.token = f"t{int(self.token[1:]) + 1}" if self.moves else self.token  # the other writer's new mark
            raise RuntimeError("the batch was refused")
        self.written += statements
        # The count of failures answers with its row while it is below the limit of one: the write counted.
        return [{"results": [{"key": scores.RESCORE_FAILURES}] if "RETURNING key" in statement.sql and self.failures == "0" else []} for statement in statements]


class RescoreTest(unittest.TestCase):
    def rescore(self, database: Scores) -> int:
        return asyncio.run(scores.rescore_all(core.job_request(SimpleNamespace(DB=database), "test")))

    def test_a_rescoring_clears_the_request_it_found_and_no_other(self):
        database = Scores("2026-11-27T10:00:00Z 1a2b3c4d")
        self.rescore(database)
        (clear,) = database.written
        # Cleared by its value: a request written while the rescoring ran has another value and stays.
        self.assertIn("SET value = ''", clear.sql)
        self.assertIn("AND value = ?", clear.sql)
        self.assertEqual(clear.values, (scores.RESCORE, "2026-11-27T10:00:00Z 1a2b3c4d"))

    def test_with_no_request_nothing_is_cleared(self):
        database = Scores("")
        self.rescore(database)
        self.assertEqual(database.written, [])

    def test_two_requests_never_write_the_same_value(self):
        first, second = scores.rescore_mark(Scores("")), scores.rescore_mark(Scores(""))
        self.assertEqual(first.values[1], scores.RESCORE)
        self.assertNotEqual(first.values[0], second.values[0])


class RescoreSwitchTest(unittest.TestCase):
    """A change queues its rescoring, and the queue carries it out (specs/051-rescore-on-queue/spec.md)."""

    def after(self, auto: str, away: bool = False) -> tuple[Scores, list[object]]:
        database = Scores("request", company=True, auto=auto)
        sent: list[object] = []

        async def send(body: object) -> None:
            if away:
                raise RuntimeError("the queue is away")
            sent.append(body)

        env = SimpleNamespace(DB=database, RUNS=SimpleNamespace(send=send))
        asyncio.run(scores.rescore_after(core.job_request(env, "test")))
        return database, sent

    def queued(self, mark: str, auto: str = "ON", refuse: int = 0, force: bool = False) -> Scores:
        database = Scores(mark, company=True, auto=auto, refuse=refuse, moves=False)
        asyncio.run(scores.process_rescore(SimpleNamespace(DB=database), force))
        return database

    def test_while_the_switch_is_off_a_change_queues_nothing_and_its_request_stays(self):
        database, sent = self.after("OFF")
        self.assertEqual((database.reads, database.written, sent), (0, [], []))

    def test_while_the_switch_is_on_a_change_queues_its_rescoring_and_rescores_nothing_itself(self):
        database, sent = self.after("ON")
        self.assertEqual((database.reads, database.written, sent), (0, [], [{"rescore": True, "force": False}]))

    def test_a_queue_that_is_away_does_not_fail_the_change(self):
        database, sent = self.after("ON", away=True)
        self.assertEqual((database.written, sent), ([], []))  # the request stays, so the scheduler queues the job

    def test_the_queued_rescoring_rescores_and_clears_the_request(self):
        database = self.queued("request")
        self.assertEqual(database.reads, 1)
        self.assertIn("SET value = ''", database.written[-1].sql)

    def test_a_second_message_or_a_switch_that_is_off_rescores_nothing(self):
        for database in (self.queued(""), self.queued("request", auto="OFF")):
            self.assertEqual((database.reads, database.written), (0, []))

    def test_a_rescoring_that_a_person_asked_for_runs_while_the_switch_is_off(self):
        database = self.queued("request", auto="OFF", force=True)
        self.assertEqual(database.reads, 1)
        self.assertIn("SET value = ''", database.written[-1].sql)
        self.assertEqual(self.queued("", auto="OFF", force=True).reads, 0)  # no request: nothing to do

    def test_a_queued_rescoring_that_fails_raises_nothing_and_keeps_the_request(self):
        database = self.queued("request", refuse=1)
        changed = [statement.values for statement in database.written if statement.sql.startswith("UPDATE setting")]
        self.assertEqual(changed, [(scores.RESCORE_FAILURES, 1), (scores.RESCORE_AUTO,)])  # the count and the switch, and the request stays

    def test_the_scheduler_queues_a_job_that_waits_and_may_run(self):
        waits = {scores.RESCORE: "request", scores.RESCORE_AUTO: "ON", scores.RESCORE_FAILURES: "0", scores.RESCORE_ATTEMPTS: "1"}
        self.assertTrue(scores.rescore_due(waits))
        self.assertTrue(scores.rescore_due({scores.RESCORE: "request"}))  # missing settings: ON, and not stopped
        for change in ({scores.RESCORE: ""}, {scores.RESCORE_AUTO: "OFF"}, {scores.RESCORE_FAILURES: "1"}):
            self.assertFalse(scores.rescore_due({**waits, **change}), change)

    def test_a_queue_that_is_away_is_told_to_the_caller(self):
        async def send(_: object) -> None:
            raise RuntimeError("the queue is away")

        with self.assertLogs(core.logger, "ERROR"):
            self.assertFalse(asyncio.run(scores.queue_rescore(SimpleNamespace(RUNS=SimpleNamespace(send=send)), force=True)))


class RescoreFailureTest(unittest.TestCase):
    """The rescore job aborts at its first failure and is not tried again (specs/054-rescore-no-retry/spec.md)."""

    def attempt(self, refuse: int = 1, many: int = 1, moves: bool = False) -> tuple[Scores, int | None, list[tuple[object, ...]], list[str]]:
        database = Scores("request", company=True, refuse=refuse, moves=moves)
        database.many = many
        sent: list[tuple[object, ...]] = []

        async def notification(*given: object) -> None:
            sent.append(given)

        with mock.patch.object(scores, "notification", notification), self.assertLogs(core.logger, "INFO") as logged:
            outcome = asyncio.run(scores.rescore_job(SimpleNamespace(DB=database, EMAIL_PROVIDER="STUB"), "scheduler"))
        return database, outcome, sent, [line for line in logged.output if line.startswith("ERROR")]

    def test_the_first_failure_aborts_the_job_and_is_logged_recorded_and_emailed(self):
        database, outcome, sent, logged = self.attempt()
        self.assertIsNone(outcome)
        self.assertEqual(database.reads, 1)  # one pass, and no second
        line: dict[str, Any] = json.loads(logged[-1].split(":", 2)[2])
        expected = {"event": "carmen_rescore_failed", "job": "scheduler", "attempt": 1, "max_attempts": 1, "stopped": True, "aborted": True}
        self.assertEqual({key: line[key] for key in expected}, expected)
        self.assertEqual((line["error"], line["description"]), ("RuntimeError", "the batch was refused"))
        self.assertEqual((line["companies_left"], line["companies"]), (1, [{"id": "c1", "name": "c1"}]))
        count = next(statement for statement in database.written if statement.values == (scores.RESCORE_FAILURES, 1))
        self.assertIn("SET value = '1',", count.sql)  # the limit, so the scheduler does not try it again
        switch = [statement for statement in database.written if statement.values == (scores.RESCORE_AUTO,)]
        self.assertEqual([("'OFF'" in statement.sql) for statement in switch], [True])  # automatic rescoring is switched off
        entry = database.written[-1]
        self.assertTrue(entry.sql.startswith("INSERT INTO activity"))
        sentence = "The scores of the company c1 could not be recomputed and may be out of date. The rescore job was stopped and is not tried again. Reason: RuntimeError: the batch was refused"
        self.assertIn(sentence, entry.values)
        self.assertEqual(len(sent), 1)
        self.assertEqual((sent[0][2], sent[0][4]), ("RESCORE_FAILED", "The rescore job failed and was stopped"))
        body = str(sent[0][5])
        self.assertIn("The rescore job was aborted at its first failure. It is not tried again.", body)
        self.assertIn("- c1 (c1)", body)
        self.assertIn("set rescore.auto to ON", body)

    def test_with_many_companies_the_job_stops_at_the_first_batch(self):
        database, outcome, sent, logged = self.attempt(refuse=1, many=200)
        self.assertIsNone(outcome)
        line: dict[str, Any] = json.loads(logged[-1].split(":", 2)[2])
        self.assertEqual((database.reads, database.refuse), (1, 0))  # one batch was tried, and no other
        self.assertEqual(line["companies_left"] + line["companies_not_reached"], 200)
        self.assertGreater(line["companies_not_reached"], 150)
        entries = [statement for statement in database.written if statement.sql.startswith("INSERT INTO activity")]
        self.assertEqual(len(entries), line["companies_left"])  # only the companies of the failed batch
        self.assertIn(f"not reached before the rescoring stopped: {line['companies_not_reached']}", str(sent[0][5]))

    def test_a_save_at_the_same_moment_is_no_failure(self):
        database, outcome, sent, logged = self.attempt(refuse=2, moves=True)
        self.assertEqual((outcome, sent, logged), (1, [], []))  # read again twice, then written; nothing is reported
        self.assertEqual(database.reads, 3)
        self.assertFalse(any(statement.values == (scores.RESCORE_AUTO,) for statement in database.written))

    def test_a_failure_outside_the_batches_is_named_as_such(self):
        database = Scores("request", company=True)
        sent: list[tuple[object, ...]] = []

        async def notification(*given: object) -> None:
            sent.append(given)

        async def cannot_read(_: object) -> int:
            raise RuntimeError("the rubric could not be read")

        with mock.patch.object(scores, "notification", notification), mock.patch.object(scores, "rescore_all", cannot_read), self.assertLogs(core.logger, "ERROR"):
            self.assertIsNone(asyncio.run(scores.rescore_job(SimpleNamespace(DB=database, EMAIL_PROVIDER="STUB"), "queue")))
        body = str(sent[0][5])
        self.assertIn("The rescore job failed before it could write the scores of any company. It is not tried again.", body)
        self.assertIn("not reached before the rescoring stopped: not known", body)
        self.assertNotIn("changed by others", body)
        self.assertFalse(any(statement.sql.startswith("INSERT INTO activity") for statement in database.written))  # no company is named

    def test_other_writers_first_every_time_is_reported_with_that_cause(self):
        database, outcome, sent, _ = self.attempt(refuse=99, moves=True)
        self.assertIsNone(outcome)
        self.assertEqual(database.reads, scores.SCORE_TRIES)
        self.assertIn("could not write some companies, because their scores kept being changed by others", str(sent[0][5]))

    def test_a_request_that_cannot_be_cleared_is_no_failure_of_the_job(self):
        database = Scores("request", company=True)
        setattr(database, "clear_fails", True)
        with self.assertLogs(core.logger, "ERROR") as logged:
            self.assertEqual(asyncio.run(scores.rescore_job(SimpleNamespace(DB=database), "queue")), 1)
        self.assertIn("clear_rescore_request", "".join(logged.output))
        self.assertFalse(any(statement.values == (scores.RESCORE_AUTO,) for statement in database.written))  # not stopped

    def test_the_wording_of_a_stopped_job(self):
        self.assertEqual(scores.rescore_how(True, True), "was aborted at its first failure")
        self.assertIn("changed by others", scores.rescore_how(True, False))
        self.assertEqual(scores.rescore_how(False, False), "failed before it could write the scores of any company")

    def test_a_failure_that_another_job_counted_is_reported_once(self):
        # The count is already at its limit: another job wrote it a moment ago, so this one reports nothing.
        database = Scores("request", company=True)
        database.failures = "1"
        sent: list[tuple[object, ...]] = []

        async def notification(*given: object) -> None:
            sent.append(given)

        failure = scores.RescoreFailed([{"id": "c1", "name": "c1"}], RuntimeError("the batch was refused"), True, 0)
        with mock.patch.object(scores, "notification", notification), self.assertLogs(core.logger, "ERROR"):
            asyncio.run(scores.rescore_failed(SimpleNamespace(DB=database, EMAIL_PROVIDER="STUB"), "queue", failure, {}, 1, 1))
        self.assertEqual(sent, [])
        self.assertFalse(any(statement.sql.startswith("INSERT INTO activity") for statement in database.written))

    def test_a_deleted_company_with_no_mark_counts_as_changed(self):
        class Gone:
            def prepare(self, sql: str) -> "Gone":
                return self

            def bind(self, *values: object) -> "Gone":
                return self

            async def all(self) -> dict[str, Any]:
                return {"results": []}  # the company is no longer there

        self.assertTrue(asyncio.run(scores.scores_moved(Gone(), [{"id": "c1", "score_token": None}])))

    def test_a_stopped_job_is_not_tried_again(self):
        database = Scores("request", company=True)
        database.failures = "1"
        self.assertEqual(asyncio.run(scores.rescore_job(SimpleNamespace(DB=database), "scheduler")), 0)
        self.assertEqual((database.reads, database.written), (0, []))

    def test_a_new_request_puts_the_count_back(self):
        statement = scores.rescore_mark(Scores(""))
        self.assertEqual(statement.values[1:], (scores.RESCORE, scores.RESCORE_FAILURES))
        self.assertIn("ELSE '0'", statement.sql)


class ScoreMarkTest(unittest.TestCase):
    """Scores are written only while the company's mark is the one that was read (specs/039-score-version-mark/spec.md)."""

    def test_scores_are_written_under_the_mark_that_was_read_and_get_a_new_one(self):
        database = Scores(company=True)
        self.assertEqual(asyncio.run(scores.rescore_all(core.job_request(SimpleNamespace(DB=database), "test"))), 1)
        guard, update = database.written[0], database.written[-1]
        self.assertEqual((guard.sql, guard.values), (scores.SCORE_GUARD, ("t1", "c1")))
        self.assertIn("score_token = ?", update.sql)
        self.assertNotIn(update.values[-2], (None, "t1"))  # every write gives the company a new mark

    def test_a_rescoring_reads_a_company_again_when_another_writer_was_first(self):
        database = Scores("request", company=True, refuse=1)
        with self.assertLogs("carmen"):
            self.assertEqual(asyncio.run(scores.rescore_all(core.job_request(SimpleNamespace(DB=database), "test"))), 1)
        self.assertEqual(database.reads, 2)
        self.assertEqual(database.written[0].values, ("t2", "c1"))  # written under the mark of the second read
        self.assertIn("SET value = ''", database.written[-1].sql)  # and only then is the request cleared

    def test_a_rescoring_that_cannot_finish_keeps_its_request(self):
        database = Scores("request", company=True, refuse=99)
        with self.assertLogs("carmen"), self.assertRaises(RuntimeError):
            asyncio.run(scores.rescore_all(core.job_request(SimpleNamespace(DB=database), "test")))
        self.assertEqual(database.reads, scores.SCORE_TRIES)
        self.assertEqual(database.written, [])  # the request stays set

    def answer(self, database: Scores, value: str = "yes") -> int:
        request = core.job_request(SimpleNamespace(DB=database), "test")
        body = {"answers": [{"criterion_id": "q1", "value": value}]}
        return asyncio.run(api.set_answers(request, "c1", body)).status_code

    def test_an_answer_sent_with_the_value_it_has_is_not_written(self):
        database = Scores(company=True)
        database.stored = "YES"  # given by an AI run, say: its source and its run must stay
        self.assertEqual(self.answer(database, "yes"), 200)
        self.assertEqual(sum("rubric_answer" in statement.sql for statement in database.written), 0)
        database = Scores(company=True)
        database.stored = "YES"
        with self.assertLogs("carmen"):  # a changed answer is an edit, and is recorded
            self.assertEqual(self.answer(database, "no"), 200)
        self.assertEqual(sum("INSERT INTO rubric_answer" in statement.sql for statement in database.written), 1)

    def test_a_question_answered_twice_in_one_call_is_refused(self):
        request = core.job_request(SimpleNamespace(DB=Scores(company=True)), "test")
        body = {"answers": [{"criterion_id": "q1", "value": "no"}, {"criterion_id": "q1", "value": "yes"}]}
        with self.assertLogs("carmen", level="ERROR"):
            self.assertEqual(asyncio.run(api.set_answers(request, "c1", body)).status_code, 400)

    def test_saving_answers_is_done_again_when_another_writer_was_first(self):
        database = Scores(company=True, refuse=1)
        self.assertEqual(self.answer(database), 200)
        self.assertEqual(database.reads, 2)
        guard = next(statement for statement in database.written if statement.sql == scores.SCORE_GUARD)
        self.assertEqual(guard.values, ("t2", "c1"))
        self.assertEqual(sum("INSERT INTO rubric_answer" in statement.sql for statement in database.written), 1)  # stored once

    def test_saving_answers_fails_when_the_database_refuses_and_nothing_moved(self):
        database = Scores(company=True, refuse=1, moves=False)
        with self.assertLogs("carmen", level="ERROR"):
            self.assertEqual(self.answer(database), 500)
        self.assertEqual(database.reads, 1)  # not tried again: no other writer was the cause

    def test_saving_answers_gives_up_after_a_few_tries(self):
        database = Scores(company=True, refuse=99)
        with self.assertLogs("carmen", level="ERROR"):
            self.assertEqual(self.answer(database), 500)
        self.assertEqual(database.reads, scores.SCORE_TRIES)


class Agreements:
    """A database with one agreement, whose proposals job may be started (free) or was started just now."""

    def __init__(self, free: bool) -> None:
        self.free = free
        self.last = ""
        self.values: tuple[object, ...] = ()
        self.ran: list[str] = []

    def prepare(self, sql: str) -> "Agreements":
        self.last = sql
        return self

    def bind(self, *values: object) -> "Agreements":
        self.values = values
        return self

    async def first(self) -> dict[str, Any] | None:
        if self.last.startswith("SELECT"):
            return {"value": "45", "proposals_started_at": None, "choice": None}  # the setting, and the record before
        return {"proposals_started_at": "2026-12-01T10:00:00Z"} if self.free else None

    async def run(self) -> None:
        self.ran.append(self.last)


class Sent:
    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []

    async def send(self, message: dict[str, Any]) -> None:
        self.messages.append(message)


class ProposalsStartTest(unittest.TestCase):
    def test_a_start_is_recorded_and_a_second_one_soon_after_is_refused(self):
        database, queue = Agreements(free=True), Sent()
        self.assertEqual(asyncio.run(proposals.queue_proposals(SimpleNamespace(DB=database, RUNS=queue), "a1")), "QUEUED")
        self.assertEqual(database.values, ("a1", 0, "-45 minutes"))  # refused inside the time the setting gives
        self.assertEqual([(m["proposal_agreement_id"], m["fresh"], bool(m["at"])) for m in queue.messages], [("a1", False, True)])
        database, queue = Agreements(free=False), Sent()
        with self.assertLogs("carmen"):
            self.assertEqual(asyncio.run(proposals.queue_proposals(SimpleNamespace(DB=database, RUNS=queue), "a1")), "RECENT")
        self.assertEqual(queue.messages, [])  # nothing is queued, so no model is paid and no email is sent

    def test_a_fresh_job_is_started_whatever_was_started_before(self):
        database, queue = Agreements(free=True), Sent()
        self.assertEqual(asyncio.run(proposals.queue_proposals(SimpleNamespace(DB=database, RUNS=queue), "a1", fresh=True)), "QUEUED")
        self.assertEqual(database.values[1], 1)  # the statement then takes the agreement at any time
        self.assertEqual([(m["proposal_agreement_id"], m["fresh"], bool(m["at"])) for m in queue.messages], [("a1", True, True)])

    def test_a_start_that_cannot_be_queued_is_not_left_recorded(self):
        database = Agreements(free=True)
        with self.assertLogs("carmen", level="ERROR"):
            self.assertEqual(asyncio.run(proposals.queue_proposals(SimpleNamespace(DB=database, RUNS=Queue()), "a1")), "FAILED")
        # The record is taken back, or the next start would be refused although no job ran.
        self.assertEqual(len(database.ran), 1)
        self.assertIn("proposals_started_at = ? WHERE id = ? AND proposals_started_at IS ?", database.ran[0])


class Result:
    def __init__(self, mail: "Mail") -> None:
        self.mail = mail
        self.values: tuple[object, ...] = ()

    def bind(self, *values: object) -> "Result":
        self.values = values
        return self

    async def first(self) -> dict[str, Any]:
        if not self.mail.results:
            raise RuntimeError("the database is away")
        self.mail.events.append("result")
        return {"id": "n1", "status": self.values[0]}


class Mail:
    """A database for one message. It notes the order of what happens. taken: another run recorded
    the message first. records, results: whether the record and the result can be written."""

    def __init__(self, taken: bool = False, records: bool = True, results: bool = True) -> None:
        self.taken, self.records, self.results = taken, records, results
        self.events: list[str] = []
        self.recorded = 0

    def prepare(self, sql: str) -> Result:
        return Result(self)

    async def batch(self, statements: list[Any]) -> list[dict[str, Any]]:
        if not self.records:
            raise RuntimeError("the database is away")
        self.events.append("record")
        self.recorded = len(statements)
        return [{"results": [] if self.taken else [{"id": "n1", "status": "QUEUED"}]}] + [{"results": []} for _ in statements[1:]]


class Post:
    """An email provider that notes when it sends, and can fail."""

    status = "SENT"

    def __init__(self, mail: Mail, works: bool = True) -> None:
        self.mail, self.works = mail, works

    async def send(self, env: Any, recipient: str, subject: str, body: str) -> str | None:
        self.mail.events.append("send")
        if not self.works:
            raise RuntimeError("the provider is away")
        return "ref-1"


class EmailOrderTest(unittest.TestCase):
    def message(self, mail: Mail, works: bool = True, task: dict[str, Any] | None = None) -> dict[str, Any] | None:
        env = SimpleNamespace(DB=mail)
        to = "Some One <someone@test.example>"
        return asyncio.run(outbox.notification(env, Post(mail, works), "RENEWAL_ALERT", to, "Subject", "Body", "a1", "2026-11-27", task))

    def test_a_message_is_recorded_then_sent_and_then_gets_its_result(self):
        mail = Mail()
        stored = self.message(mail, task={"id": "t1", "title": "Renewal", "owner_id": None})
        self.assertEqual(mail.events, ["record", "send", "result"])
        self.assertEqual(mail.recorded, 2)  # the task is stored with the record
        self.assertEqual(stored, {"id": "n1", "status": "SENT"})

    def test_a_message_that_cannot_be_recorded_is_not_sent(self):
        mail = Mail(records=False)
        with self.assertRaises(RuntimeError):  # the scheduler's step fails, and the next run tries again
            self.message(mail)
        self.assertEqual(mail.events, [])

    def test_a_message_that_another_run_recorded_is_not_sent(self):
        mail = Mail(taken=True)
        self.assertIsNone(self.message(mail))
        self.assertEqual(mail.events, ["record"])

    def test_a_message_that_cannot_be_sent_is_recorded_as_failed(self):
        mail = Mail()
        self.assertEqual(self.message(mail, works=False), {"id": "n1", "status": "FAILED"})
        self.assertEqual(mail.events, ["record", "send", "result"])

    def test_a_result_that_cannot_be_stored_leaves_the_message_queued_and_does_not_raise(self):
        mail = Mail(results=False)
        self.assertEqual(self.message(mail), {"id": "n1", "status": "QUEUED"})  # the digest names it later
        self.assertEqual(mail.events, ["record", "send"])
