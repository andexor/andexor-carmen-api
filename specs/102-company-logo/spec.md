<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: A company's logo is the icon of its website, kept in its own bucket

**Feature Branch**: `238-company-logo-fetch-the-website-icon-into-a-separate-r2-bucket`

**Created**: 2026-12-07

**Status**: Built, not yet run on the preview.

**Input**: Issue #238, from `andexor-carmen-ui` spec 025 (FR-002). Ed, 2026-12-06: logos go in their own R2 bucket, separate from documents, with separate buckets for preview and production. The API fetches the icon of a company's website once (check the type and size before storing), stores it under the company id, and serves it from our own host so that a browser never calls a company's site. A company with no icon shows its initials. Ed, 2026-12-07: the fetch is also a call that the UI can make when needed, beside the scheduler's one-time fetch.

## User Scenarios & Testing

### User Story 1 - A company shows the icon of its website (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a company with a website of its own,
   **When** the scheduler has run,
   **Then** `logo_website` holds that website, and `logo_at` holds the time when an icon was stored, or is empty when the site has none.
2. **Given** a company with `logo_at`,
   **When** the UI reads `GET /api/v1/companies/{id}/logo`,
   **Then** the image is answered from Carmen's own host.
3. **Given** a company with no `logo_at`,
   **When** the UI shows it,
   **Then** it shows the initials and does not ask for the logo. The call would be answered 404.
4. **Given** a company whose website is changed,
   **When** the scheduler runs again,
   **Then** the icon of the new website is looked for, once.

### User Story 2 - A person has the icon looked for again (Priority: P2)

**Acceptance Scenarios**:

1. **Given** a company whose site did not answer the first time, or has a new icon,
   **When** the UI calls `POST /api/v1/companies/{id}/logo`,
   **Then** the icon is looked for now, and the answer holds the new `logo_at`.
2. **Given** a company with no website, or with a page on a shared site,
   **When** the call is made,
   **Then** it is answered 409.

## Requirements

- **FR-001**: Logos are objects in the private bucket `LOGOS`, apart from `DOCS`: `andexor-carmen-api-logos-prod` and `andexor-carmen-api-logos-prev`, in the `us` jurisdiction. Every icon that is stored gets a key of its own, `<company id>/<a random id>`, and `company.logo_key` names it. The bucket has no public address.
- **FR-002**: `company.logo_website` is the website whose icon was looked for. A company is due while it has a website, is not archived, and `logo_website` differs from `website`. So "once" is once for each website, and no code that changes a website has to do anything.
- **FR-003**: `company.logo_at` is when the stored icon was stored, and empty when the company has no logo. `company.logo_key` is the key of that icon in the bucket. The three columns are answered with the company and cannot be sent by a caller.
- **FR-004**: The scheduler's step `logo_checks` looks at up to `logo.sites_per_run` due companies in each run (default 10), the newest first, at most `FETCHES_AT_ONCE` at a time. The run's answer counts them in `logos`.
- **FR-005**: The icon is looked for in the home page: the touch icon first, then the page's other icons, then `/favicon.ico`; at most 3 addresses. Only a public web address is asked, also after a redirect. A site whose home page cannot be read gets no logo.
- **FR-006**: An icon is stored only when it is at most `logo.max_bytes` (default 262144) and starts as a PNG, JPEG, GIF, ICO, or WebP image. The type is told from the bytes, never from what the site says, when the icon is stored and again when it is served. An SVG is not taken, because it can hold a script.
- **FR-007**: A page on a shared site (a company with no `domain`) and a website that is not a public address get no logo, and no site is asked.
- **FR-008**: `GET /api/v1/companies/{id}/logo` answers the image with its type, `X-Content-Type-Options: nosniff`, and `Cache-Control: private, max-age=3600`. It answers 404 when the company is unknown or has no logo.
- **FR-009**: `POST /api/v1/companies/{id}/logo` looks for the icon now, whatever was found before, and answers `{"logo_at": ...}`. When no icon is found, the company has no logo afterward. It writes a line in the Worker log and no timeline entry.
- **FR-010**: A logo is no person's work: storing it does not change `updated_at`, and an undo of an import still deletes the company. When a company is deleted, its logo is deleted after it.

## Endpoints

| Endpoint | Action | Answers |
|----------|--------|---------|
| `GET /api/v1/companies/{company_id}/logo` | `READ` | 200 the image, 404 |
| `POST /api/v1/companies/{company_id}/logo` | `WRITE` | 200 `{"logo_at": "..."}` or `{"logo_at": null}`, 404, 409 |

## For the UI

- Show `<img src="/api/v1/companies/{id}/logo">` only when the company's `logo_at` is set; otherwise show the initials. To get past the browser's cache after a change, add `?v=<logo_at>` to the address.
- "Look for the logo again" is `POST /api/v1/companies/{id}/logo`, with no body. It can take up to about 40 seconds on a slow site. 409 means the company has no website of its own, or its website was changed while the call ran.

## Data model

Migration `0053_company_logo`: the columns `company.logo_website`, `company.logo_at`, and `company.logo_key`, and the settings `logo.max_bytes` and `logo.sites_per_run`. It only adds, so the code that is running keeps working.

## Configuration and manual steps

`wrangler.jsonc` binds `LOGOS` in both environments. `preview-create.sh` and `preview-delete.sh` now handle every preview bucket. The two buckets exist, in the `us` jurisdiction as every store is (`specs/103-us-jurisdiction/spec.md`); their bindings name it.

## How this breaks

| What goes wrong | What happens |
|-----------------|--------------|
| Two scheduler runs look at one company at the same moment | Each stores its icon under a key of its own. The mark is written with `logo_website IS NOT` the website in its own statement, so the first one wins; the second changes nothing and deletes only what it stored itself |
| A person's `POST` and a scheduler run, or two `POST`s, at the same moment | Each stores under its own key; the row names the one recorded last, whose object was written before the row named it. Each deletes only the key the row named when it read, or its own when it lost. So the row never names an object that is gone or that belongs to another website |
| The website is changed between the read and the write | The mark holds `website IS` the one looked at, so nothing is recorded and the new object is deleted: the logo that is served stays as it was, the company is still due, and the next run looks at the new website. `POST` answers 409 |
| A run stops after the object is stored and before the mark | The company is still due; the next run stores a new object. The first one stays in the bucket and cannot be reached |
| A company is deleted while its icon is being fetched, or the delete of an object fails | The object stays in the bucket under the company's id and cannot be reached: a logo is served only by the key a row names. The failure is logged with the key |
| The bucket refuses the object | Logged with the company's id; nothing is recorded, and the company stays due. While the bucket is down, the newest due companies are tried again each hour and older ones wait behind them |
| The site is down, slow, or answers something that is not an image | No logo, recorded once. Each address has 10 seconds. A person can ask again with `POST` |
| The icon is huge, or states no length | It is read as a stream and dropped at `logo.max_bytes`; it is never held whole |
| The site's page names an icon at a private or numeric address | Not asked: only a public web address is, also after a redirect |
| The object is missing or is no image although the row names a logo | 404, and the step `fetch_logo` is logged with the key. The UI shows the initials |
| A new website has no icon and the earlier one had | The row is changed first, then the earlier object is deleted |
| `POST` finds nothing because the site did not answer | The earlier logo is gone. The next `POST` brings it back |
| The database is down | The step is logged and the standard error shape is answered; the scheduler names `logo_checks` in `failed` and runs its other steps, and deletes what it had stored |

## Open points for Ed

- The smoke test asks one real site, `www.mozilla.org`, for its icon, up to three times, and only until that icon is stored on the preview: the company "Logo test" is used again by every run. Without it the route that serves a logo would have no successful call.
- A new company waits for the next hourly run for its logo, unless the UI calls `POST` after it creates a company or changes a website.
- PR #242 (service scores) will also need a migration. Whichever is merged second takes the next number.
- The home page of a site is read whole when it states no length (an older shortcut in `pages.fetch_page`, used by research too). The icon itself is read as a bounded stream. Bounding the page read is its own change.

## Success Criteria

- **SC-001**: On the preview, a company at a `.example` name is recorded with no logo, and the logo of the test company is answered as an image.
