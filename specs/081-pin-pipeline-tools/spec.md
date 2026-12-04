<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: The pipeline's tools are pinned

**Feature Branch**: `185-pin-pipeline-tools`

**Created**: 2026-12-03

**Status**: Implemented.

**Input**: Issue #185, from a security review: code that runs next to the Cloudflare token could change between two runs without a change to this repo.

## Requirements

- **FR-001**: `wrangler`, `cf`, and `pyright` are named at exact versions in `package.json`, and `package-lock.json` fixes every package under them with its checksum. The lock takes only releases at least a week old.
- **FR-002**: `tools/node.sh` installs them from the lock, lets no package run a script during the install, holds no Cloudflare token, and fails when one of the three is missing. The test, deploy, local run, and preview scripts use these; `npx`, which `pywrangler` starts, finds `wrangler` there and fetches nothing.
- **FR-003**: No script or workflow that the pipeline runs installs a package by name.
- **FR-004**: Every GitHub Action is referenced by commit, and `setup-uv` installs a named version of uv.
- **FR-005**: Dependabot proposes npm updates after a week, as for Python.

## Not changed

The GitHub settings that the same review named (who may approve, the default workflow permissions, and the secrets Dependabot holds) are not part of this change. `install-cf.sh` still installs the newest `cf` for a person's own use.

## Endpoints

No endpoint is added, and no action changes.
