# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""Guardrails that read the source and the deploy files, so that a class of fault cannot come back
(specs/071-audit-quality-fixes/spec.md)."""

import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import app as api  # noqa: E402
import core  # noqa: E402
from fastapi import Request  # noqa: E402
from fastapi.routing import APIRoute  # noqa: E402

SOURCES = {path.name: path.read_text() for path in sorted((ROOT / "src").glob("*.py"))}


def request(method: str, origin: str | None) -> Request:
    headers = [(b"host", b"carmen.andexor.net")] + ([(b"origin", origin.encode())] if origin is not None else [])
    return Request({"type": "http", "method": method, "scheme": "https", "path": "/api/v1/x", "query_string": b"", "headers": headers})


class Guards(unittest.TestCase):
    def test_only_carmens_own_pages_may_change_something(self):
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            for origin in ("https://evil.example", "https://other.andexor.net", "http://carmen.andexor.net", "null", ""):
                self.assertTrue(core.foreign_origin(request(method, origin), False), (method, origin))
            self.assertFalse(core.foreign_origin(request(method, "https://carmen.andexor.net"), False))
            self.assertFalse(core.foreign_origin(request(method, None), False))  # a script or a service
            self.assertFalse(core.foreign_origin(request(method, "https://allowed.example"), True))
        for method in core.SAFE_METHODS:
            self.assertFalse(core.foreign_origin(request(method, "https://evil.example"), False))

    def test_no_get_route_changes_anything(self):
        for route in api.app.routes:
            if isinstance(route, APIRoute) and "GET" in (route.methods or set()):
                self.assertIn(getattr(route.endpoint, "action", None), ("READ", "PUBLIC"), route.path)

    def test_no_text_from_a_caller_is_a_like_pattern(self):
        # D1 refuses a LIKE pattern over 50 bytes, and local SQLite does not.
        for name, text in SOURCES.items():
            self.assertNotIn("LIKE ?", text, name)

    def test_settings_that_are_whole_numbers_have_one_reader(self):
        for name, text in SOURCES.items():
            self.assertNotIn("int(settings", text, name)
            if name not in ("records.py", "pages.py"):  # the reader itself, and a Content-Length header
                self.assertNotIn(".isdigit()", text, name)

    def test_a_deploy_by_hand_tests_the_preview_first(self):
        lines = (ROOT / "deploy-prod.sh").read_text().splitlines()
        self.assertLess(lines.index("./deploy-prev.sh"), lines.index("python3 tools/migrate.py prod"))
        self.assertIn("set -euo pipefail", lines)  # so a failed preview stops the script

    def test_production_is_deployed_one_at_a_time_and_only_from_the_head_of_main(self):
        job = (ROOT / ".github" / "workflows" / "ci.yml").read_text().split("\n  production:\n")[1]
        self.assertIn("group: production-environment", job)
        self.assertIn("cancel-in-progress: false", job)
        self.assertLess(job.index("git ls-remote origin refs/heads/main"), job.index("migrate.py prod"))


if __name__ == "__main__":
    unittest.main()
