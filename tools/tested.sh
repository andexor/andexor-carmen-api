#!/bin/bash

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

# Was this commit of main tested, file for file, by the check of its pull request? Prints "tested=true" or
# "tested=false" for the pipeline, and the reason to stderr (specs/130-faster-ci/spec.md). Whatever is not
# known, also a lookup that fails, is "false": the run on main then tests in full.
#
# It is "true" when all of these hold:
#   1. The commit merges a pull request's branch into main, and the branch held all of main at that moment.
#      The check of the branch then ran on exactly the files that main has now.
#   2. Every pull request of the branch's last commit is for main.
#   3. The merge changed more than text. The check of a pull request that changes text alone runs no smoke
#      test (specs/142-skip-smoke-for-text/spec.md), so it says nothing of the code that main holds.
#   4. The newest CI run of that commit for a pull request succeeded.
#
# Usage: ./tools/tested.sh <commit>
#
# Requires: git with the history of main, gh with GH_TOKEN, and GITHUB_REPOSITORY.

set -Eeuo pipefail
trap 'echo "FAILED: $0 stopped at line ${LINENO}" >&2' ERR

COMMIT=${1:?name a commit}

answer() {
    echo "$2" >&2
    echo "tested=$1"
    exit 0
}

cd "$(dirname "$0")/.."
read -r -a PARENTS <<< "$(git show -s --format=%P "${COMMIT}")"
[[ ${#PARENTS[@]} -eq 2 ]] || answer false "Not a merge of one branch: test in full."
BRANCH=${PARENTS[1]}
git merge-base --is-ancestor "${PARENTS[0]}" "${BRANCH}" || answer false "main had changes that the branch did not hold: test in full."
[[ "$(git rev-parse "${COMMIT}^{tree}")" == "$(git rev-parse "${BRANCH}^{tree}")" ]] || answer false "The merge changed files: test in full."
KIND=$(./tools/changed.sh "${PARENTS[0]}" "${COMMIT}")
[[ "${KIND}" == "short" || "${KIND}" == "full" ]] || answer false "The check of a pull request with text alone ran no smoke test."

REPO="repos/${GITHUB_REPOSITORY:?}"
BASES=$(gh api "${REPO}/commits/${BRANCH}/pulls?per_page=100" --jq '[.[].base.ref] | unique | join(" ")') \
    || answer false "The pull requests of ${BRANCH} could not be read: test in full."
[[ "${BASES}" == "main" ]] || answer false "The pull requests of ${BRANCH} are for '${BASES}', not for main alone: test in full."
RESULT=$(gh api "${REPO}/actions/workflows/ci.yml/runs?head_sha=${BRANCH}&event=pull_request&per_page=100" \
    --jq '.workflow_runs | sort_by(.run_number) | last | "\(.conclusion) \(.html_url)"') \
    || answer false "The CI runs of ${BRANCH} could not be read: test in full."
[[ "${RESULT}" == "success "* ]] || answer false "The newest CI run of ${BRANCH} did not succeed (${RESULT}): test in full."
answer true "The same files passed in ${RESULT#success }: not tested again."
