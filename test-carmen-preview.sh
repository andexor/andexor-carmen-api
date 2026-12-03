#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins
# Prints the HTTP status that the preview answers to the Cloudflare Access service token.
#
# Usage:
#   ./test-carmen-preview.sh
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
    https://carmen-preview.andexor.net/); then
    echo "FAILED: carmen-preview.andexor.net could not be reached"
    exit 1
fi
echo "${status}"
