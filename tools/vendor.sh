#!/bin/bash

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

# Prepare the packages a deploy sends, at the versions that were tested. pywrangler keeps its own lock
# file and its old pins, so it is made afresh from uv.lock and then compared with it
# (specs/078-audit6-patterns/spec.md). Usage: ./tools/vendor.sh

set -Eeuo pipefail
trap 'echo "FAILED: $0 stopped at line ${LINENO}" >&2' ERR
unset VIRTUAL_ENV
# This script installs packages and needs no Cloudflare access, so a token it was given is dropped.
unset CLOUDFLARE_API_TOKEN CLOUDFLARE_ACCOUNT_ID

cd "$(dirname "$0")/.."

# The export names every group only as preferred versions: pywrangler rewrites the file with what the
# Worker needs, and no build or test tool is deployed.
rm -f pylock.toml
./tools/node.sh # pywrangler starts wrangler with npx, which takes the one installed here
uv export --locked --all-groups --no-emit-project --quiet --format pylock.toml -o pylock.toml > /dev/null
uv run pywrangler sync --force
uv run python tools/check_locks.py
