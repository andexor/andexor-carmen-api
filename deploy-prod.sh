#!/bin/bash

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

# Production deploy by hand. The normal path is the GitHub Actions pipeline.
#
# Production deploys only after the preview deploy and its smoke test pass (constitution
# Principle IV), so this runs deploy-prev.sh first and stops if it fails.
#
# Usage: ./deploy-prod.sh

set -Eeuo pipefail
trap 'echo "FAILED: $0 stopped at line ${LINENO}" >&2' ERR
# A terminal may point VIRTUAL_ENV at another environment (an editor does that with .venv-workers).
# uv uses this project's .venv either way and only warns, so the variable is cleared to keep the output quiet.
unset VIRTUAL_ENV

cd "$(dirname "$0")"

# Production gets only what main holds now, as the pipeline does (specs/077-audit5-classes/spec.md). Asked
# before the preview, and again after it: the smoke test takes minutes (specs/078-audit6-patterns/spec.md).
only_main() {
    local head
    if ! head=$(git ls-remote origin refs/heads/main); then
        echo "FAILED: main could not be read from origin" >&2
        exit 1
    fi
    if [[ -n "$(git status --porcelain)" || "${head%%[[:space:]]*}" != "$(git rev-parse HEAD)" ]]; then
        echo "FAILED: check out the current main with no local changes before a production deploy" >&2
        exit 1
    fi
}

only_main

echo "Deploying and smoke testing the preview..."
./deploy-prev.sh

only_main

echo "Applying migrations to the production database..."
python3 tools/migrate.py prod

echo "Deploying to production..."
uv run pywrangler deploy

# Access refuses the service token on production by design, so this reports and does not fail the deploy.
./health.sh production || true
