#!/bin/bash

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

# In VS Code, run "Python: Select Interpreter"
# from the Command Palette and choose
# .venv (./.venv/bin/python), not .venv-workers.

# Local run at http://localhost:8787, with a local database. Cloudflare Access is not in front of
# it, so put DEV_USER_EMAIL=<your email> in .dev.vars (git-ignored) to act as that user. Without
# it every path but /api/v1/health answers 401.

set -Eeuo pipefail
trap 'echo "FAILED: $0 stopped at line ${LINENO}" >&2' ERR
# A terminal may point VIRTUAL_ENV at another environment (an editor does that with .venv-workers).
# uv uses this project's .venv either way and only warns, so the variable is cleared to keep the output quiet.
unset VIRTUAL_ENV

cd "$(dirname "$0")"

./tools/node.sh

# shortcut: the local database is built once, from every migration. After a new migration, delete
# .wrangler/state and run this again.
if [[ ! -d .wrangler/state/v3/d1 ]]; then
    DB_NAME=$(jq -r '.d1_databases[0].database_name' wrangler.jsonc)
    for file in db/carmen/[0-9][0-9][0-9][0-9]_*.sql; do
        [[ "${file}" == *.base.sql ]] && continue
        echo "Applying $(basename "${file}") to the local database"
        if ! uv run pywrangler d1 execute "${DB_NAME}" --local --file "${file}" > /dev/null; then
            # A half-built database would be taken for a whole one by the next run.
            rm -rf .wrangler/state/v3/d1
            echo "FAILED: ${file} could not be applied, so the local database was removed" >&2
            exit 1
        fi
    done
fi

uv run pywrangler dev
