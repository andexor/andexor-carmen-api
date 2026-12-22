#!/bin/bash

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

# What does the pipeline do for this commit? Prints two lines for its outputs, and the reasons to stderr
# (specs/142-skip-smoke-for-text/spec.md):
#
#   test=all     the unit tests, then the preview and its smoke test
#   test=units   the unit tests alone: only text changed
#   test=none    nothing: the pull request's check passed on the same files
#   deploy=true  production is migrated and deployed when the tests passed (a push to main alone)
#   deploy=false production already runs this code
#
# Whatever is not known, also a lookup that fails, is test=all and deploy=true.
#
# Usage: ./tools/plan.sh pull_request|push <commit>
#
# Requires: git with the history of main, gh with GH_TOKEN, and GITHUB_REPOSITORY.

set -Eeuo pipefail
trap 'echo "FAILED: $0 stopped at line ${LINENO}" >&2' ERR

EVENT=${1:?name the event}
COMMIT=${2:?name a commit}

answer() {
    printf 'test=%s\ndeploy=%s\n' "$1" "$2"
    exit 0
}

# production_runs: the commit of the newest deployment to production, when that deployment succeeded.
production_runs() {
    local repo="repos/${GITHUB_REPOSITORY:?}" newest state
    newest=$(gh api "${repo}/deployments?environment=production&per_page=1" --jq '.[0] | "\(.id) \(.sha)"') || return 1
    [[ "${newest}" =~ ^[0-9]+\ [0-9a-f]{40}$ ]] || return 1
    state=$(gh api "${repo}/deployments/${newest% *}/statuses?per_page=1" --jq '.[0].state') || return 1
    [[ "${state}" == "success" ]] || return 1
    echo "${newest#* }"
}

cd "$(dirname "$0")/.."
if [[ "${EVENT}" == "pull_request" ]]; then
    # Compared with main, also when the pull request is for another branch, which may become one for main.
    [[ "$(./tools/changed.sh origin/main "${COMMIT}")" == "text" ]] && answer units false
    answer all false
fi

# Compared with what production runs, not with main before the merge: that may have failed to deploy.
if LIVE=$(production_runs) && git merge-base --is-ancestor "${LIVE}" "${COMMIT}"; then
    if [[ "$(./tools/changed.sh "${LIVE}" "${COMMIT}")" == "text" ]]; then
        echo "Production runs this code already: not deployed again." >&2
        answer units false
    fi
else
    echo "What production runs is not known." >&2
fi
[[ "$(./tools/tested.sh "${COMMIT}")" == "tested=true" ]] && answer none true
answer all true
