<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: A value starts no line of its own in an email

**Feature Branch**: `189-email-one-line`

**Created**: 2026-12-03

**Status**: Implemented.

**Input**: Issue #189, from the security review. A company name, a title, a model's rationale, a fact, or an error text with a line break could forge a list item or a section of an email.

## Requirements

- **FR-001**: Every value put into an email template is put on one line, in the subject and in the body.
- **FR-002**: Only text that Carmen lays out line by line (the lists of the digest, the proposals, the runs, the companies of a failed rescoring, and the note of a proposals email) holds more than one line, and each of its lines holds no line break.
- **FR-003**: A subject is one line, also with its prefix and what is added around it.
- **FR-004**: A property test puts generated text into every place of every email and checks that the number of lines does not change.

## Endpoints

No endpoint is added, and no action changes.
