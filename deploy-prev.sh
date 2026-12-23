#!/bin/bash

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

# Runs the schema checks, the type check, and the unit tests, migrates the preview database, deploys
# the preview Worker, and smoke tests it through Cloudflare Access. Stops at the first failure.
# Never touches production.
#
# Usage: ./deploy-prev.sh [--short] [--tested]
#
#   --short   The short smoke test: one pass through each part that only the deployed Worker has, in place of
#             the full one (specs/143-short-smoke-test/spec.md).
#   --tested  The unit tests passed on these files a moment ago, so they are not run again. The pipeline
#             gives it: there they are a job of their own (specs/142-skip-smoke-for-text/spec.md).
#
# Requires: uv, cf (logged in), python3, and what health.sh requires.

set -Eeuo pipefail
trap 'echo "FAILED: $0 stopped at line ${LINENO}" >&2' ERR
# A terminal may point VIRTUAL_ENV at another environment (an editor does that with .venv-workers).
# uv uses this project's .venv either way and only warns, so the variable is cleared to keep the output quiet.
unset VIRTUAL_ENV

cd "$(dirname "$0")"

TESTED=""
SHORT=""
for option in "$@"; do
    case "${option}" in
        --tested) TESTED=yes ;;
        --short) SHORT=yes ;;
        *) echo "error: unknown option ${option}" >&2; exit 1 ;;
    esac
done

if [[ -z "${TESTED}" ]]; then
    echo "Unit tests..."
    ./test-unit.sh
fi

echo "Applying migrations to the preview database..."
python3 tools/migrate.py prev

echo "Deploying the preview..."
./tools/vendor.sh
DEPLOY_LOG=$(mktemp)
uv run pywrangler deploy --env preview 2>&1 | tee "${DEPLOY_LOG}"
VERSION=$(sed -n 's/.*Current Version ID: *\([0-9a-f-]\{36\}\).*/\1/p' "${DEPLOY_LOG}" | tail -1)
rm -f "${DEPLOY_LOG}"
if [[ -z "${VERSION}" ]]; then
    echo "FAILED: the deploy did not say which version it deployed" >&2
    exit 1
fi

# The previous version can still answer for a while. The smoke test starts only when the new one does.
echo "Health check: waiting for version ${VERSION}..."
./health.sh preview 180 "${VERSION}"

# Smoke test. Each feature adds its calls here.
if [[ -f .env ]]; then
    set -a
    . ./.env
    set +a
fi
HOST=$(jq -r '.env.preview.routes[0].pattern' wrangler.jsonc)
BASE="https://${HOST%%/*}/api/v1"
BODY=$(mktemp)
HEAD=$(mktemp)
FILE=$(mktemp)
# Every call and its answer, and the specification the Worker serves: compared at the end.
CALLS=$(mktemp)
SPEC=$(mktemp)
# A run that stops halfway puts back the settings it changed (specs/057-audit2-remaining/spec.md), so
# the next run does not take a changed value for the original. MINC and ROWS are set where they are read.
restore() {
    local body='{"rescore.auto":"ON"'
    [[ -n "${MINC:-}" ]] && body+=",\"score.min_confidence\":\"${MINC}\""
    [[ -n "${ROWS:-}" ]] && body+=",\"import.max_rows\":\"${ROWS}\""
    # The stub model that a run switched on is switched off, as in production.
    if [[ -n "${STUB:-}" ]]; then
        curl -sS --fail -o /dev/null -X PATCH -H 'Content-Type: application/json' -H "CF-Access-Client-Id: ${ACCESS_CLIENT_ID}" \
            -H "CF-Access-Client-Secret: ${ACCESS_CLIENT_SECRET}" -d '{"active":false}' "${BASE}/ai/models/${STUB}" \
            || echo "The stub model could not be switched off on the preview."
    fi
    curl -sS --fail -o /dev/null -X PATCH -H 'Content-Type: application/json' -H "CF-Access-Client-Id: ${ACCESS_CLIENT_ID}" \
        -H "CF-Access-Client-Secret: ${ACCESS_CLIENT_SECRET}" -d "${body}}" "${BASE}/settings" \
        || echo "The settings could not be put back: check score.min_confidence, import.max_rows, and rescore.auto on the preview."
}
trap 'code=$?; [[ ${code} -ne 0 && -n "${BASE:-}" ]] && restore; rm -f "${BODY}" "${HEAD}" "${FILE}" "${CALLS}" "${SPEC}"' EXIT

# A TLS handshake that fails (curl exit 35) sent nothing, so the call is made again, also when it
# writes. Seen from the pipeline during a network problem at one Cloudflare data center. Every other
# failure stands (specs/078-audit6-patterns/spec.md).
curl() {
    local out code try
    for try in 1 2 3 4; do
        code=0
        out=$(command curl "$@") || code=$?
        ((code == 35 && try < 4)) || break
        echo "the TLS handshake failed, so nothing was sent: try $((try + 1))" >&2
    done
    printf '%s' "${out}"
    return "${code}"
}

# expect <status> <text the body must contain, or '' for any body> <curl arguments, the URL last>
expect() {
    local want=$1 text=$2 status
    shift 2
    status=$(curl -sS -o "${BODY}" -D "${HEAD}" --write-out '%{http_code}' \
        -H "CF-Access-Client-Id: ${ACCESS_CLIENT_ID}" \
        -H "CF-Access-Client-Secret: ${ACCESS_CLIENT_SECRET}" "$@")
    if [[ "${status}" != "${want}" ]] || { [[ -n "${text}" ]] && ! grep -q "${text}" "${BODY}"; }; then
        # To stderr: many calls send their output to /dev/null, and a failure must still be read.
        echo "FAILED: curl $* returned ${status}, expected ${want} with ${text}" >&2
        cat "${BODY}" >&2
        echo >&2
        exit 1
    fi
    record "${status}" "$@"
    echo "ok: ${status} ${!#}"
}

# record <status> <curl arguments>: keep the call and its answer as one JSON line, for the contract check.
record() {
    local status=$1 method="" data="" url=${!#}
    shift
    while [[ $# -gt 1 ]]; do
        case "$1" in
            -X) method=$2; shift ;;
            -d) data=$2; shift ;;
            --data-binary) data="(file)"; shift ;;
        esac
        shift
    done
    [[ -n "${method}" ]] || method=$([[ -n "${data}" ]] && echo POST || echo GET)
    jq -cn --arg method "${method}" --arg url "${url}" --arg status "${status}" --arg data "${data}" --rawfile body "${BODY}" \
        '{method: $method, url: $url, status: ($status | tonumber), request: $data, response: $body}' >> "${CALLS}"
}

# What more than one step needs.
JSON=(-H "Content-Type: application/json")
# Every record a run makes stays on the preview (specs/030-keep-preview-data/spec.md), so each run has a tag of its
# own in its names and websites, and the data of earlier runs is never in its way.
RUN="${RANDOM}${RANDOM}"
# A wait for queued work makes this many checks, 2 seconds apart: 600 seconds. The platform has
# delivered a message 158 seconds late (specs/099-smoke-queue-wait/spec.md). A check that finds the
# work done ends the wait at once, so a long limit costs a passing run nothing.
QUEUE_CHECKS=300
# The rescoring runs on the queue (specs/051-rescore-on-queue/spec.md): an answer shows the request,
# and the queue clears it soon after. A recompute is queued too (specs/052-recompute-on-queue/spec.md).
rescored() {
    for attempt in $(seq "${QUEUE_CHECKS}"); do
        expect 200 '"key":"rescore.requested"' "${BASE}/settings" > /dev/null
        [[ "$(jq -r '.items[] | select(.key == "rescore.requested") | .value' "${BODY}")" == "" ]] && break
        sleep 2
    done
    expect 200 '"key":"rescore.requested","value":""' "${BASE}/settings" > /dev/null
    echo "ok: the queue rescored after ${attempt} checks"
}
# document <company id> [more of the query]: a file goes to R2 and comes back as it was.
document() {
    printf 'smoke document\n' > "${FILE}"
    expect 201 '"size_bytes":15' -X POST -H "Content-Type: text/plain" --data-binary "@${FILE}" \
        "${BASE}/companies/$1/documents?file_name=smoke.txt${2:-}"
    DOCUMENT=$(jq -r '.id' "${BODY}")
    if [[ "$(jq -r '.sha256' "${BODY}")" != "$(sha256sum < "${FILE}" | cut -d' ' -f1)" ]]; then
        echo "FAILED: the stored checksum is not the file's checksum"
        exit 1
    fi
    expect 200 'smoke document' "${BASE}/documents/${DOCUMENT}/content"
    if ! grep -qi '^content-disposition: attachment; filename="smoke.txt"' "${HEAD}" || ! grep -qi '^content-type: text/plain' "${HEAD}"; then
        echo "FAILED: the download does not carry the file's name and type"
        exit 1
    fi
}
# stub_on: enable the stub model, whose id is then in STUB. It is switched off again, as it is in production.
stub_on() {
    expect 200 '"provider":"STUB"' "${BASE}/ai/models?can_research=true"
    STUB=$(jq -r '[.items[] | select(.provider == "STUB")][0].id' "${BODY}")
    expect 200 '"active":1' -X PATCH "${JSON[@]}" -d '{"active":true}' "${BASE}/ai/models/${STUB}"
}
stub_off() {
    expect 200 '"active":0' -X PATCH "${JSON[@]}" -d '{"active":false}' "${BASE}/ai/models/${STUB}"
}

echo "Smoke test..."
# The short smoke test (specs/143-short-smoke-test/spec.md): one pass through each part that only the deployed Worker
# has. The full one starts with it, so it is never the first to run a change of its own steps. What a handler answers
# is the job of the unit tests, and of the full smoke test below.
# Cloudflare Access, the caller, and the specification.
expect 200 '"role":"ADMIN"' "${BASE}/me"
ROOT_URL="${BASE%/v1}"
expect 200 '"openapi":"3.1' "${ROOT_URL}/openapi.json"
cp "${BODY}" "${SPEC}"
# With no credentials, Cloudflare Access answers before the Worker does, and never with the document.
for path in openapi.json docs; do
    if ! bare=$(curl -sS -o "${BODY}" --write-out '%{http_code}' "${ROOT_URL}/${path}"); then
        echo "FAILED: ${ROOT_URL}/${path} could not be reached"
        exit 1
    fi
    if [[ "${bare}" == "200" ]] || grep -q '"openapi"\|swagger-ui' "${BODY}"; then
        echo "FAILED: ${ROOT_URL}/${path} answered ${bare} to a request with no credentials"
        exit 1
    fi
    echo "ok: ${bare} ${ROOT_URL}/${path} with no credentials"
done
expect 403 '"error":"FORBIDDEN"' -X POST -H "Origin: https://evil.example" "${BASE}/rubric/recompute"
# D1: a batch, its triggers, a unique index, a foreign key, and a search.
expect 201 "\"domain\":\"short-${RUN}.invalid\"" -X POST "${JSON[@]}" \
    -d "{\"pipeline_test\":true,\"name\":\"Short ${RUN}\",\"website\":\"https://short-${RUN}.invalid\"}" "${BASE}/companies"
ID=$(jq -r '.id' "${BODY}")
expect 409 "\"company_id\":\"${ID}\"" -X POST "${JSON[@]}" -d "{\"pipeline_test\":true,\"website\":\"short-${RUN}.invalid\"}" "${BASE}/companies"
expect 400 '"error":"BAD_REQUEST"' -X PATCH "${JSON[@]}" -d '{"owner_id":"no-such-user"}' "${BASE}/companies/${ID}"
expect 200 '"city":"Atlanta"' -X PATCH "${JSON[@]}" -d '{"city":"Atlanta"}' "${BASE}/companies/${ID}"
expect 200 '"total":1' "${BASE}/companies?q=short-${RUN}.invalid"
# R2.
document "${ID}"
# The queue, twice: a research run with its scoring run, and a rescoring of every company.
stub_on
# Carmen researches and scores a new company by itself. For a domain that starts with "browser-" the stub also has
# Cloudflare Browser Run open a page of the stub's own, which a script fills (specs/146-real-browser/spec.md).
expect 201 '"pipeline_test":1' -X POST "${JSON[@]}" \
    -d "{\"pipeline_test\":true,\"pipeline_auto_run\":true,\"name\":\"First score ${RUN}\",\"website\":\"https://www.browser-${RUN}.example\"}" "${BASE}/companies"
FIRST=$(jq -r '.id' "${BODY}")
for attempt in $(seq "${QUEUE_CHECKS}"); do
    expect 200 '"items"' "${BASE}/companies/${FIRST}/runs" > /dev/null
    [[ "$(jq -r '[.items[] | select(.kind == "SCORING" and (.applied_at != null or .status == "FAILED"))] | length' "${BODY}")" == "1" ]] && break
    sleep 2
done
if [[ "$(jq -c '[.total, ([.items[] | select(.kind == "RESEARCH") | [.status, .run_trigger, .provider, .requested_by, .property_id != null]]), ([.items[] | select(.kind == "SCORING") | [.status, .run_trigger, .auto_apply, .applied_at != null]])]' "${BODY}")" != '[2,[["SUCCEEDED","FIRST_SCORE","STUB",null,true]],[["SUCCEEDED","FIRST_SCORE",1,true]]]' ]]; then
    echo "FAILED: the first score of company ${FIRST} should be one stub research run and its scoring run, applied: $(cat "${BODY}")"
    exit 1
fi
expect 200 '"scored_at":"2' "${BASE}/companies/${FIRST}"
expect 200 "by itself, because the property browser-${RUN}.example has no score" "${BASE}/companies/${FIRST}/activities?kind=SYSTEM"
echo "ok: a property with no score was researched and scored by itself, with the stub, after ${attempt} checks"
expect 200 '"items"' "${BASE}/companies/${FIRST}/runs"
expect 200 'The browser shows: Made by a script.' "${BASE}/runs/$(jq -r '[.items[] | select(.kind == "RESEARCH")][0].id' "${BODY}")"
stub_off
expect 202 '"companies":[1-9]' -X POST "${BASE}/rubric/recompute"
rescored
expect 200 '"top_leads":' "${BASE}/today"
# The date is in the configured time zone, which proves the tzdata package works inside the Worker.
ZONE=$(jq -r '.time_zone' "${BODY}")
if [[ "${ZONE}" == "UTC" || "$(jq -r '.date' "${BODY}")" != "$(TZ=${ZONE} date +%F)" ]]; then
    echo "FAILED: /today date $(jq -r '.date' "${BODY}") is not today in ${ZONE}"
    exit 1
fi
echo "ok: today is $(jq -r '.date' "${BODY}") in ${ZONE}"
expect 200 '"failed":\[\]' -X POST "${BASE}/scheduler/run?pipeline=true"
if [[ -n "${SHORT}" ]]; then
    uv run python tools/contract_check.py "${SPEC}" "${CALLS}" --some
    exit 0
fi

echo "Full smoke test..."
# The service token is a machine caller: ADMIN on the preview, and it has no app_user row.
expect 200 '"role":"ADMIN"' "${BASE}/me"
expect 200 '"machine":true' "${BASE}/me"
# View preferences (specs/098-user-preferences/spec.md): a change is merged into what is stored.
PREF="${RANDOM}${RANDOM}"
expect 200 '"kept":"yes"' -X PATCH -H 'Content-Type: application/json' -d '{"kept":"yes","gone":"yes"}' "${BASE}/me/preferences/smoke"
expect 200 '"settings":{"kept":"yes","run":"' -X PATCH -H 'Content-Type: application/json' -d "{\"gone\":null,\"run\":\"${PREF}\"}" "${BASE}/me/preferences/smoke"
expect 200 "\"run\":\"${PREF}\"" "${BASE}/me/preferences"
expect 400 '"error":"BAD_REQUEST"' -X PATCH -H 'Content-Type: application/json' -d '{}' "${BASE}/me/preferences/Not%20A%20View"
expect 404 '"error":"NOT_FOUND"' "${BASE}/no-such-path"
# The users (specs/085-list-users/spec.md).
expect 200 '"items":\[' "${BASE}/users"

# The contract (specs/031-openapi/spec.md): the generated OpenAPI specification and the Swagger UI,
# behind Cloudflare Access like every other path.
expect 200 '"openapi":"3.1' "${ROOT_URL}/openapi.json"
if [[ "$(jq -r '[.info.title, .info.version, (.paths | has("/api/v1/companies")), (.paths | has("/api/openapi.json"))] | @csv' "${BODY}")" != "\"$(jq -r '.name' wrangler.jsonc)\",\"$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml)\",true,false" ]]; then
    echo "FAILED: the specification should carry the app's name and version and list the app's routes: $(jq -c '.info' "${BODY}")"
    exit 1
fi
echo "ok: the specification carries the app's name and version and lists the routes"
expect 200 '"ok":true' "${BASE}/health"
expect 200 'swagger-ui' "${ROOT_URL}/docs"
expect 404 '"error":"NOT_FOUND"' "${ROOT_URL}/redoc"

# No delete endpoint is called, here or anywhere below (specs/030-keep-preview-data/spec.md):
# every record a run makes stays on the preview, to be looked at. So each run has a tag of its own in its names and
# websites, and the data of earlier runs is never in its way.
# Companies and contacts (specs/002-companies-and-contacts/spec.md).
expect 200 '"domain":"PROPERTY_STAGE"' "${BASE}/srt"
expect 200 '"items":\[\]' "${BASE}/companies?q=smoke-${RUN}.invalid"
# Longer than a LIKE pattern may be on D1 (specs/071-audit-quality-fixes/spec.md).
expect 200 '"items":\[\]' "${BASE}/companies?q=a-search-that-is-far-longer-than-fifty-bytes-${RUN}.invalid"
expect 201 "\"domain\":\"smoke-${RUN}.invalid\"" -X POST "${JSON[@]}" \
    -d "{\"pipeline_test\":true,\"name\":\"Smoke Test ${RUN}\",\"website\":\"https://www.Smoke-${RUN}.invalid/about\"}" "${BASE}/companies"
ID=$(jq -r '.id' "${BODY}")
# A second company with the same domain is refused, and the answer names the first.
expect 409 "\"company_id\":\"${ID}\"" -X POST "${JSON[@]}" -d "{\"pipeline_test\":true,\"website\":\"smoke-${RUN}.invalid\"}" "${BASE}/companies"
# Deals (specs/007-deals/spec.md). The first deal moves the lead to PROSPECT by itself.
expect 201 "\"name\":\"Smoke Test ${RUN} deal\"" -X POST "${JSON[@]}" \
    -d "{\"company_id\":\"${ID}\",\"service_ids\":[\"web-development\"]}" "${BASE}/deals"
DEAL=$(jq -r '.id' "${BODY}")
expect 200 '"stage":"PROSPECT"' "${BASE}/companies/${ID}"
# A stage can always be set by hand.
expect 200 '"stage":"CUSTOMER"' -X PATCH "${JSON[@]}" -d '{"stage":"CUSTOMER","stage_change_reason":"Smoke reason"}' "${BASE}/companies/${ID}"
jq -e '.stage_change_source == null and .stage_changed_by == null and .stage_change_reason == null' "${BODY}" > /dev/null \
    || { echo "FAILED: the answer of a stage change still holds the hand-off to the stage history" >&2; exit 1; }
# The database keeps every change of a stage (specs/111-stage-history/spec.md): the creation of the company, the
# automatic move of its first deal, and the person's change with its reason, newest first. The token of this test
# has no user, so the rows name no person.
expect 200 '"source":"AUTOMATIC"' "${BASE}/companies/${ID}/stage-changes"
jq -e '.total == 3 and ([.items[] | [.from_stage, .to_stage, .source, .reason]] == [["PROSPECT", "CUSTOMER", "PERSON", "Smoke reason"], ["LEAD", "PROSPECT", "AUTOMATIC", "A deal was created."], [null, "LEAD", "AUTOMATIC", null]])' "${BODY}" > /dev/null \
    || { echo "FAILED: the stage history of company ${ID} is not its creation, its first deal, and the change by hand" >&2; exit 1; }
expect 200 '"company_name":"' "${BASE}/stage-changes?company_id=${ID}&from_stage=PROSPECT&to_stage=CUSTOMER&source=PERSON&since=2020-01-01&until=2999-01-01&limit=1"
jq -e --arg id "${ID}" '.total == 1 and .next_cursor == null and .items[0].company_id == $id' "${BODY}" > /dev/null \
    || { echo "FAILED: the filters of the stage changes do not find the one change by hand of company ${ID}" >&2; exit 1; }
expect 400 '"error":"BAD_REQUEST"' -X PATCH "${JSON[@]}" -d '{"stage_change_reason":"A reason with no stage"}' "${BASE}/companies/${ID}"
expect 400 '"error":"BAD_REQUEST"' "${BASE}/stage-changes?since=tomorrow"
expect 404 '"error":"NOT_FOUND"' "${BASE}/companies/no-such-company/stage-changes"
# Properties (specs/126-properties/spec.md), on a company of their own so the flow above keeps one property. A name under
# the company's registrable domain is its subdomain and no other company's; a property's stage moves alone, and the
# company shows the combined stage of its properties.
expect 201 '"stage":"LEAD"' -X POST "${JSON[@]}" -d "{\"pipeline_test\":true,\"name\":\"Property ${RUN}\",\"website\":\"https://prop-${RUN}.invalid\"}" "${BASE}/companies"
OWNER=$(jq -r '.id' "${BODY}")
expect 201 '"kind":"OWN_SUBDOMAIN"' -X POST "${JSON[@]}" -d "{\"website\":\"https://shop.prop-${RUN}.invalid\"}" "${BASE}/companies/${OWNER}/properties"
PROPERTY=$(jq -r '.id' "${BODY}")
# A site a person entered is confirmed (decision 19).
jq -e '.ownership == "CONFIRMED"' "${BODY}" > /dev/null \
    || { echo "FAILED: the property ${PROPERTY} that a person entered is not CONFIRMED" >&2; exit 1; }
expect 409 "\"company_id\":\"${OWNER}\"" -X POST "${JSON[@]}" -d "{\"pipeline_test\":true,\"website\":\"https://blog.prop-${RUN}.invalid\"}" "${BASE}/companies"
expect 200 '"total":2' "${BASE}/companies/${OWNER}/properties"
expect 200 "\"id\":\"${PROPERTY}\"" "${BASE}/properties/${PROPERTY}"
expect 200 '"stage":"PROSPECT"' -X PATCH "${JSON[@]}" -d '{"stage":"PROSPECT","stage_change_reason":"Smoke property"}' "${BASE}/properties/${PROPERTY}"
expect 200 '"stage":"PROSPECT"' "${BASE}/companies/${OWNER}"
jq -e '[.properties[] | .stage] == ["LEAD", "PROSPECT"]' "${BODY}" > /dev/null \
    || { echo "FAILED: the stage of one property of company ${OWNER} moved another" >&2; exit 1; }
expect 200 '"reason":"Smoke property"' "${BASE}/stage-changes?property_id=${PROPERTY}&source=PERSON"
expect 200 '"total":2' -X POST "${JSON[@]}" -d '{"reason":"Smoke test of a whole business"}' "${BASE}/companies/${OWNER}/disqualify"
expect 200 '"stage":"DISQUALIFIED"' "${BASE}/companies/${OWNER}"
# Ownership (specs/126-properties/spec.md, decisions 19 to 26), on companies of their own: a property is unconfirmed,
# held with a note, listed in Ownership to review, and moved to another company, which confirms it there; its old
# company keeps the host as not related until a person reconsiders it.
expect 201 '"stage":"LEAD"' -X POST "${JSON[@]}" -d "{\"pipeline_test\":true,\"name\":\"Owner A ${RUN}\",\"website\":\"https://own-a-${RUN}.invalid\"}" "${BASE}/companies"
OWNER_A=$(jq -r '.id' "${BODY}")
expect 201 '"stage":"LEAD"' -X POST "${JSON[@]}" -d "{\"pipeline_test\":true,\"name\":\"Owner B ${RUN}\"}" "${BASE}/companies"
OWNER_B=$(jq -r '.id' "${BODY}")
expect 201 '"ownership":"CONFIRMED"' -X POST "${JSON[@]}" -d "{\"website\":\"https://own-shop-${RUN}.invalid\"}" "${BASE}/companies/${OWNER_A}/properties"
OWNED=$(jq -r '.id' "${BODY}")
expect 200 '"ownership":"UNCONFIRMED"' -X POST "${JSON[@]}" -d '{"ownership":"UNCONFIRMED","reason":"Smoke ownership"}' "${BASE}/properties/${OWNED}/ownership"
expect 400 '"error":"BAD_REQUEST"' -X POST "${JSON[@]}" -d '{}' "${BASE}/properties/${OWNED}/hold"
expect 200 '"ownership_held_at":"' -X POST "${JSON[@]}" -d '{"note":"Smoke hold"}' "${BASE}/properties/${OWNED}/hold"
expect 200 '"total":' "${BASE}/ownership-review?limit=200"
jq -e --arg p "${OWNED}" '[.items[] | select(.property_id == $p and .item == "UNCONFIRMED") | .held_note] == ["Smoke hold"]' "${BODY}" > /dev/null \
    || { echo "FAILED: the held property ${OWNED} is not in Ownership to review with its note" >&2; exit 1; }
expect 404 '"error":"NOT_FOUND"' -X POST "${JSON[@]}" -d "{\"company_id\":\"${OWNER_B}\"}" "${BASE}/properties/no-such-property/move"
expect 200 "\"company_id\":\"${OWNER_B}\"" -X POST "${JSON[@]}" -d "{\"company_id\":\"${OWNER_B}\",\"reason\":\"Smoke move\"}" "${BASE}/properties/${OWNED}/move"
jq -e '.ownership == "CONFIRMED" and .is_primary == 1' "${BODY}" > /dev/null \
    || { echo "FAILED: the moved property ${OWNED} is not the confirmed primary property of company ${OWNER_B}" >&2; exit 1; }
# Owner B's property with no website held nothing, so the moved property took its place (decision 28).
expect 200 '"total":1' "${BASE}/companies/${OWNER_B}/properties"
expect 200 "\"website\":\"https://own-shop-${RUN}.invalid\"" "${BASE}/companies/${OWNER_B}"
expect 200 '"reason":"Smoke move"' "${BASE}/properties/${OWNED}/ownership-history"
jq -e --arg a "${OWNER_A}" '.total == 4 and .items[0].from_company_id == $a' "${BODY}" > /dev/null \
    || { echo "FAILED: the ownership history of property ${OWNED} is not its creation, unconfirming, hold, and move" >&2; exit 1; }
expect 200 "was moved to the company Owner B ${RUN}" "${BASE}/companies/${OWNER_A}/activities?kind=OWNERSHIP_CHANGE"
expect 200 "\"host\":\"own-shop-${RUN}.invalid\"" "${BASE}/companies/${OWNER_A}/not-related"
expect 200 "\"host\":\"own-shop-${RUN}.invalid\"" -X POST "${JSON[@]}" -d "{\"host\":\"own-shop-${RUN}.invalid\"}" "${BASE}/companies/${OWNER_A}/not-related/reconsider"
expect 200 '"total":0' "${BASE}/companies/${OWNER_A}/not-related"
expect 404 '"error":"NOT_FOUND"' -X POST "${JSON[@]}" -d '{}' "${BASE}/ownership-conflicts/no-such-conflict/resolve"
echo "ok: a property was unconfirmed, held, listed for review, and moved with its history, and its old host reconsidered"
expect 400 '"error":"BAD_REQUEST"' -X PATCH "${JSON[@]}" -d '{"stage":"NO_SUCH_STAGE"}' "${BASE}/companies/${ID}"
# The database enforces foreign keys with no PRAGMA: an owner that does not exist is refused.
expect 400 '"error":"BAD_REQUEST"' -X PATCH "${JSON[@]}" -d '{"owner_id":"no-such-user"}' "${BASE}/companies/${ID}"
expect 201 '"is_primary":1' -X POST "${JSON[@]}" -d "{\"name\":\"Smoke Contact ${RUN}\",\"is_primary\":true}" "${BASE}/companies/${ID}/contacts"
CONTACT=$(jq -r '.id' "${BODY}")
expect 200 '"title":"Tester"' -X PATCH "${JSON[@]}" -d '{"title":"Tester"}' "${BASE}/contacts/$(jq -r '.id' "${BODY}")"
expect 200 "\"name\":\"Smoke Contact ${RUN}\"" "${BASE}/companies/${ID}"
expect 200 '"next_cursor":null' "${BASE}/companies?q=smoke+contact+${RUN}"
expect 200 '"next_task":null,"last_activity_at":"2' "${BASE}/companies?q=smoke+contact+${RUN}"
expect 200 '"items":\[\]' "${BASE}/companies?need_service_id=no-such-service"
expect 200 '"items":\[' "${BASE}/companies?need_service_id=web-development"
expect 200 '"matched_contacts":\[{' "${BASE}/companies?q=smoke+contact+${RUN}"
# A phone number is found however it is written (specs/097-phone-search/spec.md).
expect 200 '"title":"Tester"' -X PATCH "${JSON[@]}" -d "{\"phone\":\"+1 (555) ${RUN}\"}" "${BASE}/contacts/${CONTACT}"
expect 200 "\"phone\":\"+1 (555) ${RUN}\"}]" "${BASE}/companies?q=555.${RUN}"
# A change of the primary contact is one plain sentence that names both contacts
# (specs/043-primary-contact-entry/spec.md), when a new contact takes the mark and when an edit does.
expect 201 '"is_primary":1' -X POST "${JSON[@]}" -d "{\"name\":\"Smoke Second ${RUN}\",\"is_primary\":true}" "${BASE}/companies/${ID}/contacts"
expect 200 "The primary contact for Smoke Test ${RUN} has changed from Smoke Contact ${RUN} to Smoke Second ${RUN}\\." \
    "${BASE}/companies/${ID}/activities?kind=SYSTEM"
expect 200 '"is_primary":1' -X PATCH "${JSON[@]}" -d '{"is_primary":true}' "${BASE}/contacts/${CONTACT}"
expect 200 "The primary contact for Smoke Test ${RUN} has changed from Smoke Second ${RUN} to Smoke Contact ${RUN}\\." \
    "${BASE}/companies/${ID}/activities?kind=SYSTEM"
if grep -q 'is_primary' "${BODY}"; then
    echo "FAILED: the timeline still names the column is_primary: $(cat "${BODY}")"
    exit 1
fi
echo "ok: the timeline does not name the column is_primary"

# The timeline and tasks (specs/003-activities-and-tasks/spec.md). Both hang off the test company.
expect 201 '"kind":"CALL"' -X POST "${JSON[@]}" -d '{"kind":"CALL","body":"Smoke call"}' "${BASE}/companies/${ID}/activities"
expect 200 '"body":"Smoke call, edited"' -X PATCH "${JSON[@]}" -d '{"body":"Smoke call, edited"}' "${BASE}/activities/$(jq -r '.id' "${BODY}")"
# The kind NOTE is retired (specs/105-company-notes/spec.md): an entry names what happened, and a note is a company note.
expect 400 '"error":"BAD_REQUEST"' -X POST "${JSON[@]}" -d '{"body":"No kind"}' "${BASE}/companies/${ID}/activities"
expect 400 '"error":"BAD_REQUEST"' -X POST "${JSON[@]}" -d '{"kind":"NOTE","body":"A note"}' "${BASE}/companies/${ID}/activities"
expect 400 '"error":"BAD_REQUEST"' -X POST "${JSON[@]}" -d '{"kind":"SYSTEM"}' "${BASE}/companies/${ID}/activities"
# The stage change above wrote an automatic entry, and it is permanent.
expect 200 '"kind":"STAGE_CHANGE"' "${BASE}/companies/${ID}/activities?kind=STAGE_CHANGE"
ENTRY=$(jq -r '.items[0].id' "${BODY}")
expect 409 '"error":"CONFLICT"' -X PATCH "${JSON[@]}" -d '{"body":"edited"}' "${BASE}/activities/${ENTRY}"
# Notes (specs/105-company-notes/spec.md): apart from the timeline, and an edit names the version it read.
expect 201 '"version":1' -X POST "${JSON[@]}" -d '{"body":"Smoke note of the company"}' "${BASE}/companies/${ID}/notes"
NOTE=$(jq -r '.id' "${BODY}")
expect 200 '"total":1' "${BASE}/companies/${ID}/notes"
expect 200 '"version":2' -X PATCH "${JSON[@]}" -d '{"body":"Smoke note, changed","version":1}' "${BASE}/notes/${NOTE}"
expect 409 '"error":"CONFLICT"' -X PATCH "${JSON[@]}" -d '{"body":"Too late","version":1}' "${BASE}/notes/${NOTE}"
expect 400 '"error":"BAD_REQUEST"' -X PATCH "${JSON[@]}" -d '{"body":"No version"}' "${BASE}/notes/${NOTE}"
expect 400 '"error":"BAD_REQUEST"' -X POST "${JSON[@]}" -d '{"body":""}' "${BASE}/companies/${ID}/notes"
expect 200 '"body":"Smoke note, changed"' "${BASE}/companies/${ID}/notes"
# Questions (specs/107-questions/spec.md): a person asks, an answer is an entry of its own, and only its
# author edits it. The question is answered in this run, so no open question of a smoke test stays behind.
expect 201 '"kind":"ASKED"' -X POST "${JSON[@]}" -d '{"question":"Smoke question: what changed?"}' "${BASE}/companies/${ID}/questions"
QUESTION=$(jq -r '.id' "${BODY}")
# The open list is oldest first and the preview keeps every open question, so this one need not be on the first page:
# the company's own next question, in the next step, shows that it is open.
expect 200 '"total":' "${BASE}/questions/open"
expect 200 "\"next_question\":{\"id\":\"${QUESTION}\"" "${BASE}/companies?sort=created&limit=200"
expect 400 '"error":"BAD_REQUEST"' -X POST "${JSON[@]}" -d '{"question":"About a run that is no report","ai_run_id":"none"}' "${BASE}/companies/${ID}/questions"
expect 201 '"version":1' -X POST "${JSON[@]}" -d '{"body":"Smoke answer"}' "${BASE}/questions/${QUESTION}/answers"
ANSWER=$(jq -r '.id' "${BODY}")
expect 201 '"version":1' -X POST "${JSON[@]}" -d '{"body":"A second entry"}' "${BASE}/questions/${QUESTION}/answers"
expect 200 '"version":2' -X PATCH "${JSON[@]}" -d '{"body":"Smoke answer, changed","version":1}' "${BASE}/answers/${ANSWER}"
expect 409 '"error":"CONFLICT"' -X PATCH "${JSON[@]}" -d '{"body":"Too late","version":1}' "${BASE}/answers/${ANSWER}"
# An answered question is no longer in the default list, which holds the open ones; ALL shows it.
expect 200 '"total":0' "${BASE}/companies/${ID}/questions"
expect 200 '"body":"A second entry"' "${BASE}/companies/${ID}/questions?status=ALL"
# The edit is on the timeline with the text it replaced; the note itself is not.
expect 200 'Smoke note of the company' "${BASE}/companies/${ID}/activities?kind=SYSTEM"
# A date in another form is stored in ISO 8601 form.
expect 201 '"due_date":"2026-12-01"' -X POST "${JSON[@]}" \
    -d "{\"title\":\"Smoke task\",\"company_id\":\"${ID}\",\"due_date\":\"12/1/2026\"}" "${BASE}/tasks"
TASK=$(jq -r '.id' "${BODY}")
expect 400 '"error":"BAD_REQUEST"' -X PATCH "${JSON[@]}" -d '{"due_date":"13/45/2026"}' "${BASE}/tasks/${TASK}"
# A date that does not exist is refused too, and is never read as today (specs/065-audit4-input/spec.md).
expect 400 '"error":"BAD_REQUEST"' -X PATCH "${JSON[@]}" -d '{"due_date":"feb 30"}' "${BASE}/tasks/${TASK}"
# A relative date is refused: the API reads only a date stated outright (specs/068-explicit-dates/spec.md).
expect 400 '"error":"BAD_REQUEST"' -X PATCH "${JSON[@]}" -d '{"due_date":"tomorrow"}' "${BASE}/tasks/${TASK}"
TOMORROW=$(date -u -d tomorrow +%F)
expect 200 "\"due_date\":\"${TOMORROW}\"" -X PATCH "${JSON[@]}" -d "{\"due_date\":\"${TOMORROW}\"}" "${BASE}/tasks/${TASK}"
expect 200 '"title":"Smoke task"' "${BASE}/companies/${ID}"
expect 200 '"completed_at":"2' -X PATCH "${JSON[@]}" -d '{"status":"DONE"}' "${BASE}/tasks/${TASK}"
expect 200 '"title":"Smoke task"' "${BASE}/tasks?status=DONE&company_id=${ID}"

# Services, the rubric, and scores (specs/004-services-rubric-and-scoring/spec.md). The catalog and
# the rubric are shared, so nothing is added to them here; only the test company is answered.
expect 200 '"offered":' "${BASE}/services"
# An edit that changes nothing is answered with the record as it is, and adds nothing to the preview. It
# is made so that the answer of the edit is compared with the specification (specs/059-audit2-smaller/spec.md).
SAME_SERVICE=$(jq -c '.items[0] | {name}' "${BODY}")
expect 200 '"offered":' -X PATCH -H 'Content-Type: application/json' -d "${SAME_SERVICE}" "${BASE}/services/$(jq -r '.items[0].id' "${BODY}")"
expect 200 '"section":"FIT"' "${BASE}/rubric"
# A general question that is in the score: one that is kept out of it (specs/113-question-review/spec.md) gives no Fit.
CRITERION=$(jq -r '[.items[] | select(.active == 1 and .scored == 1 and .section == "FIT" and .answer_type == "YES_NO" and (.service_ids | length) == 0)][0].id' "${BODY}")
SECOND=$(jq -r '[.items[] | select(.active == 1 and .section == "FIT" and .answer_type == "YES_NO")][1].id' "${BODY}")
SAME_QUESTION=$(jq -c --arg id "${CRITERION}" '.items[] | select(.id == $id) | {prompt}' "${BODY}")
expect 200 '"section":"FIT"' -X PATCH -H 'Content-Type: application/json' -d "${SAME_QUESTION}" "${BASE}/rubric/${CRITERION}"
# A question names its services (specs/109-question-services/spec.md). The rubric is shared, so the
# edits here change nothing: the same services again, and two bodies that are refused whole.
expect 200 '"scored":1' "${BASE}/rubric"
NEED_QUESTION=$(jq -r '[.items[] | select(.section == "NEED")][0].id' "${BODY}")
SAME_SERVICES=$(jq -c --arg id "${NEED_QUESTION}" '.items[] | select(.id == $id) | {service_ids, offering_ids}' "${BODY}")
expect 200 '"service_ids":\["' -X PATCH "${JSON[@]}" -d "${SAME_SERVICES}" "${BASE}/rubric/${NEED_QUESTION}"
expect 400 '"error":"BAD_REQUEST"' -X PATCH "${JSON[@]}" -d '{"service_ids":["no-such-service"]}' "${BASE}/rubric/${NEED_QUESTION}"
expect 400 '"error":"BAD_REQUEST"' -X PATCH "${JSON[@]}" -d '{"service_ids":[]}' "${BASE}/rubric/${NEED_QUESTION}"
expect 400 '"error":"BAD_REQUEST"' -X POST "${JSON[@]}" -d '{"prompt":"Smoke","section":"NEED"}' "${BASE}/rubric"
expect 200 '"scored":1' "${BASE}/rubric"
if [[ "$(jq -c --arg id "${NEED_QUESTION}" '.items[] | select(.id == $id) | {service_ids, offering_ids}' "${BODY}")" != "${SAME_SERVICES}" ]]; then
    echo "FAILED: a refused edit changed the services of the question ${NEED_QUESTION}, which were ${SAME_SERVICES}" >&2
    exit 1
fi
echo "ok: the refused edits left the services of a question as they were"
answer() { echo "{\"answers\":[{\"criterion_id\":\"${CRITERION}\",\"value\":$1}]}"; }
# Every service is scored on its own (specs/110-service-scores/spec.md). An answer to a question that
# names a service gives that service a score, and the company the scores of its lead service; general
# answers alone score no service.
# The question is one about a service that is offered, so that its service can lead, whatever was changed on the preview.
expect 200 '"offered":1' "${BASE}/services"
OFFERED=$(jq -c '[.items[] | select(.offered == 1 and .active == 1) | .id]' "${BODY}")
expect 200 '"scored":1' "${BASE}/rubric"
SERVICE_QUESTION=$(jq -r --argjson offered "${OFFERED}" '[.items[] | select(.active == 1 and .scored == 1 and .section == "NEED" and .answer_type == "YES_NO" and (.offering_ids | length) > 0 and ((.service_ids - $offered | length) < (.service_ids | length)))][0].id' "${BODY}")
expect 200 '"lead_service":{"id":"' -X PUT "${JSON[@]}" -d "{\"answers\":[{\"criterion_id\":\"${SERVICE_QUESTION}\",\"value\":\"NO\"}]}" "${BASE}/companies/${ID}/answers"
LEAD=$(jq -r '.lead_service.id' "${BODY}")
expect 200 '"fit_score":[0-9]' -X PUT "${JSON[@]}" -d "$(answer '"YES"')" "${BASE}/companies/${ID}/answers"
expect 200 '"value":"YES"' "${BASE}/companies/${ID}/answers"
expect 200 '"recommendation":"' "${BASE}/companies/${ID}"
expect 200 '"kind":"SCORE_CHANGE"' "${BASE}/companies/${ID}/activities?kind=SCORE_CHANGE"
expect 200 '"lead":true' "${BASE}/companies/${ID}/services"
# Answers, facts, and scores are a property's (specs/126-properties/spec.md). On the company with two properties: the
# primary property answers YES and the subdomain NO, so the company's combined score of the service is the subdomain's,
# the property with the highest Need.
expect 200 '"lead_service":{"id":"' -X PUT "${JSON[@]}" -d "{\"answers\":[{\"criterion_id\":\"${SERVICE_QUESTION}\",\"value\":\"YES\"}]}" "${BASE}/companies/${OWNER}/answers"
expect 200 '"lead_service":{"id":"' -X PUT "${JSON[@]}" -d "{\"property_id\":\"${PROPERTY}\",\"answers\":[{\"criterion_id\":\"${SERVICE_QUESTION}\",\"value\":\"NO\"}]}" "${BASE}/companies/${OWNER}/answers"
expect 200 "\"property_id\":\"${PROPERTY}\"" "${BASE}/companies/${OWNER}/answers?property_id=${PROPERTY}"
jq -e --arg q "${SERVICE_QUESTION}" '[.items[] | select(.id == $q) | .value] == ["NO"]' "${BODY}" > /dev/null \
    || { echo "FAILED: the answers of property ${PROPERTY} are not its own" >&2; exit 1; }
expect 200 '"lead":true' "${BASE}/companies/${OWNER}/services"
jq -e --arg p "${PROPERTY}" '[.items[] | select(.scored) | .property_id] | length > 0 and all(. == $p)' "${BODY}" > /dev/null \
    || { echo "FAILED: the combined scores of company ${OWNER} are not from property ${PROPERTY}, the one with the highest Need" >&2; exit 1; }
expect 200 '"scored":true' "${BASE}/companies/${OWNER}/services?property_id=${PROPERTY}"
expect 400 '"error":"BAD_REQUEST"' "${BASE}/companies/${OWNER}/answers?property_id=no-such-property"
expect 201 "\"property_id\":\"${PROPERTY}\"" -X POST "${JSON[@]}" -d "{\"property_id\":\"${PROPERTY}\",\"key\":\"smoke_${RUN}\",\"value\":\"subdomain\"}" "${BASE}/companies/${OWNER}/facts"
expect 200 "\"key\":\"smoke_${RUN}\"" "${BASE}/companies/${OWNER}/facts?property_id=${PROPERTY}&latest=true"
expect 200 '"total":' "${BASE}/companies/${OWNER}/facts?latest=true"
jq -e --arg k "smoke_${RUN}" '[.items[] | select(.key == $k)] == []' "${BODY}" > /dev/null \
    || { echo "FAILED: a fact of property ${PROPERTY} is among the facts of the primary property of company ${OWNER}" >&2; exit 1; }
echo "ok: answers, facts, and scores are each property's, and the company's combined score is from the one with the highest Need"
expect 200 '"lead":true' "${BASE}/companies/${ID}/services"  # read again for the checks below
jq -e --arg lead "${LEAD}" '.total == (.items | length) and ([.items[] | select(.lead) | .service_id] == [$lead])' "${BODY}" > /dev/null \
    || { echo "FAILED: the services of a company have a wrong total, or not the one lead ${LEAD}" >&2; exit 1; }
# Each service lists its offerings that have a Need, and counts the others (specs/114-offerings/spec.md). The question
# answered above is about an offering, so at least one has a Need (specs/119-seed-offerings/spec.md).
jq -e 'any(.items[]; (.offerings | length) > 0)' "${BODY}" > /dev/null \
    || { echo "FAILED: no offering of company ${ID} has a Need" >&2; exit 1; }
jq -e 'all(.items[]; (.offerings | type) == "array" and (.other_offerings | type) == "number" and all(.offerings[]; .need_score != null))' "${BODY}" > /dev/null \
    || { echo "FAILED: a service of company ${ID} does not list its offerings and count the others" >&2; exit 1; }
expect 200 '"total":' "${BASE}/services/${LEAD}/offerings"
jq -e '.total == (.items | length)' "${BODY}" > /dev/null || { echo "FAILED: the offerings of the service ${LEAD} have a wrong total" >&2; exit 1; }
expect 404 '"error":"NOT_FOUND"' "${BASE}/services/no-such-service/offerings"
# Offerings are made and edited here (specs/117-offering-routes/spec.md). One retired offering is made once and
# used again by every run: it is in no score, and nothing is deleted on the preview.
expect 200 '"offered":' "${BASE}/services"
FIRST_SERVICE=$(jq -r '.items[0].id' "${BODY}")
expect 200 '"total":' "${BASE}/services/${FIRST_SERVICE}/offerings"
OFFERING=$(jq -r '[.items[] | select(.name == "Smoke test offering")][0].id // empty' "${BODY}")
if [[ -z "${OFFERING}" ]]; then
    expect 201 '"active":0' -X POST "${JSON[@]}" -d '{"name":"Smoke test offering","active":false}' "${BASE}/services/${FIRST_SERVICE}/offerings"
    OFFERING=$(jq -r '.id' "${BODY}")
fi
expect 409 '"error":"CONFLICT"' -X POST "${JSON[@]}" -d '{"name":"Smoke test offering"}' "${BASE}/services/${FIRST_SERVICE}/offerings"
expect 200 '"description":"Smoke ' -X PATCH "${JSON[@]}" -d "{\"description\":\"Smoke ${RUN}\"}" "${BASE}/offerings/${OFFERING}"
expect 404 '"error":"NOT_FOUND"' -X PATCH "${JSON[@]}" -d '{"name":"Nothing"}' "${BASE}/offerings/no-such-offering"
expect 400 '"error":"BAD_REQUEST"' -X PATCH "${JSON[@]}" -d '{"offering_ids":["no-such-offering"]}' "${BASE}/rubric/${NEED_QUESTION}"
expect 200 '"effect":' "${BASE}/companies/${ID}/services/${LEAD}/reasons"
jq -e --arg id "${SERVICE_QUESTION}" '.total == (.items | length) and any(.items[]; .value == null) and any(.items[]; .id == $id and .effect > 0)' "${BODY}" > /dev/null \
    || { echo "FAILED: the reasons of the service ${LEAD} do not hold its questions, answered and not" >&2; exit 1; }
# Every answer names the property it is from (specs/128-online-checkout/spec.md, FR-009).
jq -e 'all(.items[]; (.value == null) == (.from_property_id == null))' "${BODY}" > /dev/null \
    || { echo "FAILED: an answer of the service ${LEAD} does not name the property it is from" >&2; exit 1; }
expect 404 '"error":"NOT_FOUND"' "${BASE}/companies/${ID}/services/no-such-service/reasons"
expect 200 '"lead_service":{"id":"' "${BASE}/companies?need_service_id=${LEAD}&limit=200"
# Two saves at the same moment (specs/039-score-version-mark/spec.md). Each write of scores gives the
# company a new mark, and a save that meets a moved mark is done again, so both succeed. The scores
# must then follow from both answers: a full rescoring right after changes nothing for this company.
expect 200 '"score_token":"' "${BASE}/companies/${ID}"
MARK=$(jq -r '.score_token' "${BODY}")
save() {
    curl -sS -o /dev/null --write-out '%{http_code}' -X PUT "${JSON[@]}" -H "CF-Access-Client-Id: ${ACCESS_CLIENT_ID}" \
        -H "CF-Access-Client-Secret: ${ACCESS_CLIENT_SECRET}" -d "$1" "${BASE}/companies/${ID}/answers"
}
save "$(answer '"NO"')" > "${FILE}.a" &
save "{\"answers\":[{\"criterion_id\":\"${SECOND}\",\"value\":\"YES\"}]}" > "${FILE}.b" &
wait
if [[ "$(cat "${FILE}.a" "${FILE}.b"; rm -f "${FILE}.a" "${FILE}.b")" != "200200" ]]; then
    echo "FAILED: two saves of answers at the same moment should both succeed"
    exit 1
fi
expect 200 '"score_token":"' "${BASE}/companies/${ID}"
SCORED=$(jq -c '[.fit_score, .need_score, .confidence, .recommendation]' "${BODY}")
if [[ "$(jq -r '.score_token' "${BODY}")" == "${MARK}" ]]; then
    echo "FAILED: a write of scores should give the company a new mark"
    exit 1
fi
# A write from another site's page is refused, and one from Carmen's own host is taken
# (specs/071-audit-quality-fixes/spec.md).
expect 403 '"error":"FORBIDDEN"' -X POST -H "Origin: https://evil.example" "${BASE}/rubric/recompute"
expect 202 '"companies":[1-9]' -X POST -H "Origin: https://${HOST%%/*}" "${BASE}/rubric/recompute"
rescored
expect 200 '"score_token":"' "${BASE}/companies/${ID}"
if [[ "$(jq -c '[.fit_score, .need_score, .confidence, .recommendation]' "${BODY}")" != "${SCORED}" ]]; then
    echo "FAILED: after two saves at the same moment the scores do not follow from the answers: ${SCORED} became $(cat "${BODY}")"
    exit 1
fi
echo "ok: two saves at the same moment left scores that follow from both answers"
expect 200 '"fit_score":[0-9]' -X PUT "${JSON[@]}" -d "{\"answers\":[{\"criterion_id\":\"${SECOND}\",\"value\":null}]}" "${BASE}/companies/${ID}/answers"
expect 400 '"error":"BAD_REQUEST"' -X PUT "${JSON[@]}" -d "$(answer '"PERHAPS"')" "${BASE}/companies/${ID}/answers"
expect 400 '"error":"BAD_REQUEST"' -X POST "${JSON[@]}" -d '{"prompt":"Smoke","config_json":"{not json"}' "${BASE}/rubric"
expect 200 '"fit_score":null' -X PUT "${JSON[@]}" -d "$(answer null)" "${BASE}/companies/${ID}/answers"
# The question that names a service goes back to automation, so the runs below find it as they would without this test.
expect 200 '"lead_service":null' -X PUT "${JSON[@]}" -d "{\"answers\":[{\"criterion_id\":\"${SERVICE_QUESTION}\",\"automatic\":true}]}" "${BASE}/companies/${ID}/answers"
# A service id is in the form of a page name (specs/035-service-id-form/spec.md). A refusal adds nothing.
expect 400 '"error":"BAD_REQUEST"' -X POST "${JSON[@]}" -d '{"name":"Smoke","id":"smoke,test"}' "${BASE}/services"

# Enrichment facts (specs/005-enrichment-facts/spec.md).
expect 201 '"key":"smoke_fact"' -X POST "${JSON[@]}" -d '{"key":"Smoke Fact","value":"old","observed_at":"2026-01-01"}' "${BASE}/companies/${ID}/facts"
FACT=$(jq -r '.items[0].id' "${BODY}")
expect 201 '"source":"MANUAL"' -X POST "${JSON[@]}" \
    -d '{"facts":[{"key":"smoke_fact","value":"new"},{"key":"smoke_count","value":12}]}' "${BASE}/companies/${ID}/facts"
expect 400 '"error":"BAD_REQUEST"' -X POST "${JSON[@]}" -d '{"facts":[{"key":"smoke_fact","value":"x"},{"key":"smoke_fact"}]}' "${BASE}/companies/${ID}/facts"
expect 200 '"value":"old"' "${BASE}/companies/${ID}/facts"
expect 200 '"value":"new"' "${BASE}/companies/${ID}/facts?latest=true"
if grep -q '"value":"old"' "${BODY}"; then
    echo "FAILED: latest=true returned an older fact of the same key"
    exit 1
fi
expect 200 '"key":"smoke_count"' "${BASE}/facts/keys"
# An edit is recorded on the timeline, with the old value, in the same transaction.
expect 200 '"value":"older"' -X PATCH "${JSON[@]}" -d '{"value":"older"}' "${BASE}/facts/${FACT}"
expect 200 'The value of the fact smoke_fact has changed from \\"old\\" to \\"older\\"\.' "${BASE}/companies/${ID}/activities?kind=SYSTEM"

# Deals again: closing one, and the record that an edit leaves on the timeline.
expect 200 '"closed_at":"2' -X PATCH "${JSON[@]}" -d '{"stage":"WON","monthly_value_cents":50000}' "${BASE}/deals/${DEAL}"
expect 200 "The stage of the deal Smoke Test ${RUN} deal has changed from QUALIFYING to WON\\." "${BASE}/companies/${ID}/activities?kind=STAGE_CHANGE"
expect 200 "The monthly value of the deal Smoke Test ${RUN} deal has been set to 500.00 USD." "${BASE}/companies/${ID}/activities?kind=SYSTEM"
expect 200 '"items":\[\]' "${BASE}/deals?company_id=${ID}&open=true"
# The list with a deal in it, so that a deal in a list is compared with the specification too.
expect 200 '"items":\[{' "${BASE}/deals?company_id=${ID}"
expect 200 '"service_ids":\["web-development"\]' "${BASE}/deals/${DEAL}"
expect 200 '"stage_entered_at":"2' "${BASE}/deals/${DEAL}"

# The change log (specs/018-change-log/spec.md): an edit of any record leaves the old value on the timeline.
expect 200 '"city":"Atlanta"' -X PATCH "${JSON[@]}" -d '{"city":"Atlanta"}' "${BASE}/companies/${ID}"
expect 200 "The city of the company Smoke Test ${RUN} has been set to "'\\"Atlanta\\"\.' "${BASE}/companies/${ID}/activities?kind=SYSTEM"
# Two edits of one field at the same moment (specs/060-true-old-value/spec.md): both are stored, and
# only one of the two entries says that it replaced Atlanta; the other names the first one's value.
edit() {
    curl -sS -o /dev/null --write-out '%{http_code}' -X PATCH "${JSON[@]}" -H "CF-Access-Client-Id: ${ACCESS_CLIENT_ID}" \
        -H "CF-Access-Client-Secret: ${ACCESS_CLIENT_SECRET}" -d "$1" "${BASE}/companies/${ID}"
}
edit '{"city":"Boston"}' > "${FILE}.a" &
edit '{"city":"Chicago"}' > "${FILE}.b" &
wait
if [[ "$(cat "${FILE}.a" "${FILE}.b"; rm -f "${FILE}.a" "${FILE}.b")" != "200200" ]]; then
    echo "FAILED: two edits of a company at the same moment should both succeed"
    exit 1
fi
expect 200 '"kind":"SYSTEM"' "${BASE}/companies/${ID}/activities?kind=SYSTEM&limit=200"
if [[ "$(jq '[.items[] | select(.body | contains("has changed from \"Atlanta\" to"))] | length' "${BODY}")" != "1" ]]; then
    echo "FAILED: of two edits at the same moment, one entry should name Atlanta as the old value: $(jq -c '[.items[].body | select(contains("city"))]' "${BODY}")"
    exit 1
fi
echo "ok: two edits at the same moment left entries that name the values they replaced"
# An edit writes only what it changes (specs/063-audit3-edits/spec.md): a body that repeats the stage
# and the city as they are stored, as a screen that sends its whole form does, changes only the phone.
expect 200 '"stage":"' "${BASE}/companies/${ID}"
WHOLE_FORM=$(jq -c '{phone: "555-0100", stage, city}' "${BODY}")
ENTRIES=$(curl -sS -H "CF-Access-Client-Id: ${ACCESS_CLIENT_ID}" -H "CF-Access-Client-Secret: ${ACCESS_CLIENT_SECRET}" "${BASE}/companies/${ID}/activities?limit=200" | jq '.items | length')
expect 200 '"phone":"555-0100"' -X PATCH "${JSON[@]}" -d "${WHOLE_FORM}" "${BASE}/companies/${ID}"
expect 200 '"kind":"SYSTEM"' "${BASE}/companies/${ID}/activities?limit=200"
if [[ "$(jq '.items | length' "${BODY}")" != "$((ENTRIES + 1))" ]]; then
    echo "FAILED: an edit that changes one field should add one timeline entry, for the phone alone"
    exit 1
fi
expect 200 '"title":"Smoke task 2"' -X PATCH "${JSON[@]}" -d '{"title":"Smoke task 2"}' "${BASE}/tasks/${TASK}"
expect 200 'The title of the task Smoke task has changed from \\"Smoke task\\" to \\"Smoke task 2\\"\.' "${BASE}/companies/${ID}/activities?kind=SYSTEM&limit=200"

# The links of a task (specs/042-task-links/spec.md): its deal is under its own company. A task of
# another company with this company's deal is refused, a task with only the deal gets the deal's
# company, and its company cannot be changed while it keeps the deal.
expect 201 "\"name\":\"Smoke Other ${RUN}\"" -X POST "${JSON[@]}" -d "{\"pipeline_test\":true,\"name\":\"Smoke Other ${RUN}\"}" "${BASE}/companies"
OTHER=$(jq -r '.id' "${BODY}")
expect 400 '"error":"BAD_REQUEST"' -X POST "${JSON[@]}" \
    -d "{\"title\":\"Smoke wrong deal\",\"company_id\":\"${OTHER}\",\"deal_id\":\"${DEAL}\"}" "${BASE}/tasks"
expect 201 "\"company_id\":\"${ID}\"" -X POST "${JSON[@]}" -d "{\"title\":\"Smoke deal task\",\"deal_id\":\"${DEAL}\"}" "${BASE}/tasks"
LINKED=$(jq -r '.id' "${BODY}")
expect 400 '"error":"BAD_REQUEST"' -X PATCH "${JSON[@]}" -d "{\"company_id\":\"${OTHER}\"}" "${BASE}/tasks/${LINKED}"
expect 200 "\"company_id\":\"${ID}\"" -X PATCH "${JSON[@]}" -d '{"company_id":null,"status":"DONE"}' "${BASE}/tasks/${LINKED}"
# A task needs a company from the start and keeps it (specs/066-audit4-writes/spec.md).
expect 400 '"error":"BAD_REQUEST"' -X POST "${JSON[@]}" -d '{"title":"Smoke no company"}' "${BASE}/tasks"
expect 400 '"error":"BAD_REQUEST"' -X PATCH "${JSON[@]}" -d "{\"company_id\":\"${OTHER}\"}" "${BASE}/tasks/${TASK}"

# Agreements and documents (specs/008-agreements-and-documents/spec.md). The company is a CUSTOMER
# by hand at this point.
expect 201 '"status":"DRAFT"' -X POST "${JSON[@]}" \
    -d "{\"company_id\":\"${ID}\",\"type\":\"MSA\",\"title\":\"Smoke MSA\",\"pipeline_test\":true,\"signed_date\":\"11/01/2026\"}" "${BASE}/agreements"
AGREEMENT=$(jq -r '.id' "${BODY}")
# An agreement cannot become active without a renewal policy and an end basis (specs/024-renewal-policy/spec.md).
expect 400 '"error":"BAD_REQUEST"' -X PATCH "${JSON[@]}" -d '{"status":"ACTIVE"}' "${BASE}/agreements/${AGREEMENT}"
expect 400 '"error":"BAD_REQUEST"' -X PATCH "${JSON[@]}" -d '{"status":"ACTIVE","renewal_policy":"AUTO_RENEW"}' "${BASE}/agreements/${AGREEMENT}"
expect 400 '"error":"BAD_REQUEST"' -X PATCH "${JSON[@]}" \
    -d '{"status":"ACTIVE","renewal_policy":"AUTO_RENEW","end_basis":"INTERNAL_DECISION"}' "${BASE}/agreements/${AGREEMENT}"
expect 400 '"error":"BAD_REQUEST"' -X PATCH "${JSON[@]}" \
    -d '{"status":"ACTIVE","renewal_policy":"AUTO_RENEW","end_basis":"SIGNED_CONTRACT","end_date":"2030-01-31"}' "${BASE}/agreements/${AGREEMENT}"
expect 400 '"error":"BAD_REQUEST"' -X PATCH "${JSON[@]}" \
    -d '{"status":"ACTIVE","renewal_policy":"APPROVAL","end_basis":"SIGNED_CONTRACT","end_date":"2030-01-31"}' "${BASE}/agreements/${AGREEMENT}"
expect 200 '"status":"ACTIVE"' -X PATCH "${JSON[@]}" \
    -d '{"status":"ACTIVE","renewal_policy":"AUTO_RENEW","end_basis":"SIGNED_CONTRACT"}' "${BASE}/agreements/${AGREEMENT}"
# Only an agreement that renews on approval can have its renewal approved.
expect 409 '"error":"CONFLICT"' -X POST "${JSON[@]}" -d '{"end_date":"2030-01-01"}' "${BASE}/agreements/${AGREEMENT}/renewal"
expect 200 '"title":"Smoke MSA"' "${BASE}/agreements?company_id=${ID}&status=ACTIVE"
document "${ID}" "&agreement_id=${AGREEMENT}"
expect 200 '"file_name":"smoke.txt"' "${BASE}/agreements/${AGREEMENT}"
expect 200 '"file_name":"smoke.txt"' "${BASE}/documents/${DOCUMENT}"
expect 200 '"file_name":"smoke.txt"' "${BASE}/companies/${ID}/documents"
# When the last active agreement ends, the customer becomes a former customer.
expect 200 '"status":"DRAFT"' -X PATCH "${JSON[@]}" -d '{"status":"DRAFT"}' "${BASE}/agreements/${AGREEMENT}"
expect 200 '"stage":"FORMER"' "${BASE}/companies/${ID}"

# AI runs (specs/009-ai-runs/spec.md). The stub model is enabled on the preview only; it returns
# fixed results, so no outside service is called.
stub_on
expect 202 '"run_ids"' -X POST "${JSON[@]}" \
    -d "{\"research_model_id\":\"${STUB}\",\"scoring_model_ids\":[\"${STUB}\"]}" "${BASE}/companies/${ID}/runs/research-and-score"
RESEARCH=$(jq -r '.run_ids[0]' "${BODY}")
SCORING=$(jq -r '.run_ids[1]' "${BODY}")
# The stub costs nothing, so the daily AI budget never holds its runs (specs/123-daily-ai-budget/spec.md).
if [[ "$(jq -r '.held_run_ids | length' "${BODY}")" != "0" ]]; then
    echo "FAILED: a run of the stub was held by the daily AI budget: $(cat "${BODY}")"
    exit 1
fi
# The work is done from the queue, after the response. The scoring run waits for the research run.
for attempt in $(seq "${QUEUE_CHECKS}"); do
    expect 200 '"kind":"SCORING"' "${BASE}/runs/${SCORING}" > /dev/null
    STATUS=$(jq -r '.status' "${BODY}")
    [[ "${STATUS}" == "SUCCEEDED" || "${STATUS}" == "FAILED" ]] && break
    sleep 2
done
echo "ok: the runs finished with ${STATUS} after ${attempt} checks"
expect 200 '"status":"SUCCEEDED"' "${BASE}/runs/${SCORING}"
# A run keeps the scores of each service and names its lead service (specs/110-service-scores/spec.md).
jq -e '.lead_service_id as $lead | .lead_service_name != null and any(.services[]; .service_id == $lead and .recommendation != null)' "${BODY}" > /dev/null \
    || { echo "FAILED: the scoring run ${SCORING} does not name a lead service among its services" >&2; exit 1; }
# With no approval, the facts are accepted and the scores applied by themselves (specs/073-no-approval/spec.md).
# Applying follows the stored result, so it is waited for.
for attempt in $(seq "${QUEUE_CHECKS}"); do
    expect 200 '"kind":"SCORING"' "${BASE}/runs/${SCORING}" > /dev/null
    [[ "$(jq -r '.applied_at // empty' "${BODY}")" != "" ]] && break
    sleep 2
done
expect 200 '"applied_manually":0' "${BASE}/runs/${SCORING}"
if [[ "$(jq -c '[.auto_apply, .applied_at != null, .apply_skipped]' "${BODY}")" != '[1,true,null]' ]]; then
    echo "FAILED: the scoring run should have been applied by itself: $(cat "${BODY}")"
    exit 1
fi
echo "ok: the result was applied with no call to apply it"
# A property with no score is researched and scored by Carmen itself, once: the run trigger FIRST_SCORE
# (specs/125-run-rules/spec.md). Every company of this test carries pipeline_test, so nothing is paid for it. This one
# also asks for its automatic run, which the stub then makes, free and not held by the screening rules: the research,
# the scoring run that waits for it, and the result applied. The company's website is its primary property.
expect 400 '"error":"BAD_REQUEST"' -X POST "${JSON[@]}" -d "{\"pipeline_test\":\"yes\",\"name\":\"First score ${RUN}\"}" "${BASE}/companies"
# The sites research found (specs/126-properties/spec.md, decisions 14 to 24). For a domain that starts with "found-" the
# stub reports three: shop.<domain>, a name under the company's confirmed property, which is added CONFIRMED; a page on
# Facebook, added UNCONFIRMED; and sister-<domain>, which another company holds, so it is a conflict naming both.
expect 201 '"pipeline_test":1' -X POST "${JSON[@]}" \
    -d "{\"pipeline_test\":true,\"name\":\"Sister ${RUN}\",\"website\":\"https://sister-found-${RUN}.example\"}" "${BASE}/companies"
SISTER=$(jq -r '.id' "${BODY}")
expect 201 '"pipeline_test":1' -X POST "${JSON[@]}" \
    -d "{\"pipeline_test\":true,\"pipeline_auto_run\":true,\"name\":\"Found ${RUN}\",\"website\":\"https://found-${RUN}.example\"}" "${BASE}/companies"
FOUND=$(jq -r '.id' "${BODY}")
for attempt in $(seq "${QUEUE_CHECKS}"); do
    expect 200 '"items"' "${BASE}/companies/${FOUND}/runs" > /dev/null
    [[ "$(jq -r '[.items[] | select(.kind == "RESEARCH" and (.sites_checked_at != null or .status == "FAILED"))] | length' "${BODY}")" == "1" ]] && break
    sleep 2
done
expect 200 '"total":3' "${BASE}/companies/${FOUND}/properties"
if [[ "$(jq -c '[.items[] | [.kind, .ownership]] | sort' "${BODY}")" != '[["OWN_DOMAIN","CONFIRMED"],["OWN_SUBDOMAIN","CONFIRMED"],["PLATFORM_PAGE","UNCONFIRMED"]]' ]]; then
    echo "FAILED: the sites research found for company ${FOUND} are not its confirmed shop and its unconfirmed page: $(cat "${BODY}")" >&2
    exit 1
fi
expect 200 "Research found the site shop.found-${RUN}.example" "${BASE}/companies/${FOUND}/activities?kind=SYSTEM"
expect 200 '"item":"CONFLICT"' "${BASE}/ownership-review?limit=200"
CONFLICT=$(jq -r --arg c "${FOUND}" --arg h "${SISTER}" '[.items[] | select(.item == "CONFLICT" and .company_id == $c and .holder_company_id == $h) | .conflict_id][0] // empty' "${BODY}")
[[ -n "${CONFLICT}" ]] || { echo "FAILED: the site of company ${SISTER} that research found for company ${FOUND} is not a conflict" >&2; exit 1; }
expect 200 '"note":"Smoke: the sister company runs it"' -X POST "${JSON[@]}" -d '{"note":"Smoke: the sister company runs it"}' "${BASE}/ownership-conflicts/${CONFLICT}/resolve"
expect 409 '"error":"CONFLICT"' -X POST "${JSON[@]}" -d '{}' "${BASE}/ownership-conflicts/${CONFLICT}/resolve"
echo "ok: research found three sites: one confirmed by its domain, one unconfirmed, and one conflict, kept where it is"
expect 200 '"decision":"ACCEPTED"' "${BASE}/runs/${RESEARCH}"
expect 200 '"source":"AI"' "${BASE}/companies/${ID}/facts"
expect 200 '"items"' "${BASE}/companies/${ID}/facts?latest=true"
# The geographic scale (specs/104-geographic-scale/spec.md): the stub's research says LOCAL, the accepted fact
# sets the company's field, and the list can be filtered by it. A person's change is marked as theirs.
expect 200 '"geographic_scale":"LOCAL"' "${BASE}/companies/${ID}"
expect 200 '"geographic_scale_by_person":0' "${BASE}/companies/${ID}"
expect 200 'found by research' "${BASE}/companies/${ID}/activities?kind=SYSTEM&limit=200"
expect 200 "\"id\":\"${ID}\"" "${BASE}/companies?geographic_scale=LOCAL&sort=created&limit=200"
expect 200 '"geographic_scale_by_person":1' -X PATCH "${JSON[@]}" -d '{"geographic_scale":"NATIONAL"}' "${BASE}/companies/${ID}"
expect 400 '"error":"BAD_REQUEST"' -X PATCH "${JSON[@]}" -d '{"geographic_scale":"GLOBAL"}' "${BASE}/companies/${ID}"
# The company list (specs/106-company-list-filters/spec.md): several values of a filter, every sort in both
# directions, the quick reason in every item, and the options of each filter with their counts.
expect 200 "\"id\":\"${ID}\"" "${BASE}/companies?stage=LEAD&stage=PROSPECT&stage=CUSTOMER&stage=FORMER&stage=DISQUALIFIED&geographic_scale=NATIONAL&geographic_scale=LOCAL&sort=created&limit=200"
expect 200 '"reason":' "${BASE}/companies?sort=recommendation&order=desc&limit=5"
for SORTED in name created fit need place postal_code stage recommendation next_task last_activity; do
    expect 200 '"total":' "${BASE}/companies?sort=${SORTED}&order=asc&limit=2" > /dev/null
done
echo "ok: every sort of the company list"
expect 200 '"total":' "${BASE}/companies?recommendation=UNKNOWN&place=UNKNOWN&postal_code=UNKNOWN&limit=2"
expect 400 '"error":"BAD_REQUEST"' "${BASE}/companies?sort=shoe_size"
expect 400 '"error":"BAD_REQUEST"' "${BASE}/companies?$(printf 'postal_code=%s&' {1..21})limit=1"
expect 200 '"need_service_id":{"items":' "${BASE}/companies/facets?geographic_scale=NATIONAL"
if [[ "$(jq -c '[(.geographic_scale.items | map(select(.value == "NATIONAL"))[0].count >= 1), (.stage.total == (.stage.items | length)), (.stage.items | map(.value) | index("LEAD") != null), (.place | has("total")), ([.recommendation, .place, .postal_code] | map(.items[-1].value) | unique)]' "${BODY}")" != '[true,true,true,true,["UNKNOWN"]]' ]]; then
    echo "FAILED: the counts of the filters are not as expected: $(cat "${BODY}")" >&2
    exit 1
fi
# A person can still apply a result, and research is never applied.
expect 409 '"error":"CONFLICT"' -X POST "${BASE}/runs/${RESEARCH}/apply"
expect 200 '"recommendation":"' -X POST "${BASE}/runs/${SCORING}/apply"
expect 200 '"source":"AI"' "${BASE}/companies/${ID}/answers"
# An answer sent back with the value it has keeps its origin (specs/041-unchanged-answers/spec.md):
# a screen may send the whole form, and an answer of the run must not become a person's.
KEPT=$(jq -r '[.items[] | select(.source == "AI")][0].id' "${BODY}")
SAME=$(jq -c --arg id "${KEPT}" '{answers: [.items[] | select(.id == $id) | {criterion_id: .id, value: .value}]}' "${BODY}")
expect 200 '"fit_score":' -X PUT "${JSON[@]}" -d "${SAME}" "${BASE}/companies/${ID}/answers"
expect 200 '"source":"AI"' "${BASE}/companies/${ID}/answers"
if [[ "$(jq -r --arg id "${KEPT}" '.items[] | select(.id == $id) | [.source, (.ai_run_id != null)] | @csv' "${BODY}")" != '"AI",true' ]]; then
    echo "FAILED: an answer sent back unchanged should keep its source and its run: $(cat "${BODY}")"
    exit 1
fi
expect 200 '"disagreement":false' "${BASE}/companies/${ID}/runs/compare?run_ids=${SCORING}"
expect 200 '"user_rating":5' -X PATCH "${JSON[@]}" -d '{"user_rating":5}' "${BASE}/runs/${SCORING}"
expect 200 '"agreement_rate":' "${BASE}/ai/models/stats"
# Today's AI budget (specs/123-daily-ai-budget/spec.md). The stub's runs above cost nothing and are never held.
expect 200 '"spent_usd":' "${BASE}/ai/budget"
if [[ "$(jq -r '[.held_runs >= 0, (.resume_at | endswith("T00:00:00Z"))] | @csv' "${BODY}")" != 'true,true' ]]; then
    echo "FAILED: the budget should count what waits and say when the next day begins: $(cat "${BODY}")"
    exit 1
fi
# Reports on the models name no company (specs/094-model-report-counts/spec.md).
expect 200 '"findings":' "${BASE}/reports/models?ai_model_id=${STUB}"
expect 400 '"error":' "${BASE}/reports/models?since=yesterday"
# The findings one by one (specs/095-model-report-findings/spec.md): this run's are the newest.
expect 200 '"explanation":' "${BASE}/reports/models/findings?ai_model_id=${STUB}&limit=100"
if jq -e 'any(.items[]; has("company_id") or has("ai_run_id"))' "${BODY}" > /dev/null; then
    echo "FAILED: a finding names its company or run"
    exit 1
fi
expect 200 '"kind":"RESEARCH"' "${BASE}/companies/${ID}/runs"
# With apply false nothing reaches the company, and its facts wait for a person. The research is scored all the same.
expect 202 '"run_ids"' -X POST "${JSON[@]}" -d "{\"kind\":\"RESEARCH\",\"ai_model_ids\":[\"${STUB}\"],\"apply\":false}" "${BASE}/companies/${ID}/runs"
TRIED=$(jq -r '.run_ids[0]' "${BODY}")
TRIED_SCORING=$(jq -r '.run_ids[1]' "${BODY}")
for attempt in $(seq "${QUEUE_CHECKS}"); do
    expect 200 '"kind":"SCORING"' "${BASE}/runs/${TRIED_SCORING}" > /dev/null
    STATUS=$(jq -r '.status' "${BODY}")
    [[ "${STATUS}" == "SUCCEEDED" || "${STATUS}" == "FAILED" ]] && break
    sleep 2
done
expect 200 '"status":"SUCCEEDED"' "${BASE}/runs/${TRIED_SCORING}"
expect 200 '"applied_at":null' "${BASE}/runs/${TRIED_SCORING}"
expect 200 '"decision":"PROPOSED"' "${BASE}/runs/${TRIED}"
expect 200 '"decision":"ACCEPTED"' -X POST "${JSON[@]}" -d '{"all":"ACCEPTED"}' "${BASE}/runs/${TRIED}/facts/decide"
# A question a person keeps empty, and then hands back to automation. The hand-back of a fact is called for a
# key that holds nothing, so that it removes nothing.
EMPTY=$(curl -sS -H "CF-Access-Client-Id: ${ACCESS_CLIENT_ID}" -H "CF-Access-Client-Secret: ${ACCESS_CLIENT_SECRET}" "${BASE}/companies/${ID}/answers" | jq -r '[.items[] | select(.value == null)][0].id')
expect 200 '"fit_score":' -X PUT "${JSON[@]}" -d "{\"answers\":[{\"criterion_id\":\"${EMPTY}\",\"clear\":true}]}" "${BASE}/companies/${ID}/answers"
expect 200 '"cleared_at":"2' "${BASE}/companies/${ID}/answers"
expect 200 '"fit_score":' -X PUT "${JSON[@]}" -d "{\"answers\":[{\"criterion_id\":\"${EMPTY}\",\"automatic\":true}]}" "${BASE}/companies/${ID}/answers"
expect 200 '"items":\[\]' "${BASE}/companies/${ID}/facts/cleared"
expect 200 '"items":\[\]' -X POST "${JSON[@]}" -d '{"key":"smoke_holds_nothing"}' "${BASE}/companies/${ID}/facts/automatic"

# A measured criterion is answered by code from its fact, whatever the model says
# (specs/021-measured-criteria/spec.md). "Is the site fast?" is YES at a PageSpeed score of 90 or more.
expect 201 '"key":"pagespeed_mobile"' -X POST "${JSON[@]}" -d '{"key":"pagespeed_mobile","value":95}' "${BASE}/companies/${ID}/facts"
expect 202 '"run_ids"' -X POST "${JSON[@]}" -d "{\"kind\":\"SCORING\",\"ai_model_ids\":[\"${STUB}\"]}" "${BASE}/companies/${ID}/runs"
MEASURED=$(jq -r '.run_ids[0]' "${BODY}")
for attempt in $(seq "${QUEUE_CHECKS}"); do
    expect 200 '"kind":"SCORING"' "${BASE}/runs/${MEASURED}" > /dev/null
    STATUS=$(jq -r '.status' "${BODY}")
    [[ "${STATUS}" == "SUCCEEDED" || "${STATUS}" == "FAILED" ]] && break
    sleep 2
done
expect 200 '"status":"SUCCEEDED"' "${BASE}/runs/${MEASURED}"
expect 200 'Measured, not judged: the fact pagespeed_mobile is 95, and 90 or more is YES.' "${BASE}/runs/${MEASURED}"
# The stub is switched off again, as it is in production: the preview's settings must not drift away
# from production's because a test ran.
stub_off

# The Today view (specs/006-today/spec.md). The overdue task is marked done at the end, so the
# tasks of earlier runs do not fill the list.
expect 201 '"due_date":"2020-01-01"' -X POST "${JSON[@]}" \
    -d "{\"title\":\"Smoke overdue\",\"company_id\":\"${ID}\",\"due_date\":\"2020-01-01\"}" "${BASE}/tasks"
OVERDUE=$(jq -r '.id' "${BODY}")
expect 200 '"title":"Smoke overdue"' "${BASE}/today"
for name in tasks_overdue tasks_due leads_unscored top_leads deals_without_task agreements_renewing runs_in_progress; do
    jq -e --arg name "${name}" '.[$name] | type == "array"' "${BODY}" > /dev/null || { echo "FAILED: /today has no list ${name}"; exit 1; }
done
jq -e '.totals.tasks_overdue >= 1' "${BODY}" > /dev/null || { echo "FAILED: /today does not count its lists"; exit 1; }
expect 200 '"total":' "${BASE}/companies?limit=1"
jq -e '.total >= 1 and (.items | length) == 1' "${BODY}" > /dev/null || { echo "FAILED: a page does not count its list"; exit 1; }
expect 200 '"totals":' "${BASE}/today?limit=1&cursor=1"
expect 200 '"top_leads":' "${BASE}/today"
jq -e 'all(.top_leads[]; has("need_service"))' "${BODY}" > /dev/null || { echo "FAILED: a top lead of /today has no need_service"; exit 1; }
expect 200 '"status":"DONE"' -X PATCH "${JSON[@]}" -d '{"status":"DONE"}' "${BASE}/tasks/${OVERDUE}"

# Cross-Origin Resource Sharing (specs/017-cors/spec.md): only an origin in ALLOWED_ORIGINS is echoed.
# header <yes|no> <text>: the response headers of the last call must, or must not, contain the text.
header() {
    if grep -qi "$2" "${HEAD}"; then found=yes; else found=no; fi
    if [[ "${found}" != "$1" ]]; then
        echo "FAILED: response header '$2' present: ${found}, expected: $1"
        exit 1
    fi
    echo "ok: header $2: $1"
}
ORIGIN=$(jq -r '.env.preview.vars.ALLOWED_ORIGINS' wrangler.jsonc | cut -d, -f1)
expect 200 '"role":"ADMIN"' -H "Origin: ${ORIGIN}" "${BASE}/me"
header yes "^access-control-allow-origin: ${ORIGIN}"
header yes "^access-control-allow-credentials: true"
expect 200 '"role":"ADMIN"' -H "Origin: https://not-allowed.invalid" "${BASE}/me"
header no "^access-control-allow-origin"
# A preflight (OPTIONS) is not checked here: Cloudflare Access answers it with 403 before the API
# sees it, even with the service token, until the setting in MANUAL-TASKS.md is turned on.

# CSV import (specs/013-csv-import/spec.md): three rows, of which one repeats a website and one has no company.
TAG="imp${RANDOM}${RANDOM}"
CSV=$(printf 'Company,Website,First Name,Last Name,Email,Founded\nImport One,https://www.%s.example,Ann,Lee,ann@%s.example,1999\nImport Two,%s.example,,,,\n,,Bob,,,\n' "${TAG}" "${TAG}" "${TAG}")
expect 200 '"First Name":"contact.name"' -X POST -H 'Content-Type: application/json' \
    -d "$(jq -n --arg csv "${CSV}" '{csv: $csv}')" "${BASE}/imports/preview"
expect 400 '"error":"BAD_REQUEST"' -X POST -H 'Content-Type: application/json' \
    -d "$(jq -n --arg csv "${CSV}" '{pipeline_test: true, csv: $csv, mapping: {Email: "contact.email"}}')" "${BASE}/imports"
MAPPING='{"Company":"company.name","Website":"company.website","First Name":"contact.name","Last Name":"contact.name","Email":"contact.email","Founded":"fact"}'
expect 202 '"id"' -X POST -H 'Content-Type: application/json' \
    -d "$(jq -n --arg csv "${CSV}" --argjson mapping "${MAPPING}" '{pipeline_test: true, csv: $csv, file_name: "smoke.csv", mapping: $mapping}')" "${BASE}/imports"
IMPORT=$(jq -r '.id' "${BODY}")
for _ in $(seq "${QUEUE_CHECKS}"); do
    expect 200 '"row_count":3' "${BASE}/imports/${IMPORT}" > /dev/null
    [[ "$(jq -r '.status' "${BODY}")" != "RUNNING" ]] && break
    sleep 2
done
expect 200 '"status":"DONE"' "${BASE}/imports/${IMPORT}"
expect 200 '"finished_at":"20' "${BASE}/imports/${IMPORT}"
if [[ "$(jq -c '[.created_count, .duplicate_count, .error_count, .duplicates[0].row, .duplicates[0].of_row, .errors[0].row]' "${BODY}")" != "[1,1,1,3,2,4]" ]]; then
    echo "FAILED: the import counted $(cat "${BODY}")"
    exit 1
fi
echo "ok: the import created 1 company, and reported row 3 as a duplicate and row 4 as an error"
expect 200 "\"id\":\"${IMPORT}\"" "${BASE}/imports?limit=200"
jq -e --arg id "${IMPORT}" '.items[] | select(.id == $id) | .status == "DONE"' "${BODY}" > /dev/null || { echo "FAILED: the list does not show the import as DONE"; exit 1; }
expect 200 '"source":"CSV"' "${BASE}/companies?q=${TAG}"
IMPORTED=$(jq -r --arg d "${TAG}.example" '.items[] | select(.domain == $d) | .id' "${BODY}")
expect 200 '"name":"Ann Lee"' "${BASE}/companies/${IMPORTED}/contacts"
expect 200 '"key":"founded"' "${BASE}/companies/${IMPORTED}/facts"
expect 404 '"error":"NOT_FOUND"' "${BASE}/imports/00000000-0000-4000-8000-00000000dead"

# Machine methods (specs/014-machine-methods/spec.md), through the endpoint door. The Service Binding
# door runs the same code; no outside caller can reach it, so it is not called here.
JSON=(-X POST -H 'Content-Type: application/json')
MTAG="lead${RANDOM}${RANDOM}"
LEAD="{\"pipeline_test\":true,\"source\":\"CONTACT_US\",\"source_ref\":\"row-${MTAG}\",\"website\":\"https://www.${MTAG}.example\",\"contact\":{\"name\":\"Mia Lead\",\"email\":\"mia@${MTAG}.example\"},\"note\":\"Please call me\",\"facts\":[{\"key\":\"Has website\",\"value\":\"yes\"}]}"
expect 201 '"created":true' "${JSON[@]}" -d "${LEAD}" "${BASE}/machine/leads"
LEAD_ID=$(jq -r '.company_id' "${BODY}")
# The same lead again matches on the domain: no second company, and the same person is not added twice.
expect 200 "\"company_id\":\"${LEAD_ID}\",\"created\":false" "${JSON[@]}" -d "${LEAD}" "${BASE}/machine/leads"
# No website this time: it matches on the source and its reference.
expect 200 "\"company_id\":\"${LEAD_ID}\",\"created\":false" "${JSON[@]}" \
    -d "{\"pipeline_test\":true,\"source\":\"CONTACT_US\",\"source_ref\":\"row-${MTAG}\",\"contact\":{\"name\":\"Ned Other\"}}" "${BASE}/machine/leads"
# A lead with no website is one company, however often it is sent, and the database holds it so
# (specs/071-audit-quality-fixes/spec.md): a second company with its source and reference is refused.
LONE="{\"pipeline_test\":true,\"source\":\"CONTACT_US\",\"source_ref\":\"lone-${MTAG}\",\"contact\":{\"email\":\"lone@${MTAG}.example\"}}"
expect 201 '"created":true' "${JSON[@]}" -d "${LONE}" "${BASE}/machine/leads"
expect 200 '"created":false' "${JSON[@]}" -d "${LONE}" "${BASE}/machine/leads"
expect 409 '"error":"CONFLICT"' "${JSON[@]}" -d "{\"pipeline_test\":true,\"source\":\"CONTACT_US\",\"source_ref\":\"lone-${MTAG}\",\"name\":\"Second ${MTAG}\"}" "${BASE}/companies"
expect 200 '"source":"CONTACT_US"' "${BASE}/companies/${LEAD_ID}"
expect 200 '"name":"Ned Other"' "${BASE}/companies/${LEAD_ID}/contacts"
if [[ "$(jq -c '[(.items | length), ([.items[] | select(.is_primary == 1)] | length)]' "${BODY}")" != "[2,1]" ]]; then
    echo "FAILED: the lead should have two contacts, one of them primary: $(cat "${BODY}")"
    exit 1
fi
echo "ok: the lead has two contacts, one of them primary"
expect 200 '"body":"A message came with the lead: Please call me"' "${BASE}/companies/${LEAD_ID}/activities?kind=SYSTEM"
expect 200 '"added":2' "${JSON[@]}" \
    -d "{\"domain\":\"${MTAG}.example\",\"source\":\"GRASS_SPIDER\",\"facts\":[{\"key\":\"registrar\",\"value\":\"Example Registrar\"},{\"key\":\"mx\",\"value\":\"none\"}]}" "${BASE}/machine/facts"
expect 200 '"source":"GRASS_SPIDER"' "${BASE}/companies/${LEAD_ID}/facts?key=registrar"
expect 200 '"source":"CONTACT_US"' "${BASE}/companies/${LEAD_ID}/facts?key=has_website"
expect 404 '"error":"NOT_FOUND"' "${JSON[@]}" -d '{"domain":"no-such-zz9.example","source":"API","facts":[{"key":"a","value":"b"}]}' "${BASE}/machine/facts"
expect 400 '"error":"BAD_REQUEST"' "${JSON[@]}" -d '{"pipeline_test":true,"name":"No source"}' "${BASE}/machine/leads"
expect 400 '"error":"BAD_REQUEST"' "${JSON[@]}" -d '{"pipeline_test":true,"source":"NO_SUCH_SOURCE","name":"Bad source"}' "${BASE}/machine/leads"
# A person and nothing else: the company is named after them.
expect 201 '"created":true' "${JSON[@]}" -d "{\"pipeline_test\":true,\"source\":\"CONTACT_US\",\"contact\":{\"name\":\"Solo ${MTAG}\"}}" "${BASE}/machine/leads"
SOLO_ID=$(jq -r '.company_id' "${BODY}")
expect 200 "\"name\":\"Solo ${MTAG}\"" "${BASE}/companies/${SOLO_ID}"
# Two businesses with pages on one platform are two companies (specs/033-audit-fixes/spec.md): the PLATFORM_PAGE_HOST
# screening rules name the sites (specs/125-run-rules/spec.md).
expect 200 '"value":"facebook.com"' "${BASE}/screen-rules?purpose=PLATFORM_PAGE_HOST&limit=200"
expect 201 '"created":true' "${JSON[@]}" -d "{\"pipeline_test\":true,\"source\":\"CONTACT_US\",\"website\":\"https://www.facebook.com/joes-${MTAG}\",\"contact\":{\"name\":\"Joe ${MTAG}\"}}" "${BASE}/machine/leads"
expect 201 '"created":true' "${JSON[@]}" -d "{\"pipeline_test\":true,\"source\":\"CONTACT_US\",\"website\":\"https://www.facebook.com/anns-${MTAG}\",\"contact\":{\"name\":\"Ann ${MTAG}\"}}" "${BASE}/machine/leads"
expect 200 '"domain":null' "${BASE}/companies/$(jq -r '.company_id' "${BODY}")"
# Braces in a name and a website that is not an address are stored as given. The scheduler runs
# further down still report no failed step: neither stops the digest or the uptime checks.
expect 201 '"created":true' "${JSON[@]}" -d "{\"pipeline_test\":true,\"source\":\"CONTACT_US\",\"name\":\"Braces {{x ${MTAG}\",\"website\":\"${MTAG}.example]\"}" "${BASE}/machine/leads"

# The scheduler and notifications (specs/015-scheduler-and-notifications/spec.md). The preview pays for
# models and sends real email, as production does. The pipeline does neither: every agreement it creates
# carries pipeline_test, and each of its scheduler runs says pipeline=true, which acts on those
# agreements alone and makes no digest (specs/074-prev-like-prod/spec.md). A unit test holds both. The dates leave a margin of days, so the time zone
# of the machine that runs this does not matter.
# The preview's hourly run is not marked and can start at any moment, and it may do this test's work
# first. A step therefore checks what is stored, never what its own run counted (a count of 0 is the one
# exception, because another run cannot add to it). A unit test holds it (specs/076-smoke-scheduler-race/spec.md).
STAG="sched${RANDOM}${RANDOM}"
# The company has a website, so its agreements are of its property and the proposals job has a property to research
# (specs/126-properties/spec.md).
expect 201 '"stage":"LEAD"' "${JSON[@]}" -d "{\"pipeline_test\":true,\"name\":\"Scheduler ${STAG}\",\"website\":\"https://sched-${STAG}.example\"}" "${BASE}/companies"
SCO=$(jq -r '.id' "${BODY}")
expect 201 '"status":"ACTIVE"' "${JSON[@]}" \
    -d "{\"company_id\":\"${SCO}\",\"type\":\"MSA\",\"title\":\"Renewing ${STAG}\",\"pipeline_test\":true,\"status\":\"ACTIVE\",\"end_date\":\"$(date -u -d '+10 days' +%F)\",\"renewal_notice_days\":30,\"renewal_policy\":\"APPROVAL\",\"end_basis\":\"SIGNED_CONTRACT\",\"term_months\":6}" "${BASE}/agreements"
RENEWING=$(jq -r '.id' "${BODY}")
expect 201 '"status":"ACTIVE"' "${JSON[@]}" \
    -d "{\"company_id\":\"${SCO}\",\"type\":\"MSA\",\"title\":\"Ended ${STAG}\",\"pipeline_test\":true,\"status\":\"ACTIVE\",\"end_date\":\"$(date -u -d '-3 days' +%F)\",\"renewal_policy\":\"APPROVAL\",\"end_basis\":\"INTERNAL_DECISION\",\"end_basis_reason\":\"Smoke test\",\"term_months\":6}" "${BASE}/agreements"
ENDED=$(jq -r '.id' "${BODY}")
expect 201 '"status":"ACTIVE"' "${JSON[@]}" \
    -d "{\"company_id\":\"${SCO}\",\"type\":\"SOW\",\"title\":\"Project ${STAG}\",\"pipeline_test\":true,\"status\":\"ACTIVE\",\"end_date\":\"$(date -u -d '-3 days' +%F)\",\"renewal_policy\":\"ONE_TIME\",\"end_basis\":\"SIGNED_CONTRACT\"}" "${BASE}/agreements"
PROJECT=$(jq -r '.id' "${BODY}")
# The uptime checker (specs/026-uptime-checker/spec.md). A name under .example never resolves, so
# the check is down whatever the network does, and no real site is called.
expect 201 '"stage":"LEAD"' "${JSON[@]}" -d "{\"pipeline_test\":true,\"name\":\"Uptime ${STAG}\",\"website\":\"https://www.up-${STAG}.example\"}" "${BASE}/companies"
UPCO=$(jq -r '.id' "${BODY}")
# No check count is expected here: the hourly run may have checked the site already.
expect 200 '"measuring":true' "${BASE}/companies/${UPCO}/uptime"
# Each property has its own checks and logo (specs/126-properties/spec.md, Part 2d): a second property of the company
# is measured apart from its primary property.
expect 201 '"kind":"OWN_SUBDOMAIN"' -X POST "${JSON[@]}" -d "{\"website\":\"https://shop.up-${STAG}.example\"}" "${BASE}/companies/${UPCO}/properties"
UPSHOP=$(jq -r '.id' "${BODY}")
expect 200 '"measuring":true' "${BASE}/companies/${UPCO}/uptime?property_id=${UPSHOP}"
expect 200 '"failed":\[\]' -X POST "${BASE}/scheduler/run?pipeline=true"
# Whichever run did the work, its records are stored when this run returns. Only the alert's email may
# still be on its way, when the other run is the one sending it.
ALERT="${BASE}/notifications?kind=RENEWAL_ALERT&agreement_id=${RENEWING}"
for attempt in $(seq "${QUEUE_CHECKS}"); do
    expect 200 '"items"' "${ALERT}" > /dev/null
    [[ "$(jq -r '.items | length' "${BODY}")" -ge 1 && "$(jq -r '.items[0].status' "${BODY}")" != "QUEUED" ]] && break
    sleep 2
done
expect 200 "\"subject\":\"PREV: Renewal: Renewing ${STAG} ends" "${ALERT}"
expect 200 '"status":"STUBBED"' "${ALERT}"
# The new lead's site was checked once, and the share of successful checks is stored as a fact.
expect 200 '"checks":1' "${BASE}/companies/${UPCO}/uptime"
if [[ "$(jq -c '[.percent == 0, .up, .measuring, .items[0].up, (.items[0].detail | length > 0)]' "${BODY}")" != "[true,0,true,0,true]" ]]; then
    echo "FAILED: one failed check, still measuring, was expected: $(cat "${BODY}")"
    exit 1
fi
expect 200 '"source":"UPTIME_CHECK"' "${BASE}/companies/${UPCO}/facts?key=uptime_percent"
expect 200 '"checks":1' "${BASE}/companies/${UPCO}/uptime?property_id=${UPSHOP}"
expect 200 "\"property_id\":\"${UPSHOP}\"" "${BASE}/companies/${UPCO}/facts?key=uptime_percent&property_id=${UPSHOP}"
# A company with no website has a property with no website (decision 28), which cannot be measured, and an unknown
# company is not found.
expect 201 '"stage":"LEAD"' "${JSON[@]}" -d "{\"pipeline_test\":true,\"name\":\"No site ${STAG}\"}" "${BASE}/companies"
NOSITE=$(jq -r '.id' "${BODY}")
expect 200 '"kind":"NO_WEBSITE"' "${BASE}/companies/${NOSITE}/properties"
expect 409 '"error":"CONFLICT"' -X POST "${BASE}/companies/${NOSITE}/uptime"
expect 404 '"error":"NOT_FOUND"' "${BASE}/companies/00000000-0000-4000-8000-00000000dead/uptime"
# Pending work (specs/127-pending-data/spec.md): the uptime company is still measured, so its daily checks are pending,
# and the company list counts it and finds it with the filter pending.
expect 200 '"kind":"UPTIME"' "${BASE}/companies/${UPCO}/pending"
expect 200 '"reason":"NEXT_CHECK"' "${BASE}/companies/${UPCO}/pending"
expect 200 "\"id\":\"${UPCO}\"" "${BASE}/companies?q=up-${STAG}&pending=PENDING"
expect 200 '"pending":{"items":\[{"value":"PENDING"' "${BASE}/companies/facets?q=up-${STAG}"
expect 404 '"error":"NOT_FOUND"' "${BASE}/companies/00000000-0000-4000-8000-00000000dead/pending"
# The logo (specs/102-company-logo/spec.md). A scheduler run looked for the icon of the new lead's site,
# this one or the hourly one. A name under .example has none, so the result is recorded with no logo.
expect 200 "\"logo_website\":\"https://www.up-${STAG}.example\"" "${BASE}/companies/${UPCO}"
expect 200 '"logo_at":null' "${BASE}/companies/${UPCO}"
expect 404 '"error":"NOT_FOUND"' "${BASE}/companies/${UPCO}/logo"
expect 404 '"error":"NOT_FOUND"' "${BASE}/companies/${UPCO}/logo?property_id=${UPSHOP}"
# A person asks again, in every run, so that the call's answer is compared with the contract in every run
# (the test company below is asked only until it has its logo). A name under .example still has no icon.
expect 200 '"logo_at":null' -X POST "${BASE}/companies/${UPCO}/logo"
expect 409 '"error":"CONFLICT"' -X POST "${BASE}/companies/${NOSITE}/logo"
# A logo that is served needs a real site with an icon. One company holds it and is used again by every
# run, as in test-ai.sh, so the site is asked only until its icon is stored: by the run that finds none.
expect 200 '"items"' "${BASE}/companies?q=mozilla.org"
LOGOCO=$(jq -r '[.items[] | select(.domain == "mozilla.org")][0].id // empty' "${BODY}")
if [[ -z "${LOGOCO}" ]]; then
    expect 201 '"domain":"mozilla.org"' "${JSON[@]}" -d '{"pipeline_test":true,"name":"Logo test","website":"https://www.mozilla.org"}' "${BASE}/companies"
    LOGOCO=$(jq -r '.id' "${BODY}")
fi
expect 200 '"logo_website"' "${BASE}/companies/${LOGOCO}"
# The site may not answer once: it is asked up to three times before the step fails.
for attempt in 1 2 3; do
    [[ "$(jq -r '.logo_at // empty' "${BODY}")" != "" ]] && break
    expect 200 '"logo_at"' -X POST "${BASE}/companies/${LOGOCO}/logo"
done
if [[ "$(jq -r '.logo_at // empty' "${BODY}")" == "" ]]; then
    echo "FAILED: no icon of www.mozilla.org could be stored in three tries" >&2
    exit 1
fi
expect 200 '' "${BASE}/companies/${LOGOCO}/logo"
if ! grep -qi '^content-type: image/' "${HEAD}"; then
    echo "FAILED: the logo was not answered as an image: $(grep -i '^content-type' "${HEAD}")" >&2
    exit 1
fi
expect 200 '"status":"EXPIRED"' "${BASE}/agreements/${ENDED}"
expect 200 '"status":"COMPLETED"' "${BASE}/agreements/${PROJECT}"
# Service proposals (specs/025-service-proposals/spec.md). Completing the one-time agreement queued
# its job. The agreement carries pipeline_test, so the job uses the stub model and the stub provider:
# no model is paid and no email is sent. A second start soon after is refused (specs/036-proposals-once/spec.md), and
# says when the job was started and when it finished. A fresh job is then started by hand.
PROPOSALS="${BASE}/notifications?kind=SERVICE_PROPOSALS&agreement_id=${PROJECT}"
for wanted in 1 2; do
    for attempt in $(seq "${QUEUE_CHECKS}"); do
        expect 200 '"items"' "${PROPOSALS}" > /dev/null
        [[ "$(jq -r '.items | length' "${BODY}")" -ge "${wanted}" ]] && break
        sleep 2
    done
    if [[ "$(jq -r '.items | length' "${BODY}")" -lt "${wanted}" ]]; then
        echo "FAILED: proposals email ${wanted} was not stored: $(cat "${BODY}")"
        exit 1
    fi
    echo "ok: proposals email ${wanted} was stored after ${attempt} checks"
    expect 200 "\"subject\":\"PREV: Proposals for Scheduler ${STAG}\"" "${PROPOSALS}"
    if [[ "$(jq -c '[.items[] | (.status == "STUBBED" and (.body | contains("failed") | not) and (.body | contains("Research with")) and (.body | contains("Scoring with")))] | all' "${BODY}")" != "true" ]]; then
        echo "FAILED: a proposals email should be stubbed, list its runs, and say nothing of a failed run: $(cat "${BODY}")"
        exit 1
    fi
    if [[ "${wanted}" == "1" ]]; then
        expect 200 '"proposals_started_at":"2' "${BASE}/agreements/${PROJECT}"
        expect 409 '"finished_at":"2' -X POST "${BASE}/agreements/${PROJECT}/proposals"
        expect 202 '"queued":true' -X POST "${BASE}/agreements/${PROJECT}/proposals?fresh=true"
    fi
done
echo "ok: the proposals emails came from fresh stub runs"
expect 200 '"provider":"STUB"' "${BASE}/companies/${SCO}/runs"
# An A/B test of a chosen result (specs/073-no-approval/spec.md). The agreement carries pipeline_test, so its email
# is stubbed whatever the options say. A second start of the same choice is refused.
CHOSEN=$(jq -r '[.items[] | select(.kind == "SCORING" and .status == "SUCCEEDED")][0].id' "${BODY}")
expect 400 '"error":"BAD_REQUEST"' -X POST "${BASE}/agreements/${PROJECT}/proposals?test=true"
expect 202 '"queued":true' -X POST "${BASE}/agreements/${PROJECT}/proposals?run_id=${CHOSEN}&test=true"
expect 409 '"error":"CONFLICT"' -X POST "${BASE}/agreements/${PROJECT}/proposals?run_id=${CHOSEN}&test=true"
TESTS="${BASE}/notifications?kind=CHOSEN_PROPOSALS&agreement_id=${PROJECT}"
for attempt in $(seq "${QUEUE_CHECKS}"); do
    expect 200 '"items"' "${TESTS}" > /dev/null
    [[ "$(jq -r '.items | length' "${BODY}")" -ge 1 && "$(jq -r '.items[0].status' "${BODY}")" != "QUEUED" ]] && break
    sleep 2
done
expect 200 '"subject":"PREV: TEST: Proposals for ' "${TESTS}"
expect 200 '"status":"STUBBED"' "${TESTS}"
expect 200 '"scored_at":"2' "${BASE}/companies/${SCO}/proposals"
expect 404 '"error":"NOT_FOUND"' "${BASE}/companies/00000000-0000-4000-8000-00000000dead/proposals"
expect 404 '"error":"NOT_FOUND"' -X POST "${BASE}/agreements/00000000-0000-4000-8000-00000000dead/proposals"
expect 409 '"error":"CONFLICT"' -X POST "${JSON[@]}" -d '{"end_date":"2030-01-01"}' "${BASE}/agreements/${ENDED}/renewal"
expect 200 "It ended on" "${BASE}/companies/${SCO}/activities?kind=SYSTEM"
expect 200 "\"title\":\"Renewal: Renewing ${STAG}\"" "${BASE}/tasks?company_id=${SCO}"
# A second run makes no second alert and no second task.
expect 200 '"failed":\[\]' -X POST "${BASE}/scheduler/run?pipeline=true"
expect 200 '"next_cursor":null' "${BASE}/notifications?kind=RENEWAL_ALERT&agreement_id=${RENEWING}"
if [[ "$(jq -c '.items | length' "${BODY}")" != "1" ]]; then
    echo "FAILED: one alert was expected: $(cat "${BODY}")"
    exit 1
fi
echo "ok: the second run made no second alert"
# The second run made no second uptime check: a site is checked once a day.
expect 200 '"checks":1' "${BASE}/companies/${UPCO}/uptime"
# A person starts a measurement. It is started on a new company with no checks yet, so nothing is replaced.
expect 201 '"stage":"LEAD"' "${JSON[@]}" -d "{\"pipeline_test\":true,\"name\":\"Uptime by hand ${STAG}\",\"website\":\"https://www.hand-${STAG}.example\"}" "${BASE}/companies"
expect 200 '"checks":1' -X POST "${BASE}/companies/$(jq -r '.id' "${BODY}")/uptime"
# Approving the renewal moves the end date forward by the term, records it, and closes the task.
# The approval names the end date it is for. One with no date is refused, and so is a second one
# for the same date: the agreement no longer ends then, so no second term is added.
expect 200 '"renewal_policy":"APPROVAL"' "${BASE}/agreements/${RENEWING}"
ENDS=$(jq -r '.end_date' "${BODY}")
expect 400 '"error":"BAD_REQUEST"' -X POST "${JSON[@]}" -d '{}' "${BASE}/agreements/${RENEWING}/renewal"
expect 200 '"status":"ACTIVE"' -X POST "${JSON[@]}" -d "{\"end_date\":\"${ENDS}\"}" "${BASE}/agreements/${RENEWING}/renewal"
RENEWED=$(jq -r '.end_date' "${BODY}")
expect 409 '"error":"CONFLICT"' -X POST "${JSON[@]}" -d "{\"end_date\":\"${ENDS}\"}" "${BASE}/agreements/${RENEWING}/renewal"
expect 200 "\"end_date\":\"${RENEWED}\"" "${BASE}/agreements/${RENEWING}"
if [[ "$(jq -r '.end_date' "${BODY}")" < "$(date -u -d '+5 months' +%F)" ]]; then
    echo "FAILED: the end date should be about six months later: $(cat "${BODY}")"
    exit 1
fi
echo "ok: the renewal moved the end date forward by the term"
expect 200 "has been approved for 6 months. The end date has changed from" "${BASE}/companies/${SCO}/activities?kind=SYSTEM"
expect 200 '"status":"DONE"' "${BASE}/tasks?status=ALL&company_id=${SCO}"
# The renewal kept the day of the month the term ended on, so a later renewal goes back to it after a
# short month. An end date set by hand empties it (specs/061-renewal-day/spec.md).
expect 200 "\"renewal_day\":$((10#${ENDS:8:2}))[,}]" "${BASE}/agreements/${RENEWING}"
expect 200 '"renewal_day":null' -X PATCH -H 'Content-Type: application/json' -d "{\"end_date\":\"$(date -u -d "${RENEWED} +1 day" +%F)\"}" "${BASE}/agreements/${RENEWING}"

# Screening rules (specs/125-run-rules/spec.md). The built-in rules hold the reserved names, and a built-in rule takes
# active alone. The rule this run adds is turned off from the start and names a domain under .example that nothing
# uses, so it changes nothing; it stays, as every test record does (specs/030-keep-preview-data/spec.md).
expect 200 '"built_in":1' "${BASE}/screen-rules?purpose=RESEARCH&active=true"
BUILT_IN=$(jq -r '[.items[] | select(.built_in == 1)][0].id' "${BODY}")
expect 400 '"error":"BAD_REQUEST"' -X PATCH -H 'Content-Type: application/json' -d '{"value":"other.example"}' "${BASE}/screen-rules/${BUILT_IN}"
expect 400 '"error":"BAD_REQUEST"' -X POST -H 'Content-Type: application/json' -d '{"purpose":"RESEARCH","subject":"DOMAIN","match_type":"UNDER","effect":"BLOCK","value":"Not A Name"}' "${BASE}/screen-rules"
expect 201 '"active":0' -X POST -H 'Content-Type: application/json' \
    -d "{\"purpose\":\"RESEARCH\",\"subject\":\"DOMAIN\",\"match_type\":\"EXACT\",\"effect\":\"ALLOW\",\"value\":\"rule-${RUN}.example\",\"active\":false,\"note\":\"Smoke test ${RUN}\"}" "${BASE}/screen-rules"
RULE=$(jq -r '.id' "${BODY}")
expect 409 '"error":"CONFLICT"' -X POST -H 'Content-Type: application/json' \
    -d "{\"purpose\":\"RESEARCH\",\"subject\":\"DOMAIN\",\"match_type\":\"EXACT\",\"effect\":\"ALLOW\",\"value\":\"rule-${RUN}.example\",\"active\":false}" "${BASE}/screen-rules"
expect 200 "\"note\":\"Smoke test ${RUN}, checked\"" -X PATCH -H 'Content-Type: application/json' -d "{\"note\":\"Smoke test ${RUN}, checked\"}" "${BASE}/screen-rules/${RULE}"
expect 200 '"active":0' "${BASE}/screen-rules?active=false&purpose=RESEARCH"

# Settings (specs/016-settings/spec.md). A change is put back, so the preview keeps its values.
expect 200 '"key":"digest.hour_local"' "${BASE}/settings"
ROWS=$(jq -r '.items[] | select(.key == "import.max_rows") | .value' "${BODY}")
PATCH=(-X PATCH -H 'Content-Type: application/json')
expect 200 "\"value\":\"$((ROWS + 1))\"" "${PATCH[@]}" -d "{\"import.max_rows\":$((ROWS + 1))}" "${BASE}/settings"
expect 200 "\"value\":\"${ROWS}\"" "${PATCH[@]}" -d "{\"import.max_rows\":\"${ROWS}\"}" "${BASE}/settings"
expect 400 '"error":"BAD_REQUEST"' "${PATCH[@]}" -d '{"no.such.setting":"1"}' "${BASE}/settings"
expect 400 '"error":"BAD_REQUEST"' "${PATCH[@]}" -d '{"digest.hour_local":"25"}' "${BASE}/settings"
# A number is written in the digits 0 to 9 (specs/047-right-status/spec.md): a superscript two and
# Arabic-Indic digits are refused, not answered 500 or stored as typed.
expect 400 '"error":"BAD_REQUEST"' "${PATCH[@]}" -d '{"digest.hour_local":"\u00b2"}' "${BASE}/settings"
expect 400 '"error":"BAD_REQUEST"' "${PATCH[@]}" -d '{"digest.hour_local":"\u0661\u0660"}' "${BASE}/settings"
expect 400 '"error":"BAD_REQUEST"' "${PATCH[@]}" -d '{"digest.time_zone":"Mars/Olympus_Mons"}' "${BASE}/settings"
expect 400 '"error":"BAD_REQUEST"' "${PATCH[@]}" -d '{"digest.recipient":"Some One <not an address>"}' "${BASE}/settings"
expect 400 '"error":"BAD_REQUEST"' "${PATCH[@]}" -d '{"ai.default_scoring_model":"no-such-model"}' "${BASE}/settings"
# One bad value refuses the whole change: the good one beside it is not stored.
expect 400 '"error":"BAD_REQUEST"' "${PATCH[@]}" -d "{\"import.max_rows\":$((ROWS + 7)),\"score.min_confidence\":101}" "${BASE}/settings"
expect 200 "\"value\":\"${ROWS}\"" "${BASE}/settings"

# The request for a rescoring (specs/034-rescore-retry/spec.md). A threshold change records
# the request with the change, and the rescoring after it clears it. The threshold is put back.
# The switch is ON for this: an earlier run that stopped halfway may have left it OFF.
expect 200 '"key":"rescore.auto","value":"ON"' -X PATCH -H 'Content-Type: application/json' -d '{"rescore.auto":"ON"}' "${BASE}/settings"
MINC=$(jq -r '.items[] | select(.key == "score.min_confidence") | .value' "${BODY}")
expect 200 '"key":"rescore.requested","value":"2' "${PATCH[@]}" -d "{\"score.min_confidence\":$((MINC > 0 ? MINC - 1 : 1))}" "${BASE}/settings"
rescored
expect 200 '"key":"rescore.requested","value":"2' "${PATCH[@]}" -d "{\"score.min_confidence\":\"${MINC}\"}" "${BASE}/settings"
rescored
# The request and the count are state that Carmen alone writes (specs/115-audit7/spec.md).
expect 400 '"error":"BAD_REQUEST"' "${PATCH[@]}" -d "{\"rescore.requested\":\"smoke ${STAG}\"}" "${BASE}/settings"
expect 400 '"error":"BAD_REQUEST"' "${PATCH[@]}" -d '{"rescore.failures":"2"}' "${BASE}/settings"

# The switch for automatic rescoring (specs/040-rescore-switch/spec.md). While it is OFF a threshold
# change is stored and its rescoring waits, also through a scheduler run. ON again rescores once.
# The threshold is put back while the switch is OFF, and the switch is left ON.
expect 200 '"key":"rescore.auto","value":"OFF"' "${PATCH[@]}" -d '{"rescore.auto":"OFF"}' "${BASE}/settings"
expect 200 '"key":"rescore.requested","value":"2' "${PATCH[@]}" -d "{\"score.min_confidence\":$((MINC > 0 ? MINC - 1 : 1))}" "${BASE}/settings"
expect 200 '"rescored":0' -X POST "${BASE}/scheduler/run?pipeline=true"
expect 200 '"failed":\[\]' -X POST "${BASE}/scheduler/run?pipeline=true"
# A recompute that a person asks for runs all the same, and clears the request.
expect 202 '"companies":[1-9]' -X POST "${BASE}/rubric/recompute"
rescored
expect 200 '"key":"rescore.requested","value":"2' "${PATCH[@]}" -d "{\"score.min_confidence\":\"${MINC}\"}" "${BASE}/settings"
expect 400 '"error":"BAD_REQUEST"' "${PATCH[@]}" -d '{"rescore.auto":"MAYBE"}' "${BASE}/settings"
# A rescoring that fails is tried once more and then stopped, with the switch OFF
# (specs/053-rescore-failures/spec.md). A failure is not made here. The count is 0 after the
# rescorings above, and turning the switch ON keeps it there and runs the waiting rescoring.
expect 200 '"key":"rescore.failures","value":"0"' "${BASE}/settings"
expect 200 '"key":"rescore.max_attempts","value":"1"' "${BASE}/settings"
expect 400 '"error":"BAD_REQUEST"' "${PATCH[@]}" -d '{"rescore.max_attempts":"0"}' "${BASE}/settings"
expect 200 '"key":"rescore.requested","value":"2' "${PATCH[@]}" -d '{"rescore.auto":"ON"}' "${BASE}/settings"
rescored
expect 200 '"key":"rescore.failures","value":"0"' "${BASE}/settings"
expect 200 '"key":"rescore.auto","value":"ON"' "${BASE}/settings"

# Archiving hides a company and unarchiving brings it back; neither removes anything.
expect 200 '"archived_at":"2' -X POST "${BASE}/companies/${SOLO_ID}/archive"
expect 200 '"archived_at":null' -X POST "${BASE}/companies/${SOLO_ID}/unarchive"

# The contract (specs/032-openapi-models/spec.md): every successful answer above, and every body
# that was accepted, must fit the specification this Worker serves.
uv run python tools/contract_check.py "${SPEC}" "${CALLS}"
