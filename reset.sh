#!/bin/bash

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

# Resets Carmen's data: deletes both D1 databases (production and preview) and creates them again,
# empty, in the us jurisdiction, then empties every R2 bucket in place. The databases and buckets
# are the ones wrangler.jsonc names, and the new database ids are written back into wrangler.jsonc.
#
# HIGHLY DESTRUCTIVE: every row and every stored file of production and the preview is gone.
# Run it only when Ed decided a reset (as for migrations 0084 and 0086). It is kept with mode 644,
# so it is run on purpose: bash reset.sh
#
# After it: commit the changed wrangler.jsonc, or carry the new ids in the pull request that needs
# the reset. The next pipeline run migrates each new database from the migrations alone.

# Sourced (". reset.sh"), an exit would close the terminal and take every message with it.
if [[ "${BASH_SOURCE[0]}" != "$0" ]]; then
    echo "error: run it as: bash reset.sh" >&2
    return 1
fi

set -Eeuo pipefail
trap 'echo "FAILED: $0 stopped at line ${LINENO}" >&2' ERR
cd "$(dirname "$0")"

# Everything the script and cf print goes to the screen and to a log file that stays (git-ignored).
LOG="${PWD}/reset-$(date -u +%Y%m%dT%H%M%SZ).log"
exec > >(tee -a "${LOG}") 2>&1
# A terminal that closes when the script ends keeps its last messages on screen until Enter.
finish() {
    local status=$?
    echo "Exit status ${status}. Everything above is also in ${LOG}"
    if [[ -t 0 ]]; then read -r -p "Press Enter to close: " _ || true; fi
}
trap finish EXIT

./tools/node.sh
PATH="${PWD}/node_modules/.bin:${PATH}" # cf at the version of package-lock.json
for tool in cf jq; do
    command -v "${tool}" > /dev/null || { echo "error: ${tool} is not installed" >&2; exit 1; }
done

CONFIG=wrangler.jsonc
JURISDICTION=us

# What wrangler.jsonc binds, in both environments: "name id" for each database, a name for each bucket.
DATABASES=$(jq -r '[.d1_databases[]?, .env.preview.d1_databases[]?] | .[] | "\(.database_name) \(.database_id)"' "${CONFIG}")
BUCKETS=$(jq -r '[.r2_buckets[]?, .env.preview.r2_buckets[]?] | .[].bucket_name' "${CONFIG}")
[[ -n "${DATABASES}" && -n "${BUCKETS}" ]] || { echo "error: ${CONFIG} names no database or no bucket" >&2; exit 1; }

echo "This deletes every row and every file of Carmen, in production and in the preview:"
while read -r name id; do echo "  database ${name} (${id})"; done <<< "${DATABASES}"
while read -r bucket; do echo "  bucket   ${bucket} (emptied, kept)"; done <<< "${BUCKETS}"
read -r -p "Type RESET to go on: " answer
[[ "${answer}" == "RESET" ]] || { echo "Nothing was changed."; exit 1; }

# A cf command never reads the list that its loop reads (< /dev/null), so every one that would ask
# for confirmation carries --force: with no terminal to answer, it fails instead.
# Each database is deleted, made again under its name, and its new id replaces the old one in wrangler.jsonc.
while read -r name id; do
    cf d1 delete "${id}" --force < /dev/null
    new=$(cf d1 create --name "${name}" --jurisdiction "${JURISDICTION}" < /dev/null | jq -r '.uuid // empty')
    [[ -n "${new}" ]] || { echo "error: ${name} was deleted but not created again; create it and put its id in ${CONFIG}" >&2; exit 1; }
    sed "s/${id}/${new}/g" "${CONFIG}" > "${CONFIG}.new"
    mv "${CONFIG}.new" "${CONFIG}"
    echo "${name}: ${id} -> ${new}"
done <<< "${DATABASES}"

# The buckets are emptied in place, so they stay in the jurisdiction.
while read -r bucket; do
    cf r2 buckets jobs create "${bucket}" --cf-r2-jurisdiction "${JURISDICTION}" --body '{"jobType":"prefixDelete","prefix":""}' --force < /dev/null
done <<< "${BUCKETS}"

# The databases as Cloudflare has them now, and the ids wrangler.jsonc names.
while read -r name id; do
    cf d1 list --name "${name}" < /dev/null | jq -r --arg n "${name}" '.[] | select(.name == $n) | "\(.name) \(.uuid) \(.jurisdiction)"'
done <<< "${DATABASES}"
jq -r '[.d1_databases[]?, .env.preview.d1_databases[]?] | .[] | "\(.database_name) \(.database_id) (wrangler.jsonc)"' "${CONFIG}"
