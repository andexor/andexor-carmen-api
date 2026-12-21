# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""Schemathesis sends generated requests to every operation of the API document, on a throwaway database
(specs/079-schemathesis/spec.md). No request may end in a server error, and every answer must be one the
document describes. No DELETE operation is called, and nothing leaves this process: the queue, the
bucket, and the runtime's JavaScript are stand-ins.
"""

import asyncio
import collections
import concurrent.futures
import importlib
import itertools
import logging
import os
import pathlib
import sqlite3
import sys
import types
import unittest
import unittest.mock
from typing import Any, cast

from hypothesis import HealthCheck, given, settings

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

import access  # noqa: E402
import app as api  # noqa: E402
import pages  # noqa: E402
import records  # noqa: E402
from test_handlers import Database  # noqa: E402

# Loaded by name and typed loosely: the library's own types do not pass the strict check.
schemathesis: Any = importlib.import_module("schemathesis")
checks: Any = importlib.import_module("schemathesis.checks")
openapi_checks: Any = importlib.import_module("schemathesis.specs.openapi.checks")

EXAMPLES = 25  # for each operation and kind of data; the same ones on every run

# One record of each kind, so that a request reaches past "no such record".
SEEDS = """
INSERT INTO app_user (id, email) VALUES ('u1', 'fuzz@test.example');
INSERT INTO company (id, name) VALUES ('c1', 'Acme');
INSERT INTO property (id, company_id, website, domain, kind, stage, is_primary, ownership) VALUES ('p-c1', 'c1', 'https://acme.example', 'acme.example', 'OWN_DOMAIN', 'LEAD', 1, 'CONFIRMED');
INSERT INTO contact (id, company_id, name) VALUES ('p1', 'c1', 'Ann');
INSERT INTO deal (id, property_id, name, stage, owner_id) VALUES ('d1', 'p-c1', 'Renewal', 'QUALIFYING', 'u1');
INSERT INTO agreement (id, property_id, type, owner_id) VALUES ('a1', 'p-c1', 'SOW', 'u1');
INSERT INTO task (id, company_id, title, owner_id) VALUES ('t1', 'c1', 'Call', 'u1');
INSERT INTO activity (id, company_id, kind, body) VALUES ('n1', 'c1', 'CALL', 'Seen');
INSERT INTO enrichment_fact (id, property_id, key, value, source) VALUES ('f1', 'p-c1', 'founded', '1999', 'MANUAL');
INSERT INTO document (id, company_id, r2_key, file_name, content_type, size_bytes, sha256, uploaded_by) VALUES ('o1', 'c1', 'c1/o1', 'a.pdf', 'application/pdf', 1, 'x', 'u1');
INSERT INTO import_batch (id, source, file_name, created_by) VALUES ('i1', 'CSV', 'leads.csv', 'u1');
INSERT INTO ai_run (id, property_id, kind, ai_model_id, status, run_trigger) SELECT 'r1', 'p-c1', 'SCORING', id, 'SUCCEEDED', 'MANUAL' FROM ai_model WHERE provider = 'STUB';
"""
PATH_IDS = {
    "activity_id": "n1", "agreement_id": "a1", "company_id": "c1", "contact_id": "p1", "deal_id": "d1", "document_id": "o1",
    "fact_id": "f1", "import_id": "i1", "run_id": "r1", "task_id": "t1",
}
BODY_IDS = {"owner_id": "u1", "primary_contact_id": "p1"}  # besides the ids that are also path parameters
# Some operations need values that fit one another, which generated data seldom gives; the smoke test calls
# each of them with success. This many must be reached here, or the fuzz only collects refusals.
LEAST_REACHED = 55
SEEDED_FROM = {"criterion_id": "rubric_criterion", "model_id": "ai_model", "service_id": "service"}


class Bucket:
    def __init__(self) -> None:
        self.held: dict[str, Any] = {}

    async def put(self, key: str, data: Any, options: Any = None) -> None:
        self.held[key] = data

    async def get(self, key: str) -> Any:
        return None

    async def delete(self, key: str) -> None:
        self.held.pop(key, None)


class Queue:
    async def send(self, message: Any) -> None:
        return None


class Env:
    DB: Database
    DOCS: Bucket
    LOGOS: Bucket
    RUNS: Queue
    EMAIL_PROVIDER = "STUB"
    DEV_USER_EMAIL = "fuzz@test.example"  # no request here has Cf-Ray, so this is the caller, the first and an ADMIN

    def fresh(self) -> dict[str, str]:
        """A new database with the seeds. Returns the id to use for each path parameter."""
        database = Database()
        database.link.executescript(SEEDS)
        # The test client runs the application on another thread.
        shared = sqlite3.connect(":memory:", check_same_thread=False)
        database.link.backup(shared)
        database.link.close()
        if previous := vars(self).get("DB"):
            previous.link.close()
        shared.execute("PRAGMA foreign_keys = ON")
        database.link = shared
        vars(self).update(DB=database, DOCS=Bucket(), LOGOS=Bucket(), RUNS=Queue())
        found = {name: str(shared.execute(f"SELECT id FROM {table} LIMIT 1").fetchone()[0]) for name, table in SEEDED_FROM.items()}
        return {**PATH_IDS, **found}


def runtime() -> dict[str, types.ModuleType]:
    """Stand-ins for the modules that exist only inside a Worker."""

    class Bytes(bytes):
        @property
        def buffer(self) -> bytes:
            return bytes(self)

    def to_js(value: Any, **_: Any) -> Any:
        return Bytes(value) if isinstance(value, (bytes, bytearray)) else value

    pyodide, ffi = types.ModuleType("pyodide"), types.ModuleType("pyodide.ffi")
    setattr(ffi, "to_js", to_js)
    setattr(pyodide, "ffi", ffi)
    return {"pyodide": pyodide, "pyodide.ffi": ffi}


def codes(database: Database) -> dict[str, str]:
    """A valid code for each body field that holds one, from the lists of records.py and the database."""
    found: dict[str, str] = {}
    for name, mapping in vars(records).items():
        if name.endswith("_CODES") and isinstance(mapping, dict):
            for field, domain in cast("dict[str, str]", mapping).items():
                row = database.link.execute("SELECT code FROM srt WHERE domain = ? AND active = 1 ORDER BY sort_order LIMIT 1", (domain,)).fetchone()
                if row:
                    found[field] = str(row[0])
    return found


def tidy(body: Any, ids: dict[str, str], known: dict[str, str]) -> None:
    """Make a well-formed body name records, codes, and dates that exist, so that it reaches the write."""
    if not isinstance(body, dict):
        return
    fields = cast("dict[str, Any]", body)
    for key in list(fields):
        if key in ids:
            fields[key] = ids[key]
        elif key in known:
            fields[key] = known[key]
        elif key.endswith(("_date", "_at")):
            fields[key] = "2027-01-15"


def fuzz(part: int, parts: int) -> tuple[dict[str, list[str]], set[str], set[str]]:
    """Every operation but DELETE, or one part of them: each operation is in exactly one part. Returns (the
    faults of each; those never answered with success; all of this part)."""
    env = Env()
    env.fresh()

    async def application(scope: Any, receive: Any, send: Any) -> None:
        await api.app({**scope, "env": env}, receive, send)

    schema = schemathesis.openapi.from_asgi("/api/openapi.json", application)
    wanted = [
        checks.not_a_server_error,
        openapi_checks.status_code_conformance,
        openapi_checks.content_type_conformance,
        openapi_checks.response_schema_conformance,
    ]
    faults: dict[str, list[str]] = collections.defaultdict(list)
    succeeded: set[str] = set()
    operations: set[str] = set()
    for result in itertools.islice(schema.exclude(method="DELETE").get_all_operations(), part, None, parts):
        operation = result.ok()
        label = f"{operation.method.upper()} {operation.path}"
        operations.add(label)
        for mode in (schemathesis.GenerationMode.POSITIVE, schemathesis.GenerationMode.NEGATIVE):
            if mode == schemathesis.GenerationMode.NEGATIVE and not (operation.body or operation.query or operation.path_parameters):
                continue  # nothing to get wrong
            ids = env.fresh()
            known = codes(env.DB)

            def one(case: Any) -> None:
                # Well-formed data goes to the seeded record; wrong data keeps whatever was generated.
                if mode == schemathesis.GenerationMode.POSITIVE:
                    if case.path_parameters:
                        case.path_parameters.update({name: ids[name] for name in case.path_parameters if name in ids})
                    tidy(case.body, {**ids, **BODY_IDS}, known)
                response = case.call()
                if response.status_code < 300:
                    succeeded.add(label)
                try:
                    case.validate_response(response, checks=wanted)
                except BaseException as e:
                    body = repr(case.body)[:200]
                    kinds = ", ".join(type(inner).__name__ for inner in getattr(e, "exceptions", [e]))
                    raise AssertionError(f"{response.status_code} {kinds}: body {body}, query {case.query!r}, path {case.path_parameters!r}") from None

            options = settings(max_examples=EXAMPLES, derandomize=True, database=None, deadline=None, suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much, HealthCheck.data_too_large])
            try:
                options(given(case=operation.as_strategy(generation_mode=mode))(one))()
            except Exception as e:
                faults[label].append(f"{type(e).__name__}: {e}"[:600])
    return dict(faults), operations - succeeded, operations


def fuzz_apart(part: int, parts: int) -> tuple[dict[str, list[str]], set[str], set[str]]:
    """One part in a process of its own, with the stand-ins of the runtime. No website is asked anything."""
    site = unittest.mock.AsyncMock(return_value={"up": 1})
    with unittest.mock.patch.dict(sys.modules, runtime()), unittest.mock.patch.object(access, "js_module", unittest.mock.MagicMock()), unittest.mock.patch.object(pages, "check_site", site), unittest.mock.patch.object(pages, "find_icon", unittest.mock.AsyncMock(return_value=None)):
        logging.disable(logging.CRITICAL)  # thousands of refusals are the point; their lines are not
        try:
            return fuzz(part, parts)
        finally:
            logging.disable(logging.NOTSET)


class Fuzz(unittest.TestCase):
    def test_no_generated_request_is_a_server_error_or_gets_an_undescribed_answer(self) -> None:
        parts = os.process_cpu_count() or 1  # the operations are split over the processors (specs/130-faster-ci/spec.md)
        faults: dict[str, list[str]] = {}
        never: set[str] = set()
        operations: list[str] = []
        with concurrent.futures.ProcessPoolExecutor(parts) as pool:
            for found, unreached, asked in pool.map(fuzz_apart, range(parts), itertools.repeat(parts)):
                faults |= found
                never |= unreached
                operations += asked
        count = len(operations)
        self.assertEqual(count, len(set(operations)))  # no operation is in two parts
        self.assertGreater(count, 60)
        self.assertEqual(faults, {})
        self.assertGreaterEqual(count - len(never), LEAST_REACHED, sorted(never))


def send(env: Env, method: str, path: str, headers: dict[str, str], body: bytes = b"") -> int:
    """One request through the whole application, its middleware included. Returns the status."""
    status: list[int] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": body, "more_body": False}

    async def reply(message: Any) -> None:
        if message["type"] == "http.response.start":
            status.append(message["status"])

    sent = [(name.encode(), value.encode()) for name, value in {"host": "carmen.example", **headers}.items()]
    scope: dict[str, Any] = {"type": "http", "method": method, "scheme": "https", "path": path, "raw_path": path.encode(), "query_string": b"", "headers": sent, "env": env}
    asyncio.run(api.app(scope, receive, reply))
    return status[0]


class Boundary(unittest.TestCase):
    def test_a_write_from_another_sites_page_is_refused_by_the_application(self) -> None:
        env = Env()
        env.fresh()
        logging.disable(logging.CRITICAL)
        try:
            archive = "/api/v1/companies/c1/archive"
            self.assertEqual(send(env, "POST", archive, {"origin": "https://evil.example"}), 403)
            self.assertIsNone(env.DB.link.execute("SELECT archived_at FROM company WHERE id = 'c1'").fetchone()[0])
            self.assertEqual(send(env, "POST", archive, {}), 200)
            broken = b'{"name": "x\\ud800"}'
            self.assertEqual(send(env, "POST", "/api/v1/companies", {"content-type": "application/json"}, broken), 400)
        finally:
            logging.disable(logging.NOTSET)
            env.DB.link.close()


if __name__ == "__main__":
    unittest.main()
