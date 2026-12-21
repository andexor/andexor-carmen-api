# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""Check recorded calls against the OpenAPI specification.

deploy-prev.sh records every call it makes and the answer it got. This compares each successful
one with the specification the same Worker serves: the status must be documented, the answer must
have exactly the documented fields, and the body that was sent must fit the documented body. So a
model that disagrees with the API fails the smoke test. See specs/032-openapi-models/spec.md.

    python3 tools/contract_check.py <specification.json> <calls.jsonl>
"""

import json
import pathlib
import re
import sys
from typing import Any

from jsonschema import Draft202012Validator


def problems_of(spec: dict[str, Any], calls: list[dict[str, Any]]) -> tuple[list[str], int, set[str]]:
    """The problems found, how many calls were checked, and the operations that were exercised."""
    patterns = [(re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", path) + "$"), path) for path in spec["paths"]]
    components = {"components": spec.get("components", {})}
    found: dict[str, None] = {}
    seen: set[str] = set()
    checked = 0

    def fits(value: Any, schema: dict[str, Any]) -> str | None:
        validator: Any = Draft202012Validator({**schema, **components})
        errors: list[Any] = sorted(validator.iter_errors(value), key=lambda e: [str(part) for part in e.absolute_path])
        if not errors:
            return None
        where = "/".join(str(part) for part in errors[0].absolute_path if not isinstance(part, int)) or "the top"
        return f"at {where}: {errors[0].message[:200]}"

    for call in calls:
        if not 200 <= int(call["status"]) < 300:
            continue
        path = urlpath(str(call["url"]))
        template = next((template for pattern, template in patterns if pattern.match(path)), None)
        operation: dict[str, Any] | None = spec["paths"].get(template, {}).get(str(call["method"]).lower()) if template else None
        if operation is None:
            continue  # the specification itself and the Swagger UI are not part of the contract
        name = f"{call['method']} {template}"
        seen.add(name)
        checked += 1
        answer: dict[str, Any] | None = operation["responses"].get(str(call["status"]))
        if answer is None:
            found[f"{name}: answered {call['status']}, which the specification does not list"] = None
            continue
        schema = answer.get("content", {}).get("application/json", {}).get("schema")
        if schema is not None:
            try:
                wrong = fits(json.loads(call["response"]), schema)
            except ValueError:
                wrong = "the answer is not JSON"
            if wrong:
                found[f"{name}: the {call['status']} answer does not fit, {wrong}"] = None
        sent = operation.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema")
        if sent is not None and call.get("request"):
            try:
                wrong = fits(json.loads(call["request"]), sent)
            except ValueError:
                wrong = None  # a body that is a file, not JSON
            if wrong:
                found[f"{name}: a body the API accepted does not fit, {wrong}"] = None
    return list(found), checked, seen


# Operations the smoke test may leave out, each with its reason. Everything else must be called, so
# that a new route cannot ship with an answer that was never compared with its model.
NOT_CALLED: dict[str, str] = {
    # Each of these adds a record that stays on the preview, because no test deletes there, and a new
    # rubric question or service would change every score of every later run.
    "POST /api/v1/rubric": "would add a rubric question to the preview on every run",
    "POST /api/v1/services": "would add a service to the preview on every run",
    "POST /api/v1/services/{service_id}/offerings": "the smoke test makes one retired offering once and uses it again",
    "POST /api/v1/ai/models": "would add an AI model to the preview on every run",
    # Research adds a conflict from Part 2f on (specs/126-properties/spec.md, decision 24); no route makes one before.
    # Part 2f removes this entry: the stub's research then finds a site that another smoke test company holds.
    "POST /api/v1/ownership-conflicts/{conflict_id}/resolve": "no conflict exists to resolve until research finds sites",
}


def never_called(spec: dict[str, Any], seen: set[str]) -> list[str]:
    """The operations of the specification that no recorded call exercised with a 2xx answer.

    A DELETE is left out: no test deletes on the preview (specs/030-keep-preview-data/spec.md).
    """
    methods = ("get", "post", "put", "patch")
    every = {f"{method.upper()} {path}" for path, operations in spec["paths"].items() for method in operations if method in methods}
    return sorted(name for name in every - seen if name not in NOT_CALLED)


def urlpath(url: str) -> str:
    return "/" + url.split("://", 1)[-1].split("/", 1)[-1].split("?", 1)[0]


if __name__ == "__main__":
    try:
        specification = json.loads(pathlib.Path(sys.argv[1]).read_text())
        recorded = [json.loads(line) for line in pathlib.Path(sys.argv[2]).read_text().splitlines() if line.strip()]
    except (OSError, ValueError, IndexError) as e:
        raise SystemExit(f"FAILED: the specification or the recorded calls could not be read: {e}") from e
    wrong_ones, count, exercised = problems_of(specification, recorded)
    wrong_ones += [f"{name}: the smoke test never calls it with success, so its answer was not compared" for name in never_called(specification, exercised)]
    for line in wrong_ones:
        print(f"FAILED: {line}")
    if wrong_ones:
        raise SystemExit(1)
    print(f"ok: {count} answers of {len(exercised)} operations fit the specification")
