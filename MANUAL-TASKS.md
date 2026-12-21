<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins <ed@andexor.net>
-->

# Manual tasks

Setup steps that a person must do on a platform such as Cloudflare, GitHub, or Google, and cannot be scripted. Each step is listed here until it is done. Mark a step `[x]` with the date when it is finished. The steps shared by the Carmen family (DNS, Cloudflare Access, the service token, Secrets Store, email) came from `andexor-carmen-main` when it was merged into this repo; they are done.

## This machine

- [X] Copy `.env.example` to `.env` and fill in the Client ID and Client Secret of the Cloudflare Access service token `andexor-carmen-api`. `health.sh`, `deploy-prev.sh`, and `deploy-prod.sh` need it.
- [X] For local runs, create `.dev.vars` with the line `DEV_USER_EMAIL=<your email>` (see `setup.md`).

## Email (decision Q5)

Cloudflare Email Sending, through the `send_email` binding, to Ed only in version 1. Q5 is closed: the digest reached the inbox from the running Worker, on the preview and, confirmed on 2026-11-27, in production. Adding the `send_email` binding and sending a real digest is tracked under "Later, in the running app" below.

- [x] Sending domain: `carmen.andexor.net` (2026-11-19). The records are on `cf-bounce.carmen.andexor.net` (MX, SPF), `cf-bounce._domainkey.carmen.andexor.net` (DKIM), and `_dmarc.carmen.andexor.net`. The root MX, SPF, and DMARC records belong to Google Workspace and are unchanged.
- [x] `ed@andexor.net` verified as a destination address (2026-11-19).
- [x] Test email sent with the REST API (2026-11-19). SPF, DKIM (domain `carmen.andexor.net`), and DMARC all pass.
- [X] Get test mail out of the spam folder. Authentication passes, so this is a sender reputation matter. A Gmail filter that only applies a label was created (2026-11-19); send another test to see whether it lands in the inbox. If not, add `carmen@carmen.andexor.net` to Contacts, or add the address or domain to the approved senders list in the Google Workspace admin console (Gmail, Spam, Phishing, and Malware).
- [X] Optional: add `rua=mailto:dmarc@andexor.net` to the `_dmarc.carmen.andexor.net` record to receive reports.
- [X] After the proxied `AAAA carmen` record is added (see Cloudflare below), send another test to confirm email still works.

Online DNS scanners that look only at `carmen.andexor.net` report no SPF, DKIM, or MX. That is expected: the records are on the `cf-bounce` name and use the selector `cf-bounce`.

## Cloudflare

- [X] DNS: proxied `AAAA carmen` and proxied `AAAA carmen-preview`, each with content `100::`.
- [x] Zero Trust organization created (on or before 2026-11-17, the date of its first service token): team name `andexor`, team domain `andexor.cloudflareaccess.com`. Identity providers: Cloudflare and One-time PIN. Specified in `specs/002-cloudflare-access/spec.md` (issue #8).
- [x] (2026-11-21) Cloudflare Access: one application for `carmen.andexor.net` and one for `carmen-preview.andexor.net`, each with the hostname only and no path (this covers `/` and `/api/*`), with an allow-list of email addresses.
- [x] (2026-11-21) Application Audience (AUD) tag of each Access application (Zero Trust, Access controls, Applications, Edit, Additional settings). The api repo needs them with the team domain `andexor.cloudflareaccess.com`. They are identifiers, not secrets, and they change only if an application is deleted and recreated.
  - Production (`Carmen`): `17fc8e216219c7456af6fce2bb529e0c99df04b37eb244317d5ac662c2aa451c`
  - Preview (`Carmen preview`): `8154464c2b9aa058e7457872b661ce7b80996e8437f1b7e3fe678ab5068c0429`
- [x] (2026-11-21) Cloudflare Access service token `andexor-carmen-api` for CI, with a Service Auth policy on the preview application only, so the smoke test can sign in to the preview. Tested: production refuses it (403), and preview lets it through (522 until the Worker is deployed). Duration one year (8760h); it expires 2027-11-17. Cloudflare renews it in place (same Client ID and Secret), so GitHub secrets do not change on renewal.
- [x] (2026-11-21) Notifications: add an "Expiring Access Service Token" alert (dash.cloudflare.com, Notifications, Add), so Cloudflare emails a week before `andexor-carmen-api` expires.
- [x] (2026-11-21) Cloudflare Account API token for each repo, added to that repo's GitHub Actions and Dependabot secrets. GitHub secrets verified 2026-11-21 in api and ui (`CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`, `ACCESS_CLIENT_ID`, `ACCESS_CLIENT_SECRET`, in both Actions and Dependabot). The Cloudflare token list was not checked.
- [x] (2026-11-21) Secrets Store: `carmen-claude-api-key` (Claude Console key). Verified in `default_secrets_store`: scope Workers only, status active.
- [x] (2026-11-21) Secrets Store: `carmen-typesafe-api-key` (the TypeSafe Console production key; a copy in GitHub secrets is not visible to the Worker). Verified in `default_secrets_store`: scope Workers only, status active. No separate preview key is stored: `wrangler.jsonc` binds the Claude and TypeSafe keys in the preview as in production. Still to do in the api repo: enable the Jev model in Settings.
- [x] (2026-11-21) Budget alert (account-wide; Cloudflare has no Workers AI-only alert, and spending limits cover only Workers and Durable Objects): the auto-created "Default budget alert" is enabled. The threshold was not checked; change it under Manage Account, Billing, Billable Usage.
- [X] Enable R2 on the account (dash.cloudflare.com, R2 Object Storage). Checked 2026-11-22: the API answers "Please enable R2 through the Cloudflare Dashboard", so no bucket can be created yet. Needed before feature 008 (agreements and documents).
- [X] Check the permissions of this repo's Account API token (Manage account, Account API tokens). It needs Workers Scripts Edit, Workers Routes Edit on the `andexor.net` zone, D1 Edit, Workers R2 Storage Edit, Workers AI Read, Account Secrets Store Edit, and Queues Edit if discovery task D2 chooses a queue. The token is in GitHub secrets, and its permissions were never checked.
- [X] Only when a page at another origin must call the preview API from a browser (for example the UI running on your machine): in Zero Trust, Access, Applications, open the application for `carmen-preview.andexor.net`, and under the Cross-Origin Resource Sharing (CORS) settings turn on "Bypass options requests to origin". A browser sends its preflight request with no sign-in, so without this Cloudflare Access answers it and the API never sees it. Then list that origin in `ALLOWED_ORIGINS` under `env.preview` in `wrangler.jsonc`. Not needed for the deployed UI, which is served from the same hostname as the API.
- [X] Check that this repo's Account API token (the one the pipeline uses) can deploy a Worker bound to Secrets Store: it needs the Secrets Store permission (read is enough). Feature 010 binds `CLAUDE_API_KEY` in both environments. If the check `Preview and smoke test` fails at the deploy step with a Secrets Store error, add the permission to the token.

- [X] (2026-12-07) Optional, a second layer against cross-site requests (`specs/071-audit-quality-fixes/spec.md`): the SameSite attribute of the Access cookie is Lax on `carmen` and `carmen-preview`. The API already refuses a write from another site's page, so nothing waited for this. Cloudflare warns against Strict, which can cause a sign-in loop. The setting moved in the dashboard; for each application:
    1. Go to Zero Trust, then Access controls, then Applications.
    1. Find the application and select Edit.
    1. Select Advanced settings and scroll down to Cookie settings.
    1. Set SameSite Attribute to Lax.
    1. Select Save, then sign in once on that hostname.

## GitHub

- [x] (2026-11-24) Default-branch ruleset with the required check `Preview and smoke test`, after the workflow has run once. Verified with the GitHub API: `andexor-default-ruleset` is active on the default branch and requires that check.
- [x] (found active 2026-11-22) Default-branch ruleset `andexor-default-ruleset` with the required check `Preview and smoke test`.

## First sign-in

The first user in an empty database becomes the `ADMIN`. Only you are on the Cloudflare Access allow-list, so only you can be first, but do it before adding anyone else.

- [X] After feature 001 is deployed, open `https://carmen.andexor.net/api/v1/me` and check that it shows your email and `"role": "ADMIN"`.
- [X] Do the same at `https://carmen-preview.andexor.net/api/v1/me`.

## Google PageSpeed Insights key

Nothing to do in Carmen. Decided on 2026-11-27: Andexor Grass Spider (AGS) holds the key and makes the measurement, so Carmen gets no key and no binding. Ed created the key on 2026-11-27 for AGS. See `NOTES.md`, under "Decisions to revisit".

- [ ] Tell Claude when AGS can measure PageSpeed. Carmen's side (the request to AGS) is specified then.
- [ ] Tell Claude when AGS can use CrUX.

## Company logos (issue #238, `specs/102-company-logo/spec.md`)

- [x] (2026-12-07) The private buckets `andexor-carmen-api-logos-prev` and `andexor-carmen-api-logos-prod` exist, empty, in the `us` jurisdiction (issue #245). They were created with `cf r2 buckets create --name <name> --cf-r2-jurisdiction us`, before the first deploy that names them: a Worker cannot be deployed with a binding to a bucket that does not exist.

## Later, in the running app

- [X] Apply the migration that sets `ai.research.max_pages` to 16 (`specs/019-research-max-pages/spec.md`). Applied to the preview and production on 2026-11-24.
- [X] Merge the pull request for that migration in `andexor-carmen-main` (#23), unchanged: it is already applied.
- [X] After feature 012 (TypeSafe adapter): enable the Jev model. Done by the migration `0005_enable_jev` in `andexor-carmen-main`, applied to the preview and production on 2026-11-24, so no manual step is needed.
- [X] Merge the pull request for that migration in `andexor-carmen-main` (#25), unchanged: it is already applied. Merged on 2026-11-24.
- [X] Merge the migration pull requests in `andexor-carmen-main`: #27, #29, #31, and #33. Merged on 2026-11-24.
- [X] Apply the four migrations (`0006` to `0009`) to production. Applied on 2026-11-24; the preview and production are both at schema version 9. Production held no companies and no answers at the time.
- [X] Recompute the stored scores in production. Not needed: production held no companies and no answers when the Need direction changed (checked on 2026-11-24).
- [X] Feature 015 (scheduler and notifications): confirm that the test alert sent from the preview on 2026-11-24, "Renewal: Test agreement from the Carmen preview", reached the inbox.
- [X] After the first morning in production with something to report, confirm that the digest reached the inbox. That closes master question Q5.
- [X] After the first one-time agreement is completed in production, confirm that the proposals email reached the inbox and that its research is from that day (`specs/025-service-proposals/spec.md`).
- [X] 2026-11-26: the name is in the setting `digest.recipient` in both databases, set by the migration `0018_recipient_name` in `andexor-carmen-main` (`specs/028-email-names/spec.md`).

## A service token for production

Nothing to do. Decided on 2026-11-27: Andexor Grass Spider (AGS) will be a Worker and will call Carmen over a Service Binding, as the Contact Us service does. A Service Binding needs no token, so production keeps one Access policy, Allow, and admits no service token. If a caller that is not a Worker ever needs production, the steps are in `specs/014-machine-methods/spec.md`, under Manual steps: a token for that caller and a Service Auth policy that includes only it. `SERVICE_TOKENS_ARE_ADMIN` is never set for production.

## The merge of andexor-carmen-main

Decided on 2026-11-30 (`specs/070-merge-main-repo/spec.md`): this repo now holds everything `andexor-carmen-main` held. That repo was not changed by the merge.

- [X] Archive `andexor-carmen-main` on GitHub (Settings, Danger Zone, Archive this repository), so it stays readable for its history and its pull requests and nobody commits to it by mistake. Do it after the pull request of this merge is merged and its pipeline has passed.
- [X] Remove the local clone of `andexor-carmen-main`, or keep it only for reading: no script here uses it any more.
- [X] When `andexor-carmen-ui` is started, copy `.specify/memory/constitution.md` from this repo into it, unchanged.

## A clean start for run rules and properties (Part 0 of specs 125 and 126)

From 2026-12-21 a reset is one script: `bash reset.sh` (it asks you to type RESET, then writes the new database ids into `wrangler.jsonc`).

Decided by Ed on 2026-12-19: before the run rules and properties are built, both databases are built again from the migrations alone, with no test data, as on 2026-12-07 (`specs/103-us-jurisdiction/spec.md`). This is the one exception to `specs/030-keep-preview-data/spec.md`.

- [X] (2026-12-19) Delete the databases `andexor-carmen-api-prev` and `andexor-carmen-api-prod` and create them again, empty, in the `us` jurisdiction (`cf d1 delete <id>`, `cf d1 create --name <name> --jurisdiction us`). Their new ids are in `wrangler.jsonc`; the pull request that put them there migrated the preview database in its check and production when it merged.
- [X] (2026-12-19) Empty the four buckets in place, so they stay in the `us` jurisdiction: `cf r2 buckets jobs create <bucket> --cf-r2-jurisdiction us --body '{"jobType":"prefixDelete","prefix":""}'`.

## A clean start for the renamed kinds of a property (Part 2e-1 of spec 126)

Decided by Ed on 2026-12-20: migration `0084` makes `property` again with no rows, so both databases are built again from the migrations alone first, as in Part 0. Migration `0084` stops a database that still holds a property.

- [X] (2026-12-20) Delete the databases `andexor-carmen-api-prev` and `andexor-carmen-api-prod` and create them again, empty, in the `us` jurisdiction (`cf d1 delete <id>`, `cf d1 create --name <name> --jurisdiction us`). Their new ids are in `wrangler.jsonc` from the pull request of Part 2e-1, which migrates the preview database in its check and production when it merges.
- [X] (2026-12-20) Empty the four buckets in place, so they stay in the `us` jurisdiction: `cf r2 buckets jobs create <bucket> --cf-r2-jurisdiction us --body '{"jobType":"prefixDelete","prefix":""}'`.

## A clean start for Part 3 of spec 126

Decided by Ed on 2026-12-21: migration `0086` makes every table under a company again (every company has a primary property, and `company_id` leaves the 8 tables that name their property), so both databases are built again from the migrations alone first, as in Part 2e-1. Migration `0086` stops a database that still holds a company.

- [x] Delete the databases `andexor-carmen-api-prev` and `andexor-carmen-api-prod` and create them again, empty, in the `us` jurisdiction (`cf d1 delete <id> --force`, `cf d1 create --name <name> --jurisdiction us`). Their new ids go in `wrangler.jsonc` with the pull request of Part 3, which migrates the preview database in its check and production when it merges. Done 2026-12-21 with `bash reset.sh`.
- [x] Empty the four buckets in place, so they stay in the `us` jurisdiction: `cf r2 buckets jobs create <bucket> --cf-r2-jurisdiction us --body '{"jobType":"prefixDelete","prefix":""}'`. Done 2026-12-21 with `bash reset.sh`.

## Launch Plan

- [ ] Build the UI and do initial testing.
- [ ] Rotate the Cloudflare secrets that are in .env
- [ ] Remove all test data from both databases.
- [ ] Run a soft launch, check a sample of real results and make any adjustments.
- [ ] Decide which data to remove and which to keep.
- [ ] Launch for real.
