# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""Guardrails that read the source and the deploy files, so that a class of fault cannot come back
(specs/071-audit-quality-fixes/spec.md)."""

import json
import os
import pathlib
import re
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import unittest
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import ai  # noqa: E402
import app as api  # noqa: E402
import check_locks  # noqa: E402
import core  # noqa: E402
import evidence  # noqa: E402
import scoring  # noqa: E402
import gen_models  # noqa: E402
import migrate  # noqa: E402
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

    def test_a_list_is_cut_in_one_place_which_counts_it(self):
        # A page with no total reads as "there is more, find out yourself" (specs/096-list-totals/spec.md).
        for name, text in SOURCES.items():
            if name != "core.py":
                self.assertNotIn("OFFSET ?", text, name)
        for route in api.app.routes:
            if isinstance(route, APIRoute) and any(field.name == "cursor" for field in route.dependant.query_params):
                model: Any = route.response_model
                self.assertTrue({"total", "totals", "row_count"} & set(model.model_fields), route.path)

    def test_a_list_by_date_is_newest_first(self):
        # specs/108-newest-first-open-first/spec.md. Ascending by a date that has passed is for a job that
        # takes the oldest work, which names its own LIMIT; a list gets its LIMIT from core.read_page.
        dates = "created_at|updated_at|occurred_at|uploaded_at|checked_at|finished_at|observed_at|applied_at"
        oldest_first = re.compile(rf"ORDER BY (?:julianday\()?(?:\w+\.)?(?:{dates})\)?(?! DESC)(?!.*LIMIT)")
        found = [f"{path.name}:{number}" for path in sorted((ROOT / "src").glob("*.py")) for number, line in enumerate(path.read_text().splitlines(), 1) if oldest_first.search(line)]
        self.assertEqual(found, [])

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

    def test_the_pipeline_waits_for_new_releases_and_gives_a_secret_to_a_step_alone(self):
        updates = (ROOT / ".github/dependabot.yml").read_text().split("- package-ecosystem:")[1:]
        self.assertEqual([block.split()[0] for block in updates if "cooldown:\n      default-days: 7" not in block], [])
        for path in (ROOT / ".github/workflows").glob("*.yml"):
            # Ten spaces is the env of one step: a secret further out is seen by every action of the job.
            wide = [line.strip() for line in path.read_text().splitlines() if "secrets." in line and not line.startswith(" " * 10)]
            self.assertEqual(wide, [], path.name)

    def test_the_migrated_database_is_the_one_the_worker_is_bound_to(self):
        config = json.loads((ROOT / "wrangler.jsonc").read_text())
        self.assertEqual(migrate.configured("prod"), config["d1_databases"][0]["database_id"])
        self.assertEqual(migrate.configured("prev"), config["env"]["preview"]["d1_databases"][0]["database_id"])
        self.assertNotIn("andexor-carmen-api-", (ROOT / "tools/migrate.py").read_text())  # no name kept beside the configuration

    def test_every_script_the_documents_name_exists_and_a_disabled_one_says_so(self):
        readme = (ROOT / "README.md").read_text()
        named = set(re.findall(r"\b[a-z0-9_-]+\.sh\b", readme + (ROOT / "MANUAL-TASKS.md").read_text()))
        self.assertEqual(sorted(name for name in named if not (ROOT / name).exists() and not (ROOT / "tools" / name).exists()), [])
        for path in ROOT.glob("*.sh"):
            if "This script is disabled" in path.read_text():
                self.assertIn(f"| `{path.name}` | Disabled", readme)

    def test_the_reset_script_is_not_executable_and_asks_first(self):
        # Ed, 2026-12-21: reset.sh deletes every database and file, so it is run on purpose (bash reset.sh).
        import stat

        script = ROOT / "reset.sh"
        self.assertEqual(stat.S_IMODE(script.stat().st_mode) & 0o111, 0)
        text = script.read_text()
        self.assertLess(text.index('[[ "${answer}" == "RESET" ]]'), text.index("cf d1 delete"))
        # Ed, 2026-12-21: a failed run closed his terminal with its message. Every line goes to a log too,
        # the terminal waits for Enter, a sourced run is refused, and no cf command waits for an answer.
        self.assertIn('exec > >(tee -a "${LOG}") 2>&1', text)
        self.assertIn('read -r -p "Press Enter to close: "', text)
        self.assertLess(text.index('"${BASH_SOURCE[0]}" != "$0"'), text.index("set -Eeuo pipefail"))
        asks = [line for line in text.splitlines() if re.match(r"\s*cf (d1 delete|r2 buckets jobs create)", line)]
        self.assertEqual([line for line in asks if "--force" not in line], [])
        self.assertEqual(len(asks), 2)

    def test_a_deploy_by_hand_tests_the_preview_first(self):
        lines = (ROOT / "deploy-prod.sh").read_text().splitlines()
        self.assertLess(lines.index("./deploy-prev.sh"), lines.index("python3 tools/migrate.py prod"))
        self.assertIn("set -Eeuo pipefail", lines)  # so a failed preview stops the script
        text = "\n".join(lines)
        self.assertLess(text.index("\nonly_main\n"), text.index("./deploy-prev.sh\n"))  # only what main holds

    def test_every_script_stops_at_a_failed_command_and_says_where(self):
        scripts = [*ROOT.glob("*.sh"), *ROOT.glob("tools/*.sh")]
        trap = """trap 'echo "FAILED: $0 stopped at line ${LINENO}" >&2' ERR"""
        self.assertEqual([path.name for path in scripts if f"set -Eeuo pipefail\n{trap}\n" not in path.read_text()], [])
        # curl -s alone fails with no word.
        self.assertEqual([path.name for path in scripts if re.search(r"\bcurl -s ", path.read_text())], [])

    def test_a_waiting_run_of_the_preview_job_is_not_cancelled_by_a_newer_one(self):
        job = (ROOT / ".github" / "workflows" / "ci.yml").read_text().split("\n  production:\n")[0]
        self.assertRegex(job, r"group: preview-environment\n\s+cancel-in-progress: false\n\s+queue: max")

    def test_the_required_check_never_passes_by_being_skipped(self):
        # specs/142-skip-smoke-for-text/spec.md. GitHub counts a skipped job as passed, so the required check always runs
        # and says itself whether what was asked for has passed.
        text = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
        units, rest = text.split("\n  units:\n")[1].split("\n  smoke:\n")
        smoke, rest = rest.split("\n  check:\n")
        check, production = rest.split("\n  production:\n")
        check = check.split("\n  # Nobody waits")[0]
        self.assertIn("if: ${{ !cancelled() && needs.plan.outputs.test != 'none' }}", units)
        self.assertIn("if: ${{ !cancelled() && needs.units.result == 'success' && needs.plan.outputs.test != 'units' }}", smoke)
        self.assertIn("name: Preview and smoke test\n    needs: [plan, units, smoke]\n    if: ${{ always() }}\n", check)
        self.assertEqual(text.count("name: Preview and smoke test\n"), 1)
        self.assertIn("needs.check.result == 'success' && needs.plan.outputs.deploy != 'false'", production)
        script = textwrap.dedent(check.split("run: |\n")[1])
        for ran, passes in {
            "full success success": True,
            "short success success": True,
            " success success": True,  # the plan is not known, so everything ran
            "units success skipped": True,
            "none skipped skipped": True,
            "full success skipped": False,
            "full success failure": False,
            "full success cancelled": False,
            "full failure skipped": False,
            "units failure skipped": False,
            "none skipped failure": False,
            " success skipped": False,
            " skipped skipped": False,
        }.items():
            done = subprocess.run(["bash", "-e", "-c", script], env={"RAN": ran, "PATH": os.environ["PATH"]}, capture_output=True, timeout=30)
            self.assertEqual(done.returncode == 0, passes, ran)

    def test_only_files_on_the_list_are_text_and_production_is_what_a_merge_is_compared_with(self):
        # tools/changed.sh and tools/plan.sh on a small repository, with stand-ins for gh and tested.sh.
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            (root / "tools").mkdir()
            (root / "bin").mkdir()
            for name in ("changed.sh", "plan.sh"):
                (root / "tools" / name).write_text((ROOT / "tools" / name).read_text())
                (root / "tools" / name).chmod(0o755)
            (root / "tools/tested.sh").write_text('#!/bin/bash\necho "tested=${SAME:-false}"\n')
            (root / "tools/tested.sh").chmod(0o755)
            gh = root / "bin/gh"
            gh.write_text('#!/bin/bash\n[[ -n "${LOST:-}" ]] && exit 1\n[[ "$2" == */statuses* ]] && echo "${STATE:-success}" || echo "7 ${LIVE}"\n')
            gh.chmod(0o755)
            env = {"PATH": f"{root / 'bin'}:{os.environ['PATH']}", "HOME": folder, "GITHUB_REPOSITORY": "a/b", "GIT_CONFIG_NOSYSTEM": "1"}
            env |= {f"GIT_{who}_{what}": "test@test.example" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")}

            def run(*words: str, **more: str) -> str:
                done = subprocess.run(words, cwd=root, env={**env, **more}, capture_output=True, text=True, timeout=30)
                self.assertEqual(done.returncode, 0, done.stderr)
                return done.stdout.strip()

            def commit(*names: str) -> str:
                for name in names:
                    (root / name).parent.mkdir(parents=True, exist_ok=True)
                    (root / name).write_text(f"{name}\n" * 20)
                run("git", "add", *names)
                run("git", "commit", "-m", "x")
                return run("git", "rev-parse", "HEAD")

            def plan(event: str, at: str, **answers: str) -> list[str]:
                return run("tools/plan.sh", event, at, **answers).split("\n")

            run("git", "init", "-b", "main")
            start = commit("src/one.py", "guide.md")
            run("git", "update-ref", "refs/remotes/origin/main", start)
            for names, kind in {
                ("README.md", "specs/142-x/spec.md", "doc/uml/a.puml", "reports/a.txt", ".specify/memory/constitution.md", "NOTICE"): "text",
                ("a file with spaces.md",): "text",
                ("README.md", "src/prompts/research.md"): "short",
                ("src/templates/email/digest.txt",): "short",
                ("src/app.py", "tests/test_app.py", "specs/143-x/spec.md"): "short",
                ("src/app.py", "db/carmen/0001_init.sql"): "full",
                ("deploy-prev.sh",): "full",
                ("tools/plan.sh.new",): "full",
                ("db/README.md",): "full",
                ("wrangler.jsonc",): "full",
                ("uv.lock",): "full",
                ("a-new-file",): "full",
                (".github/workflows/ci.yml",): "full",
            }.items():
                run("git", "checkout", "-q", "--detach", start)
                at = commit(*names)
                self.assertEqual(run("tools/changed.sh", start, at), kind, names)
                self.assertEqual(plan("pull_request", at), [f"test={'units' if kind == 'text' else kind}", "deploy=false"], names)
            run("git", "checkout", "-q", "--detach", start)
            run("git", "mv", "src/one.py", "db.sql")
            run("git", "commit", "-m", "x")
            self.assertEqual(run("tools/changed.sh", start, "HEAD"), "full")  # a file that moved counts in both places
            self.assertEqual(run("tools/changed.sh", start, start), "full")
            self.assertEqual(run("tools/changed.sh", "0" * 40, start), "full")

            run("git", "checkout", "-q", "--detach", start)
            code = commit("db/two.sql")
            text = commit("README.md")
            self.assertEqual(plan("push", text, LIVE=code), ["test=units", "deploy=false"])
            # Production does not run the code that main held before the text, so it is tested and deployed now.
            for answers in ({"LIVE": start}, {"LIVE": code, "STATE": "failure"}, {"LIVE": code, "STATE": "in_progress"}, {"LIVE": code, "LOST": "1"}, {"LIVE": "null"}, {"LIVE": "0" * 40}):
                self.assertEqual(plan("push", text, **answers), ["test=full", "deploy=true"], answers)
            self.assertEqual(plan("push", code, LIVE=start, SAME="true"), ["test=none", "deploy=true"])
            self.assertEqual(plan("push", code, LIVE=text), ["test=full", "deploy=true"])  # an older commit than production runs
            app = commit("src/three.py")
            self.assertEqual(plan("push", app, LIVE=text), ["test=short", "deploy=true"])
            self.assertEqual(plan("push", app, LIVE=start), ["test=full", "deploy=true"])  # with a migration that never went live
            for event in ("schedule", "workflow_dispatch"):
                self.assertEqual(plan(event, text, LIVE=code), ["test=full", "deploy=false"])

    def test_the_short_smoke_test_calls_each_part_that_only_the_worker_has(self):
        # specs/143-short-smoke-test/spec.md
        script = (ROOT / "deploy-prev.sh").read_text()
        short = script.split('\necho "Smoke test..."\n')[1].split('\nif [[ -n "${SHORT}" ]]; then\n')[0]
        for part in ("with no credentials", "expect 409", '\ndocument "${ID}"\n', "\nstub_on\n", "pipeline_auto_run", "\nstub_off\n", "\nrescored\n", ".time_zone", "scheduler/run?pipeline=true"):
            self.assertIn(part, short)
        self.assertLess(script.index("./health.sh preview"), script.index('\necho "Smoke test..."\n'))
        self.assertIn("\n./deploy-prev.sh\n", (ROOT / "deploy-prod.sh").read_text())  # by hand it is the full one

    def test_a_preview_ahead_of_the_repo_is_told_from_a_broken_one(self):
        files = [(number, f"{number:04}_x", pathlib.Path("x")) for number in (1, 2)]
        for applied, expected in (({1, 2, 3}, True), ({1, 2}, False), ({1}, False), (set[int](), False), ({1, 2, 4}, False), ({2, 3, 4}, False)):
            self.assertEqual(migrate.ahead(applied, files), expected, applied)

    def test_only_a_merge_that_changed_no_file_and_passed_counts_as_tested(self):
        # tools/tested.sh on a small repository, with a stand-in for gh that answers from its environment.
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            (root / "tools").mkdir()
            (root / "bin").mkdir()
            for name in ("tested.sh", "changed.sh"):
                (root / "tools" / name).write_text((ROOT / "tools" / name).read_text())
                (root / "tools" / name).chmod(0o755)
            gh = root / "bin/gh"
            gh.write_text('#!/bin/bash\n[[ -n "${LOST:-}" ]] && exit 1\n[[ "$2" == */pulls* ]] && echo "${BASES}" || echo "${RESULT}"\n')
            gh.chmod(0o755)
            clean = {"PATH": f"{root / 'bin'}:{os.environ['PATH']}", "HOME": folder, "GITHUB_REPOSITORY": "a/b", "GIT_CONFIG_NOSYSTEM": "1"}
            names = {f"GIT_{who}_{what}": "test@test.example" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")}

            def git(*words: str) -> str:
                return subprocess.run(["git", *words], cwd=root, env={**clean, **names}, capture_output=True, text=True, check=True, timeout=30).stdout.strip()

            def commit(name: str) -> None:
                (root / name).write_text(name)
                git("add", name)
                git("commit", "-m", name)

            def tested(commit: str, **answers: str) -> str:
                env = {**clean, "BASES": "main", "RESULT": "success https://run.example", **answers}
                done = subprocess.run(["bash", "tools/tested.sh", commit], cwd=root, env=env, capture_output=True, text=True, timeout=30)
                self.assertEqual(done.returncode, 0, done.stderr)
                return done.stdout.strip()

            git("init", "-b", "main")
            commit("one")
            self.assertEqual(tested("HEAD"), "tested=false")  # not a merge
            git("checkout", "-b", "current")
            commit("two")
            git("checkout", "main")
            git("merge", "--no-ff", "-m", "merge", "current")
            self.assertEqual(tested("HEAD"), "tested=true")
            for answers in ({"RESULT": "failure x"}, {"RESULT": "null null"}, {"RESULT": ""}, {"BASES": "main other"}, {"BASES": ""}, {"LOST": "1"}):
                self.assertEqual(tested("HEAD", **answers), "tested=false", answers)
            git("checkout", "-b", "behind")
            commit("three")
            git("checkout", "main")
            commit("four")
            git("merge", "--no-ff", "-m", "merge", "behind")
            self.assertEqual(tested("HEAD"), "tested=false")  # main had a file that the branch did not
            git("checkout", "-b", "edited")
            commit("five")
            git("checkout", "main")
            git("merge", "--no-ff", "--no-commit", "edited")
            commit("six")
            self.assertEqual(tested("HEAD"), "tested=false")  # the merge itself changed a file
            git("checkout", "-b", "text")
            commit("seven.md")
            git("checkout", "main")
            git("merge", "--no-ff", "-m", "merge", "text")
            self.assertEqual(tested("HEAD"), "tested=false")  # its check ran no smoke test

    def test_every_test_file_is_run_once(self):
        # test-unit.sh runs two sets of files at the same time (specs/130-faster-ci/spec.md).
        patterns = re.findall(r"^units '([^']+)'", (ROOT / "test-unit.sh").read_text(), re.MULTILINE)
        self.assertEqual(len(patterns), 2)
        for path in (ROOT / "tests").glob("test*.py"):
            self.assertEqual(sum(path.match(pattern) for pattern in patterns), 1, path.name)

    def test_an_address_is_judged_by_how_it_starts(self):
        found = [path.name for path in (ROOT / "src").glob("*.py") if '"://" in ' in path.read_text()]
        self.assertEqual(found, [])  # records.has_scheme

    def test_production_is_deployed_one_at_a_time_and_only_from_the_head_of_main(self):
        job = (ROOT / ".github" / "workflows" / "ci.yml").read_text().split("\n  production:\n")[1]
        self.assertIn("group: production-environment", job)
        self.assertIn("cancel-in-progress: false", job)
        self.assertLess(job.index("git ls-remote origin refs/heads/main"), job.index("migrate.py prod"))


SCRIPTS = {path.name: path.read_text() for path in [*ROOT.glob("*.sh"), *ROOT.glob("tools/*.sh")]}
WORKFLOW = (ROOT / ".github" / "workflows" / "ci.yml").read_text()


class AuditSix(unittest.TestCase):
    """The patterns of the sixth audit (specs/078-audit6-patterns/spec.md)."""

    def test_every_queue_message_kind_claims_its_work(self):
        claims = {
            "import_id": ("csv_import.py", "async def process_import(", "started_at"),
            "found_sites": ("found_sites.py", "async def process_found_sites(", "claim_job("),
            "proposal_agreement_id": ("proposals.py", "async def process_proposals(", "claim_job("),
            "rescore": ("scores.py", "async def rescore_job(", "claim_job("),
            "run_id": ("runs.py", "async def process_run(", "prepare(CLAIM)"),
        }
        kinds = set(re.findall(r'field\(message\.body, "(\w+)"\)', SOURCES["worker.py"])) - {"chosen_run_id", "test", "by", "at", "fresh", "force"}
        self.assertEqual(kinds, set(claims))  # a new kind of message says here how it is claimed
        for kind, (module, function, claim) in claims.items():
            body = SOURCES[module].split(function)[1].split("\nasync def ")[0]
            self.assertIn(claim, body, kind)
            if claim == "prepare(CLAIM)":  # one statement claims the run and checks the daily AI budget
                self.assertRegex(SOURCES[module], r"CLAIM = \(\n    \"UPDATE ai_run AS x SET status = 'RUNNING', started_at = \? WHERE x.id = \? AND x.status = 'QUEUED'\"")
            if claim == "claim_job(":  # and a repeated delivery takes over its own claim
                self.assertIn("redelivered=redelivered", body.split(claim)[1].split("\n")[0], kind)

    def test_a_failed_smoke_call_is_read_also_when_its_answer_is_not(self):
        body = SCRIPTS["deploy-prev.sh"].split("\nexpect() {")[1].split("\n}")[0]
        failing = body.split("then\n")[1].split("exit 1")[0]
        self.assertEqual([line for line in failing.splitlines() if line.strip().startswith(("echo", "cat")) and ">&2" not in line], [])

    def test_only_a_call_that_sent_nothing_is_made_again(self):
        script = SCRIPTS["deploy-prev.sh"]
        wrapper = script[script.index("\ncurl() {") : script.index("\n}", script.index("\ncurl() {")) + 3]
        for exit_code, tries in ((35, 4), (56, 1), (0, 1)):
            stand_in = f'command() {{ echo call >> "$LOG"; return {exit_code}; }}'
            with tempfile.TemporaryDirectory() as folder:
                log = pathlib.Path(folder) / "log"
                done = subprocess.run(["bash", "-c", f"{stand_in}\n{wrapper}\ncurl x"], env={"LOG": str(log), "PATH": os.environ["PATH"]}, capture_output=True, timeout=30)
                self.assertEqual((done.returncode, len(log.read_text().split())), (exit_code, tries))

    def test_a_scheduler_run_is_checked_for_failed_steps(self):
        for name, text in SCRIPTS.items():
            lines = text.splitlines()
            for number, line in enumerate(lines):
                if "/scheduler/run" in line and not line.lstrip().startswith("#"):
                    self.assertRegex("\n".join(lines[number : number + 7]), r"failed", f"{name}:{number + 1}")

    def test_a_wait_for_queued_work_outlasts_a_late_delivery(self):
        text = SCRIPTS["deploy-prev.sh"]
        found = re.search(r"^QUEUE_CHECKS=(\d+)$", text, re.MULTILINE)
        assert found
        self.assertGreaterEqual(int(found[1]) * 2, 600)  # seconds of sleep between the checks
        for line in text.splitlines():
            if "$(seq" in line:
                self.assertIn('$(seq "${QUEUE_CHECKS}")', line)

    def test_a_wait_for_a_run_ends_with_a_check_of_its_status(self):
        lines = SCRIPTS["deploy-prev.sh"].splitlines()
        for number, line in enumerate(lines):
            if line.startswith('    [[ "${STATUS}" == "SUCCEEDED"'):
                self.assertIn('"status":"SUCCEEDED"', "\n".join(lines[number : number + 6]), f"line {number + 1}")

    def test_what_is_deployed_is_what_was_tested(self):
        self.assertNotRegex(WORKFLOW, r"uv sync(?! --locked)")
        for name, text in {**SCRIPTS, "ci.yml": WORKFLOW}.items():
            if "pywrangler deploy" in text and name != "deploy-prod.sh":  # it runs deploy-prev.sh first
                self.assertLess(text.index("./tools/vendor.sh"), text.index("pywrangler deploy"), name)
        self.assertEqual(check_locks.differences({"a": "2"}, {"a": "1"}), ["a: deployed 1, tested 2"])
        self.assertTrue(check_locks.differences({"a": "2"}, {}))

    def test_what_installs_packages_drops_the_cloudflare_token(self):
        for name in ("test-unit.sh", "vendor.sh"):
            self.assertIn("\nunset CLOUDFLARE_API_TOKEN CLOUDFLARE_ACCOUNT_ID\n", SCRIPTS[name], name)

    def test_every_npm_tool_has_one_exact_version_and_a_lock(self):
        wanted = json.loads((ROOT / "package.json").read_text())
        self.assertEqual(sorted(wanted["devDependencies"]), ["cf", "pyright", "wrangler"])
        for name, version in wanted["devDependencies"].items():
            self.assertRegex(version, r"^\d+\.\d+\.\d+(-rc\.\d+)?$", name)
        locked = json.loads((ROOT / "package-lock.json").read_text())["packages"]
        for name, version in wanted["devDependencies"].items():
            self.assertEqual(locked[f"node_modules/{name}"]["version"], version, name)
        self.assertEqual([key for key, package in locked.items() if key and not package.get("integrity")], [])

    def test_nothing_is_fetched_by_name_while_the_pipeline_runs(self):
        run = {name: text for name, text in SCRIPTS.items() if name != "install-cf.sh"}  # a person's own cf, run by hand
        for name, text in {**run, "ci.yml": WORKFLOW}.items():
            code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
            self.assertNotRegex(code, r"npm (install|i) |npx --yes", name)
        for name in ("test-unit.sh", "vendor.sh", "run.sh"):
            self.assertIn("./tools/node.sh", SCRIPTS[name], name)
        self.assertIn("npm ci --ignore-scripts", SCRIPTS["node.sh"])
        self.assertIn('"node_modules" / ".bin" / "cf"', (ROOT / "tools" / "migrate.py").read_text())

    def test_every_action_is_pinned_to_a_commit(self):
        for path in (ROOT / ".github" / "workflows").glob("*.yml"):
            text = path.read_text()
            used = re.findall(r"uses:\s*(\S+)", text)
            self.assertEqual([item for item in used if not re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", item)], [], path.name)
            self.assertEqual(text.count("astral-sh/setup-uv@"), len(re.findall(r'version: "\d+\.\d+\.\d+"', text)), path.name)

    def test_every_path_to_production_has_the_same_guards(self):
        self.assertEqual(WORKFLOW.count("queue: max"), WORKFLOW.count("cancel-in-progress:"))
        self.assertNotIn("CLOUDFLARE_API_TOKEN", WORKFLOW.split("\njobs:\n")[0])
        between = SCRIPTS["deploy-prod.sh"].split("\n./deploy-prev.sh\n")[1].split("migrate.py prod")[0]
        self.assertIn("\nonly_main\n", between)

    def test_only_set_stage_writes_the_stage_of_a_property(self):
        # specs/111-stage-history/spec.md, FR-003: the history needs to be told who changed a stage and why. A stage is a
        # property's, and company.stage is written by nothing (specs/126-properties/spec.md, decision 5).
        # Any update of the table that names the stage before its WHERE, however it is spaced or cased, and an upsert.
        writes = re.compile(r"UPDATE\s+(company|property)\b(?:(?!\bWHERE\b).)*?\bstage\s*=|DO\s+UPDATE\s+SET\b[^;]*?\bstage\s*=", re.IGNORECASE | re.DOTALL)
        for other in ("update company\n set name = ?, stage = ?", "UPDATE  property AS p SET stage = ?", "ON CONFLICT (id) DO UPDATE SET stage = excluded.stage"):
            self.assertRegex(other, writes)
        self.assertNotRegex("UPDATE property SET stage_change_reason = NULL WHERE id = ?", writes)
        found = [name for name, text in SOURCES.items() if name != "stages.py" and writes.search(text)]
        self.assertEqual(found, [], "property.stage is written by stages.set_stage alone")
        self.assertRegex(SOURCES["stages.py"], writes)  # the check finds the one writer, so it can find another
        self.assertNotRegex(SOURCES["stages.py"], r"UPDATE\s+company\b")  # and it writes no company
        for table in ("company", "property"):
            with self.assertRaisesRegex(ValueError, "set_stage"):
                core.update(None, table, {"name": "Acme", "stage": "LEAD"}, "c1")

    def test_every_company_a_script_makes_carries_the_pipeline_mark(self):
        # specs/112-first-scores/spec.md: a company with no mark is researched and scored by Carmen itself, with paid models.
        makes = re.compile(r"/(companies|machine/leads|imports)[\"'\s]")
        sends = re.compile(r"(^|\s)(-d|--data\S*|-X\s*POST|--request\s*POST)")

        def unmarked(name: str, text: str) -> list[str]:
            found: list[str] = []
            lines = text.splitlines()
            number = 0
            while number < len(lines):
                first, command = number + 1, lines[number]
                while command.endswith("\\") and number + 1 < len(lines):  # a command over several lines is one command
                    number += 1
                    command = command[:-1] + " " + lines[number]
                number += 1
                if command.lstrip().startswith("#") or not makes.search(command + " ") or not sends.search(command):
                    continue
                # A body that is a variable is marked where the variable is set.
                bodies = [command, *(other for variable in re.findall(r"\$\{(\w+)\}", command) for other in lines if other.strip().startswith(f"{variable}="))]
                if not any("pipeline_test" in body for body in bodies):
                    found.append(f"{name}:{first}")
            return found

        missing = [place for script in sorted(ROOT.glob("*.sh")) for place in unmarked(script.name, script.read_text())]
        self.assertEqual(missing, [], "a call that makes a company, a lead, or an import carries pipeline_test")
        # The check finds a call however it is written, so it can find the next one.
        for call in (
            'curl -sS -X POST -d \'{"name":"A"}\' "${BASE}/companies"',
            'expect 201 x "${JSON[@]}" \\\n    -d "{\\"name\\":\\"A\\"}" \\\n    "${BASE}/companies"',
            'curl --data @body.json ${API}/machine/leads',
            'call -X POST "${BASE}/imports"',
        ):
            self.assertEqual(unmarked("x.sh", call), ["x.sh:1"], call)
        self.assertEqual(unmarked("x.sh", 'expect 200 x "${BASE}/companies?limit=5"\nexpect 200 x -X PATCH -d "{}" "${BASE}/companies/${ID}"'), [])


class AgreementMadeAgain(unittest.TestCase):
    """Migration 0067 drops agreement. What hangs on it must come through (specs/115-audit7/spec.md)."""

    def test_nothing_that_hangs_on_an_agreement_is_lost(self) -> None:
        files = sorted(f for f in (ROOT / "db" / "carmen").glob("[0-9]*.sql") if not f.name.endswith(".base.sql"))
        database = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(database.close)
        database.execute("PRAGMA foreign_keys = ON")
        again = next(f for f in files if f.name.startswith("0067"))
        for file in files[: files.index(again)]:
            database.executescript(file.read_text())
        database.executescript("""
            INSERT INTO company (id, name) VALUES ('c1', 'One');
            INSERT INTO agreement (id, company_id, type) VALUES ('a1', 'c1', 'SOW');
            INSERT INTO agreement (id, company_id, type, parent_agreement_id) VALUES ('a2', 'c1', 'SOW', 'a1');
            INSERT INTO agreement_service (agreement_id, service_id) SELECT 'a1', id FROM service LIMIT 1;
            INSERT INTO document (id, company_id, agreement_id, file_name, content_type, size_bytes, sha256, r2_key)
                VALUES ('d1', 'c1', 'a1', 'f', 't', 1, 'ab', 'k');
            INSERT INTO task (id, title, company_id, agreement_id) VALUES ('t1', 'T', 'c1', 'a1');
            INSERT INTO notification (id, kind, recipient, agreement_id) SELECT 'n1', code, 'r', 'a1' FROM srt WHERE domain = 'NOTIFICATION_KIND' AND active = 1 LIMIT 1;
        """)
        held = ("SELECT * FROM agreement ORDER BY id", "SELECT * FROM agreement_service", "SELECT * FROM document",
                "SELECT * FROM task", "SELECT * FROM notification")
        before = [database.execute(sql).fetchall() for sql in held]
        self.assertTrue(all(before))
        database.executescript("BEGIN;" + again.read_text() + "COMMIT;")
        self.assertEqual([database.execute(sql).fetchall() for sql in held], before)
        self.assertEqual(database.execute("PRAGMA foreign_key_check").fetchall(), [])


class ResearchedQuestions(unittest.TestCase):
    """Questions that research feeds with a fact, from the real schema (specs/120-research-form/spec.md)."""

    def test_the_form_question_is_answered_from_its_fact(self) -> None:
        database = sqlite3.connect(":memory:")
        self.addCleanup(database.close)
        database.row_factory = sqlite3.Row
        for file in sorted(f for f in (ROOT / "db" / "carmen").glob("[0-9]*.sql") if not f.name.endswith(".base.sql")):
            database.executescript(file.read_text())
        question = dict(database.execute("SELECT * FROM rubric_criterion WHERE enrichment_key = 'contact_form_on_site'").fetchone())
        kind = database.execute("SELECT value_type FROM enrichment_key WHERE key = 'contact_form_on_site' AND active = 1").fetchone()[0]
        self.assertEqual(question["section"], "NEED")
        answer = scoring.fact_answer(question, {"contact_form_on_site": "YES"}, {"contact_form_on_site": kind})
        self.assertEqual(answer and answer["value"], "YES")
        self.assertIsNone(scoring.fact_answer(question, {}, {"contact_form_on_site": kind}))  # nothing found: no answer

    def test_the_checkout_question_is_answered_from_its_fact_and_is_company_wide(self) -> None:
        """specs/128-online-checkout/spec.md, FR-001 and FR-002."""
        database = sqlite3.connect(":memory:")
        self.addCleanup(database.close)
        database.row_factory = sqlite3.Row
        for file in sorted(f for f in (ROOT / "db" / "carmen").glob("[0-9]*.sql") if not f.name.endswith(".base.sql")):
            database.executescript(file.read_text())
        question = dict(database.execute("SELECT * FROM rubric_criterion WHERE id = '00000000-0000-4000-8000-000000000220'").fetchone())
        kind = database.execute("SELECT value_type FROM enrichment_key WHERE key = 'online_checkout' AND active = 1").fetchone()[0]
        self.assertEqual((question["enrichment_key"], question["company_wide"], question["section"]), ("online_checkout", 1, "NEED"))
        self.assertEqual(question["prompt"], "Can customers buy or pay online?")
        answer = scoring.fact_answer(question, {"online_checkout": "YES"}, {"online_checkout": kind})
        self.assertEqual(answer and answer["value"], "YES")
        self.assertIsNone(scoring.fact_answer(question, {}, {"online_checkout": kind}))  # nothing found: no answer
        # Every question but this one, 224 (the phone), 225 (booking), 226 (prices), 227 (email), 228 (newsletter), 229 (blog), and 231 (announcements) is about one property until a person says otherwise.
        company_wide = [row[0][-3:] for row in database.execute("SELECT id FROM rubric_criterion WHERE company_wide = 1 ORDER BY id")]
        self.assertEqual(company_wide, ["220", "224", "225", "226", "227", "228", "229", "231"])

    def test_the_phone_question_is_answered_from_its_fact_and_is_company_wide(self) -> None:
        """specs/132-phone-answered/spec.md, FR-001, FR-002, and FR-008."""
        database = gen_models.database(gen_models.migrations(), triggers=True)
        self.addCleanup(database.close)
        database.row_factory = sqlite3.Row
        question = dict(database.execute("SELECT * FROM rubric_criterion WHERE id = '00000000-0000-4000-8000-000000000224'").fetchone())
        key = database.execute("SELECT * FROM enrichment_key WHERE key = 'phone_answered_any_hour' AND active = 1").fetchone()
        self.assertEqual((question["enrichment_key"], question["company_wide"]), ("phone_answered_any_hour", 1))
        self.assertTrue(key["description"].startswith(f"Answers: {question['prompt']}"))
        self.assertIn("enterprise customers only is not a YES", key["description"])  # FR-009
        # A model that judges the question when there is no fact is told the same rule (FR-010).
        self.assertIn("enterprise customers only is never a YES", ai.criteria_text([question]))
        for value in ("YES", "NO"):
            answer = scoring.fact_answer(question, {"phone_answered_any_hour": value}, {"phone_answered_any_hour": key["value_type"]})
            self.assertEqual(answer and answer["value"], value)
        self.assertIsNone(scoring.fact_answer(question, {}, {"phone_answered_any_hour": key["value_type"]}))  # nothing found: no answer
        self.assertEqual(database.execute("SELECT value FROM setting WHERE key = 'ai.research.max_searches'").fetchone()[0], "16")

    def test_every_kind_of_evidence_is_a_key_of_a_question(self) -> None:
        """specs/140-published-evidence/spec.md, FR-012: a key that is misspelled would hold nothing."""
        database = gen_models.database(gen_models.migrations(), triggers=True)
        self.addCleanup(database.close)
        known = {row[0] for row in database.execute("SELECT enrichment_key FROM rubric_criterion WHERE answer_type = 'YES_NO'")}
        self.assertLessEqual(set(evidence.KINDS), known)

    def test_a_link_answers_neither_the_social_media_nor_the_google_maps_question(self) -> None:
        """specs/140-published-evidence/spec.md, FR-015: code checks a YES by the key of the question."""
        database = gen_models.database(gen_models.migrations(), triggers=True)
        self.addCleanup(database.close)
        for question, key in (("230", "social_media_active"), ("221", "google_business_profile")):
            prompt, words, named = database.execute(
                "SELECT prompt, help, enrichment_key FROM rubric_criterion WHERE id = ?", (f"00000000-0000-4000-8000-000000000{question}",)
            ).fetchone()
            described, active = database.execute("SELECT description, active FROM enrichment_key WHERE key = ?", (key,)).fetchone()
            self.assertEqual((named, active), (key, 1))
            self.assertTrue(described.startswith(f"Answers: {prompt}") and described.endswith("Nothing found is no fact"))
            self.assertIn("That none was found is not a NO", words)
            self.assertIsNotNone(ai.yes_lacks(key, "YES", "A link to Facebook, and one to Google Maps."))

    def test_the_booking_question_is_answered_from_its_fact_and_is_company_wide(self) -> None:
        """specs/133-online-booking/spec.md, FR-001 and FR-002."""
        database = gen_models.database(gen_models.migrations(), triggers=True)
        self.addCleanup(database.close)
        database.row_factory = sqlite3.Row
        question = dict(database.execute("SELECT * FROM rubric_criterion WHERE id = '00000000-0000-4000-8000-000000000225'").fetchone())
        key = database.execute("SELECT * FROM enrichment_key WHERE key = 'online_booking' AND active = 1").fetchone()
        self.assertEqual((question["enrichment_key"], question["company_wide"]), ("online_booking", 1))
        self.assertTrue(key["description"].startswith(f"Answers: {question['prompt']}"))
        # A model that judges the question when there is no fact is told the same rule (FR-010).
        self.assertIn("That none was found is not a NO", ai.criteria_text([question]))
        for value in ("YES", "NO"):
            answer = scoring.fact_answer(question, {"online_booking": value}, {"online_booking": key["value_type"]})
            self.assertEqual(answer and answer["value"], value)
        self.assertIsNone(scoring.fact_answer(question, {}, {"online_booking": key["value_type"]}))  # nothing found: no answer

    def test_the_blog_question_is_answered_from_its_fact_and_is_company_wide(self) -> None:
        """specs/138-regular-blog/spec.md, FR-001 to FR-003."""
        database = gen_models.database(gen_models.migrations(), triggers=True)
        self.addCleanup(database.close)
        database.row_factory = sqlite3.Row
        question = dict(database.execute("SELECT * FROM rubric_criterion WHERE id = '00000000-0000-4000-8000-000000000229'").fetchone())
        key = database.execute("SELECT * FROM enrichment_key WHERE key = 'regular_blog' AND active = 1").fetchone()
        self.assertEqual((question["enrichment_key"], question["company_wide"]), ("regular_blog", 1))
        self.assertEqual(question["prompt"], "Do they publish articles regularly?")
        self.assertTrue(key["description"].startswith(f"Answers: {question['prompt']}"))
        self.assertIn("Nothing found is no fact", key["description"])  # specs/140-published-evidence/spec.md
        self.assertIn("notes say where it is", key["description"])
        # A model that judges the question when there is no fact is told the same rule.
        self.assertIn("That none was found is not a NO", ai.criteria_text([question]))
        for value in ("YES", "NO"):
            answer = scoring.fact_answer(question, {"regular_blog": value}, {"regular_blog": key["value_type"]})
            self.assertEqual(answer and answer["value"], value)
        self.assertIsNone(scoring.fact_answer(question, {}, {"regular_blog": key["value_type"]}))  # no fact: no answer

    def test_the_announcements_question_is_answered_from_its_fact_and_is_company_wide(self) -> None:
        """specs/139-recent-announcements/spec.md, FR-001 to FR-003."""
        database = gen_models.database(gen_models.migrations(), triggers=True)
        self.addCleanup(database.close)
        database.row_factory = sqlite3.Row
        question = dict(database.execute("SELECT * FROM rubric_criterion WHERE id = '00000000-0000-4000-8000-000000000231'").fetchone())
        key = database.execute("SELECT * FROM enrichment_key WHERE key = 'recent_announcements' AND active = 1").fetchone()
        self.assertEqual((question["enrichment_key"], question["company_wide"]), ("recent_announcements", 1))
        self.assertTrue(key["description"].startswith(f"Answers: {question['prompt']}"))
        self.assertIn("Nothing found is no fact", key["description"])
        # A model that judges the question when there is no fact is told the same rule.
        self.assertIn("That none was found is not a NO", ai.criteria_text([question]))
        for value in ("YES", "NO"):
            answer = scoring.fact_answer(question, {"recent_announcements": value}, {"recent_announcements": key["value_type"]})
            self.assertEqual(answer and answer["value"], value)
        self.assertIsNone(scoring.fact_answer(question, {}, {"recent_announcements": key["value_type"]}))  # nothing found: no answer

    def test_the_price_question_is_answered_from_its_fact_and_is_company_wide(self) -> None:
        """specs/135-online-quotes/spec.md, FR-001 and FR-002."""
        database = gen_models.database(gen_models.migrations(), triggers=True)
        self.addCleanup(database.close)
        database.row_factory = sqlite3.Row
        question = dict(database.execute("SELECT * FROM rubric_criterion WHERE id = '00000000-0000-4000-8000-000000000226'").fetchone())
        key = database.execute("SELECT * FROM enrichment_key WHERE key = 'online_quotes' AND active = 1").fetchone()
        self.assertEqual((question["enrichment_key"], question["company_wide"]), ("online_quotes", 1))
        self.assertTrue(key["description"].startswith(f"Answers: {question['prompt']}"))
        # A model that judges the question when there is no fact is told the same rule (FR-003).
        self.assertIn("That none was found is not a NO", ai.criteria_text([question]))
        for value in ("YES", "NO"):
            answer = scoring.fact_answer(question, {"online_quotes": value}, {"online_quotes": key["value_type"]})
            self.assertEqual(answer and answer["value"], value)
        self.assertIsNone(scoring.fact_answer(question, {}, {"online_quotes": key["value_type"]}))  # nothing found: no answer

    def test_the_email_question_is_answered_from_its_fact_and_is_company_wide(self) -> None:
        """specs/136-own-domain-email/spec.md, FR-001 and FR-002."""
        database = gen_models.database(gen_models.migrations(), triggers=True)
        self.addCleanup(database.close)
        database.row_factory = sqlite3.Row
        question = dict(database.execute("SELECT * FROM rubric_criterion WHERE id = '00000000-0000-4000-8000-000000000227'").fetchone())
        key = database.execute("SELECT * FROM enrichment_key WHERE key = 'own_domain_email' AND active = 1").fetchone()
        self.assertEqual((question["enrichment_key"], question["company_wide"]), ("own_domain_email", 1))
        self.assertTrue(key["description"].startswith(f"Answers: {question['prompt']}"))
        # A model that judges the question when there is no fact is told the same rule (FR-003).
        self.assertIn("That none was found is not a NO", ai.criteria_text([question]))
        for value in ("YES", "NO"):
            answer = scoring.fact_answer(question, {"own_domain_email": value}, {"own_domain_email": key["value_type"]})
            self.assertEqual(answer and answer["value"], value)
        self.assertIsNone(scoring.fact_answer(question, {}, {"own_domain_email": key["value_type"]}))  # nothing found: no answer

    def test_the_newsletter_question_is_answered_from_its_fact_and_is_company_wide(self) -> None:
        """specs/137-newsletter/spec.md, FR-001 to FR-003."""
        database = gen_models.database(gen_models.migrations(), triggers=True)
        self.addCleanup(database.close)
        database.row_factory = sqlite3.Row
        question = dict(database.execute("SELECT * FROM rubric_criterion WHERE id = '00000000-0000-4000-8000-000000000228'").fetchone())
        key = database.execute("SELECT * FROM enrichment_key WHERE key = 'newsletter' AND active = 1").fetchone()
        self.assertEqual((question["enrichment_key"], question["company_wide"]), ("newsletter", 1))
        self.assertTrue(key["description"].startswith(f"Answers: {question['prompt']}"))
        # A model that judges the question when there is no fact is told the same rule (FR-003).
        self.assertIn("whatever it is called", ai.criteria_text([question]))
        for value in ("YES", "NO"):  # the NO is a person's
            answer = scoring.fact_answer(question, {"newsletter": value}, {"newsletter": key["value_type"]})
            self.assertEqual(answer and answer["value"], value)
        self.assertIsNone(scoring.fact_answer(question, {}, {"newsletter": key["value_type"]}))  # nothing found: no answer

    def test_every_question_with_a_rule_holds_a_no_to_published_evidence(self) -> None:
        """specs/140-published-evidence/spec.md, FR-001: a yes-or-no question that states when it is NO also states that nothing
        found is not one, and so does its fact. No question and no fact is an exception."""
        database = gen_models.database(gen_models.migrations(), triggers=True)
        self.addCleanup(database.close)
        sql = (
            "SELECT c.prompt, c.help, k.description FROM rubric_criterion c JOIN enrichment_key k ON k.key = c.enrichment_key"
            " WHERE c.active = 1 AND c.answer_type = 'YES_NO' AND k.value_type = 'YES_NO' AND c.section = 'NEED' AND c.help IS NOT NULL ORDER BY c.id"
        )
        found = database.execute(sql).fetchall()
        self.assertEqual(len(found), 11)
        for prompt, help_text, description in found:
            self.assertRegex(description, r"(?i)nothing found is no fact|no statement found is no fact", prompt)
            self.assertIn("NO when", help_text, prompt)
            self.assertIn("Otherwise unknown" if "none was found" not in help_text.lower() else "none was found is not a NO", help_text, prompt)
        words = " ".join(str(value) for row in database.execute("SELECT description FROM enrichment_key UNION ALL SELECT help FROM rubric_criterion") for value in row)
        for exception in ("none found is a NO", "Never NO", "only a person records", "Research records only YES"):
            self.assertNotIn(exception, words)


if __name__ == "__main__":
    unittest.main()


class ServiceNames(unittest.TestCase):
    """specs/101-service-scores/spec.md, FR-006: the name of a service comes only from service.name."""

    def test_no_seeded_service_is_named_in_the_source(self):
        link = gen_models.database(gen_models.migrations(), triggers=True)
        self.addCleanup(link.close)
        seeded = [word for row in link.execute("SELECT id, name FROM service").fetchall() for word in row]
        self.assertGreaterEqual(len(seeded), 16)
        files = [path for path in sorted((ROOT / "src").rglob("*")) if path.is_file() and path.suffix in (".py", ".txt", ".md", ".html")]
        found = [f"{path.relative_to(ROOT)}: {word}" for path in files for word in seeded if word in path.read_text()]
        self.assertEqual(found, [], "read the name from the service table; a question names its services in rubric_criterion_service")
