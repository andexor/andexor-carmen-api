#!/bin/bash

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

# Creates the shared preview environment's data, so a preview never touches production data:
#
#   1. The preview D1 database named in env.preview of wrangler.jsonc, if it is missing.
#   2. Its id, written into env.preview of wrangler.jsonc.
#   3. Every pending migration in db/carmen, applied to it.
#   4. The preview R2 buckets named in env.preview (documents, logos), each if it is missing.
#   5. The preview queue for AI runs named in env.preview, if it is missing.
#
# The preview Worker and its route (carmen-preview.andexor.net/api/*) are created by the deploy
# in deploy-prev.sh. The DNS record, the Cloudflare Access application, and the service token
# are made by hand once (MANUAL-TASKS.md) and are not touched here.
#
# Safe to run again: every step checks what already exists. Undo it with preview-delete.sh.
#
# Usage: ./preview-create.sh
#
# Requires: cf (logged in), jq, python3. wrangler.jsonc must be plain JSON, with no comments.

# Do not run this script unless you are sure you really need it.
# Since this has already been run once,
# it remains here for reference only.
# Remove these two lines to run it.
echo "This script is disabled, so nothing was done. Read its header."
exit 0

set -Eeuo pipefail
trap 'echo "FAILED: $0 stopped at line ${LINENO}" >&2' ERR
# Say where and why the script stops: under pipefail a command that fails inside a pipe ends it with no word.

cd "$(dirname "$0")"
./tools/node.sh
PATH="${PWD}/node_modules/.bin:${PATH}" # cf at the version of package-lock.json

WRANGLER_FILE=wrangler.jsonc

case "${1:-}" in
    "") ;;
    -h|--help) sed -n '/^# Usage/,/^# Requires/p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "error: unknown argument $1" >&2; exit 1 ;;
esac

for tool in cf jq python3; do
    command -v "${tool}" > /dev/null || { echo "error: ${tool} is not installed" >&2; exit 1; }
done

jq -e . "${WRANGLER_FILE}" > /dev/null 2>&1 || {
    echo "error: ${WRANGLER_FILE} is not plain JSON (comments are not supported by this script)" >&2
    exit 1
}

PROD_DB_ID=$(jq -r '.d1_databases[0].database_id' "${WRANGLER_FILE}")
PREVIEW_DB_NAME=$(jq -r '.env.preview.d1_databases[0].database_name // empty' "${WRANGLER_FILE}")

if [[ -z "${PREVIEW_DB_NAME}" ]]; then
    echo "error: no env.preview.d1_databases entry in ${WRANGLER_FILE}" >&2
    exit 1
fi

# All data is stored in the United States (constitution, principle XII). A jurisdiction is set when a
# store is created and cannot be changed afterward.
JURISDICTION=us

# 1. Find or create the preview database.
DB_FOUND=$(cf d1 list --name "${PREVIEW_DB_NAME}" 2> /dev/null \
    | jq -c --arg n "${PREVIEW_DB_NAME}" '[.[] | select(.name == $n)][0] // empty')
DB_ID=$(jq -r '.uuid // empty' <<< "${DB_FOUND:-{\}}")

if [[ -z "${DB_ID}" ]]; then
    echo "Creating D1 database ${PREVIEW_DB_NAME} in the jurisdiction ${JURISDICTION}"
    DB_ID=$(cf d1 create --name "${PREVIEW_DB_NAME}" --jurisdiction "${JURISDICTION}" 2> /dev/null | jq -r '.uuid')
elif [[ "$(jq -r '.jurisdiction // empty' <<< "${DB_FOUND}")" != "${JURISDICTION}" ]]; then
    echo "error: the database ${PREVIEW_DB_NAME} exists outside the jurisdiction ${JURISDICTION}; delete it with preview-delete.sh first" >&2
    exit 1
else
    echo "D1 database ${PREVIEW_DB_NAME} already exists"
fi

if [[ -z "${DB_ID}" || "${DB_ID}" == "null" ]]; then
    echo "error: could not determine the id of ${PREVIEW_DB_NAME}" >&2
    exit 1
fi

# Never let the preview environment point at production data.
if [[ "${DB_ID}" == "${PROD_DB_ID}" ]]; then
    echo "error: the preview database id matches the production database id" >&2
    exit 1
fi

# The preview buckets (documents, logos). A preview must never share a bucket with production.
PROD_BUCKETS=$(jq -r '.r2_buckets[]?.bucket_name' "${WRANGLER_FILE}")
for PREVIEW_BUCKET in $(jq -r '.env.preview.r2_buckets[]?.bucket_name' "${WRANGLER_FILE}"); do
    if grep -qxF "${PREVIEW_BUCKET}" <<< "${PROD_BUCKETS}"; then
        echo "error: the preview bucket ${PREVIEW_BUCKET} is also a production bucket" >&2
        exit 1
    fi
    # The binding must name the jurisdiction too, or the Worker looks for the bucket outside it.
    if [[ "$(jq -r --arg n "${PREVIEW_BUCKET}" '.env.preview.r2_buckets[] | select(.bucket_name == $n) | .jurisdiction // empty' "${WRANGLER_FILE}")" != "${JURISDICTION}" ]]; then
        echo "error: the binding of ${PREVIEW_BUCKET} in ${WRANGLER_FILE} does not name the jurisdiction ${JURISDICTION}" >&2
        exit 1
    fi
    if cf r2 buckets list --cf-r2-jurisdiction "${JURISDICTION}" 2> /dev/null | sed -n '/^{/,$p' \
        | jq -e --arg n "${PREVIEW_BUCKET}" '.buckets[] | select(.name == $n)' > /dev/null; then
        echo "R2 bucket ${PREVIEW_BUCKET} already exists"
    else
        echo "Creating R2 bucket ${PREVIEW_BUCKET} in the jurisdiction ${JURISDICTION}"
        cf r2 buckets create --name "${PREVIEW_BUCKET}" --cf-r2-jurisdiction "${JURISDICTION}" > /dev/null
    fi
done

# The preview queue for AI runs. A preview must never share a queue with production.
PREVIEW_QUEUE=$(jq -r '.env.preview.queues.producers[0].queue // empty' "${WRANGLER_FILE}")
PROD_QUEUE=$(jq -r '.queues.producers[0].queue // empty' "${WRANGLER_FILE}")
if [[ -n "${PREVIEW_QUEUE}" ]]; then
    if [[ "${PREVIEW_QUEUE}" == "${PROD_QUEUE}" ]]; then
        echo "error: the preview queue name matches the production queue name" >&2
        exit 1
    fi
    if cf queues list 2> /dev/null | sed -n '/^\[/,$p' \
        | jq -e --arg n "${PREVIEW_QUEUE}" '.[] | select(.queue_name == $n)' > /dev/null; then
        echo "Queue ${PREVIEW_QUEUE} already exists"
    else
        echo "Creating queue ${PREVIEW_QUEUE}"
        cf queues create --queue-name "${PREVIEW_QUEUE}" > /dev/null
    fi
fi

# 2. Write the id into the config.
if [[ "$(jq -r '.env.preview.d1_databases[0].database_id' "${WRANGLER_FILE}")" == "${DB_ID}" ]]; then
    echo "${WRANGLER_FILE} already has the preview database id"
else
    NEW_CONFIG=$(jq --indent 4 --arg id "${DB_ID}" '.env.preview.d1_databases[0].database_id = $id' "${WRANGLER_FILE}")
    echo "${NEW_CONFIG}" > "${WRANGLER_FILE}"
    echo "Wrote the preview database id to ${WRANGLER_FILE}. Commit it."
fi

# 3. Apply the migrations. The runner reads schema_migration, so this is repeatable.
python3 tools/migrate.py prev

echo
echo "Preview environment is ready."
echo "  database: ${PREVIEW_DB_NAME} (${DB_ID})"
echo "Deploy and test the preview with: ./deploy-prev.sh"
echo "Remove everything with: ./preview-delete.sh"
