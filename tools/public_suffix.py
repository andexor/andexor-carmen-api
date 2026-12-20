#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>
"""Write the body of a migration that loads the Public Suffix List into the table public_suffix
(specs/126-properties/spec.md, FR-005). Usage: tools/public_suffix.py <commit> <list file> >> <migration>.base.sql

The list is github.com/publicsuffix/list at the commit given, the same list as publicsuffix.org/list/public_suffix_list.dat.
An update of the list is one more migration made with this tool: it empties the table and loads it again.
A rule with letters outside ASCII is stored twice, as written and in its ASCII form (IDNA), because a host can
arrive in either form."""
import sys

ROWS_PER_INSERT = 400  # keeps each statement well under D1's limit on the length of one statement


def rules(text: str) -> list[tuple[str, int]]:
    """(rule, private) for every rule of the list, in its order, with the ASCII form of each name outside ASCII."""
    found: dict[str, int] = {}
    private = 0
    for line in text.splitlines():
        line = line.strip()
        if "===BEGIN PRIVATE DOMAINS===" in line:
            private = 1
        if not line or line.startswith("//"):
            continue
        rule = line.split()[0].lower()
        found.setdefault(rule, private)
        if not rule.isascii():
            mark = rule[0] if rule[0] in "*!" else ""
            labels = rule[len(mark):].split(".")
            try:
                ascii_form = mark + ".".join(label if label == "*" else label.encode("idna").decode("ascii") for label in labels)
            except UnicodeError:
                continue
            found.setdefault(ascii_form, private)
    return list(found.items())


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit("usage: tools/public_suffix.py <commit> <list file>")
    commit, path = sys.argv[1], sys.argv[2]
    with open(path, encoding="utf-8") as f:
        found = rules(f.read())
    out = [
        f"-- The Public Suffix List at github.com/publicsuffix/list, commit {commit}: {len(found)} rules, written by tools/public_suffix.py.",
        "DELETE FROM public_suffix;",
    ]
    for start in range(0, len(found), ROWS_PER_INSERT):
        chunk = found[start:start + ROWS_PER_INSERT]
        values = ",\n".join("  ('" + rule.replace("'", "''") + f"', {private})" for rule, private in chunk)
        out.append(f"INSERT INTO public_suffix (rule, private) VALUES\n{values};")
    print("\n".join(out))


if __name__ == "__main__":
    main()
