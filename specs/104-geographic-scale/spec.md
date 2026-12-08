<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: The geographic scale of a company, found by research

**Feature Branch**: `239-geographic-scale-of-a-company-found-by-research`

**Created**: 2026-12-07

**Status**: Built. The prompt change is tried with a real model on the preview after the check of the pull request.

**Input**: Issue #239, from `andexor-carmen-ui` spec 027 (FR-013) and spec 024 (FR-004). Ed, 2026-12-06: Geographic Scale is a field of the company, not part of any score: LOCAL, REGIONAL, NATIONAL, INTERNATIONAL, or UNKNOWN. Research sets it from the website and listings; thin evidence gives UNKNOWN, never a guess. A person can change it, and research never replaces a value a person changed. It is a filter of the company list.

## User Scenarios & Testing

### User Story 1 - Research says how far a company's customers reach (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a company whose research run is applied and found the scale,
   **When** the company is read,
   **Then** `geographic_scale` holds the code, and the timeline says that research found it.
2. **Given** research that found too little,
   **When** the run is applied,
   **Then** the scale stays as it was; a new company stays `UNKNOWN`.
3. **Given** a person changed the scale,
   **When** a later research run says otherwise,
   **Then** the person's value stays. The run's fact is still stored with the company's facts.
4. **Given** the company list,
   **When** it is read with `geographic_scale=LOCAL`,
   **Then** it holds only companies with that scale.

## Requirements

- **FR-001**: `company.geographic_scale` holds a code of the new SRT domain `GEOGRAPHIC_SCALE`: `LOCAL`, `REGIONAL`, `NATIONAL`, `INTERNATIONAL`, `UNKNOWN`. It is never empty; the default is `UNKNOWN`. The database refuses any other value. It is no required field: a caller need not send it.
- **FR-002**: The scale is in no score. No rubric question reads it, and a scoring model is not given it.
- **FR-003**: Research finds it as the fact `geographic_scale` (a new well-known key of the type `CODE`). The research prompts ask for the evidence: service-area pages, the number and spread of locations, shipping, languages, a store locator, and listings. The wording of the key, which the fact-extraction prompt reads, says to leave the key out when the evidence is thin. So thin evidence is no fact, as everywhere in Carmen, and the field stays `UNKNOWN`.
- **FR-004**: The trigger `company_geographic_scale_fact` sets the field when a fact of automation with that key is stored (research, a service, an import): to the newest such fact, by the same order that decides which fact is current, that names one of the four scales. A value that is no scale changes nothing. The rule is in the database, so every writer of facts keeps it and none carries code for it.
- **FR-005**: The trigger writes one timeline entry when the field changes: "The geographic scale of this company has changed from X to Y, found by research." It is written by the same trigger under the same condition as the change. A fact from a CSV import sets the field with no entry: the import is its own record, and its undo deletes only a company with no entry.
- **FR-006**: A person sets the scale with the company's create and edit (`POST` and `PATCH /api/v1/companies`). `company.geographic_scale_by_person` is then 1, and the trigger changes nothing for that company from then on, also when the person chose `UNKNOWN`, and also when they named the value the company already has ("do not guess"): that writes the mark and one timeline entry, "... was confirmed as X. Research no longer changes it.", once. The edit is recorded as every edit of a company is. The mark cannot be sent by a caller.
- **FR-007**: A fact with that key that a person entered (`MANUAL`) does not move the field: a person changes the scale on the company itself.
- **FR-008**: `GET /api/v1/companies` takes `geographic_scale=<code>` and answers the field in every item, as `GET /api/v1/companies/{id}` does. This is also the data of the grid.
- **FR-009**: The stub's research names `LOCAL`, so the pipeline proves the path with no paid model.

## Endpoints

No new endpoint.

| Endpoint | Action | Change |
|----------|--------|--------|
| `GET /api/v1/companies` | `READ` | the filter `geographic_scale`; the fields `geographic_scale` and `geographic_scale_by_person` in every item |
| `GET /api/v1/companies/{company_id}` | `READ` | the two fields |
| `POST /api/v1/companies`, `PATCH /api/v1/companies/{company_id}` | `WRITE` | the body field `geographic_scale`; an unknown code is refused with 400 |
| `GET /api/v1/srt` | `READ` | the codes of the domain `GEOGRAPHIC_SCALE` with their labels, among all codes, for the UI's buttons and filter |

## The rubric question

The issue asks to remove the rubric question "Do they sell to local customers?" and to keep its stored answers as history. The seeded rubric holds no such question, in any migration: it came from a mock-up of the UI (Ed, 2026-12-07). So there is nothing to remove and no answer to keep. The nearest question is "Is the business in metro Atlanta?" (Fit, weight 3). It is a different question, about where the business is and not where its customers are, and `specs/101-service-scores/spec.md` already decides it (`scored` 0). This feature does not touch it.

## Data model

Migration `0054_geographic_scale`: the SRT domain, the columns `company.geographic_scale` and `company.geographic_scale_by_person`, the key `geographic_scale` in `enrichment_key`, and the trigger. It only adds, so the code that is running keeps working.

Migration `0055_geographic_scale_wording`: the wording of the key that a model reads. The first real run gave no scale for a company that says it serves "businesses in all geographies", because the first wording read as if only a list of customer locations were evidence. What the business says about whom and where it serves is evidence too.

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| A person changes the scale while a research run is being applied | The trigger reads the mark in its own statement. Whichever is written first, the person's value is what stays: before it, research's value is replaced by the edit; after it, the trigger changes nothing |
| Two research runs are applied at the same moment | Each fact is stored, and the field follows the newest by `observed_at`, whichever was written last. A run that finishes late does not replace a newer finding |
| A model names something that is no scale, or says UNKNOWN | The fact extraction drops "unknown" as it does for every key; any other word is stored as a fact and changes nothing in the field |
| A model guesses on thin evidence | It is told not to, twice. A wrong scale is corrected by a person, and then stays |
| A person names the value the company already has | It is theirs from then on. The entry and the mark are written only while the scale is still the one that was read; when research changed it in between, the edit is read again and is then a change |
| A person deletes or edits the research fact `geographic_scale` | The field keeps its value: the trigger acts when a fact is stored, not when one goes. Research is not accepted for a key whose fact a person deleted, so the field then stays until a person sets it on the company, which is where the scale is corrected |
| A caller sends an unknown code | 400, nothing stored. The database refuses it too |
| The trigger fails | The insert of the fact fails with it, in the same batch as the apply, which is recorded as failed as any failed apply is. No fact is stored without its effect |
| A company from a CSV import with the scale as a fact column | The field is set and no entry is written, so the undo of the import still deletes the company |

## Decided by Ed, 2026-12-07

- **The rubric question** "Do they sell to local customers?" came from a mock-up of the UI and is ignored: nothing is removed from the rubric.
- **The meaning of each code** is as the SRT descriptions and the key's wording say: LOCAL is one city or metro area; REGIONAL is several metro areas, one state, or a few neighboring states; NATIONAL is across one country; INTERNATIONAL is more than one country.
- **No way back to research.** Once a person named the scale, no call hands it back to automation.

## Success Criteria

- **SC-001**: On the preview, a stub research run sets `LOCAL`, the list filter finds the company, and a person's change is marked.
- **SC-002**: A real research run on the preview gives a scale, or leaves the key out, for a real site, with the evidence in the fact's notes.
