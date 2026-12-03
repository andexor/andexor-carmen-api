#!/bin/bash

# Copied from https://github.com/astral-sh/uv

set -Eeuo pipefail
trap 'echo "FAILED: $0 stopped at line ${LINENO}" >&2' ERR

curl -LsSf https://astral.sh/uv/install.sh | sh
