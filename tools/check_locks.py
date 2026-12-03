# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""Fail when a package that is deployed (pylock.toml) is not the version that is tested (uv.lock).
See specs/078-audit6-patterns/spec.md."""

import sys
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent


def versions(name: str) -> dict[str, str]:
    try:
        found: dict[str, Any] = tomllib.loads((ROOT / name).read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        sys.exit(f"FAILED: {name} could not be read: {type(e).__name__}: {e}")
    listed: list[dict[str, Any]] = found.get("package") or found.get("packages") or []
    return {str(package["name"]): str(package.get("version")) for package in listed}


def differences(tested: dict[str, str], deployed: dict[str, str]) -> list[str]:
    if not deployed:
        return ["the deploy lock names no package"]
    return [f"{name}: deployed {version}, tested {tested.get(name)}" for name, version in sorted(deployed.items()) if tested.get(name) != version]


if __name__ == "__main__":
    wrong = differences(versions("uv.lock"), versions("pylock.toml"))
    if wrong:
        sys.exit("FAILED: the deployed packages are not the tested ones:\n" + "\n".join(wrong))
