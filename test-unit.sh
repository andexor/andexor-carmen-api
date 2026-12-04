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

echo "Schema checks..."
python3 tools/check_schemas.py > "${TMPDIR:-/tmp}/carmen-schema-checks.log" 2>&1 || { cat "${TMPDIR:-/tmp}/carmen-schema-checks.log"; exit 1; }
tail -1 "${TMPDIR:-/tmp}/carmen-schema-checks.log"

echo "Type check..."
./tools/node.sh
npx --no-install pyright

echo "Unit tests..."
# The throwaway databases of the tests are closed by the garbage collector, which would warn for each.
uv run python -W ignore::ResourceWarning -m unittest discover -s tests "$@"
