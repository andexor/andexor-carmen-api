#!/bin/bash

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

# How much testing does the difference between two commits need? Prints one word, and the reason to stderr
# (specs/142-skip-smoke-for-text/spec.md, specs/143-short-smoke-test/spec.md):
#
#   text   Only text differs: files that nothing deploys and that no script of the smoke test reads.
#   short  Only text, the app in src/, and the tests in tests/ differ: the short smoke test is enough.
#   full   Anything else: a migration, the configuration, a dependency, the pipeline, or its scripts.
#
# Both lists are here, and a file on neither is "full", also one of a kind that nobody thought of. So is
# whatever is not known: no difference at all, and a commit that Git does not have.
#
# Usage: ./tools/changed.sh <from> <to>
#
# It compares <to> with the last commit that both have in common, as a pull request does.

set -Eeuo pipefail
trap 'echo "FAILED: $0 stopped at line ${LINENO}" >&2' ERR

FROM=${1:?name the commit to compare with}
TO=${2:?name the commit that changed}

answer() {
    echo "$2" >&2
    echo "$1"
    exit 0
}

cd "$(dirname "$0")/.."
FILES=$(mktemp)
trap 'rm -f "${FILES}"' EXIT
# A renamed file counts under both names.
git diff --name-only --no-renames -z "${FROM}...${TO}" > "${FILES}" || answer full "${FROM} and ${TO} could not be compared: full."
[[ -s "${FILES}" ]] || answer full "No file differs from ${FROM}: full."
FOUND=text
while IFS= read -r -d '' file; do
    case "${file}" in
        specs/* | doc/* | reports/* | .specify/*) ;;
        LICENSE | NOTICE | DCO | prompt.txt) ;;
        src/* | tests/*) FOUND=short ;;
        */*) answer full "${file} is on neither list: full." ;;
        *.md | *.adoc) ;;
        *) answer full "${file} is on neither list: full." ;;
    esac
done < "${FILES}"
answer "${FOUND}" "What differs from ${FROM}: ${FOUND}."
