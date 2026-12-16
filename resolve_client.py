#!/usr/bin/env python3
"""Resolve a client mention (short or full name) to its client_id.

Reads clients.json and matches the query against client_id, org_name and each
entry's `aliases` (case-insensitive, punctuation/whitespace-normalised). This is
the single lookup path for intake: "Northwind", "Northwind CPA", "Contoso" and
"Contoso Media" must all land on the right client_id.

Usage:
    python3 resolve_client.py "<name>"          # print resolved client_id
    python3 resolve_client.py --list            # dump the alias table

Exit codes:
    0  resolved to exactly one client
    1  no match
    2  ambiguous (multiple matches) or usage error
"""
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent
ROSTER = REPO / "clients.json"


def norm(s: str) -> str:
    """Lowercase, drop & -> and, collapse non-alphanumerics to nothing."""
    s = s.lower().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", "", s)


def build_index():
    data = json.loads(ROSTER.read_text())
    idx = []
    for c in data.get("clients", []):
        keys = {
            "client_id": c["client_id"],
            "org_name": c.get("org_name", ""),
            "aliases": c.get("aliases", []),
        }
        idx.append((c["client_id"], c.get("org_name", ""), keys))
    return idx


def resolve(query: str):
    q = norm(query)
    idx = build_index()
    matches = []
    for client_id, org_name, keys in idx:
        normables = [keys["client_id"], keys["org_name"]] + list(keys["aliases"])
        normed = {norm(k) for k in normables if k}
        # exact hit
        if q in normed:
            matches.append((client_id, org_name, "exact"))
            continue
        # substring / abbreviation hit (e.g. "north" -> northwind)
        if any(q and (q in n or n in q) for n in normed):
            matches.append((client_id, org_name, "partial"))
    return matches


def main():
    args = sys.argv[1:]
    if not args:
        print("usage: resolve_client.py <name> | --list", file=sys.stderr)
        return 2
    if args[0] == "--list":
        for client_id, org_name, keys in build_index():
            print(f"{client_id}\t{org_name}\t{', '.join(keys['aliases'])}")
        return 0

    query = " ".join(args)
    matches = resolve(query)
    if len(matches) == 1:
        client_id, org_name, kind = matches[0]
        print(client_id)
        return 0
    if not matches:
        print(f"no match for '{query}'", file=sys.stderr)
        return 1
    print(f"ambiguous '{query}': " + ", ".join(m[0] for m in matches), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
