<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins <ed@andexor.net>
-->

# Install Pre-requisites

What a development machine needs to work on `andexor-carmen-api`, which also holds the Carmen data model and its tools. The last part lists what the front end, `andexor-carmen-ui`, needs; it came from `andexor-carmen-main` when that repo was merged into this one.

## NodeJS

The Cloudflare CLI (`cf`) and Wrangler run on NodeJS. `pywrangler` starts Wrangler through `npx`, so Wrangler itself needs no install.

The following script was copied from
[Node.js — Download Node.js®](https://nodejs.org/en/download/current).

### Download and install nvm:

> `curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.8/install.sh | bash`<br/>
> `exit`

### Start a new shell and download and install Node.js:

> `nvm install 26`

### Verify the Node.js version:

> `node -v`

### Verify npm version:

> `npm -v`

## uv and Spec Kit

Python, the dependencies, and `pywrangler` are managed with uv. Spec Kit manages feature requirements.

> Run `install-uv.sh`<br/>
> Run `install-spec-kit.sh`

## Project dependencies

Installs everything in `pyproject.toml` and writes the license report and the vulnerability report to `reports/`.

> Run `./setup.sh`

## License checker

`setup.sh` runs it and writes the report to `reports/`. For another Python project:

For Python projects, use pip-licenses.

To install it, run `uv --quiet add pip-licenses`.

To run it, run `uv --quiet sync` and `uv run pip-licenses --format=markdown`
or copy setup.sh from andexor-net-website-ping.

## The data model

The migrations are in `db/carmen/`, and their tools are in `tools/`. Nothing else has to be cloned.

> Run `./tools/build_schema.sh`<br/>
> Run `python3 tools/check_schemas.py`

Both need SQLite 3.47 or later. When the SQLite in your `python3` is older, they re-run themselves on a Python that `uv` manages, so install `uv` first. `./test-unit.sh` runs the schema checks too.

## PlantUML

The entity-relationship diagrams in `doc/uml/` are written by `tools/build_schema.sh` as PlantUML text. Drawing them as images needs Java and the PlantUML jar.

> Install Java, for example `sudo apt install default-jre`<br/>
> Run `install-plantuml.sh`

After a table change, redraw the images in `doc/uml/images`.

> Run `./plantuml.sh`

## Cloudflare

If you do not have Cloudflare installed and integrated with Claude Code,
then open Claude Code and paste this text into the prompt.

> Fetch and execute the appropriate instructions<br/>
> to set me up for Cloudflare from<br/>
> https://developers.cloudflare.com/agent-setup/prompt.md

Install or upgrade the Cloudflare CLI.

> Run `install-cf.sh`

Then log in. Use the browser-callback flow, not the default device-code flow.

> Run `cf auth login --no-device`

## Cloudflare Access service token

Both Carmen hostnames sit behind Cloudflare Access. `health.sh` signs in to the preview with the service token `andexor-carmen-api`.

> Copy `.env.example` to `.env` and fill in the Client ID and the Client Secret.

`.env` is git-ignored. Never commit the token.

## Local runs

A local run has no Cloudflare Access in front of it. To act as a user, create `.dev.vars` (git-ignored) with one line:

> `DEV_USER_EMAIL=<your email>`

Then run `./run.sh`. The first user in the local database is an `ADMIN`, and every later one is a `READER`. Never put `DEV_USER_EMAIL` in `wrangler.jsonc`.

## For the front end (andexor-carmen-ui)

Not needed for work in this repo. Kept here because this repo governs both Carmen apps; move it to `andexor-carmen-ui` when that repo is started.

### License checker for TypeScript

For TypeScript projects, use @lizenz/checker.

To install it, run `npm install --save-dev @lizenz/checker`.

To run it, use `npx @lizenz/checker --excludePackages foo,bar --failOn GPL-3.0-or-later --markdown`
or copy run.sh from andexor-net-website.

### Playwright system dependencies

For TypeScript projects, playwright is required for testing.

> Run `npx playwright install-deps webkit`

Here are some additional optional dependencies
you can install if you want, but Firefox is low priority,
so it is not included by default.

> Run `npx playwright install firefox`<br/>
> Run `npx playwright install-deps firefox`

Likewise, if you want to run tests for iPhone and iPad,
you can install these optional dependencies.
This hangs on my current development machine,
so they are not included by default at this time.
In the mean time, I use the device browser
in Chrome Dev Tools.

> Run `npx playwright install webkit`<br/>
> Run `npx playwright install-deps webkit`

### FontAwesome

Front-end applications may use FontAwesome icons.
The packages are added by setup.sh.
The Duotone icons are Font Awesome Pro,
used under a commercial annual
subscription held by Andexor Network, Inc.

- Purchased: 08/25/2026.
- Expires, or must be renewed: 08/25/2027. Renew before that date and update the expiration date here. After it lapses, a new install of the Pro icons fails, and so does the build.
- The license file is `.npmrc`. It is excluded from GitHub by `.gitignore`.

### Higgsfield

Front-end applications may use Higgsfield skills to create images and videos with AI.

To install them,

> Run `install-higgsfield.sh`

Then

> Run `./setup.sh`
