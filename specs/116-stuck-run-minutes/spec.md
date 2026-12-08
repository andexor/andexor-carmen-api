<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: A stuck AI run is stopped after 30 minutes

**Created**: 2026-12-08

**Status**: Built (#313).

**Input**: Ed: 60 minutes is too long to show a dead run as in progress.

## Requirements

- **FR-001**: The setting `ai.run.stuck_minutes` and its fallback in code are 30 (`specs/058-audit2-stuck-runs/spec.md`). A value that a person set to something else stays. The floor of 20 minutes stays, and no endpoint changes.
