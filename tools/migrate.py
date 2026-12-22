#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>
"""Apply pending migrations to a Carmen D1 database. Usage: tools/migrate.py prev|prod [--dry-run|--ahead]
schema_migration decides what is pending. Each file runs in one batch with its own schema_migration
row (INSERT OR IGNORE, because 0001 and 0002 insert theirs). Run preview first, then production. --ahead applies nothing: it prints
ahead=true when the database holds migrations that this repo does not have after all of its own."""
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import urllib.error
import urllib.request
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
DB = ROOT / "db" / "carmen"
Migration = tuple[int, str, pathlib.Path]
WRANGLER = ROOT / "wrangler.jsonc"
ENVIRONMENTS = ("prev", "prod")


def configured(environment: str) -> str:
    """The id of the database that the Worker of an environment is bound to. It is the one that is migrated:
    a database named only here could be another one than the Worker reads."""
    try:
        config = json.loads(WRANGLER.read_text())
        section = config if environment == "prod" else config["env"]["preview"]
        return str(next(d["database_id"] for d in section["d1_databases"] if d["binding"] == "DB"))
    except (OSError, ValueError, KeyError, TypeError, StopIteration) as e:
        raise SystemExit(f"{WRANGLER.name} gives no database for {environment}: {type(e).__name__}: {e}") from e


def migrations() -> list[Migration]:
    """[(version, name, path)] for every built migration, checked to be numbered 1, 2, 3 without gaps."""
    out: list[Migration] = []
    for p in sorted(DB.glob("[0-9][0-9][0-9][0-9]_*.sql")):
        if p.name.endswith(".base.sql"):
            continue
        if not re.fullmatch(r"\d{4}_[a-z0-9_]+\.sql", p.name):
            raise SystemExit(f"bad migration file name: {p.name}")
        out.append((int(p.name[:4]), p.name[:-4], p))
    if [m[0] for m in out] != list(range(1, len(out) + 1)):
        raise SystemExit("migration numbers must run 1, 2, 3 with no gaps or repeats")
    return out


def pending(applied: set[int], files: list[Migration]) -> list[Migration]:
    """The migrations still to apply. The database must hold exactly the first k migrations."""
    have = sorted(applied)
    if have != [m[0] for m in files[: len(have)]]:
        raise SystemExit(f"database has versions {have}, which are not the first {len(have)} migrations in the repo")
    return files[len(have):]


def ahead(applied: set[int], files: list[Migration]) -> bool:
    """The database holds every migration of the repo and then more: those of a pull request that is not merged."""
    return len(applied) > len(files) and sorted(applied) == list(range(1, len(applied) + 1))


CHECKSUM_FROM = 65  # the migration that adds schema_migration.checksum


def checksum(path: pathlib.Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as e:
        raise SystemExit(f"the migration {path.name} could not be read: {e}") from e


def record(version: int, name: str, path: pathlib.Path) -> str:
    column, value = (", checksum", f", '{checksum(path)}'") if version >= CHECKSUM_FROM else ("", "")
    return f"\nINSERT OR IGNORE INTO schema_migration (version, name{column}) VALUES ({version}, '{name}'{value});\n"


def changed(rows: list[dict[str, Any]], files: list[Migration]) -> list[str]:
    """The names of the applied migrations whose file is no longer what was applied."""
    stored = {row["version"]: row.get("checksum") for row in rows}
    return [name for version, name, path in files if stored.get(version) and stored[version] != checksum(path)]


# cf at the version of package-lock.json, which ./tools/node.sh installs; never whatever the machine holds.
CF = pathlib.Path(__file__).resolve().parent.parent / "node_modules" / ".bin" / "cf"

JURISDICTION = "us"


def cf(*args: str) -> list[dict[str, Any]]:
    try:
        r = subprocess.run([str(CF), *args], capture_output=True, text=True)
    except OSError as e:
        raise SystemExit(f"cf {' '.join(args[:2])} could not be started (run ./tools/node.sh first): {e}") from e
    if r.returncode:
        raise SystemExit(f"cf {' '.join(args[:2])} failed:\n{r.stdout}{r.stderr}")
    m = re.search(r"^\[", r.stdout, re.M)
    try:
        return json.loads(r.stdout[m.start():]) if m else []
    except ValueError as e:
        raise SystemExit(f"cf {' '.join(args[:2])} gave an answer that could not be read; whether it ran is not known: {e}") from e


# A command line argument holds at most 128 KiB on Linux, so a longer migration (the Public Suffix List of 0080) cannot
# go to cf as --sql. cf took a file as --batch=@<file> until 1.0.0, and no longer reads a file for d1 query, so a longer
# migration is sent to the same D1 query endpoint that cf calls, in one request that holds every statement, with the
# token and account of the environment (CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID, which the pipeline gives the
# step). D1 runs the statements of one request as one batch and rolls it back when one fails, as with --sql.
LONGEST_ARGUMENT = 100_000
D1_QUERY = "https://api.cloudflare.com/client/v4/accounts/{account}/d1/database/{database}/query"


def post_query(db_id: str, sql: str) -> list[dict[str, Any]]:
    """The answer of D1's query endpoint for one request, in the shape cf prints (a list with one entry for each
    statement). Raises SystemExit with D1's errors when it refuses the request."""
    token, account = os.environ.get("CLOUDFLARE_API_TOKEN"), os.environ.get("CLOUDFLARE_ACCOUNT_ID")
    if not token or not account:
        raise SystemExit("a migration over 100 KB needs CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID: only the pipeline applies it")
    request = urllib.request.Request(
        D1_QUERY.format(account=account, database=db_id),
        data=json.dumps({"sql": sql}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=300) as reply:
            answer = json.loads(reply.read())
    except urllib.error.HTTPError as e:
        raise SystemExit(f"D1 refused the migration ({e.code}): {e.read().decode(errors='replace')[:2000]}") from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise SystemExit(f"D1 gave no answer that could be read; whether the migration ran is not known: {e}") from e
    if not answer.get("success"):
        raise SystemExit(f"D1 refused the migration: {answer.get('errors')}")
    result: list[dict[str, Any]] = answer.get("result") or []
    return result


def run(db_id: str, sql: str) -> list[dict[str, Any]]:
    result = cf("d1", "query", db_id, f"--sql={sql}") if len(sql.encode()) <= LONGEST_ARGUMENT else post_query(db_id, sql)
    if not result or not all(item.get("success") for item in result):
        raise SystemExit("a statement failed; D1 rolled the batch back")
    return result[-1]["results"]


def main() -> None:
    args = [a for a in sys.argv[1:] if a not in ("--dry-run", "--ahead")]
    if len(args) != 1 or args[0] not in ENVIRONMENTS:
        raise SystemExit(__doc__)
    wanted = configured(args[0])
    found = {d["uuid"]: d for d in cf("d1", "list")}
    database = found.get(wanted) or sys.exit(f"no database with the id {wanted}, which {WRANGLER.name} names for {args[0]}")
    name = str(database["name"])
    # All data is stored in the United States (constitution, principle XII). A database made anywhere
    # else gets no schema, so the pipeline stops before any data reaches it.
    if database.get("jurisdiction") != JURISDICTION:
        sys.exit(f"{name} is not in the jurisdiction {JURISDICTION} (it is in {database.get('jurisdiction') or 'none'}); create it again there")
    db_id = database["uuid"]
    has = run(db_id, "SELECT name FROM sqlite_master WHERE name='schema_migration'")
    rows = run(db_id, "SELECT * FROM schema_migration") if has else []  # every column: an older database has no checksum
    applied: set[int] = {r["version"] for r in rows}
    if "--ahead" in sys.argv:
        print(f"ahead={'true' if ahead(applied, migrations()) else 'false'}")
        return
    todo = pending(applied, migrations())
    different = changed(rows, migrations())
    if different:
        # A migration is final once a database holds it: what was applied is not applied again.
        sys.exit(f"{name} was given another form of {', '.join(different)}; put the file back and make one more migration")
    if not todo:
        print(f"{name}: up to date (versions {sorted(applied)})")
        return
    for version, name, path in todo:
        print(f"{name}: {'would apply' if '--dry-run' in sys.argv else 'applying'} {name}")
        if '--dry-run' not in sys.argv:
            run(db_id, path.read_text() + record(version, name, path))


if __name__ == "__main__":
    main()
