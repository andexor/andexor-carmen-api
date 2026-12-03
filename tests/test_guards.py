# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""Guardrails that read the source and the deploy files, so that a class of fault cannot come back
(specs/071-audit-quality-fixes/spec.md)."""

import pathlib
import re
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

    def test_no_script_holds_a_secret(self):
        # A secret is loaded from .env, which Git ignores. Every script on disk is read, so one that was
        # never committed is caught too. A value given as ${NAME} or $(command) is not a secret.
        secret = re.compile(r"""(?:TOKEN|SECRET|PASSWORD|API_KEY)\w*=["']?[A-Za-z0-9]|cf(?:at|ut|k|ast)_\w{20}|sk-ant-""")
        for typed in ("CLOUDFLARE_API_TOKEN=abc123", 'ACCESS_CLIENT_SECRET="abc123"', "ACCESS_CLIENT_SECRET='abc123'"):
            self.assertRegex(typed, secret)
        for loaded in ('API_TOKEN="${OTHER}"', "API_TOKEN=$(cat file)", 'API_TOKEN=""', "API_TOKEN="):
            self.assertNotRegex(loaded, secret)
        scripts = [*ROOT.glob("*.sh"), *ROOT.glob("tools/*.sh")]
        self.assertTrue(scripts)
        found = [f"{path.name}:{number}" for path in scripts for number, line in enumerate(path.read_text().splitlines(), 1) if secret.search(line)]
        self.assertEqual(found, [])  # names and line numbers only: the test never prints a secret
        names = re.findall(r"^\s*(?:export\s+)?(CLOUDFLARE_\w+)=", (ROOT / ".env.example").read_text(), re.MULTILINE)
        self.assertEqual(names, [])  # wrangler would read them from .env

    def test_a_deploy_by_hand_tests_the_preview_first(self):
        lines = (ROOT / "deploy-prod.sh").read_text().splitlines()
        self.assertLess(lines.index("./deploy-prev.sh"), lines.index("python3 tools/migrate.py prod"))
        self.assertIn("set -Eeuo pipefail", lines)  # so a failed preview stops the script
        text = "\n".join(lines)
        self.assertLess(text.index("git ls-remote origin refs/heads/main"), text.index("./deploy-prev.sh\n"))  # only what main holds

    def test_every_script_stops_at_a_failed_command_and_says_where(self):
        scripts = [*ROOT.glob("*.sh"), *ROOT.glob("tools/*.sh")]
        trap = """trap 'echo "FAILED: $0 stopped at line ${LINENO}" >&2' ERR"""
        self.assertEqual([path.name for path in scripts if f"set -Eeuo pipefail\n{trap}\n" not in path.read_text()], [])
        # curl -s alone fails with no word.
        self.assertEqual([path.name for path in scripts if re.search(r"\bcurl -s ", path.read_text())], [])

    def test_a_waiting_run_of_the_preview_job_is_not_cancelled_by_a_newer_one(self):
        job = (ROOT / ".github" / "workflows" / "ci.yml").read_text().split("\n  production:\n")[0]
        self.assertRegex(job, r"group: preview-environment\n\s+cancel-in-progress: false\n\s+queue: max")

    def test_an_address_is_judged_by_how_it_starts(self):
        found = [path.name for path in (ROOT / "src").glob("*.py") if '"://" in ' in path.read_text()]
        self.assertEqual(found, [])  # records.has_scheme

    def test_production_is_deployed_one_at_a_time_and_only_from_the_head_of_main(self):
        job = (ROOT / ".github" / "workflows" / "ci.yml").read_text().split("\n  production:\n")[1]
        self.assertIn("group: production-environment", job)
        self.assertIn("cancel-in-progress: false", job)
        self.assertLess(job.index("git ls-remote origin refs/heads/main"), job.index("migrate.py prod"))


if __name__ == "__main__":
    unittest.main()
