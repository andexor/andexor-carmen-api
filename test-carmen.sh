#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins
# Prints the HTTP status that production answers to the Cloudflare Access service token.
# The token is allowed on the preview only, so production is expected to refuse it.
#
# Usage:
#   ./test-carmen.sh
#
# Requires: curl and the Cloudflare Access service token in .env (see .env.example).
set -Eeuo pipefail
trap 'echo "FAILED: $0 stopped at line ${LINENO}" >&2' ERR
cd "$(dirname "$0")"
if [[ -f .env ]]; then
    set -a
    . ./.env
    set +a
fi
if ! status=$(curl -sS -o /dev/null -w '%{http_code}' \
    -H "CF-Access-Client-Id: ${ACCESS_CLIENT_ID:?set it in .env}" \
    -H "CF-Access-Client-Secret: ${ACCESS_CLIENT_SECRET:?set it in .env}" \
    https://carmen.andexor.net/); then
    echo "FAILED: carmen.andexor.net could not be reached"
    exit 1
fi
echo "${status}"
