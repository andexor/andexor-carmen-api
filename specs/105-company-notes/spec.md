<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: A company has notes of its own, apart from the timeline

**Feature Branch**: `240-company-notes-any-number-editable-apart-from-the-timeline`

**Created**: 2026-12-07

**Status**: Built.

**Input**: Issue #240, from `andexor-carmen-ui` spec 025 (FR-003). Ed, 2026-12-06: the company screen has a Notes section of its own. A company has any number of notes; a note can be edited; no note is deleted by a person; notes are not timeline entries.

## User Scenarios & Testing

### User Story 1 - I keep notes on a company and correct them (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a company,
   **When** a person adds a note,
   **Then** it is listed with the company's notes, newest first, and the timeline has no new entry.
2. **Given** a note at version 1,
   **When** a person edits it and names version 1,
   **Then** the note holds the new text at version 2, and the timeline has an entry with the text that was replaced.
3. **Given** two people who read the same note,
   **When** both edit it,
   **Then** the second is answered 409 and nothing of the first edit is lost.

## Requirements

- **FR-001**: The table `company_note` holds a note: `company_id`, `body` (1 to 4000 characters), `version` (from 1, one more with each edit), `created_by` (the author; empty for a service token), `created_at`, and `updated_at`, in ISO 8601. The database holds the length and the version rule.
- **FR-002**: `GET /api/v1/companies/{company_id}/notes` lists the notes of a company, newest first, in pages with `total`. 404 for an unknown company.
- **FR-003**: `POST /api/v1/companies/{company_id}/notes` adds a note from `body`. It writes no timeline entry: a note is not an event.
- **FR-004**: `PATCH /api/v1/notes/{note_id}` replaces the text. The body names `body` and `version`, the version that was read. The edit is written only to that version, in the statement itself; otherwise it is answered 409 and nothing changes. An edit with the text the note already has changes nothing and keeps the version.
- **FR-005**: Any caller who may write may edit any note, as with a timeline entry. The author stays the person who added it.
- **FR-006**: An edit is recorded as every edit is (`specs/018-change-log/spec.md`): the Worker log, then one timeline entry that names the text before and after. So an edit never loses what a note said.
- **FR-007**: No endpoint deletes a note. The notes go with their company when it is deleted.
- **FR-008**: A note is work on a company: the undo of a CSV import keeps a company that has one.
- **FR-009**: The timeline kind `NOTE` is retired (Ed, 2026-12-07: the databases are new and Carmen is not live). The code stays in the SRT as inactive, so the database and the API refuse it for a new entry and for an edit, and an entry that holds it stays readable.
- **FR-010**: A timeline entry names what happened: `POST /api/v1/companies/{company_id}/activities` requires `kind` (`CALL`, `MEETING`, or `EMAIL`) and answers 400 without it. An entry with no kind used to become a `NOTE`. This amends `PRD.md` Part II, where `POST /companies/{id}/activities` says "Nothing but the company is required; kind defaults to `NOTE`", and the list of required fields in section "Master 7": a timeline entry now requires its kind, because the only kind that could stand for "not said" is gone.
- **FR-011**: The message that comes with a lead (`note` of the machine method `create_lead`) is an event and not a person's note: it is written as an automatic timeline entry, "A message came with the lead: ...", which is permanent. It was a `NOTE` entry.

## Endpoints

| Endpoint | Action | Answers |
|----------|--------|---------|
| `GET /api/v1/companies/{company_id}/notes` | `READ` | 200 a page, 404 |
| `POST /api/v1/companies/{company_id}/notes` | `WRITE` | 201 the note, 400, 404 |
| `PATCH /api/v1/notes/{note_id}` | `WRITE` | 200 the note, 400, 404, 409 |
| `POST /api/v1/companies/{company_id}/activities` | `WRITE` | changed: 400 with no `kind`, and for the kind `NOTE` |

## Data model

Migration `0056_company_note`: the table `company_note` and its index, and the code `NOTE` of `ACTIVITY_KIND` made inactive. The default of `activity.kind` is still `NOTE` in the table, which SQLite cannot change without rebuilding it; an entry with no kind is refused by the SRT trigger, and the API asks for the kind.

**No move of earlier notes.** The issue asks for a migration that moves the existing `NOTE` activities into the new table. Both databases were created again on 2026-12-07 (`specs/103-us-jurisdiction/spec.md`): production holds no note, and the preview holds only the smoke test's. So nothing is moved, and no row is deleted by this migration.

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| Two people edit one note at the same moment | The edit is `UPDATE ... WHERE id = ? AND version = ?`. The first moves the version; the second matches no row and is answered 409 with nothing written, also no timeline entry: the entry's guard fails with the edit and the handler reads again |
| An edit is sent twice (a double click) | The second names a version that is gone: 409. When it carries the same text and the new version, nothing changes |
| The company is deleted while a note is added | The note is written by one statement that reads the company itself, so it is answered 404 and nothing is stored. No note exists without a company |
| The text of a note is changed and changed back while an edit is on its way | The entry's guard holds the version too, so the late edit is answered 409 and writes no entry |
| The text is empty, over 4000 characters, or the version is missing | 400, nothing stored. The database refuses the length too |
| An edit replaces a long note by mistake | The timeline entry of the edit holds the text that was replaced |
| A caller still sends a timeline entry with no kind, or with `NOTE` | 400, nothing stored. The database refuses both too |
| The database is down | The step is logged and the standard error shape is answered. An edit and its entry are one batch, so there is no half edit |

## Success Criteria

- **SC-001**: On the preview, a note is added, listed, edited once, refused with a stale version, and its edit is on the timeline with the earlier text.
