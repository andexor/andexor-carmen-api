#!/bin/bash

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

# The schema checks, the type check, then the unit tests. No Worker and no second user is needed.
#
# The schema checks (tools/check_schemas.py) run every migration in db/carmen on SQLite and try the
# rules of the data model. They need SQLite 3.47 or later and re-run themselves on a Python that uv
# manages when the one in python3 is older.
#
# The type check is Pyright in strict mode (pyrightconfig.json), the checker behind Pylance, so the
# command line and the editor agree. The version is pinned; raise it on purpose.
#
# Usage: ./test-unit.sh [arguments of unittest, such as -k name]
#
# With arguments, only the unit tests that they name are run.

set -Eeuo pipefail
trap 'echo "FAILED: $0 stopped at line ${LINENO}" >&2' ERR
# A terminal may point VIRTUAL_ENV at another environment (an editor does that with .venv-workers).
# uv uses this project's .venv either way and only warns, so the variable is cleared to keep the output quiet.
unset VIRTUAL_ENV
# This script installs packages and needs no Cloudflare access, so a token it was given is dropped.
unset CLOUDFLARE_API_TOKEN CLOUDFLARE_ACCOUNT_ID
# The handler tests run on the database with its triggers, which need SQLite 3.47 or later: the Python
# that uv manages has it, and a system Python may not.
export UV_MANAGED_PYTHON=1

cd "$(dirname "$0")"
./tools/node.sh

# With arguments (-k, -v) only the unit tests that they name are run, in one process.
if [[ $# -gt 0 ]]; then
    exec uv run python -W ignore::ResourceWarning -m unittest discover -s tests "$@"
fi

LOGS=$(mktemp -d)
trap 'rm -rf "${LOGS}"' EXIT

# units <pattern>: the unit tests in the files that match. The throwaway databases of the tests are closed
# by the garbage collector, which would warn for each.
units() {
    uv run --no-sync python -W ignore::ResourceWarning -m unittest discover -s tests -p "$1"
}

# The checks do not depend on one another, so they run at the same time (specs/130-faster-ci/spec.md). Each
# writes to a log of its own, which is shown when it ends. The last two patterns are opposites, so every test
# file is in exactly one; test_fuzz.py takes the longest and splits itself over the processors.
uv sync --locked --quiet
python3 tools/check_schemas.py > "${LOGS}/schema" 2>&1 & SCHEMA=$!
npx --no-install pyright > "${LOGS}/types" 2>&1 & TYPES=$!
units 'test_[!f]*.py' > "${LOGS}/units" 2>&1 & UNITS=$!
units 'test_f*.py' > "${LOGS}/generated" 2>&1 & GENERATED=$!

# result <title> <log> <process>: wait for a check and show what it said. All are waited for, so one run
# shows every failure.
FAILED=()
result() {
    echo "$1..."
    if wait "$3"; then
        tail -n "${4:-1000000}" "${LOGS}/$2"
    else
        cat "${LOGS}/$2"
        FAILED+=("$1")
    fi
}
result "Schema checks" schema "${SCHEMA}" 1
result "Type check" types "${TYPES}"
result "Unit tests" units "${UNITS}"
result "Generated requests" generated "${GENERATED}"
if [[ ${#FAILED[@]} -gt 0 ]]; then
    printf 'FAILED: %s\n' "${FAILED[@]}" >&2
    exit 1
fi
