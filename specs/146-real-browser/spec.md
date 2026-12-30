<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Pages are read after their scripts ran

**Created**: 2026-12-23

**Status**: Built.

**Input**: Issue #436. Ed, 2026-12-22: Google runs the JavaScript of a page before it judges it, "Can we do that too?" `src/pages.py` read the HTML that the server sends and ran no script, so a site that a script builds looked empty to a model that cannot search. The home page of splatterdash.com had 1 word of visible text with its scripts off, and 174 with them on.

## Decisions (Ed, 2026-12-22)

1. The home page is opened once in a real browser, Cloudflare Browser Run, set to a phone's width.
2. That one visit also serves the question about phones (issue #435), which is built after this and not here.
3. It is built after the upgrade to Sonnet 5.6 and before #435.

## Requirements

- **FR-001**: The home page is read in two ways at once: plainly, as before, and with `quickAction("content", ...)` of the binding `BROWSER`, 390 CSS pixels wide, as a phone. The plain reading shows whether the site needs its scripts, and is there when the browser fails.
- **FR-002**: The browser's reading is used, except when (`pages.better`):
    - the browser gave no page, or the site answered it with a status other than 200;
    - it ended at an address that `pages.site_url` refuses;
    - it has less than half the words of the plain reading (a check for robots);
    - it ended on another host than the plain reading, which has at least 100 words. A separate site for phones is not the site whose other pages are read.
- **FR-003**: When the plain home page has under 100 words (`pages.LITTLE_TEXT`), or cannot be read, the other pages are opened in the browser too. Each one that the browser cannot read is read plainly. Otherwise the other pages are read plainly, as before.
- **FR-004**: One visit takes at most 25 seconds, and all visits of a run at most 75 (`pages.BROWSER_SECONDS`), a quarter of the run's time. A page that is still loading after 15 seconds is read as it is then. The pages are opened one at a time.
- **FR-005**: The timeline entry of the run says which pages the browser could not read and why, in words that are safe to show. The detail goes to the Worker log. A home page that neither way could read fails the run with both reasons.
- **FR-006**: Each visit writes `carmen_browser_visit` to the Worker log: the address asked for, the one it ended at, the time, and how wide the page is laid out (390 when it adapts to a phone, 1024 on splatterdash.com). The browser writes the width and the address on the page itself, because Browser Run does not report a redirect that a script made. A site that allows no inline script has no width.
- **FR-007**: The text of a cookie notice is left out of every page: an element whose id, class, or label speaks of cookies or consent and whose text speaks of cookies and of a choice about them. An element that holds a heading of the first level, or the page's header, navigation, main part, article, or footer is no notice, so a page is never lost to a class name, and neither are the cookies of a bakery.
- **FR-008**: The browser names itself `research-fetcher`, as the plain reader does, and Browser Run marks every request as a bot's. A site that refuses it is not tricked.
- **FR-009**: Images, video, and fonts are not loaded.
- **FR-010**: The binding is in both environments. No key is needed.
- **FR-011**: The smoke test opens no site in the browser. For a domain that starts with `browser-`, the stub gives Browser Run a page of its own, which a script fills, and the short smoke test reads that text in the stub's dossier.

## Not changed

- A model that searches the web reads no page through Carmen.
- The check of the sites that research found (`src/found_sites.py`), the logos, and the uptime checks read plainly.

## Cost

10 browser hours a month are included in the paid Workers plan, then $0.09 an hour. A visit took 2 to 7 seconds on four sites, so the included hours hold over 5,000 home pages a month. A run that uses all of its 75 seconds costs under $0.002 beyond them. It is not counted in the daily AI budget.

## How does this break?

| Question | Answer |
| --- | --- |
| Browser Run is down, or refuses because of its limits | Every page is read plainly, as before, and the timeline says so. |
| A site keeps loading without end | It is read as it is after 15 seconds. |
| A script leads the browser to an address inside a network | The browser runs at Cloudflare, not in a network of ours, and nothing of such a page is used. |
| A page writes the mark itself | It changes a number in the log, or an address that is checked like any other. |
| A page says something to the model | What a script wrote is outside text like the rest, between the `pages` tags. |

## Endpoints

No endpoint is added, and no action changes.

## Checked

On 2026-12-23, against Cloudflare Browser Run with the request that Carmen sends: splatterdash.com 175 words and 1024 pixels wide, andexor.net 926 words and 390, jjsbarber.com 1,052 and 390, bravoroof.com 2,792 and 658. The real runs on the preview are added when they are made.
