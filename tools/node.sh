#!/bin/bash

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

# Install the npm tools at the exact versions of package-lock.json (specs/081-pin-pipeline-tools/spec.md).
# wrangler (which pywrangler starts with npx), cf, and pyright then come from node_modules, and nothing
# is fetched while a deploy runs. Usage: ./tools/node.sh

set -Eeuo pipefail
trap 'echo "FAILED: $0 stopped at line ${LINENO}" >&2' ERR
# This script installs packages and needs no Cloudflare access, so a token it was given is dropped.
unset CLOUDFLARE_API_TOKEN CLOUDFLARE_ACCOUNT_ID

cd "$(dirname "$0")/.."

# npm writes the second file on every install, so an older one means the lock has changed since.
if [[ ! node_modules/.package-lock.json -nt package-lock.json ]]; then
    # No package may run a script of its own while it is installed.
    npm ci --ignore-scripts --no-audit --no-fund > /dev/null
fi
for tool in cf pyright wrangler; do
    if [[ ! -x "node_modules/.bin/${tool}" ]]; then
        echo "FAILED: ${tool} is not in node_modules, and npx must not fetch it" >&2
        exit 1
    fi
done
