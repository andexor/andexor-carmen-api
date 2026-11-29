# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""Unit tests for the queue's run handler: what it reports when a failure cannot be recorded.
Also for the record that a rescoring is waiting, for the start of a proposals job, and for the order in which an email is recorded and sent.
Run with ./unit-test.sh."""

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

    async def batch(self, statements: list[Any]) -> None:
        if not self.writes:
            raise RuntimeError("the database is away")


class Queue:
    async def send(self, message: dict[str, Any]) -> None:
        raise RuntimeError("the queue is away")


class RunHandlerTest(unittest.TestCase):
    def test_a_recorded_failure_is_settled_and_an_unrecorded_one_is_delivered_again(self):
        with self.assertLogs("carmen"):
            self.assertTrue(asyncio.run(api.process_run(SimpleNamespace(DB=Database(None)), "r1")))  # no such run
            self.assertTrue(asyncio.run(api.process_run(SimpleNamespace(DB=Database(dict(RUN))), "r1")))  # failed, and recorded
            # The failure cannot be written: False, so that the queue delivers the message again.
            self.assertFalse(asyncio.run(api.process_run(SimpleNamespace(DB=Database(dict(RUN), writes=False)), "r1")))

    def test_a_scoring_run_that_cannot_be_started_fails_alone(self):
        database = Database(None)
        with self.assertLogs("carmen", level="ERROR"):
            asyncio.run(api.start_waiting(SimpleNamespace(DB=database, RUNS=Queue()), "r1"))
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

        async def run(_: object, run_id: str) -> bool:
            calls.append(run_id)
            return handled

        message = SimpleNamespace(body=body, ack=lambda: done.append("ack"), retry=lambda: done.append("retry"))
        entry = worker.Default()
        entry.env = SimpleNamespace()
        async def rescore(_: object, force: bool) -> None:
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

    async def first(self) -> dict[str, Any]:
        if "score_token" in self.sql:
            return {"score_token": self.database.token}  # the company's mark as it is stored now
        if self.values == (api.RESCORE_AUTO,):
            return {"value": self.database.auto}  # the switch for automatic rescoring
        return {"value": self.database.mark}

    async def all(self) -> dict[str, Any]:
        # The settings of a rescoring, read together.
        database = self.database
        values = {api.RESCORE: database.mark, api.RESCORE_AUTO: database.auto, api.RESCORE_FAILURES: database.failures, "digest.recipient": "Someone <someone@test.example>"}
        return {"results": [{"key": key, "value": value} for key, value in values.items()]}

    async def run(self) -> None:
        self.database.written.append(self)


QUESTION = {"id": "q1", "prompt": "Is it so?", "section": "FIT", "service_id": None, "answer_type": "YES_NO", "weight": 1, "config_json": None, "active": 1}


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
        if sql.startswith("SELECT * FROM rubric_criterion"):
            return [QUESTION]
        if sql.startswith("SELECT criterion_id, value FROM rubric_answer"):
            return [{"criterion_id": "q1", "value": self.stored}] if self.stored else []
        if sql.startswith(api.SCORED_COMPANY) and self.company:
            return [
                {"id": f"c{number}", "fit_score": None, "need_score": None, "recommendation": None, "score_token": self.token}
                for number in range(1, self.many + 1)
            ]
        return []

    async def batch(self, statements: list[Statement]) -> list[dict[str, Any]]:
        if statements[0].sql.startswith("SELECT * FROM rubric_criterion"):
            self.reads += 1  # one read of the rubric, the answers, and the mark together
            return [{"results": self.rows(statement.sql)} for statement in statements]
        if self.refuse:
            self.refuse -= 1
            self.token = f"t{int(self.token[1:]) + 1}" if self.moves else self.token  # the other writer's new mark
            raise RuntimeError("the batch was refused")
        self.written += statements
        return [{"results": []} for _ in statements]


class RescoreTest(unittest.TestCase):
    def rescore(self, database: Scores) -> int:
        return asyncio.run(api.rescore_all(api.job_request(SimpleNamespace(DB=database), "test")))

    def test_a_rescoring_clears_the_request_it_found_and_no_other(self):
        database = Scores("2026-11-27T10:00:00Z 1a2b3c4d")
        self.rescore(database)
        (clear,) = database.written
        # Cleared by its value: a request written while the rescoring ran has another value and stays.
        self.assertIn("SET value = ''", clear.sql)
        self.assertIn("AND value = ?", clear.sql)
        self.assertEqual(clear.values, (api.RESCORE, "2026-11-27T10:00:00Z 1a2b3c4d"))

    def test_with_no_request_nothing_is_cleared(self):
        database = Scores("")
        self.rescore(database)
        self.assertEqual(database.written, [])

    def test_two_requests_never_write_the_same_value(self):
        first, second = api.rescore_mark(Scores("")), api.rescore_mark(Scores(""))
        self.assertEqual(first.values[1], api.RESCORE)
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
        asyncio.run(api.rescore_after(api.job_request(env, "test")))
        return database, sent

    def queued(self, mark: str, auto: str = "ON", refuse: int = 0, force: bool = False) -> Scores:
        database = Scores(mark, company=True, auto=auto, refuse=refuse, moves=False)
        asyncio.run(api.process_rescore(SimpleNamespace(DB=database), force))
        return database

    def test_while_the_switch_is_off_a_change_queues_nothing_and_its_request_stays(self):
        database, sent = self.after("OFF")
        self.assertEqual((database.reads, database.written, sent), (0, [], []))

    def test_while_the_switch_is_on_a_change_queues_its_rescoring_and_rescores_nothing_itself(self):
        database, sent = self.after("ON")
        self.assertEqual((database.reads, database.written, sent), (0, [], [{"rescore": True, "force": False}]))

    def test_a_queue_that_is_away_does_not_fail_the_change(self):
        database, sent = self.after("ON", away=True)
        self.assertEqual((database.written, sent), ([], []))  # the request stays, so the scheduler rescores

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
        database = self.queued("request", refuse=9)
        self.assertEqual([statement.values for statement in database.written], [(api.RESCORE_FAILURES,)])  # only the count


class RescoreFailureTest(unittest.TestCase):
    """A rescoring that fails is tried once more, then stopped and reported (specs/053-rescore-failures/spec.md)."""

    def attempt(self, failures: str, refuse: int = 5, many: int = 1) -> tuple[Scores, int | None, list[tuple[object, ...]], list[str]]:
        database = Scores("request", company=True, refuse=refuse, moves=False)
        database.failures, database.many, job = failures, many, "scheduler"
        sent: list[tuple[object, ...]] = []

        async def notification(*given: object) -> None:
            sent.append(given)

        with mock.patch.object(api, "notification", notification), self.assertLogs(api.logger, "ERROR") as logged:
            outcome = asyncio.run(api.rescore_job(SimpleNamespace(DB=database, EMAIL_PROVIDER="STUB"), job))
        return database, outcome, sent, logged.output

    def test_the_first_failure_is_logged_and_counted_and_nothing_else(self):
        database, outcome, sent, logged = self.attempt("0")
        self.assertIsNone(outcome)
        self.assertEqual(([statement.values for statement in database.written], sent), ([(api.RESCORE_FAILURES,)], []))
        line: dict[str, Any] = json.loads(logged[-1].split(":", 2)[2])
        expected = {"event": "carmen_rescore_failed", "job": "scheduler", "attempt": 1, "max_attempts": 2, "stopped": False}
        self.assertEqual({key: line[key] for key in expected}, expected)
        self.assertEqual((line["error"], line["description"]), ("RuntimeError", "the batch was refused"))
        self.assertEqual((line["companies_left"], line["companies"]), (1, [{"id": "c1", "name": "c1"}]))

    def test_the_last_failure_reaches_the_timeline_and_one_email(self):
        database, outcome, sent, logged = self.attempt("1")
        self.assertIsNone(outcome)
        entry = database.written[-1]
        self.assertTrue(entry.sql.startswith("INSERT INTO activity"))
        sentence = "The scores of the company c1 could not be recomputed and may be out of date. The rescoring failed 2 times and is not tried again. Reason: RuntimeError: the batch was refused"
        self.assertIn(sentence, entry.values)
        self.assertIn("c1", entry.values)
        switch = [statement for statement in database.written if statement.values == (api.RESCORE_AUTO,)]
        self.assertEqual([("'OFF'" in statement.sql) for statement in switch], [True])  # automatic rescoring is switched off
        self.assertIn("set rescore.auto to ON", str(sent[0][5]))
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][2], "RESCORE_FAILED")
        self.assertIn("- c1 (c1)", str(sent[0][5]))
        self.assertTrue(json.loads(logged[-1].split(":", 2)[2])["stopped"])

    def test_a_stopped_rescoring_is_not_tried_again(self):
        database = Scores("request", company=True)
        database.failures = "2"
        self.assertEqual(asyncio.run(api.rescore_job(SimpleNamespace(DB=database), "scheduler")), 0)
        self.assertEqual((database.reads, database.written), (0, []))

    def test_a_rescoring_that_succeeds_after_a_failure_clears_the_count(self):
        database = Scores("request", company=True)
        database.failures = "1"
        self.assertEqual(asyncio.run(api.rescore_job(SimpleNamespace(DB=database), "scheduler")), 1)
        self.assertEqual(database.written[-1].values, (api.RESCORE_FAILURES,))
        self.assertIn("'0'", database.written[-1].sql)

    def test_three_failed_batches_in_a_row_abort_the_job(self):
        database = Scores("request", company=True, refuse=99, moves=False)
        database.many = 200  # more than three batches
        with self.assertRaises(api.RescoreFailed) as raised, self.assertLogs(api.logger, "ERROR"):
            asyncio.run(api.rescore_all(api.job_request(SimpleNamespace(DB=database), "test")))
        # Three batches were tried, in the first round, and no more.
        failed = raised.exception
        self.assertEqual((database.reads, 99 - database.refuse, failed.aborted), (1, 3, True))
        self.assertEqual(len(failed.left) + failed.not_reached, 200)
        self.assertGreater(failed.not_reached, 100)  # most companies were never asked for

    def test_an_aborted_rescoring_stops_and_is_reported_at_once(self):
        database, outcome, sent, logged = self.attempt("0", refuse=3, many=200)
        self.assertIsNone(outcome)
        line: dict[str, Any] = json.loads(logged[-1].split(":", 2)[2])
        self.assertEqual((line["attempt"], line["stopped"], line["aborted"]), (1, True, True))
        self.assertEqual(line["companies_left"] + line["companies_not_reached"], 200)
        count = next(statement for statement in database.written if statement.values == (api.RESCORE_FAILURES,))
        self.assertIn("SET value = '2',", count.sql)  # all its attempts, so it is not tried again
        entries = [statement for statement in database.written if statement.sql.startswith("INSERT INTO activity")]
        self.assertEqual(len(entries), line["companies_left"])  # only the companies that were tried
        self.assertTrue(any("failed once and is not tried again" in str(value) for value in entries[0].values))
        self.assertTrue(any(statement.values == (api.RESCORE_AUTO,) for statement in database.written))  # switched off
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][4], "The rescoring job failed and was stopped")  # it does not say that every company failed
        self.assertIn("The job that recomputes the scores of the companies was aborted after 3 batches in a row failed. It is not tried again.", str(sent[0][5]))
        self.assertIn(f"not reached before the rescoring stopped: {line['companies_not_reached']}", str(sent[0][5]))

    def test_a_new_request_puts_the_count_back(self):
        statement = api.rescore_mark(Scores(""))
        self.assertEqual(statement.values[1:], (api.RESCORE, api.RESCORE_FAILURES))
        self.assertIn("ELSE '0'", statement.sql)


class ScoreMarkTest(unittest.TestCase):
    """Scores are written only while the company's mark is the one that was read (specs/039-score-version-mark/spec.md)."""

    def test_scores_are_written_under_the_mark_that_was_read_and_get_a_new_one(self):
        database = Scores(company=True)
        self.assertEqual(asyncio.run(api.rescore_all(api.job_request(SimpleNamespace(DB=database), "test"))), 1)
        guard, update = database.written[0], database.written[-1]
        self.assertEqual((guard.sql, guard.values), (api.SCORE_GUARD, ("t1", "c1")))
        self.assertIn("score_token = ?", update.sql)
        self.assertNotIn(update.values[-2], (None, "t1"))  # every write gives the company a new mark

    def test_a_rescoring_reads_a_company_again_when_another_writer_was_first(self):
        database = Scores("request", company=True, refuse=1)
        with self.assertLogs("carmen"):
            self.assertEqual(asyncio.run(api.rescore_all(api.job_request(SimpleNamespace(DB=database), "test"))), 1)
        self.assertEqual(database.reads, 2)
        self.assertEqual(database.written[0].values, ("t2", "c1"))  # written under the mark of the second read
        self.assertIn("SET value = ''", database.written[-1].sql)  # and only then is the request cleared

    def test_a_rescoring_that_cannot_finish_keeps_its_request(self):
        database = Scores("request", company=True, refuse=99)
        with self.assertLogs("carmen"), self.assertRaises(RuntimeError):
            asyncio.run(api.rescore_all(api.job_request(SimpleNamespace(DB=database), "test")))
        self.assertEqual(database.reads, api.SCORE_TRIES)
        self.assertEqual(database.written, [])  # the request stays, so the scheduler rescores again

    def answer(self, database: Scores, value: str = "yes") -> int:
        request = api.job_request(SimpleNamespace(DB=database), "test")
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

    def test_saving_answers_is_done_again_when_another_writer_was_first(self):
        database = Scores(company=True, refuse=1)
        self.assertEqual(self.answer(database), 200)
        self.assertEqual(database.reads, 2)
        guard = next(statement for statement in database.written if statement.sql == api.SCORE_GUARD)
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
        self.assertEqual(database.reads, api.SCORE_TRIES)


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
            return {"value": "45"}  # the setting proposal.reuse_minutes
        return {"id": "a1"} if self.free else None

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
        self.assertEqual(asyncio.run(api.queue_proposals(SimpleNamespace(DB=database, RUNS=queue), "a1")), "QUEUED")
        self.assertEqual(database.values, ("a1", 0, "-45 minutes"))  # refused inside the time the setting gives
        self.assertEqual(queue.messages, [{"proposal_agreement_id": "a1", "real": False, "fresh": False}])
        database, queue = Agreements(free=False), Sent()
        with self.assertLogs("carmen"):
            self.assertEqual(asyncio.run(api.queue_proposals(SimpleNamespace(DB=database, RUNS=queue), "a1")), "RECENT")
        self.assertEqual(queue.messages, [])  # nothing is queued, so no model is paid and no email is sent

    def test_a_fresh_job_is_started_whatever_was_started_before(self):
        database, queue = Agreements(free=True), Sent()
        self.assertEqual(asyncio.run(api.queue_proposals(SimpleNamespace(DB=database, RUNS=queue), "a1", real=True, fresh=True)), "QUEUED")
        self.assertEqual(database.values[1], 1)  # the statement then takes the agreement at any time
        self.assertEqual(queue.messages, [{"proposal_agreement_id": "a1", "real": True, "fresh": True}])

    def test_a_start_that_cannot_be_queued_is_not_left_recorded(self):
        database = Agreements(free=True)
        with self.assertLogs("carmen", level="ERROR"):
            self.assertEqual(asyncio.run(api.queue_proposals(SimpleNamespace(DB=database, RUNS=Queue()), "a1")), "FAILED")
        # The record is taken back, or the next start would be refused although no job ran.
        self.assertEqual(len(database.ran), 1)
        self.assertIn("proposals_started_at = NULL", database.ran[0])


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
        return asyncio.run(api.notification(env, Post(mail, works), "RENEWAL_ALERT", to, "Subject", "Body", "a1", "2026-11-27", task))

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
