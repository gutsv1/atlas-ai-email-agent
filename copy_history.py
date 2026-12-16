#!/usr/bin/env python3
"""
the agency client copy memory — historical copy + templates, stored INSIDE the
client profile (it is client-specific knowledge, so it lives under the profile
in a `copy_memory` block, not as a sibling file).

    profiles/<client>.json:
    "copy_memory": {
      "historical": [
        { "ts": "2026-08-29T22:00:00Z", "copy": "...",
          "outcome": null | "worked" | "no_result" | "negative", "note": null }
      ],
      "templates": [
        { "ts": "2026-08-29T22:00:00Z", "copy": "...",
          "use": "keep_in_mind" | "inspiration" | "avoid", "note": null }
      ]
    }

This is human-fed knowledge — NOT a dump of generated copy. Generated copy
already lives in the run artifacts (05_emails.json / 07_enriched.csv).

Commands:
    add-historical <client> "<copy>" [worked|no_result|negative] [note]
        Record copy the client actually used before, and how it did if known.

    add-template <client> <keep_in_mind|inspiration|avoid> "<copy>" [note]
        Record a template to keep in mind / use as inspiration / avoid.

    mark <client> <worked|no_result|negative> "<query>" [note]
        Set the outcome on every historical entry whose copy contains <query>.

    report <client>
        Historical winners (worked) and losers (no_result/negative), then
        templates grouped by use tag. Unclassified entries are counted not listed.

`<client>` is the profile filename stem (e.g. "acme-tax" -> profiles/acme-tax.json).
The store only grows; marking never deletes history. Because it lives inside the
profile, archiving/restoring the profile carries this history with it.
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent
PROFILES = REPO / "profiles"

VALID_OUTCOMES = {"worked", "no_result", "negative"}
VALID_USES = {"keep_in_mind", "inspiration", "avoid"}


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def profile_path(client):
    return PROFILES / f"{client}.json"


def load_profile(client):
    p = profile_path(client)
    if not p.exists():
        print(f"no profile for client '{client}' (expected {p})")
        sys.exit(1)
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save_profile(client, data):
    p = profile_path(client)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def copy_memory(data):
    cm = data.setdefault("copy_memory", {})
    cm.setdefault("historical", [])
    cm.setdefault("templates", [])
    return cm


def add_historical(client, copy, outcome, note):
    data = load_profile(client)
    cm = copy_memory(data)
    cm["historical"].append({
        "ts": now_iso(), "copy": copy, "outcome": outcome, "note": note,
    })
    save_profile(client, data)
    print(f"added historical: {copy[:60]}{'...' if len(copy) > 60 else ''}")


def add_template(client, use, copy, note):
    data = load_profile(client)
    cm = copy_memory(data)
    cm["templates"].append({
        "ts": now_iso(), "copy": copy, "use": use, "note": note,
    })
    save_profile(client, data)
    print(f"added template ({use}): {copy[:60]}{'...' if len(copy) > 60 else ''}")


def mark(client, outcome, query, note=None):
    if outcome not in VALID_OUTCOMES:
        print(f"invalid outcome '{outcome}' (use one of {sorted(VALID_OUTCOMES)})")
        sys.exit(1)
    data = load_profile(client)
    cm = copy_memory(data)
    q = query.lower()
    hits = 0
    for e in cm.get("historical", []):
        if q in e.get("copy", "").lower():
            e["outcome"] = outcome
            if note:
                e["note"] = note
            hits += 1
    if hits == 0:
        print(f"no historical entries match '{query}'")
        sys.exit(1)
    save_profile(client, data)
    print(f"marked {hits} entr{'y' if hits == 1 else 'ies'} as {outcome}")


def report(client):
    data = load_profile(client)
    cm = copy_memory(data)
    hist = cm.get("historical", [])
    tmpl = cm.get("templates", [])

    if not hist and not tmpl:
        print(f"no copy memory for {client} yet")
        return

    print(f"{client}: {len(hist)} historical, {len(tmpl)} templates")

    if hist:
        worked = [e for e in hist if e.get("outcome") == "worked"]
        losers = [e for e in hist if e.get("outcome") in ("no_result", "negative")]
        untested = [e for e in hist if e.get("outcome") is None]
        print(f"\nHISTORICAL — worked: {len(worked)}, didn't work: {len(losers)}, unknown: {len(untested)}")
        if worked:
            print("  WORKED (echo the angle/rhythm, never verbatim):")
            for e in worked:
                print(f"    - {e['copy']}")
        if losers:
            print("  DIDN'T WORK (avoid):")
            for e in losers:
                print(f"    - [{e['outcome']}] {e['copy']}")

    if tmpl:
        print("\nTEMPLATES")
        for use in ("avoid", "inspiration", "keep_in_mind"):
            group = [e for e in tmpl if e.get("use") == use]
            if not group:
                continue
            print(f"  {use.upper().replace('_', ' ')}:")
            for e in group:
                print(f"    - {e['copy']}")


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    cmd = sys.argv[1]
    if cmd == "add-historical":
        if len(sys.argv) < 4:
            print("usage: copy_history.py add-historical <client> \"<copy>\" [worked|no_result|negative] [note]")
            sys.exit(1)
        outcome = sys.argv[4] if len(sys.argv) > 4 else None
        if outcome is not None and outcome not in VALID_OUTCOMES:
            print(f"invalid outcome '{outcome}' (use one of {sorted(VALID_OUTCOMES)})")
            sys.exit(1)
        note = sys.argv[5] if len(sys.argv) > 5 else None
        add_historical(sys.argv[2], sys.argv[3], outcome, note)
    elif cmd == "add-template":
        if len(sys.argv) < 5:
            print("usage: copy_history.py add-template <client> <keep_in_mind|inspiration|avoid> \"<copy>\" [note]")
            sys.exit(1)
        use = sys.argv[3]
        if use not in VALID_USES:
            print(f"invalid use '{use}' (use one of {sorted(VALID_USES)})")
            sys.exit(1)
        note = sys.argv[5] if len(sys.argv) > 5 else None
        add_template(sys.argv[2], use, sys.argv[4], note)
    elif cmd == "mark":
        if len(sys.argv) < 5:
            print("usage: copy_history.py mark <client> <worked|no_result|negative> \"<query>\" [note]")
            sys.exit(1)
        mark(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5] if len(sys.argv) > 5 else None)
    elif cmd == "report":
        if len(sys.argv) != 3:
            print("usage: copy_history.py report <client>")
            sys.exit(1)
        report(sys.argv[2])
    else:
        print(f"unknown command: {cmd}")
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main()
