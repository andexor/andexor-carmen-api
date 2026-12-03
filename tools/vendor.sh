#!/bin/bash

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

# Prepare the packages a deploy sends, at the versions that were tested. pywrangler keeps its own lock
# file and its old pins, so it is made afresh from uv.lock and then compared with it
# (specs/078-audit6-patterns/spec.md). Usage: ./tools/vendor.sh

set -Eeuo pipefail
trap 'echo "FAILED: $0 stopped at line ${LINENO}" >&2' ERR
unset VIRTUAL_ENV

cd "$(dirname "$0")/.."

rm -f pylock.toml
uv export --locked --all-groups --no-emit-project --quiet --format pylock.toml -o pylock.toml > /dev/null
uv run pywrangler sync --force
uv run python tools/check_locks.py
