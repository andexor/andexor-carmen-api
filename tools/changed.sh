#!/bin/bash

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

# Is the difference between two commits text alone? Prints "text" or "code", and the reason to stderr
# (specs/142-skip-smoke-for-text/spec.md).
#
# Text is a file that is listed here: nothing deploys it, and no script of the smoke test reads it. Every
# other file is code, also one of a kind that nobody thought of. So a prompt (src/prompts/*.md), an email
# template, a migration, and a lock file are code. Whatever is not known is "code" too: no difference at
# all, and a commit that Git does not have.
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
git diff --name-only --no-renames -z "${FROM}...${TO}" > "${FILES}" || answer code "${FROM} and ${TO} could not be compared: code."
[[ -s "${FILES}" ]] || answer code "No file differs from ${FROM}: code."
while IFS= read -r -d '' file; do
    case "${file}" in
        specs/* | doc/* | reports/* | .specify/*) ;;
        LICENSE | NOTICE | DCO | prompt.txt) ;;
        */*) answer code "${file} is not on the list of text: code." ;;
        *.md | *.adoc) ;;
        *) answer code "${file} is not on the list of text: code." ;;
    esac
done < "${FILES}"
answer text "Only text differs from ${FROM}."
