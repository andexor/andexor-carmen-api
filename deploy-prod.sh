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

set -euo pipefail
# A terminal may point VIRTUAL_ENV at another environment (an editor does that with .venv-workers).
# uv uses this project's .venv either way and only warns, so the variable is cleared to keep the output quiet.
unset VIRTUAL_ENV

cd "$(dirname "$0")"

echo "Deploying and smoke testing the preview..."
./deploy-prev.sh

echo "Applying migrations to the production database..."
python3 tools/migrate.py prod

echo "Deploying to production..."
uv run pywrangler deploy

# Access refuses the service token on production by design, so this reports and does not fail the deploy.
./health.sh production || true
