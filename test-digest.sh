#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins
# Runs the scheduler on the preview now, and sends today's digest at once. Never touches production.
#
# The preview sends real email by itself, as production does (specs/074-prev-like-prod/spec.md). This
# script is for not waiting: it sends today's digest of the preview's data, whatever the day and also
# when one was made today, and does the rest of the hourly run. An agreement that is due to end ends,
# and the proposals job of a one-time one then pays for real models. A company with no score and no
# pipeline mark is researched and scored by itself, with real models, under the cap of a day
# (specs/112-first-scores/spec.md).
#
# Usage:
#   ./test-digest.sh
#
# Requires: curl, jq, and the Cloudflare Access service token in .env (see .env.example).
set -Eeuo pipefail
trap 'echo "FAILED: $0 stopped at line ${LINENO}" >&2' ERR
cd "$(dirname "$0")"
if [[ -f .env ]]; then
    set -a
    . ./.env
    set +a
fi
HOST=$(jq -r '.env.preview.routes[0].pattern' wrangler.jsonc)
BASE="https://${HOST%%/*}/api/v1"
BODY=$(mktemp)
trap 'rm -f "${BODY}"' EXIT
call() {
    local status
    if ! status=$(curl -sS -o "${BODY}" --write-out '%{http_code}' \
        -H "CF-Access-Client-Id: ${ACCESS_CLIENT_ID:?set it in .env}" \
        -H "CF-Access-Client-Secret: ${ACCESS_CLIENT_SECRET:?set it in .env}" "$@"); then
        echo "FAILED: the preview could not be reached"
        exit 1
    fi
    if [[ "${status}" -ge 400 ]]; then
        echo "FAILED: ${!#} returned ${status}: $(cat "${BODY}")"
        exit 1
    fi
}
call -X POST "${BASE}/scheduler/run?digest_now=true"
echo "The run: $(cat "${BODY}")"
# The scheduler answers 200 also when a step failed.
if ! jq -e '.failed == []' "${BODY}" > /dev/null; then
    echo "FAILED: a step of the scheduler run failed; see the Worker log"
    exit 1
fi
call "${BASE}/notifications?limit=5"
echo "The newest notifications:"
jq -r '.items[] | "  \(.created_at)  \(.status)  \(.subject)\(if .error then "  (" + .error + ")" else "" end)"' "${BODY}"
