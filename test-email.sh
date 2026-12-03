#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins
# Sends one test message straight through Cloudflare Email Sending, without Carmen. It is a real
# email. To see the email that Carmen itself makes, use test-digest.sh.
#
# Usage:
#   ./test-email.sh
#
# Requires: curl, jq, and EMAIL_TEST_ACCOUNT_ID, EMAIL_TEST_API_TOKEN, and EMAIL_TEST_TO in .env (see
# .env.example). The names are not CLOUDFLARE_*: wrangler reads those from .env and would deploy with
# this token. The sender is production's EMAIL_FROM in wrangler.jsonc.
set -Eeuo pipefail
trap 'echo "FAILED: $0 stopped at line ${LINENO}" >&2' ERR
cd "$(dirname "$0")"
if [[ -f .env ]]; then
    set -a
    . ./.env
    set +a
fi
: "${EMAIL_TEST_ACCOUNT_ID:?set it in .env}"
: "${EMAIL_TEST_API_TOKEN:?set it in .env}"
: "${EMAIL_TEST_TO:?set it in .env}"
if ! FROM=$(jq -er '.vars.EMAIL_FROM | capture("<(?<address>[^>]+)>").address' wrangler.jsonc); then
    echo "FAILED: no sender address was found in EMAIL_FROM in wrangler.jsonc"
    exit 1
fi
MESSAGE=$(jq -n --arg to "${EMAIL_TEST_TO}" --arg from "${FROM}" \
    '{to: $to, from: $from, subject: "TEST", html: "<h1>Welcome!</h1><p>TEST</p>", text: "TEST"}')
BODY=$(mktemp)
trap 'rm -f "${BODY}"' EXIT
if ! status=$(curl -sS -o "${BODY}" --write-out '%{http_code}' \
    "https://api.cloudflare.com/client/v4/accounts/${EMAIL_TEST_ACCOUNT_ID}/email/sending/send" \
    --header "Authorization: Bearer ${EMAIL_TEST_API_TOKEN}" \
    --header "Content-Type: application/json" \
    --data "${MESSAGE}"); then
    echo "FAILED: Cloudflare could not be reached"
    exit 1
fi
if [[ "${status}" -ge 400 ]]; then
    echo "FAILED: the send returned ${status}: $(cat "${BODY}")"
    exit 1
fi
cat "${BODY}"
echo
