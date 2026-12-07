<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: The company list takes several values per filter, counts its options, sorts every column, and says why

**Feature Branch**: `231-company-list-several-values-per-filter-counts-per-option-and-the-main-reason-for-a-skip`

**Created**: 2026-12-07

**Status**: Built.

**Input**: Issue #231, for `andexor-carmen-ui` spec 024 (filters and grid). Ed, 2026-12-05 to 2026-12-07: `GET /companies` takes more than one value per filter; every filter option shows how many companies it would match; filters for city with state and for ZIP code; a sort for every column of the table, in both directions, with empty values last; and a quick reason for a Skip and for a Reach out, computed by code from the rubric.

## User Scenarios & Testing

### User Story 1 - I narrow the list and see what each option would give (Priority: P1)

**Acceptance Scenarios**:

1. **Given** leads and prospects,
   **When** the list is read with `stage=LEAD&stage=PROSPECT`,
   **Then** it holds both. With `place=Atlanta, GA` added it holds only those in Atlanta, GA.
2. **Given** the stage `LEAD` is chosen,
   **When** the facets are read with the same filters,
   **Then** every stage has its count as if no stage were chosen, also the ones with 0, and every other filter is counted among the leads only.
3. **Given** a column of the table,
   **When** the list is sorted by it, ascending or descending,
   **Then** the companies with no value for it come last.

### User Story 2 - A Skip and a Reach out say why (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a Reach out,
   **When** the list is read,
   **Then** its `reason` names the strongest need and the Fit answer that supports it: "Do they have a website? No. Can I reach a decision maker? Yes."
2. **Given** a Skip whose Fit is below the limit,
   **When** the list is read,
   **Then** its `reason` is the Fit question that lost the most, with its answer.
3. **Given** a Maybe, a company with no score, or one with no answer that explains it,
   **When** the list is read,
   **Then** its `reason` is null, and the UI shows no line.

## Requirements

### Filters

- **FR-001**: `GET /api/v1/companies` takes these filters, each given once for each value: `stage`, `source`, `recommendation`, `geographic_scale`, `place`, `postal_code`, and `need_service_id`. A company with any value of one filter matches it; the filters together narrow, with `owner_id`, `archived`, and the search `q` as before. A request with one value works as it did.
- **FR-002**: `place` is city with state as one value (one filter for place: Ed, 2026-12-07), as the facets give it: "Atlanta, GA". A company with only a city or only a state has that one. One value, not two filters: a pair of lists (`city`, `state`) cannot say "Atlanta, GA or Portland, OR" without also matching Portland, GA. `postal_code` is compared exactly as stored.
- **FR-015**: `recommendation`, `place`, and `postal_code` can be missing on a company, and each takes one more value, `UNKNOWN`: the companies with no recommendation yet, with neither city nor state, or with no ZIP code (Ed, 2026-12-07). It can be given with other values. The facets list it as the last option of each of the three, with the label "Unknown" and its count, also with 0. A stage and a source are never missing, and a geographic scale has `UNKNOWN` as a code of its own, so the same word means the same thing in every filter.
- **FR-003**: A filter takes at most 20 values in one request; more is refused with 400. The values of one filter are bound as one JSON list, because the database takes at most 100 bound values in a statement and seven filters of 20 with a search would pass that. A unit test counts the bound values: the local database would not refuse them.

### Counts

- **FR-004**: `GET /api/v1/companies/facets` takes the same filters and the search, and answers, for each of the seven filters, its options: `value` (what the filter is given), `label`, and `count`, the number of companies the option would match with every other filter and the search applied. A filter's own values are left out of its own counts, so that its other options show what choosing them would add.
- **FR-005**: The options of `stage`, `source`, `recommendation`, and `geographic_scale` are the active codes of their SRT domains, in their order, also with a count of 0. The options of `need_service_id` are the active services, by their names from the `service` table.
- **FR-006**: The options of `place` and `postal_code` are the values the matching companies have: the ticked ones first, then the ones with the most companies. A ticked value that matches nothing under the other filters is still an option, with 0. Each list is cut at 100 and carries `total`, the number of options there are. Every facet has `items` and `total`.
- **FR-007**: The list and the counts are built by one function (`company_where`), so they cannot disagree.

### Sorts

- **FR-008**: `sort` is one of `name`, `place`, `postal_code`, `stage`, `need`, `fit`, `recommendation`, `next_task`, `last_activity`, and `created`. `order` is `asc` or `desc`. With no `order`: ascending for `name`, `place`, `postal_code`, `stage`, and `next_task`; descending for the others.
- **FR-009**: A company with no value for the sort comes last in either direction. Companies that are equal are in the order of their names.
- **FR-010**: `stage` sorts in the order of its codes (Lead, Prospect, Customer, ...), not of their letters. `recommendation` descending puts Reach out first, then Maybe, then Skip. `next_task` is the due date of the open task that is due first; `last_activity` is the newest timeline entry that is not dated ahead: the same two values the list shows.

### The quick reason

- **FR-011**: Every item of the list has `reason`: one line, or null. It is computed by code when the list is read, from the answers in effect and the weights of the rubric, with no model. Nothing is stored, so a reason never describes an answer that is no longer in effect. One read serves the whole page.
- **FR-012**: The effect of an answer is its weight times the points it lost, or earned. Points say how good an answer is in Fit and in Need alike, and Need is the share not earned (`specs/022-need-direction/spec.md`): a need shows in a `NEED` answer that lost points.
  - `REACH_OUT`: the `NEED` answer that lost the most (the strongest need), then the `FIT` answer that earned the most. Each is left out when there is none.
  - `SKIP`: one answer. For the score that is further below its limit (`score.skip.max_fit`, `score.skip.max_need`; Fit when they are equally far): for Fit, the `FIT` answer that lost the most; for Need, the `NEED` answer that earned the most, the strongest sign that they already have it.
  - `MAYBE`, no recommendation, or no answer with an effect: null.
  - Equal effects: the higher weight, then the order of the questions, then the id.
- **FR-013**: The line is the question as the rubric words it, then the answer: Yes or No, "3 of 5" for a rating, the label of a choice, or the number. Two answers are two sentences.
- **FR-014**: Only the questions in use count: active, and of an active service.

## Endpoints

| Endpoint | Action | Change |
|----------|--------|--------|
| `GET /api/v1/companies` | `READ` | several values per filter; the filters `place` and `postal_code`; the sorts and `order`; `reason` in every item |
| `GET /api/v1/companies/facets` | `READ` | new: the options of every filter with their counts |

## What spec 101 changes later

`specs/101-service-scores/spec.md` (not yet built) gives every company a lead service and scores each service on its own. The reason then reads the answers of the lead service only (its FR-014), and `need_service_id` keeps its meaning. The arithmetic here (`scoring.quick_reason`) is the one that spec describes, and the field has the same name, so that change is which answers are passed in, and not a second reason. Until then the reason reads all the answers of the questions in use.

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| A caller sends 21 values for a filter, or a sort or an order that does not exist | 400, nothing read |
| A value that no company has, or that is no code | It matches nothing: an empty list with `total` 0, and the counts say 0. No error, as for one value today |
| A place or a ZIP code has thousands of values | The facet is cut at 100, ticked ones first, with `total` beside it. The list of companies is paged as before |
| The answers change between the read of the page and the read of the reasons | The two are separate reads. A reason can be one write newer than its row; it is always made from answers that are in effect. The next read agrees |
| A company on the page is deleted between the two reads | Its reason is null |
| A setting of the skip limits is missing or not a number | The fallback in code is used (`scoring.DEFAULT_THRESHOLDS`) |
| The search text is long or holds a pattern character | It is never a `LIKE` pattern, as before; it is bound once for each place it is compared |
| The database is down | The step is logged (`list_companies`, `read_reasons`, `count_codes`, `count_places`) and the standard error shape is answered |
| Many filters with many values | Each filter binds one value, a JSON list of at most 20, so a statement binds about 20 values however many are chosen. The counts are five statements in one batch and two lists in a second |

## Not in this feature

- A search of the area around a city or ZIP code (the issue says not now).
- An option for the companies that need no service: `need_service_id` has no `UNKNOWN`.

## Success Criteria

- **SC-001**: On the preview, the list is read with several values, with every sort in both directions, the facets answer every filter with its counts, and each answer matches the OpenAPI document.
