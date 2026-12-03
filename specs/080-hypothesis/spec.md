<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Hypothesis for the pure code

**Feature Branch**: `183-hypothesis`

**Created**: 2026-12-03

**Status**: Implemented.

**Input**: Issue #183. Property tests: inputs are generated, and each must keep a rule that always holds.

## Requirements

- **FR-001**: `./test-unit.sh` runs property tests of record cleaning, dates, domains, scoring, CSV import, the handling of outside text, and the reading of model replies (`tests/test_properties.py`). The same inputs are made on every run, and each input that broke a rule once is tried on every run.
- **FR-002**: A date that is computed, by a time zone or by adding months, is held to the years Carmen reads (1000 to 2999), as a typed date is. An approval that would end past them is refused with 400.
- **FR-003**: A website's domain is a plausible host name in lowercase with no empty part, and deriving it from itself gives it again. Every leading `www.` is removed.
- **FR-004**: A CSV file whose first line is empty has no headers and is refused.

## Endpoints

No endpoint is added, and no action changes.
